"""Qt wrappers around runpod_api.

Waking a pod takes anywhere from fifteen seconds to five minutes, so none of it
can happen on the UI thread. All the logic lives in runpod_api; these classes
only move it off the GUI thread and turn its log callback into signals.
"""

from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

import runpod_api


class PodStartWorker(QThread):
    """Brings up to `want` pods up, several at a time, in priority order."""

    log = pyqtSignal(str)                    # one progress line
    ready = pyqtSignal(str, str, dict)       # pod id, comfy url, pod record
    ended = pyqtSignal(int, str)             # how many came up; why the others didn't
    failed = pyqtSignal(str)                 # key/account problem and nothing came up

    def __init__(self, pod_ids: list[str], want: int, gpu_order: list[str] | None = None,
                 skip: set[str] | None = None):
        super().__init__()
        self._pod_ids = list(pod_ids)
        self._want = want
        self._gpu_order = list(gpu_order or [])
        self._skip = set(skip or ())
        self.cancelled = False
        self.in_flight: set[str] = set()     # being started right now
        self.came_up: list[str] = []         # started, whether or not the window heard yet
        self.stuck: dict[str, str] = {}      # id -> name: came up wrong and could not be stopped

    def cancel(self):
        """Cooperative — the chain checks between polls, so a cancel lands
        within a few seconds and stops any pod it had half-started. Pods that
        are already up stay up."""
        self.cancelled = True

    def _on_ready(self, pod_id: str, url: str, record: dict):
        self.came_up.append(pod_id)
        self.ready.emit(pod_id, url, record)

    def run(self):
        misses: list[str] = []
        try:
            n = runpod_api.wake_pods(
                self._pod_ids, self._want, self._on_ready,
                log=self.log.emit, should_cancel=lambda: self.cancelled, misses_out=misses,
                gpu_order=self._gpu_order, skip=self._skip, in_flight=self.in_flight,
                stuck_out=self.stuck)
        except runpod_api.RunPodError as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.ended.emit(n, "\n".join(misses))


class PodStopWorker(QThread):
    """Stops one pod."""

    done = pyqtSignal(str, bool)       # pod_id, succeeded

    def __init__(self, pod_id: str):
        super().__init__()
        self._pod_id = pod_id

    def run(self):
        self.done.emit(self._pod_id, runpod_api.stop_pod(self._pod_id))


class PodListWorker(QThread):
    """Fetches the account's pods and balance: for the ordering list in
    Settings, and once a minute for the pod rows. `live`: the ids whose uptime
    and GPU are wanted too, one more request each."""

    done = pyqtSignal(list, str)       # pods, error
    balance = pyqtSignal(dict, str)    # account_balance() result, error

    def __init__(self, live: set[str] | None = None):
        super().__init__()
        self._live = set(live or ())

    def run(self):
        try:
            self.done.emit(runpod_api.live_pods(only=self._live), "")
        except runpod_api.RunPodError as e:
            self.done.emit([], str(e))
        except Exception as e:  # noqa: BLE001
            self.done.emit([], f"{type(e).__name__}: {e}")
        try:
            self.balance.emit(runpod_api.account_balance(), "")
        except runpod_api.RunPodError as e:
            self.balance.emit({}, str(e))
        except Exception as e:  # noqa: BLE001
            self.balance.emit({}, f"{type(e).__name__}: {e}")
