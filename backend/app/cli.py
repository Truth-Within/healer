"""Administrative commands.

  python -m app.cli create-ops-user --email ops@example.org --name "Ops Admin" --role ops_admin
      (password read from HEALER_NEW_USER_PASSWORD or prompted; never passed on the command line)
  python -m app.cli seed-demo
      (synthetic demonstration data; refused outside development)
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from app.core.config import get_settings
from app.core.db import session_factory
from app.modules.identity.models import OPS_ROLES, Role
from app.modules.identity.service import create_user


def create_ops_user(email: str, name: str, role: str) -> None:
    if role not in {r.value for r in OPS_ROLES}:
        sys.exit(f"role must be one of {sorted(r.value for r in OPS_ROLES)}")
    password = os.environ.get("HEALER_NEW_USER_PASSWORD") or getpass.getpass("Password: ")
    db = session_factory()()
    try:
        user = create_user(db, full_name=name, password=password, email=email, phone=None, roles=[Role(role)])
        db.commit()
        print(f"created {role} user {user.id}")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-ops-user")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--role", default="ops_verifier")
    sub.add_parser("seed-demo")
    args = parser.parse_args()
    if args.cmd == "create-ops-user":
        create_ops_user(args.email, args.name, args.role)
    elif args.cmd == "seed-demo":
        if get_settings().environment != "development":
            sys.exit("seed-demo only runs in development")
        from app.seed import seed

        print(seed())


if __name__ == "__main__":
    main()
