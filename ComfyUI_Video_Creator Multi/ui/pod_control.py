"""Header widget that starts, watches and stops the RunPod pods.

Owns everything about the pods: which ones this session is connected to, which
of them take runs (their checkbox), what they cost and when they stop.
main_window hands out the runs and tells it what each pod is rendering.

Only existing pods are started and stopped, never created or terminated. See
MULTI_SERVER_PLAN.md for the rules and RUNPOD_POD_CONTROL_PLAN.md for the
zero-GPU check and the soft spend limit.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QWidget

import alerts
import runpod_api
from config import app_dir
from fleet import PodSlot, RunProgress, Server, read_session, write_session
from ui.pod_strip import PodStrip
from ui.pod_worker import PodListWorker, PodStartWorker, PodStopWorker
from ui.pods_dialog import MAX_SERVERS, PodsDialog, QuitPodsDialog, count
from ui.styles import COLORS

SESSION_FILE = "runpod_session.json"

# Every progress line also goes to this file, with a timestamp, so "it said no
# but the pod was fine" can be looked into afterwards.
POD_LOG = "runpod_pod.log"
POD_LOG_MAX_LINES = 2000

POLL_MS = 60_000        # spend moves by cents; once a minute is plenty
STOP_SETTLE = 60        # a stopped pod can still read RUNNING for this long
QUIT_WAIT_MS = 12_000   # how long quitting waits for a half-started pod to back out


def _retire(worker: QThread):
    """`finished` arrives a moment before the thread has really ended, and Qt
    aborts the program if its object goes away first."""
    worker.wait()
    worker.deleteLater()


class PodControl(QWidget):
    servers_changed = pyqtSignal()       # a pod joined, left, or takes runs / no longer does
    joined = pyqtSignal(str, bool)       # pod id, whether its ComfyUI is known to answer
    log = pyqtSignal(str)                # progress lines, echoed into the run panels
    # How looking for a pod ended when it brought none: "local" (switched to
    # Local), "retrying" (Keep Trying), or "stopped" (closed, cancelled, failed
    # or gave up: nothing is looking for a pod).
    launch_ended = pyqtSignal(str)
    cancel_run = pyqtSignal(str)         # pod id: cancel what it is rendering
    release_run = pyqtSignal(str)        # pod id: it is being stopped, give its run back to the queue

    def __init__(self, config, work_coming: Callable[[], bool], parent=None,
                 waiting: Callable[[], int] = lambda: 0):
        """work_coming: is a model check or copy going on, so that idle pods
        are about to be used? waiting: how many videos are in the queue that
        no pod has taken?"""
        super().__init__(parent)
        self._config = config
        self._work_coming = work_coming
        self._waiting = waiting
        self._slots: dict[str, PodSlot] = {}
        self._ours: dict[str, bool] = {}     # pods this app started -> left running on purpose
        self._retired = 0.0                  # spent this session by pods that are gone
        self._total_warned = False
        self._worked = False                 # has any run been handed out?
        self.vanished = False                # the last ticked pod went away without being told to
        self._stopped: dict[str, float] = {}               # pod id -> when it was stopped
        self._start_worker: PodStartWorker | None = None
        self._stop_workers: dict[str, PodStopWorker] = {}
        self._poller: PodListWorker | None = None
        self._poll_started = 0.0
        self._poll_again = False
        self._balance: dict = {}             # last account_balance() result
        self._asking = False                 # a dialog about which pods to use is open
        self._look = True                    # look for missing pods by itself? Off after Stop and the like
        self._looking_for = 0                # how many it is looking for between tries
        self._last_try = 0.0                 # when pods were last asked
        self._last_answer = ""               # what came of that, for the status line
        self._quiet = False                  # the start going on is such a try, not something the user asked for
        self._quiet_log: list[str] = []
        self._retry_deadline = 0.0           # epoch seconds; 0 = not retrying
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.timeout.connect(self._retry_tick)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        # The coloured dot carries the status; the text stays one light colour.
        self._spend_lbl = QLabel("")
        lay.addWidget(self._spend_lbl)
        max_lbl = QLabel("Max servers:")
        lay.addWidget(max_lbl)
        # Starts at the default from Settings each time. A change here is for
        # this session only, so trying 6 once doesn't make it 6 every time.
        self._max_spin = QSpinBox()
        self._max_spin.setRange(1, MAX_SERVERS)
        self._max_default = self._saved_max()
        self._max_spin.setValue(self._max_default)
        self._max_seen = self._max_default
        self._max_spin.valueChanged.connect(self._on_max_changed)
        self._max_spin.setFixedWidth(62)
        lay.addWidget(self._max_spin)
        tip = ("The most pods to start for the queue. If fewer are available it runs on the ones it gets.\n"
               "Counts until you close the app; what it opens with is set in Settings, under RunPod.\n"
               "Lowering this doesn't stop a pod that is already up: untick it or stop it in its line.")
        for w in (max_lbl, self._max_spin):
            w.setToolTip(tip)
        self._btn = QPushButton("Start Pods")
        self._btn.setObjectName("secondary_btn")
        self._btn.clicked.connect(self._on_button)
        lay.addWidget(self._btn)

        # The pod lines. main_window puts this under the header. Queued, so a
        # line may be taken away while its own button is being handled.
        self.strip = PodStrip()
        queued = Qt.ConnectionType.QueuedConnection
        self.strip.use_changed.connect(self._on_use_changed, queued)
        self.strip.stop_clicked.connect(self._on_stop_clicked, queued)
        self.strip.cancel_clicked.connect(self.cancel_run, queued)
        self.strip.cancel_start.connect(self.cancel_start, queued)
        self.strip.try_now.connect(self._try_now, queued)
        self.strip.stop_looking.connect(lambda: self._stop_looking("you pressed Stop Looking"), queued)

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll)
        self._poll_timer.start(POLL_MS)
        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self._tick)
        self._tick_timer.start(1000)
        self.log.connect(self._write_log)
        self._refresh()

    def _write_log(self, msg: str):
        """Mirror every pod line to a file next to the EXE."""
        path = self._base_dir() / POD_LOG
        try:
            if path.exists() and path.stat().st_size > 300_000:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                path.write_text("\n".join(lines[-POD_LOG_MAX_LINES:]) + "\n", encoding="utf-8")
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}\n")
        except OSError:
            pass

    # ------------------------------------------------------------------ #
    # What main_window asks
    # ------------------------------------------------------------------ #

    @property
    def slots(self) -> list[PodSlot]:
        return list(self._slots.values())

    def servers(self) -> list[Server]:
        """The pods that take runs, in the order they joined."""
        return [Server(s.id, s.url, s.name) for s in self._slots.values() if s.takes_runs]

    @property
    def looking(self) -> bool:
        """Is a pod being looked for, or the user being asked about it?"""
        return self._start_worker is not None or self._retry_deadline > 0 or self._asking

    def why_none(self) -> str:
        """Pods are connected but none takes runs: "watch" (one is still
        coming up), "limit", "stopping", "unchecked", or "" with no pods."""
        used = [s for s in self._slots.values() if s.use and not s.gone]
        if any(not s.gpu_ok for s in used):
            return "watch"
        if any(s.limit_hit for s in used):
            return "limit"
        if used:
            return "stopping"
        return "unchecked" if any(not s.gone for s in self._slots.values()) else ""

    def can_start(self) -> bool:
        return runpod_api.have_key()

    def limit_message(self) -> str:
        """Why no new run may start because of a spend limit, or ""."""
        per, total = self._limits()
        if self._over_total():
            return (f"The pods have used ${self.session_spend:.2f} of the ${total:.2f} total limit for this "
                    "session, so no new runs are being started.\n\nRaise the total limit in Settings, or press "
                    "Start Pods to begin a new count.")
        if self._slots and not self.servers() and self.why_none() == "limit":
            return (f"Every pod in use has reached the ${per:.2f} spend limit, so no new runs are being "
                    "started.\n\nRaise the limit in Settings to keep going.")
        return ""

    def set_run(self, pod_id: str, run: tuple[str, RunProgress] | None):
        """What this pod is rendering now; None once its run has ended, which
        is when a stop that was waiting for it happens."""
        slot = self._slots.get(pod_id)
        if slot is None:
            return
        slot.run = run
        if run is not None:
            self._worked = True
            slot.idle_deadline = 0.0
        elif slot.gone:
            del self._slots[pod_id]
        elif slot.stop_after:
            self._stop(slot, "its last video is done")
        else:
            self._check_limits()
        self._refresh()

    def show_down(self, pod_id: str, down: bool):
        slot = self._slots.get(pod_id)
        if slot is not None and slot.down != down:
            slot.down = down
            if down:
                self._poll()            # is the pod itself still there?
            self._refresh()

    def set_use(self, pod_id: str, use: bool):
        """Tick or untick a pod."""
        slot = self._slots.get(pod_id)
        if slot is None or slot.use == use:
            return
        slot.use = use
        slot.idle_deadline = 0.0
        if use:
            self._check_limits()
        self._refresh()
        self.servers_changed.emit()

    def settle(self):
        """The runs have been handed out. A pod left with nothing to do starts
        its idle countdown, so it doesn't bill until the slowest one is done.
        Not before the first run: you may still be writing prompts."""
        minutes = int(self._config.get("runpod_idle_stop_min", 0) or 0)
        coming = self._work_coming()
        for slot in self._slots.values():
            idle = (minutes > 0 and slot.use and slot.run is None and not slot.stopping and not slot.gone
                    and not coming and (self._worked or slot.down))
            if not idle:
                slot.idle_deadline = 0.0
            elif not slot.idle_deadline:
                slot.idle_deadline = time.time() + minutes * 60
                self.log.emit(f"RunPod: {slot.name} has nothing to do; it stops at "
                              f"{time.strftime('%H:%M', time.localtime(slot.idle_deadline))} ({minutes} min) "
                              "unless it gets a run")
        self._refresh()

    def settings_changed(self):
        if self._saved_max() != self._max_default:       # a new default counts right away too
            self._max_default = self._saved_max()
            self._max_spin.setValue(self._max_default)
        self._check_limits()
        self._refresh()
        self.servers_changed.emit()

    # ------------------------------------------------------------------ #
    # Joining and leaving
    # ------------------------------------------------------------------ #

    def _base_dir(self) -> Path:
        return Path(self._config.get("_base_dir", str(app_dir())))

    def _save_session(self):
        write_session(self._base_dir() / SESSION_FILE, self._ours)

    def _join(self, record: dict, url: str = "", owned: bool = True, answers: bool = False):
        """Connect a pod and switch to RunPod mode. answers: its GPU and its
        ComfyUI have both been checked."""
        pod_id = record["id"]
        if pod_id in self._slots:
            return
        url = url or runpod_api.proxy_url(pod_id)
        slot = PodSlot(pod_id, url, record.get("name") or pod_id, owned, record=record,
                       gpu_ok=answers or runpod_api.gpu_state(record) == "ok")
        # Spent before this session had it. A record without its uptime can't tell.
        slot.base_spend = slot.spend if answers or record.get("runtime") else None
        # Kept in the order from Settings, so the best pod is offered work first.
        order = list(self._config.get("runpod_pod_order", []) or [])
        self._slots = {s.id: s for s in sorted(
            [*self._slots.values(), slot], key=lambda s: order.index(s.id) if s.id in order else len(order))}
        self.vanished = False
        if owned:
            self._ours[pod_id] = False
            self._save_session()
        self._config.set("mode", "runpod")
        self._point_config_at_a_pod()
        self._config.save()
        self._check_limits()                     # it may be past its limit already
        self.joined.emit(pod_id, answers)
        self._refresh()
        self.servers_changed.emit()
        self._poll()

    def _point_config_at_a_pod(self):
        """The saved URL is what the LoRA list is fetched from: keep it on a
        pod that is up."""
        urls = [s.url for s in self._slots.values() if not s.gone]
        if urls and self._config.get("runpod_url", "") not in urls:
            self._config.set("runpod_url", urls[0])

    def _leave(self, slot: PodSlot, vanished: bool = False):
        """The pod isn't running any more."""
        self._retired += slot.session_spend
        slot.base_spend = slot.spend
        self._ours.pop(slot.id, None)
        self._save_session()
        if slot.run is not None:
            slot.gone = True                     # its line goes when its run has been handed back
        else:
            self._slots.pop(slot.id, None)
        self._point_config_at_a_pod()
        self.vanished = vanished and not self._in_use()
        self._refresh()
        self.servers_changed.emit()

    # ------------------------------------------------------------------ #
    # Launch
    # ------------------------------------------------------------------ #

    @property
    def max_servers(self) -> int:
        return self._max_spin.value()

    def _saved_max(self) -> int:
        try:
            n = int(self._config.get("runpod_max_servers", 2) or 1)
        except (TypeError, ValueError):
            n = 2
        return min(max(n, 1), MAX_SERVERS)

    def _on_max_changed(self, value: int):
        if value > self._max_seen:
            self._look = True
            self._last_try = time.time() - self._fill_every() + 3       # a moment to click on to 6
        self._max_seen = value

    def _in_use(self) -> int:
        """Pods that fill a place: a ticked one that is staying."""
        return len([s for s in self._slots.values() if s.use and not (s.gone or s.stopping or s.stop_after)])

    def check_on_launch(self) -> bool | None:
        """The app has just opened: offer the pods that are up (this app's from
        last time, or started elsewhere), and to start some. Whether the answer
        led to a pod; None if there was nothing to ask."""
        if not runpod_api.have_key():
            return None
        self._ours = read_session(self._base_dir() / SESSION_FILE)
        try:
            running = self._running()
        except runpod_api.RunPodError as e:
            self.log.emit(f"RunPod: couldn't list pods ({e})")
            return None
        up = {p.get("id") for p in running}
        self._ours = {pid: left for pid, left in self._ours.items() if pid in up}
        self._save_session()
        if running and not self._ours and not self._config.is_runpod():
            names = ", ".join(p.get("name") or p.get("id", "?") for p in running)
            self.log.emit(f"RunPod: {names} running (started outside the app). In Local mode, so not used")
            return None
        if running or self._config.get("runpod_auto_prompt", True):
            return self._choose_or_say(running, "Start RunPod pods for this session?")
        return None

    def launch_for_runs(self):
        """Runs are waiting and no pod is connected. Pods that are up are
        offered first, otherwise it starts them without asking (Create already
        said so). Pods arrive through `joined`, no pods through launch_ended."""
        self.vanished = False
        self._look = True
        if self._start_worker is not None or self._asking:
            self._quiet = False         # the runs wait for this one now, so say how it ends
            return                      # already on it; its outcome will follow
        if self._retry_deadline:
            self.launch_ended.emit("retrying")
            return
        try:
            running = self._running()
        except runpod_api.RunPodError as e:
            self.log.emit(f"RunPod: couldn't list pods ({e})")
            QMessageBox.warning(self, "RunPod", f"Couldn't reach RunPod to start a pod:\n\n{e}")
            self.launch_ended.emit("stopped")
            return
        if not running:
            self.start_pods(max(1, self.max_servers - self._in_use()))
        else:
            self._choose_or_say(running)

    def _choose_or_say(self, running: list[dict], question: str = "") -> bool:
        chosen = self._choose(running, question)
        if not chosen:
            self.launch_ended.emit("stopped")
        return chosen

    def _running(self) -> list[dict]:
        """Pods on the account that are up and not connected, this app's first.
        One that is still booting counts: it is on its way."""
        just_stopped = {pid for pid, at in self._stopped.items() if time.time() - at < STOP_SETTLE}
        pods = [p for p in runpod_api.live_pods()
                if runpod_api.gpu_state(p) in ("ok", "pending")
                and p.get("id") not in self._slots and p.get("id") not in just_stopped]
        return sorted(pods, key=lambda p: p.get("id") not in self._ours)

    def _choose(self, running: list[dict], question: str) -> bool:
        """The pods dialog. True if it led to a pod, or to looking for one."""
        ours = [p for p in running if p.get("id") in self._ours]
        opener, notes = question, {}
        if running:
            n = len(running)
            opener = f"{count(n, 'pod')} {'is' if n == 1 else 'are'} already running."
            crashed = [p for p in ours if not self._ours[p["id"]]]
            if crashed and not self._slots:
                opener += " The app didn't shut down cleanly last time, so check that you still want " + (
                    "it." if n == 1 else "them.")
            for p in running:
                notes[p["id"]] = ("started by this app" if p["id"] in self._ours else "started elsewhere")
                if runpod_api.gpu_state(p) == "pending":
                    notes[p["id"]] = "still booting"
        elif self._slots:
            opener = f"{self._in_use()} of at most {count(self.max_servers, 'pod')} in use."
        dlg = PodsDialog(running, opener, notes, self.max_servers, self._in_use(), self._stop_unconnected, self)
        self._asking = True
        try:
            accepted = dlg.exec()
        finally:
            self._asking = False
        if not accepted:
            if running:
                self.log.emit("RunPod: running pods left alone. The header button brings this list back")
            return False
        self._max_spin.setValue(dlg.max_servers)
        self._look = True
        if not self._new_count():
            return False
        picked, starts = dlg.picked, dlg.starts
        for pod in running:
            if pod["id"] in picked:
                owned = pod["id"] in self._ours
                self.log.emit(f"RunPod: using {pod.get('name') or pod['id']}, already running"
                              + ("" if owned else ". It was started outside the app, so a spend limit won't stop it"))
                self._join(pod, owned=owned)
        if starts:
            self.start_pods(starts)
        return bool(picked or starts)

    def _stop_unconnected(self, pod_id: str) -> bool:
        """The dialog's Stop button, for a pod this session isn't using."""
        ok = runpod_api.stop_pod(pod_id)
        self.log.emit(f"RunPod: {pod_id} " + ("stopped" if ok else "could NOT be stopped"))
        if ok:
            self._stopped[pod_id] = time.time()
            self._ours.pop(pod_id, None)
            self._save_session()
        return ok

    def _on_button(self):
        if self._retry_deadline:
            self.cancel_retry("cancelled")
            return
        if not runpod_api.have_key():
            QMessageBox.warning(self, "No API key",
                                f"Add your RunPod key to {runpod_api.KEY_FILE_NAME} next to the app.")
            return
        try:
            running = self._running()
        except runpod_api.RunPodError as e:
            QMessageBox.warning(self, "RunPod", f"Couldn't reach RunPod:\n\n{e}")
            return
        self._look = True
        want = self.max_servers - self._in_use()
        if running or want < 1:
            self._choose_or_say(running)
        elif self._new_count():
            self.start_pods(want)

    def _new_count(self) -> bool:
        """Past the total limit, starting pods means starting a new count: ask."""
        if not self._over_total():
            return True
        _per, total = self._limits()
        ans = QMessageBox.question(
            self, "Total spend limit reached",
            f"The pods have used ${self.session_spend:.2f} of the ${total:.2f} total limit.\n\n"
            "Start counting again from $0.00 and go on?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return False
        self._retired = 0.0
        self._total_warned = False
        for slot in self._slots.values():
            slot.base_spend = slot.spend
        self._check_limits()
        return True

    def start_pods(self, want: int, quiet: bool = False):
        """Bring up as many as `want` more pods, in the background. quiet: the
        app is filling up missing pods by itself, so no pop-ups."""
        if self._start_worker is not None or want < 1:
            return
        self._quiet, self._quiet_log = quiet, []
        w = PodStartWorker(list(self._config.get("runpod_pod_order", []) or []), want,
                           list(self._config.get("runpod_gpu_order", []) or []), skip=set(self._slots))
        w.log.connect(self._on_start_log)
        w.ready.connect(self._on_ready)
        w.ended.connect(self._on_ended)
        w.failed.connect(self._on_failed)
        w.finished.connect(self._start_finished)
        self._start_worker = w
        self._start_result: tuple[int, str, str] | None = None      # (came up, misses, error)
        if quiet:
            self._looking_for = want
            self.strip.set_status(f"Looking for {want} more: asking now…", looking=True, busy=True)
        else:
            self.log.emit(f"RunPod: looking for {'a pod' if want == 1 else f'up to {want} pods'}")
            self.strip.set_status(f"Starting {'a pod' if want == 1 else f'up to {want} pods'}…")
        w.start()
        self._refresh()

    def cancel_start(self):
        self._look = False              # you want no more than there are
        if self._start_worker is not None:
            self._start_worker.cancel()
            self.strip.set_status("Cancelling, and stopping any pod that was still starting…")
        self.cancel_retry("cancelled", tell=False)

    def _on_start_log(self, msg: str):
        w = self._start_worker
        if self._quiet:                 # every two minutes the same: keep it out of the log unless a pod comes up
            self._quiet_log.append(f"{time.strftime('%H:%M:%S')} {msg.strip()}")
            if w is not None and not w.cancelled:
                self.strip.set_status(f"Looking for {self._looking_for} more  ·  {msg.strip()}", looking=True, busy=True)
            return
        if w is not None and not w.cancelled:
            self.strip.set_status(f"Starting pods  ·  {msg.strip()}")
        self.log.emit(msg)

    def _on_ready(self, pod_id: str, url: str, record: dict):
        name = record.get("name") or pod_id
        self.log.emit(f"RunPod: {name} is ready")
        if self._retry_deadline:
            # You walked away expecting this, so make some noise and come to
            # the front. The pod is billing from now on.
            self._retry_deadline = 0.0
            self._retry_timer.stop()
            self._alert()
            win = self.window()
            win.raise_()
            win.activateWindow()
        self._join(record, url, answers=True)

    def _on_ended(self, came_up: int, misses: str):
        self._start_result = (came_up, misses, "")

    def _on_failed(self, error: str):
        self._start_result = (0, "", error)

    def _start_finished(self):
        """The starter is done; every pod it got has joined by now."""
        w, self._start_worker = self._start_worker, None
        if w is None:
            return
        came_up, misses, error = self._start_result or (0, "", "")
        cancelled, stuck = w.cancelled, dict(w.stuck)
        _retire(w)
        self._last_try = time.time()
        self._last_answer = self._sum_up(misses, error)
        quiet, self._quiet = self._quiet, False
        if quiet:
            if came_up or stuck or cancelled:
                for line in self._quiet_log:
                    self._write_log("  " + line)
            else:
                self._write_log(f"RunPod: looked for {self._looking_for} more, {self._last_answer}")
        self.strip.set_status("")
        self._refresh()
        if stuck:
            self._ours.update({pid: False for pid in stuck})     # so the next launch brings it up too
            self._save_session()
            box = QMessageBox(QMessageBox.Icon.Warning, "A pod is still running",
                              f"{count(len(stuck), 'pod')} started but didn't work, and could not be stopped: "
                              f"{', '.join(stuck.values())}.\n\nStop it in the RunPod console so it doesn't keep billing.",
                              QMessageBox.StandardButton.Ok, self)
            box.setWindowModality(Qt.WindowModality.NonModal)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.show()
        if came_up:
            return
        if quiet:                       # the pods that are up just carry on; _fill tries again
            return
        if error:
            # A key or rate-limit problem: every later try would fail the same
            # way, so stop trying rather than nagging every ten minutes.
            if self._retry_deadline:
                self.cancel_retry("RunPod returned an error", tell=False)
                self._alert()
            QMessageBox.warning(self, "RunPod", error)
            self.launch_ended.emit("stopped")
        elif cancelled:
            self.log.emit("RunPod: cancelled")
            self.launch_ended.emit("stopped")
        elif self._retry_deadline:
            self.log.emit("RunPod: still nothing free")
            self._schedule_next()
        elif self._in_use():
            self.log.emit(f"RunPod: no more pods are available now, so it carries on with {self._in_use()}")
        else:
            self._none_available(misses)

    # ------------------------------------------------------------------ #
    # Filling up to Max servers: a pod that was taken may be free later
    # ------------------------------------------------------------------ #

    def _fill_every(self) -> float:
        """Seconds between two tries; 0 = off."""
        return max(0, int(self._config.get("runpod_fill_interval_min", 2) or 0)) * 60

    def _missing(self) -> int:
        """How many pods to look for by itself: up to Max servers, but never
        more than there are videos waiting for one. An unticked pod keeps its
        place, because unticking means "fewer", not "another one"."""
        here = [s for s in self._slots.values() if not (s.gone or s.stopping or s.stop_after)]
        if (not self._look or not self._fill_every() or not any(s.use for s in here) or self._retry_deadline
                or self._asking or self._work_coming() or self._over_total() or self._config.get("mode") != "runpod"):
            return 0
        free = sum(1 for s in here if s.use and s.run is None)      # about to take one itself
        return max(0, min(self.max_servers - len(here), self._waiting() - free))

    def _fill(self):
        if self._start_worker is not None:
            return
        want = self._missing()
        if not want:
            if self._looking_for:
                self._looking_for = 0
                self.strip.set_status("")
            return
        every = self._fill_every()
        if not self._looking_for:
            self.log.emit(f"RunPod: {self._in_use()} of {count(self.max_servers, 'pod')} in use. While videos are "
                          f"waiting it looks for {want} more every {every / 60:g} min")
        self._looking_for = want
        left = self._last_try + every - time.time()
        if left <= 0:
            self.start_pods(want, quiet=True)
            return
        self.strip.set_status(f"Looking for {want} more, next try in {int(left) // 60}:{int(left) % 60:02d}"
                              + (f"  ·  {self._last_answer}" if self._last_answer else ""), looking=True)

    def _sum_up(self, misses: str, error: str) -> str:
        at = time.strftime("%H:%M")
        if error:
            return f"{at}: {error}"
        lines = misses.splitlines()
        up = [m.split(": ")[0] for m in lines if runpod_api.LEFT_ALONE in m]
        text = f"{at}: {count(len(lines) - len(up), 'pod')} asked, none free" if len(lines) > len(up) else ""
        if up:
            text += ("  ·  " if text else "") + f"{', '.join(up)} is running but not used, press Add Pods to use it"
        return text

    def _try_now(self):
        self._last_try = 0.0
        self._fill()

    def _stop_looking(self, why: str):
        """Until Add Pods, a higher Max servers or a new start."""
        if self._look and self._fill_every() and (self._looking_for or self._waiting()):
            self.log.emit(f"RunPod: no longer looking for more pods ({why}). Add Pods starts it again")
        self._look = False
        self._looking_for = 0
        if self._start_worker is None:
            self.strip.set_status("")
        elif self._quiet:
            self._start_worker.cancel()
            self.strip.set_status("Cancelling, and stopping any pod that was still starting…")

    # ------------------------------------------------------------------ #
    # Keep trying
    # ------------------------------------------------------------------ #

    def _alert(self):
        if self._config.get("alert_sound_enabled", True):
            alerts.play(self._config.get("alert_sound_path", ""))

    def _none_available(self, misses: str):
        """Nothing could be started and nothing is connected."""
        interval = int(self._config.get("runpod_retry_interval_min", 10) or 10)
        window = int(self._config.get("runpod_retry_window_min", 120) or 120)
        per, total = self._limits()
        guard = ("Pods that free up will start and begin billing while you're away. Your spend limit "
                 "will stop them." if per > 0 or total > 0 else
                 "WARNING: no spend limit is set, so pods found while you're away will run until you stop "
                 "them. Set one in Settings first.")
        left_alone = runpod_api.LEFT_ALONE in misses
        box = QMessageBox(self)
        box.setWindowTitle("No pods available")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            "None of your stopped pods can start right now.\n\n"
            "This usually means the machines they're pinned to have their GPUs rented out.\n\n"
            + ("A pod that is already running was left alone; you can use that one instead.\n\n" if left_alone else "")
            + f"Keep trying every {interval} min for the next {window // 60}h {window % 60:02d}m, and alert you "
              f"when any free up?\n\n{guard}")
        if misses:
            box.setDetailedText(misses)     # per pod, so "all busy" can be told from one odd error
        use_btn = box.addButton("Use a Running Pod…", QMessageBox.ButtonRole.YesRole) if left_alone else None
        retry_btn = box.addButton("Keep Trying", QMessageBox.ButtonRole.AcceptRole)
        local_btn = box.addButton("Switch to Local", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(use_btn or retry_btn)
        self._asking = True
        try:
            box.exec()
        finally:
            self._asking = False
        clicked = box.clickedButton()
        if use_btn is not None and clicked is use_btn:
            self.launch_for_runs()
        elif clicked is retry_btn:
            self._retry_deadline = time.time() + window * 60
            self.log.emit(f"RunPod: every pod is busy. Trying again every {interval} min until "
                          f"{time.strftime('%H:%M', time.localtime(self._retry_deadline))}")
            self._schedule_next()
            self.launch_ended.emit("retrying")
        elif clicked is local_btn:
            self._config.set("mode", "local")
            self._config.save()
            self.servers_changed.emit()
            self.launch_ended.emit("local")
        else:
            self.launch_ended.emit("stopped")

    def cancel_retry(self, why: str, tell: bool = True):
        if not self._retry_deadline:
            return
        self._retry_deadline = 0.0
        self._retry_timer.stop()
        self.log.emit(f"RunPod: stopped retrying ({why})")
        if self._start_worker is not None:
            self._start_worker.cancel()          # a try is going on; it reports when it is done
        elif tell:
            self.launch_ended.emit("stopped")
        self._refresh()

    def _schedule_next(self):
        remaining = self._retry_deadline - time.time()
        if remaining <= 0:
            self._give_up()
            return
        interval = int(self._config.get("runpod_retry_interval_min", 10) or 10) * 60
        wait = min(interval, remaining)          # don't overshoot the deadline by a whole interval
        self._retry_timer.start(int(wait * 1000))
        self._refresh()

    def _retry_tick(self):
        if not self._retry_deadline:
            return
        if time.time() >= self._retry_deadline:
            self._give_up()
        elif self._in_use():                     # one was picked by hand meanwhile
            self._retry_deadline = 0.0
            self._refresh()
        else:
            self.start_pods(self.max_servers)

    def _give_up(self):
        self._retry_deadline = 0.0
        self._retry_timer.stop()
        self.log.emit("RunPod: gave up, no pod became available in the retry window")
        self._alert()
        self._refresh()
        self.launch_ended.emit("stopped")

    # ------------------------------------------------------------------ #
    # Stop, and the checkbox
    # ------------------------------------------------------------------ #

    def _on_use_changed(self, pod_id: str, use: bool):
        slot = self._slots.get(pod_id)
        if slot is None:
            return
        per, total = self._limits()
        if use and slot.owned and (runpod_api.limit_state(slot.record, per) == "over" or self._over_total()):
            # Ticking it would only make the limit stop it.
            self._refresh()
            QMessageBox.information(self, "Spend limit reached",
                                    f"{slot.name} can't take runs: a spend limit has been reached. Raise it in "
                                    "Settings first. The pod keeps running.")
            return
        self.set_use(pod_id, use)
        if use:
            self.log.emit(f"RunPod: {slot.name} is ticked, so it takes runs again")
        else:
            self.log.emit(f"RunPod: {slot.name} is unticked. "
                          + ("It finishes this video and then takes no more. " if slot.run is not None else "")
                          + "It keeps running, and billing, until you stop it")

    def _on_stop_clicked(self, pod_id: str):
        slot = self._slots.get(pod_id)
        if slot is None or slot.stopping or slot.gone:
            return
        if slot.run is None:
            self._stop_looking("you stopped a pod")
            self._stop(slot, "you pressed Stop", quiet=False)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(f"Stop {slot.name}?")
        box.setText(f"{slot.name} is still rendering {slot.run[0]}.")
        box.setInformativeText("Stop Now: the video goes back to the front of the queue and starts over on "
                               "another pod.\nAfter This Video: the pod finishes it, then stops.")
        after = box.addButton("After This Video", QMessageBox.ButtonRole.AcceptRole)
        now = box.addButton("Stop Now", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(after)
        box.exec()
        if self._slots.get(pod_id) is not slot or slot.stopping or slot.gone:
            return                               # it went away while this was open
        if box.clickedButton() in (now, after):
            self._stop_looking("you stopped a pod")
        if box.clickedButton() is now:
            if slot.run is not None:
                self.release_run.emit(pod_id)
            self._stop(slot, "you pressed Stop", quiet=False)
        elif box.clickedButton() is after:
            if slot.run is None:                 # finished while this was open
                self._stop(slot, "you pressed Stop", quiet=False)
                return
            slot.stop_after = True
            self.log.emit(f"RunPod: {slot.name} stops after this video")
            self._refresh()
            self.servers_changed.emit()

    def _stop(self, slot: PodSlot, why: str, quiet: bool = True, vanished: bool = False):
        """quiet: nobody is waiting for this one, so a failure goes to the log
        and is tried again, instead of a pop-up. vanished: the pod broke, so
        waiting runs should look for another one."""
        if slot.stopping or slot.id in self._stop_workers:
            return
        slot.stopping = True
        slot.idle_deadline = 0.0
        self.log.emit(f"RunPod: stopping {slot.name} ({why})")
        w = PodStopWorker(slot.id)
        self._stop_workers[slot.id] = w
        w.done.connect(lambda pid, ok: self._on_stopped(pid, ok, quiet, vanished))
        w.finished.connect(lambda pid=slot.id: _retire(self._stop_workers.pop(pid)))
        w.start()
        self._refresh()
        self.servers_changed.emit()

    def _on_stopped(self, pod_id: str, ok: bool, quiet: bool, vanished: bool):
        slot = self._slots.get(pod_id)
        if slot is None:
            return
        self.log.emit(f"RunPod: {slot.name} " + ("stopped" if ok else "could NOT be stopped"))
        if ok:
            self._stopped[pod_id] = time.time()
            self._leave(slot, vanished)
            return
        slot.stopping = slot.stop_after = False
        self._refresh()
        self.servers_changed.emit()
        if not quiet:
            QMessageBox.warning(self, "RunPod", f"Couldn't stop {slot.name}. Stop it in the RunPod console so it "
                                                "doesn't keep billing.")

    # ------------------------------------------------------------------ #
    # Once a minute: still there, and what has it cost?
    # ------------------------------------------------------------------ #

    def _poll(self):
        if not self._slots:
            return
        if self._poller is not None:
            self._poll_again = True
            return
        self._poll_started = time.time()
        self._poll_again = False
        self._poller = PodListWorker(set(self._slots))
        self._poller.done.connect(self._on_polled)
        self._poller.balance.connect(self._on_balance)
        self._poller.finished.connect(self._poll_finished)
        self._poller.start()

    def _poll_finished(self):
        w, self._poller = self._poller, None
        if w is not None:
            _retire(w)
        if self._poll_again:
            self._poll()

    def _on_balance(self, info: dict, _error: str):
        if info:
            self._balance = info
            self._refresh()

    def _on_polled(self, pods: list, error: str):
        if error:
            return                               # transient; try again next minute
        by_id = {p.get("id"): p for p in pods}
        for slot in self.slots:
            if slot.joined_at > self._poll_started or slot.stopping or slot.gone:
                continue                         # this list is older than what is known already
            pod = by_id.get(slot.id, {})
            state = runpod_api.gpu_state(pod)
            if state == "ok":
                slot.record = pod
                if slot.base_spend is None:
                    slot.base_spend = slot.spend
                if not slot.gpu_ok:
                    slot.gpu_ok = True
                    self.servers_changed.emit()
            elif state == "none" and slot.owned:
                # Up without a GPU: it bills, and would render on the CPU.
                self._stop(slot, "it lost its GPU", vanished=True)
            elif state != "pending":
                self.log.emit(f"RunPod: {slot.name} is no longer running")
                self._leave(slot, vanished=True)
            elif not slot.gpu_ok and time.time() - slot.joined_at > runpod_api.RUNTIME_GRACE:
                self.log.emit(f"RunPod: {slot.name} never reported a GPU, so it isn't used. It is still running")
                self._leave(slot, vanished=True)
        self._check_limits()
        self._refresh()

    def _tick(self):
        self._fill()
        if not self._slots:
            return
        now = time.time()
        for slot in self.slots:
            if slot.idle_deadline and now >= slot.idle_deadline:
                slot.idle_deadline = 0.0
                if slot.use and slot.run is None and not self._work_coming():
                    self._stop(slot, "idle")
        every = max(5, (len(self._slots) + 1) * 60 / runpod_api.CHECKS_PER_MINUTE)
        if any(not s.gpu_ok for s in self._slots.values()) and now - self._poll_started > every:
            self._poll()
        self.strip.show_pods(self.slots)

    # ------------------------------------------------------------------ #
    # Spend limits
    # ------------------------------------------------------------------ #

    def _limits(self) -> tuple[float, float]:
        """(per pod, all pods together) in USD; 0 = off."""
        return (float(self._config.get("runpod_spend_limit", 0) or 0),
                float(self._config.get("runpod_total_limit", 0) or 0))

    @property
    def session_spend(self) -> float:
        """What all pods together have cost while this app had them."""
        return self._retired + sum(s.session_spend for s in self._slots.values())

    def _over_total(self) -> bool:
        _per, total = self._limits()
        return total > 0 and self.session_spend >= total

    def _check_limits(self):
        """A pod past a limit takes no more runs and stops when it is free. Two
        exceptions: a pod started outside the app isn't this app's to stop, and
        an unticked one is in use for something else."""
        per, total = self._limits()
        warn_at = float(self._config.get("runpod_spend_warn_fraction", 0.8) or 0.8)
        over_total, spent = self._over_total(), self.session_spend
        if total > 0 and not over_total and spent >= total * warn_at and not self._total_warned:
            self._total_warned = True
            self.log.emit(f"RunPod: ${spent:.2f} of the ${total:.2f} total limit is spent")
        changed = False
        for slot in self.slots:
            if slot.gone or slot.stopping:
                continue
            state = runpod_api.limit_state(slot.record, per, warn_at)
            if state == "warn" and not slot.warned:
                slot.warned = True
                left = runpod_api.projected_runtime(slot.record, per)
                self.log.emit(f"RunPod: {slot.name} has used ${slot.spend:.2f} of its ${per:.2f} limit, about "
                              f"{runpod_api.format_duration(left)} left")
            over = state == "over" or over_total
            if over != slot.limit_hit:
                slot.limit_hit = over
                changed = True
                if over:
                    which = f"its ${per:.2f} limit" if state == "over" else f"the ${total:.2f} total limit"
                    then = ("it is unticked, so it is left running" if not slot.use else
                            "it takes no more runs, but was started outside the app, so stop it yourself"
                            if not slot.owned else "it stops after this video" if slot.run is not None
                            else "it stops now")
                    self.log.emit(f"RunPod: {slot.name} has reached {which}: {then}")
            if slot.limit_hit and slot.owned and slot.use:
                self._stop_looking("a spend limit is reached")
                if slot.run is None:
                    self._stop(slot, "spend limit")
        if changed:
            self.servers_changed.emit()

    # ------------------------------------------------------------------ #
    # On screen
    # ------------------------------------------------------------------ #

    def _refresh(self):
        self.strip.show_pods(self.slots)
        starting = self._start_worker is not None
        self._btn.setText("Stop Retrying" if self._retry_deadline else "Add Pods" if self._slots else "Start Pods")
        self._btn.setEnabled(bool(self._retry_deadline) or not starting)
        self._btn.setToolTip("" if self._retry_deadline else
                             "Start pods until Max servers are up, in the order from Settings.\n"
                             "Pods that are already running are offered first.")
        if self._slots:
            self._show_spend()
        elif self._retry_deadline:
            nxt = time.time() + max(self._retry_timer.remainingTime(), 0) / 1000
            when = "now" if starting else time.strftime("%H:%M", time.localtime(nxt))
            until = time.strftime("%H:%M", time.localtime(self._retry_deadline))
            self._set_status("warning", f"Retrying: next {when}, until {until}")
        else:
            self._set_status("", "")

    def _set_status(self, colour: str, text: str, tip: str = ""):
        self._spend_lbl.setText(f"<span style='color:{COLORS[colour]}'>●</span> {text}" if text else "")
        self._spend_lbl.setToolTip(tip)
        self._spend_lbl.setVisible(bool(text))

    def _show_spend(self):
        per, total = self._limits()
        slots = self.slots
        spent = self.session_spend
        rate = sum(runpod_api.hourly_cost(s.record) for s in slots if not s.gone)
        text = f"${spent:.2f}" + (f" of ${total:.2f}" if total > 0 else "") + f"  ·  ${rate:.2f}/hr"
        if self._balance:
            text += f"  ·  balance ${self._balance['balance']:.2f}"
        over = self._over_total() or any(s.limit_hit and s.use for s in slots)
        warn = self._total_warned or any(s.warned for s in slots)
        tip = [f"All pods together this session: ${spent:.2f} of compute. Storage bills separately."]
        if total > 0:
            tip.append(f"Total limit ${total:.2f}" + (
                f", reached in about {runpod_api.format_duration(int((total - spent) / rate * 3600))}"
                if rate > 0 and spent < total else ""))
        if per > 0:
            tip.append(f"Each pod stops at ${per:.2f}")
        if self._balance:
            tip.append("Account " + runpod_api.balance_summary(self._balance) + "  (every pod, and storage)")
        self._set_status("error" if over else "warning" if warn else "success", text, "\n".join(tip))

    # ------------------------------------------------------------------ #
    # Exit
    # ------------------------------------------------------------------ #

    def ask_on_quit(self) -> list[str] | None:
        """Which pods to stop on the way out; None = don't quit. Ticked pods
        are suggested, pods started elsewhere too; an unticked one isn't."""
        slots = [s for s in self._slots.values() if not s.gone]
        if not slots or not self._config.get("runpod_auto_stop_on_exit", True):
            return []
        notes = {s.id: "not used by the queue" if not s.use else "" if s.owned else "started elsewhere" for s in slots}
        dlg = QuitPodsDialog([{**s.record, "id": s.id, "name": s.name} for s in slots], notes,
                             {s.id for s in slots if s.use}, self)
        return dlg.stop if dlg.exec() else None

    def shutdown(self, stop: list[str]) -> list[str]:
        """The app is closing: stop these pods, and any that was still
        starting. Waits for RunPod's answer, because nothing is left to do it
        later. Returns the names of pods that could not be stopped."""
        for timer in (self._poll_timer, self._tick_timer, self._retry_timer):
            timer.stop()
        ids = set(stop)
        w = self._start_worker
        if w is not None:
            w.cancel()
            w.wait(QUIT_WAIT_MS)
            ids |= set(w.in_flight) | (set(w.came_up) - set(self._slots))
        ids -= {pid for pid, s in self._slots.items() if s.gone}
        failed = []
        if ids:
            with ThreadPoolExecutor(max_workers=len(ids)) as pool:
                for pid, ok in zip(ids, pool.map(runpod_api.stop_pod, ids)):
                    if ok:
                        self._ours.pop(pid, None)
                    else:
                        failed.append(pid)
        # What is still up was left up on purpose, except what wouldn't stop:
        # the next launch says which is which.
        self._ours = {pid: pid not in failed and (left or pid in self._slots) for pid, left in self._ours.items()}
        self._ours.update({pid: False for pid in failed if pid not in self._slots or self._slots[pid].owned})
        self._save_session()
        for t in [*self._stop_workers.values(), *([self._poller] if self._poller is not None else [])]:
            t.wait(5000)
        return [self._slots[pid].name if pid in self._slots else pid for pid in failed]
