# Multi-server plan

ComfyUI Video Creator Multi runs one queue of videos on several RunPod pods at the same time.
It started on 2026-12-24 as a copy of ComfyUI Video Creator v2.27.0 and is a separate app until it is proven;
then it can be merged back, because **Max servers = 1** should behave exactly like the original.

## Status

- [x] **Step 1 — own identity**: name, EXE, install folder, taskbar ID, folder on the pod volume
- [x] **Step 2 — safe to run in parallel**: name collisions, same-named images, dead pods
- [x] **Step 3 — several pods, one queue**, with a line per pod on screen (v0.2.0, tested on pretend pods)
- [ ] **Live test with two real pods** (costs money: agree on it with the user first)
- [ ] **Step 4 — a queue that survives a restart (SQLite)**
- [ ] Own icon (it still has Video Creator's), first EXE build

## Step 3 — several pods, one queue

- **Max servers** setting. Pods are started in the saved pod order until that many are up or the list runs out.
  If 4 are wanted and 2 are available, it runs on 2. **Add Pods** looks for more; doing that by itself is a possible later addition.
- **One shared queue.** A pod that finishes takes the next run, so faster pods do more. Nothing is divided up in advance.
- **A checkbox per pod: use it or not** (user request, 2026-12-24)
  - Every pod is checked by default, including one that joins later.
  - Unchecking a pod that is rendering lets it finish that video; it then takes no more runs.
  - An unchecked pod is left running for whatever else it is wanted for: no idle stop, and no stop when the queue ends.
    Its spend still shows. It is stopped only by its own Stop button or by Yes on the quit prompt.
  - Checking it again puts it straight back to work.
  - With every pod unchecked the queue waits, and says why.
- **Total spend limit** across all pods, next to the limit per pod.
- Each pod stops by itself when the queue is empty, instead of billing until the slowest one finishes.
- A pod that dies hands its run back to the queue (step 2) and the other pods carry on.
- Pods on the shared network volume only, at first: the model check looks at that volume, so a pod without it would
  pass the check and then fail. Other pods can come later by asking each server which models it has.
- The run log is shared by all workers: one log handler for the app, not one per run, and each line names its pod.

## How step 3 works

- `MainWindow._pump` runs after anything changes (a run ended, a pod joined, left, was ticked or answers) and either
  hands out runs (`_dispatch`) or works out why that isn't possible (`_hold_queue`).
- `PodControl` owns the pods: connecting, ticks, spend, limits, idle stop, stopping. `runpod_api.wake_pods` starts several.
- A pod with two failed runs in a row waits until another pod has shown whether the runs work (`_in_doubt`); if they do,
  it is unticked and its failed runs go back in the queue (`_drop_bad_pods`).
- `bring_up` stops a pod again whatever goes wrong after its start, so a failed start can't go on billing.

## Step 4 — saved queue

- The queue is kept in SQLite, so closing the app or a crash doesn't lose it.

## Rules

- Never create or terminate a pod; only start and stop existing ones.
- Starting pods costs money, so live tests are agreed with the user first.
- Handing out runs happens on the GUI thread only, so two pods can never take the same run.
