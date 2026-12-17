"""Write the OpenAPI schema used to generate packages/shared-types (run from backend/)."""

import json
import pathlib
import sys

from app.main import create_app

out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "../packages/shared-types/openapi.json")
out.write_text(json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n")
print(f"wrote {out}")
