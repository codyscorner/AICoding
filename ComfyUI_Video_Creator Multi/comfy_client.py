"""Thin ComfyUI HTTP/websocket client — works the same against a local
server and a RunPod HTTPS proxy URL.
"""

from __future__ import annotations

import json
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Callable

import requests

import runpod_api
from workflow_tools import STATUS_NODE_LABELS

POLL_EVERY = 3            # seconds between polls when there is no websocket
CHECK_EVERY = 20          # seconds without news of our prompt before asking the server about it
GONE_AFTER = 120          # the server refuses us (stopped pod, closed ComfyUI) for this long: it is gone
SILENT_AFTER = 600        # no answer at all for this long; generous, a busy ComfyUI or our own network can stall
FORGOTTEN_AFTER = 60      # it answers but doesn't know our prompt: it restarted
DOWNLOAD_RETRY_DELAY = 5


class ServerLost(RuntimeError):
    """The server went away, or restarted and forgot the prompt, during a run.
    The run itself did nothing wrong, so it can be started again."""


class ServerWatch:
    """Decides when a server that stopped cooperating is really gone, so a
    run can't wait forever on a pod that died under it."""

    def __init__(self, proxied: bool, clock: Callable[[], float] = time.monotonic):
        self._proxied = proxied           # https proxy: no HTTP reply at all points at our own network
        self._clock = clock
        self._silent: float | None = None
        self._refused: float | None = None
        self._unknown: float | None = None

    def heard(self):
        """The server said something."""
        self._silent = self._refused = None

    def known(self):
        """The server has our prompt."""
        self.heard()
        self._unknown = None

    def unknown(self):
        """The server answers, but has no trace of our prompt."""
        self.heard()
        now = self._clock()
        if self._unknown is None:
            self._unknown = now
        elif now - self._unknown >= FORGOTTEN_AFTER:
            raise ServerLost("The server no longer knows this run; it most likely restarted during the render.")

    def failed(self, error: Exception):
        """A request to the server failed."""
        now = self._clock()
        if self._silent is None:
            self._silent = now
        if self._is_refusal(error) and self._refused is None:
            self._refused = now
        if self._refused is not None and now - self._refused >= GONE_AFTER:
            raise ServerLost(f"The server went away during the render ({_short_error(error)}).")
        if now - self._silent >= SILENT_AFTER:
            raise ServerLost(f"The server hasn't answered for {SILENT_AFTER // 60} minutes ({_short_error(error)}).")

    def _is_refusal(self, error: Exception) -> bool:
        """Something answered "not here", as opposed to "too slow" or no reply."""
        response = getattr(error, "response", None)
        if response is not None:
            return response.status_code not in (504, 524)     # the proxy timing out on a busy server
        if isinstance(error, requests.Timeout):
            return False
        # Nobody listening on a local port is a closed ComfyUI. RunPod's proxy
        # always answers, so no connection there means our own internet.
        return isinstance(error, requests.ConnectionError) and not self._proxied


class ComfyClient:
    def __init__(self, base_url: str, log: Callable[[str], None] | None = None):
        self.url = base_url.rstrip("/")
        self.client_id = str(uuid.uuid4())
        self._log = log or (lambda _m: None)

    # ------------------------------------------------------------------ #
    # Basic calls
    # ------------------------------------------------------------------ #

    def _send(self, method: str, path: str, **kw) -> requests.Response:
        """Every request goes through here, for pods that ask for a password."""
        r = runpod_api.comfy_request(method, self.url + path, **kw)
        if r.status_code == 401 and runpod_api.pod_id_from_url(self.url):
            r.close()
            raise requests.HTTPError(runpod_api.PASSWORD_HELP, response=r)
        return r

    def test(self) -> dict:
        r = self._send("GET", "/system_stats", timeout=15)
        r.raise_for_status()
        return r.json()

    def alive(self, attempts: int = 1, gap: float = 2.0) -> bool:
        """Is a ComfyUI answering at this URL? Never raises.

        A stopped pod's proxy says 404 and a closed local ComfyUI refuses the
        connection. A server that accepts the connection but is slow to reply
        is busy (loading a model), and 401/403 is a server too, so both count
        as up and the run itself reports whatever is wrong."""
        for n in range(attempts):
            if n:
                time.sleep(gap)
            try:
                code = runpod_api.comfy_request("GET", f"{self.url}/system_stats", timeout=(5, 15)).status_code
                if code in (200, 401, 403):
                    return True
            except requests.ReadTimeout:
                return True
            except requests.RequestException:      # refused, no DNS, blank URL...
                pass
        return False

    def upload(self, path: Path, subfolder: str = "", overwrite: bool = True,
               name: str = "", attempts: int = 3) -> str:
        """Upload an image or video into ComfyUI's input folder, as ``name``
        if given. Returns the name a Load node should reference
        (``subfolder/name`` when nested).

        Without ``overwrite`` ComfyUI keeps a file that is already there and
        identical, and saves a different one under a new name, so always use
        the returned name."""
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = {"type": "input", "overwrite": "true" if overwrite else "false"}
        if subfolder:
            data["subfolder"] = subfolder
        for attempt in range(1, attempts + 1):
            with open(path, "rb") as f:
                r = self._send(
                    "POST", "/upload/image",
                    files={"image": (name or path.name, f, ctype)},
                    data=data,
                    timeout=600,
                )
            # Two pods creating the same new folder on the shared volume at
            # the same moment: ComfyUI answers 500 to one of them.
            if r.status_code != 500 or attempt == attempts:
                break
            time.sleep(1)
        r.raise_for_status()
        info = r.json()
        name = info.get("name", path.name)
        sub = info.get("subfolder", "") or ""
        return f"{sub}/{name}" if sub else name

    def queue(self, workflow: dict) -> str:
        r = self._send(
            "POST", "/prompt",
            json={"prompt": workflow, "client_id": self.client_id, "extra_data": {"extra_pnginfo": {}}},
            timeout=60,
        )
        if r.status_code >= 400:
            # ComfyUI returns a JSON body describing which node failed validation
            try:
                body = r.json()
            except ValueError:
                body = r.text
            raise RuntimeError(f"ComfyUI rejected the workflow ({r.status_code}): {_format_prompt_error(body)}")
        return r.json()["prompt_id"]

    def list_models(self, folder: str = "loras") -> list[str]:
        """Names the server's Load LoRA nodes accept. Newer ComfyUI exposes
        /models/<folder>; older builds only have /object_info."""
        try:
            r = self._send("GET", f"/models/{folder}", timeout=20)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, list):
                    return [str(x) for x in data]
        except (requests.RequestException, ValueError):
            pass
        r = self._send("GET", "/object_info/LoraLoaderModelOnly", timeout=20)
        r.raise_for_status()
        info = r.json().get("LoraLoaderModelOnly", {})
        opts = (info.get("input", {}).get("required", {}).get("lora_name") or [[]])[0]
        return [str(x) for x in opts] if isinstance(opts, list) else []

    def history(self, prompt_id: str) -> dict:
        r = self._send("GET", f"/history/{prompt_id}", timeout=20)
        r.raise_for_status()
        return r.json().get(prompt_id, {})

    def interrupt(self, prompt_id: str = "") -> None:
        if prompt_id:
            try:
                self._send("POST", "/queue", json={"delete": [prompt_id]}, timeout=10)
            except Exception:
                pass
        try:
            self._send("POST", "/interrupt", timeout=10)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # Waiting
    # ------------------------------------------------------------------ #

    def wait(self, prompt_id: str, workflow: dict,
             on_step: Callable[[int, int, str], None],
             on_phase: Callable[[str], None],
             cancelled: Callable[[], bool]) -> None:
        """Block until the prompt finishes. Live step progress over the
        websocket, HTTP polling if the socket is unavailable. Raises on a
        server-side execution error, and ServerLost when the server is gone
        or has restarted."""
        try:
            import websocket
        except ImportError:
            self._poll(prompt_id, cancelled)
            return

        ws_url = self.url.replace("https://", "wss://").replace("http://", "ws://")
        try:
            ws = websocket.create_connection(f"{ws_url}/ws?clientId={self.client_id}", timeout=20,
                                             header=runpod_api.comfy_headers(self.url))
        except Exception as e:  # noqa: BLE001
            self._log(f"Websocket unavailable ({type(e).__name__}) — polling instead")
            self._poll(prompt_id, cancelled)
            return

        start = time.time()
        last_minute = 0
        logged_node = None
        started = False
        watch = ServerWatch(self._proxied)
        last_news = time.monotonic()      # last message about our prompt, or last time we asked
        try:
            while not cancelled():
                # Quiet stretch (model load, VAE decode): ask, so neither a
                # missed finish nor a dead server can hang us forever. Timed
                # rather than left to the socket timeout, because servers with
                # a resource monitor chat about other things all the time.
                if time.monotonic() - last_news >= CHECK_EVERY:
                    last_news = time.monotonic()
                    if self._check(prompt_id, watch) == "done":
                        return
                try:
                    msg = ws.recv()
                except websocket.WebSocketTimeoutException:
                    minute = int(time.time() - start) // 60
                    if minute > last_minute:
                        last_minute = minute
                        self._log(f"Running... ({minute}m)")
                    continue
                except Exception:
                    self._log("Websocket dropped — polling instead")
                    self._poll(prompt_id, cancelled)
                    return

                if isinstance(msg, bytes):
                    continue  # binary preview frames
                try:
                    payload = json.loads(msg)
                except ValueError:
                    continue
                mtype = payload.get("type")
                data = payload.get("data", {}) or {}
                if mtype == "progress" or data.get("prompt_id") == prompt_id:
                    last_news = time.monotonic()
                    watch.known()
                if mtype == "progress":
                    on_step(int(data.get("value", 0)), int(data.get("max", 1)),
                            str(data.get("node") or ""))
                    minute = int(time.time() - start) // 60
                    if minute > last_minute:
                        last_minute = minute
                        self._log(f"Running... ({minute}m)")
                elif mtype == "executing" and data.get("prompt_id") == prompt_id:
                    node_id = data.get("node")
                    if node_id is None:
                        return  # prompt finished
                    if not started:
                        started = True
                        self._log("ComfyUI started processing")
                    if node_id != logged_node:
                        logged_node = node_id
                        ct = (workflow.get(node_id) or {}).get("class_type", "")
                        label = STATUS_NODE_LABELS.get(ct)
                        if label:
                            on_phase(label)
                elif mtype == "execution_error" and data.get("prompt_id") == prompt_id:
                    raise RuntimeError(_format_exec_error(data))
                elif mtype == "execution_interrupted" and data.get("prompt_id") == prompt_id:
                    return
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def _history_done(self, prompt_id: str) -> bool:
        h = self.history(prompt_id)
        if not h:
            return False
        status = h.get("status", {}) or {}
        if status.get("completed", False):
            return True
        msgs = status.get("messages", []) or []
        if msgs and msgs[-1][0] == "execution_error":
            raise RuntimeError(_format_exec_error(msgs[-1][1]))
        if status.get("status_str") == "error":
            raise RuntimeError("ComfyUI reported an execution error — check the server console.")
        return False

    @property
    def _proxied(self) -> bool:
        return self.url.lower().startswith("https://")

    def _check(self, prompt_id: str, watch: ServerWatch) -> str:
        """Ask the server about our prompt: "done", "running", "queued",
        "waiting" (it answers but doesn't list the prompt) or "no answer".
        Raises on an execution error, and ServerLost once ``watch`` has seen
        enough."""
        try:
            r = self._send("GET", "/queue", timeout=10)
            r.raise_for_status()
            q = r.json()
            if prompt_id in [item[1] for item in q.get("queue_running", [])]:
                watch.known()
                return "running"
            if prompt_id in [item[1] for item in q.get("queue_pending", [])]:
                watch.known()
                return "queued"
            if self._history_done(prompt_id):
                return "done"
            in_history = bool(self.history(prompt_id))
        except requests.RequestException as e:
            self._log(f"No answer from the server: {_short_error(e)}")
            watch.failed(e)
            return "no answer"
        if in_history:
            watch.known()
        else:
            watch.unknown()
        return "waiting"

    def _poll(self, prompt_id: str, cancelled: Callable[[], bool]) -> None:
        watch = ServerWatch(self._proxied)
        labels = {"running": "Running", "queued": "Queued", "waiting": "Waiting for history"}
        start = time.monotonic()
        last_minute = 0
        while not cancelled():
            time.sleep(POLL_EVERY)
            state = self._check(prompt_id, watch)
            if state == "done":
                return
            minute = int(time.monotonic() - start) // 60
            if minute > last_minute and state in labels:
                last_minute = minute
                self._log(f"{labels[state]}... ({minute}m)")

    # ------------------------------------------------------------------ #
    # Outputs
    # ------------------------------------------------------------------ #

    @staticmethod
    def collect_outputs(history_entry: dict, preferred_nodes: list[str]) -> list[dict]:
        """File records ({filename, subfolder, type}) the prompt produced.
        Video-output nodes are checked first; ComfyUI's native SaveVideo
        reports under the "images" key, VHS_VideoCombine under "gifs"."""
        outputs = history_entry.get("outputs", {}) or {}
        video_exts = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".gif")

        for nid in preferred_nodes:
            node_out = outputs.get(nid, {}) or {}
            files = node_out.get("videos") or node_out.get("gifs") or node_out.get("images") or []
            if files:
                return sorted(files, key=lambda f: f.get("filename", ""))

        for node_out in outputs.values():
            files = node_out.get("videos") or node_out.get("gifs") or []
            if files:
                return sorted(files, key=lambda f: f.get("filename", ""))

        for node_out in outputs.values():
            files = [f for f in node_out.get("images", []) if f.get("filename", "").lower().endswith(video_exts)]
            if files:
                return sorted(files, key=lambda f: f.get("filename", ""))

        for node_out in outputs.values():
            files = node_out.get("images") or []
            if files:
                return sorted(files, key=lambda f: f.get("filename", ""))
        return []

    def download(self, file_info: dict, dest: Path, attempts: int = 6) -> Path:
        """Save one output file as ``dest``. A failed attempt, including a
        connection that drops halfway, is retried from the start."""
        params = {
            "filename": file_info["filename"],
            "subfolder": file_info.get("subfolder", "") or "",
            "type": file_info.get("type", "output") or "output",
        }
        dest.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(1, attempts + 1):
            try:
                with self._send("GET", "/view", params=params, timeout=600, stream=True) as dl:
                    dl.raise_for_status()
                    with open(dest, "wb") as f:
                        for chunk in dl.iter_content(1024 * 1024):
                            f.write(chunk)
                return dest
            except requests.RequestException as e:
                if attempt == attempts:
                    raise
                self._log(f"Not ready ({_short_error(e)}), retrying ({attempt}/{attempts})...")
                time.sleep(DOWNLOAD_RETRY_DELAY)
        return dest


# --------------------------------------------------------------------- #
# Error formatting
# --------------------------------------------------------------------- #

def _short_error(e: Exception) -> str:
    """One readable phrase; the full text carries the whole URL and more."""
    response = getattr(e, "response", None)
    if response is not None:
        return f"HTTP {response.status_code}"
    if isinstance(e, requests.Timeout):
        return "timed out"
    if isinstance(e, requests.ConnectionError):
        return "no connection"
    return type(e).__name__


def _format_exec_error(data: dict) -> str:
    node_type = data.get("node_type", "")
    node_id = data.get("node_id", "")
    msg = data.get("exception_message", "") or data.get("exception_type", "") or "unknown error"
    where = f" in node {node_id} ({node_type})" if node_id or node_type else ""
    return f"ComfyUI execution error{where}: {msg}"


def _format_prompt_error(body) -> str:
    if not isinstance(body, dict):
        return str(body)[:800]
    err = body.get("error", {})
    parts = []
    if isinstance(err, dict):
        parts.append(err.get("message", "") or "")
        if err.get("details"):
            parts.append(str(err["details"]))
    node_errors = body.get("node_errors", {}) or {}
    for nid, info in node_errors.items():
        ct = info.get("class_type", "")
        for e in info.get("errors", []) or []:
            parts.append(f"node {nid} ({ct}): {e.get('message', '')} {e.get('details', '')}".strip())
    return "; ".join(p for p in parts if p)[:1200] or str(body)[:800]
