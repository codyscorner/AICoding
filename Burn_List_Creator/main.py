"""Burn List Creator - scan, dedupe by content, and split an archive into disc-sized sets."""
import sys

from core import db

VERSION = "0.1.0"
APP_NAME = "Burn List Creator"


def main() -> int:
    db.check_sqlite()
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from core.cli import run
        return run(sys.argv[2:])
    if "--version" in sys.argv:
        print(f"{APP_NAME} {VERSION}")
        return 0
    print(f"{APP_NAME} {VERSION}: the GUI arrives in Phase 3. Use:  main.py --cli <add-root|roots|scan|dupes>")
    return 1


if __name__ == "__main__":
    sys.exit(main())
