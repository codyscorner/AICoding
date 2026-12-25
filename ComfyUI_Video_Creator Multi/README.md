# ComfyUI Video Creator Multi

Version: 0.3.2

**In development: ComfyUI Video Creator, running one queue on several RunPod pods at once.** It started as a copy of Video Creator v2.27.0. Several pods work as of v0.2.0, and it was first run on two real ones for v0.2.1. The plan and its status are in [MULTI_SERVER_PLAN.md](MULTI_SERVER_PLAN.md).

It is a separate app: its own EXE, its own install folder (`P:\Apps\AICoded\ComfyUI Video Creator Multi`), its own settings file and its own `VideoCreatorMulti/` folder on the pod volume, so it can be used next to Video Creator.

### Recent changes

- **v0.3.2** — waits up to 10 minutes for a pod's ComfyUI to load, instead of 5
- **v0.3.1** — works with pods whose ComfyUI asks for a password (RunPod's newer ComfyUI images). Nothing to type: the app gets it from RunPod
- **v0.3.0** — the queue is saved: closing the app or a crash no longer loses the videos that weren't finished. It asks about them the next time it opens
- **v0.2.3** — with fewer pods than Max servers and videos waiting, it looks for the missing pods every 2 minutes
- **v0.2.2** — a default for Max servers in Settings; the number in the window counts for that session only
- **v0.2.1** — first run on real pods. Spend limits now work (spend always read $0.00), pods that were already running now get work, and a pod that lost its GPU is noticed
- **v0.2.0** — several pods share one queue: Max servers, a line per pod with a checkbox (use it or not), Cancel and Stop, a total spend limit, idle stop per pod. A failed start can no longer leave a pod billing
- **v0.1.0** — own identity; run names that never collide on shared storage; same-named images kept apart; a pod that dies or restarts mid-render gives its run back to the queue instead of hanging. Details in [CHANGELOG.md](CHANGELOG.md)

`Technical_Guide.html` still describes the single-server app this one was copied from.

### Several pods at once

1. Set how many pods you normally want in Settings → RunPod → **Max servers**. For one session, change the number in the header or in the window that opens at the start. Press **Start Pods**, or just press **Create Video**: pods are started for you.
2. Each pod gets a line under the header. It takes the next run from the queue whenever it is free.
3. **Need a pod for something else? Untick it.** It finishes its video, takes no more, and keeps running (and billing). Tick it to put it back to work.
4. **Stop** ends one pod's billing. If it is rendering, choose *After This Video* or *Stop Now* (the video goes back in the queue).
5. **Fewer pods than you asked for?** While videos are waiting it asks the others again every 2 minutes and starts the first that is free. **Add Pods** asks right away. A stopped pod gives up its card, and someone else can rent it within minutes, so keep a pod you'll need again soon.
6. **The queue is saved.** Close the app whenever you like; the next time it opens it asks whether to add the unfinished videos to the queue. A video that was being rendered starts from the beginning. With **Not Now** they stay saved, and **View Queue** has **Add to Queue** and **Delete Saved** for them.
7. In Settings → RunPod, set the **spend limit** per pod and for all pods together, and the **idle stop**. Two pods can each reach the per-pod limit, so set the total too.

All pods must use the same network volume: the model check looks at that one volume.

Single-shot ComfyUI API workflow runner with a dark red theme. Pick an image, or nothing but a prompt (text → video), pick a workflow JSON, press Run, and the finished video lands in a local folder — from a local ComfyUI or a RunPod pod.

This is a **separate app from the ComfyUI Workflow Chain Automator**. It shares no code with it, so changes to one never affect the other. It makes single videos only: **extending a video is the Chain Automator's job** (the Video → Extend tab was removed in v2.22.0).

## Features

- **Scenes (`{{tag}}` snippets)** — put a marker like `{{bedroom}}` in a prompt and keep a list of scene descriptions for it (🎬 Scenes…: add, edit, **Import from Paste**, or import a Document Update Placeholder `data.json`). Only that section of the prompt changes: the Scenes strip shows ◀ scene ▶ for each tag, and after each video is queued it marks the scene used and moves to the next unused one (in order or shuffled); after the last scene it loops back to the first, so it never needs a reset. Right-click in the prompt → **🎬 Insert scene tag** drops a `{{tag}}` in (with text selected it replaces it and keeps that text as a scene of the tag; **＋ New tag…** makes the tag first). Select one image per scene, or select many at once: each queued video takes the next scene in turn (20 images on 5 scenes get 1-5, 1-5, 1-5, 1-5). Stored in `scenes.json` next to the EXE
- **Image → Video tab** — thumbnail grid of a chosen image folder (sort by name/date; thumbnails cached in `<folder>/thumbnails`), workflow dropdown, prompt editor, Run. **Select several images and Create queues one run per image**, same prompt and settings, in grid order
- **Text → Video tab** — no browser, no source: the run panel and its prompt editor take the whole tab. Pick a **prompt-only workflow** (one with no `LoadImage` / `LoadVideo` / folder-loader node — anything with one is refused here with a reason, since it would run against whatever file name is baked into that node), write the prompt or let the 🪄 AI Rewriter build one from a rough idea, type an **Output name** (there's no source to name the clip after: `rain_walk` → `rain_walk_<workflow>_<stamp>.mp4`, blank → `T2V_…`), **Create Video**. LoRAs, seed/steps/megapixels/length, Turbo, history, the queue and Reuse Settings all work exactly as on the other tabs
- **Finished sources are hidden, per workflow** — on the Image grid a file is hidden once the workflow selected on that tab has made a video from it that is still in the Library (other workflows' videos don't count, so the same image can be tried on workflow 2; switching workflow re-filters at once; point the Library at an empty folder and everything reappears), so the picker shows what is left to do. Tick **Show all** to see everything again (not remembered between launches). A source whose video was deleted comes back. The status line reads `181 images · 57 done hidden · 3 selected`
- **Search the Image grid by name** — the box on the Sort / Show all row filters the thumbnails by the name shown under them, subfolder included (`Living Room\Kissing_73025_808p.png`). Every word typed must appear, in any order, any case: `living 808` finds that file, `christmas 440` finds `Christmas\Kissing_80125_440p.png`. It works together with the finished-source hiding (a tile shows only if it matches *and* isn't hidden as done), keeps filtering through Refresh / F5 and sort changes, drops a selected tile the search hides so it can't be queued unseen, and adds `· 12 match "living 808"` to the status line. **Ctrl+F** jumps to it (or to the Library's filename filter on that tab), **Esc** clears it. Not remembered between launches. Thumbnail caches in subfolders (`<sub>\thumbnails\`) are never listed as images
- **Delete from the grid** — every thumbnail browser can delete: the 🗑 button in the folder row, right-click → Delete, or the Del key. Files (and their cached thumbnails) go to the **Recycle Bin**, so a bad generation is one click away from gone without opening Explorer. A file the built-in player is showing is closed first, then deleted
- **Workflow dropdown** — every API-format `.json` under the Workflows folder (subfolders included). **Type any part of a name to filter it** — matching runs anywhere in the relative path, not just from the start, so `makeout` narrows 77 workflows to 2. Batch-style workflows using `LoadImageListFromDir //Inspire` also work: the single image is staged into a fresh run folder and the loader pointed at it
- **⧉ Clone workflow** — copy the selected workflow to a new name (and any subfolder) and switch to the copy, so you can experiment without touching a workflow that already works. Optionally seeds the clone with the prompts, LoRAs and settings currently on screen, and optionally copies its prompt history
- **✚ New blank workflow** (Image → Video and Text → Video tabs) — copies the template picked for that tab in Settings → Prompts under a new name, with every prompt (positive and negative) emptied, every LoRA switched off (stack slots set to None, single loaders to strength 0; the MiniMax Turbo LoRA is left to the Turbo toggle) and no history, then switches to it. The template file is never changed
- **Prompt editor** built from the workflow (CLIPTextEncode positive/negative, MiniMax H3 prompt, PrimitiveStringMultiline); edits apply per run, or "Save to workflow" writes them into the JSON. Each prompt has an **⤢ Expand** button for a large separate editor window, and the Prompts / Options split is draggable
- **LoRA picker** — one row per LoRA node in the workflow (`LoraLoaderModelOnly`, rgthree `Lora Loader Stack`, `MiniMaxH3TurboLoRA`…): editable dropdown of LoRA files from your LoRAs folder (or fetched from the connected server with ⇣ Server) plus strength spinner(s). A "Next run →" line always shows the LoRAs, seed and length about to be used. The list status shows both counts at once ("N from folder · M from server") instead of one replacing the other
- **Every dropdown in the app** only changes by opening it (click, or Enter/F4) — scrolling the mouse wheel over one, or pressing Up/Down while it merely has focus, no longer silently changes its value out from under you
- **Prompt history with settings** — every run appends prompts + seed + length + LoRAs/strengths + mode + source to the workflow's `<name>.prompt_history.json` (shared with the Chain Automator) and attaches the result file name when done, along with the seed that file was actually generated with (so a Random run's seed can be reused as Fixed later). 📜 History searches entries and reloads the prompt alone or prompt + settings
- **Seed** random-per-run or fixed; **Steps** applied to every sampler node (WAN hi/lo splits rescaled proportionally); **Megapixels** applied to every `megapixels` input (`ImageScaleToTotalPixels` etc.); **Length / Duration** control when the workflow exposes one
- **Library tab** — finished videos (Output folder by default; **each workflow saves into its own subfolder** and a *Workflow* selector — *All*, *Unsorted* or one workflow, optionally following the workflow on the active tab — picks which to list; **🗂 Sort into workflow folders…** moves older loose videos into theirs after showing the plan): sort, multi-select, Play (playlist), Delete, **Archive** (move to a separate folder for later, cleans up its cached thumbnail), Open Folder, **🔁 Reuse Settings** (when a video didn't turn out: switches to the tab it was made on and reloads its workflow/prompt/LoRAs/seed/steps so you can tweak and retry — for Image → Video the starting image is pulled from the video's own first frame via ffmpeg rather than the original upload, which is rarely still on disk, and shown as a small preview; for Text → Video there's nothing to select, the prompt and settings just come back. The retry itself isn't logged to history, since the video already carries the prompt it ran with. Videos made by the old Video → Extend tab still show their prompt and settings but can't be reused), filename search (every word must appear, any order; Ctrl+F / Esc) + Year/Month/Day date-created filter, and a *Produced by* pane with the prompt/LoRAs/seed/length behind the selected video (from the prompt history), plus **how long it took to generate** — the whole run, the ComfyUI render part alone, and the sampler's step count with its average seconds per step — for every video made from v2.2.0 on
- **Run queue you can actually see** — both run tabs and every pod share one queue (a server renders one video at a time), so pressing Create while something's running lines the new run up behind it. **📋 View Queue** opens a live list of what's running and what's waiting — **the frame each run starts from** (the source image) plus tab, workflow, source file and a wrapped three-line prompt per row (settings and the full prompt on hover) — and lets you reorder rows, drop one, or clear the lot. Queueing a run that repeats one already running or waiting (same workflow, source, prompt, LoRAs, seed, steps, megapixels and length) asks first instead of quietly spending the render time twice
- **No server? Runs are held, not failed.** Create first checks that ComfyUI answers. In RunPod mode with no pod up, the pod launcher starts by itself; with **Keep Trying**, everything you queue is held until a pod is found and then starts. In Local mode the app says ComfyUI isn't running and starts the held runs as soon as it is
- **Local or RunPod** server with separate URLs, "Test connection", and automatic download of the result to the Output folder
- **Model check & sync (RunPod)** — before a RunPod run, every model file the workflow names (checkpoints, diffusion models, VAEs, text encoders, CLIP vision, upscalers, LoRAs) is looked for in the local models folder and on the pod volume via RunPod's S3 API; files the pod lacks are uploaded from here (files only on the pod bring up a *Model missing locally* box: the pod run can start without them, download only if you also want to run locally; Settings → Models can make that automatic) with sizes verified, and the run starts by itself when done. Cancel aborts the file in flight. A file too big for RunPod's S3 upload (roughly 6-7 GB and up: the pod times out joining the parts, HTTP 524) is tried once and then reported with how to put it on the pod directly, instead of being re-sent. Settings → Models holds the S3 details (Import from S3 Browser config) and the local models root (blank = parent of the LoRAs folder). Module: `model_sync.py`
- **RunPod pod control** — start and stop your pods from the app instead of the RunPod console. Only existing pods are started; nothing is ever created or terminated. **Start Pods** brings up as many as *Max servers* at the same time, in your saved pod order, and work begins on the first one that is ready. A pod that resumes **with no GPU attached** is stopped and the next one is tried: RunPod pins a stopped pod to one machine and, if that machine's card has been rented out, starts it anyway without a GPU (HTTP 200, RUNNING, billing, everything on the CPU). Pods that are already running, one you left up or one the Chain Automator is using, are listed first with card, uptime and spend, each with a tick: ticked ones join the queue, the others are left alone. The header shows **what all pods together have cost**, the rate per hour and your balance. **Spend limits** per pod and for all pods together warn at 80%, then block new runs, let the current video finish and stop the pod. **Idle stop** stops a pod a set time after it runs out of work. A pod started outside the app is never stopped by a spend limit, and an unticked pod is never stopped automatically at all. On quit you tick which pods to stop; the rest stay up and the next launch offers them again. The pods the app started are recorded next to the EXE, so a crash is noticed on the next launch
- **Keep trying until a pod frees up** — because the pods are pinned to specific machines, all of them being busy is normal. Rather than giving up, the app can re-sweep the list every few minutes for a set window (default: every 10 minutes for 2 hours) and **play a sound of your choosing** the moment one comes up, raising the window since the pod starts billing then. The same sound plays if the window expires with nothing found, so you get an answer either way without watching the screen
- Live step progress over the ComfyUI websocket (polling fallback), Cancel that interrupts the server, built-in video player, run log

- **↻ Lists / F5** — rescans every list from disk and the server (workflow dropdowns on all tabs, LoRAs from folder and server, Image folder, Library) so a file renamed while the app runs shows under its new name; a selected LoRA the list no longer has is flagged red until you pick its new name
- **🪄 AI Rewriter: Premise + Style** — on MiniMax H3 workflows, type a one-line premise (*they get into a fight*) and pick a style; 🎬 Write Prompt writes the full H3 prompt, looking at the selected picture (👁 Use picture) so it describes who is actually in it. With several images selected, **Fresh prompt per image** makes Create write and queue a separate prompt for each. Runs on local **LM Studio** or a cloud provider — **OpenRouter** (free or paid models, with prices, cost per prompt and credit left), **Gemini**, **Groq**, **Anthropic** — chosen in Settings; keys live in `api_keys.json`
- **Prompt history you curate** — every run is recorded with the prompt, LoRAs, seed, steps and length it used, in `<workflow>.prompt_history.json` beside the workflow (the same sidecar the Chain Automator writes). The 📜 History window has four tabs — **★ Favorites / Recent / All / Archived** — with a multi-select (Ctrl/Shift-click, Ctrl+A) then **Archive (N)** to move many entries to Archived at once, **Unarchive** there to bring them back; Delete works on the selection too. **Nothing is ever removed from the file** unless you press Delete. **Favorites live in their own file**, `<workflow>.prompt_favorites.json`: starring copies the prompt + settings there, so deleting or archiving history never loses a favorite. Favorites are per template (the workflow JSON), with an *All templates* view across the lot. Row previews skip the boilerplate preamble a template's runs all share, so the preview shows what actually differs between runs

## Requirements

- Python 3.11+
- PyQt6, requests, websocket-client, Pillow
- ffmpeg — configured in Settings, or an `ffmpeg.exe` next to the EXE, or on PATH

```
pip install PyQt6 requests websocket-client pillow pyinstaller
```

## Usage

**From source:** `run.bat` (or `python main.py`)

**EXE:** `P:\Apps\AICoded\ComfyUI Video Creator Multi\ComfyUI_Video_Creator_Multi.exe`

1. ⚙ Settings (tabbed: **Server / Folders / RunPod / Prompts**) → on *Server* choose Local/RunPod and the URL and press *Test connection*; on *Folders* set Images, Workflows and Output.
   - On *RunPod*, the pod list fills itself in when the tab opens. The pod list is the order the chain uses, top to bottom: ▲▼ move any pod anywhere, whatever card it has. Moving a card in *GPU priority* sorts the pod list by card (you can still move pods freely afterwards), and a new or rebuilt pod joins the pods with the same card.
2. Image → Video: click an image, pick a workflow, adjust the prompt/seed/length, **Create Video**.
3. Text → Video: pick a prompt-only workflow (no image or video loader node), write the prompt — or a rough idea plus 🪄 AI Rewriter — type an output name, **Create Video**.
4. Results appear in the Results list — double-click to play, or Open Folder.
5. Library: review everything in the Output folder, play a selection back-to-back, delete misses, or Reuse Settings to retry it on the tab it was made on.

## Configuration

`video_creator_config.json` sits next to the EXE (next to `main.py` from source) and is written by the Settings dialog.

| Key | Description |
|-----|-------------|
| `mode` | `local` or `runpod` |
| `comfyui_url` / `runpod_url` | Server URL for each mode |
| `image_dir` | Folder shown on the Image → Video tab |
| `workflow_dir` | Folder scanned (recursively) for workflow `.json` files |
| `output_dir` | Where finished videos are downloaded |
| `loras_dir` | ComfyUI `models/loras` folder that fills the LoRA dropdowns |
| `library_dir` | Folder shown on the Library tab (blank = the Output folder) |
| `image_blank_template` / `text_blank_template` | Workflow (relative to `workflow_dir`) that ✚ New copies on the Image → Video / Text → Video tab (blank = button shows where to set it) |
| `text_output_name` | Output name last typed on the Text → Video tab (blank = `T2V`) |
| `output_per_workflow` | Save each workflow's videos in `<Output>/<workflow path>/` (default on) |
| `library_follow` | Library's Workflow selector follows the workflow on the active tab (default on) |
| `archive_dir` | Where the Library's Archive button moves videos to |
| `staging_dir_local` | Local folder for staging an image for folder-loader workflows (blank = app `temp`) |
| `runpod_input_dir` | Absolute path of ComfyUI's `input` folder on the pod (folder-loader workflows) |
| `ffmpeg_path` | Optional explicit ffmpeg path |
| `runpod_gpu_order` | GPU models in priority order. Decides where a pod that `runpod_pod_order` has never seen goes |
| `runpod_pod_order` | Pod IDs in the order they are started and offered work (blank = whatever the account lists) |
| `runpod_max_servers` | Most pods to start for the queue, each time the app opens (default 2) |
| `runpod_auto_prompt` | Offer to start pods when the app launches |
| `runpod_auto_stop_on_exit` | On quit, ask which connected pods to stop; off = never ask, and leave them running |
| `runpod_spend_limit` | USD one pod may cost each time it is started (0 = off) |
| `runpod_total_limit` | USD all pods together may cost while the app is open (0 = off) |
| `runpod_idle_stop_min` | Stop a pod this many minutes after it runs out of work; 10-minute steps, 0 = off |
| `runpod_fill_interval_min` | Minutes between looks for missing pods while videos are waiting (default 2, 0 = off) |
| `runpod_retry_interval_min` | Minutes between sweeps when every pod is busy |
| `runpod_retry_window_min` | Give up looking after this long |
| `alert_sound_path` | Sound played when a pod is found, when giving up, and when a queue of 2+ runs finishes |
| `alert_sound_enabled` | Play the alert sound |
| `s3_delete_outputs_after_download` | RunPod mode: delete each result from the pod volume (via S3) right after it is downloaded and its size matches (default off) |
| `s3_output_prefix` | ComfyUI's output folder inside the bucket (default `runpod-slim/ComfyUI/output/`) |
| `s3_input_prefix` | ComfyUI's input folder inside the bucket (default `runpod-slim/ComfyUI/input/`) — used by Settings → Models → 🧹 Clean up pod folders, which empties `<output prefix>VideoCreatorMulti/` and `<input prefix>VideoCreatorMulti/` after confirmation |

The queue is in its own file next to it, `video_creator_queue.db`. It is locked while the app is open, so a second copy of the app started from the same folder works but doesn't save its queue.

The RunPod **API key** is not in this file — it lives in `api_keys.json` next to the app (key `runpod_api_key`), or in the `RUNPOD_API_KEY` environment variable, which takes precedence. `video_creator_config.json` is preserved and copied on every deploy, so a secret in it would travel with the build.

Workflows must be **API exports** (Workflow > Export (API) in ComfyUI); the normal UI save format is rejected with a message.

## Output naming

`<source stem>_<workflow>_<YYYYMMDD_HHMMSS>.mp4` — `<workflow>` is the workflow's subfolder name when it lives in one, otherwise the file stem. A Text → Video clip has no source, so it takes the Output name typed on the tab (`<name>_<workflow>_<stamp>.mp4`), or `T2V_<workflow>_<stamp>.mp4` when that's blank. When Reuse Settings starts a retry from a finished video, the workflow label and timestamp are stripped first so names don't grow with every retry. Every name is capped to keep the full path under 250 characters.

The file goes in `<Output>/<workflow path without .json>/` (e.g. `Series 1/MiniMax_Makeout_On_Bed_Ext1/`) unless *Save each workflow's videos in its own folder* is turned off in Settings → Folders.

## Building the EXE

```
build.bat
```

Builds a **one-folder** app with the repo `.venv` and deploys `ComfyUI_Video_Creator_Multi.exe` plus its `_internal\` folder (and `app_icon.ico` / `ffmpeg.exe`) to `P:\Apps\AICoded\ComfyUI Video Creator Multi\`, then refreshes the Start Menu shortcuts. The previous EXE and `_internal` are kept as timestamped `.bak` names; settings beside the EXE are not touched. Close the app first. Keep the EXE and `_internal` together when moving it. Bump `VERSION` in `main.py` (and this README + CHANGELOG) before every build.

## Project layout

| File | Purpose |
|------|---------|
| `main.py` | Entry point, version, icon/config discovery |
| `config.py` | Portable config next to the EXE |
| `workflow_tools.py` | Load/validate API workflows, detect input/prompt/seed/length/output nodes, patch them |
| `comfy_client.py` | Upload, queue, websocket/poll wait, history, download, interrupt |
| `run_worker.py` | Background thread for one run: feed source → queue → wait → download |
| `queue_store.py` | The saved queue: every unfinished run, in `video_creator_queue.db` (SQLite) next to the settings (no Qt widgets) |
| `fleet.py` | What is known about each connected pod, a run's progress, the session file (no Qt) |
| `runpod_api.py` | RunPod calls: list, start several at once, stop, spend. Also a command line tool |
| `ui/pod_control.py` / `ui/pod_strip.py` / `ui/pods_dialog.py` | The pods of this session and their limits / the line per pod / the pick and quit dialogs |
| `prompt_rewriter.py` / `llm_providers.py` | MiniMax H3 prompt writing (guide-embedded system prompt, Premise + Style, picture as a data URL) and the LM Studio / OpenRouter / Gemini / Groq / Anthropic calls + model lists |
| `remote_cleanup.py` | Delete a downloaded result from the RunPod volume over S3 (size-verified, opt-in) |
| `media_tools.py` | ffmpeg discovery, thumbnails, probe |
| `workflow_folders.py` | Per-workflow Library folders + the one-time plan/move that sorts loose videos into them (no Qt) |
| `scenes.py` / `scene_renderer.py` | Scene snippet library (current/used/advance, import) and the `{{tag}}` substitution + pasted-reply parser (no Qt) |
| `processed.py` | Which sources one workflow has already turned into a video that is still in the Library |
| `file_ops.py` | Recycle-Bin delete (shell `SHFileOperation`) + thumbnail-cache cleanup |
| `ui/` | Dark red theme, thumbnail browsers, run panel, queue view, clone dialog, settings dialog, video player, main window |

## Tests

```
..\.venv\Scripts\python.exe -m pytest
```

They use pretend ComfyUI servers and a pretend RunPod: no pod is started and nothing is spent.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).
