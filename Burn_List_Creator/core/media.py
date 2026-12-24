"""Disc media presets and capacity maths."""

PRESETS = {                       # nominal bytes (decimal GB, as printed on the disc)
    "DVD-5": 4_700_000_000,
    "DVD-9": 8_540_000_000,
    "BD-25": 25_025_000_000,
    "BD-50": 50_050_000_000,
}
CUSTOM = "Custom"

PER_FILE_OVERHEAD = 4096          # directory entry + manifest line + sector rounding, per file
FIXED_RESERVE = 2 * 1024 * 1024   # MANIFEST.csv header, UDF metadata


def usable_bytes(media: str, margin_pct: float = 2.0, custom_bytes: int = 0) -> int:
    """Bytes available for file *payload plus per-file overhead* on one disc."""
    if media != CUSTOM and media not in PRESETS:
        raise ValueError(f"unknown media {media!r} (choose {', '.join(PRESETS)} or {CUSTOM})")
    nominal = custom_bytes if media == CUSTOM else PRESETS[media]
    if nominal <= 0:
        raise ValueError("custom media needs a byte size")
    return max(0, int(nominal * (1 - margin_pct / 100.0)) - FIXED_RESERVE)


def file_cost(size: int) -> int:
    return size + PER_FILE_OVERHEAD
