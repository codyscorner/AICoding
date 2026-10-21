"""Headless CLI:  main.py --cli <command>
add-root | roots | scan | dupes | plan | export | discs | mark-burned | delete-disc
"""
import argparse
import sys

from . import db, exporter, planner, settings
from .filetypes import PRESETS
from .paths import app_dir
from .scanner import Scanner


def _gb(n) -> str:
    return f"{n / 1e9:.2f} GB"


def _only(s: str):
    return [x.strip() for x in s.split(",") if x.strip()] if s else None


def _parser():
    ap = argparse.ArgumentParser(prog="main.py --cli", description="Burn List Creator (headless)")
    ap.add_argument("--db", default=str(app_dir() / "burnlist.db"))
    ap.add_argument("--settings", default=str(app_dir() / "settings.json"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    only_help = f"file types: presets ({', '.join(k for k in PRESETS if k != 'All Files')}, Other) and/or masks like '*.psd' or 'mp4, mov'"

    p = sub.add_parser("add-root", help="add a folder/drive to scan")
    p.add_argument("path")
    p.add_argument("--label")
    p.add_argument("--priority", type=int, default=100, help="lower = preferred canonical copy")
    sub.add_parser("roots", help="list scan roots")
    p = sub.add_parser("scan", help="list + hash every enabled root (incremental)")
    p.add_argument("--only", help="only list/hash these " + only_help)
    p = sub.add_parser("dupes", help="duplicate summary + groups")
    p.add_argument("--top", type=int, default=20)
    p = sub.add_parser("plan", help="build a disc plan (prints; --save stores it as 'planned' discs)")
    p.add_argument("--media", default=None, help="DVD-5, DVD-9, BD-25, BD-50 or Custom")
    p.add_argument("--custom-bytes", type=int, default=0)
    p.add_argument("--margin", type=float, default=None, help="safety margin %%")
    p.add_argument("--only", help="plan only these " + only_help)
    p.add_argument("--include-burned", action="store_true", help="don't skip files already on burned discs")
    p.add_argument("--save", action="store_true")
    p = sub.add_parser("export", help="stage planned discs into a folder (copy + lists + manifests)")
    p.add_argument("--out", required=True)
    p.add_argument("--disc", type=int, action="append", help="disc id (repeatable); default = all planned")
    sub.add_parser("discs", help="list discs")
    p = sub.add_parser("mark-burned", help="mark a staged disc as burned (makes later plans skip its files)")
    p.add_argument("disc", type=int)
    p = sub.add_parser("delete-disc", help="delete a planned/staged disc (releases its files)")
    p.add_argument("disc", type=int)
    return ap


def _print_plan(plan, saved_ids=None) -> None:
    print(f"{plan.kind}: {len(plan.discs)} disc(s) of {plan.media} "
          f"({_gb(plan.capacity)} usable each) | already archived {plan.already_archived} | "
          f"duplicate copies not burned {plan.duplicates_skipped} | filtered out by type {plan.filtered_out}")
    for d in plan.discs:
        print(f"  disc {d.index}: {len(d.files)} files, {_gb(d.payload)}, {d.pct_full:.1f}% full")
    for f in plan.too_large:
        print(f"  TOO LARGE for {plan.media}: {f.source_path} ({_gb(f.size)})")
    if saved_ids:
        print("saved as planned discs:", ", ".join(map(str, saved_ids)))


def run(argv) -> int:
    a = _parser().parse_args(argv)
    conn = db.connect(a.db)
    cfg = settings.load(a.settings)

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
        if a.only:
            cfg["scan_include"] = _only(a.only)

        def cb(p):
            print(f"\r{p.phase:<9} {p.files_done}/{p.files_total} files  "
                  f"{p.bytes_done / 1e6:,.0f}/{p.bytes_total / 1e6:,.0f} MB  {p.mbps:,.0f} MB/s  "
                  f"ETA {p.eta_s:,.0f}s  err {p.errors}   ", end="", flush=True)

        try:
            res = Scanner(a.db, cfg, progress_cb=cb).scan()
        except ValueError as ex:
            print(f"error: {ex}")
            return 2
        except KeyboardInterrupt:
            print("\ninterrupted")
            return 130
        print(f"\nlisted {res.files_seen}, hashed {res.files_hashed} ({_gb(res.bytes_hashed)}), "
              f"errors {res.errors}" + (f", OFFLINE: {', '.join(res.offline_roots)}" if res.offline_roots else ""))
    elif a.cmd == "dupes":
        t = db.summary(conn)
        print(f"files {t['total_files']}  unique {t['unique_hashes']}  duplicates {t['duplicate_files']}  "
              f"reclaimable {_gb(t['reclaimable_bytes'])}")
        for g in db.duplicate_groups(conn)[:a.top]:
            print(f"\n{g['hash'][:12]}  {g['copies']} copies  {g['size']:,} B")
            for m in db.group_members(conn, g["hash"]):
                print(f"   {'KEEP' if m['dup_rank'] == 1 else '    '}  {m['root_path']}\\{m['relpath']}")
    elif a.cmd == "plan":
        try:
            plan = planner.build_plan(
                conn, a.media or cfg["media"], a.margin if a.margin is not None else cfg["margin_pct"],
                a.custom_bytes, exclude_burned=not a.include_burned and cfg["exclude_burned"],
                only=_only(a.only), presets=cfg["presets"])
        except (ValueError, KeyError) as ex:
            print(f"error: {ex}")
            return 2
        ids = planner.save_plan(conn, plan) if a.save else None
        _print_plan(plan, ids)
    elif a.cmd == "export":
        discs = [d for d in db.list_discs(conn)
                 if (d["id"] in a.disc if a.disc else d["status"] == "planned")]
        if not discs:
            print("no planned discs - run `plan --save` first")
            return 1
        rc = 0
        for d in discs:
            def cb(p, label=d["label"]):
                print(f"\r{label}: {p.files_done}/{p.files_total} files  {p.bytes_done / 1e6:,.0f}/"
                      f"{p.bytes_total / 1e6:,.0f} MB  {p.mbps:,.0f} MB/s  ETA {p.eta_s:,.0f}s   ", end="", flush=True)
            try:
                r = exporter.export_disc(conn, d["id"], a.out, progress_cb=cb)
            except exporter.ExportError as ex:
                print(f"\nerror: {ex}")
                return 1
            print(f"\n{r.label}: copied {r.copied}, resumed {r.resumed}, failed {len(r.failed)} -> {r.folder}"
                  + ("" if r.ok else "  (NOT staged)"))
            for name, why in r.failed:
                print(f"   FAILED {name}: {why}")
            rc = rc or (0 if r.ok else 1)
        return rc
    elif a.cmd == "discs":
        for d in db.list_discs(conn):
            print(f"{d['id']:>3}  {d['status']:<9} {d['kind']:<10} {d['media']:<6} {d['files']:>6} files  "
                  f"{_gb(d['bytes']):>10}  {d['label']}")
    elif a.cmd == "mark-burned":
        db.set_disc_status(conn, a.disc, "burned")
        print(f"disc {a.disc} marked burned")
    elif a.cmd == "delete-disc":
        try:
            db.delete_disc(conn, a.disc)
        except ValueError as ex:
            print(f"error: {ex}")
            return 2
        print(f"disc {a.disc} deleted")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
