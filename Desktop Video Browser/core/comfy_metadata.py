"""
ComfyUI metadata parsing, copied from ComfyUI_Metadata_Viewer/comfyui_metadata_viewer.py (v1.4.0).

Pure Python, no Qt. The apps in this repo are self-contained, so this is a copy, not an import:
when the viewer's parser gains a fix worth having here, copy the changed function across.
Changes from the original: MetadataParser.load_raw() replaces parse_file() (this app hands the
parser metadata it has already pulled out of the video's tags), and the image/PNG/Explorer code
is left out.
"""

import json
import math
import re
from typing import Dict, List, Any, Optional, Tuple

# Input keys that carry prompt text on any node type (CLIPTextEncode, MiniMaxH3ImageToVideo, PromptCycler, ...)
PROMPT_INPUT_KEYS = (
    'prompt', 'text', 'positive', 'negative', 'positive_prompt', 'negative_prompt',
    'custom_prompts', 'string', 'text_positive', 'text_negative',
)

# Safe namespace for evaluating ComfyMathExpression nodes (used to resolve e.g. MiniMax frame counts)
_SAFE_MATH_FUNCS = {
    'max': max, 'min': min, 'round': round, 'abs': abs, 'int': int, 'float': float,
    'floor': math.floor, 'ceil': math.ceil, 'sqrt': math.sqrt, 'pow': pow,
}
_MATH_EXPR_ALLOWED_RE = re.compile(r'^[\w\s+\-*/%().,<>=!]+$')

# Prompt-section parsing (MiniMax H3 shot-list style prompts + generic "Label: text" prompts)
SHOT_MARKER_RE = re.compile(r'\[\s*(shot\s*\d+)[^\]]*\]', re.IGNORECASE)
SHOT_TIME_RE = re.compile(r'^\s*(?:at\s+)?(\d{1,2}:\d{2}(?:\.\d+)?)', re.IGNORECASE)
DIALOGUE_RE = re.compile(r'<d>(.*?)</d>', re.IGNORECASE | re.DOTALL)
SECTION_LABEL_RE = re.compile(
    r'(?<![\w<\[])'                                              # not glued to a word, tag or bracket
    r'((?:[a-z]+(?:_[a-z]+)+)'                                   # snake_case_key  (overall_soundscape)
    r'|(?:[A-Z][a-zA-Z]{1,20}(?:\s[A-Z]?[a-zA-Z]{1,20}){0,2}))'  # Capitalised label, 1-3 words (Camera, Sound Design)
    r':(?=\s|$)'                                                 # colon followed by whitespace/end
)


def _flatten_json_sections(obj: Any, prefix: str = '') -> List[Tuple[str, str]]:
    """Flatten a JSON-style prompt object into (label, text) pairs."""
    out: List[Tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            label = f"{prefix}{k}"
            if isinstance(v, (dict, list)):
                out.extend(_flatten_json_sections(v, label + '.'))
            else:
                out.append((label, str(v)))
    elif isinstance(obj, list):
        if all(not isinstance(i, (dict, list)) for i in obj):
            out.append((prefix.rstrip('.') or 'list', '\n'.join(str(i) for i in obj)))
        else:
            for i, item in enumerate(obj):
                out.extend(_flatten_json_sections(item, f"{prefix.rstrip('.')}[{i}]."))
    else:
        out.append((prefix.rstrip('.') or 'value', str(obj)))
    return out


def _split_labeled_chunks(body: str) -> List[Tuple[Optional[str], str]]:
    """Split text on 'Label:' markers. Returns [(None, leading_text), (label, text), ...]."""
    matches = list(SECTION_LABEL_RE.finditer(body))
    if not matches:
        return [(None, body)]
    chunks: List[Tuple[Optional[str], str]] = [(None, body[:matches[0].start()])]
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        chunks.append((m.group(1), body[m.end():end]))
    return chunks


def parse_prompt_sections(text: str) -> List[Tuple[str, str]]:
    """
    Break a prompt into labelled sections so the important parts are easy to read:
      - JSON prompts  -> one section per key (nested keys joined with '.')
      - [Shot N] At 00:04.000 ...  -> one section per shot, plus a 'Shot N · Dialogue' section for <d>...</d> lines
      - Camera: / overall_soundscape: / non_diegetic_music: / Any Label:  -> one section each
    Plain prompts with no markers come back as a single ('Prompt', text) section.
    """
    text = (text or '').strip()
    if not text:
        return []

    if text[0] in '{[':
        try:
            return _flatten_json_sections(json.loads(text))
        except Exception:
            pass

    segments: List[Tuple[str, str]] = []
    shots = list(SHOT_MARKER_RE.finditer(text))
    if shots:
        intro = text[:shots[0].start()].strip()
        if intro:
            segments.append(('Intro', intro))
        for i, m in enumerate(shots):
            end = shots[i + 1].start() if i + 1 < len(shots) else len(text)
            body = text[m.end():end].strip()
            label = re.sub(r'\s+', ' ', m.group(1)).title()
            tm = SHOT_TIME_RE.match(body)
            if tm:
                label += f" @ {tm.group(1)}"
                body = body[tm.end():].strip()
            segments.append((label, body))
    else:
        segments.append(('Prompt', text))

    sections: List[Tuple[str, str]] = []
    for seg_label, body in segments:
        for sub_label, chunk in _split_labeled_chunks(body):
            chunk = chunk.strip()
            if not chunk:
                continue
            label = sub_label if sub_label else seg_label
            sections.append((label, chunk))
            dialogue = [d.strip() for d in DIALOGUE_RE.findall(chunk) if d.strip()]
            if dialogue:
                sections.append((f"{label} · Dialogue", '\n'.join(dialogue)))
    return sections


# ---------------------------------------------------------------------- embedded-metadata readers
#
# ComfyUI writes the same two JSON blobs everywhere — `prompt` (API format) and `workflow` (UI format) —
# but each save node stores them differently:
#   PNG  (SaveImage)            tEXt / iTXt / zTXt chunks keyed "prompt" and "workflow"
#   WebP (SaveAnimatedWEBP)     EXIF ASCII tags holding "prompt:{…}" and "workflow:{…}"
#   MP4/MOV/MKV/WebM (VHS)      container comment holding {"prompt": …, "workflow": …}
#   FLAC/MP3/Opus (SaveAudio)   Vorbis comments / ID3 frames "prompt={…}", "workflow={…}"
# PNG chunks are parsed properly (zTXt is compressed, so a byte scan would miss it); everything else goes
# through `_scan_for_comfy_json`, which looks for those keys anywhere in the file and keeps only JSON that
# actually has the shape of a prompt or workflow. That scan is also the fallback for any other file type.

_JSON_DECODER = json.JSONDecoder()
_SCAN_WINDOW = 64 * 1024 * 1024          # max bytes decoded after a marker (metadata blobs are well under this)
_MAX_KEY_HITS = 20000                     # safety stop for pathological files; false matches cost ~microseconds
_WRAPPED_RE = re.compile(rb'\{\s*"prompt"\s*:')
_KEYED_RE = re.compile(rb'(prompt|workflow)(?:"?\s*[:=]\s*|\x00+|[\x00-\x1f"]{1,24})(?=[\{"])')


def _is_api_prompt(obj: Any) -> bool:
    return (isinstance(obj, dict) and bool(obj)
            and all(isinstance(v, dict) for v in obj.values())
            and any('class_type' in v for v in obj.values()))


def _is_ui_workflow(obj: Any) -> bool:
    return isinstance(obj, dict) and isinstance(obj.get('nodes'), list)


def _maybe_json(value: Any) -> Any:
    """ComfyUI sometimes double-encodes (a JSON string holding JSON); unwrap once."""
    if isinstance(value, str) and value[:1] in '{[':
        try:
            return json.loads(value)
        except Exception:
            return value
    return value


def _decode_json_at(data: bytes, start: int) -> Any:
    """
    Decode the JSON value starting at byte `start` (string-aware, keeps non-ASCII text intact).
    Starts with a small window and only widens it when the value runs off the end, so probing
    the many false "prompt" matches inside a large file stays cheap.
    """
    window = 16 * 1024
    while True:
        text = data[start:start + window].decode('utf-8', errors='replace')
        try:
            obj, _end = _JSON_DECODER.raw_decode(text)
            return obj
        except json.JSONDecodeError as e:
            # Ran off the end of the window (a real blob cut short) vs. garbage that fails early
            truncated = start + window < len(data) and (
                e.pos >= len(text) - 65536 or e.msg.startswith('Unterminated string'))
            if not truncated or window >= _SCAN_WINDOW:
                raise
            window *= 8


def _scan_for_comfy_json(data: bytes) -> Dict[str, Any]:
    """Find ComfyUI prompt/workflow JSON anywhere in raw bytes. Returns {} when there is none."""
    found: Dict[str, Any] = {}

    # 1. VHS style: one object {"prompt": …, "workflow": …}
    for m in _WRAPPED_RE.finditer(data):
        try:
            obj = _decode_json_at(data, m.start())
        except Exception:
            continue
        if isinstance(obj, dict) and _is_api_prompt(_maybe_json(obj.get('prompt'))):
            found.update(obj)
            break

    # 2. Keyed style: EXIF prompt:{…} / Vorbis workflow={…} / ID3 "prompt\0{…}" / "prompt": "{…}"
    hits = {'prompt': 0, 'workflow': 0}
    for m in _KEYED_RE.finditer(data):
        key = m.group(1).decode()
        if key in found or hits[key] >= _MAX_KEY_HITS:
            if all(k in found or hits[k] >= _MAX_KEY_HITS for k in hits):
                break
            continue
        hits[key] += 1
        try:
            obj = _maybe_json(_decode_json_at(data, m.end()))
        except Exception:
            continue
        if (key == 'prompt' and _is_api_prompt(obj)) or (key == 'workflow' and _is_ui_workflow(obj)):
            found[key] = obj

    # 3. A bare workflow/prompt JSON file with no key in front (saved .json, pasted .txt)
    if not found:
        head = data.lstrip()[:1]
        if head == b'{':
            try:
                obj = _decode_json_at(data, len(data) - len(data.lstrip()))
            except Exception:
                obj = None
            if _is_ui_workflow(obj):
                found['workflow'] = obj
            elif _is_api_prompt(obj):
                found['prompt'] = obj
    return found


class MetadataParser:
    """
    Parses ComfyUI workflow metadata and extracts relevant fields.

    Node inputs are read through `_take()`, which (a) resolves links to the node that
    feeds the value where possible and (b) records the (node, input) pair as "consumed".
    `get_other_settings()` then lists every literal input the dedicated extractors did
    not consume, so settings from unfamiliar node types are never silently dropped.
    """

    def __init__(self):
        self.raw_data: Dict = {}
        self.prompt_data: Dict = {}
        self.workflow_data: Dict = {}
        self.consumed: Dict[str, set] = {}
        self.container: Dict[str, Any] = {}   # width/height(/duration) from the file's own header; 'kind' = PNG, MP4…
        self.last_error: str = ''

    # ------------------------------------------------------------------ loading

    def load_raw(self, raw: Dict[str, Any], container: Optional[Dict[str, Any]] = None) -> bool:
        """Load metadata already pulled out of a file: {'prompt': ..., 'workflow': ...} (either may be missing)."""
        self.raw_data, self.prompt_data, self.workflow_data, self.consumed = raw or {}, {}, {}, {}
        self.container = container or {}
        self.last_error = ''
        if 'prompt' in self.raw_data:
            self.prompt_data = _maybe_json(self.raw_data['prompt'])
            if not isinstance(self.prompt_data, dict):
                self.prompt_data = {}
        elif _is_api_prompt(self.raw_data):
            self.prompt_data = self.raw_data
        if 'workflow' in self.raw_data:
            self.workflow_data = _maybe_json(self.raw_data['workflow'])
        elif _is_ui_workflow(self.raw_data):
            self.workflow_data = self.raw_data
        return bool(self.prompt_data or self.workflow_data)

    # ------------------------------------------------------------------ node helpers

    @staticmethod
    def _is_link(value: Any) -> bool:
        return isinstance(value, list) and len(value) == 2 and isinstance(value[0], (str, int)) and isinstance(value[1], int)

    def _nodes(self):
        return list(self.prompt_data.items())

    @staticmethod
    def _title(node: Dict, node_id: str = '') -> str:
        return node.get('_meta', {}).get('title') or node.get('class_type') or f"node {node_id}"

    def _mark(self, node_id: str, key: str):
        self.consumed.setdefault(str(node_id), set()).add(key)

    def _eval_math_expression(self, node_id: str, node: Dict, depth: int) -> Optional[Any]:
        """Evaluate a ComfyMathExpression node with a whitelisted namespace. Returns None if unsafe/unknown."""
        ins = node.get('inputs', {})
        expr = ins.get('expression')
        if not isinstance(expr, str) or not _MATH_EXPR_ALLOWED_RE.match(expr):
            return None
        names: Dict[str, Any] = {}
        for k, v in ins.items():
            name = k[7:] if k.startswith('values.') else (k if k in ('a', 'b', 'c') else None)
            if name is None:
                continue
            val = self._resolve(v, name, depth + 1)
            if not isinstance(val, (int, float)) or isinstance(val, bool):
                return None
            names[name] = val
        for ident in re.findall(r'[A-Za-z_]\w*', expr):
            if ident not in names and ident not in _SAFE_MATH_FUNCS:
                return None
        try:
            result = eval(expr, {'__builtins__': {}}, {**_SAFE_MATH_FUNCS, **names})  # noqa: S307 - whitelisted
        except Exception:
            return None
        for k in ins:
            self._mark(node_id, k)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return result

    def _resolve(self, value: Any, key: str = '', depth: int = 0) -> Any:
        """Follow a [node_id, slot] link back to a literal value when that is possible."""
        if not self._is_link(value) or depth > 8:
            return value
        src_id = str(value[0])
        src = self.prompt_data.get(src_id)
        if not isinstance(src, dict):
            return f"→ node {src_id}"
        ins = src.get('inputs', {})
        ctype = src.get('class_type', '')

        if ctype == 'ComfyMathExpression':
            result = self._eval_math_expression(src_id, src, depth)
            if result is not None:
                return result

        for k in (key, 'value'):
            if k and k in ins and not self._is_link(ins[k]):
                self._mark(src_id, k)
                return ins[k]

        if key in PROMPT_INPUT_KEYS:
            for k in PROMPT_INPUT_KEYS:
                if isinstance(ins.get(k), str) and ins[k].strip():
                    self._mark(src_id, k)
                    return ins[k]

        if key and key in ins and self._is_link(ins[key]):
            return self._resolve(ins[key], key, depth + 1)

        return f"→ {self._title(src, src_id)} [{src_id}]"

    def _take(self, node_id: str, key: str, default: Any = 'N/A') -> Any:
        """Read one input of a node, resolving links and marking it consumed."""
        node = self.prompt_data.get(str(node_id), {})
        ins = node.get('inputs', {})
        if key not in ins:
            return default
        self._mark(node_id, key)
        return self._resolve(ins[key], key)

    def _link_source(self, node_id: str, key: str):
        """Return (src_id, src_node) for a link input, or (None, None)."""
        ins = self.prompt_data.get(str(node_id), {}).get('inputs', {})
        value = ins.get(key)
        if not self._is_link(value):
            return None, None
        src_id = str(value[0])
        src = self.prompt_data.get(src_id)
        return (src_id, src) if isinstance(src, dict) else (None, None)

    def get_nodes_by_type(self, class_type: str) -> List[Dict]:
        nodes = []
        for node_id, node_data in self._nodes():
            if node_data.get('class_type') == class_type:
                node_data['_node_id'] = node_id
                nodes.append(node_data)
        return nodes

    # ------------------------------------------------------------------ prompts

    def get_prompt_entries(self) -> List[Dict[str, Any]]:
        """
        Every prompt-like text input in the workflow (CLIPTextEncode.text, MiniMaxH3ImageToVideo.prompt,
        PromptCycler.custom_prompts, ...). Literal strings are collected first, then links are resolved,
        and duplicate texts are dropped so a prompt fed through several nodes only appears once.
        """
        entries: List[Dict[str, Any]] = []
        seen_texts: set = set()

        def add(node_id, node, key, text):
            norm = text.strip()
            if not norm or norm in seen_texts:
                return
            seen_texts.add(norm)
            title = self._title(node, node_id)
            polarity = 'negative' if ('negative' in key.lower() or 'negative' in title.lower()) else 'positive'
            entries.append({
                'node_id': node_id, 'class_type': node.get('class_type', ''), 'title': title,
                'key': key, 'text': text, 'polarity': polarity,
            })

        for want_links in (False, True):
            for node_id, node in self._nodes():
                ins = node.get('inputs', {})
                for key in PROMPT_INPUT_KEYS:
                    if key not in ins:
                        continue
                    raw = ins[key]
                    if not want_links and isinstance(raw, str):
                        self._mark(node_id, key)
                        add(node_id, node, key, raw)
                    elif want_links and self._is_link(raw):
                        text = self._resolve(raw, key)
                        if isinstance(text, str) and not text.startswith('→ '):
                            add(node_id, node, key, text)
        return entries

    def get_positive_prompts(self) -> List[str]:
        return [e['text'] for e in self.get_prompt_entries() if e['polarity'] == 'positive']

    def get_negative_prompts(self) -> List[str]:
        return [e['text'] for e in self.get_prompt_entries() if e['polarity'] == 'negative']

    def get_prompt_sections(self) -> List[Dict[str, Any]]:
        """Prompt entries broken into labelled sections (see parse_prompt_sections)."""
        rows = []
        for e in self.get_prompt_entries():
            source = f"{e['title']} [{e['node_id']}] · {e['key']} ({e['polarity']})"
            for label, content in parse_prompt_sections(e['text']):
                rows.append({'source': source, 'section': label, 'content': content, 'polarity': e['polarity']})
        return rows

    # ------------------------------------------------------------------ video / models / sampler

    def get_video_settings(self) -> Dict:
        settings: Dict[str, Any] = {}
        for node_id, node in self._nodes():
            ctype = node.get('class_type', '')
            ins = node.get('inputs', {})
            # WanImageToVideo, MiniMaxH3ImageToVideo, *TextToVideo, EmptyHunyuanLatentVideo, ...
            if ctype.endswith('ToVideo') or ctype.endswith('LatentVideo'):
                for key in ('width', 'height', 'length', 'batch_size'):
                    if key in ins:
                        settings[key] = self._take(node_id, key)
        for node_id, node in self._nodes():
            # Image workflows: EmptyLatentImage, EmptySD3LatentImage, EmptyFlux2LatentImage, ...
            if node.get('class_type', '').endswith('LatentImage'):
                ins = node.get('inputs', {})
                for key in ('width', 'height', 'batch_size'):
                    if key in ins and not isinstance(settings.get(key), (int, float)):
                        settings[key] = self._take(node_id, key)
            elif node.get('class_type') in ('SaveImage', 'SaveAnimatedWEBP', 'SaveAnimatedPNG', 'SaveAudio'):
                if 'filename_prefix' in node.get('inputs', {}) and 'filename_prefix' not in settings:
                    settings['filename_prefix'] = self._take(node_id, 'filename_prefix')
        for node_id, node in self._nodes():
            if node.get('class_type') == 'VHS_VideoCombine':
                for key in ('frame_rate', 'filename_prefix', 'format', 'crf', 'pix_fmt', 'loop_count'):
                    settings[key] = self._take(node_id, key)
                src_id, src = self._link_source(node_id, 'audio')
                settings['has_audio'] = f"Yes — {self._title(src, src_id)} [{src_id}]" if src else 'No'
        for node_id, node in self._nodes():
            if node.get('class_type') in ('ImageResizeKJv2', 'ImageScale', 'ImageResize+'):
                ins = node.get('inputs', {})
                for key in ('width', 'height'):
                    if not isinstance(settings.get(key), int) and key in ins:
                        settings[key] = self._take(node_id, key)
                if 'upscale_method' in ins:
                    settings['upscale_method'] = self._take(node_id, 'upscale_method')
                if 'keep_proportion' in ins:
                    settings['keep_proportion'] = self._take(node_id, 'keep_proportion')

        length, fps = settings.get('length'), settings.get('frame_rate')
        if isinstance(length, (int, float)) and isinstance(fps, (int, float)) and fps:
            settings['duration_s'] = round(length / fps, 2)

        # Fall back to the file's own header for anything the workflow only had links for
        if self.container:
            kind = self.container.get('kind', 'file')
            for key in ('width', 'height'):
                if key in self.container and not isinstance(settings.get(key), (int, float)):
                    workflow_val = settings.get(key)
                    settings[key] = (f"{self.container[key]} (from {kind} header; workflow: {workflow_val})"
                                     if workflow_val is not None else f"{self.container[key]} (from {kind} header)")
            if 'duration_s' not in settings and 'duration_s' in self.container:
                settings['duration_s'] = f"{self.container['duration_s']} (from {kind} header)"
            parts = [kind]
            if 'width' in self.container and 'height' in self.container:
                parts.append(f"{self.container['width']}×{self.container['height']}")
            if 'duration_s' in self.container:
                parts.append(f"{self.container['duration_s']} s")
            settings['file_header'] = ', '.join(parts)
        return settings

    def get_models(self) -> Dict[str, List[Dict]]:
        models: Dict[str, List[Dict]] = {'clip': [], 'vae': [], 'unet': [], 'lora': []}
        for node_id, node in self._nodes():
            ins = node.get('inputs', {})
            if 'clip_name' in ins:
                models['clip'].append({'name': self._take(node_id, 'clip_name'),
                                       'type': self._take(node_id, 'type'),
                                       'device': self._take(node_id, 'device')})
            for key in ('clip_name1', 'clip_name2', 'clip_name3'):
                if key in ins:
                    models['clip'].append({'name': self._take(node_id, key),
                                           'type': self._take(node_id, 'type'),
                                           'device': self._take(node_id, 'device')})
            if 'vae_name' in ins:
                models['vae'].append({'name': self._take(node_id, 'vae_name')})
            if 'unet_name' in ins:
                models['unet'].append({'name': self._take(node_id, 'unet_name'),
                                       'weight_dtype': self._take(node_id, 'weight_dtype')})
            if 'ckpt_name' in ins:
                models['unet'].append({'name': self._take(node_id, 'ckpt_name'), 'weight_dtype': 'checkpoint'})
            if 'lora_name' in ins:
                strength = self._take(node_id, 'strength_model', None)
                if strength is None:
                    strength = self._take(node_id, 'strength', 'N/A')
                models['lora'].append({'name': self._take(node_id, 'lora_name'), 'strength': strength,
                                       'title': self._title(node, node_id)})
        return models

    def get_sampler_settings(self) -> List[Dict]:
        samplers = []
        for node_id, node in self._nodes():
            ctype = node.get('class_type', '')
            ins = node.get('inputs', {})
            title = self._title(node, node_id)
            if ctype.startswith('KSampler') and 'steps' in ins:
                samplers.append({
                    'title': title,
                    'steps': self._take(node_id, 'steps'),
                    'cfg': self._take(node_id, 'cfg'),
                    'sampler_name': self._take(node_id, 'sampler_name'),
                    'scheduler': self._take(node_id, 'scheduler'),
                    'noise_seed': self._take(node_id, 'noise_seed') if 'noise_seed' in ins else self._take(node_id, 'seed'),
                    'add_noise': self._take(node_id, 'add_noise'),
                    'start_at_step': self._take(node_id, 'start_at_step'),
                    'end_at_step': self._take(node_id, 'end_at_step'),
                    'denoise': self._take(node_id, 'denoise'),
                })
            elif ctype in ('SamplerCustomAdvanced', 'SamplerCustom'):
                row = {'title': title, 'steps': 'N/A', 'cfg': 'N/A', 'sampler_name': 'N/A', 'scheduler': 'N/A',
                       'noise_seed': 'N/A', 'add_noise': self._take(node_id, 'add_noise'),
                       'start_at_step': 'N/A', 'end_at_step': 'N/A', 'denoise': 'N/A'}
                # seed: literal on SamplerCustom, or from the RandomNoise node feeding SamplerCustomAdvanced
                if 'noise_seed' in ins:
                    row['noise_seed'] = self._take(node_id, 'noise_seed')
                else:
                    src_id, src = self._link_source(node_id, 'noise')
                    if src:
                        row['noise_seed'] = self._take(src_id, 'noise_seed')
                # cfg: literal, or from a CFGGuider; BasicGuider has no CFG
                if 'cfg' in ins:
                    row['cfg'] = self._take(node_id, 'cfg')
                else:
                    src_id, src = self._link_source(node_id, 'guider')
                    if src:
                        row['cfg'] = self._take(src_id, 'cfg', f"N/A ({self._title(src, src_id)})")
                # sampler: KSamplerSelect name, or the custom sampler node's title (e.g. MiniMax-H3 Turbo Sampler)
                src_id, src = self._link_source(node_id, 'sampler')
                if src:
                    row['sampler_name'] = self._take(src_id, 'sampler_name', self._title(src, src_id))
                # sigmas: BasicScheduler & friends carry scheduler / steps / denoise
                src_id, src = self._link_source(node_id, 'sigmas')
                if src:
                    row['scheduler'] = self._take(src_id, 'scheduler', self._title(src, src_id))
                    row['steps'] = self._take(src_id, 'steps')
                    row['denoise'] = self._take(src_id, 'denoise')
                samplers.append(row)
        return samplers

    def get_input_images(self) -> List[str]:
        images = []
        for node_id, node in self._nodes():
            ctype = node.get('class_type', '')
            ins = node.get('inputs', {})
            if ctype == 'LoadImage' and isinstance(ins.get('image'), str):
                images.append(self._take(node_id, 'image'))
            elif ctype in ('LoadVideo', 'VHS_LoadVideo') and isinstance(ins.get('video'), str):
                images.append(f"[video] {self._take(node_id, 'video')}")
            elif ctype == 'LoadAudio' and isinstance(ins.get('audio'), str):
                images.append(f"[audio] {self._take(node_id, 'audio')}")
        return images

    def get_model_sampling_settings(self) -> List[Dict]:
        settings = []
        for node_id, node in self._nodes():
            ctype = node.get('class_type', '')
            if not ctype.startswith('ModelSampling'):
                continue
            ins = node.get('inputs', {})
            if 'shift' in ins:
                shift = self._take(node_id, 'shift')
            else:
                parts = [f"{k}={self._take(node_id, k)}" for k, v in ins.items() if not self._is_link(v)]
                shift = ', '.join(parts) if parts else 'N/A'
            settings.append({'title': self._title(node, node_id), 'shift': shift})
        return settings

    # ------------------------------------------------------------------ everything else

    def get_other_settings(self) -> List[Dict[str, Any]]:
        """
        Literal inputs that none of the dedicated extractors consumed, grouped per node.
        Each item: {'node_id', 'class_type', 'title', 'settings': [(key, value), ...], 'covered': bool}
        `covered` is True when the node contributed something to another tab (so an empty
        settings list there just means "fully shown elsewhere").
        """
        # Run every extractor so `consumed` is complete
        self.get_video_settings()
        self.get_prompt_entries()
        self.get_models()
        self.get_sampler_settings()
        self.get_input_images()
        self.get_model_sampling_settings()

        rows = []
        for node_id, node in self._nodes():
            ins = node.get('inputs', {})
            used = self.consumed.get(str(node_id), set())
            leftovers = [(k, v) for k, v in ins.items() if not self._is_link(v) and k not in used]
            rows.append({
                'node_id': node_id,
                'class_type': node.get('class_type', ''),
                'title': self._title(node, node_id),
                'settings': leftovers,
                'covered': bool(used),
            })
        return rows
