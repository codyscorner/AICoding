# Multi-server plan

ComfyUI Video Creator Multi runs one queue of videos on several RunPod pods at the same time.
It started on 2026-12-24 as a copy of ComfyUI Video Creator v2.27.0 and is a separate app until it is proven;
then it can be merged back, because **Max servers = 1** should behave exactly like the original.

## Status

- [x] **Step 1 — own identity**: name, EXE, install folder, taskbar ID, folder on the pod volume
- [x] **Step 2 — safe to run in parallel**: name collisions, same-named images, dead pods
- [x] **Step 3 — several pods, one queue**, with a line per pod on screen (v0.2.0)
- [x] **Live test with two real pods** (v0.2.1, 2026-12-24): both rendering at once, the shared queue, the checkbox.
      The user then started one from the app (the other seven were taken). Not tried on real pods yet: stopping from the app, a limit
      being reached, and the automatic look for missing pods
- [x] **Step 4 — a queue that survives a restart (SQLite)** (v0.3.0)
- [x] First EXE build (v0.3.0, 2026-12-24)
- [ ] Own icon (it still has Video Creator's)

## Step 3 — several pods, one queue

- **Max servers**: the default is in Settings, the number in the header counts for one session (user request, 2026-12-24). Pods are started in the saved pod order until that many are up or the list runs out.
  If 4 are wanted and 2 are available, it runs on 2. **Add Pods** looks for more, and while videos are waiting
  the app does so by itself every 2 minutes (user request, 2026-12-24). It never makes up for a pod that was unticked, stopped by hand or stopped by a limit.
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

## What the live test showed

- `GET /pods` (the list) has `runtime: null` for every pod, also one that has been up for hours. Uptime and the attached
  GPU only come from `GET /pods/{id}`. Use `runpod_api.live_pods` for anything about spend or the GPU.
- The H100 NVL needed 2.6 s a step and the A100 SXM 10.4 s, on the same MiniMax H3 test videos (640x640 and 864x480, 3 s). At $3.19 and
  $2.19 an hour the A100 cost about twice as much per video: a lower price per hour isn't a lower price per video.
- "Delete after download" removes the video that was downloaded, but Video Combine also leaves a silent copy and a
  picture of the first frame on the volume. **Clean up pod folders** removes those. Each run has its own folder, so the app
  could clear the whole folder after the download (not done yet).

## Step 4 — saved queue

- `queue_store.py` keeps every unfinished run in `video_creator_queue.db`. `MainWindow._save_queue` hands it the whole
  picture after each change (once per event, so a multi-select is one write) and it writes the difference in one transaction.
- **Nothing from last time starts without a yes**, because that can start pods. Until then the runs are in `MainWindow._saved`,
  not in the queue, so handing out runs works exactly as before.
- Runs in the model check are in neither list while a question is open, so they are tracked in `_in_model_check`.
- The file is locked while the app is open. Two apps with one queue would render, and pay for, everything twice.
- Not done: after a crash the pod may still be rendering, or have finished, the video that was cut off. It is made again
  instead of being picked up from the pod. Saving the prompt id with the run would make that possible.

## Rules

- Never create or terminate a pod; only start and stop existing ones.
- Starting pods costs money, so live tests are agreed with the user first.
- Handing out runs happens on the GUI thread only, so two pods can never take the same run.

## Pods with different ComfyUI templates on one volume (found 2026-12-25)

- RunPod's ComfyUI images from `runpod/containers` (4.x) need `COMFYUI_PASSWORD` (12+ characters) for every request; 401 without it. Reason, from RunPod's change #238 of 2026-11-17: anyone with the pod's URL could run code on it through ComfyUI-Manager. The app handles it since v0.3.1.
- ComfyUI's program files are on the shared volume (`runpod-slim/ComfyUI`), and the start script of 4.x and of 1.4.7 replaces them with the image's own version when they differ. So the pod that starts last decides the version for all, also under a pod that is rendering. The new pod put 0.48.0 there on 2026-12-25 15:37.
- Not tested: how the older images run on those newer files, or two templates at the same time. Safest is the same template on every pod.
- Idea: warn, or leave a pod alone, when its image differs from the image of the pods in use.
