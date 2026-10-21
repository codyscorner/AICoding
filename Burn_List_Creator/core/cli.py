"""Tiny headless CLI:  main.py --cli <command>  (add-root, roots, scan, dupes)."""
import argparse
import sys

from . import db, settings
from .paths import app_dir
from .scanner import Scanner


def _gb(n) -> str:
    return f"{n / 1e9:.2f} GB"


def run(argv) -> int:
    ap = argparse.ArgumentParser(prog="main.py --cli", description="Burn List Creator (headless)")
    ap.add_argument("--db", default=str(app_dir() / "burnlist.db"))
    ap.add_argument("--settings", default=str(app_dir() / "settings.json"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add-root", help="add a folder/drive to scan")
    p.add_argument("path")
    p.add_argument("--label")
    p.add_argument("--priority", type=int, default=100, help="lower = preferred canonical copy")
    sub.add_parser("roots", help="list scan roots")
    sub.add_parser("scan", help="scan (incrementally) every enabled root")
    p = sub.add_parser("dupes", help="duplicate summary + groups")
    p.add_argument("--top", type=int, default=20)

    a = ap.parse_args(argv)
    conn = db.connect(a.db)

    if a.cmd == "add-root":
        try:
            rid = db.add_root(conn, a.path, a.label, a.priority)
        except ValueError as ex:
            print(f"error: {ex}")
            return 2
        print(f"root {rid}: {a.path}")
    elif a.cmd == "roots":
        for r in db.list_roots(conn):
            print(f"{r['id']:>3}  prio {r['priority']:>4}  {'on ' if r['enabled'] else 'off'}  {r['label']}  {r['path']}")
    elif a.cmd == "scan":
        last = [0.0]

        def cb(p):
            print(f"\r{p.phase:<9} {p.files_done}/{p.files_total} files  "
                  f"{p.bytes_done / 1e6:,.0f}/{p.bytes_total / 1e6:,.0f} MB  {p.mbps:,.0f} MB/s  "
                  f"ETA {p.eta_s:,.0f}s  err {p.errors}   ", end="", flush=True)

        s = settings.load(a.settings)
        try:
            res = Scanner(a.db, s, progress_cb=cb).scan()
        except KeyboardInterrupt:
            print("\ninterrupted")
            return 130
        print(f"\nseen {res.files_seen}, hashed {res.files_hashed} ({_gb(res.bytes_hashed)}), "
              f"errors {res.errors}" + (f", OFFLINE: {', '.join(res.offline_roots)}" if res.offline_roots else ""))
    elif a.cmd == "dupes":
        t = db.summary(conn)
        print(f"files {t['total_files']}  unique {t['unique_hashes']}  duplicates {t['duplicate_files']}  "
              f"reclaimable {_gb(t['reclaimable_bytes'])}")
        for g in db.duplicate_groups(conn)[:a.top]:
            print(f"\n{g['hash'][:12]}  {g['copies']} copies  {g['size']:,} B")
            for m in db.group_members(conn, g["hash"]):
                print(f"   {'KEEP' if m['dup_rank'] == 1 else '    '}  {m['root_path']}\\{m['relpath']}")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
