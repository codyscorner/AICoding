"""RunPod control-plane client — resume, stop and inspect pods the user
already owns.

Deliberately narrow: this never creates or terminates a pod. Pods are built and
approved by hand in the RunPod console; all this module does is wake one up,
put it to sleep, and report what state it is in.

Plain ``requests`` against REST v2 rather than the official ``runpod`` SDK: the
SDK drags in fastapi[all], boto3, cryptography and paramiko (tens of MB onto a
single-file EXE) to make four HTTP calls, and its pod functions still go through
the GraphQL API that RunPod is retiring in early 2027.

No Qt in here on purpose — the whole chain is runnable from a terminal
(``python runpod_api.py wake``) so pod behaviour can be tested without the app.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import requests

from config import app_dir

API_BASE = "https://api.runpod.io/v2"
# The REST API has no account endpoint; balance and spend rate come from
# the older GraphQL API, which takes the same key.
GRAPHQL_URL = "https://api.runpod.io/graphql"
API_KEY_ENV = "RUNPOD_API_KEY"

# Fallback when the environment variable isn't set. Lives next to the EXE like
# every other portable file this app owns, and is gitignored repo-wide by
# `**/api_keys.json` so it can't be committed by accident.
KEY_FILE_NAME = "api_keys.json"
KEY_FILE_FIELD = "runpod_api_key"

# ComfyUI's port *inside* the pod. RunPod's HTTP proxy addresses the internal
# port, not the mapped public one, so this is what goes in the hostname.
COMFY_PORT = 8188
PROXY_HOST = "proxy.runpod.net"

HTTP_TIMEOUT = 30           # control-plane calls; these are quick
ACTION_TIMEOUT = 60         # start/stop take a beat longer to be accepted

# A resume only has to bring up a container on a machine that already has the
# image cached, so it is normally 15-60s. Past two minutes something is wrong.
RUNNING_TIMEOUT = 120
RUNNING_INTERVAL = 3

# How long a just-started pod may still report EXITED before that is believed.
# RunPod accepts the start action before the pod leaves EXITED, so polling
# immediately reads the old state.
EXITED_GRACE = 30
# ...and right after it flips to RUNNING the `runtime` block (uptime, ports,
# the attached-GPU list) is still null for a few seconds: the control plane
# changes the status before the container has reported in. Judging the GPU
# inside that gap stopped a perfectly good pod as "started with no GPU
# attached" (2026-09-12, 09:12 - RUNNING and rejected in the same second), so
# a RUNNING pod whose runtime hasn't arrived yet gets this long to report.
RUNTIME_GRACE = 60

# ComfyUI itself then has to scan models and import custom nodes, which is the
# slow part and varies a lot with how many nodes a pod has.
# On a slow day of RunPod's storage 5 minutes weren't enough (2026-12-25), and the
# pod was given back just before it was ready.
COMFY_TIMEOUT = 600
COMFY_INTERVAL = 5

# Be polite to the ~60 req/min budget when walking several candidates.
CANDIDATE_DELAY = 2.0
# ...and when several pods start at once: their status checks share this many.
CHECKS_PER_MINUTE = 40
LOST_CHECKS = 5             # failed status checks in a row before a starting pod is given up

# Between tries to stop a pod that is only just coming up.
STOP_RETRY = 5

# In wake_pods' list of reasons: a pod that is up but wasn't picked.
LEFT_ALONE = "already running, left alone"

# RunPod has no machine-readable "out of capacity" code — a 400 carries both
# rule violations and capacity exhaustion, separated only by human-readable
# text. These are observed strings, not a documented contract, so treat a miss
# as fatal rather than silently burning through every candidate.
CAPACITY_MARKERS = (
    "no longer any instances available",
    "no instances available",
    "not enough capacity",
    "no availability",
    "enough disk space",
)

ACTIVE_STATES = ("RUNNING", "STARTING", "PROVISIONING")
DEAD_STATES = ("EXITED", "ERROR", "TERMINATED")


class RunPodError(Exception):
    """Base for everything this module raises."""


class Unavailable(RunPodError):
    """This particular pod can't run right now — try the next candidate."""


class NotStarted(Unavailable):
    """RunPod refused the start, so there is certainly nothing to stop."""


class StillRunning(Unavailable):
    """The pod came up wrong and could not be stopped again: it is billing."""


class Fatal(RunPodError):
    """Something wrong with the key, the account or the request. Stop the chain;
    trying four more pods will fail exactly the same way."""


# ---------------------------------------------------------------------- #
# Plumbing
# ---------------------------------------------------------------------- #

def api_key() -> str:
    """Environment variable first, then api_keys.json next to the EXE.

    Never video_creator_config.json: the build script deliberately preserves and
    copies that file on every deploy, so a key in it would travel along with it.
    Keeping the secret in its own gitignored file means the settings file stays
    safe to copy between machines.

    RunPod has no pod-level key scoping, so whatever key this returns can also
    create and terminate pods, not just resume them.
    """
    env = (os.environ.get(API_KEY_ENV) or "").strip()
    if env:
        return env
    try:
        with open(app_dir() / KEY_FILE_NAME, "r", encoding="utf-8") as f:
            return (json.load(f).get(KEY_FILE_FIELD) or "").strip()
    except (OSError, ValueError, AttributeError):
        return ""


def have_key() -> bool:
    return bool(api_key())


def _session(key: str | None = None) -> requests.Session:
    key = key or api_key()
    if not key:
        raise Fatal(
            f"No RunPod API key. Put it in {KEY_FILE_NAME} next to the app as "
            f'"{KEY_FILE_FIELD}", or set the {API_KEY_ENV} environment variable.'
        )
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    return s


def _detail(r: requests.Response) -> str:
    """Pull the human-readable bit out of an error body (RFC 9457 or plain)."""
    try:
        body = r.json()
    except ValueError:
        return (r.text or "")[:300]
    if isinstance(body, dict):
        for field in ("detail", "message", "error", "title"):
            if body.get(field):
                return str(body[field])[:300]
    return str(body)[:300]


def _is_capacity(text: str) -> bool:
    low = (text or "").lower()
    return any(m in low for m in CAPACITY_MARKERS)


def pod_id_from_url(url: str) -> str:
    """Recover the pod id from a proxy URL, or "" if it isn't one.

    Lets the app show spend for a pod someone started in the console, since the
    configured server URL is the only record that it is the one in use.
    """
    host = (url or "").strip().split("//")[-1].split("/")[0]        # <id>-<port>.proxy.runpod.net
    if not host.endswith(f".{PROXY_HOST}"):
        return ""
    head = host.split(f".{PROXY_HOST}")[0]
    return head.rsplit("-", 1)[0] if "-" in head else ""


def proxy_url(pod_id: str, port: int = COMFY_PORT) -> str:
    """Deterministic, and stable for the life of the pod — only terminating a
    pod changes its ID, so this URL survives any number of stop/start cycles."""
    return f"https://{pod_id}-{port}.{PROXY_HOST}"


def test_connection(key: str | None = None) -> tuple[bool, str]:
    """Is RunPod reachable, and does this key work?

    Checks an unauthenticated endpoint first so an outage can be told apart from
    a rejected key — otherwise a bad key and a bad day look identical, and v2
    reports auth failures as a 500 rather than a 401, which makes guessing worse.

    Returns (ok, message) — safe to show straight to the user.
    """
    k = (key or api_key()).strip()
    if not k:
        return False, f"No API key found. Add one to {KEY_FILE_NAME} next to the app."

    # 1. Is RunPod itself up? This needs no auth.
    try:
        r = requests.get(f"{API_BASE}/openapi.json", timeout=15)
        reachable = r.status_code < 500
    except requests.RequestException as e:
        return False, f"Can't reach RunPod at all ({type(e).__name__}). Check your connection."
    if not reachable:
        return False, (f"RunPod's API is returning {r.status_code} on a request that needs no "
                       "key — that's an outage on their end, not your key. Try again later.")

    # 2. Does the key work? v1 and GraphQL give honest 401s where v2 gives 500s,
    #    so they are the ones worth believing about auth.
    headers = {"Authorization": f"Bearer {k}"}
    verdicts = []
    for label, url in (("v2", f"{API_BASE}/pods"),
                       ("v1", "https://rest.runpod.io/v1/pods")):
        try:
            resp = requests.get(url, headers=headers, timeout=20)
        except requests.RequestException as e:
            verdicts.append((label, None, str(e)))
            continue
        verdicts.append((label, resp.status_code, ""))
        if resp.status_code == 200:
            try:
                pods = resp.json()
                pods = pods.get("pods", []) if isinstance(pods, dict) else pods
                return True, f"Connected. {len(pods)} pod(s) on the account."
            except ValueError:
                return True, "Connected, but RunPod returned something that isn't JSON."

    codes = {c for _, c, _ in verdicts}
    if 401 in codes or 403 in codes:
        return False, ("RunPod is up but rejected this key (401). It has most likely been "
                       "revoked or regenerated. Create a new one at console.runpod.io -> "
                       "Settings -> API Keys, with All permissions.")
    detail = ", ".join(f"{lbl}={code or 'error'}" for lbl, code, _ in verdicts)
    return False, (f"RunPod is up but the pod API failed ({detail}). Not clearly an auth "
                   "problem — likely a partial outage. Worth retrying shortly.")


# ---------------------------------------------------------------------- #
# Reads
# ---------------------------------------------------------------------- #

def account_balance(key: str | None = None, session: requests.Session | None = None) -> dict:
    """Account-wide money, from GraphQL ``myself``: ``balance`` (USD left),
    ``spend_per_hr`` (everything running right now, all pods, storage
    included) and ``spend_limit`` (the console's own cap). Raises Fatal."""
    s = session or _session(key)
    query = "{ myself { clientBalance currentSpendPerHr spendLimit } }"
    try:
        r = s.post(GRAPHQL_URL, json={"query": query}, timeout=HTTP_TIMEOUT)
    except requests.RequestException as e:
        raise Fatal(f"Can't reach RunPod ({type(e).__name__}). Check your connection.") from e
    if r.status_code in (401, 403):
        raise Fatal(f"RunPod rejected the API key ({r.status_code}). {_detail(r)}")
    if not r.ok:
        raise Fatal(f"RunPod returned {r.status_code}: {_detail(r)}")
    try:
        me = (r.json().get("data") or {}).get("myself") or {}
    except ValueError as e:
        raise Fatal(f"RunPod returned something that isn't JSON: {e}") from e
    if not me:
        raise Fatal("RunPod returned no account data for this key.")

    def num(v):
        try:
            return float(v or 0.0)
        except (TypeError, ValueError):
            return 0.0
    return {"balance": num(me.get("clientBalance")),
            "spend_per_hr": num(me.get("currentSpendPerHr")),
            "spend_limit": num(me.get("spendLimit"))}


def balance_summary(info: dict) -> str:
    """One ASCII line: 'balance $368.47 | $2.14/hr | ~172h left'. The
    hours are balance over the account-wide rate, so they cover every pod
    and volume on the account, not only the one this app is using."""
    bal, rate = info.get("balance", 0.0), info.get("spend_per_hr", 0.0)
    line = f"balance ${bal:.2f}"
    if rate > 0:
        line += f"  |  ${rate:.2f}/hr  |  ~{format_duration(int(bal / rate * 3600))} left"
    return line


def list_pods(key: str | None = None) -> list[dict]:
    """Every pod on the account, stopped ones included. WITHOUT uptime or an
    attached GPU: `runtime` is null in RunPod's list, even for a pod that has
    been up for hours (seen 2026-12-24). See live_pods."""
    s = _session(key)
    try:
        r = s.get(f"{API_BASE}/pods", timeout=HTTP_TIMEOUT)
    except requests.RequestException as e:
        raise Fatal(f"Can't reach RunPod ({type(e).__name__}). Check your connection.") from e
    if r.status_code in (401, 403):
        raise Fatal(f"RunPod rejected the API key ({r.status_code}). {_detail(r)}")
    if not r.ok:
        raise Fatal(f"RunPod returned {r.status_code}: {_detail(r)}")
    try:
        return r.json().get("pods", [])
    except ValueError as e:
        raise Fatal(f"RunPod returned something that isn't JSON: {e}") from e


def live_pods(key: str | None = None, only: set[str] | None = None) -> list[dict]:
    """list_pods, with the uptime and GPU of the running ones (of ``only``, or
    all): each is asked for on its own, as only that answer has them. A pod that
    gives no answer keeps its list record, which gpu_state reads as "pending"
    (nothing known), not as a pod without a GPU or without any spend."""
    pods = list_pods(key)
    ask = [n for n, p in enumerate(pods)
           if p.get("status") == "RUNNING" and (only is None or p.get("id") in only)]

    def details(n: int) -> dict:
        try:
            return get_pod(pods[n]["id"], key)
        except (RunPodError, ValueError):
            return pods[n]

    if ask:
        with ThreadPoolExecutor(max_workers=min(8, len(ask))) as pool:
            for n, pod in zip(ask, pool.map(details, ask)):
                pods[n] = pod
    return pods


def get_pod(pod_id: str, key: str | None = None, session: requests.Session | None = None) -> dict:
    s = session or _session(key)
    try:
        r = s.get(f"{API_BASE}/pods/{pod_id}", timeout=HTTP_TIMEOUT)
    except requests.RequestException as e:
        raise Unavailable(f"Lost contact while checking {pod_id} ({type(e).__name__}).") from e
    if r.status_code in (401, 403):
        raise Fatal(f"RunPod rejected the API key ({r.status_code}).")
    if r.status_code == 404:
        # One missing pod says nothing about the others — skip, don't abort.
        raise Unavailable(f"pod {pod_id} no longer exists on this account")
    if not r.ok:
        raise Unavailable(f"Couldn't read pod {pod_id}: {r.status_code} {_detail(r)}")
    return r.json()


# ---------------------------------------------------------------------- #
# ComfyUI's own password
# ---------------------------------------------------------------------- #
#
# RunPod's newer ComfyUI images (seen on 4.2.1, 2026-12-25) refuse everything
# with 401 unless the pod's COMFYUI_PASSWORD comes along. The pod's record has
# that password, so the RunPod key is all the app needs. It is kept in memory
# only: never in the settings, a log line or an error message.

COMFY_PASSWORD_ENV = "COMFYUI_PASSWORD"
PASSWORD_HELP = ("ComfyUI on this pod asks for a password, and the app couldn't get a working one from RunPod. "
                 f"In the RunPod console, look at the pod's {COMFY_PASSWORD_ENV} environment variable: it has to "
                 "be plain text, not a RunPod secret, and the pod has to be restarted after changing it.")

_passwords: dict[str, str] = {}         # pod id -> what its ComfyUI accepts
_password_lock = threading.Lock()


def _look_up_password(pod_id: str, refused: str) -> str:
    """The pod's password, or "" if there is none besides the ``refused`` one."""
    with _password_lock:
        known = _passwords.get(pod_id, "")
        if known and known != refused:
            return known                # another thread has just looked it up
        try:
            env = get_pod(pod_id).get("env")
        except (RunPodError, ValueError):
            return ""
        found = str((env if isinstance(env, dict) else {}).get(COMFY_PASSWORD_ENV) or "")
        if not found or found == refused or "{{" in found:      # {{ RUNPOD_SECRET_x }}: the value isn't shown
            return ""
        _passwords[pod_id] = found
        return found


def _password_header(password: str) -> dict[str, str]:
    # Basic rather than Bearer: base64 is a valid header whatever the password contains.
    return {"Authorization": "Basic " + base64.b64encode(f"comfyui:{password}".encode()).decode()} if password else {}


def comfy_headers(url: str) -> dict[str, str]:
    """What to send along to the ComfyUI at ``url``: its pod's password if one
    is known to be needed, else nothing."""
    return _password_header(_passwords.get(pod_id_from_url(url), ""))


def comfy_request(method: str, url: str, **kw) -> requests.Response:
    """``requests.request`` for a ComfyUI. If its pod asks for a password, that
    is looked up on RunPod and the request is sent once more."""
    pod_id = pod_id_from_url(url)
    used = _passwords.get(pod_id, "")
    r = requests.request(method, url, headers=_password_header(used), **kw)
    if r.status_code != 401 or not pod_id:
        return r
    password = _look_up_password(pod_id, refused=used)
    if not password:
        return r
    r.close()
    for part in (kw.get("files") or {}).values():
        if hasattr(part[1], "seek"):
            part[1].seek(0)             # the refused request has read it to the end
    return requests.request(method, url, headers=_password_header(password), **kw)


def gpu_availability(key: str | None = None, cloud: str = "SECURE") -> dict:
    """Datacenter-wide GPU stock, keyed by GPU id.

    Only good for *ordering* candidates. A resume is pinned to one specific
    physical machine, so a datacenter can report HIGH while the one host this
    pod lives on has its GPU rented out. Never treat this as a reservation, and
    never let it fail the chain — an empty dict just means "no opinion".
    """
    try:
        s = _session(key)
        r = s.get(
            f"{API_BASE}/catalog/gpus",
            params={"include": "AVAILABILITY", "product": "POD", "count": 1, "cloud": cloud},
            timeout=HTTP_TIMEOUT,
        )
        if not r.ok:
            return {}
        out = {}
        for g in r.json().get("gpus", []):
            out[g.get("id", "")] = {
                "overall": g.get("availability"),
                "dc": {d.get("id"): d.get("availability") for d in g.get("dataCenters", [])},
            }
        return out
    except (requests.RequestException, ValueError, RunPodError):
        return {}


# ---------------------------------------------------------------------- #
# Health
# ---------------------------------------------------------------------- #

def gpu_state(pod: dict) -> str:
    """What the pod record says about its GPU, as one of four words.

    "ok"       RUNNING and the runtime block lists an attached GPU.
    "pending"  RUNNING, but the runtime block hasn't been reported yet — normal
               for the first seconds after a start; wait, don't judge.
    "none"     RUNNING with no GPU: the zero-GPU trap.
    "off"      not RUNNING at all.

    RUNNING is not enough on its own. When a pod is stopped it releases its GPU
    but stays tied to its original machine. If someone else rented that GPU in
    the meantime, RunPod starts the pod anyway *with no GPU at all* as a
    data-recovery mode: HTTP 200, status RUNNING, proxy URL up, ComfyUI
    answering — and billing the whole time, while every generation crawls
    along on CPU. https://docs.runpod.io/pods/troubleshooting/zero-gpus
    """
    if (pod.get("status") or "") != "RUNNING":
        return "off"
    if ((pod.get("gpu") or {}).get("count") or 0) < 1:
        return "none"
    runtime = pod.get("runtime")
    if not runtime:
        return "pending"
    # Only enforce this when the field is actually present, so a schema change
    # can't make every healthy pod look broken.
    if "gpus" in runtime and not runtime["gpus"]:
        return "none"
    return "ok"


def is_healthy(pod: dict) -> bool:
    """RUNNING with a GPU actually reported attached — see gpu_state()."""
    return gpu_state(pod) == "ok"


# ---------------------------------------------------------------------- #
# Spend
# ---------------------------------------------------------------------- #
#
# RunPod gives uptime in seconds and cost in USD/hour, so live spend is just
# the product. Two things this number is NOT:
#
#   * the whole bill — `cost` is compute only. Volume disks bill separately,
#     and a *stopped* pod's volume bills at double the running rate, so the
#     account total keeps moving even when nothing is running.
#   * a hard ceiling — the app can only stop a pod while the app is alive. A
#     crash or a reboot leaves the pod running past any limit set here. Treat
#     the limit as a safety net, and say so in the UI rather than implying a
#     guarantee.
#
# Uptime resets each time a pod starts, which is exactly the "per pod run"
# basis the limit is measured against: closing and reopening the app does not
# reset it, but genuinely stopping and restarting the pod does.

WARN_FRACTION = 0.8


def uptime_seconds(pod: dict) -> int:
    return int((pod.get("runtime") or {}).get("uptime") or 0)


def hourly_cost(pod: dict) -> float:
    """USD/hour while it runs. A stopped pod may report its rate or 0."""
    try:
        return float(pod.get("cost") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def spend_so_far(pod: dict) -> float:
    """USD spent on compute since this pod last started."""
    return uptime_seconds(pod) / 3600.0 * hourly_cost(pod)


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    if h:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def spend_summary(pod: dict) -> str:
    """One short line for the header: '2h 15m  |  $4.72'.

    ASCII only — this string reaches the CLI as well as the GUI, and a Windows
    console on cp1252 turns anything fancier into mojibake.
    """
    if not is_healthy(pod):
        return ""
    return f"{format_duration(uptime_seconds(pod))}  |  ${spend_so_far(pod):.2f}"


def limit_state(pod: dict, limit: float, warn_fraction: float = WARN_FRACTION) -> str:
    """'off' | 'ok' | 'warn' | 'over' for a session spend limit in USD."""
    if not limit or limit <= 0:
        return "off"
    spent = spend_so_far(pod)
    if spent >= limit:
        return "over"
    if spent >= limit * warn_fraction:
        return "warn"
    return "ok"


def projected_runtime(pod: dict, limit: float) -> int:
    """Seconds of GPU time left before the limit is hit, for 'about 40m left'."""
    rate = hourly_cost(pod)
    if not limit or limit <= 0 or rate <= 0:
        return 0
    return max(0, int((limit - spend_so_far(pod)) / rate * 3600))


def gpu_id(pod: dict) -> str:
    """The GPU model this pod is built around, e.g. 'NVIDIA A100-SXM4-80GB'.

    This is the pod's *spec*, present whether it is running or stopped —
    unlike runtime.gpus, which is empty until it boots. Ordering has to work
    on a list of stopped pods, so it keys off this.
    """
    return ((pod.get("gpu") or {}).get("id") or "").strip()


def gpu_types(pods: list[dict]) -> list[tuple[str, int]]:
    """Distinct GPU models on the account, in account order, with pod counts.

    Feeds the GPU priority list in Settings, which ranks card models rather
    than individual pods.
    """
    counts: dict[str, int] = {}
    for pod in pods:
        gid = gpu_id(pod)
        if gid:
            counts[gid] = counts.get(gid, 0) + 1
    return list(counts.items())


def resolve_order(all_pods: list[dict],
                  pod_order: list[str] | None = None,
                  gpu_order: list[str] | None = None,
                  log: Callable[[str], None] | None = None) -> list[str]:
    """Turn the two saved preferences into the actual list of pod ids to try.

    The saved pod order IS the order, exactly as arranged by hand: any pod can
    sit anywhere, whatever card it has. Card model is never forced as a group
    and a running pod is not pulled to the top of the list. (A pod that is
    already running is still reused before anything gets started; that
    happens in wake_first_available and does not change this list.)

    GPU priority only places pods the saved order has never seen (a new or
    rebuilt pod). Each one goes right after the last listed pod with the same
    card, or, if none has that card, before the first pod whose card ranks
    lower. With no saved pod order at all this gives a list sorted by card.

    Neither list is a whitelist: every pod on the account is always tried, so
    a preference never hides any hardware.
    """
    log = log or (lambda _m: None)
    gpu_rank = {g: i for i, g in enumerate(gpu_order or [])}
    gpu_last = len(gpu_rank)

    candidates = [p for p in all_pods if p.get("id")]
    by_id = {p["id"]: p for p in candidates}
    order = [pid for pid in dict.fromkeys(pod_order or []) if pid in by_id]
    listed = set(order)

    def rank(pid: str) -> int:
        return gpu_rank.get(gpu_id(by_id[pid]), gpu_last)

    unseen = [p["id"] for p in candidates if p["id"] not in listed]
    unseen.sort(key=rank)                      # stable: account order breaks ties
    for pid in unseen:
        card = gpu_id(by_id[pid])
        same = [i for i, other in enumerate(order) if gpu_id(by_id[other]) == card]
        if same:
            at = same[-1] + 1
        else:
            at = next((i for i, other in enumerate(order) if rank(other) > rank(pid)),
                      len(order))
        order.insert(at, pid)

    if gpu_rank:
        unranked = {gpu_id(p) for p in candidates if gpu_id(p) not in gpu_rank}
        for gid in sorted(g for g in unranked if g):
            log(f"{gid} is not in your GPU priority list — new pods on it go last")
    if listed and unseen:
        log(f"{len(unseen)} pod(s) not in your saved order — placed next to "
            f"pods with the same card")
    return order


def sort_by_gpu(pod_ids: list[str], all_pods: list[dict],
                gpu_order: list[str] | None = None) -> list[str]:
    """Re-sort a pod order by card, best card first, keeping the hand order
    within each card. Used only when the GPU priority list itself is changed:
    that is an explicit 'sort my pods by card' request."""
    gpu_rank = {g: i for i, g in enumerate(gpu_order or [])}
    by_id = {p.get("id"): p for p in all_pods if p.get("id")}
    return sorted(pod_ids, key=lambda pid: gpu_rank.get(
        gpu_id(by_id[pid]) if pid in by_id else "", len(gpu_rank)))


def describe(pod: dict) -> str:
    """One line for logs and the pod-ordering list."""
    gpu = pod.get("gpu") or {}
    bits = [pod.get("name") or pod.get("id", "?")]
    if gpu.get("id"):
        bits.append(f"{gpu['id']} x{gpu.get('count', 1)}")
    if pod.get("dataCenterId"):
        bits.append(pod["dataCenterId"])
    bits.append(pod.get("status", "?"))
    return "  |  ".join(bits)


# ---------------------------------------------------------------------- #
# Writes
# ---------------------------------------------------------------------- #

def _action(pod_id: str, action: str, session: requests.Session) -> requests.Response:
    return session.post(
        f"{API_BASE}/pods/{pod_id}/action",
        json={"action": action},
        timeout=ACTION_TIMEOUT,
    )


def stop_pod(pod_id: str, key: str | None = None, session: requests.Session | None = None) -> bool:
    """Best-effort. Used both for the Stop button and for backing out of a pod
    that came up wrong, where failing loudly would only obscure the real error."""
    try:
        s = session or _session(key)
        r = _action(pod_id, "stop", s)
        return r.ok
    except (requests.RequestException, RunPodError):
        return False


def start_pod(pod_id: str, key: str | None = None, session: requests.Session | None = None) -> dict:
    """Ask RunPod to resume a stopped pod.

    Returns the updated pod object. Raises Unavailable to move on to the next
    candidate, Fatal to abandon the chain entirely. Note this returns as soon as
    the transition is *accepted* — the pod is not up yet; that's wait_running().
    """
    s = session or _session(key)
    try:
        r = _action(pod_id, "start", s)
    except requests.RequestException as e:
        raise Unavailable(f"Connection dropped starting {pod_id} ({type(e).__name__}).") from e

    # Only two things justify abandoning the whole chain: a key the account
    # won't accept, and a rate limit that will reject the next pod just as fast.
    if r.status_code in (401, 403):
        raise Fatal(f"RunPod rejected the API key ({r.status_code}). A Read-Only key "
                    f"can't start pods. {_detail(r)}")
    if r.status_code == 429:
        raise Fatal(f"Rate limited by RunPod. Retry after {r.headers.get('Retry-After', '?')}s.")

    # Everything else is about THIS pod, so move on to the next candidate.
    if r.status_code == 404:
        raise NotStarted("no longer exists on this account")

    if r.status_code == 400:
        # This request carries no variable parameters — just {"action":"start"}
        # against a pod id that came from RunPod's own listing — so a 400 can't
        # mean "you sent something malformed". In practice it is capacity.
        # The marker list only buys a tidier message, never the decision.
        detail = _detail(r)
        raise NotStarted(detail if detail else "no capacity on that machine right now")

    if r.status_code == 422:
        raise NotStarted(f"rejected by RunPod: {_detail(r)}")

    if r.status_code == 409:
        # The action wasn't legal for the current state — nearly always because
        # the pod is already running or mid-start from an earlier attempt.
        pod = get_pod(pod_id, session=s)
        if gpu_state(pod) == "none":
            raise Unavailable("already running with no GPU")
        return pod   # "pending" is wait_running's job, not a verdict

    if r.status_code >= 500:
        # A 5xx can come back *after* the pod actually started, so ask before
        # writing it off.
        pod = get_pod(pod_id, session=s)
        if pod.get("status") in ACTIVE_STATES:
            return pod
        raise Unavailable(f"RunPod server error ({r.status_code}).")

    if not r.ok:
        raise Unavailable(f"Unexpected {r.status_code}: {_detail(r)}")

    try:
        return r.json()
    except ValueError:
        return get_pod(pod_id, session=s)


# ---------------------------------------------------------------------- #
# Readiness — two gates
# ---------------------------------------------------------------------- #

def wait_running(pod_id: str, session: requests.Session,
                 timeout: int = RUNNING_TIMEOUT,
                 log: Callable[[str], None] | None = None,
                 should_cancel: Callable[[], bool] | None = None,
                 interval: float | None = None) -> dict:
    """Gate 1: the control plane says RUNNING *and* a GPU is actually attached.
    Raises if that doesn't happen; stopping the pod again is bring_up's job."""
    interval = interval or RUNNING_INTERVAL
    lost = 0
    log = log or (lambda _m: None)
    started = time.time()
    deadline = started + timeout
    last = ""
    running_since: float | None = None
    while time.time() < deadline:
        if should_cancel and should_cancel():
            raise Unavailable("cancelled")
        try:
            pod = get_pod(pod_id, session=session)
        except Unavailable:
            lost += 1                    # one lost answer says nothing about the pod
            if lost >= LOST_CHECKS:
                raise
            time.sleep(interval)
            continue
        lost = 0
        status = pod.get("status", "?")
        if status != last:
            log(f"  {pod_id}: {status}")
            last = status
        if status == "RUNNING":
            state = gpu_state(pod)
            if state == "ok":
                return pod
            if state == "pending":
                # The status flipped before the container reported in, so the
                # GPU list simply isn't there yet. Give it RUNTIME_GRACE from
                # the first RUNNING reading — stopping now would throw away a
                # pod that is coming up fine.
                if running_since is None:
                    running_since = time.time()
                    deadline = max(deadline, running_since + RUNTIME_GRACE + interval)
                    log(f"  {pod_id}: RUNNING, waiting for it to report its GPU...")
                if time.time() - running_since < RUNTIME_GRACE:
                    time.sleep(interval)
                    continue
                raise Unavailable(f"RUNNING but never reported a GPU within {RUNTIME_GRACE}s")
            raise Unavailable("started with no GPU attached — that machine's card is taken")
        # A pod that has just been told to start still reads EXITED for a few
        # seconds: the accepted action hasn't moved it yet. Believing that first
        # reading abandons a pod that is in fact coming up perfectly well — and
        # since RunPod carries on booting it, it turns up "available" moments
        # later, which is exactly the false negative this guard exists to stop.
        if status == "EXITED" and time.time() - started < EXITED_GRACE:
            time.sleep(interval)
            continue
        if status in DEAD_STATES:
            raise Unavailable(f"fell back to {status}")
        time.sleep(interval)

    raise Unavailable(f"still not running after {timeout}s")


def wait_comfy(pod_id: str, timeout: int = COMFY_TIMEOUT,
               log: Callable[[str], None] | None = None,
               should_cancel: Callable[[], bool] | None = None) -> str:
    """Gate 2: ComfyUI is answering on the proxy. Returns the base URL.

    While the service is still coming up the proxy returns 404 (route not known
    yet), 502 (routed, nothing listening) or 524 (Cloudflare's 100s ceiling).
    None of them are worth telling apart — they all mean "not yet".
    """
    log = log or (lambda _m: None)
    url = proxy_url(pod_id)
    deadline = time.time() + timeout
    announced = refused = False
    while time.time() < deadline:
        if should_cancel and should_cancel():
            raise Unavailable("cancelled")
        try:
            r = comfy_request("GET", f"{url}/system_stats", timeout=15)
            refused = r.status_code == 401
            if r.status_code == 200:
                r.json()
                return url
        except (requests.RequestException, ValueError):
            pass
        if not announced:
            log("  waiting for ComfyUI to finish loading...")
            announced = True
        time.sleep(COMFY_INTERVAL)
    raise Unavailable(PASSWORD_HELP if refused else f"ComfyUI never answered within {timeout}s")


# ---------------------------------------------------------------------- #
# The chain
# ---------------------------------------------------------------------- #

def stop_for_sure(pod_id: str, session: requests.Session) -> bool:
    """Stop a pod whose start was accepted, or may have been. RunPod can refuse
    while the pod is still on its way up, so one try isn't enough."""
    for attempt in range(4):
        if attempt:
            time.sleep(STOP_RETRY)
        if stop_pod(pod_id, session=session):
            return True
        try:
            if get_pod(pod_id, session=session).get("status") in DEAD_STATES:
                return True
        except (RunPodError, requests.RequestException, ValueError):
            pass
    return False


def bring_up(pod_id: str, session: requests.Session,
             log: Callable[[str], None] | None = None,
             should_cancel: Callable[[], bool] | None = None,
             interval: float | None = None) -> str:
    """Start one pod and wait until its ComfyUI answers. Returns the URL.
    Whatever goes wrong after the start (a cancel and a lost connection
    included), the pod is stopped again, so it can't go on billing unnoticed."""
    log = log or (lambda _m: None)
    accepted = False
    try:
        start_pod(pod_id, session=session)
        accepted = True
        wait_running(pod_id, session, log=log, should_cancel=should_cancel, interval=interval)
        return wait_comfy(pod_id, log=log, should_cancel=should_cancel)
    except Exception as e:  # noqa: BLE001
        if not accepted and isinstance(e, (NotStarted, Fatal)):
            raise
        log(f"  {pod_id}: {e}. Stopping it")
        if not stop_for_sure(pod_id, session):
            log(f"  {pod_id} COULD NOT BE STOPPED. Stop it in the RunPod console, it is billing")
            raise StillRunning(f"{e}; it could NOT be stopped") from e
        if isinstance(e, RunPodError):
            raise
        raise Unavailable(f"{type(e).__name__}: {e}") from e


def wake_pods(pod_ids: list[str], want: int,
              on_ready: Callable[[str, str, dict], None],
              key: str | None = None,
              log: Callable[[str], None] | None = None,
              should_cancel: Callable[[], bool] | None = None,
              misses_out: list[str] | None = None,
              gpu_order: list[str] | None = None,
              skip: set[str] | None = None,
              in_flight: set[str] | None = None,
              stuck_out: dict[str, str] | None = None) -> int:
    """Bring up as many as ``want`` stopped pods, several at a time, in
    priority order. ``on_ready(pod_id, url, record)`` is called (from a worker
    thread) as each one comes up, so work can start before the rest are ready.
    Returns how many did; fewer than asked for is a normal outcome.

    A pod that is already up is never taken: this app didn't start it, so
    something else may be using it. Those are only used when picked by hand.

    ``in_flight`` holds the ids being started right now, for a caller that has
    to clean up in a hurry; ``stuck_out`` gets {id: name} of the ones that came
    up wrong and would not stop. Raises Fatal only if nothing came up.
    """
    log = log or (lambda _m: None)
    cancelled = should_cancel or (lambda: False)
    misses = misses_out if misses_out is not None else []
    in_flight = in_flight if in_flight is not None else set()
    skip = skip or set()

    all_pods = list_pods(key)
    pods = {p.get("id"): p for p in all_pods}
    avail = gpu_availability(key)

    names = [p.get("name") for p in all_pods]

    def name(pid: str) -> str:
        n = pods[pid].get("name") or pid
        return f"{n} ({pid[:4]})" if names.count(n) > 1 else n      # two pods can share a name

    candidates = []
    for pid in resolve_order(all_pods, pod_ids, gpu_order, log=log):
        pod = pods[pid]
        if pid in skip:
            continue
        if pod.get("status") in ACTIVE_STATES:
            log(f"{name(pid)} is already running and wasn't picked, so it is left alone")
            misses.append(f"{name(pid)}: {LEFT_ALONE}")
            continue
        info = avail.get(gpu_id(pod), {})           # advisory: only an explicit NONE counts
        if info.get("dc", {}).get(pod.get("dataCenterId")) == "NONE" or info.get("overall") == "NONE":
            log(f"skipping {describe(pod)} — datacenter reports none free")
            misses.append(f"{name(pid)}: datacenter reports none free")
            continue
        candidates.append(pid)

    lock = threading.Lock()
    waiting = iter(candidates)
    ready: list[str] = []
    fatal: list[Fatal] = []
    told: list[bool] = []

    def next_candidate() -> str | None:
        with lock:
            if cancelled() or fatal:
                return None
            pid = next(waiting, None)
            if pid is not None:
                in_flight.add(pid)
            elif in_flight and not told:
                # Said now, not after the wait: asking takes seconds, booting minutes.
                told.append(True)
                log(f"every pod has been asked: {len(misses)} not available, waiting for {len(in_flight)} to start up")
            return pid

    n_places = min(max(want, 0), len(candidates))
    interval = max(RUNNING_INTERVAL, n_places * 60 / CHECKS_PER_MINUTE)

    def fill_one_place():
        """Works down the shared list until ONE pod is up, so the number of
        these running is the most pods that can ever be started."""
        session = _session(key)
        while (pid := next_candidate()) is not None:
            def say(msg: str, pid=pid):
                log(msg.replace(pid, name(pid)))
            try:
                log(f"trying {describe(pods[pid])}")
                url = bring_up(pid, session, log=say, should_cancel=cancelled, interval=interval)
            except Unavailable as e:
                if isinstance(e, StillRunning) and stuck_out is not None:
                    stuck_out[pid] = name(pid)
                log(f"{name(pid)} unavailable: {e}")
                misses.append(f"{name(pid)}: {e}")
            except Fatal as e:              # key or rate limit: try no more, let the others finish
                fatal.append(e)
                misses.append(f"{name(pid)}: {e}")
            else:
                ready.append(pid)
                on_ready(pid, url, pods[pid])
                return
            finally:
                in_flight.discard(pid)

    places = [threading.Thread(target=fill_one_place, daemon=True) for _ in range(n_places)]
    for t in places:
        t.start()
    for t in places:
        t.join()

    if fatal and not ready:
        raise fatal[0]
    if len(ready) < want and not cancelled():
        log(f"{len(ready)} of {want} pods came up" if ready else "no pod could be started")
    return len(ready)


def wake_first_available(pod_ids: list[str],
                         key: str | None = None,
                         log: Callable[[str], None] | None = None,
                         should_cancel: Callable[[], bool] | None = None,
                         use_availability: bool = True,
                         misses_out: list[str] | None = None,
                         gpu_order: list[str] | None = None,
                         skip: set[str] | None = None) -> tuple[str, str] | None:
    """Walk the account's pods in priority order and bring up the first that works.

    Returns (pod_id, comfy_url), or None when every candidate was unavailable —
    which is a normal outcome, not an error. A resume is pinned to one physical
    machine, so a list of five stopped pods is five specific machines rather
    than five draws from the pool; all five being busy is entirely possible.

    Raises Fatal for key/account problems, where trying the rest is pointless.
    """
    log = log or (lambda _m: None)
    session = _session(key)

    all_pods = live_pods(key)
    pods = {p.get("id"): p for p in all_pods}

    # The saved pod order is followed exactly; GPU priority only places pods
    # that order has never seen. Both lists are preferences rather than
    # whitelists — every pod on the account still gets tried.
    pod_ids = resolve_order(all_pods, pod_ids, gpu_order, log=log)
    if skip:
        # In use by something else (the launch chooser said so): neither
        # reused nor restarted, whatever state they are in.
        for pod_id in [p for p in pod_ids if p in skip]:
            log(f"{describe(pods[pod_id]) if pod_id in pods else pod_id}: in use elsewhere, skipping")
        pod_ids = [p for p in pod_ids if p not in skip]

    # Already running and healthy? Use it. Only ever one pod at a time.
    for pod_id in pod_ids:
        pod = pods.get(pod_id)
        if pod and is_healthy(pod):
            log(f"{describe(pod)} is already running")
            return pod_id, wait_comfy(pod_id, log=log, should_cancel=should_cancel)

    avail = gpu_availability(key) if use_availability else {}
    misses: list[str] = misses_out if misses_out is not None else []
    total = len(pod_ids)

    for n, pod_id in enumerate(pod_ids, 1):
        if should_cancel and should_cancel():
            return None

        pod = pods.get(pod_id)
        if pod is None:
            misses.append(f"{pod_id}: not on this account")
            continue

        # Advisory only, and only ever used to skip — never to bless. A resume
        # reclaims one specific machine rather than drawing from the pool, so
        # an empty datacenter does NOT imply this pod can't start: only an
        # explicit NONE is worth skipping, and even that is a guess.
        info = avail.get((pod.get("gpu") or {}).get("id"), {})
        dc_state = info.get("dc", {}).get(pod.get("dataCenterId"))
        if dc_state == "NONE" or info.get("overall") == "NONE":
            log(f"[{n}/{total}] skipping {describe(pod)} — datacenter reports none free")
            misses.append(f"{pod_id}: datacenter reports none free")
            continue

        log(f"[{n}/{total}] trying {describe(pod)}")
        try:
            url = bring_up(pod_id, session, log=log, should_cancel=should_cancel)
            log(f"{pod_id} is up at {url}")
            return pod_id, url
        except Unavailable as e:
            log(f"[{n}/{total}] {pod_id} unavailable: {e}")
            misses.append(f"{pod_id}: {e}")
            if n < total:
                time.sleep(CANDIDATE_DELAY)
        # Fatal deliberately not caught — it aborts the whole chain, and after
        # the reclassification in start_pod only auth and rate limits do that.

    log("no pod could be started:")
    for m in misses:
        log(f"  {m}")
    return None


# ---------------------------------------------------------------------- #
# Terminal harness — check pod behaviour without launching the app
# ---------------------------------------------------------------------- #

def _main(argv: list[str]) -> int:
    usage = (
        "usage:\n"
        "  python runpod_api.py test                 check RunPod is up and the key works\n"
        "  python runpod_api.py balance              account balance and current spend rate\n"
        "  python runpod_api.py list                 show every pod on the account\n"
        "  python runpod_api.py status <pod-id>      one pod, with its health verdict\n"
        "  python runpod_api.py start <pod-id>       resume one pod and wait for ComfyUI\n"
        "  python runpod_api.py stop <pod-id>        stop one pod\n"
        "  python runpod_api.py wake <id> [id ...]   walk the list, first available wins\n"
        "  python runpod_api.py order                the chain order the saved config resolves to\n"
    )
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage)
        return 0
    if not have_key():
        print(f"No API key — checked ${API_KEY_ENV} and {app_dir() / KEY_FILE_NAME}")
        return 2

    cmd, args = argv[0], argv[1:]
    try:
        if cmd == "test":
            ok, msg = test_connection()
            print(("OK    " if ok else "FAIL  ") + msg)
            return 0 if ok else 1
        if cmd == "balance":
            info = account_balance()
            print(balance_summary(info))
            if info["spend_limit"]:
                print(f"console spend limit: ${info['spend_limit']:.2f}")
        elif cmd == "list":
            for p in live_pods():
                flag = "healthy" if is_healthy(p) else ""
                print(f"{p.get('id','?'):16} {describe(p)}  {flag}")
        elif cmd == "status" and args:
            pod = get_pod(args[0])
            print(describe(pod))
            print(f"healthy: {is_healthy(pod)}")
            print(f"proxy:   {proxy_url(args[0])}")
            if is_healthy(pod):
                print(f"uptime:  {format_duration(uptime_seconds(pod))}")
                print(f"rate:    ${hourly_cost(pod):.2f}/hr")
                print(f"spent:   ${spend_so_far(pod):.2f} (compute only)")
                if len(args) > 1:
                    limit = float(args[1])
                    left = projected_runtime(pod, limit)
                    print(f"limit:   ${limit:.2f} -> {limit_state(pod, limit)}, "
                          f"{format_duration(left)} of GPU time left")
        elif cmd == "start" and args:
            print(bring_up(args[0], _session(), log=print))
        elif cmd == "stop" and args:
            print("stopped" if stop_pod(args[0]) else "stop failed")
        elif cmd == "wake" and args:
            got = wake_first_available(args, log=print)
            print(f"\n=> {got[0]} at {got[1]}" if got else "\n=> none available")
        elif cmd == "order":
            # What the GUI's pod list shows, without opening the GUI.
            import json
            cfg_path = app_dir() / "video_creator_config.json"
            cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
            gpu_order = cfg.get("runpod_gpu_order") or []
            print("GPU priority: " + (" > ".join(gpu_order) if gpu_order
                                      else "(none set — card model is not considered)"))
            pods = list_pods()
            by_id = {x["id"]: x for x in pods if x.get("id")}
            ids = resolve_order(pods, cfg.get("runpod_pod_order") or [], gpu_order,
                                log=lambda m: print(f"  note: {m}"))
            for n, pid in enumerate(ids, 1):
                print(f"[{n}/{len(ids)}] {describe(by_id[pid])}")
        else:
            print(usage)
            return 1
    except RunPodError as e:
        print(f"{type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
