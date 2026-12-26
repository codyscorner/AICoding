"""One queue on several pods, with the real main window, a pretend RunPod and
pretend ComfyUIs. Nothing here can reach the real RunPod: every call that
would is replaced, and the one place they all get their connection from fails.
"""

import json
import os
import sys
import tempfile
import threading
import time
import traceback
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import llm_providers
import model_sync
import run_worker
import runpod_api
import ui.main_window as mw
import ui.pod_control as pc
from config import ConfigManager
from fleet import PodSlot, RunProgress, pod_state, read_session, write_session
from run_worker import RunRequest
from ui.settings_dialog import SettingsDialog
from test_run_safety import APP, WORKFLOW, Case

A100, RTX = "NVIDIA A100-SXM4-80GB", "NVIDIA RTX 6000 Ada"


class FakeRunPod:
    """Pods "a", "b", "c"… on one network volume, each with its own ComfyUI.
    busy: ids whose machine has no GPU free. slow: seconds a start takes."""

    def __init__(self, case, ids):
        self.volume = {}
        self.pods, self.comfy = {}, {}
        self.busy, self.slow, self.unstoppable = set(), {}, set()
        self.started, self.stopped = [], []
        self.lock = threading.Lock()
        for i in ids:
            self.comfy[i] = case.server(volume=self.volume, mode="gone")
            self.pods[i] = {"id": i, "name": f"Pod {i.upper()}", "status": "EXITED", "cost": 0.0,
                            "gpu": {"id": A100, "count": 1}, "dataCenterId": "X", "runtime": None}

    def up(self, i, uptime=0, cost=1.0, gpus=({"id": "g"},)):
        self.pods[i] = {**self.pods[i], "status": "RUNNING", "cost": cost,
                        "runtime": {"uptime": uptime, "gpus": list(gpus)}}
        self.comfy[i].mode = "ok"

    def down(self, i):
        self.pods[i] = {**self.pods[i], "status": "EXITED", "cost": 0.0, "runtime": None}
        self.comfy[i].mode = "gone"

    # What runpod_api would ask the real one
    def list_pods(self, key=None):
        # As the real one: no uptime and no GPU in the list, however long a pod has been up.
        return [{**p, "runtime": None} for p in self.pods.values()]

    def get_pod(self, i, key=None, session=None):
        return self.pods[i]

    def start_pod(self, i, key=None, session=None):
        with self.lock:
            self.started.append(i)
        if i in self.busy:
            raise runpod_api.NotStarted("no GPU free on that machine")
        if i in self.slow:
            self.pods[i] = {**self.pods[i], "status": "STARTING"}
            t = threading.Timer(self.slow[i], lambda: self.pods[i]["status"] == "STARTING" and self.up(i))
            t.daemon = True
            t.start()
        else:
            self.up(i)

    def stop_pod(self, i, key=None, session=None):
        if i in self.unstoppable:
            return False
        with self.lock:
            self.stopped.append(i)
        self.down(i)
        return True

    def url(self, i, port=0):
        return self.comfy[i].url

    def id_of(self, url):
        return next((i for i, c in self.comfy.items() if f"{url}/".startswith(f"{c.url}/")), "")


class Window(Case):
    IDS = "abc"

    def setUp(self):
        super().setUp()
        self.rp = FakeRunPod(self, self.IDS)

        def no_connection(*_a, **_k):
            return object()                 # any real use of it raises

        for target, name, value in (
                (runpod_api, "have_key", lambda: True), (runpod_api, "_session", no_connection),
                (runpod_api, "list_pods", self.rp.list_pods), (runpod_api, "get_pod", self.rp.get_pod),
                (runpod_api, "start_pod", self.rp.start_pod), (runpod_api, "stop_pod", self.rp.stop_pod),
                (runpod_api, "gpu_availability", lambda key=None: {}), (runpod_api, "proxy_url", self.rp.url),
                (runpod_api, "pod_id_from_url", self.rp.id_of),
                (runpod_api, "account_balance", lambda key=None: {"balance": 100.0, "spend_per_hr": 2.0}),
                (llm_providers, "_key_file", lambda: self.tmp / "api_keys.json"),     # Settings writes it
                (runpod_api, "RUNNING_INTERVAL", 0.02), (runpod_api, "CHECKS_PER_MINUTE", 1e6),
                (runpod_api, "STOP_RETRY", 0.02), (runpod_api, "COMFY_INTERVAL", 0.05),
                (runpod_api, "EXITED_GRACE", 0.1), (run_worker, "PROXY_LAG", 0), (mw, "WATCH_MS", 100), (pc, "POLL_MS", 100),
                (mw.QMessageBox, "warning", self.popup("warning")), (mw.QMessageBox, "critical", self.popup("critical")),
                (mw.QMessageBox, "information", self.popup("information")),
                (mw.QMessageBox, "question", self.popup("question")),
                (mw.QMessageBox, "exec", lambda box: self.on_box(box)),
                (pc.PodsDialog, "exec", lambda dlg: self.on_pods(dlg))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        # PyQt ends the program at an error in a handler, unless there is a hook.
        self.errors = []
        hook = mock.patch.object(sys, "excepthook", lambda *e: self.errors.append("".join(traceback.format_exception(*e))))
        hook.start()
        self.addCleanup(hook.stop)
        self.addCleanup(lambda: self.assertEqual("".join(self.errors), ""))
        runpod_api._passwords.clear()
        self.popups, self.boxes, self.dialogs = [], [], []
        self.answer = mw.QMessageBox.StandardButton.Yes
        self.on_box = lambda box: self.fail(f"unexpected question: {box.text()}")
        self.on_pods = lambda dlg: self.fail("unexpected pods dialog")
        self.cfg = ConfigManager(self.tmp / "video_creator_config.json")
        for k, v in {"_base_dir": str(self.tmp), "mode": "runpod", "runpod_url": self.rp.url("a"),
                     "output_dir": str(self.tmp / "out"), "output_per_workflow": False,
                     "workflow_dir": str(self.tmp / "wf"), "image_dir": "", "loras_dir": "",
                     "alert_sound_enabled": False, "runpod_auto_prompt": False, "runpod_max_servers": 2,
                     "runpod_pod_order": list(self.IDS), model_sync.CFG_MODEL_CHECK: False}.items():
            self.cfg.set(k, v)
        self.win = mw.MainWindow(self.cfg, "test")
        self.addCleanup(self.close)

    def popup(self, kind):
        def show(_parent, title, text, *_a, **_k):
            self.popups.append((kind, title, text))
            return self.answer
        return show

    def close(self):
        if not self.win._closing:
            self.answer = mw.QMessageBox.StandardButton.Yes
            self.cfg.set("runpod_auto_stop_on_exit", False)
            self.win.close()
        self.win.deleteLater()
        APP.processEvents()

    # -------------------------------------------------------------- helpers

    def spin(self, until, what, secs=12):
        end = time.time() + secs
        while time.time() < end:
            APP.processEvents()
            if until():
                return
            time.sleep(0.005)
        self.fail(f"never happened: {what}  |  hold={self.win._hold!r} queue={len(self.win._queue)} "
                  f"runs={list(self.win._runs)} down={self.win._down} log={self.log()[-12:]}")

    def settle(self, secs=0.4):
        end = time.time() + secs
        while time.time() < end:
            APP.processEvents()
            time.sleep(0.005)

    def queue(self, n, first=0):
        for i in range(first, first + n):
            self.win._start(RunRequest(self.wf, "Kiss", self.image("img", b"picture %d" % i, f"pic{i}.png"), "image"))

    def log(self):
        w = self.win._image_panel._log
        return [w.item(i).text() for i in range(w.count())]

    def pod_log(self):
        return (self.tmp / pc.POD_LOG).read_text(encoding="utf-8")

    def slot(self, i) -> PodSlot:
        return self.win._pod._slots[i]

    def row(self, i):
        return self.win._pod.strip._rows[i]

    def videos(self):
        return sorted(p.name for p in (self.tmp / "out").glob("*.*"))

    def pictures(self):
        """Which picture each finished video was made from."""
        return sorted(p.read_bytes().decode() for p in (self.tmp / "out").glob("*.mp4"))

    def both_rendering(self, n=3):
        """Two pods up, one video each on the go, until finish_renders()."""
        for c in self.rp.comfy.values():
            c.render_time = 60
        self.queue(n)
        self.spin(lambda: self.done("a") == self.done("b") == 1, "both rendering")

    def finish_renders(self, seconds=0.0):
        for c in self.rp.comfy.values():
            c.render_time = seconds

    def done(self, i):
        return len(self.rp.comfy[i].prompts)

    def wait_videos(self, n, secs=12):
        self.spin(lambda: len(self.videos()) == n and not self.win._runs and not self.win._queue, f"{n} videos", secs)
        self.assertEqual(self.pictures(), sorted(f"picture {i}" for i in range(n)), "each picture exactly once")


class Queue(Window):
    def test_wants_four_gets_two_and_runs_on_both(self):
        self.win._pod._max_spin.setValue(4)
        self.rp.busy = {"b"}
        for c in self.rp.comfy.values():
            c.render_time = 0.3
        self.queue(4)
        self.wait_videos(4)
        self.assertEqual((self.done("a"), self.done("b"), self.done("c")), (2, 0, 2))
        self.assertEqual(self.popups, [])

    def test_max_servers_opens_at_the_default_and_changes_for_this_session_only(self):
        saved = lambda: json.loads(self.cfg.config_path.read_text(encoding="utf-8"))["runpod_max_servers"]
        spin = self.win._pod._max_spin
        spin.setValue(3)
        self.queue(3)
        self.wait_videos(3)
        self.assertEqual((sorted(self.rp.started), saved()), (["a", "b", "c"], 2))
        dlg = SettingsDialog(self.cfg, self.win)
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg._max_servers.value(), 2, "Settings shows the default, not today's number")
        with mock.patch.object(mw, "SettingsDialog", lambda *_a: dlg), \
                mock.patch.object(dlg, "exec", lambda: dlg._save() or SettingsDialog.DialogCode.Accepted):
            mw.SettingsDialog.DialogCode = SettingsDialog.DialogCode
            self.win._open_settings()
            self.assertEqual(spin.value(), 3, "saving other settings leaves today's number alone")
            dlg._max_servers.setValue(4)
            self.win._open_settings()
        self.assertEqual((spin.value(), saved()), (4, 4), "a new default counts at once")
        again = pc.PodControl(ConfigManager(self.cfg.config_path), lambda: False)
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.max_servers, 4)

    def test_never_more_pods_than_asked_for(self):
        self.queue(6)
        self.wait_videos(6)
        self.assertEqual(sorted(self.rp.started), ["a", "b"])

    def test_one_video_at_a_time_per_pod(self):
        for c in self.rp.comfy.values():
            c.render_time = 0.2
        self.queue(6)
        self.wait_videos(6)
        for i in "ab":
            starts = sorted(self.rp.comfy[i].queued_at.values())
            self.assertTrue(all(b - a >= 0.2 for a, b in zip(starts, starts[1:])), i)

    def test_the_faster_pod_does_more(self):
        self.rp.comfy["a"].render_time, self.rp.comfy["b"].render_time = 1.5, 0.05
        self.queue(6)
        self.wait_videos(6)
        self.assertLessEqual(self.done("a"), 2)
        self.assertGreaterEqual(self.done("b"), 4)

    def test_work_starts_before_the_slow_pod_is_up(self):
        self.rp.slow["b"] = 1.0
        self.queue(3)
        self.spin(lambda: self.done("a") >= 1, "the first pod renders")
        self.assertNotIn("b", self.win._pod._slots)
        self.wait_videos(3)

    def test_model_check_comes_first_then_all_pods_get_work(self):
        checks = []

        class Check(mw.model_sync.ModelCheckWorker):
            def run(self):
                checks.append(1)
                self.done.emit(model_sync.SyncPlan())

        for c in self.rp.comfy.values():
            c.render_time = 0.3
        with mock.patch.object(model_sync, "ModelCheckWorker", Check), \
                mock.patch.object(model_sync, "check_enabled", lambda _c: True), \
                mock.patch.object(model_sync, "models_in_workflow", lambda _w: [model_sync.ModelRef("vae", "x", "VAE")]):
            self.queue(4)
            self.wait_videos(4)
        self.assertEqual(len(checks), 1, "one check for a batch queued together")
        self.assertEqual((self.done("a"), self.done("b")), (2, 2))

    def test_model_check_that_says_no_leaves_nothing_stuck(self):
        class Check(mw.model_sync.ModelCheckWorker):
            def run(self):
                plan = model_sync.SyncPlan()
                plan.error = "no S3 keys"
                self.done.emit(plan)

        self.cfg.set("runpod_idle_stop_min", 60)
        self.answer = mw.QMessageBox.StandardButton.No
        with mock.patch.object(model_sync, "ModelCheckWorker", Check), \
                mock.patch.object(model_sync, "check_enabled", lambda _c: True), \
                mock.patch.object(model_sync, "models_in_workflow", lambda _w: [model_sync.ModelRef("vae", "x", "VAE")]):
            self.queue(2)
            self.spin(lambda: self.popups, "the question")
            self.settle()
        self.assertEqual((self.win._queue, self.win._runs, self.win._hold), ([], {}, ""))

    def test_cancel_one_pod_or_the_whole_tab(self):
        for c in self.rp.comfy.values():
            c.render_time = 60
        self.queue(3)
        self.spin(lambda: self.done("a") == self.done("b") == 1, "both rendering")
        self.row("a").cancel.click()
        self.spin(lambda: self.done("a") == 2, "a moves on to the next run")
        self.assertEqual(self.done("b"), 1)
        self.win._image_panel._cancel_btn.click()
        self.assertIn("Cancel all?", self.popups[-1][1])
        self.spin(lambda: not self.win._runs, "all cancelled")
        self.assertEqual(self.videos(), [])
        self.assertIn("Cancelled after", self.win._image_panel._progress_lbl.text())

    def test_queue_window_badges_and_repeat_guard_see_every_run(self):
        for c in self.rp.comfy.values():
            c.render_time = 60
        self.queue(3)
        self.spin(lambda: self.done("a") == self.done("b") == 1, "both rendering")
        self.win._show_queue()
        dlg = self.win._queue_dlg
        self.assertEqual([dlg._tree.topLevelItem(i).text(0) for i in range(3)], ["▶ Pod A", "▶ Pod B", "1"])
        self.assertIn("2 running", dlg._heading.text())
        dlg._select_index(0)
        self.assertFalse(dlg._down_btn.isEnabled(), "the only waiting run can't move down")
        second = self.win._runs["b"].req
        self.assertIn("Pod B", self.win._queued_duplicate(second))

    def test_one_server_works_as_before(self):
        self.win._pod._max_spin.setValue(1)
        self.queue(3)
        self.wait_videos(3)
        self.assertEqual(self.rp.started, ["a"])
        self.assertFalse(any("[Pod A]" in line for line in self.log()), "no pod names in the log with one pod")
        self.assertIn("Finished in", self.win._image_panel._progress_lbl.text())

    def test_an_internal_error_is_logged_and_the_app_goes_on(self):
        import main
        real = self.win._library.refresh
        calls = []

        def broken():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("a bug")
            real()

        main._survive_errors(self.win, self.tmp)
        self.win._library.refresh = broken
        self.queue(3)
        self.wait_videos(3)
        self.assertIn("a bug", (self.tmp / main.ERROR_LOG).read_text(encoding="utf-8"))

    def test_local_mode_never_touches_pods(self):
        local = self.server(volume={})
        self.cfg.set("mode", "local")
        self.cfg.set("comfyui_url", local.url)
        self.queue(2)
        self.wait_videos(2)
        self.assertEqual((self.rp.started, len(local.prompts)), ([], 2))
        self.assertTrue(self.win._pod.strip.isHidden())


class Checkbox(Window):
    def test_unticked_pod_finishes_its_video_then_takes_no_more_and_keeps_running(self):
        self.cfg.set("runpod_idle_stop_min", 60)
        self.both_rendering(5)
        self.assertTrue(self.row("a").use.isChecked() and self.row("b").use.isChecked(), "ticked by default")
        self.row("b").use.click()
        self.finish_renders()
        self.wait_videos(5)
        self.assertEqual((self.done("a"), self.done("b")), (4, 1))
        self.assertEqual((self.rp.stopped, self.slot("b").idle_deadline), ([], 0.0))
        self.assertGreater(self.slot("a").idle_deadline, 0)
        self.row("b").use.click()
        self.settle()
        self.assertGreater(self.slot("b").idle_deadline, 0, "ticked again, so it counts as idle")
        self.queue(2, first=5)
        self.wait_videos(7)
        self.assertEqual(self.done("b"), 2)

    def test_queue_waits_while_every_pod_is_unticked(self):
        self.both_rendering(4)
        self.row("a").use.click()
        self.row("b").use.click()
        self.finish_renders()
        self.spin(lambda: self.win._hold == "unchecked", "the queue is held")
        self.settle()
        self.assertEqual((len(self.win._queue), len(self.videos())), (2, 2))
        self.assertIn("no pod is ticked", self.win._image_panel._queue_lbl.fullText())
        self.queue(1, first=4)
        self.assertEqual(len(self.rp.started), 2)
        self.row("a").use.click()
        self.wait_videos(5)

    def test_unticked_pod_frees_a_place_for_another(self):
        self.queue(2)
        self.wait_videos(2)
        self.row("b").use.click()
        self.settle(0.1)
        self.win._pod._btn.click()
        self.spin(lambda: "c" in self.win._pod._slots, "a third pod")
        self.assertEqual([s.id for s in self.win._pod.servers()], [i for i in self.win._pod._slots if i != "b"])


class Filling(Window):
    """One pod is up, the rest were taken: looking for them by itself."""
    EVERY = 0.3

    def setUp(self):
        super().setUp()
        p = mock.patch.object(pc.PodControl, "_fill_every", lambda c: self.EVERY * c._config.get("runpod_fill_interval_min"))
        p.start()
        self.addCleanup(p.stop)
        self.cfg.set("runpod_fill_interval_min", 1)
        self.pod = self.win._pod
        self.pod._tick_timer.setInterval(30)
        self.rp.busy = {"b", "c"}

    def one_up(self, n=5):
        for c in self.rp.comfy.values():
            c.render_time = 60
        self.queue(n)
        self.spin(lambda: self.done("a") == 1 and self.pod._start_worker is None, "a renders, the rest is taken")

    def rounds(self):
        return self.rp.started.count("c")

    def no_more_tries(self, why):
        self.spin(lambda: self.pod._start_worker is None, "last try over")
        before = list(self.rp.started)
        self.settle(4 * self.EVERY)
        self.assertEqual(self.rp.started, before, why)
        self.assertFalse(self.pod.strip._quit.isVisibleTo(self.pod.strip))

    def test_a_pod_that_frees_up_later_is_found_and_joins(self):
        self.one_up()
        self.spin(lambda: self.rounds() >= 4, "asked again and again")
        self.assertEqual(self.popups, [])
        self.assertEqual(self.pod_log().count(" unavailable: "), 2, "only the first round is written out")
        self.assertIn("looked for 1 more, ", self.pod_log())
        self.rp.busy = {"b"}
        self.spin(lambda: self.done("c") == 1, "c is found and renders")
        self.no_more_tries("two is the most")
        self.assertEqual((self.rp.stopped, self.done("a")), ([], 1), "a was left alone")
        self.finish_renders()
        for i in "ac":
            self.row(i).cancel.click()
        self.spin(lambda: not self.win._runs and not self.win._queue, "the rest is done")

    def test_says_what_it_is_doing(self):
        with mock.patch.object(Filling, "EVERY", 60):
            self.one_up()
            strip = self.pod.strip
            self.spin(lambda: strip._quit.isVisibleTo(strip), "the status line")
            self.assertRegex(strip._status_lbl.fullText(), r"^Looking for 1 more, next try in 0:\d\d  ·  \d\d:\d\d: 2 pods asked, none free$")
            self.assertTrue(any("1 of 2 pods in use. While videos are waiting it looks for 1 more" in line for line in self.log()))
            before = self.rounds()
            strip._try.click()
            self.spin(lambda: self.rounds() == before + 1, "Try Now asks right away")

    def test_nothing_waiting_nothing_started(self):
        self.one_up(1)
        self.no_more_tries("no video is waiting")
        self.queue(1, first=1)
        self.spin(lambda: self.rounds() >= 3, "a video waits, so it looks")

    def test_never_more_pods_than_waiting_videos(self):
        self.pod._max_spin.setValue(3)
        self.one_up(2)
        self.rp.busy = set()
        self.spin(lambda: self.done("b") == 1, "one more pod")
        self.no_more_tries("no video left for a third")
        self.assertEqual(sorted(self.pod._slots), ["a", "b"])

    def test_an_unticked_pod_is_not_replaced(self):
        self.rp.busy = {"c"}
        self.both_rendering(5)
        self.row("b").use.click()
        self.rp.busy = set()
        self.no_more_tries("unticked means fewer pods, not another one")
        self.assertNotIn("c", self.rp.started)

    def test_a_pod_stopped_by_hand_is_not_replaced(self):
        self.rp.busy = {"c"}
        self.both_rendering(5)

        def now(box):
            btn = next(b for b in box.buttons() if b.text() == "Stop Now")
            box.clickedButton = lambda: btn
            return 0
        self.on_box = now
        self.rp.busy = set()
        self.row("b").stop.click()
        self.spin(lambda: self.rp.stopped == ["b"], "b stops")
        self.no_more_tries("you stopped it")
        self.on_pods = lambda dlg: self.fail("nothing else is running")
        self.pod._stopped.clear()
        self.pod._btn.click()
        self.spin(lambda: len(self.pod._slots) == 2, "Add Pods does look")
        self.assertTrue(self.pod._look)

    def test_a_pod_stopped_by_a_limit_is_not_replaced(self):
        self.cfg.set("runpod_spend_limit", 5.0)
        self.rp.busy = {"c"}
        self.both_rendering(6)
        self.rp.up("b", uptime=6 * 3600)
        self.spin(lambda: self.slot("b").limit_hit, "limit reached")
        self.rp.busy = set()
        self.row("b").cancel.click()
        self.spin(lambda: self.rp.stopped == ["b"], "b stops")
        self.no_more_tries("a fresh pod would start a fresh limit")

    def test_a_pod_that_died_is_replaced(self):
        self.rp.busy = {"c"}
        self.both_rendering(5)
        self.rp.busy = {"b"}
        self.rp.down("b")
        self.spin(lambda: self.done("c") == 1, "c takes its place")

    def test_off_means_off(self):
        self.cfg.set("runpod_fill_interval_min", 0)
        self.one_up()
        self.no_more_tries("off in Settings")

    def test_stop_looking_and_raising_max(self):
        self.one_up()
        self.spin(lambda: self.rounds() >= 3, "looking")
        self.pod.strip._quit.click()
        self.spin(lambda: not self.pod._look, "off")
        self.no_more_tries("you turned it off")
        self.pod._max_spin.setValue(3)
        before = self.rounds()
        self.spin(lambda: self.rounds() > before, "a higher number looks again")

    def test_errors_make_no_pop_ups_and_it_goes_on(self):
        self.one_up()

        def refuse(*_a, **_k):
            raise runpod_api.Fatal("Can't reach RunPod")
        with mock.patch.object(runpod_api, "gpu_availability", refuse):
            self.spin(lambda: "Can't reach RunPod" in self.pod._last_answer, "a try that failed")
        self.rp.busy = set()
        self.spin(lambda: len(self.pod._slots) == 2, "the next try works")
        self.assertEqual(self.popups, [])

    def test_runs_that_lose_their_last_pod_wait_for_a_try_that_is_going_on(self):
        self.one_up(3)
        self.rp.busy, self.rp.slow["b"] = {"c", "a"}, 1.0
        self.spin(lambda: "b" in self.rp.started[3:] and self.pod._quiet, "b is starting")
        self.rp.down("a")
        self.spin(lambda: self.done("b") == 1, "b takes over", secs=25)
        self.assertEqual(self.popups, [])

    def test_a_pod_running_elsewhere_is_pointed_out_not_taken(self):
        self.one_up()
        self.rp.up("c")
        self.spin(lambda: "Pod C is running but not used" in self.pod._last_answer, "says so")
        self.settle()
        self.assertEqual(list(self.pod._slots), ["a"])


class Trouble(Window):
    def test_a_pod_that_dies_gives_its_run_to_the_others(self):
        self.both_rendering(4)
        self.rp.down("b")
        self.finish_renders()
        self.wait_videos(4)
        self.assertEqual((self.popups, self.rp.started.count("c")), ([], 0))
        self.spin(lambda: "b" not in self.win._pod._slots, "its line goes away")

    def test_when_all_pods_die_others_are_started(self):
        self.win._pod._max_spin.setValue(1)
        self.rp.comfy["a"].render_time = 60
        self.queue(2)
        self.spin(lambda: self.done("a") == 1, "rendering")
        self.rp.busy = {"a"}
        self.rp.down("a")
        self.wait_videos(2)
        self.assertEqual(self.rp.started, ["a", "a", "b"])

    def test_a_restarted_comfyui_carries_on(self):
        self.win._pod._max_spin.setValue(1)
        self.rp.comfy["a"].mode = "render"
        self.queue(2)
        self.spin(lambda: self.rp.comfy["a"].prompts, "rendering")
        self.rp.comfy["a"].mode = "forget"
        self.spin(lambda: len(self.rp.comfy["a"].prompts) >= 2, "started over")
        self.rp.comfy["a"].mode = "ok"
        self.wait_videos(2)
        self.assertEqual((self.rp.started, self.popups), (["a"], []))

    def test_broken_pod_is_unticked_when_another_works(self):
        self.rp.comfy["b"].render_time = 0.5
        real = self.rp.start_pod

        def start(i, key=None, session=None):
            real(i)
            if i == "a":
                self.rp.comfy["a"].mode = "error"

        with mock.patch.object(runpod_api, "start_pod", start):
            self.queue(7)
            self.wait_videos(7)
        self.assertFalse(self.slot("a").use)
        self.assertEqual(self.done("a"), 2, "it didn't eat the queue while the other pod was busy")
        self.assertNotIn("a", self.rp.stopped)
        self.assertEqual([k for k, *_ in self.popups], [], "one quiet box, no stack of pop-ups")
        self.assertIn("out of memory", self.win._error_box.text())

    def test_a_bad_workflow_does_not_untick_the_pods(self):
        real = self.rp.start_pod

        def start(i, key=None, session=None):
            real(i)
            self.rp.comfy[i].mode = "error"

        with mock.patch.object(runpod_api, "start_pod", start):
            self.queue(6)
            self.spin(lambda: not self.win._runs and not self.win._queue, "the queue ends")
        self.assertTrue(self.slot("a").use and self.slot("b").use)
        self.assertIn("…and 3 more", self.win._error_box.text())

    def test_pod_that_lost_its_gpu_is_stopped(self):
        self.queue(1)
        self.wait_videos(1)
        self.rp.up("a", gpus=())
        self.spin(lambda: "a" in self.rp.stopped, "stopped, not left billing without a GPU")


class Stopping(Window):
    def press(self, label):
        def answer(box):
            self.boxes.append(box.text())
            btn = next(b for b in box.buttons() if label in b.text())
            box.clickedButton = lambda: btn
            return 0
        return answer

    def test_stop_now_moves_the_video_to_another_pod(self):
        self.both_rendering()
        req = self.win._runs["b"].req
        self.on_box = self.press("Stop Now")
        self.row("b").stop.click()
        self.spin(lambda: "b" not in self.win._pod._slots, "b is gone")
        self.finish_renders()
        self.wait_videos(3)
        self.assertEqual((self.rp.stopped, req.restarts, self.popups), (["b"], 0, []))
        self.assertNotIn("b", self.win._pod._slots)

    def test_stop_after_this_video(self):
        self.both_rendering(5)
        self.on_box = self.press("After This Video")
        self.row("b").stop.click()
        self.spin(lambda: self.boxes, "the question")
        self.finish_renders()
        self.wait_videos(5)
        self.assertEqual((self.rp.stopped, self.done("b")), (["b"], 1))

    def test_stopping_the_last_pod_does_not_start_another(self):
        self.win._pod._max_spin.setValue(1)
        self.rp.comfy["a"].render_time = 60
        self.queue(2)
        self.spin(lambda: self.done("a") == 1, "rendering")
        self.on_box = self.press("Stop Now")
        self.row("a").stop.click()
        self.spin(lambda: self.win._hold == "stopped", "held")
        self.settle()
        self.assertEqual((self.rp.started, len(self.win._queue)), (["a"], 2))
        self.rp.comfy["a"].render_time = 0
        self.win._pod._stopped.clear()
        self.win._pod._btn.click()                  # Start Pods picks the queue up again
        self.wait_videos(2)

    def test_a_pod_that_will_not_stop_says_so_and_goes_on(self):
        self.queue(1)
        self.wait_videos(1)
        self.rp.unstoppable = {"a"}
        self.row("a").stop.click()
        self.spin(lambda: self.popups, "a warning")
        self.assertIn("Couldn't stop Pod A", self.popups[0][2])
        self.queue(1, first=1)
        self.wait_videos(2)

    def test_idle_pod_stops_while_the_other_still_renders(self):
        self.cfg.set("runpod_idle_stop_min", 10)
        self.both_rendering(2)
        self.rp.comfy["a"].render_time = 0
        self.spin(lambda: self.slot("a").idle_deadline > 0, "a has nothing to do")
        self.slot("a").idle_deadline = time.time() - 1
        self.spin(lambda: self.rp.stopped == ["a"], "a stops")
        self.assertIn("b", self.win._runs)

    def test_no_idle_stop_before_the_first_run(self):
        self.cfg.set("runpod_idle_stop_min", 10)
        self.win._pod._btn.click()
        self.spin(lambda: len(self.win._pod._slots) == 2, "two pods")
        self.settle()
        self.assertEqual([s.idle_deadline for s in self.win._pod.slots], [0.0, 0.0])


class Limits(Window):
    def test_pod_limit_stops_that_pod_only(self):
        self.cfg.set("runpod_spend_limit", 5.0)
        self.both_rendering(4)
        self.rp.up("b", uptime=6 * 3600)
        self.spin(lambda: self.slot("b").limit_hit, "limit reached")
        self.assertEqual(self.rp.stopped, [], "not in the middle of a video")
        self.finish_renders()
        self.wait_videos(4)
        self.spin(lambda: "b" in self.rp.stopped, "b stops")
        self.assertEqual((self.done("b"), self.rp.stopped), (1, ["b"]))

    def test_total_limit_stops_all_but_the_unticked_and_blocks_create(self):
        self.win._pod._max_spin.setValue(3)
        self.cfg.set("runpod_total_limit", 10.0)
        self.queue(3)
        self.wait_videos(3)
        self.spin(lambda: len(self.win._pod._slots) == 3, "three pods")
        self.row("c").use.click()
        self.settle(0.1)
        for i in "abc":
            self.rp.up(i, uptime=4 * 3600)
        self.spin(lambda: sorted(self.rp.stopped) == ["a", "b"], "a and b stop")
        self.settle()
        self.assertEqual(sorted(self.rp.stopped), ["a", "b"])
        self.assertAlmostEqual(self.win._pod.session_spend, 12.0, places=2)
        self.queue(1, first=3)
        self.assertEqual((self.popups[-1][1], len(self.win._queue)), ("Spend limit reached", 0))
        self.answer = mw.QMessageBox.StandardButton.No      # "start counting again?"
        self.win._pod._btn.click()
        self.settle(0.2)
        self.assertEqual(len(self.rp.started), 3)
        self.answer = mw.QMessageBox.StandardButton.Yes
        self.win._pod._stopped.clear()
        self.win._pod._btn.click()
        self.spin(lambda: len(self.rp.started) == 5, "two new pods")
        self.assertLess(self.win._pod.session_spend, 1)

    def test_pods_dying_past_the_total_limit_are_not_replaced(self):
        self.win._pod._max_spin.setValue(1)
        self.cfg.set("runpod_total_limit", 3.0)
        self.rp.comfy["a"].render_time = 60
        self.queue(2)
        self.spin(lambda: self.done("a") == 1, "rendering")
        self.rp.up("a", uptime=4 * 3600)
        self.spin(lambda: self.slot("a").limit_hit, "limit reached")
        self.rp.down("a")
        self.spin(lambda: self.win._hold == "limit", "held for the limit")
        self.settle()
        self.assertEqual(self.rp.started, ["a"])


class Launch(Window):
    IDS = "abcd"

    def pick(self, ids, max_servers):
        def run(dlg):
            self.dialogs.append(dlg)
            for r in range(dlg._table.rowCount() if dlg._table else 0):
                item = dlg._table.item(r, 0)
                on = item.data(pc.Qt.ItemDataRole.UserRole) in ids
                item.setCheckState(pc.Qt.CheckState.Checked if on else pc.Qt.CheckState.Unchecked)
            dlg._spin.setValue(max_servers)
            self.label = dlg._go.text()
            return 1
        return run

    def test_running_pods_are_offered_and_the_rest_started(self):
        self.rp.up("a", uptime=3600)
        self.rp.up("b")
        self.on_pods = self.pick({"a"}, 3)
        self.queue(4)
        self.wait_videos(4)
        self.assertEqual(self.label, "Use 1 Running, Start Up to 2 More")
        table = self.dialogs[0]._table
        shown = {table.item(r, 0).text(): [table.item(r, c).text() for c in range(2, table.columnCount())] for r in range(2)}
        self.assertEqual(shown["Pod A"], ["1h 00m", "$1.00", "$1.00", "started elsewhere"])
        self.assertEqual(sorted(self.rp.started), ["c", "d"], "b was left alone, not used and not started")
        self.assertEqual((self.slot("a").owned, self.slot("c").owned), (False, True))
        self.assertAlmostEqual(self.slot("a").session_spend, 0, places=2, msg="spent before it joined")
        self.assertEqual((self.win._pod.max_servers, self.cfg.get("runpod_max_servers")), (3, 2), "3 this time, 2 by default")

    def test_no_details_at_first_is_not_no_gpu_and_not_no_spend(self):
        self.rp.up("a", uptime=9 * 3600)
        silent = [True]

        def get_pod(i, key=None, session=None):
            if silent[0]:
                raise runpod_api.Unavailable("no answer")
            return self.rp.pods[i]

        self.cfg.set("runpod_total_limit", 5.0)
        self.on_pods = self.pick({"a"}, 1)
        with mock.patch.object(runpod_api, "get_pod", get_pod):
            self.queue(1)
            self.spin(lambda: "a" in self.win._pod._slots, "connected")
            self.settle()
            self.assertEqual((self.win._hold, self.videos()), ("watch", []))
            silent[0] = False
            self.wait_videos(1)
        self.assertAlmostEqual(self.win._pod.session_spend, 0, places=2, msg="the $9 from before isn't this session's")
        self.assertEqual(self.rp.stopped, [])

    def test_details_are_asked_for_connected_pods_only(self):
        self.rp.up("a"), self.rp.up("b")
        self.on_pods = self.pick({"a"}, 1)
        self.queue(1)
        self.wait_videos(1)
        asked = []
        with mock.patch.object(runpod_api, "get_pod", lambda i, *_a, **_k: asked.append(i) or self.rp.pods[i]):
            self.spin(lambda: len(asked) >= 3, "a few rounds")
        self.assertEqual(set(asked), {"a"})

    def test_declining_holds_the_queue(self):
        self.rp.up("a")
        self.on_pods = lambda dlg: 0
        self.queue(1)
        self.spin(lambda: self.win._hold == "stopped", "held")
        self.assertEqual(self.rp.started, [])

    def test_a_booting_pod_is_used_once_its_gpu_and_comfyui_are_there(self):
        self.rp.pods["a"] = {**self.rp.pods["a"], "status": "RUNNING", "runtime": None}
        self.on_pods = self.pick({"a"}, 1)
        self.queue(1)
        self.spin(lambda: "a" in self.win._pod._slots, "connected")
        self.settle()
        self.assertEqual((self.win._hold, self.videos()), ("watch", []))
        self.rp.up("a")
        self.wait_videos(1)

    def test_a_pod_with_no_limit_applied_to_strangers(self):
        self.rp.up("a", uptime=9 * 3600)
        self.cfg.set("runpod_spend_limit", 5.0)
        self.on_pods = self.pick({"a"}, 1)
        self.queue(1)
        self.spin(lambda: self.win._hold == "limit", "no runs past the limit")
        self.settle()
        self.assertEqual(self.rp.stopped, [], "it wasn't started by this app")

    def test_cancel_start_keeps_what_is_up_and_stops_what_is_not(self):
        self.rp.slow["b"] = 60
        self.win._pod._btn.click()
        self.spin(lambda: "a" in self.win._pod._slots and "b" in self.rp.started, "a up, b starting")
        self.win._pod.strip.cancel_start.emit()
        self.spin(lambda: self.win._pod._start_worker is None, "cancelled")
        self.assertEqual((self.rp.stopped, list(self.win._pod._slots)), (["b"], ["a"]))

    def test_nothing_available_then_keep_trying_finds_one(self):
        self.rp.busy = set("abcd")
        self.cfg.set("runpod_retry_interval_min", 1)

        def keep(box):
            self.boxes.append(box.text())
            btn = next(b for b in box.buttons() if b.text() == "Keep Trying")
            box.clickedButton = lambda: btn
            return 0
        self.on_box = keep
        self.queue(2)
        self.spin(lambda: self.win._hold == "pod" and self.win._pod._retry_deadline, "retrying")
        self.assertIn("Retrying", self.win._pod._spend_lbl.text())
        self.rp.busy = set("abc")
        self.win._pod._retry_tick()
        self.wait_videos(2)
        self.assertEqual((len(self.boxes), self.win._pod._retry_deadline), (1, 0.0))

    def test_account_problem_stops_the_search(self):
        def refuse(i, key=None, session=None):
            raise runpod_api.Fatal("RunPod rejected the API key (401).")
        with mock.patch.object(runpod_api, "start_pod", refuse):
            self.queue(1)
            self.spin(lambda: self.win._hold == "stopped", "held")
        self.assertIn("rejected the API key", self.popups[0][2])

    def test_app_opens_with_a_pod_left_from_a_crash(self):
        self.rp.up("a", uptime=3600)
        (self.tmp / pc.SESSION_FILE).write_text(json.dumps({"pod_id": "a", "left_running": False}))
        self.on_pods = self.pick({"a"}, 1)
        self.win._pod.check_on_launch()
        self.assertTrue(self.slot("a").owned, "this app started it, so limits may stop it")
        self.assertEqual(read_session(self.tmp / pc.SESSION_FILE), {"a": False})


class Quit(Window):
    def quit(self, choose):
        with mock.patch.object(pc.QuitPodsDialog, "exec", choose):
            return self.win.close()

    def test_ticked_pods_are_suggested_and_the_unticked_stays_up(self):
        self.queue(2)
        self.wait_videos(2)
        self.row("b").use.click()
        self.settle(0.1)

        def choose(dlg):
            self.dialogs.append(dlg._table.ticked())
            dlg._stop_ticked()
            return 1
        self.assertTrue(self.quit(choose))
        self.assertEqual((self.dialogs, self.rp.stopped), ([["a"]], ["a"]))
        self.assertEqual(read_session(self.tmp / pc.SESSION_FILE), {"b": True}, "remembered as left on purpose")

    def test_cancel_keeps_everything_going(self):
        self.both_rendering(3)
        self.assertFalse(self.quit(lambda dlg: 0))
        self.finish_renders()
        self.wait_videos(3)

    def test_quit_while_a_pod_is_still_starting_stops_it(self):
        self.rp.slow["b"] = 60
        self.win._pod._btn.click()
        self.spin(lambda: "a" in self.win._pod._slots and "b" in self.rp.started, "a up, b starting")
        self.assertTrue(self.quit(lambda dlg: 1))           # leave all running
        self.assertEqual(self.rp.stopped, ["b"])
        self.assertEqual(read_session(self.tmp / pc.SESSION_FILE), {"a": True})

    def test_a_pod_that_would_not_stop_is_reported_and_remembered(self):
        self.queue(1)
        self.wait_videos(1)
        self.rp.unstoppable = {"a"}

        def choose(dlg):
            dlg._stop_ticked()
            return 1
        self.quit(choose)
        self.assertIn("Pod A", self.popups[-1][2])
        self.assertEqual(read_session(self.tmp / pc.SESSION_FILE), {"a": False})


class NeverLeftBilling(Window):
    """Whatever happens while a pod starts, it ends up in use or stopped."""

    def start_two(self, want=2):
        ready, misses, stuck = [], [], {}
        n = runpod_api.wake_pods(["a", "b", "c"], want, lambda i, u, r: ready.append(i), misses_out=misses,
                                 stuck_out=stuck)
        self.assertEqual(n, len(ready))
        on = {i for i, p in self.rp.pods.items() if p["status"] != "EXITED"}
        self.assertEqual(on - set(stuck), set(ready), "every pod that is on is one that was handed over")
        return ready, misses, stuck

    def test_connection_lost_right_after_the_start(self):
        real = self.rp.start_pod

        def start(i, key=None, session=None):
            real(i)
            if i == "a":
                raise runpod_api.Unavailable("Connection dropped starting a (ReadTimeout).")
        with mock.patch.object(runpod_api, "start_pod", start):
            self.assertEqual(sorted(self.start_two()[0]), ["b", "c"])

    def test_one_lost_status_check_is_forgiven_many_are_not(self):
        self.rp.slow = {"a": 0.1, "b": 0.1}
        fails = {"a": 2, "b": 1000}

        def get(i, key=None, session=None):
            if fails.get(i, 0) > 0:
                fails[i] -= 1
                raise runpod_api.Unavailable("429 too many requests")
            return self.rp.pods[i]
        with mock.patch.object(runpod_api, "get_pod", get):
            self.assertEqual(sorted(self.start_two()[0]), ["a", "c"])

    def test_garbage_from_runpod(self):
        def get(i, key=None, session=None):
            if i == "a":
                raise ValueError("not JSON")
            return self.rp.pods[i]
        with mock.patch.object(runpod_api, "get_pod", get):
            self.assertEqual(sorted(self.start_two()[0]), ["b", "c"])

    def test_no_gpu_or_no_comfyui(self):
        real = self.rp.start_pod

        def start(i, key=None, session=None):
            real(i)
            if i == "a":
                self.rp.up("a", gpus=())
            if i == "b":
                self.rp.comfy["b"].mode = "gone"
        with mock.patch.object(runpod_api, "start_pod", start), mock.patch.object(runpod_api, "COMFY_TIMEOUT", 0.3), \
                mock.patch.object(runpod_api.wait_comfy, "__defaults__", (0.3, None, None)):
            self.assertEqual(self.start_two()[0], ["c"])

    def test_a_pod_with_a_password_is_started_and_used(self):
        """It used to count as "ComfyUI never answered" and was stopped again."""
        self.rp.comfy["a"].password = "secret"
        self.rp.pods["a"]["env"] = {"COMFYUI_PASSWORD": "secret"}
        self.both_rendering(2)
        self.finish_renders()
        self.wait_videos(2)
        self.assertEqual(self.rp.stopped, [])

    def test_a_pod_whose_password_is_unknown_is_stopped_with_the_reason(self):
        self.rp.comfy["a"].password = "secret"
        with mock.patch.object(runpod_api.wait_comfy, "__defaults__", (0.3, None, None)):
            ready, misses, _stuck = self.start_two()
        self.assertEqual(sorted(ready), ["b", "c"])
        self.assertTrue(any("asks for a password" in m for m in misses), misses)

    def test_stop_refused_at_first_is_tried_again_and_a_stuck_pod_is_reported(self):
        refused = []
        real = self.rp.stop_pod

        def stop(i, key=None, session=None):
            if i == "b" or len(refused) < 2:
                refused.append(i)
                return False
            return real(i)
        real_start = self.rp.start_pod

        def start(i, key=None, session=None):
            real_start(i)
            if i != "c":
                self.rp.up(i, gpus=())
        with mock.patch.object(runpod_api, "start_pod", start), mock.patch.object(runpod_api, "stop_pod", stop):
            ready, misses, stuck = self.start_two()
        self.assertEqual((ready, stuck), (["c"], {"b": "Pod B"}))
        self.assertTrue(any("could NOT be stopped" in m for m in misses))
        self.assertEqual(self.rp.pods["a"]["status"], "EXITED")

    def test_a_refused_start_needs_no_stop(self):
        def start(i, key=None, session=None):
            raise runpod_api.NotStarted("no capacity")
        with mock.patch.object(runpod_api, "start_pod", start):
            self.assertEqual(self.start_two()[0], [])
        self.assertEqual(self.rp.stopped, [])

    def test_the_window_says_so_when_a_pod_is_stuck(self):
        self.rp.unstoppable = {"a"}
        real = self.rp.start_pod

        def start(i, key=None, session=None):
            real(i)
            if i == "a":
                self.rp.up("a", gpus=())
        with mock.patch.object(runpod_api, "start_pod", start):
            self.queue(2)
            self.wait_videos(2)
        shown = [w.text() for w in APP.topLevelWidgets() if isinstance(w, mw.QMessageBox) and w.isVisible()]
        self.assertTrue(any("could not be stopped: Pod A" in t for t in shown), shown)
        self.assertEqual(read_session(self.tmp / pc.SESSION_FILE).get("a"), False)


class Asking(Window):
    IDS = "abcd"

    def test_every_pod_is_asked_before_the_first_one_is_up_and_the_log_says_so(self):
        """24 December: one of eight pods was free, and the refusals were only listed after it had booted."""
        self.rp.busy, self.rp.slow["a"] = {"b", "c", "d"}, 1.0
        self.rp.pods["d"]["name"] = "Pod C"
        t = time.time()
        self.win._pod._btn.click()
        self.spin(lambda: len(self.rp.started) == 4, "all asked")
        self.spin(lambda: any("every pod has been asked: 3 not available, waiting for 1 to start up" in x for x in self.log()), "says so")
        self.assertLess(time.time() - t, 0.8)
        self.assertNotIn("a", self.win._pod._slots)
        self.spin(lambda: "a" in self.win._pod._slots, "a is up")
        self.spin(lambda: "1 of 2 pods came up" in self.log()[-1], "the end")
        text = "\n".join(self.log())
        self.assertEqual(text.count("no GPU free on that machine"), 3, "each refusal once")
        self.assertIn("Pod C (c) unavailable", text)
        self.assertIn("Pod C (d) unavailable", text)


class Pieces(unittest.TestCase):
    def test_live_details_come_from_each_running_pod(self):
        listed = [{"id": i, "status": s, "cost": 2.0, "gpu": {"id": A100, "count": 1}, "runtime": None}
                  for i, s in (("a", "RUNNING"), ("b", "RUNNING"), ("c", "EXITED"), ("d", "RUNNING"))]
        asked = []

        def get_pod(i, key=None, session=None):
            asked.append(i)
            if i == "b":
                raise runpod_api.Unavailable("429")
            return {**next(p for p in listed if p["id"] == i), "runtime": {"uptime": 3600, "gpus": [{"util": 0}]}}

        with mock.patch.object(runpod_api, "list_pods", lambda key=None: [dict(p) for p in listed]), \
                mock.patch.object(runpod_api, "get_pod", get_pod):
            pods = runpod_api.live_pods()
            self.assertEqual(sorted(asked), ["a", "b", "d"])
            self.assertEqual([p["id"] for p in pods], ["a", "b", "c", "d"])
            self.assertEqual([runpod_api.gpu_state(p) for p in pods], ["ok", "pending", "off", "ok"])
            self.assertEqual([runpod_api.limit_state(p, 1.5) for p in pods], ["over", "ok", "ok", "over"])
            asked.clear()
            runpod_api.live_pods(only={"d"})
            self.assertEqual(asked, ["d"])
            asked.clear()
            runpod_api.live_pods(only=set())
            self.assertEqual(asked, [])

    def test_progress_only_moves_forward(self):
        now = [0.0]
        p = RunProgress(clock=lambda: now[0])
        self.assertIsNone(p.fraction)
        p.plan(20, 2)                       # two samplers of 10, then two nodes
        p.step(5, 10)
        self.assertAlmostEqual(p.fraction, 5 / 22)
        p.step(10, 10)
        p.step(1, 10)
        self.assertEqual(p.label, "Step 11/20")
        p.step(10, 10)
        p.phase("VAE Decode")
        p.step(1, 4)                        # the decoder's own count
        self.assertAlmostEqual(p.fraction, 20.25 / 22)
        self.assertEqual(p.label, "VAE Decode 1/4")
        p.phase("Save")
        p.step(9, 9)
        self.assertEqual(p.fraction, 0.99)
        now[0] = 65
        self.assertEqual(p.elapsed(), "01m 05s")

    def test_session_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.json"
            self.assertEqual(read_session(f), {})
            write_session(f, {"a": True, "b": False})
            self.assertEqual(read_session(f), {"a": True, "b": False})
            write_session(f, {})
            self.assertFalse(f.exists())
            for bad in ("", "[]", '{"pods": 3}', '{"pod_id": null}'):
                f.write_text(bad)
                self.assertEqual(read_session(f), {}, bad)

    def test_every_state_has_words(self):
        s = PodSlot("a", "u", "Pod", True)
        self.assertEqual(pod_state(s), ("success", "Ready"))
        s.run = ("x", RunProgress())
        self.assertEqual(pod_state(s)[1], "Rendering")
        s.use = False
        self.assertEqual(pod_state(s)[1], "Last video, then free")
        s.run = None
        self.assertEqual(pod_state(s)[1], "Not used")


if __name__ == "__main__":
    unittest.main()
