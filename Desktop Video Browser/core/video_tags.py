"""
Read a video's text tags and any ComfyUI workflow stored in them. Pure Python, no Qt, so it can run
on a worker thread.

Where the metadata lives:
  VHS_VideoCombine / Video Creator   MP4 "©cmt" (comment) tag holding {"prompt": "<json>", "workflow": …}
  ComfyUI core SaveVideo             MP4 custom "mdta" keys named "prompt" and "workflow"
  Other generators (clipfly, …)      plain text in the Title / Comment / Description tags
  MKV / WebM / anything else         no box parser here; the file is byte-scanned for the JSON instead

MP4/MOV tags sit in the `moov` box, which VHS writes at the END of the file. Walking the top-level
box headers and reading only `moov` costs a few KB of I/O, not the whole video.
"""

import json
import os
import struct
from typing import Any, Dict, List, Optional, Tuple

from core.comfy_metadata import _is_api_prompt, _is_ui_workflow, _maybe_json, _scan_for_comfy_json

MP4_EXTENSIONS = {'.mp4', '.mov', '.m4v', '.3gp'}

_MAX_MOOV = 64 * 1024 * 1024           # moov boxes of long movies run to a few MB; refuse anything absurd
_FULL_SCAN_LIMIT = 96 * 1024 * 1024    # non-MP4 files up to this size are scanned whole...
_EDGE_SCAN = 16 * 1024 * 1024          # ...larger ones only at the start and the end, where tags live

# Friendly names for the common iTunes-style keys. Anything else is shown under its own key.
TAG_NAMES = {
    '©nam': 'Title', '©cmt': 'Comment', 'desc': 'Description', 'ldes': 'Long description',
    '©des': 'Description', '©ART': 'Artist', 'aART': 'Album artist', '©alb': 'Album', '©day': 'Date',
    '©gen': 'Genre', '©too': 'Encoder', '©enc': 'Encoded by', 'cprt': 'Copyright', '©wrt': 'Composer',
    '©lyr': 'Lyrics', 'keyw': 'Keywords', '©inf': 'Information', '©req': 'Requirements',
}


def _boxes(data: bytes, start: int, end: int):
    """Yield (type, payload_start, box_end) for each box between start and end."""
    pos = start
    while pos + 8 <= end:
        size, typ = struct.unpack('>I4s', data[pos:pos + 8])
        header = 8
        if size == 1:
            if pos + 16 > end:
                return
            size = struct.unpack('>Q', data[pos + 8:pos + 16])[0]
            header = 16
        elif size == 0:
            size = end - pos
        if size < header or pos + size > end:
            return
        yield typ, pos + header, pos + size
        pos += size


def _read_moov(path: str) -> Optional[bytes]:
    """Return the bytes of the top-level moov box (with its header), or None if there is none."""
    file_size = os.path.getsize(path)
    with open(path, 'rb') as f:
        pos = 0
        while pos + 8 <= file_size:
            f.seek(pos)
            head = f.read(16)
            if len(head) < 8:
                return None
            size, typ = struct.unpack('>I4s', head[:8])
            if size == 1:
                size = struct.unpack('>Q', head[8:16])[0]
            elif size == 0:
                size = file_size - pos
            if size < 8:
                return None
            if typ == b'moov':
                if size > _MAX_MOOV:
                    return None
                f.seek(pos)
                return f.read(size)
            pos += size
    return None


def _looks_binary(text: str) -> bool:
    """True for decoded bytes that are not really text (track numbers, cover art, ...)."""
    return any(ch < ' ' and ch not in '\n\r\t' for ch in text) or '\ufffd' in text[:64]


def _decode_text(payload: bytes) -> str:
    return payload.decode('utf-8', errors='replace').rstrip('\x00')


def _parse_ilst(data: bytes, start: int, end: int, keys: List[str]) -> List[Tuple[str, str]]:
    """Items of an ilst box. Each item holds one or more `data` atoms: type(4) locale(4) payload."""
    out: List[Tuple[str, str]] = []
    for item_type, p_start, p_end in _boxes(data, start, end):
        index = int.from_bytes(item_type, 'big')
        if keys and 1 <= index <= len(keys):          # mdta style: the item type is a 1-based index into `keys`
            name = keys[index - 1]
        else:
            name = item_type.decode('latin-1')
        for sub_type, s_start, s_end in _boxes(data, p_start, p_end):
            if sub_type != b'data' or s_end - s_start < 8:
                continue
            type_code = int.from_bytes(data[s_start + 1:s_start + 4], 'big')
            payload = data[s_start + 8:s_end]
            if type_code in (1, 2, 0):                  # UTF-8, UTF-16 (rare), implicit — keep text only
                text = (payload.decode('utf-16-be', errors='replace') if type_code == 2
                        else _decode_text(payload))
                if text.strip() and not _looks_binary(text):
                    out.append((name, text))
    return out


def _parse_keys(data: bytes, start: int, end: int) -> List[str]:
    """`keys` box (mdta): version/flags(4) count(4), then entries of size(4) namespace(4) name."""
    keys: List[str] = []
    pos = start + 8
    while pos + 8 <= end:
        size = int.from_bytes(data[pos:pos + 4], 'big')
        if size < 8 or pos + size > end:
            break
        keys.append(data[pos + 8:pos + size].decode('utf-8', errors='replace'))
        pos += size
    return keys


def _parse_meta(data: bytes, start: int, end: int) -> List[Tuple[str, str]]:
    # ISO `meta` is a full box (4 bytes version/flags before its children); QuickTime's is not.
    if data[start + 4:start + 8] != b'hdlr' and data[start:start + 4] == b'\x00\x00\x00\x00':
        start += 4
    children = list(_boxes(data, start, end))
    keys: List[str] = []
    for typ, c_start, c_end in children:
        if typ == b'keys':
            keys = _parse_keys(data, c_start, c_end)
    out: List[Tuple[str, str]] = []
    for typ, c_start, c_end in children:
        if typ == b'ilst':
            out.extend(_parse_ilst(data, c_start, c_end, keys))
    return out


def _parse_udta(data: bytes, start: int, end: int) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for typ, c_start, c_end in _boxes(data, start, end):
        if typ == b'meta':
            out.extend(_parse_meta(data, c_start, c_end))
        elif typ[:1] == b'\xa9' and c_end - c_start > 4:
            # Old QuickTime text atom: length(2) language(2) text
            length = int.from_bytes(data[c_start:c_start + 2], 'big')
            text = _decode_text(data[c_start + 4:c_start + 4 + length])
            if text.strip():
                out.append((typ.decode('latin-1'), text))
    return out


def read_mp4_tags(path: str) -> List[Tuple[str, str]]:
    """All text tags of an MP4/MOV file as (key, text) pairs, in file order."""
    moov = _read_moov(path)
    if not moov:
        return []
    tags: List[Tuple[str, str]] = []
    for typ, start, end in _boxes(moov, 8, len(moov)):
        if typ == b'udta':
            tags.extend(_parse_udta(moov, start, end))
        elif typ == b'meta':
            tags.extend(_parse_meta(moov, start, end))
    # The same tag can appear in both places; keep the first copy of each (key, text)
    seen, unique = set(), []
    for key, text in tags:
        if (key, text) not in seen:
            seen.add((key, text))
            unique.append((key, text))
    return unique


def tag_label(key: str) -> str:
    if key in TAG_NAMES:
        return TAG_NAMES[key]
    label = key.lstrip('©').replace('com.apple.quicktime.', '')
    return label[:1].upper() + label[1:] if label else key


def comfy_from_text(key: str, text: str) -> Dict[str, Any]:
    """ComfyUI prompt/workflow held in one tag value, or {} when the value is something else."""
    text = (text or '').strip()
    if not text or text[0] not in '{[':
        return {}
    try:
        obj = json.loads(text)
    except Exception:
        return _scan_for_comfy_json(text.encode('utf-8')) if '"prompt"' in text else {}
    obj = _maybe_json(obj)
    name = key.lower()
    if name == 'prompt' and _is_api_prompt(obj):
        return {'prompt': obj}
    if name == 'workflow' and _is_ui_workflow(obj):
        return {'workflow': obj}
    if isinstance(obj, dict):
        if _is_api_prompt(_maybe_json(obj.get('prompt'))) or _is_ui_workflow(_maybe_json(obj.get('workflow'))):
            return {k: v for k, v in obj.items() if k in ('prompt', 'workflow')}
        if _is_api_prompt(obj):
            return {'prompt': obj}
        if _is_ui_workflow(obj):
            return {'workflow': obj}
    return {}


def comfy_from_tags(tags: List[Tuple[str, str]]) -> Tuple[Dict[str, Any], set]:
    """Merge ComfyUI data from every tag. Returns (raw, keys of the tags that held it)."""
    raw: Dict[str, Any] = {}
    used: set = set()
    for key, text in tags:
        found = comfy_from_text(key, text)
        if found:
            for k, v in found.items():
                raw.setdefault(k, v)
            used.add(key)
    return raw, used


def _scan_file(path: str) -> Dict[str, Any]:
    size = os.path.getsize(path)
    with open(path, 'rb') as f:
        if size <= _FULL_SCAN_LIMIT:
            data = f.read()
        else:
            head = f.read(_EDGE_SCAN)
            f.seek(size - _EDGE_SCAN)
            data = head + f.read(_EDGE_SCAN)
    return _scan_for_comfy_json(data)


def read_video_metadata(path: str) -> Dict[str, Any]:
    """
    Everything this module can pull out of one video:
      tags        [(key, text)] from the MP4 container (empty for other formats)
      comfy       {'prompt': …, 'workflow': …} or {}
      comfy_tags  keys of the tags that held the ComfyUI data
      error       message when the file could not be read
    """
    result: Dict[str, Any] = {'tags': [], 'comfy': {}, 'comfy_tags': set(), 'error': ''}
    try:
        if os.path.splitext(path)[1].lower() in MP4_EXTENSIONS:
            result['tags'] = read_mp4_tags(path)
            result['comfy'], result['comfy_tags'] = comfy_from_tags(result['tags'])
        else:
            result['comfy'] = _scan_file(path)
    except Exception as exc:                                  # unreadable / vanished / locked file
        result['error'] = str(exc)
    return result
