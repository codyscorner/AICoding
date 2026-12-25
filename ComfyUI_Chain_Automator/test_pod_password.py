"""Pods whose ComfyUI asks for a password: found on RunPod, sent along, never shown.

Uses a pretend ComfyUI on this PC. No pod is contacted. Run: python -m unittest test_pod_password
"""

import base64
import json
import os
import re
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import requests

import runpod_api
from image_gen_worker import ImageGenWorker

HERE = Path(__file__).parent
FILES = ["batch_worker.py", "image_gen_worker.py"]
SECRET = "p\u00e4ssw\u00f6rd: 1\n"
PICTURE = bytes(range(256)) * 400


def client(url):
    c = ImageGenWorker.__new__(ImageGenWorker)            # only its ComfyUI calls are used
    c._url, c._client_id = url, "test"
    return c


def send_picture(c, path):
    return c._upload_image(path)


class Password(unittest.TestCase):
    def setUp(self):
        self.password, self.refused, self.got, self.lookups = SECRET, 0, {}, []
        self.env = {"COMFYUI_PASSWORD": SECRET}
        case = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                sent = base64.b64decode((self.headers.get("Authorization") or "").removeprefix("Basic ")).decode()
                ok = not case.password or sent.partition(":")[2] == case.password
                if ok:
                    case.got[self.path] = body
                else:
                    case.refused += 1
                out = json.dumps({"name": "up.png", "prompt_id": "p1"}).encode() if ok else b"requires a password"
                self.send_response(200 if ok else 401)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_GET = do_POST = answer

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.url = f"http://127.0.0.1:{httpd.server_address[1]}"

        def get_pod(pod_id, *_a, **_k):
            self.lookups.append(pod_id)
            return {"id": pod_id, "env": self.env}
        for name, value in (("_passwords", {}), ("get_pod", get_pod), ("proxy_url", lambda _id: self.url),
                            ("COMFY_INTERVAL", 0.05), ("pod_id_from_url", lambda u: "pod" if u.startswith(self.url) else "")):
            p = mock.patch.object(runpod_api, name, value)
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.picture = Path(tmp.name) / "pic.png"
        self.picture.write_bytes(PICTURE)

    def test_a_picture_and_a_workflow_get_through(self):
        c = client(self.url)
        self.assertEqual(send_picture(c, self.picture), "up.png")
        self.assertIn(PICTURE, self.got["/upload/image"], "the whole picture, also after the refused first try")
        self.assertEqual(c._queue_prompt({"1": {}}), "p1")
        self.assertEqual((self.lookups, self.refused), (["pod"], 1), "looked up once, then remembered")

    def test_a_changed_password_is_looked_up_again(self):
        runpod_api.comfy_get(self.url + "/queue")
        self.password = "new"
        self.env = {"COMFYUI_PASSWORD": "new"}
        self.assertEqual(runpod_api.comfy_get(self.url + "/queue").status_code, 200)

    def test_no_usable_password_is_explained_and_never_shown(self):
        for env in ({"COMFYUI_PASSWORD": "{{ RUNPOD_SECRET_x }}"}, {"COMFYUI_PASSWORD": "wrong"}, {}, None):
            with self.subTest(env=env):
                self.env = env
                runpod_api._passwords.clear()
                with self.assertRaisesRegex(requests.HTTPError, "asks for a password") as e:
                    send_picture(client(self.url), self.picture)
                self.assertNotIn("wrong", str(e.exception).split("working")[0])

    def test_without_a_password_nothing_is_looked_up(self):
        self.password = ""
        send_picture(client(self.url), self.picture)
        self.assertEqual((self.lookups, runpod_api.comfy_headers(self.url)), ([], {}))

    def test_a_starting_pod_with_a_password_counts_as_ready(self):
        self.assertEqual(runpod_api.wait_comfy("pod", timeout=5), self.url)
        self.env = {}
        runpod_api._passwords.clear()
        with self.assertRaisesRegex(runpod_api.Unavailable, "asks for a password"):
            runpod_api.wait_comfy("pod", timeout=0.2)

    def test_other_servers_never_get_it(self):
        runpod_api.comfy_get(self.url + "/queue")
        self.assertTrue(runpod_api.comfy_headers(self.url))
        self.assertEqual(runpod_api.comfy_headers("http://127.0.0.1:1"), {})


class Code(unittest.TestCase):
    def test_no_call_goes_around_the_password(self):
        for name in FILES:
            text = (HERE / name).read_text(encoding="utf-8")
            self.assertEqual(re.findall(r"requests\.(?:get|post|request)\(.*", text), [], name)
            for call in re.findall(r"create_connection\(.*?\n?.*?\)\)?\n", text):
                self.assertIn("comfy_headers", call, name)

    def test_only_a_real_pod_address_counts(self):
        of = runpod_api.pod_id_from_url
        self.assertEqual(of("https://abc123-8188.proxy.runpod.net/upload/image"), "abc123")
        for url in ("", None, "http://127.0.0.1:8188", "https://abc123-8188.example.com/x.proxy.runpod.net"):
            self.assertEqual(of(url), "", url)


if __name__ == "__main__":
    unittest.main()
