"""Runs against a pretend ComfyUI: name collisions, same-named images, dead servers.

No pod and no real ComfyUI needed. The pretend server copies how ComfyUI
handles uploads, the queue and the history; its "volume" is a dict that two
servers can share, like two pods on one network volume.
"""

import base64
import json
import os
import re
import tempfile
import threading
import time
import unittest
from email.parser import BytesParser
from email.policy import default as mail_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import requests
from PyQt6.QtWidgets import QApplication

import comfy_client
import remote_cleanup
import run_worker
import runpod_api
from comfy_client import ComfyClient, ServerLost, ServerWatch
from run_worker import RunRequest, RunWorker, new_run_stamp, upload_name

APP = QApplication.instance() or QApplication([])

WORKFLOW = {
    "1": {"class_type": "LoadImage", "inputs": {"image": "baked_in.png"}},
    "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "a prompt", "clip": ["9", 0]}},
    "3": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "video/x", "video": ["1", 0]}},
}


class FakeComfy:
    """mode: "ok" finishes every prompt after render_time (at once, unless a
    test sets it); "render" keeps it running;
    "forget" answers but knows nothing, like a restarted ComfyUI; "gone" is
    RunPod's proxy for a stopped pod (404 to everything); "error" reports a
    failed render; "die_on_download" renders, then the pod disappears."""

    def __init__(self, volume=None, mode="ok"):
        self.volume = {} if volume is None else volume
        self.mode = mode
        self.prompts = {}
        self.queued_at = {}
        self.render_time = 0.0
        self.view_failures = 0
        self.upload_500s = 0
        self.password = ""          # set: 401 for whoever doesn't send it, as RunPod's newer ComfyUI images
        self.refused = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def reply(self, code, body=b"", ctype="application/json"):
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def let_in(self):
                sent = base64.b64decode(self.headers.get("Authorization", "").removeprefix("Basic ")).decode()
                if outer.mode == "gone" or not outer.password or sent.partition(":")[2] == outer.password:
                    return True
                outer.refused += 1
                self.reply(401, b"requires a password", "text/plain")
                return False

            def do_GET(self):
                if self.let_in():
                    outer.get(self, urlparse(self.path))

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.let_in():
                    outer.post(self, urlparse(self.path).path, body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def busy(self, pid):
        return self.mode == "render" or time.time() < self.queued_at.get(pid, 0) + self.render_time

    def get(self, h, url):
        if self.mode == "gone":
            return h.reply(404, b"<html>not found</html>", "text/html")
        if url.path == "/system_stats":
            return h.reply(200, {})
        if url.path == "/queue":
            running = [[0, pid] for pid in self.prompts if self.busy(pid)]
            return h.reply(200, {"queue_running": running, "queue_pending": []})
        if url.path.startswith("/history/"):
            pid = url.path.rsplit("/", 1)[1]
            if self.mode in ("forget", "render") or pid not in self.prompts or self.busy(pid):
                return h.reply(200, {})
            if self.mode == "error":
                status = {"completed": False, "status_str": "error", "messages": [
                    ["execution_error", {"node_id": "3", "node_type": "SaveVideo", "exception_message": "out of memory"}]]}
                return h.reply(200, {pid: {"status": status, "outputs": {}}})
            folder, _, name = self.prompts[pid].rpartition("/")
            out = {"filename": f"{name}_00001_.mp4", "subfolder": folder, "type": "output"}
            if self.mode == "die_on_download":
                self.mode = "gone"
            return h.reply(200, {pid: {"status": {"completed": True}, "outputs": {"3": {"images": [out]}}}})
        if url.path == "/view":
            if self.view_failures:
                self.view_failures -= 1
                return h.reply(404)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            data = self.volume.get(f"output/{q.get('subfolder', '')}/{q['filename']}")
            return h.reply(200, data, "video/mp4") if data else h.reply(404)
        h.reply(404)

    def post(self, h, path, body):
        if self.mode == "gone":
            return h.reply(404)
        if path == "/upload/image":
            if self.upload_500s:
                self.upload_500s -= 1
                return h.reply(500)
            head = f"Content-Type: {h.headers['Content-Type']}\r\n\r\n".encode()
            parts = {p.get_param("name", header="content-disposition"): p
                     for p in BytesParser(policy=mail_policy).parsebytes(head + body).iter_parts()}
            data = parts["image"].get_payload(decode=True)
            field = lambda n: parts[n].get_payload(decode=True).decode() if n in parts else ""   # noqa: E731
            name, sub = parts["image"].get_filename(), field("subfolder")
            stem, ext = os.path.splitext(name)
            i = 1
            while field("overwrite") != "true" and self.volume.get(f"input/{sub}/{name}", data) != data:
                name, i = f"{stem} ({i}){ext}", i + 1
            self.volume[f"input/{sub}/{name}"] = data
            return h.reply(200, {"name": name, "subfolder": sub, "type": "input"})
        if path == "/prompt":
            wf = json.loads(body)["prompt"]
            pid = f"prompt-{len(self.prompts) + 1}"
            prefix = wf["3"]["inputs"]["filename_prefix"]
            self.prompts[pid] = prefix
            self.queued_at[pid] = time.time()
            # The "video" is the picture it was given, so a test can see which one it was.
            self.volume[f"output/{prefix}_00001_.mp4"] = self.volume.get(f"input/{wf['1']['inputs']['image']}", b"?")
            return h.reply(200, {"prompt_id": pid})
        h.reply(200, {})


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.addCleanup(run_worker.logger.handlers.clear)
        self.addCleanup(lambda: [h.close() for h in run_worker.logger.handlers])
        self.tmp = Path(d.name)
        self.wf = self.tmp / "Kiss.json"
        self.wf.write_text(json.dumps(WORKFLOW), encoding="utf-8")
        for name, value in (("POLL_EVERY", 0.02), ("CHECK_EVERY", 0.05), ("GONE_AFTER", 0.3), ("SILENT_AFTER", 5),
                            ("FORGOTTEN_AFTER", 0.3), ("DOWNLOAD_RETRY_DELAY", 0.01)):
            patcher = mock.patch.object(comfy_client, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def server(self, **kw):
        s = FakeComfy(**kw)
        self.addCleanup(s.close)
        return s

    def image(self, folder, data, name="image.png"):
        p = self.tmp / folder / name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(data)
        return p

    def worker(self, server, source, **kw):
        cfg = {"mode": "local", "comfyui_url": server.url, "_base_dir": str(self.tmp),
               "output_dir": str(self.tmp / "out"), "output_per_workflow": False}
        w = RunWorker(cfg, RunRequest(self.wf, "Kiss", source, "image", **kw))
        w.seen = {"ok": [], "failed": [], "lost": [], "log": []}
        w.finished_ok.connect(lambda paths, _t: w.seen["ok"].extend(paths))
        w.failed.connect(w.seen["failed"].append)
        w.server_lost.connect(w.seen["lost"].append)
        w.log.connect(w.seen["log"].append)
        return w

    def videos(self):
        out = self.tmp / "out"
        return sorted(p.name for p in out.iterdir()) if out.exists() else []


class Names(Case):
    def test_stamps_are_never_repeated(self):
        got, lock = [], threading.Lock()

        def take():
            for _ in range(50):
                s = new_run_stamp()
                with lock:
                    got.append(s)

        threads = [threading.Thread(target=take) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(set(got)), 400)
        self.assertTrue(all(re.fullmatch(r"\d{8}_\d{6}", s) for s in got))

    def test_same_name_same_second_on_two_pods(self):
        volume = {}
        a, b = self.server(volume=volume), self.server(volume=volume)
        wa = self.worker(a, self.image("one", b"first"))
        wb = self.worker(b, self.image("two", b"second"))
        wa.run()
        wb.run()
        self.assertEqual(wa.seen["failed"] + wb.seen["failed"], [])
        self.assertEqual([Path(p).read_bytes() for p in wa.seen["ok"] + wb.seen["ok"]], [b"first", b"second"])
        self.assertEqual(len(self.videos()), 2)
        folders = {k.split("/")[2] for k in volume if k.startswith("output/")}
        self.assertEqual(len(folders), 2, "each run has its own folder on the volume")

    def test_same_named_images_stay_apart_and_repeats_are_stored_once(self):
        volume = {}
        s = self.server(volume=volume)
        for folder, data in (("one", b"first"), ("two", b"second"), ("one", b"first")):
            self.worker(s, self.image(folder, data)).run()
        uploads = [k for k in volume if k.startswith("input/")]
        self.assertEqual(len(uploads), 2)
        self.assertTrue(all(k.startswith("input/VideoCreatorMulti/image_") for k in uploads))

    def test_upload_name_is_safe_for_comfyui(self):
        name = upload_name(self.image("x", b"1", "Married... with Children.PNG"))
        self.assertNotIn("..", name)
        self.assertTrue(name.endswith(".png"))

    def test_a_video_already_in_the_library_is_never_replaced(self):
        s = self.server()
        w = self.worker(s, self.image("one", b"new"))
        (self.tmp / "out").mkdir()
        old = self.tmp / "out" / f"image_Kiss_{w._stamp}.mp4"
        old.write_bytes(b"old")
        w.run()
        self.assertEqual(old.read_bytes(), b"old")
        self.assertEqual(len(self.videos()), 2)
        self.assertTrue(all(re.fullmatch(r"image_Kiss_\d{8}_\d{6}\.mp4", v) for v in self.videos()))

    def test_a_locked_download_is_kept_not_deleted(self):
        w = self.worker(self.server(), self.image("one", b"new"))
        real, calls = Path.rename, []

        def busy_twice(path, target):
            calls.append(path)
            if len(calls) < 3:
                raise PermissionError(32, "in use")
            return real(path, target)

        with mock.patch.object(Path, "rename", busy_twice):
            w.run()
        self.assertEqual(len(w.seen["ok"]), 1)
        with mock.patch.object(Path, "rename", side_effect=PermissionError(32, "in use")), \
                mock.patch.object(run_worker, "RENAME_TRIES", 1):
            w2 = self.worker(self.server(), self.image("one", b"new"))
            w2.run()
        self.assertIn("It is saved as", w2.seen["failed"][0])
        self.assertEqual(len([v for v in self.videos() if v.endswith(".part")]), 1)

    def test_this_app_keeps_to_its_own_folder_on_the_volume(self):
        self.assertEqual([p for _, p in remote_cleanup.app_folders({})],
                         ["runpod-slim/ComfyUI/output/VideoCreatorMulti/", "runpod-slim/ComfyUI/input/VideoCreatorMulti/"])


class Password(Case):
    """A pod whose ComfyUI asks for a password: RunPod's record of the pod has it."""
    SECRET = "pässwörd: 1\n"

    def setUp(self):
        super().setUp()
        self.s = self.server()
        self.s.password = self.SECRET
        self.pod = {"id": "p", "env": {"COMFYUI_PASSWORD": self.SECRET}}
        self.lookups = []

        def get_pod(i, *_a, **_k):
            self.lookups.append(i)
            if isinstance(self.pod, Exception):
                raise self.pod
            return self.pod
        for name, value in (("_passwords", {}), ("get_pod", get_pod),
                            ("pod_id_from_url", lambda url: "p" if url.startswith(self.s.url) else "")):
            p = mock.patch.object(runpod_api, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_one(self):
        w = self.worker(self.s, self.image("one", b"pic"))
        w.run()
        log = (self.tmp / run_worker.RUN_LOG_NAME).read_text(encoding="utf-8")
        self.assertIn("Uploading image", log)
        said = "\n".join([log, *w.seen["log"], *w.seen["failed"]])
        self.assertNotIn(self.SECRET.strip(), said)
        self.assertNotIn(base64.b64encode(f"comfyui:{self.SECRET}".encode()).decode(), said)
        return w

    def test_the_whole_run_works_and_the_password_is_looked_up_once(self):
        w = self.run_one()
        self.assertEqual(w.seen["failed"], [])
        self.assertEqual([Path(p).read_bytes() for p in w.seen["ok"]], [b"pic"], "the picture arrived whole")
        self.assertEqual((self.lookups, self.s.refused), (["p"], 1))

    def test_a_changed_password_is_looked_up_again(self):
        self.run_one()
        self.s.password = "new"
        self.pod = {"id": "p", "env": {"COMFYUI_PASSWORD": "new"}}
        self.assertEqual(self.run_one().seen["failed"], [])
        self.assertEqual(len(self.lookups), 2)

    def test_no_usable_password_is_explained(self):
        for pod in ({"env": {"COMFYUI_PASSWORD": "{{ RUNPOD_SECRET_x }}"}}, {"env": {"COMFYUI_PASSWORD": "wrong"}},
                    {"env": {}}, {"env": None}, {}, runpod_api.Fatal("no key"), ValueError("not JSON")):
            with self.subTest(pod=pod):
                self.pod = pod
                runpod_api._passwords.clear()
                w = self.run_one()
                self.assertEqual((w.seen["ok"], w.seen["lost"]), ([], []))
                self.assertIn("asks for a password", w.seen["failed"][0])

    def test_a_pod_without_a_password_is_never_looked_up_or_sent_one(self):
        self.s.password = ""
        self.assertEqual(self.run_one().seen["failed"], [])
        self.assertEqual((self.lookups, runpod_api.comfy_headers(self.s.url)), ([], {}))

    def test_another_server_never_gets_it(self):
        self.run_one()
        self.assertEqual(runpod_api.comfy_headers("http://127.0.0.1:8188"), {})

    def test_the_live_progress_connection_gets_it_too(self):
        import websocket
        self.run_one()
        with mock.patch.object(websocket, "create_connection", side_effect=OSError) as connect:
            self.run_one()
        self.assertEqual(connect.call_args.kwargs["header"], runpod_api.comfy_headers(self.s.url))
        self.assertTrue(connect.call_args.kwargs["header"])


class PodIds(unittest.TestCase):
    def test_only_a_real_pod_address_counts(self):
        of = runpod_api.pod_id_from_url
        self.assertEqual(of("https://abc123-8188.proxy.runpod.net/upload/image"), "abc123")
        self.assertEqual(of(runpod_api.proxy_url("abc123") + "/"), "abc123")
        for url in ("", None, "http://127.0.0.1:8188", "https://abc123-8188.example.com/x.proxy.runpod.net",
                    "https://abc123-8188.proxy.runpod.net.example.com/"):
            self.assertEqual(of(url), "", url)


class DeadServers(Case):
    def run_with(self, server, **kw):
        w = self.worker(server, self.image("one", b"pic"), **kw)
        done = threading.Event()
        threading.Thread(target=lambda: (w.run(), done.set()), daemon=True).start()
        end = time.time() + 20
        while not done.is_set() and time.time() < end:
            APP.processEvents()
            time.sleep(0.01)
        APP.processEvents()
        self.assertTrue(done.is_set(), "the run hung")
        return w

    def die_while_rendering(self, server, mode):
        def later():
            while not server.prompts:
                time.sleep(0.01)
            time.sleep(0.1)
            server.mode = mode
        threading.Thread(target=later, daemon=True).start()

    def test_pod_stopped_mid_render_hands_the_run_back(self):
        s = self.server(mode="render")
        self.die_while_rendering(s, "gone")
        w = self.run_with(s)
        self.assertEqual((len(w.seen["lost"]), w.seen["failed"]), (1, []))
        self.assertEqual(w._req.restarts, 1)

    def test_restarted_server_that_forgot_the_run_hands_it_back(self):
        s = self.server(mode="render")
        self.die_while_rendering(s, "forget")
        w = self.run_with(s)
        self.assertEqual((len(w.seen["lost"]), w.seen["failed"]), (1, []))

    def test_second_loss_fails_instead_of_looping(self):
        s = self.server(mode="render")
        self.die_while_rendering(s, "gone")
        w = self.run_with(s, restarts=1)
        self.assertEqual(w.seen["lost"], [])
        self.assertIn("lost its server 2 times", w.seen["failed"][0])

    def test_pod_gone_before_the_start_costs_no_restart(self):
        with mock.patch.object(comfy_client.time, "sleep"):
            w = self.run_with(self.server(mode="gone"))
        self.assertEqual((len(w.seen["lost"]), w._req.restarts), (1, 0))

    def test_pod_dying_during_the_download_leaves_no_half_video(self):
        real_sleep = time.sleep
        with mock.patch.object(ComfyClient, "alive", lambda *_a, **_k: False):
            w = self.run_with(self.server(mode="die_on_download"))
        real_sleep(0)
        self.assertEqual((len(w.seen["lost"]), w.seen["ok"]), (1, []))
        self.assertEqual(self.videos(), [])

    def test_a_real_error_is_reported_not_restarted(self):
        w = self.run_with(self.server(mode="error"))
        self.assertEqual(w.seen["lost"], [])
        self.assertIn("out of memory", w.seen["failed"][0])

    def test_cancel_while_the_server_is_dead(self):
        s = self.server(mode="render")

        def later():
            while not s.prompts:
                time.sleep(0.01)
            s.mode = "gone"
            w_box[0].cancel()
        w_box = []
        original = self.worker

        def capture(*a, **k):
            w_box.append(original(*a, **k))
            return w_box[0]
        self.worker = capture
        threading.Thread(target=later, daemon=True).start()
        w = self.run_with(s)
        self.assertEqual((w.seen["failed"], w.seen["lost"]), (["Cancelled"], []))

    def test_slow_downloads_and_upload_clashes_are_retried(self):
        s = self.server()
        s.view_failures, s.upload_500s = 2, 1
        with mock.patch.object(comfy_client.time, "sleep"):
            w = self.run_with(s)
        self.assertEqual((len(w.seen["ok"]), w.seen["failed"]), (1, []))


class Watch(unittest.TestCase):
    """The patience rules at their real lengths, on a pretend clock."""

    def setUp(self):
        self.now = 0.0

    def watch(self, proxied=True):
        return ServerWatch(proxied, clock=lambda: self.now)

    @staticmethod
    def http(code):
        r = requests.Response()
        r.status_code = code
        return requests.HTTPError(response=r)

    def seconds_until_lost(self, watch, error):
        for self.now in range(0, 3600, 5):
            try:
                watch.failed(error)
            except ServerLost:
                return self.now
        return None

    def test_stopped_pod_is_given_two_minutes(self):
        self.assertEqual(self.seconds_until_lost(self.watch(), self.http(404)), 120)

    def test_busy_pod_and_own_network_get_ten(self):
        for e in (self.http(524), requests.ReadTimeout(), requests.ConnectionError()):
            self.assertEqual(self.seconds_until_lost(self.watch(), e), 600, repr(e))

    def test_closed_local_comfyui_is_given_two_minutes(self):
        self.assertEqual(self.seconds_until_lost(self.watch(proxied=False), requests.ConnectionError()), 120)

    def test_one_answer_starts_the_count_again(self):
        w = self.watch()
        w.failed(self.http(502))
        self.now = 119
        w.known()
        self.now = 200
        w.failed(self.http(502))        # 200 s after the first failure, but it answered in between

    def test_forgotten_run_is_given_a_minute(self):
        w = self.watch()
        w.unknown()
        self.now = 59
        w.unknown()
        self.now = 60
        with self.assertRaises(ServerLost):
            w.unknown()


class Websocket(Case):
    """The usual route: progress over a websocket."""

    def client(self, server, messages):
        import websocket

        class Socket:
            def recv(self):
                if messages:
                    return json.dumps(messages.pop(0))
                time.sleep(0.01)
                # a resource monitor's chatter: the socket is never quiet
                return json.dumps({"type": "crystools.monitor", "data": {}})

            def close(self):
                pass

        p = mock.patch.object(websocket, "create_connection", lambda *_a, **_k: Socket())
        p.start()
        self.addCleanup(p.stop)
        server.prompts["p1"] = "x/y"
        return ComfyClient(server.url)

    def wait(self, client):
        client.wait("p1", {}, lambda *_a: None, lambda *_a: None, lambda: False)

    def test_missed_finish_is_noticed_despite_chatter(self):
        self.wait(self.client(self.server(), []))

    def test_dead_server_is_noticed_despite_chatter(self):
        with self.assertRaisesRegex(ServerLost, "went away"):
            self.wait(self.client(self.server(mode="gone"), []))

    def test_normal_finish(self):
        self.wait(self.client(self.server(mode="render"),
                              [{"type": "executing", "data": {"prompt_id": "p1", "node": "3"}},
                               {"type": "progress", "data": {"value": 1, "max": 4, "node": "3"}},
                               {"type": "executing", "data": {"prompt_id": "p1", "node": None}}]))


if __name__ == "__main__":
    unittest.main()
