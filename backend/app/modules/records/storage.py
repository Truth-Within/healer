"""Encrypted file storage. Files are validated by content (magic bytes), encrypted with AES-256-GCM using the file
id as associated data, and stored under an opaque key. There are no public URLs."""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import decrypt_bytes, encrypt_bytes
from app.modules.records.models import StoredFile

ALLOWED_TYPES = {
    "application/pdf": [b"%PDF-"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/jpeg": [b"\xff\xd8\xff"],
    "text/plain": [],  # validated as UTF-8 text below
}


def sniff_mime(data: bytes) -> str | None:
    for mime, sigs in ALLOWED_TYPES.items():
        if any(data.startswith(sig) for sig in sigs):
            return mime
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if "\x00" in text:
        return None
    return "text/plain"


class FileStore(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class LocalFileStore:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        if not key.replace("-", "").replace("/", "").isalnum():
            raise ValueError("invalid storage key")
        return self.root / key

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


def file_store() -> FileStore:
    return LocalFileStore(get_settings().file_storage_dir)


def save_file(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    s = get_settings()
    if not data:
        raise AppError("The file is empty", code="empty_file")
    if len(data) > s.max_upload_bytes:
        raise AppError("The file is too large", code="file_too_large", details={"max_bytes": s.max_upload_bytes})
    mime = sniff_mime(data)
    if mime is None:
        raise AppError("Only PDF, PNG, JPEG and plain-text files are accepted", code="unsupported_file_type")
    fid = uuid.uuid4()
    key = f"{fid.hex[:2]}/{fid.hex}"
    file_store().put(key, encrypt_bytes(data, fid.bytes))
    safe_name = os.path.basename(filename or "file")[:255] or "file"
    sf = StoredFile(
        id=fid,
        owner_user_id=owner_id,
        purpose=purpose,
        original_filename=safe_name,
        mime_type=mime,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=key,
    )
    db.add(sf)
    db.flush()
    return sf


def read_file(sf: StoredFile) -> bytes:
    return decrypt_bytes(file_store().get(sf.storage_key), sf.id.bytes)
