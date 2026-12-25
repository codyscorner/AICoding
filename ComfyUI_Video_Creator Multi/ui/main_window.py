import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressDialog, QPushButton, QSplitter,
    QTabWidget, QVBoxLayout, QWidget,
)

import alerts
import model_sync
import runpod_api
from config import ConfigManager
from fleet import RunProgress, Server
from media_tools import extract_thumbnail, resolve_ffmpeg
from queue_store import ASIDE, QUEUE_FILE, RENDERING, WAITING, QueueStore
from run_worker import RunRequest, RunWorker, ServerProbe, _base_stem, _workflow_labels
from processed import processed_sources
from ui.library_tab import LibraryTab
from ui.pod_control import PodControl
from ui.queue_dialog import QueueDialog
from ui.run_panel import RunPanel
from ui.settings_dialog import SettingsDialog
from ui.styles import COLORS, STYLESHEET
from ui.video_player import VideoPlayerDialog
from ui.widgets import THUMB_SIZE, MediaBrowser
from workflow_tools import analyze, apply_inputs, apply_turbo_toggle, load_workflow

# Width that shows exactly two thumbnail columns: two grid cells plus the
# grid spacing, the list padding, the frame and a scrollbar.
TWO_COLUMN_WIDTH = 2 * (THUMB_SIZE + 14) + 3 * 4 + 12 + 2 + 14

# Tab positions. Library → Reuse Settings jumps by these.
TAB_INDEX = {"image": 0, "text": 1, "library": 2}

# How often a server that doesn't answer is asked again while there is work.
WATCH_MS = 5000

# The server from Settings, when no pods are connected.
DIRECT = "direct"

# After this many failed runs in a row a pod gets no more until another one has
# finished or failed a run: is it the pod, or are the runs no good? A broken pod
# fails in seconds and would otherwise eat the whole queue meanwhile.
FAILS_IN_A_ROW = 2


@dataclass
class ActiveRun:
    server: Server
    req: RunRequest
    panel: RunPanel
    worker: RunWorker
    progress: RunProgress
    result: str = "failed"          # done | failed | cancelled | lost
    message: str = ""


class MainWindow(QMainWindow):
    _internal_error = pyqtSignal(str)

    def __init__(self, config: ConfigManager, version: str):
        super().__init__()
        self.config = config
        self.version = version
        # Runs are handed out by _dispatch and nowhere else, always on the GUI
        # thread, so two servers can never take the same one.
        self._queue: list[RunRequest] = []
        self._runs: dict[str, ActiveRun] = {}        # server id -> what it is rendering
        self._down: set[str] = set()                 # server ids not known to answer
        # Everything unfinished is also on disk, see queue_store.py.
        self._store = QueueStore(Path(config.get("_base_dir", ".")) / QUEUE_FILE)
        self._saved: list[RunRequest] = []           # from last time, not in the queue
        self._cut_off = 0                            # how many of those were being rendered
        self._save_due = False
        self._probes: dict[str, ServerProbe] = {}    # server id -> check going on
        self._fails: dict[str, list[RunRequest]] = {}    # server id -> failed runs since its last good one
        self._batch_runs = 0            # runs since the app was last idle; 2+ = a queue, alerted on finish
        self._queue_dlg: QueueDialog | None = None
        self._error_box: QMessageBox | None = None
        # Why queued runs aren't starting on any server. "" = they are;
        # "checking" = asking the servers now; "pod" = the pod starter or its
        # retries are at work; "watch" = asking every WATCH_MS; "unchecked",
        # "limit", "stopping" = no connected pod takes runs; "stopped" =
        # nothing is looking for a pod (dialog closed, gave up).
        self._hold = ""
        self._may_launch = False        # did Create ask for the server check, so that pods may be started?
        self._pump_due = False
        self._closing = False
        self._wait_box: QMessageBox | None = None
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(WATCH_MS)
        self._watch_timer.timeout.connect(self._probe_down)
        # Model check & sync (RunPod mode): requests wait here while the
        # workflow's model files are compared with the pod volume and any
        # missing ones copied across; then they go through _start_checked.
        self._model_queue: list[RunRequest] = []
        self._model_batch: list[RunRequest] = []
        self._in_model_check: dict[str, RunRequest] = {}     # every run at that stage, also while a question is open
        self._model_check: model_sync.ModelCheckWorker | None = None
        self._model_check_scheduled = False
        self._transfer: model_sync.TransferWorker | None = None
        self._transfer_dlg: QProgressDialog | None = None
        self._xfer_mark: tuple[str, float, int] = ("", 0.0, 0)   # (label, t0, bytes) for the rate readout
        self._pod_only_declined: set[str] = set()                # "run on the pod" answers, this session
        self._player: VideoPlayerDialog | None = None
        self._tab_splitters: list[QSplitter] = []
        self._splits_initialised = False
        # kind -> RunPanel, filled by _build_ui; the tab order is the
        # TAB_INDEX order.
        self._panels: dict[str, RunPanel] = {}

        self.setWindowTitle(f"ComfyUI Video Creator Multi v{version}")
        self.setStyleSheet(STYLESHEET)
        self.resize(1640, 960)
        # 1080p is the minimum supported screen (about 1009px inside the frame).
        # Below 940px a MiniMax workflow plus four pod lines gets squeezed.
        self.setMinimumSize(1280, 940)
        self._build_ui()
        self._internal_error.connect(self._log_everywhere)
        self._load_saved()

    # ------------------------------------------------------------------ #
    # UI
    # ------------------------------------------------------------------ #

    def _ffmpeg(self) -> str:
        return resolve_ffmpeg(self.config.get("ffmpeg_path", ""), Path(self.config.get("_base_dir", ".")))

    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        title = QLabel("ComfyUI Video Creator Multi")
        title.setObjectName("header")
        header.addWidget(title)
        sub = QLabel(f"v{self.version}")
        sub.setObjectName("subtitle")
        header.addWidget(sub)
        header.addStretch()
        self._mode_lbl = QLabel("")
        self._mode_lbl.setObjectName("subtitle")
        header.addWidget(self._mode_lbl)
        self._pod = PodControl(self.config, self._work_coming, self, self._runs_waiting)
        self._pod.servers_changed.connect(self._pump_soon)
        self._pod.joined.connect(self._on_pod_joined)
        self._pod.log.connect(self._log_everywhere)
        self._pod.launch_ended.connect(self._on_pod_launch_ended)
        self._pod.cancel_run.connect(self._cancel_on)
        self._pod.release_run.connect(self._release_on)
        header.addWidget(self._pod)
        refresh_btn = QPushButton("↻ Lists")
        refresh_btn.setObjectName("secondary_btn")
        refresh_btn.setToolTip("Rescan every list from disk and the server — workflows, LoRAs, "
                               "the image folder, the Library (F5)")
        refresh_btn.clicked.connect(self.refresh_lists)
        header.addWidget(refresh_btn)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_lists)
        # One window-wide Ctrl+F that goes to the search box of the tab on
        # screen (two same-key shortcuts in one window would cancel each other).
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._focus_search)
        settings_btn = QPushButton("⚙ Settings")
        settings_btn.setObjectName("secondary_btn")
        settings_btn.clicked.connect(self._open_settings)
        header.addWidget(settings_btn)
        root.addLayout(header)
        root.addWidget(self._pod.strip)

        self._tabs = QTabWidget()
        # Multi-select: every selected image becomes its own queued run.
        self._image_browser = MediaBrowser("image", self.config.get("image_dir", ""),
                                           self.config.get("image_sort", "Name A→Z"), self._ffmpeg,
                                           multi=True, processed_provider=self._processed_sources,
                                           search=True)
        self._image_panel = RunPanel("image", self.config)
        self._tabs.addTab(self._make_tab(self._image_browser, self._image_panel), "🖼  Image → Video")

        # Text → Video has nothing to pick from, so no thumbnail browser: the
        # run panel — and its prompt editor — gets the whole tab.
        self._text_panel = RunPanel("text", self.config)
        text_page = QWidget()
        text_lay = QHBoxLayout(text_page)
        text_lay.setContentsMargins(8, 8, 8, 8)
        text_lay.addWidget(self._text_panel)
        self._tabs.addTab(text_page, "✍  Text → Video")
        self._panels = {"image": self._image_panel, "text": self._text_panel}

        self._image_browser.deleting.connect(self._on_files_deleting)
        self._image_browser.deleted.connect(self._on_files_deleted)
        self._library = LibraryTab(self.config, self._ffmpeg)
        self._library.browser.deleting.connect(self._on_files_deleting)
        self._library.browser.deleted.connect(self._on_files_deleted)
        self._library.play_requested.connect(self._play_list)
        self._library.reuse_requested.connect(self._reuse_settings)
        # A different Library folder changes which sources count as finished.
        self._library.folder_changed.connect(lambda _f: self._refresh_processed_picker())
        # Videos rearranged into workflow folders change which images count as finished.
        self._library.files_moved.connect(self._refresh_processed_picker)
        self._tabs.addTab(self._library, "📚  Library")
        root.addWidget(self._tabs, stretch=1)

        self.setCentralWidget(central)
        self._wire(self._image_browser, self._image_panel, "image_dir", "image_sort")
        self._wire_panel(self._text_panel)
        # A clone made on one tab has to show up in the other tabs' dropdowns too.
        for source in self._panels.values():
            for other in self._panels.values():
                if other is not source:
                    source.workflows_changed.connect(other.refresh_workflow_list)
                    source.loras_changed.connect(other.apply_shared_loras)
        # Switching workflow re-filters the image picker (an image only counts as done for the
        # workflow that made its video) and points the Library at the same workflow.
        for kind, panel in self._panels.items():
            panel.workflow_selected.connect(lambda rel, k=kind: self._on_workflow_selected(k, rel))
        self._tabs.currentChanged.connect(self._on_tab_changed)
        self._library.follow_workflow(self._image_panel.workflow_rel)
        self._update_mode_label()
        # Initial scans run after the signals above are wired so the run
        # panels see the restored selection state.
        self._image_browser.refresh()
        self._library.refresh()

    def _refresh_processed_picker(self):
        self._image_browser.refresh_processed()

    def _processed_sources(self) -> set[str]:
        """Names of the images the workflow selected on the Image tab has already
        turned into a video that is still in the Library — hidden in the picker.
        Other workflows' videos don't count, so the same image stays available
        until THIS workflow has made its own; and a Library folder with no
        videos in it un-hides everything."""
        return processed_sources(self.config.get("workflow_dir", ""),
                                 self._library.effective_folder(),
                                 self._panels["image"].workflow_rel)

    def _on_workflow_selected(self, kind: str, rel: str):
        if kind == "image":
            self._refresh_processed_picker()
        if self._tabs.currentIndex() == TAB_INDEX[kind]:
            self._library.follow_workflow(rel)

    def _on_tab_changed(self, index: int):
        for kind, panel in self._panels.items():
            if index == TAB_INDEX[kind]:
                self._library.follow_workflow(panel.workflow_rel)

    def _make_tab(self, browser: MediaBrowser, panel: RunPanel) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(8, 8, 8, 8)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(browser)
        split.addWidget(panel)
        # Thumbnails start two columns wide; the prompt/settings panel takes
        # the rest. Drag the divider (or resize the window) for more thumbs.
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        lay.addWidget(split)
        self._tab_splitters.append(split)
        return page

    def showEvent(self, event):
        super().showEvent(event)
        if not self._splits_initialised:
            self._splits_initialised = True
            QTimer.singleShot(0, self._init_tab_splits)
            # After the window is actually on screen, so the prompt has a
            # parent to centre on rather than appearing behind it.
            QTimer.singleShot(200, self._on_opened)

    def _work_coming(self) -> bool:
        """A model check or copy is going on: idle pods are about to be used,
        so they must not be stopped now."""
        return self._transfer is not None or self._model_check is not None or self._model_check_scheduled

    def _runs_waiting(self) -> int:
        """Videos another pod could start on right away."""
        return len(self._queue) if self._hold in ("", "watch") else 0

    def report_error(self, msg: str):
        """A bug in the app itself, caught by main.py. Runs from any thread."""
        self._internal_error.emit(f"⚠ Internal error: {msg}")

    def _log_everywhere(self, msg: str):
        """Pod progress isn't tied to any one tab, so it goes to every log."""
        for panel in self._panels.values():
            panel.append_log(msg)

    def _init_tab_splits(self):
        for split in self._tab_splitters:
            total = sum(split.sizes()) or split.width()
            if total > 0:
                split.setSizes([TWO_COLUMN_WIDTH, max(total - TWO_COLUMN_WIDTH, 560)])

    def _wire(self, browser: MediaBrowser, panel: RunPanel, dir_key: str, sort_key: str):
        browser.selection_paths_changed.connect(panel.set_sources)
        browser.queue_requested.connect(panel.queue_from_shortcut)
        browser.folder_changed.connect(lambda f: (self.config.set(dir_key, f), self.config.save()))
        browser.sort_changed.connect(lambda s: (self.config.set(sort_key, s), self.config.save()))
        self._wire_panel(panel)

    def _wire_panel(self, panel: RunPanel):
        panel.run_requested.connect(self._start)
        panel.cancel_requested.connect(lambda p=panel: self._cancel(p))
        panel.clear_queue_requested.connect(self._clear_queue)
        panel.show_queue_requested.connect(self._show_queue)
        panel.set_queue_probe(self._queued_duplicate)
        panel.play_requested.connect(self._play)

    def _focus_search(self):
        """Ctrl+F: the Image tab's name search or the Library's filename filter.
        The Text → Video tab has no list, so it does nothing there."""
        index = self._tabs.currentIndex()
        if index == TAB_INDEX["image"]:
            self._image_browser.focus_search()
        elif index == TAB_INDEX["library"]:
            self._library.focus_search()

    def refresh_lists(self):
        """F5 / ↻ Lists: everything that lists a folder or the server is
        rescanned, so a file renamed while the app runs shows up under its
        new name without a restart. Selections and unsaved edits are kept."""
        for panel in self._panels.values():
            panel.refresh_workflow_list()
        first = self._image_panel                 # the list is shared; one reload broadcasts
        first.reload_loras_from_folder(quiet=True)
        if self.config.server_url():
            first._fetch_loras_from_server()
        self._image_browser.refresh()
        self._library.refresh()
        self._log_everywhere("Lists refreshed — workflows, LoRAs, image folder, Library")

    def _update_mode_label(self):
        url = self.config.server_url() or "(no URL set)"
        pods = [s for s in self._pod.slots if not s.gone]
        if not self.config.is_runpod():
            color, text = COLORS['success'], f"Local  <span style='color:{COLORS['fg_dim']}'>{url}</span>"
        elif pods:
            color, text = COLORS['warning'], f"RunPod  ·  {len(pods)} pod{'s' if len(pods) != 1 else ''}"
            url = "\n".join(f"{s.name}: {s.url}" for s in pods)
        else:
            color, text = COLORS['warning'], "RunPod  ·  no pods"
        self._mode_lbl.setText(f"<span style='color:{color}'>●</span> {text}")
        self._mode_lbl.setToolTip(url)

    # ------------------------------------------------------------------ #
    # Settings
    # ------------------------------------------------------------------ #

    def _open_settings(self):
        server_before = self.config.server_url()
        before = {k: self.config.get(k) for k in ("image_dir", "workflow_dir", "ffmpeg_path", "loras_dir", "output_dir", "library_dir")}
        dlg = SettingsDialog(self.config, self)
        if dlg.exec() != SettingsDialog.DialogCode.Accepted:
            return
        self._update_mode_label()
        if self.config.get("image_dir") != before["image_dir"]:
            self._image_browser.set_folder(self.config.get("image_dir", ""))
        if self.config.get("ffmpeg_path") != before["ffmpeg_path"]:
            self._library.refresh()          # video thumbnails come from ffmpeg
        if self.config.get("workflow_dir") != before["workflow_dir"]:
            for panel in self._panels.values():
                panel.reload_workflows()
        if (self.config.get("output_dir") != before["output_dir"]
                or self.config.get("library_dir") != before["library_dir"]):
            self._library.set_folder(self._library.effective_folder())
            self._refresh_processed_picker()
        for panel in self._panels.values():
            panel._font_spin.setValue(int(self.config.get("prompt_font_size", 10) or 10))
            if self.config.get("loras_dir") != before["loras_dir"]:
                panel.reload_loras_from_folder()
            panel.refresh_rewriter_status()
        self._pod.settings_changed()
        if self._hold and self.config.server_url() != server_before:
            self._check_servers()           # held runs follow the new mode / URL

    # ------------------------------------------------------------------ #
    # Running
    # ------------------------------------------------------------------ #

    def _start(self, req: RunRequest):
        if self._may_start():
            self._enqueue([req])

    def _may_start(self) -> bool:
        """Is everything there to render with? Says so if not."""
        # RunPod mode with no URL yet is fine: starting a pod fills it in.
        if not self.config.server_url() and not (self.config.is_runpod() and self._pod.can_start()):
            QMessageBox.warning(self, "No server", "Set the ComfyUI URL for the selected mode in Settings first.")
            return False
        limit = self._pod.limit_message() if self.config.is_runpod() else ""
        if limit:
            QMessageBox.warning(self, "Spend limit reached", limit)
            return False
        if not (self.config.get("output_dir", "") or "").strip():
            QMessageBox.warning(self, "No output folder", "Set the Output folder in Settings first.")
            return False
        self.config.save()
        return True

    def _enqueue(self, reqs: list[RunRequest]):
        self._save_soon()
        if (self._runs or self._work_coming()) and not self._hold:
            for req in reqs:
                self._submit(req)           # a server is in use, so there is one
            return
        first = len(self._queue) + 1
        self._queue += reqs
        if self._hold in ("", "stopped"):
            self._panel_for(reqs[0]).show_preparing("Checking that ComfyUI is running…")
            self._check_servers()           # one check covers a whole multi-select
        elif self._hold != "checking":
            for i, req in enumerate(reqs, first):
                self._panel_for(req).append_log(f"Held #{i}, {self._hold_reason()}: {req.describe()}")
            self._refresh_queue()

    # ------------------------------------------------------------------ #
    # The saved queue
    # ------------------------------------------------------------------ #

    def _load_saved(self):
        """What was unfinished when the app last closed. It is only shown for
        now: rendering costs money, so it waits for _on_opened to ask."""
        found = self._store.load()
        self._saved = [req for req, _state in found]
        self._cut_off = sum(state == RENDERING for _req, state in found)
        for note in self._store.notes:
            self._log_everywhere(note)
        self._say_not_saved()
        self._update_queue_label()

    def _on_opened(self):
        """The window is on screen: ask about last time's videos first, then
        about the pods to render them on."""
        wanted = bool(self._saved) and self._ask_saved()
        chosen = self._pod.check_on_launch()
        if wanted:
            self._queue_saved(no_pods=chosen is False and self.config.is_runpod())

    def _ask_saved(self) -> bool:
        n, cut = len(self._saved), self._cut_off
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Videos from last time")
        box.setText(f"{n} video{'s were' if n != 1 else ' was'} not finished when the app closed.")
        box.setInformativeText(
            (f"{cut} of them {'were' if cut != 1 else 'was'} being rendered and will start from the beginning.\n\n"
             if cut else "")
            + f"Add {'them' if n != 1 else 'it'} to the queue now? With Not Now {'they stay' if n != 1 else 'it stays'} "
              "saved, and you can add them later under View Queue.")
        add = box.addButton("Add to Queue", QMessageBox.ButtonRole.AcceptRole)
        later = box.addButton("Not Now", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(add)
        box.setEscapeButton(later)
        box.exec()
        return box.clickedButton() is add

    def _queue_saved(self, no_pods: bool = False):
        """Put last time's videos in the queue. no_pods: the user has just
        chosen not to start any, so they wait there for Start Pods."""
        if not self._saved or not self._may_start():
            return
        gone = {}
        for req in self._saved:
            missing = next((p for p in (req.workflow_path, req.source_path) if p is not None and not p.is_file()), None)
            if missing is not None:
                gone[req.uid] = missing
        ready = [req for req in self._saved if req.uid not in gone]
        self._saved = [req for req in self._saved if req.uid in gone]
        if ready:
            n = len(ready)
            self._panel_for(ready[0]).append_log(f"{n} saved video{'s' if n != 1 else ''} from last time added to the queue")
            if no_pods:
                self._queue += ready
                self._set_hold("stopped")
            else:
                self._enqueue(ready)
        self._refresh_queue()
        if gone:
            files = list(dict.fromkeys(str(p) for p in gone.values()))
            more = len(files) - 8
            QMessageBox.warning(
                self, "Files not found",
                f"{len(gone)} saved video{'s' if len(gone) != 1 else ''} can't be made, because the picture or the "
                "workflow isn't there:\n\n" + "\n".join(files[:8]) + (f"\n…and {more} more" if more > 0 else "")
                + "\n\nThey stay saved. Put the files back and press Add to Queue under View Queue, or delete them there.")

    def _delete_saved(self):
        n = len(self._saved)
        if n and QMessageBox.question(
                self, "Delete saved videos?",
                f"Forget the {n} unfinished video{'s' if n != 1 else ''} from last time? They can't be brought back.\n\n"
                "The queue and your finished videos aren't touched.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._saved = []
            self._update_queue_label()

    def _save_soon(self):
        """_save_queue, once the current event is done: a multi-select of 50
        is written once."""
        if not self._save_due and not self._closing:
            self._save_due = True
            QTimer.singleShot(0, self._save_queue)

    def _save_queue(self):
        self._save_due = False
        problem = self._store.problem
        self._store.save(
            [(r.req, RENDERING) for r in self._runs.values() if r.result != "done"]
            + [(req, WAITING) for req in self._waiting()]
            + [(req, ASIDE) for req in self._saved])
        if self._store.problem != problem:
            self._say_not_saved()

    def _say_not_saved(self):
        if self._store.problem:
            self._log_everywhere(f"⚠ The queue isn't being saved: {self._store.problem}")

    def _waiting(self) -> list[RunRequest]:
        """Every run that hasn't started, also those in the model check."""
        return [*self._queue, *self._in_model_check.values()]

    # ------------------------------------------------------------------ #
    # Handing out the queue
    # ------------------------------------------------------------------ #

    def _servers(self) -> list[Server]:
        """Where runs may go right now, down or not."""
        if self.config.is_runpod():
            if self._pod.slots:
                return self._pod.servers()
            # With an API key, a pod is only used once it is connected, so
            # that its spend shows and its limits work.
            if self._pod.can_start() and runpod_api.pod_id_from_url(self.config.server_url()):
                return []
        url = self.config.server_url()
        return [Server(DIRECT, url, "")] if url else []

    def _pump_soon(self):
        """_pump, once the current event is done. Several pods changing at
        once become one look at the whole picture."""
        if not self._pump_due and not self._closing:
            self._pump_due = True
            QTimer.singleShot(0, self._pump)

    def _pump(self):
        """Something changed (a run ended, a pod joined, left or was ticked,
        a server answers): hand out runs, or work out why that can't be done."""
        self._pump_due = False
        if self._closing:
            return
        if any(s.id not in self._down for s in self._servers()):
            if self._hold:
                self._release_held()
            else:
                self._dispatch()
        elif self._queue and not self._runs:
            self._hold_queue()
        self._refresh_queue()

    def _dispatch(self):
        """Give each free server the run at the front of the queue. A faster
        server comes back sooner and so does more of them."""
        for server in self._servers():
            if (self._queue and server.id not in self._runs and server.id not in self._down
                    and not self._in_doubt(server.id)):
                self._launch(server, self._queue.pop(0))

    def _in_doubt(self, server_id: str) -> bool:
        """It failed its last runs, and another server that hasn't is busy
        showing whether they can work at all."""
        return (len(self._fails.get(server_id, ())) >= FAILS_IN_A_ROW
                and any(len(self._fails.get(other, ())) < FAILS_IN_A_ROW for other in self._runs))

    def _refresh_queue(self):
        """Everything that shows the queue, plus what follows from it: which
        pods are idle, and whether a silent server needs asking again."""
        self._update_queue_label()
        self._update_mode_label()
        self._pod.settle()
        asking = ((self._queue or self._runs or self._pod.slots)
                  and any(s.id in self._down for s in self._servers()))
        if asking and self._hold != "checking":
            if not self._watch_timer.isActive():
                self._watch_timer.start()
        else:
            self._watch_timer.stop()

    # ------------------------------------------------------------------ #
    # Holding runs until there is a server
    # ------------------------------------------------------------------ #

    def _hold_reason(self) -> str:
        return {
            "pod": "waiting for a RunPod pod",
            "stopped": "no pod running (press Start Pods)",
            "watch": "waiting for ComfyUI on the pod" if self.config.is_runpod() else "waiting for local ComfyUI",
            "unchecked": "no pod is ticked (tick one to go on)",
            "limit": "spend limit reached",
            "stopping": "the pods are stopping",
        }.get(self._hold, "")

    def _set_hold(self, state: str):
        changed, self._hold = state != self._hold, state
        if state != "watch":
            box, self._wait_box = self._wait_box, None
            if box is not None:
                box.close()
                box.deleteLater()
        reason = self._hold_reason()
        if reason and changed and self._queue:
            panel = self._panel_for(self._queue[0])
            panel.show_waiting(reason[0].upper() + reason[1:])
            n = len(self._queue)
            panel.append_log(f"{n} run{'s' if n != 1 else ''} held, {reason}")
        self._refresh_queue()

    def _hold_queue(self):
        """Runs are queued, nothing is running and no server can take one."""
        if self._hold == "checking" or self._pod.looking:
            return                          # being worked on
        if not self.config.is_runpod() or not self._pod.can_start() or self._servers():
            self._set_hold("watch")
        elif self._pod.limit_message():
            self._set_hold("limit")
        elif self._pod.vanished:
            self._launch_pods()             # the pods died under the queue: find others
        else:
            self._set_hold(self._pod.why_none() or "stopped")

    def _launch_pods(self):
        self._set_hold("pod")
        self._pod.launch_for_runs()

    def _check_servers(self, may_launch: bool = True):
        """Ask every server whether it is there before giving it anything.
        may_launch: start pods if there are none. Not after a pod was stopped
        on purpose, which looks the same from here as one that broke."""
        self._may_launch = may_launch
        servers = self._servers()
        self._down = {s.id for s in servers}
        self._set_hold("checking")
        if not servers:
            self._server_missing()
        for s in servers:
            self._probe(s, attempts=2)

    def _probe(self, server: Server, attempts: int = 1):
        if server.id in self._probes:
            return
        probe = self._probes[server.id] = ServerProbe(server.url, attempts)
        probe.finished.connect(lambda sid=server.id: self._on_probed(sid))
        probe.start()

    def _probe_down(self):
        for s in self._servers():
            if s.id in self._down:
                self._probe(s)

    def _on_probed(self, server_id: str):
        probe = self._probes.pop(server_id, None)
        if probe is None:
            return
        probe.wait()
        server = next((s for s in self._servers() if s.id == server_id), None)
        if server is not None and server.url != probe.url:
            self._probe(server, attempts=2)     # the mode or the URL changed while asking
            return
        if server is not None:
            if probe.up:
                self._down.discard(server_id)
            self._pod.show_down(server_id, not probe.up)
        if self._hold == "checking" and not self._queue:        # cleared meanwhile
            self._set_hold("")
        elif server is not None and probe.up:
            self._pump()
        elif self._hold == "checking" and not self._probes:
            self._server_missing()

    def _release_held(self):
        self._set_hold("")
        batch, self._queue = self._queue, []
        for req in batch:
            self._submit(req)

    def _server_missing(self):
        """Nothing answers for the held runs: bring up pods, or say what to
        start and watch for it."""
        if self.config.is_runpod() and self._pod.can_start():
            why = self._pod.why_none()
            if self._servers():
                self._set_hold("watch")     # connected, but ComfyUI isn't answering (yet)
            elif why and not self._pod.vanished:
                self._set_hold(why)
            elif self._may_launch or self._pod.vanished:
                self._launch_pods()
            else:
                self._set_hold("stopped")
            return
        self._set_hold("watch")
        n = len(self._queue)
        runs, start = ("Your run is", "starts") if n == 1 else (f"Your {n} runs are", "start")
        url = self.config.server_url()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        if self.config.is_runpod():
            box.setWindowTitle("No pod running")
            box.setText(f"No pod is answering at {url}.\n\n"
                        "Start it in the RunPod console, or add your RunPod API key in Settings so "
                        "the app can start one.")
        else:
            box.setWindowTitle("Local ComfyUI isn't running")
            box.setText(f"No local ComfyUI is running at {url}.\n\nPlease start it up.")
        box.setInformativeText(f"{runs} held in the queue and {start} automatically as soon as "
                               "ComfyUI is ready. You can keep adding more.")
        box.addButton("OK", QMessageBox.ButtonRole.AcceptRole)
        drop = box.addButton("Clear Queue", QMessageBox.ButtonRole.DestructiveRole)
        drop.clicked.connect(self._clear_queue)
        # Not modal: it closes itself once ComfyUI answers, and more runs can
        # be queued with it open.
        box.setWindowModality(Qt.WindowModality.NonModal)
        self._wait_box = box
        box.show()

    def _on_pod_joined(self, pod_id: str, answers: bool):
        """answers: the pod starter has already waited for its ComfyUI."""
        self._fails.pop(pod_id, None)
        if answers:
            self._down.discard(pod_id)
        else:
            self._down.add(pod_id)
            server = next((s for s in self._pod.servers() if s.id == pod_id), None)
            if server is not None:
                self._probe(server)

    def _on_pod_launch_ended(self, outcome: str):
        """Looking for a pod brought none."""
        if not self._queue or self._runs:
            return
        if outcome == "local":
            self._check_servers()
        elif self._hold in ("pod", "stopped"):
            self._set_hold("pod" if outcome == "retrying" else "stopped")

    def _hold_emptied(self):
        """The last held run was removed, so nothing is waited for any more."""
        if self._hold and not self._queue:
            self._set_hold("")
            for panel in self._panels.values():
                panel.show_waiting("Idle")

    def _submit(self, req: RunRequest):
        """The server is there: model check (RunPod), then queue or launch."""
        if self.config.is_runpod() and model_sync.check_enabled(self.config.get_all()):
            # Hold the request until the workflow's model files are confirmed
            # on the pod (and copied there / back here if not). Requests that
            # arrive in the same event-loop turn — a multi-select queues one
            # per image — are checked together, in one pass.
            self._model_queue.append(req)
            self._in_model_check[req.uid] = req
            if not self._model_check_scheduled and not self._runs:
                # Nothing is running, so the panel still shows the last run's
                # DONE bar — show that work has begun (model check can take
                # a minute or two before the run itself starts). Once per
                # batch: a multi-select queues several requests in one turn.
                self._panel_for(req).show_preparing(
                    "Preparing — checking models on the pod before starting…")
            if not self._model_check_scheduled:
                self._model_check_scheduled = True
                QTimer.singleShot(0, self._run_model_check)
            return
        self._start_checked(req)

    def _start_checked(self, req: RunRequest):
        """Queue a request whose models are known to be in place; it starts
        at once if a server is free."""
        self._in_model_check.pop(req.uid, None)
        self._queue.append(req)
        if not self._hold:                  # else the servers went away during the model check
            self._dispatch()
            if req in self._queue:
                self._panel_for(req).append_log(f"Queued #{len(self._queue)} — {req.describe()}")
        self._pump_soon()

    # ------------------------------------------------------------------ #
    # Model check & sync (RunPod)
    # ------------------------------------------------------------------ #

    def _sync_log(self, panel, msg: str):
        """Model check / sync lines go to the tab's log AND the run log file,
        so a transfer that misbehaves overnight leaves evidence."""
        panel.append_log(msg)
        try:
            path = Path(self.config.get("_base_dir", str(Path(__file__).resolve().parent.parent))) / "video_creator_run.log"
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} SYNC {msg}\n")
        except OSError:
            pass

    def _run_model_check(self):
        self._model_check_scheduled = False
        if self._model_check is not None or self._transfer is not None or not self._model_queue:
            return
        batch, self._model_queue = self._model_queue, []
        refs: dict[model_sync.ModelRef, None] = {}
        for req in batch:
            try:
                wf = load_workflow(req.workflow_path)
                if req.lora_edits:
                    apply_inputs(wf, req.lora_edits)
                if req.turbo_enabled is not None:
                    a = analyze(wf)
                    if a.turbo is not None:
                        apply_turbo_toggle(wf, a.turbo, req.turbo_enabled)
            except Exception as e:  # noqa: BLE001
                self._sync_log(self._panel_for(req), f"Model check: couldn't read {req.workflow_path.name} ({e}) — the run will report it")
                continue
            for r in model_sync.models_in_workflow(wf):
                refs.setdefault(r, None)
        if not refs:
            self._release_batch(batch)
            return
        self._model_batch = batch
        panel = self._panel_for(batch[0])
        self._sync_log(panel, f"Model check: comparing {len(refs)} model file(s) between the local models folder and the pod volume…")
        self._model_check = model_sync.ModelCheckWorker(self.config.get_all(), list(refs))
        self._model_check.done.connect(self._on_model_plan)
        self._model_check.finished.connect(self._model_check_finished)
        self._model_check.start()
        self._refresh_queue()               # idle pods are about to get work

    def _model_check_finished(self):
        # Wait: `finished` comes just before the thread really ends, and Qt
        # aborts the program if its object goes away first. Same in the others.
        self._model_check.wait()
        self._model_check = None
        # Anything that arrived while the check ran (and no transfer followed)
        if self._transfer is None and self._model_queue:
            QTimer.singleShot(0, self._run_model_check)
        self._pump_soon()

    def _release_batch(self, batch: list[RunRequest]):
        for req in batch:
            self._start_checked(req)

    def _drop_batch(self, batch: list[RunRequest], why: str):
        for req in batch:
            self._in_model_check.pop(req.uid, None)
        if batch:
            self._panel_for(batch[0]).append_log(
                f"{len(batch)} run{'s' if len(batch) != 1 else ''} not started — {why}")
            if not self._runs and not self._queue:
                self._panel_for(batch[0]).show_waiting("Not started")
        self._pump_soon()

    def _on_model_plan(self, plan: model_sync.SyncPlan):
        batch, self._model_batch = self._model_batch, []
        panel = self._panel_for(batch[0]) if batch else self._image_panel
        if plan.error:
            ans = QMessageBox.question(
                self, "Couldn't check the pod's models",
                f"The pod volume could not be listed:\n\n{plan.error}\n\n"
                "Start the run anyway? A model the pod lacks will fail on the server.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            self._sync_log(panel, f"Model check failed: {plan.error}")
            if ans == QMessageBox.StandardButton.Yes:
                self._release_batch(batch)
            else:
                self._drop_batch(batch, "model check failed (see Settings > Models)")
            return
        for ref, actual in plan.case_mismatch.items():
            self._sync_log(panel, f"Model check: {ref.rel} is spelled {actual} on disk — the Linux pod is case-sensitive")
        for ref, (lsize, rsize) in plan.size_mismatch.items():
            self._sync_log(panel, f"Model check: {ref.rel} differs in size (local {model_sync.fmt_size(lsize)}, pod {model_sync.fmt_size(rsize)}) — not touched")

        # Models the pod has but this PC doesn't. The pod run is fine without
        # them, so say exactly that and offer the download for local use —
        # a 35 GB text encoder must never start pulling down unannounced.
        offered = [j for j in plan.optional_downloads if j.ref.rel not in self._pod_only_declined]
        if offered:
            total = sum(j.size for j in offered)
            names = "\n".join(f"    • {j.ref.kind}: {j.ref.rel}  ({model_sync.fmt_size(j.size)})" for j in offered)
            self._sync_log(panel, f"Model check: {len(offered)} model(s) are on the pod but not on this PC ({model_sync.fmt_size(total)})")
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle("Model missing locally")
            box.setText(f"{len(offered)} model file(s) exist on the pod but not on this PC "
                        f"({model_sync.fmt_size(total)}):")
            box.setInformativeText(
                names + "\n\n"
                "This run goes to the pod, which already has them, so it can start right away.\n"
                "You only need the download if you also want to run this workflow on local ComfyUI.\n\n"
                f"Download to {plan.local_root}? The download runs first, then the run starts.\n"
                "(Settings > Models can download these automatically without asking.)")
            dl = box.addButton("Download, then run", QMessageBox.ButtonRole.AcceptRole)
            pod = box.addButton("Run on the pod without downloading", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(pod)
            box.exec()
            if box.clickedButton() is dl:
                plan.downloads.extend(offered)
                self._sync_log(panel, f"Model check: downloading {len(offered)} pod-only model(s) to this PC first")
            elif box.clickedButton() is pod:
                for j in offered:
                    self._pod_only_declined.add(j.ref.rel)
                self._sync_log(panel, "Model check: running on the pod without the local copies (not asked again this session)")
            else:
                self._drop_batch(batch, "cancelled at the missing-locally prompt")
                return

        if plan.clean and not plan.downloads:
            self._sync_log(panel, "Model check: every model file the run needs is on the pod")
            self._release_batch(batch)
            return

        lines = []
        if plan.uploads:
            lines.append(f"Upload to the pod ({model_sync.fmt_size(sum(j.size for j in plan.uploads))}):")
            lines += [f"    ↑ {j.label}  ({model_sync.fmt_size(j.size)})" for j in plan.uploads]
        if plan.downloads:
            lines.append(f"Download to {plan.local_root} ({model_sync.fmt_size(sum(j.size for j in plan.downloads))}):")
            lines += [f"    ↓ {j.label}  ({model_sync.fmt_size(j.size)})" for j in plan.downloads]
        if plan.nowhere:
            lines.append("Not found on the pod OR locally — the run will fail on the server unless the pod has them outside the volume:")
            lines += [f"    ✗ {r.kind}: {r.rel}" for r in plan.nowhere]
        body = "\n".join(lines)
        for ln in lines:
            self._sync_log(panel, "Model check: " + ln.strip())

        if plan.jobs:
            if plan.uploads or plan.nowhere:
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Question)
                box.setWindowTitle("Sync models with the pod?")
                box.setText(f"{len(plan.jobs)} model file(s) to copy "
                            f"({model_sync.fmt_size(plan.total_bytes)} to move).")
                box.setInformativeText(body + "\n\nCopy them now? The run starts automatically once every file is verified.")
                yes = box.addButton("Sync, then run", QMessageBox.ButtonRole.AcceptRole)
                anyway = box.addButton("Run without syncing", QMessageBox.ButtonRole.DestructiveRole)
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(yes)
                box.exec()
                if box.clickedButton() is yes:
                    self._start_transfer(plan, batch)
                elif box.clickedButton() is anyway:
                    self._release_batch(batch)
                else:
                    self._drop_batch(batch, "model sync cancelled")
                return
            self._start_transfer(plan, batch)        # downloads the user just said yes to
            return

        ans = QMessageBox.question(
            self, "Models not found",
            body + "\n\nStart the run anyway?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ans == QMessageBox.StandardButton.Yes:
            self._release_batch(batch)
        else:
            self._drop_batch(batch, "model files missing on both sides")

    def _start_transfer(self, plan: model_sync.SyncPlan, batch: list[RunRequest]):
        self._model_batch = batch
        panel = self._panel_for(batch[0])
        ups, downs = len([j for j in plan.jobs if j.direction == "upload"]), len([j for j in plan.jobs if j.direction == "download"])
        size = model_sync.fmt_size(plan.total_bytes)
        title = (f"Downloading {downs} model file(s) to this PC — {size} total" if not ups else
                 f"Uploading {ups} model file(s) to the pod — {size} total" if not downs else
                 f"Syncing models — {ups} up, {downs} down — {size} total")
        self._xfer_mark = ("", time.time(), 0)
        self._transfer_dlg = QProgressDialog("Starting…", "Cancel", 0, 1000, self)
        self._transfer_dlg.setWindowTitle(title)
        self._transfer_dlg.setMinimumWidth(560)
        self._transfer_dlg.setMinimumDuration(0)
        self._transfer_dlg.setAutoClose(False)
        self._transfer_dlg.setAutoReset(False)
        self._transfer_dlg.canceled.connect(self._cancel_transfer)
        self._transfer = model_sync.TransferWorker(self.config.get_all(), plan.jobs)
        self._transfer.log.connect(lambda m, p=panel: self._sync_log(p, m))
        self._transfer.progress.connect(self._on_transfer_progress)
        self._transfer.finished_ok.connect(self._on_transfer_done)
        self._transfer.finished.connect(self._transfer_finished)
        self._transfer.start()

    def _cancel_transfer(self):
        if self._transfer is not None:
            self._transfer.cancel()
            if self._transfer_dlg is not None:
                self._transfer_dlg.setLabelText("Cancelling after the current file…")

    def _on_transfer_progress(self, done: int, total: int, label: str, files_done: int, files_total: int):
        if self._transfer_dlg is None:
            return
        now = time.time()
        mark_label, t0, b0 = self._xfer_mark
        if label != mark_label:                 # new file (or a retry): rate restarts
            self._xfer_mark = (label, now, done)
            t0, b0 = now, done
        elapsed = now - t0
        rate = (done - b0) / elapsed if elapsed > 0.5 else 0.0
        eta = model_sync.fmt_eta((total - done) / rate) if rate > 0 else "—"
        self._transfer_dlg.setValue(int(done * 1000 / total) if total else 0)
        self._transfer_dlg.setLabelText(
            f"{label}\n"
            f"{model_sync.fmt_size(done)} of {model_sync.fmt_size(total)}"
            + (f"   ·   {model_sync.fmt_rate(rate)}   ·   about {eta} left" if rate > 0 else "")
            + f"\nfile {min(files_done + 1, files_total)} of {files_total}   ·   Cancel stops the transfer now")

    def _on_transfer_done(self, errors: list):
        batch, self._model_batch = self._model_batch, []
        if self._transfer_dlg is not None:
            self._transfer_dlg.close()
            self._transfer_dlg = None
        panel = self._panel_for(batch[0]) if batch else self._image_panel
        if errors:
            text = "\n".join(f"• {name}: {err}" for name, err in errors[:12])
            QMessageBox.critical(self, "Model sync failed",
                                 f"{len(errors)} file(s) did not transfer:\n\n{text}\n\nThe run was not started.")
            self._drop_batch(batch, "model sync failed")
            return
        self._sync_log(panel, "Model sync: every file verified — starting the run")
        # A downloaded LoRA should show up in the dropdowns straight away.
        self._image_panel.reload_loras_from_folder(quiet=True)
        self._release_batch(batch)

    def _transfer_finished(self):
        self._transfer.wait()
        self._transfer = None
        if self._model_queue:
            QTimer.singleShot(0, self._run_model_check)
        self._pump_soon()

    # ------------------------------------------------------------------ #
    # Runs going on
    # ------------------------------------------------------------------ #

    def _launch(self, server: Server, req: RunRequest):
        cfg = self.config.get_all()
        if server.id != DIRECT:
            cfg["mode"], cfg["runpod_url"] = "runpod", server.url
        panel = self._panel_for(req)
        run = ActiveRun(server, req, panel, RunWorker(cfg, req, server.name), RunProgress())
        fresh = not any(r.panel is panel for r in self._runs.values())
        self._runs[server.id] = run
        self._batch_runs += 1
        self._pod.set_run(server.id, (f"{req.source_name}  ({req.workflow_label})", run.progress))
        if fresh:
            panel.follow(run.progress, server.name)
        w = run.worker
        w.log.connect(lambda msg: self._on_run_log(run, msg))
        w.plan.connect(lambda steps, phases: self._on_progress(run, run.progress.plan, steps, phases))
        w.step.connect(lambda value, vmax: self._on_progress(run, run.progress.step, value, vmax))
        w.phase.connect(lambda label: self._on_progress(run, run.progress.phase, label))
        w.finished_ok.connect(lambda paths, timing: self._on_done(run, paths, timing))
        w.failed.connect(lambda msg: self._on_failed(run, msg))
        w.server_lost.connect(lambda msg: self._on_server_lost(run, msg))
        w.finished.connect(lambda: self._on_run_ended(run))
        w.start()

    def _several(self) -> bool:
        return len(self._runs) > 1 or len(self._pod.slots) > 1

    def _on_run_log(self, run: ActiveRun, msg: str):
        run.panel.append_log(f"[{run.server.name}] {msg}" if run.server.name and self._several() else msg)

    def _on_progress(self, run: ActiveRun, update, *args):
        update(*args)
        if run.panel.following is run.progress:
            run.panel.draw_progress()

    def _on_done(self, run: ActiveRun, paths: list, timing: dict | None = None):
        if run.result == "done":
            return                          # closeEvent has already seen to it
        run.result = "done"
        run.panel.on_done(list(paths), run.req, timing)
        if self._closing:
            return
        self._library.refresh()
        # The source of what just finished now has a video, so it drops out of the picker
        self._refresh_processed_picker()

    def _on_failed(self, run: ActiveRun, message: str):
        run.result, run.message = ("cancelled" if message == "Cancelled" else "failed"), message
        self._on_run_log(run, "Cancelled by user" if run.result == "cancelled" else f"✕ {message}")

    def _on_server_lost(self, run: ActiveRun, message: str):
        """The server went away under this run (or is being stopped): the run
        goes back to the front of the queue instead of failing."""
        run.result, run.message = "lost", message

    def _on_run_ended(self, run: ActiveRun):
        """The worker thread is done and its result is known."""
        run.worker.wait()
        if self._closing:
            return
        run.worker.deleteLater()
        sid = run.server.id
        self._runs.pop(sid, None)
        if run.result == "lost":
            self._batch_runs -= 1
            self._queue.insert(0, run.req)
            self._down.add(sid)
            self._pod.show_down(sid, True)
        elif run.result == "failed":
            self._fails.setdefault(sid, []).append(run.req)
            self._show_error(run)
        elif run.result == "done":
            self._fails[sid] = []
        self._pod.set_run(sid, None)            # a stop that waited for this run happens here
        self._drop_bad_pods()
        self._show_next_on_panel(run)
        if run.result == "lost" and not self._runs and not self._hold and self._servers():
            # Ask first: a ComfyUI that crashed and restarted is up again by
            # now, and the queue can simply carry on.
            run.panel.show_preparing("Checking that ComfyUI is running…")
            self._check_servers(may_launch=False)
            return
        self._pump()
        if not (self._runs or self._queue or self._work_coming()):
            if self._batch_runs >= 2 and self.config.get("alert_sound_enabled", True):
                # Same sound as "a pod is available" — worth walking back to the desk for.
                if alerts.play(self.config.get("alert_sound_path", "")):
                    self._log_everywhere(f"Queue finished ({self._batch_runs} runs) — alert sound played")
            self._batch_runs = 0

    def _show_next_on_panel(self, run: ActiveRun):
        """The tab's progress bar followed this run: move it to another one
        from the same tab, or show how this one ended."""
        panel = run.panel
        if panel.following is not run.progress:
            return
        other = next((r for r in self._runs.values() if r.panel is panel), None)
        if other is not None:
            panel.follow(other.progress, other.server.name, fresh=False)
            return
        panel.unfollow()
        if run.result == "done":
            panel.show_finished(run.progress)
        elif run.result != "lost":
            panel.show_failed(run.progress, run.message)
        else:
            panel.show_waiting("Back in the queue")

    def _drop_bad_pods(self):
        """A pod that fails run after run while another one finishes its own
        is broken (a missing node, a full disk…). Untick it, and give what it
        failed to the pods that work."""
        if not any(self._fails.get(s.id) == [] for s in self._servers()):
            return                          # nothing has worked lately, so there is no telling
        for s in self._pod.servers():
            failed = self._fails.get(s.id, [])
            if len(failed) >= FAILS_IN_A_ROW and s.id not in self._runs:
                self._pod.set_use(s.id, False)
                self._queue[:0] = failed
                self._fails.pop(s.id)
                self._log_everywhere(f"{s.name} failed {len(failed)} runs in a row while another pod finishes its own, "
                                     "so it is unticked and those runs go back in the queue. It is still running: "
                                     "check it, then tick or stop it")

    def _show_error(self, run: ActiveRun):
        """One box for all failures, and not modal: with several pods a queue
        must not end up behind a stack of pop-ups."""
        where = f" on {run.server.name}" if run.server.name else ""
        text = f"{run.req.source_name}{where}:\n{run.message}"
        box = self._error_box
        if box is None:
            box = self._error_box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle("Generation failed")
            box.setWindowModality(Qt.WindowModality.NonModal)
            box.addButton("OK", QMessageBox.ButtonRole.AcceptRole)
        if box.isVisible():
            failed = [*box.property("failed"), text]
        else:
            failed = [text]
        box.setProperty("failed", failed)
        more = len(failed) - 3
        box.setText("\n\n".join(failed[-3:]) + (f"\n\n…and {more} more before these, see the log" if more > 0 else ""))
        box.show()

    def _update_queue_label(self):
        n = len(self._queue)
        tooltip = "\n".join(f"{i + 1}. {r.describe()}" for i, r in enumerate(self._queue))
        next_up = f"{self._queue[0].source_name} ({self._queue[0].workflow_label})" if self._queue else ""
        for p in self._panels.values():
            p.set_queue_status(n, tooltip, next_up, self._hold_reason(), len(self._runs), len(self._saved))
        self._refresh_queue_badges()
        if self._queue_dlg is not None:
            self._queue_dlg.set_items(self._running(), list(self._queue), self._saved)
        self._save_soon()

    def _running(self) -> list[tuple[RunRequest, str]]:
        return [(r.req, r.server.name) for r in self._runs.values()]

    def _refresh_queue_badges(self):
        """Tag the picker tiles for what's running / waiting, so the queue is visible
        right on the thumbnails ('▶ RUNNING', '#1', '#2'…; one image queued twice
        shows both positions)."""
        badges: dict[str, tuple[str, bool]] = {}

        def add(req, label, running):
            if req.source_path is None or req.source_kind != "image":
                return
            key = os.path.normcase(os.path.normpath(str(req.source_path)))
            old = badges.get(key)
            badges[key] = (f"{old[0]} {label}" if old else label, running or bool(old and old[1]))

        for req, _where in self._running():
            add(req, "▶ RUNNING", True)
        for i, req in enumerate(self._queue):
            add(req, f"#{i + 1}", False)
        self._image_browser.set_queue_badges(badges)

    def _panel_for(self, req: RunRequest) -> RunPanel:
        return self._panels.get(req.source_kind, self._image_panel)

    def _show_queue(self):
        """Opens (or raises) the queue view — what's running plus everything
        waiting, with enough detail to spot a run that's already lined up."""
        if self._queue_dlg is None:
            dlg = QueueDialog(self)
            dlg.remove_requested.connect(self._remove_queued)
            dlg.move_requested.connect(self._move_queued)
            dlg.next_requested.connect(self._move_queued_to_next)
            dlg.clear_requested.connect(self._clear_queue)
            dlg.add_saved_requested.connect(self._queue_saved)
            dlg.delete_saved_requested.connect(self._delete_saved)
            self._queue_dlg = dlg
        self._queue_dlg.set_items(self._running(), list(self._queue), self._saved)
        self._queue_dlg.show()
        self._queue_dlg.raise_()
        self._queue_dlg.activateWindow()

    def _queued_duplicate(self, req: RunRequest) -> str:
        """Called by a run panel before it queues anything: names the run
        already running or waiting that this one repeats, or "" if it's new."""
        fp = req.fingerprint()
        for running, where in self._running():
            if running.fingerprint() == fp:
                return f"the run going on right now{f' on {where}' if where else ''}"
        for i, queued in enumerate(self._queue):
            if queued.fingerprint() == fp:
                return f"queue position {i + 1}"
        if any(req.fingerprint() == fp for req in self._saved):
            return "a video saved from last time (see View Queue)"
        return ""

    def _remove_queued(self, index: int):
        if not 0 <= index < len(self._queue):
            return
        req = self._queue.pop(index)
        self._panel_for(req).append_log(f"Removed from queue: {req.describe()}")
        self._update_queue_label()
        self._hold_emptied()

    def _move_queued(self, index: int, delta: int):
        target = index + delta
        if not (0 <= index < len(self._queue) and 0 <= target < len(self._queue)):
            return
        self._queue[index], self._queue[target] = self._queue[target], self._queue[index]
        self._update_queue_label()
        if self._queue_dlg is not None:
            self._queue_dlg.select_position(target)

    def _move_queued_to_next(self, index: int):
        if not 0 < index < len(self._queue):
            return
        self._queue.insert(0, self._queue.pop(index))
        self._update_queue_label()
        if self._queue_dlg is not None:
            self._queue_dlg.select_position(0)

    def _clear_queue(self):
        for req in self._queue:
            self._panel_for(req).append_log(f"Removed from queue: {req.describe()}")
        self._queue.clear()
        self._update_queue_label()
        self._hold_emptied()

    def _cancel(self, panel: RunPanel):
        """A tab's Cancel button: the run it shows, or all of the tab's runs
        when several pods are busy with them."""
        ids = [sid for sid, r in self._runs.items() if r.panel is panel]
        if len(ids) > 1:
            ans = QMessageBox.question(
                self, "Cancel all?",
                f"{len(ids)} videos from this tab are rendering, each on its own pod. Cancel them all?\n\n"
                "To cancel only one, press Cancel in that pod's line at the top.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
        for sid in ids:
            self._cancel_on(sid)

    def _cancel_on(self, server_id: str):
        run = self._runs.get(server_id)
        if run is not None:
            run.worker.cancel()
            self._on_run_log(run, "Cancelling — interrupting the server…")

    def _release_on(self, server_id: str):
        """This pod is being stopped by hand: its run goes back to the queue."""
        run = self._runs.get(server_id)
        if run is not None:
            run.worker.release()

    # ------------------------------------------------------------------ #
    # Player
    # ------------------------------------------------------------------ #

    def _play(self, path: str):
        if not path or not Path(path).exists():
            return
        self._open_player(path, None)

    def _open_player(self, path: str, playlist):
        self._close_player()
        # Every player in this app closes itself once the video ends, and
        # closing destroys it, so the file it played is free again.
        dlg = VideoPlayerDialog(path, self, playlist=playlist, auto_close=True)
        dlg.closed.connect(lambda d=dlg: self._forget_player(d))
        self._player = dlg
        dlg.show()

    def _close_player(self):
        dlg, self._player = self._player, None
        if dlg is None:
            return
        try:
            dlg.close()          # runs release() via closeEvent
        except RuntimeError:     # already destroyed by WA_DeleteOnClose
            pass

    def _forget_player(self, dlg):
        if self._player is dlg:
            self._player = None

    def _on_files_deleting(self, paths: list):
        """The player holds its file open; close it before the delete runs."""
        dlg = self._player
        if dlg is None:
            return
        try:
            if dlg.holds(paths):
                self._close_player()
        except RuntimeError:
            self._player = None

    def _play_list(self, paths: list):
        """Library playback: plays the selection back-to-back and closes
        itself when the last one ends."""
        paths = [p for p in paths if p and Path(p).exists()]
        if not paths:
            return
        self._open_player(paths[0], paths)

    def _on_files_deleted(self, paths: list):
        """A file deleted in one tab is gone for the others too — a tile for a
        file that no longer exists is worse than a slightly stale count."""
        sender = self.sender()
        for browser in (self._image_browser, self._library.browser):
            if browser is not sender:
                browser.remove_paths(paths)

    def _reuse_settings(self, video_path: Path, wf_path: Path, entry: dict):
        """Library → Reuse Settings: switch to the tab this run was made on,
        reload its prompt/LoRAs/seed/steps/source, and let the user tweak
        before pressing Create themselves — nothing is queued here."""
        settings = entry.get("settings") or {}
        # History written by v2.x and earlier: only the removed Video → Extend
        # tab ever stored a value under this key.
        if settings.get("video_input_mode"):
            QMessageBox.information(
                self, "Reuse Settings",
                "This video was made by extending another video, which this app no longer does "
                "(use the ComfyUI Chain Automator for that).\n\n"
                "Its prompt and settings are still shown here in the Library.")
            return
        # Only the Text → Video panel (or the embedded-metadata fallback, for a
        # graph with no loader node) sets text_to_video.
        kind = "text" if settings.get("text_to_video") else "image"
        panel = self._panels[kind]
        self._tabs.setCurrentIndex(TAB_INDEX[kind])

        wf_dir = Path((self.config.get("workflow_dir", "") or "").strip())
        rel = settings.get("workflow")
        if not rel:
            try:
                rel = wf_path.relative_to(wf_dir).as_posix() if str(wf_dir) else wf_path.name
            except ValueError:
                rel = wf_path.name
        if not panel.load_reused_entry(rel, entry, output_dir=video_path.parent):
            panel.append_log(f"⚠ Workflow '{rel}' is no longer on disk — pick one manually; "
                              "the prompt/settings were applied wherever they still matched.")
        panel.append_log(f"This run will save back to {video_path.parent}")

        if kind == "image":
            self._reuse_image_source(panel, video_path)
        else:
            panel.append_log("Reused settings from Library — text to video needs no source; "
                             "tweak the prompt, then Create.")

    def _reuse_image_source(self, panel: RunPanel, video_path: Path):
        """The image an I2V run started from is often a temp/staged upload
        that's long gone by the time someone reviews the result — the
        finished video is always right there, so its first frame is pulled
        as a stand-in starting image instead of hunting for the original."""
        try:
            cache_dir = Path(tempfile.gettempdir()) / "ComfyUI_Video_Creator_Multi_reuse"
            cache_dir.mkdir(parents=True, exist_ok=True)
            # Strip whatever the run that made this video appended (its own
            # workflow label + timestamp) so the new run's own label+stamp
            # doesn't get bolted on top of a copy that's already there.
            labels = _workflow_labels(self.config.get("workflow_dir", ""))
            base = _base_stem(video_path.stem, labels)
            frame_path = cache_dir / f"{base}.png"
            ok = extract_thumbnail(self._ffmpeg(), video_path, frame_path)
        except OSError as e:
            ok = False
            panel.append_log(f"⚠ Could not extract a starting frame from {video_path.name}: {e}")
        if ok:
            panel.set_source(frame_path)
            panel.append_log(f"Reused settings — starting image is {video_path.name}'s first frame")
        else:
            panel.append_log(
                f"⚠ Couldn't extract a starting frame from {video_path.name} — pick a source image, then Create.")

    # ------------------------------------------------------------------ #

    def closeEvent(self, event):
        n, held, kept = len(self._runs), len(self._waiting()), not self._store.problem
        if n or (held and not kept):        # a saved queue loses nothing, so there is nothing to ask
            parts = []
            if n:
                parts.append(f"{n} video{'s are' if n != 1 else ' is'} still rendering and will be " + (
                    f"stopped. {'They are' if n != 1 else 'It is'} saved, and can start over the next time you open the app"
                    if kept else "cancelled"))
            if held:
                parts.append(f"{held} run{'s are' if held != 1 else ' is'} waiting in the queue, which "
                             + ("is saved too" if kept else "isn't saved"))
            ans = QMessageBox.question(
                self, "Quit now?", ".\n".join(parts) + ".\n\nQuit anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # Every pod this session is connected to, whoever started it.
        stop = self._pod.ask_on_quit()
        if stop is None:
            event.ignore()
            return
        self._closing = True
        self._save_queue()                  # now, in case Windows is shutting down and doesn't wait
        for run in self._runs.values():
            run.worker.cancel()
        if self._transfer is not None:
            self._transfer.cancel()
            self._transfer.wait(3000)
        until = time.time() + 6
        for run in self._runs.values():
            run.worker.wait(max(100, int((until - time.time()) * 1000)))
            if run.worker.outcome is not None:          # its video was saved after all: don't make it again
                self._on_done(run, *run.worker.outcome)
        self._save_queue()
        self._store.close()
        self._queue.clear()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            failed = self._pod.shutdown(stop)
        finally:
            QApplication.restoreOverrideCursor()
        if failed:
            QMessageBox.warning(self, "RunPod", f"Couldn't stop {', '.join(failed)}. Stop it in the RunPod console "
                                                "so it doesn't keep billing.")
        self._hold = ""
        self._watch_timer.stop()
        for probe in self._probes.values():
            probe.wait(8000)
        self._close_player()
        if self._queue_dlg is not None:
            self._queue_dlg.close()
        self._image_browser.shutdown()
        self._library.shutdown()
        self.config.save()
        event.accept()
