"""Dedupe ranking -> exclusions -> first-fit-decreasing packing -> flat disc names."""
import datetime
import os
import re
from dataclasses import dataclass, field

from . import media
from .filetypes import Matcher, kind_label

MAX_NAME = 250                                # UTF-16 units; leaves headroom under the 255 limit
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


# ── flat disc names ───────────────────────────────────────────────────────────

def _u16(s: str) -> int:
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


def _trunc(s: str, limit: int) -> str:
    out, n = [], 0
    for c in s:
        w = 2 if ord(c) > 0xFFFF else 1
        if n + w > limit:
            break
        out.append(c)
        n += w
    return "".join(out)


def _fit(stem: str, ext: str, suffix: str = "") -> str:
    """stem + suffix + ext within MAX_NAME; the stem is what gets shortened."""
    room = MAX_NAME - _u16(ext) - _u16(suffix)
    stem = _trunc(stem, max(room, 1)) or "_"
    name = stem + suffix + ext
    if not ext and not suffix:                 # a name may not end in space/dot (truncation can leave one)
        name = name.rstrip(" .") or "_"
    return name


def clean_name(original: str) -> tuple[str, str]:
    """Basename -> (stem, ext) with illegal characters replaced and reserved names defused."""
    name = _ILLEGAL.sub("_", os.path.basename(original)).rstrip(" .") or "_"
    if name.split(".")[0].lower() in _RESERVED:
        name = "_" + name
    stem, ext = os.path.splitext(name)
    if _u16(ext) > 100:                       # absurd extension: treat the whole name as the stem
        stem, ext = name, ""
    return stem, ext


def make_disc_name(original: str, taken: set) -> str:
    """Flat, unique (case-insensitive) disc filename <= 250 chars; adds the name's lowercase
    to `taken`. Collisions are numbered like Windows copies: name.ext, name (2).ext, ..."""
    stem, ext = clean_name(original)
    name, n = _fit(stem, ext), 1
    while name.lower() in taken:
        n += 1
        name = _fit(stem, ext, f" ({n})")
    taken.add(name.lower())
    return name


# ── plan model ────────────────────────────────────────────────────────────────

@dataclass
class PlannedFile:
    file_id: int
    hash: str
    size: int
    root_path: str
    root_label: str
    relpath: str
    copies: int
    disc_name: str = ""

    @property
    def source_path(self) -> str:
        return os.path.join(self.root_path, self.relpath)


@dataclass
class PlannedDisc:
    index: int
    capacity: int
    files: list = field(default_factory=list)
    used: int = 0                              # payload + per-file overhead, same units as capacity

    @property
    def payload(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def pct_full(self) -> float:
        return 100.0 * self.used / self.capacity if self.capacity else 0.0


@dataclass
class Plan:
    media: str
    capacity: int
    kind: str = "Archive"                      # disc set name (Videos, Pictures, ...); prefixes disc labels
    discs: list = field(default_factory=list)
    too_large: list = field(default_factory=list)
    filtered_out: int = 0                      # unique files skipped by the file-type selection
    already_archived: int = 0                  # unique hashes dropped (on a burned/staged disc)
    duplicates_skipped: int = 0                # extra copies never burned


def _statuses(exclude_burned: bool, reserve_staged: bool) -> tuple:
    """Disc statuses whose files a new plan must leave out."""
    return (("burned", "verified") if exclude_burned else ()) + (("staged",) if reserve_staged else ())


@dataclass
class Eligible:
    """What a plan would burn *right now*, before any file-type filter or disc size."""
    scanned_files: int = 0
    scanned_bytes: int = 0
    duplicate_files: int = 0          # extra copies that stay off the discs
    duplicate_bytes: int = 0
    archived_files: int = 0           # unique files already on a burned/verified/staged disc
    archived_bytes: int = 0
    eligible_files: int = 0
    eligible_bytes: int = 0
    by_type: list = field(default_factory=list)       # [(type name, files, bytes)] biggest first
    discs: dict = field(default_factory=dict)         # media name -> (disc count, last disc % full), estimate


def eligible_summary(conn, presets=None, exclude_burned=True, reserve_staged=True, margin_pct=2.0) -> Eligible:
    """Same rules as build_plan (dedupe by hash, skip files already on discs) so the numbers shown on the
    Scan tab match what Build Plan will produce. Types come from the preset extension lists (first preset
    that lists the extension wins; anything unlisted is 'Other'). Disc counts are a size-based estimate."""
    from .filetypes import PRESETS, parse_mask
    e = Eligible()
    total = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM file_ranked").fetchone()
    e.scanned_files, e.scanned_bytes = total[0], total[1]
    dup = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM file_ranked WHERE dup_rank > 1").fetchone()
    e.duplicate_files, e.duplicate_bytes = dup[0], dup[1]

    ext_type = {}
    for name, mask in (presets or PRESETS).items():
        if name == "All Files":
            continue
        for g in parse_mask(mask):
            if g.startswith("*.") and not any(c in g[2:] for c in "*?[."):
                ext_type.setdefault(g[2:], name)
    types: dict = {}
    rows, _ = _candidates(conn, _statuses(exclude_burned, reserve_staged))
    for r in rows:
        if r["archived"]:
            e.archived_files += 1
            e.archived_bytes += r["size"]
            continue
        e.eligible_files += 1
        e.eligible_bytes += r["size"]
        kind = ext_type.get(os.path.splitext(r["relpath"])[1].lstrip(".").lower(), "Other")
        n, b = types.get(kind, (0, 0))
        types[kind] = (n + 1, b + r["size"])
    e.by_type = sorted(((k, n, b) for k, (n, b) in types.items()), key=lambda t: (-t[2], t[0]))

    if e.eligible_files:
        need = e.eligible_bytes + e.eligible_files * media.PER_FILE_OVERHEAD
        for name in media.PRESETS:
            cap = media.usable_bytes(name, margin_pct)
            count = -(-need // cap)                                      # ceil
            e.discs[name] = (count, 100.0 * (need - (count - 1) * cap) / cap)
    return e


def _candidates(conn, exclude_statuses):
    marks = ",".join("?" * len(exclude_statuses)) or "''"
    rows = conn.execute(f"""
        SELECT r.id, r.hash, r.size, r.relpath, r.root_path, r.copies, ro.label AS root_label,
               EXISTS(SELECT 1 FROM disc_files df JOIN discs d ON d.id = df.disc_id
                      WHERE df.hash = r.hash AND d.status IN ({marks})) AS archived
        FROM file_ranked r JOIN roots ro ON ro.id = r.root_id
        WHERE r.dup_rank = 1
        ORDER BY r.root_priority, r.relpath""", tuple(exclude_statuses)).fetchall()
    dupes = conn.execute("SELECT COUNT(*) FROM file_ranked WHERE dup_rank > 1").fetchone()[0]
    return rows, dupes


def build_plan(conn, media_name="BD-25", margin_pct=2.0, custom_bytes=0,
               exclude_burned=True, reserve_staged=True, only=None, presets=None) -> Plan:
    """Pure: reads the DB, writes nothing. See save_plan().
    `only` = file-type selection (preset names and/or masks), e.g. ["Videos"]; None = all."""
    capacity = media.usable_bytes(media_name, margin_pct, custom_bytes)
    rows, dupes = _candidates(conn, _statuses(exclude_burned, reserve_staged))
    plan = Plan(media_name, capacity, kind=kind_label(only), duplicates_skipped=dupes)
    wanted = Matcher(only, presets)

    todo = []
    for r in rows:
        if not wanted(os.path.basename(r["relpath"])):
            plan.filtered_out += 1
            continue
        if r["archived"]:
            plan.already_archived += 1
            continue
        pf = PlannedFile(r["id"], r["hash"], r["size"], r["root_path"], r["root_label"] or "",
                         r["relpath"], r["copies"])
        (plan.too_large if media.file_cost(pf.size) > capacity else todo).append(pf)

    # first-fit decreasing; ties broken by path so the plan is deterministic
    todo.sort(key=lambda f: (-f.size, f.root_path.lower(), f.relpath.lower()))
    for f in todo:
        cost = media.file_cost(f.size)
        disc = next((d for d in plan.discs if d.capacity - d.used >= cost), None)
        if disc is None:
            disc = PlannedDisc(len(plan.discs) + 1, capacity)
            plan.discs.append(disc)
        disc.files.append(f)
        disc.used += cost

    for disc in plan.discs:                    # names are per disc, assigned in a stable order
        taken: set = set()
        disc.files.sort(key=lambda f: (f.root_path.lower(), f.relpath.lower()))
        for f in disc.files:
            f.disc_name = make_disc_name(f.relpath, taken)
    return plan


# ── persistence ───────────────────────────────────────────────────────────────

def _next_index(conn, prefix: str) -> int:
    nums = [int(m.group(1)) for (label,) in conn.execute("SELECT label FROM discs WHERE label LIKE ?", (prefix + "_%",))
            if (m := re.fullmatch(re.escape(prefix) + r"_(\d+)", label))]
    return max(nums, default=0) + 1


def save_plan(conn, plan: Plan) -> list:
    """Replace the older 'planned' discs OF THE SAME KIND with this plan (so planning Pictures
    never discards an unexported Videos plan); returns the new disc ids.
    'staged'/'burned'/'verified' discs are never touched."""
    conn.execute("DELETE FROM discs WHERE status = 'planned' AND kind = ?", (plan.kind,))   # cascades
    base = f"{plan.kind}_{datetime.date.today().isoformat()}"
    start = _next_index(conn, base)
    ids = []
    for disc in plan.discs:
        label = f"{base}_{start + disc.index - 1:02d}"
        did = conn.execute("INSERT INTO discs(label, media, created, kind, status) VALUES (?,?,?,?, 'planned')",
                           (label, plan.media, datetime.datetime.now().isoformat(timespec="seconds"),
                            plan.kind)).lastrowid
        conn.executemany("INSERT INTO disc_files(disc_id, hash, file_id, size, disc_path) VALUES (?,?,?,?,?)",
                         [(did, f.hash, f.file_id, f.size, f.disc_name) for f in disc.files])
        ids.append(did)
    conn.commit()
    return ids
