"""The model and the seed a ComfyUI output file was made with

ComfyUI writes the prompt it ran (the "API" JSON: one entry per node, with
``class_type`` and ``inputs``) into every file it saves: as a ``prompt`` text
chunk in a PNG, and as a ``prompt`` keyed JSON blob in WebP, JPEG, MP4 and
the rest. This is a small cut of the reader in the ComfyUI Metadata Viewer:
it finds that JSON and reads the two values a file name can use.
"""

import json
import re
import zlib
from typing import Any, Dict, Optional, Tuple

_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_WRAPPED_RE = re.compile(rb'\{\s*"prompt"\s*:')
_KEYED_RE = re.compile(rb'(prompt)(?:"?\s*[:=]\s*|\x00+|[\x00-\x1f"]{1,24})(?=[\{"])')
_DECODER = json.JSONDecoder()
_MAX_HITS = 2000           # safety stop: "prompt" can occur in pixel data by chance
_MAX_WINDOW = 16 * 1024 * 1024


class MetadataMissing(Exception):
    """The file has no ComfyUI metadata, or not the value asked for."""


def _maybe_json(value: Any) -> Any:
    """ComfyUI sometimes double-encodes (a JSON string holding JSON); unwrap once."""
    if isinstance(value, str) and value[:1] in '{[':
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _is_api_prompt(obj: Any) -> bool:
    return (isinstance(obj, dict) and bool(obj)
            and all(isinstance(v, dict) for v in obj.values())
            and any('class_type' in v for v in obj.values()))


def _decode_json_at(data: bytes, start: int) -> Any:
    """Decode the JSON value that starts at byte ``start``, widening the window as needed."""
    window = 16 * 1024
    while True:
        text = data[start:start + window].decode('utf-8', errors='replace')
        try:
            obj, _end = _DECODER.raw_decode(text)
            return obj
        except json.JSONDecodeError as e:
            cut_short = start + window < len(data) and (
                e.pos >= len(text) - 4096 or e.msg.startswith('Unterminated string'))
            if not cut_short or window >= _MAX_WINDOW:
                raise
            window *= 8


def _png_text_chunk(data: bytes, wanted: str) -> Optional[str]:
    """The text of the first tEXt / zTXt / iTXt chunk with keyword ``wanted``."""
    pos = 8
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], 'big')
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b'IEND':
            break
        if ctype not in (b'tEXt', b'zTXt', b'iTXt'):
            continue
        key, _, rest = body.partition(b'\x00')
        if key.decode('latin-1', errors='replace') != wanted:
            continue
        try:
            if ctype == b'tEXt':
                return rest.decode('latin-1')
            if ctype == b'zTXt':
                return zlib.decompress(rest[1:]).decode('latin-1')
            compressed, rest = rest[0], rest[2:]
            _lang, _, rest = rest.partition(b'\x00')
            _translated, _, text = rest.partition(b'\x00')
            if compressed:
                text = zlib.decompress(text)
            return text.decode('utf-8', errors='replace')
        except (zlib.error, ValueError, IndexError):
            continue
    return None


def _find_prompt(data: bytes) -> Optional[Dict[str, Any]]:
    """The ComfyUI prompt (API JSON) stored anywhere in a file's bytes, or None."""
    if data[:8] == _PNG_SIGNATURE:
        text = _png_text_chunk(data, 'prompt')
        if text is not None:
            obj = _maybe_json(text)
            if _is_api_prompt(obj):
                return obj

    for match in _WRAPPED_RE.finditer(data):
        try:
            obj = _decode_json_at(data, match.start())
        except ValueError:
            continue
        if isinstance(obj, dict):
            prompt = _maybe_json(obj.get('prompt'))
            if _is_api_prompt(prompt):
                return prompt

    for hits, match in enumerate(_KEYED_RE.finditer(data)):
        if hits >= _MAX_HITS:
            break
        try:
            obj = _maybe_json(_decode_json_at(data, match.end()))
        except ValueError:
            continue
        if _is_api_prompt(obj):
            return obj
    return None


def _is_link(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and isinstance(value[1], int)


def _resolve(prompt: Dict[str, Any], value: Any, key: str, depth: int = 0) -> Any:
    """Follow a [node_id, slot] link back to the literal value that feeds it."""
    if not _is_link(value) or depth > 8:
        return value
    src = prompt.get(str(value[0]))
    if not isinstance(src, dict):
        return None
    ins = src.get('inputs', {})
    for k in (key, 'value', 'seed', 'noise_seed'):
        if k in ins:
            return _resolve(prompt, ins[k], k, depth + 1)
    return None


def _nodes(prompt: Dict[str, Any]):
    """Nodes in the order ComfyUI numbered them, so 'the first model' is stable."""
    def order(item):
        node_id = item[0]
        return (0, int(node_id)) if str(node_id).isdigit() else (1, str(node_id))
    return sorted(prompt.items(), key=order)


def model_from_prompt(prompt: Dict[str, Any]) -> Optional[str]:
    """
    The main model's file name, without folder or extension.

    A checkpoint or a UNET/diffusion model loader counts; LoRAs, CLIP and VAE
    do not. The first one in the workflow wins.
    """
    for _node_id, node in _nodes(prompt):
        ins = node.get('inputs', {})
        for key in ('ckpt_name', 'unet_name', 'model_name'):
            name = _resolve(prompt, ins.get(key), key)
            if isinstance(name, str) and name.strip():
                stem = name.replace('\\', '/').rsplit('/', 1)[-1]
                stem = re.sub(r'\.(safetensors|ckpt|pt|pth|bin|gguf|sft)$', '', stem, flags=re.IGNORECASE)
                return stem.strip()
    return None


def seed_from_prompt(prompt: Dict[str, Any]) -> Optional[int]:
    """The seed of the first sampler (KSampler, SamplerCustom, or the RandomNoise feeding one)."""
    for _node_id, node in _nodes(prompt):
        ctype = node.get('class_type', '')
        ins = node.get('inputs', {})
        if ctype.startswith('KSampler') or ctype in ('SamplerCustom', 'SamplerCustomAdvanced'):
            for key in ('seed', 'noise_seed', 'noise'):
                if key in ins:
                    value = _resolve(prompt, ins[key], key)
                    if isinstance(value, bool):
                        continue
                    if isinstance(value, int):
                        return value
                    if isinstance(value, float) and value.is_integer():
                        return int(value)
                    if isinstance(value, str) and value.strip().isdigit():
                        return int(value.strip())
    for _node_id, node in _nodes(prompt):
        ins = node.get('inputs', {})
        for key in ('noise_seed', 'seed'):
            value = ins.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
    return None


def read_model_and_seed(file_path: str) -> Tuple[Optional[str], Optional[int]]:
    """
    (model, seed) of a ComfyUI output file; each is None when it is not there

    Raises:
        MetadataMissing: When the file holds no ComfyUI prompt at all
        OSError: When the file cannot be read
    """
    with open(file_path, 'rb') as f:
        data = f.read()
    prompt = _find_prompt(data)
    if prompt is None:
        raise MetadataMissing("no ComfyUI metadata was found in the file")
    return model_from_prompt(prompt), seed_from_prompt(prompt)
