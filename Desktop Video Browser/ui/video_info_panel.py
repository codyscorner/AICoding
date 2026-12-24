"""
Info pane: properties, prompt and workflow settings of the selected video.

Two sources are combined:
  * the player's own metadata (Qt/FFmpeg): resolution, codecs, bitrates, duration, and the
    Title/Comment/Description tags of any container format;
  * core.video_tags on a worker thread: every MP4 text tag (including ComfyUI's custom
    "prompt"/"workflow" keys that Qt does not expose) and the ComfyUI workflow itself.
Either can arrive first; the pane re-renders whenever one does.
"""

import datetime
import html
import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Qt, QThreadPool, QTimer, Signal
from PySide6.QtMultimedia import QMediaMetaData
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QTabWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core.comfy_metadata import MetadataParser
from core.video_tags import comfy_from_text, read_video_metadata, tag_label

K = QMediaMetaData.Key

# Qt keys that describe the streams; everything else Qt reports is a text tag.
_TECH_KEYS = {
    K.FileFormat, K.Duration, K.Resolution, K.VideoCodec, K.VideoFrameRate, K.VideoBitRate,
    K.AudioCodec, K.AudioBitRate, K.HasHdrContent, K.Orientation, K.MediaType,
    K.ThumbnailImage, K.CoverArtImage,
}
# FFmpeg housekeeping tags that say nothing about the video itself.
_HIDDEN_TAGS = {'major_brand', 'minor_version', 'compatible_brands'}
# Tags whose text is a prompt or a description, shown on the Prompt tab for non-ComfyUI videos.
_PROMPT_TAG_LABELS = ('Title', 'Description', 'Long description', 'Comment', 'Synopsis', 'Keywords', 'Information')

_VIDEO_SETTING_LABELS = {
    'width': 'Width', 'height': 'Height', 'length': 'Length (frames)', 'batch_size': 'Batch size',
    'frame_rate': 'Frame rate', 'duration_s': 'Duration (s)', 'filename_prefix': 'Filename prefix',
    'format': 'Format', 'crf': 'CRF', 'pix_fmt': 'Pixel format', 'loop_count': 'Loop count',
    'has_audio': 'Audio', 'upscale_method': 'Upscale method', 'keep_proportion': 'Keep proportion',
}
_SAMPLER_LABELS = (
    ('noise_seed', 'Seed'), ('steps', 'Steps'), ('cfg', 'CFG'), ('sampler_name', 'Sampler'),
    ('scheduler', 'Scheduler'), ('denoise', 'Denoise'), ('add_noise', 'Add noise'),
    ('start_at_step', 'Start at step'), ('end_at_step', 'End at step'),
)

TAB_PROMPT, TAB_SETTINGS, TAB_PROPERTIES, TAB_RAW = range(4)


def _fmt_bytes(n_bytes: int) -> str:
    size = float(n_bytes)
    for unit in ('bytes', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024 or unit == 'TB':
            return f"{n_bytes:,} bytes" if unit == 'bytes' else f"{size:.1f} {unit} ({n_bytes:,} bytes)"
        size /= 1024
    return f"{n_bytes:,} bytes"


def _fmt_duration(ms: int) -> str:
    total = ms / 1000
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02}:{s:05.2f}" if h >= 1 else f"{int(m)}:{s:05.2f}"


def _fmt_time(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')


def _fmt_value(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _aspect(width: int, height: int) -> str:
    if not width or not height:
        return ''
    g = math.gcd(width, height)
    w, h = width // g, height // g
    return f"{w}:{h}" if w <= 32 and h <= 32 else f"{width / height:.3f}:1"


def _is_set(value: Any) -> bool:
    return value not in (None, '', 'N/A') and not (isinstance(value, str) and value.startswith('N/A'))


class _LoaderSignals(QObject):
    loaded = Signal(str, object)


class VideoInfoPanel(QWidget):
    def __init__(self):
        super().__init__()
        self._path: Optional[str] = None
        self._media: Dict[Any, str] = {}        # Qt metadata key -> text
        self._duration_ms = 0
        self._meta: Optional[Dict[str, Any]] = None   # read_video_metadata() result for _path
        self._loading_path: Optional[str] = None
        self._parser = MetadataParser()
        self._copy_prompt_text = ''
        self._save_payload: Optional[Tuple[str, Any]] = None   # (kind, json obj) for "Save Workflow"

        self._signals = _LoaderSignals()
        self._signals.loaded.connect(self._on_loaded)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        self.title_label = QLabel("No video selected")
        self.title_label.setWordWrap(True)
        self.title_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.title_label.setStyleSheet("font-weight: bold; padding: 2px;")
        layout.addWidget(self.title_label)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        # --- Prompt ---
        prompt_tab = QWidget()
        pl = QVBoxLayout(prompt_tab)
        pl.setContentsMargins(4, 4, 4, 4)
        self.prompt_view = QTextBrowser()
        self.prompt_view.setOpenLinks(False)
        pl.addWidget(self.prompt_view, 1)
        prow = QHBoxLayout()
        self.copy_prompt_btn = QPushButton("Copy Prompt")
        self.copy_prompt_btn.clicked.connect(self._copy_prompt)
        prow.addWidget(self.copy_prompt_btn)
        prow.addStretch()
        pl.addLayout(prow)
        self.tabs.addTab(prompt_tab, "Prompt")

        # --- Settings / Properties ---
        self.settings_tree = self._make_tree()
        self.tabs.addTab(self.settings_tree, "Settings")
        self.properties_tree = self._make_tree()
        self.tabs.addTab(self.properties_tree, "Properties")

        # --- Raw ---
        raw_tab = QWidget()
        rl = QVBoxLayout(raw_tab)
        rl.setContentsMargins(4, 4, 4, 4)
        self.raw_view = QPlainTextEdit()
        self.raw_view.setReadOnly(True)
        self.raw_view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.raw_view.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
        rl.addWidget(self.raw_view, 1)
        rrow = QHBoxLayout()
        self.copy_raw_btn = QPushButton("Copy All")
        self.copy_raw_btn.clicked.connect(self._copy_raw)
        rrow.addWidget(self.copy_raw_btn)
        self.save_workflow_btn = QPushButton("Save Workflow...")
        self.save_workflow_btn.setToolTip("Save the ComfyUI workflow as a .json file you can drop into ComfyUI")
        self.save_workflow_btn.clicked.connect(self._save_workflow)
        rrow.addWidget(self.save_workflow_btn)
        rrow.addStretch()
        rl.addLayout(rrow)
        self.tabs.addTab(raw_tab, "Raw")

        self.clear()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def clear(self) -> None:
        self._path = None
        self._media = {}
        self._duration_ms = 0
        self._meta = None
        self.title_label.setText("No video selected")
        self.prompt_view.setHtml(self._note_html("Select a video to see its prompt, settings and properties."))
        self.settings_tree.clear()
        self.properties_tree.clear()
        self.raw_view.clear()
        self._copy_prompt_text = ''
        self._save_payload = None
        self.copy_prompt_btn.setEnabled(False)
        self.copy_raw_btn.setEnabled(False)
        self.save_workflow_btn.setEnabled(False)

    def show_file(self, path: str) -> None:
        if path != self._path:
            self._path = path
            self._media = {}
            self._duration_ms = 0
            self._meta = None
        self.title_label.setText(os.path.basename(path))
        self._render()
        if self.isVisible():
            self._start_load()

    def set_media_info(self, path: str, media: Dict[Any, str], duration_ms: int) -> None:
        """Metadata from the player for `path` (ignored if the selection has moved on)."""
        if path != self._path:
            return
        self._media = dict(media)
        self._duration_ms = duration_ms
        self._render()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Reading is skipped while the pane is hidden; catch up when it is shown again.
        if self._path and self._meta is None:
            self._start_load()

    # ------------------------------------------------------------------
    # Background read
    # ------------------------------------------------------------------

    def _start_load(self) -> None:
        path = self._path
        if not path or path == self._loading_path:
            return
        self._loading_path = path
        signals = self._signals
        QThreadPool.globalInstance().start(lambda: signals.loaded.emit(path, read_video_metadata(path)))

    def _on_loaded(self, path: str, meta: Dict[str, Any]) -> None:
        if path == self._loading_path:
            self._loading_path = None
        if path != self._path:
            return
        self._meta = meta
        self._render()

    # ------------------------------------------------------------------
    # Gathering
    # ------------------------------------------------------------------

    def _tags(self) -> List[Tuple[str, str]]:
        """(label, text) tag pairs: MP4 tags when the file has them, else the tags Qt reports."""
        tags: List[Tuple[str, str]] = []
        if self._meta and self._meta.get('tags'):
            for key, text in self._meta['tags']:
                if key.lower() not in _HIDDEN_TAGS:
                    tags.append((key, text))
            return tags
        for key, text in self._media.items():
            if key not in _TECH_KEYS:
                tags.append((QMediaMetaData.metaDataKeyToString(key), text))
        return tags

    def _comfy(self) -> Tuple[Dict[str, Any], set]:
        """ComfyUI data and the tag keys that held it. Falls back to Qt's Comment/Description text."""
        if self._meta and self._meta.get('comfy'):
            return self._meta['comfy'], set(self._meta.get('comfy_tags') or ())
        for key in (K.Comment, K.Description):
            found = comfy_from_text('', self._media.get(key, ''))
            if found:
                return found, {QMediaMetaData.metaDataKeyToString(key)}
        return {}, set()

    def _container_info(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {}
        res = self._media.get(K.Resolution, '')
        if ' x ' in res:
            w, _, h = res.partition(' x ')
            if w.strip().isdigit() and h.strip().isdigit():
                info['width'], info['height'] = int(w), int(h)
        if self._duration_ms:
            info['duration_s'] = round(self._duration_ms / 1000, 2)
        if info:
            info['kind'] = self._media.get(K.FileFormat) or 'file'
        return info

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _render(self) -> None:
        if not self._path:
            return
        tags = self._tags()
        comfy, comfy_keys = self._comfy()
        has_comfy = bool(comfy) and self._parser.load_raw(comfy, self._container_info())
        loading = self._meta is None

        self._render_prompt(tags, comfy_keys, has_comfy, loading)
        self._render_settings(has_comfy, loading)
        self._render_properties(tags, comfy_keys, has_comfy)
        self._render_raw(tags, comfy_keys, has_comfy)

    # --- Prompt tab ---

    @staticmethod
    def _note_html(text: str) -> str:
        return f'<p style="color:#888;">{html.escape(text)}</p>'

    @staticmethod
    def _text_html(text: str) -> str:
        return ('<div style="white-space: pre-wrap; margin: 2px 0 10px 0;">'
                f'{html.escape(text.strip())}</div>')

    def _prompt_entry_html(self, heading: str, text: str, colour: str) -> str:
        # Shown exactly as written: splitting into [Shot N] sections misreads prompts that
        # mention a shot mid-sentence, e.g. Video Creator's "<Picture 1> (from [Shot 1])".
        return (f'<p style="color:{colour}; font-weight:bold; margin:6px 0 2px 0;">{html.escape(heading)}</p>'
                + self._text_html(text))

    def _summary_line(self) -> str:
        parts: List[str] = []
        samplers = self._parser.get_sampler_settings()
        if samplers:
            s = samplers[0]
            if _is_set(s.get('noise_seed')):
                parts.append(f"Seed {_fmt_value(s['noise_seed'])}")
            if _is_set(s.get('steps')):
                parts.append(f"{_fmt_value(s['steps'])} steps")
            if _is_set(s.get('cfg')):
                parts.append(f"CFG {_fmt_value(s['cfg'])}")
            if _is_set(s.get('sampler_name')):
                parts.append(_fmt_value(s['sampler_name']))
        video = self._parser.get_video_settings()
        if isinstance(video.get('length'), (int, float)) and isinstance(video.get('frame_rate'), (int, float)):
            parts.append(f"{_fmt_value(video['length'])} frames @ {_fmt_value(video['frame_rate'])} fps")
        loras = self._parser.get_models().get('lora', [])
        if loras:
            parts.append(f"{len(loras)} LoRA" + ('s' if len(loras) != 1 else ''))
        return ' · '.join(parts)

    def _render_prompt(self, tags, comfy_keys, has_comfy: bool, loading: bool) -> None:
        blocks: List[str] = []
        copy_parts: List[str] = []
        if has_comfy:
            entries = self._parser.get_prompt_entries()
            summary = self._summary_line()
            if summary:
                blocks.append(f'<p style="color:#bbb; margin:0 0 6px 0;">{html.escape(summary)}</p>')
            positives = [e for e in entries if e['polarity'] == 'positive']
            negatives = [e for e in entries if e['polarity'] == 'negative']
            for e in positives:
                heading = "Prompt" if len(positives) == 1 else f"Prompt — {e['title']}"
                blocks.append(self._prompt_entry_html(heading, e['text'], '#7fb2ff'))
                copy_parts.append(e['text'].strip())
            for e in negatives:
                heading = "Negative prompt" if len(negatives) == 1 else f"Negative prompt — {e['title']}"
                blocks.append(self._prompt_entry_html(heading, e['text'], '#ff8f8f'))
            if not entries:
                blocks.append(self._note_html("This video has a ComfyUI workflow but no prompt text in it. "
                                              "See the Settings tab."))
        # Plain-text tags (other generators put the prompt in Comment / Description)
        plain = [text.strip() for key, text in tags if key not in comfy_keys and text.strip()]
        shown: set = set()
        for label in _PROMPT_TAG_LABELS:
            for key, text in tags:
                if key in comfy_keys or tag_label(key) != label or not text.strip():
                    continue
                if text.strip()[:1] in '{[' and comfy_from_text(key, text):
                    continue
                body = text.strip()
                # Skip repeats, and copies cut short by a tag length limit (e.g. a 255-char QuickTime
                # comment next to the full one in another tag)
                if body in shown or any(len(o) > len(body) and o.startswith(body) for o in plain):
                    continue
                shown.add(body)
                blocks.append(f'<p style="color:#7fb2ff; font-weight:bold; margin:6px 0 2px 0;">'
                              f'{html.escape(label)}</p>')
                blocks.append(self._text_html(text))
                if label != 'Title' and not has_comfy:
                    copy_parts.append(text.strip())
        if not blocks:
            blocks.append(self._note_html("Reading file..." if loading else
                                          "No prompt, comment or description is stored in this video."))
        scroll = self.prompt_view.verticalScrollBar().value()
        self.prompt_view.setHtml(''.join(blocks))
        self.prompt_view.verticalScrollBar().setValue(scroll)
        self._copy_prompt_text = '\n\n'.join(copy_parts)
        self.copy_prompt_btn.setEnabled(bool(self._copy_prompt_text))

    # --- Trees ---

    def _make_tree(self) -> QTreeWidget:
        tree = QTreeWidget()
        tree.setColumnCount(2)
        tree.setHeaderLabels(["Setting", "Value"])
        tree.setRootIsDecorated(True)
        tree.setUniformRowHeights(True)
        tree.setAlternatingRowColors(False)
        tree.setWordWrap(False)
        tree.header().setStretchLastSection(True)
        tree.setColumnWidth(0, 160)
        tree.setContextMenuPolicy(Qt.CustomContextMenu)
        tree.customContextMenuRequested.connect(lambda pos, t=tree: self._tree_menu(t, pos))
        return tree

    @staticmethod
    def _group(tree: QTreeWidget, title: str, rows: List[Tuple[str, Any]], expanded: bool = True):
        rows = [(k, v) for k, v in rows if _is_set(v)]
        if not rows:
            return None
        group = QTreeWidgetItem(tree, [title])
        font = group.font(0)
        font.setBold(True)
        group.setFont(0, font)
        group.setFirstColumnSpanned(True)
        for key, value in rows:
            text = _fmt_value(value)
            shown = text if len(text) <= 300 else text[:300] + '…'
            item = QTreeWidgetItem(group, [key, shown.replace('\n', ' ⏎ ')])
            item.setData(1, Qt.UserRole, text)
            item.setToolTip(1, text if len(text) <= 2000 else text[:2000] + '…')
        group.setExpanded(expanded)
        return group

    @staticmethod
    def _keep_state(tree: QTreeWidget):
        """Remember which groups are open and the scroll position, so re-renders don't jump."""
        expanded = {tree.topLevelItem(i).text(0): tree.topLevelItem(i).isExpanded()
                    for i in range(tree.topLevelItemCount())}
        return expanded, tree.verticalScrollBar().value()

    @staticmethod
    def _restore_state(tree: QTreeWidget, state) -> None:
        expanded, scroll = state
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            if item.text(0) in expanded:
                item.setExpanded(expanded[item.text(0)])
        tree.verticalScrollBar().setValue(scroll)

    @staticmethod
    def _fit_first_column(tree: QTreeWidget) -> None:
        """Width of the Setting column = its longest label (group titles span both columns), capped."""
        fm = tree.fontMetrics()
        widest = 0

        def walk(item, depth):
            nonlocal widest
            for i in range(item.childCount()):
                child = item.child(i)
                if not child.isFirstColumnSpanned():
                    widest = max(widest, fm.horizontalAdvance(child.text(0)) + tree.indentation() * (depth + 1))
                walk(child, depth + 1)

        walk(tree.invisibleRootItem(), 0)
        if widest:
            tree.setColumnWidth(0, min(widest + 24, max(160, int(tree.viewport().width() * 0.5))))

    def _note_item(self, tree: QTreeWidget, text: str) -> None:
        item = QTreeWidgetItem(tree, [text])
        item.setFirstColumnSpanned(True)
        item.setForeground(0, Qt.gray)

    def _render_settings(self, has_comfy: bool, loading: bool) -> None:
        tree = self.settings_tree
        state = self._keep_state(tree)
        same_file = tree.property('path') == self._path
        tree.clear()
        tree.setProperty('path', self._path)
        if not has_comfy:
            self._note_item(tree, "Reading file..." if loading else "No ComfyUI workflow in this video.")
            return
        p = self._parser
        video = p.get_video_settings()
        self._group(tree, "Video", [(_VIDEO_SETTING_LABELS.get(k, k), v) for k, v in video.items()
                                    if k != 'file_header'])
        samplers = p.get_sampler_settings()
        for i, s in enumerate(samplers):
            title = "Sampler" if len(samplers) == 1 else f"Sampler — {s.get('title', i + 1)}"
            self._group(tree, title, [(label, s.get(key)) for key, label in _SAMPLER_LABELS])
        models = p.get_models()
        model_rows: List[Tuple[str, Any]] = []
        for m in models.get('unet', []):
            model_rows.append(("Checkpoint" if m.get('weight_dtype') == 'checkpoint' else "Diffusion model",
                               m.get('name')))
        for m in models.get('clip', []):
            model_rows.append(("Text encoder", m.get('name')))
        for m in models.get('vae', []):
            model_rows.append(("VAE", m.get('name')))
        self._group(tree, "Models", model_rows)
        self._group(tree, "LoRAs", [("LoRA", f"{_fmt_value(m.get('name'))}  (strength {_fmt_value(m.get('strength'))})")
                                    for m in models.get('lora', [])])
        self._group(tree, "Model sampling", [(m['title'], m['shift']) for m in p.get_model_sampling_settings()])
        self._group(tree, "Inputs", [("Input", name) for name in p.get_input_images()])
        others = [r for r in p.get_other_settings() if r['settings']]
        if others:
            parent = QTreeWidgetItem(tree, [f"Other node settings ({len(others)} nodes)"])
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            parent.setFirstColumnSpanned(True)
            for r in others:
                node = QTreeWidgetItem(parent, [f"{r['title']} [{r['node_id']}]"])
                node.setFirstColumnSpanned(True)
                node.setToolTip(0, r['class_type'])
                for key, value in r['settings']:
                    text = _fmt_value(value)
                    item = QTreeWidgetItem(node, [key, text[:300].replace('\n', ' ⏎ ')])
                    item.setData(1, Qt.UserRole, text)
                    item.setToolTip(1, text[:2000])
            parent.setExpanded(False)
        self._fit_first_column(tree)
        if same_file:
            self._restore_state(tree, state)

    def _render_properties(self, tags, comfy_keys, has_comfy: bool) -> None:
        tree = self.properties_tree
        state = self._keep_state(tree)
        same_file = tree.property('path') == self._path
        tree.clear()
        tree.setProperty('path', self._path)
        path = self._path
        m = self._media

        file_rows: List[Tuple[str, Any]] = [("Name", os.path.basename(path)), ("Folder", os.path.dirname(path))]
        try:
            st = os.stat(path)
            file_rows += [("Size", _fmt_bytes(st.st_size)), ("Modified", _fmt_time(st.st_mtime)),
                          ("Created", _fmt_time(st.st_ctime))]
        except OSError:
            file_rows.append(("Size", "file not found"))
        self._group(tree, "File", file_rows)

        res = m.get(K.Resolution, '')
        info = self._container_info()
        if 'width' in info:
            ratio = _aspect(info['width'], info['height'])
            res = f"{info['width']} × {info['height']}" + (f"  ({ratio})" if ratio else '')
        fps = m.get(K.VideoFrameRate, '')
        frames = ''
        try:
            if fps and self._duration_ms:
                frames = f"≈ {round(float(fps) * self._duration_ms / 1000):,}"
        except ValueError:
            pass
        video_rows = [
            ("Container", m.get(K.FileFormat)),
            ("Duration", _fmt_duration(self._duration_ms) if self._duration_ms else ''),
            ("Resolution", res),
            ("Video codec", m.get(K.VideoCodec)),
            ("Frame rate", f"{fps} fps" if fps else ''),
            ("Frames", frames),
            ("Video bitrate", self._kbps(m.get(K.VideoBitRate))),
            ("HDR", "Yes" if m.get(K.HasHdrContent, '').lower() == 'true' else ''),
        ]
        orientation = m.get(K.Orientation, '')
        if orientation and orientation not in ('None', '0'):
            video_rows.append(("Rotation", orientation))
        if not self._media:
            video_rows = [("Status", "Waiting for the player...")]
        self._group(tree, "Video", video_rows)

        if self._media:
            audio_rows = [("Audio codec", m.get(K.AudioCodec)), ("Audio bitrate", self._kbps(m.get(K.AudioBitRate)))]
            if not any(_is_set(v) for _, v in audio_rows):
                audio_rows = [("Audio", "No audio track")]
            self._group(tree, "Audio", audio_rows)

        tag_rows: List[Tuple[str, Any]] = []
        for key, text in tags:
            label = tag_label(key)
            if key in comfy_keys:
                tag_rows.append((label, f"ComfyUI workflow ({_fmt_bytes(len(text.encode('utf-8'))).split(' (')[0]})"
                                        " — see the Prompt, Settings and Raw tabs"))
            else:
                tag_rows.append((label, text))
        if has_comfy and not tag_rows:
            tag_rows.append(("ComfyUI", "workflow found"))
        self._group(tree, "Tags", tag_rows)
        self._fit_first_column(tree)
        if same_file:
            self._restore_state(tree, state)

    @staticmethod
    def _kbps(value: Optional[str]) -> str:
        try:
            bps = int(value)
        except (TypeError, ValueError):
            return value or ''
        return f"{bps / 1_000_000:.2f} Mbps" if bps >= 1_000_000 else f"{bps / 1000:.0f} kbps"

    # --- Raw tab ---

    def _render_raw(self, tags, comfy_keys, has_comfy: bool) -> None:
        parts: List[str] = []
        for key, text in tags:
            if key in comfy_keys:
                continue
            parts.append(f"[{tag_label(key)}]\n{text.strip()}\n")
        self._save_payload = None
        if has_comfy:
            p = self._parser
            blob: Dict[str, Any] = {}
            if p.prompt_data:
                blob['prompt'] = p.prompt_data
            if p.workflow_data:
                blob['workflow'] = p.workflow_data
            parts.append("[ComfyUI " + " + ".join(blob) + "]\n" + json.dumps(blob, indent=2, ensure_ascii=False))
            self._save_payload = ('workflow', p.workflow_data) if p.workflow_data else ('prompt', p.prompt_data)
        text = '\n'.join(parts)
        if text != self.raw_view.toPlainText():
            self.raw_view.setPlainText(text)
        self.copy_raw_btn.setEnabled(bool(text))
        self.save_workflow_btn.setEnabled(self._save_payload is not None)
        self.save_workflow_btn.setToolTip(
            "Save the ComfyUI workflow (UI format) as a .json file you can drop into ComfyUI"
            if self._save_payload and self._save_payload[0] == 'workflow' else
            "This video only stores the API-format prompt; ComfyUI can still load the saved .json")

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _flash(self, button: QPushButton, message: str = "Copied!") -> None:
        original = button.property('label') or button.text()
        button.setProperty('label', original)
        button.setText(message)
        QTimer.singleShot(900, lambda: button.setText(original))

    def _copy_prompt(self) -> None:
        if self._copy_prompt_text:
            QApplication.clipboard().setText(self._copy_prompt_text)
            self._flash(self.copy_prompt_btn)

    def _copy_raw(self) -> None:
        text = self.raw_view.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self._flash(self.copy_raw_btn)

    def _save_workflow(self) -> None:
        if not self._save_payload or not self._path:
            return
        kind, data = self._save_payload
        stem = os.path.splitext(self._path)[0]
        suggested = f"{stem}_{kind}.json"
        target, _ = QFileDialog.getSaveFileName(self, "Save ComfyUI Workflow", suggested, "JSON (*.json)")
        if not target:
            return
        try:
            with open(target, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except OSError as exc:
            QMessageBox.critical(self, "Save Failed", f"Could not save the workflow:\n{exc}")
            return
        self._flash(self.save_workflow_btn, "Saved!")

    def _tree_menu(self, tree: QTreeWidget, pos) -> None:
        item = tree.itemAt(pos)
        if item is None:
            return
        value = item.data(1, Qt.UserRole) or item.text(1)
        menu = QMenu(self)
        copy_value = menu.addAction("Copy Value")
        copy_row = menu.addAction("Copy Setting and Value")
        copy_value.setEnabled(bool(value))
        chosen = menu.exec(tree.viewport().mapToGlobal(pos))
        if chosen == copy_value:
            QApplication.clipboard().setText(value)
        elif chosen == copy_row:
            QApplication.clipboard().setText(f"{item.text(0)}: {value}" if value else item.text(0))
