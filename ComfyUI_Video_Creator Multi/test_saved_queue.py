"""The queue on disk: crashes, quitting, a second copy of the app, damaged files.

Same pretend RunPod and ComfyUI as test_multi_server.py; no pod needed.
"""

import dataclasses
import json
import sqlite3
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import model_sync
import queue_store
import run_worker
import ui.main_window as mw
import ui.pod_control as pc
from queue_store import ASIDE, QUEUE_FILE, RENDERING, WAITING, QueueStore, decode, encode
from run_worker import RunRequest
from test_multi_server import Window
from test_run_safety import APP, Case
from ui.prompt_history import add_results, append_entry, delete_entries, load_history, make_entry
from workflow_tools import ValueField

SAVES_THEN_WAITS = """
import sys, time
from pathlib import Path
from queue_store import *
from run_worker import RunRequest
store = QueueStore(Path(sys.argv[1]))
store.load()
runs = [RunRequest(Path("w.json"), "w", Path(f"{i}.png"), "image") for i in range(3)]
store.save([(runs[0], RENDERING), (runs[1], WAITING), (runs[2], WAITING)])
store.save([(runs[0], RENDERING), (runs[2], WAITING), (runs[1], WAITING)])
print(store.problem or "saved", flush=True)
time.sleep(60)
"""


def run(name, **kw):
    return RunRequest(Path("w.json"), "w", Path(f"{name}.png"), "image", **kw)


class Store(Case):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / QUEUE_FILE

    def store(self):
        s = QueueStore(self.path)
        self.addCleanup(s.close)
        return s

    def on_disk(self):
        s = self.store()
        found = [(r.source_path.stem, state) for r, state in s.load()]
        self.assertEqual(s.problem, "")
        s.close()
        return found

    def test_every_part_of_a_run_comes_back(self):
        req = RunRequest(
            Path("C:/w/Série 1/x.json"), "Série 1", Path("D:/pics/a b.png"), "text",
            prompts={("12", "text"): "line one\nline “two” 🎬 \ud83c", ("3:1", "text"): ""},
            lora_edits={("7", "lora_name"): "x.safetensors", ("7", "strength"): 0.8, ("8", "on"): True, ("9", "n"): None},
            seed=2_147_483_647, length_field=ValueField("5", "length", "Seconds", "float", 3.5), length_value=4.25,
            steps=8, megapixels=0.98, history_index=4, history_time="2026-12-24 10:00:00", turbo_enabled=False,
            output_dir_override=Path("E:/out"), prompt_preview="p", settings_summary="s", thumb_path=Path("t.png"),
            output_name="My clip", restarts=1)
        for f in dataclasses.fields(req):
            default = f.default if f.default_factory is dataclasses.MISSING else f.default_factory()
            self.assertNotEqual(getattr(req, f.name), default, f"give {f.name} a value here, so that it is tested")
        back = decode(encode(req))
        self.assertEqual(back, req)
        self.assertEqual((back.uid, back.fingerprint(), type(back.lora_edits[("8", "on")])), (req.uid, req.fingerprint(), bool))
        s = self.store()
        s.load()
        s.save([(req, WAITING)])
        s.close()
        self.assertEqual(self.store().load(), [(req, WAITING)])

    def test_a_queue_from_another_version_still_loads(self):
        saved = json.loads(encode(run("a", steps=6)))
        saved["from_the_future"] = 1
        for name in ("restarts", "history_time", "lora_edits", "thumb_path"):
            del saved[name]
        back = decode(json.dumps(saved))
        self.assertEqual((back.steps, back.restarts, back.lora_edits, back.thumb_path), (6, 0, {}, None))

    def test_a_killed_program_loses_nothing_and_a_second_one_is_kept_out(self):
        p = subprocess.Popen([sys.executable, "-c", SAVES_THEN_WAITS, str(self.path)], stdout=subprocess.PIPE,
                             text=True, cwd=Path(queue_store.__file__).parent)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertEqual(p.stdout.readline().strip(), "saved")
        second = self.store()
        self.assertEqual(second.load(), [])
        self.assertIn("another copy", second.problem)
        second.save([(run("mine"), WAITING)])
        p.kill()
        p.wait()
        self.assertEqual(self.on_disk(), [("0", RENDERING), ("2", WAITING), ("1", WAITING)])

    def test_only_what_changed_is_written(self):
        s = self.store()
        s.load()
        a, b, c = run("a"), run("b"), run("c")
        s.save([(a, WAITING), (b, WAITING), (c, WAITING)])
        with mock.patch.object(queue_store, "encode", side_effect=encode) as wrote:
            s.save([(b, RENDERING), (c, WAITING)])
            self.assertEqual(wrote.call_count, 0, "only the order and the state changed")
            b.restarts = 1
            s.save([(b, RENDERING), (c, WAITING)])
            self.assertEqual(wrote.call_count, 1)
        s.close()
        again = self.store().load()
        self.assertEqual([(r.source_path.stem, st, r.restarts) for r, st in again], [("b", RENDERING, 1), ("c", WAITING, 0)])

    def test_a_damaged_file_is_kept_and_a_new_one_started(self):
        self.path.write_bytes(b"this is not a database, it is something else entirely" * 50)
        s = self.store()
        self.assertEqual((s.load(), s.problem), ([], ""))
        s.save([(run("a"), WAITING)])
        s.close()
        self.assertEqual(self.on_disk(), [("a", WAITING)])
        kept = list(self.tmp.glob("video_creator_queue_*.db.bak"))
        self.assertTrue(len(kept) == 1 and kept[0].read_bytes().startswith(b"this is not"))
        self.assertIn(kept[0].name, s.notes[0])

    def test_one_unreadable_run_does_not_take_the_others_with_it(self):
        s = self.store()
        s.load()
        s.save([(run("a"), WAITING), (run("b"), WAITING)])
        s._db.execute("INSERT INTO runs VALUES ('x', 1, 'waiting', '{\"half\": ')")
        s.close()
        s = self.store()
        self.assertEqual([r.source_path.stem for r, _ in s.load()], ["a", "b"])
        self.assertEqual(s.notes, ["1 saved video couldn't be read"])
        s.save([])
        self.assertEqual(s._db.execute("SELECT id FROM runs").fetchall(), [("x",)])

    def test_a_disk_that_refuses_is_reported_and_tried_again(self):
        s = QueueStore(self.tmp / "no such folder" / QUEUE_FILE)
        self.assertEqual(s.load(), [])
        self.assertTrue(s.problem)
        s.save([(run("a"), WAITING)])               # must not raise

        s = self.store()
        s.load()
        s.save([(run("a"), WAITING)])
        real, full = s._db, mock.Mock()

        def execute(sql, *args):
            if sql.startswith("INSERT"):
                raise sqlite3.OperationalError("database or disk is full")
            return real.execute(sql, *args)
        full.execute = execute
        s._db = full
        b, c = run("b"), run("c")
        s.save([(b, WAITING), (c, WAITING)])
        self.assertIn("full", s.problem)
        self.assertEqual(real.execute("SELECT count(*) FROM runs").fetchone(), (1,), "all or nothing")
        s._db = real
        s.save([(b, WAITING), (c, WAITING)])
        self.assertEqual(s.problem, "")
        s.close()
        self.assertEqual(self.on_disk(), [("b", WAITING), ("c", WAITING)])


class Saved(Window):
    def saved(self):
        """What the file says, by picture, read through the app's own connection."""
        self.settle(0.05)
        rows = self.win._store._db.execute("SELECT run, state FROM runs ORDER BY position").fetchall()
        return [(decode(r).source_path.stem, state) for r, state in rows]

    def crash(self):
        """The window goes away without its queue getting a last word."""
        self.settle(0.05)
        self.win._store.close()
        self.quit()

    def quit(self):
        self.cfg.set("runpod_auto_stop_on_exit", False)
        self.assertTrue(self.win.close())
        self.win.deleteLater()

    def click(self, text):
        def press(box):
            self.boxes.append(f"{box.text()} {box.informativeText()}")
            btn = next(b for b in box.buttons() if b.text() == text)
            box.clickedButton = lambda: btn
            return 0
        return press

    def reopen(self, answer="Add to Queue", use=""):
        """use: the running pods to tick in the pods dialog."""
        def pick(dlg):
            self.dialogs.append(dlg)
            for r in range(dlg._table.rowCount()):
                item = dlg._table.item(r, 0)
                on = item.data(pc.Qt.ItemDataRole.UserRole) in use
                item.setCheckState(pc.Qt.CheckState.Checked if on else pc.Qt.CheckState.Unchecked)
            dlg._spin.setValue(len(use))
            return 1
        self.popups.clear()
        if use:
            self.on_pods = pick
        self.on_box = self.click(answer) if answer else lambda box: self.fail(f"unexpected question: {box.text()}")
        self.win = mw.MainWindow(self.cfg, "test")
        self.win._on_opened()

    def held(self, n):
        """n videos in the queue and no pod to be had."""
        self.rp.busy = set(self.IDS)
        self.on_box = self.no_retry
        self.queue(n)
        self.spin(lambda: self.win._hold == "stopped", "held")

    def no_retry(self, box):
        box.clickedButton = lambda: None
        return 0


class Crash(Saved):
    def test_after_a_crash_every_video_is_made_once(self):
        self.both_rendering(5)
        self.assertEqual(self.saved(), [("pic0", RENDERING), ("pic1", RENDERING)] + [(f"pic{i}", WAITING) for i in (2, 3, 4)])
        self.crash()
        self.finish_renders()
        self.reopen(use="ab")
        self.assertIn("5 videos were not finished when the app closed. 2 of them were being rendered", self.boxes[-1])
        self.wait_videos(5)
        self.assertEqual((self.saved(), self.popups, self.rp.stopped), ([], [], []))

    def test_the_file_follows_the_queue(self):
        self.both_rendering(6)
        self.win._move_queued_to_next(3)
        self.win._remove_queued(1)
        self.assertEqual(self.saved()[2:], [("pic5", WAITING), ("pic3", WAITING), ("pic4", WAITING)])
        self.row("a").cancel.click()
        self.spin(lambda: self.done("a") == 2, "a took the next one")
        now = self.saved()
        self.assertEqual((len(now), dict(now)["pic5"], [n for n, s in now if s == WAITING]), (4, RENDERING, ["pic3", "pic4"]))
        self.win._clear_queue()
        self.assertEqual([s for _n, s in self.saved()], [RENDERING, RENDERING])

    def test_a_big_selection_is_written_once(self):
        with mock.patch.object(self.win._store, "save", side_effect=self.win._store.save) as saves:
            self.queue(40)
            self.assertEqual(saves.call_count, 0)
            APP.processEvents()
            self.assertEqual(saves.call_count, 1)
        self.win._clear_queue()

    def test_runs_in_the_model_check_are_saved_too(self):
        go = threading.Event()
        self.addCleanup(go.set)

        class Check(mw.model_sync.ModelCheckWorker):
            def run(self):
                go.wait(10)
                plan = model_sync.SyncPlan()
                plan.error = "no S3 keys"
                self.done.emit(plan)

        asked = []

        def question(_parent, title, _text, *_a, **_k):
            self.win._save_queue()
            asked.append((title, [n for n, _s in self.saved()]))
            return mw.QMessageBox.StandardButton.Yes if len(asked) == 1 else mw.QMessageBox.StandardButton.No

        with mock.patch.object(model_sync, "ModelCheckWorker", Check), \
                mock.patch.object(model_sync, "check_enabled", lambda _c: True), \
                mock.patch.object(mw.QMessageBox, "question", question), \
                mock.patch.object(model_sync, "models_in_workflow", lambda _w: [model_sync.ModelRef("vae", "x", "VAE")]):
            self.queue(3)
            self.spin(lambda: self.win._model_check is not None, "checking")
            three = ["pic0", "pic1", "pic2"]
            self.assertEqual(([n for n, _s in self.saved()], self.win._queue), (three, []))
            go.set()
            self.wait_videos(3)
            self.assertEqual((asked[0][1], self.saved(), self.win._in_model_check), (three, [], {}), "also while it asks")
            self.queue(1, first=7)
            self.spin(lambda: len(asked) == 2, "asked again")
            self.assertEqual((self.saved(), self.win._in_model_check), ([], {}), "a refused run is gone")


class Leaving(Saved):
    def test_quitting_mid_render_keeps_everything(self):
        self.both_rendering(3)
        self.quit()
        self.assertIn("2 videos are still rendering and will be stopped. They are saved", self.popups[0][2])
        self.assertIn("1 run is waiting in the queue, which is saved too", self.popups[0][2])
        self.finish_renders()
        self.reopen(use="ab")
        self.wait_videos(3)

    def test_quitting_with_only_waiting_videos_asks_nothing(self):
        self.held(3)
        self.popups.clear()
        self.quit()
        self.assertEqual(self.popups, [])
        self.rp.busy = set()
        self.reopen()
        self.assertIn("3 videos were not finished", self.boxes[-1])
        self.assertNotIn("being rendered", self.boxes[-1])
        self.wait_videos(3)

    def test_a_video_that_finishes_while_closing_is_not_made_again(self):
        gate = threading.Event()
        place, cancel = run_worker.RunWorker._place, run_worker.RunWorker.cancel
        entry = make_entry([("2", "text", "Prompt", False, "a prompt")], {}, "pic0.png")
        saving = []

        def slow_place(w, *a):
            saving.append(1)
            gate.wait(5)
            return place(w, *a)

        with mock.patch.object(run_worker.RunWorker, "_place", slow_place), \
                mock.patch.object(run_worker.RunWorker, "cancel", lambda w: (cancel(w), gate.set())):
            self.win._start(RunRequest(self.wf, "Kiss", self.image("img", b"picture 0", "pic0.png"), "image",
                                       history_index=append_entry(self.wf, entry), history_time=entry["timestamp"]))
            self.spin(lambda: saving, "saving the video")
            self.quit()
        self.settle(0.1)
        self.assertEqual(len(self.videos()), 1)
        self.assertEqual(load_history(self.wf)[0]["results"], self.videos())
        self.reopen(answer="", use="a")
        self.assertEqual(self.win._saved, [])

    def test_a_second_copy_of_the_app_leaves_the_queue_alone(self):
        self.both_rendering(3)
        before = self.saved()
        first, self.win = self.win, mw.MainWindow(self.cfg, "second")
        self.assertEqual(self.win._saved, [])
        self.assertIn("another copy of this app is open", " ".join(self.log()))
        self.win._queue.append(run("x"))
        self.popups.clear()
        self.quit()
        self.assertIn("isn't saved", self.popups[0][2])
        self.win = first
        self.assertEqual(self.saved(), before)
        self.finish_renders()
        self.wait_videos(3)


class Opening(Saved):
    def aside(self, n):
        """n videos from last time, answered with Not Now."""
        self.held(n)
        self.quit()
        self.rp.busy = set()
        self.rp.started.clear()
        self.reopen("Not Now")

    def test_not_now_keeps_them_out_of_the_queue_until_wanted(self):
        self.aside(3)
        self.settle(0.3)
        panel = self.win._image_panel
        self.assertEqual((self.win._queue, self.rp.started, len(self.win._saved)), ([], [], 3))
        self.assertEqual(panel._queue_lbl.fullText(), "3 saved from last time, not in the queue")
        self.assertEqual([w.isHidden() for w in (panel._queue_lbl, panel._view_queue_btn, panel._clear_queue_btn)],
                         [False, False, True])
        self.queue(1, first=9)                      # a new one goes ahead without them
        self.spin(lambda: len(self.videos()) == 1 and not self.win._runs, "the new video")
        self.assertEqual(self.saved(), [(f"pic{i}", ASIDE) for i in range(3)])
        self.crash()
        self.reopen("Not Now", use="a")
        self.assertIn("3 videos were not finished", self.boxes[-1], "asked again next time")

        self.win._show_queue()
        dlg = self.win._queue_dlg
        self.assertEqual((dlg._tree.topLevelItemCount(), dlg._saved_bar.isHidden()), (3, False))
        dlg._tree.setCurrentItem(dlg._tree.topLevelItem(0))
        self.assertFalse(any(b.isEnabled() for b in (dlg._up_btn, dlg._down_btn, dlg._next_btn, dlg._remove_btn, dlg._clear_btn)))
        dlg.add_saved_requested.emit()
        self.assertTrue(dlg._saved_bar.isHidden())
        self.spin(lambda: len(self.videos()) == 4 and not self.win._runs, "all four")
        self.assertEqual(self.pictures(), ["picture 0", "picture 1", "picture 2", "picture 9"])
        self.assertEqual(self.saved(), [])

    def test_queue_buttons_with_waiting_and_saved_together(self):
        self.aside(2)
        self.win._pod._max_spin.setValue(1)
        self.rp.comfy["a"].render_time = 60
        self.queue(3, first=5)
        self.spin(lambda: self.done("a") == 1 and len(self.win._queue) == 2, "one rendering")
        self.win._show_queue()
        dlg = self.win._queue_dlg
        dlg.select_position(1)
        self.assertEqual((dlg._up_btn.isEnabled(), dlg._down_btn.isEnabled()), (True, False), "2 is the last in the queue")
        self.assertIn("2 saved from last time", self.win._image_panel._queue_lbl.fullText())
        self.win._clear_queue()
        self.assertEqual([n for n, s in self.saved() if s == ASIDE], ["pic0", "pic1"], "Clear Queue leaves the saved ones")

    def test_delete_saved_asks_first(self):
        self.aside(2)
        self.answer = mw.QMessageBox.StandardButton.No
        self.win._delete_saved()
        self.assertEqual(len(self.saved()), 2)
        self.answer = mw.QMessageBox.StandardButton.Yes
        self.win._delete_saved()
        self.assertEqual((self.saved(), self.win._image_panel._queue_lbl.isHidden()), ([], True))

    def test_no_pods_wanted_means_they_wait(self):
        self.held(2)
        self.quit()
        self.rp.busy = set()
        self.rp.started.clear()
        self.cfg.set("runpod_auto_prompt", True)
        self.on_pods = lambda dlg: 0
        self.reopen()
        self.settle(0.3)
        self.assertEqual((self.win._hold, len(self.win._queue), self.rp.started), ("stopped", 2, []))
        self.win._pod._btn.click()
        self.wait_videos(2)

    def test_pods_started_from_the_first_dialog_take_them(self):
        self.held(4)
        self.quit()
        self.rp.busy = set()
        self.rp.started.clear()
        self.cfg.set("runpod_auto_prompt", True)
        self.on_pods = lambda dlg: 1
        self.reopen()
        self.wait_videos(4)
        self.assertEqual(sorted(self.rp.started), ["a", "b"], "started once, by the dialog")

    def test_local_mode(self):
        self.held(2)
        self.quit()
        self.rp.busy = set()
        self.rp.started.clear()
        self.rp.comfy["c"].mode = "ok"
        self.cfg.set("mode", "local")
        self.cfg.set("comfyui_url", self.rp.comfy["c"].url)
        self.reopen()
        self.wait_videos(2)
        self.assertEqual((self.done("c"), self.rp.started), (2, []))

    def test_the_question_comes_by_itself_when_the_window_opens(self):
        self.held(2)
        self.quit()
        self.boxes.clear()
        self.on_box = self.click("Not Now")
        self.win = mw.MainWindow(self.cfg, "test")
        self.settle(0.3)
        self.assertEqual(self.boxes, [], "not before it is on screen")
        self.win.show()
        self.spin(lambda: self.boxes, "the question")
        self.assertIn("2 videos were not finished", self.boxes[0])

    def test_nothing_saved_nothing_asked(self):
        self.queue(1)
        self.wait_videos(1)
        self.crash()
        self.reopen(answer="", use="a")
        self.assertEqual((self.win._saved, self.win._queue), ([], []))

    def test_a_missing_picture_stays_saved(self):
        self.held(3)
        self.quit()
        self.rp.busy = set()
        (self.tmp / "img" / "pic1.png").unlink()
        self.reopen()
        self.assertIn("1 saved video can't be made", self.popups[0][2])
        self.assertIn("pic1.png", self.popups[0][2])
        self.spin(lambda: len(self.videos()) == 2 and not self.win._runs, "the other two")
        self.assertEqual(self.saved(), [("pic1", ASIDE)])
        self.image("img", b"picture 1", "pic1.png")
        self.win._queue_saved()
        self.wait_videos(3)

    def test_without_an_output_folder_they_stay_saved(self):
        self.held(2)
        self.quit()
        self.cfg.set("output_dir", "")
        self.reopen()
        self.assertEqual((self.popups[0][1], len(self.win._saved), self.win._queue), ("No output folder", 2, []))

    def test_making_a_saved_video_again_is_pointed_out(self):
        self.aside(1)
        same = RunRequest(self.wf, "Kiss", self.tmp / "img" / "pic0.png", "image")
        self.assertIn("saved from last time", self.win._queued_duplicate(same))


class History(Case):
    def test_a_result_finds_its_entry_after_others_were_deleted(self):
        entries = []
        for i in range(3):
            e = make_entry([("2", "text", "Prompt", False, f"prompt {i}")], {}, "")
            e["timestamp"] = f"2026-12-24 10:00:0{i}"
            self.assertEqual(append_entry(self.wf, e), i)
            entries.append(e)
        delete_entries(self.wf, [entries[0]])
        add_results(self.wf, 1, ["one.mp4"], when=entries[1]["timestamp"])
        add_results(self.wf, 0, ["gone.mp4"], when=entries[0]["timestamp"])
        self.assertEqual([(e["positive"], e["results"]) for e in load_history(self.wf)],
                         [("prompt 1", ["one.mp4"]), ("prompt 2", [])])

    def test_repeating_a_prompt_uses_the_time_of_the_entry_it_joins(self):
        first = make_entry([("2", "text", "Prompt", False, "same")], {}, "")
        first["timestamp"] = "2026-12-24 10:00:00"
        append_entry(self.wf, first)
        again = make_entry([("2", "text", "Prompt", False, "same")], {}, "")
        self.assertEqual((append_entry(self.wf, again), again["timestamp"]), (0, "2026-12-24 10:00:00"))


if __name__ == "__main__":
    unittest.main()
