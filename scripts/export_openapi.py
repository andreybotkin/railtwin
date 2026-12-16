"""Write the OpenAPI documents of the HTTP services to ``docs/api/``.

The documents are generated from the FastAPI app factories (no server, no
database or Redis connection: lifespans do not run), committed, and checked
for drift in CI. The frontend generates its TypeScript types from them
(``npm run generate:types``).

Usage (from the repository root)::

    uv run python scripts/export_openapi.py          # write the files
    uv run python scripts/export_openapi.py --check  # fail if they are stale
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "docs" / "api"

# Every service package is named ``app``, so each export runs in its own
# interpreter with the service directory as the working directory.
SERVICES = {
    "simulation": "simulation",
    "gateway": "gateway",
}

_DUMP = (
    "import json, sys; from app.main import create_app; "
    "json.dump(create_app().openapi(), sys.stdout, indent=2, sort_keys=True)"
)


def render(service_dir: str) -> str:
    result = subprocess.run(  # noqa: S603 - fixed argv, no external input
        [sys.executable, "-c", _DUMP],
        cwd=ROOT / service_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="only verify")
    args = parser.parse_args()

    stale = []
    for name, service_dir in SERVICES.items():
        target = OUTPUT_DIR / f"{name}.openapi.json"
        document = render(service_dir)
        if args.check:
            if not target.exists() or target.read_text() != document:
                stale.append(target.relative_to(ROOT))
        else:
            target.write_text(document)
            print(f"wrote {target.relative_to(ROOT)}")
    if stale:
        print("stale OpenAPI documents (run scripts/export_openapi.py):")
        for path in stale:
            print(f"  {path}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
