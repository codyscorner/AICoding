"""The servers runs are handed to, and what is known about each. No Qt here, so
all of it can be tested without a window."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import runpod_api


@dataclass(frozen=True)
class Server:
    """Somewhere a run can go: a pod, or the one URL from Settings."""
    id: str
    url: str
    name: str


class RunProgress:
    """How far one run has got. Both the pod's row and the tab's progress bar
    are drawn from this, so a bar can switch to another run at any time."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self.started = clock()
        self.label = "Starting…"
        self.plan(0, 0)

    def plan(self, total_steps: int, phases: int):
        self._steps = max(0, total_steps)
        self._phases = max(0, phases)
        self._phases_seen = 0
        self._phase = ""
        self._offset = self._last = self._last_max = 0
        self._done = 0.0                 # in units: one sampler step or one post-sampling node

    def _in_post_phase(self) -> bool:
        """True once a post-sampling node is running and the sampler has no
        steps left: anything ComfyUI reports now belongs to that node."""
        return bool(self._phases_seen) and (not self._steps or self._offset + self._last >= self._steps)

    def _advance(self, units: float):
        """Forward only. Post-sampling nodes emit step counts of their own
        (frames, tiles) and those must never rewind the bar."""
        self._done = max(self._done, units)

    def step(self, value: int, vmax: int):
        if self._in_post_phase():
            # VAE decode / video save report their own value/max: show them
            # inside the current phase rather than restarting the step count.
            self._advance(self._steps + self._phases_seen - 1 + (min(value / vmax, 1.0) if vmax > 0 else 0.0))
            self.label = f"{self._phase} {value}/{vmax}"
            return
        if value < self._last:
            self._offset += self._last_max
        self._last, self._last_max = value, vmax
        count = self._offset + value
        if self._steps:
            count = min(count, self._steps)
        self._advance(count)
        self.label = f"Step {count}/{self._steps or vmax}"

    def phase(self, label: str):
        self._phases_seen += 1
        self._phase = label
        self._advance(self._steps + self._phases_seen - 1)
        self.label = label

    @property
    def fraction(self) -> float | None:
        """0..1, or None when there is nothing to measure yet. Never quite 1:
        that belongs to a finished run, with its file on this PC."""
        units = self._steps + self._phases
        return min(self._done / units, 0.99) if units else None

    def elapsed(self) -> str:
        m, s = divmod(int(self._clock() - self.started), 60)
        return f"{m:02d}m {s:02d}s"

    def text(self) -> str:
        return f"{self.label} · {self.elapsed()}"


@dataclass(eq=False)
class PodSlot:
    """A pod this session is connected to."""
    id: str
    url: str
    name: str
    owned: bool                         # this app started it, so limits may stop it
    use: bool = True                    # its checkbox: does it take runs?
    record: dict = field(default_factory=dict)      # what RunPod last said about it
    base_spend: float | None = 0.0      # already spent when it joined; None = not known yet
    joined_at: float = field(default_factory=time.time)
    run: tuple[str, RunProgress] | None = None      # (what it is rendering, how far)
    gpu_ok: bool = True                 # False until a pod picked while booting reports its GPU
    down: bool = False                  # up according to RunPod, but its ComfyUI doesn't answer
    limit_hit: bool = False
    stop_after: bool = False            # asked to stop once the current video is done
    stopping: bool = False
    gone: bool = False                  # RunPod says it isn't running any more
    warned: bool = False
    idle_deadline: float = 0.0          # epoch seconds the idle stop fires; 0 = not counting

    @property
    def takes_runs(self) -> bool:
        return self.use and self.gpu_ok and not (self.limit_hit or self.stop_after or self.stopping or self.gone)

    @property
    def card(self) -> str:
        return card_name(self.record)

    @property
    def spend(self) -> float:
        return runpod_api.spend_so_far(self.record)

    @property
    def session_spend(self) -> float:
        return 0.0 if self.base_spend is None else max(0.0, self.spend - self.base_spend)


def card_name(pod: dict) -> str:
    return (runpod_api.gpu_id(pod) or "?").replace("NVIDIA ", "").replace(" Server Edition", "")


def pod_state(slot: PodSlot) -> tuple[str, str]:
    """(theme colour of the dot, words) for the pod's row."""
    if slot.stopping:
        return "warning", "Stopping…"
    if slot.gone:
        return "error", "No longer running"
    if slot.run is not None:
        if slot.stop_after:
            return "warning", "Rendering, then stops"
        if slot.limit_hit and slot.use:
            return "warning", "Rendering, limit reached"
        return ("success", "Rendering") if slot.use else ("warning", "Last video, then free")
    if slot.limit_hit and slot.use:
        return "error", "Spend limit reached"
    if not slot.use:
        return "fg_dim", "Not used"
    if not slot.gpu_ok:
        return "warning", "Waiting for its GPU"
    if slot.down:
        return "warning", "Waiting for ComfyUI"
    if slot.idle_deadline:
        return "success", "Idle, stops " + time.strftime("%H:%M", time.localtime(slot.idle_deadline))
    return "success", "Ready"


# ---------------------------------------------------------------------- #
# Session file: the pods this app started, so a crash can be cleaned up next
# launch, and so nothing ever stops a pod that someone started elsewhere.
# ---------------------------------------------------------------------- #

def read_session(path: Path) -> dict[str, bool]:
    """{pod id: left running on purpose}"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if "pods" in data:
            return {str(k): bool(v) for k, v in data["pods"].items()}
        one = (data.get("pod_id") or "").strip()        # Video Creator's one-pod format
        return {one: bool(data.get("left_running"))} if one else {}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def write_session(path: Path, pods: dict[str, bool]) -> None:
    try:
        if pods:
            path.write_text(json.dumps({"pods": pods}), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass
