# Changelog — ComfyUI Video Creator Multi

### v0.3.2
- **A started pod gets 10 minutes to load ComfyUI, instead of 5.** On a slow day of RunPod's storage an H100 was stopped again as "never answered" while ComfyUI was still loading

### v0.3.1
- **Fix: "401 Client Error: Unauthorized" on a new pod.** RunPod's newer ComfyUI images (seen on 4.2.1) protect ComfyUI with the pod's `COMFYUI_PASSWORD`. When a pod asks for it, the app now looks it up on RunPod with the API key it already has, and sends it along. It is kept in memory only, never in the settings or a log, and only goes to the pod it belongs to. Pods without a password work as before
- **Fix: such a pod would have been stopped again after 5 minutes** when the app started it, as "ComfyUI never answered"
- If no working password can be found (for instance because it is a RunPod secret, whose value RunPod doesn't show), the message says what to look at

### v0.3.0
- **The queue is saved.** Every video that isn't finished (being rendered, waiting, or in the model check) is kept in `video_creator_queue.db` next to the settings, written each time the queue changes. A crash, a power cut or closing the app no longer loses it
- **When the app opens it asks** whether to add the unfinished videos to the queue, before it asks about pods. Nothing starts by itself. A video that was being rendered starts from the beginning. After **Not Now** they stay saved: the line under Create says how many there are, and **View Queue** lists them with **Add to Queue** and **Delete Saved**
- A saved video whose picture or workflow is gone isn't added; it stays saved and you are told which file is missing
- **Quitting only asks "Quit now?" when a video is rendering**, because waiting ones are safe now
- A video that finishes while the app is closing is recorded in the prompt history and isn't made again
- Two copies of the app opened from the same folder can't both load the same queue. The second one works, but says that its queue isn't saved
- A damaged queue file is kept as a `.bak` and a new one is started
- **Fix: a result could be attached to the wrong prompt-history entry** when entries of that workflow were deleted while the run was waiting
- **Fix: a long file name in the queue line** under Create is shortened instead of being cut off or widening the window
- Tests: `test_saved_queue.py`, including a program that is really killed halfway

### v0.2.3
- **Looks for missing pods by itself.** With fewer pods up than Max servers and videos waiting in the queue, it asks the other pods again every 2 minutes and starts the first that is free. A line under the pods says when the next try is and what the last one brought, with **Try Now** and **Stop Looking**. Settings → RunPod → **Look for missing pods every** changes the 2 minutes, or turns it off
- It never starts a pod without a video waiting for it, and never goes over Max servers or past a spend limit. An unticked pod keeps its place, and a pod you stop, or that a spend limit stops, isn't replaced. **Add Pods** starts the looking again
- **The log says right away that every pod has been asked**, and how many weren't available. The refusals used to be listed once the first pod had booted, more than a minute later, which looked as if they had only just been asked
- Pods with the same name are told apart in the log by the start of their ID

### v0.2.2
- **Settings → RunPod → Max servers** is the number of pods the app opens with every time. The number in the main window, or in the window that offers to start the pods, now counts for that session only; it used to replace the saved one, so using 6 once made it 6 from then on. A new number in Settings also counts right away

### v0.2.1
First run on real pods (2026-12-24, an H100 and an A100), which showed what the pretend pods had hidden. With these fixes five short videos came out right, rendered on both pods at once, and unticking and ticking a busy pod worked.
- **Fix: the spend limits never worked, and spend stayed at $0.00.** RunPod's list of pods leaves out how long each pod has been up and whether it has a GPU, even for one that has run for hours; only a request for a single pod has them. The app now asks for each running pod on its own (`runpod_api.live_pods`), so the limit per pod, the total limit and the spend on screen are real
- **Fix: pods that were already running never got any work.** Without those details they counted as still booting, and were let go after a minute
- **Fix: a pod that lost its GPU went unnoticed**, for the same reason
- A pod that was over its limit before it was picked is held back at once, instead of maybe getting one video first
- What a pod cost before this session never counts towards the total limit, also when RunPod is slow to report it
- The progress text in a pod's line was cut off during "Saving video…". The time now comes first, the text gets more room, and it is shortened with … if it still doesn't fit
- The pods dialog can't be made too narrow for its table any more
- Tests: the pretend RunPod now leaves the same details out of its list as the real one

### v0.2.0
One queue on several pods at once. Tested against pretend pods only.
- **Several pods share one queue.** Each pod takes the next run as soon as it is free, so faster pods do more. Work starts on the first pod that is ready, without waiting for the others
- **Max servers**, in the header and in the pods dialog. That many pods are started at the same time, in your pod order. If you ask for 4 and 2 are available, it runs on the 2. **Add Pods** looks for more later
- **A line per pod** under the header: checkbox, card, what it is doing, the video, progress, cost, **Cancel** and **Stop**
- **The checkbox decides whether a pod takes runs.** Every pod is ticked by default. Untick one and it finishes its video, then takes no more; it keeps running for whatever else you need it for, and neither the idle stop nor a spend limit touches it. Tick it to put it back to work. With no pod ticked the queue waits and says so
- **Stop on a busy pod asks**: after this video, or now. Stopped now, its video goes back to the front of the queue
- **Total spend limit** for all pods together (Settings → RunPod, next to the limit per pod; off by default). At the limit no new runs start and each pod stops after its video
- **Idle stop works per pod**: a pod with nothing left to do stops on its own while the others are still busy
- **A broken pod can't eat the queue.** After two failed runs in a row a pod waits until another pod has shown whether the runs work. If they do, the broken pod is unticked and its failed runs go back in the queue
- **Pods already running are offered with a tick each** at launch and in Add Pods. One that isn't ticked is never touched
- **On quit you tick which pods to stop.** Unticked pods are left running by default. A pod that was still starting is stopped
- **Fix: a pod could be left billing after a failed start.** If RunPod's connection dropped, or it answered "too many requests", right after a start was accepted, the pod was forgotten while it came up. Now it is always stopped again, with more than one try, and you are told if that fails. A single lost status check no longer gives up on the pod
- **Fix: an error inside the app no longer closes it.** It is written to `video_creator_errors.log` and the app carries on, so pods aren't left running with nothing watching them
- **Fix: a rare crash** when a model check, a model copy, per-image prompt writing or the pod list in Settings finished
- Failed runs are collected in one box instead of a pop-up each
- The window needs at least 1280 × 940 (was 860), to fit the pod lines on a 1080p screen
- Tests: `test_multi_server.py` drives the real window against a pretend RunPod with several pods

### v0.1.0
First version, copied from ComfyUI Video Creator v2.27.0. It still uses one server at a time; this version gives it its own identity and makes runs safe to do in parallel.
- **Its own app.** Name, EXE (`ComfyUI_Video_Creator_Multi.exe`), install folder and taskbar identity are separate from Video Creator's, so building or running one never touches the other. On the pod volume it uses `VideoCreatorMulti/`, so **Clean up pod folders** in either app can't delete files the other is using
- **Runs can't mix up their results.** A run's folder on the volume was named to the second, so two runs starting in the same second shared one. Each run now has its own folder, and its own time in the file name. A video already in the Library is never overwritten
- **Two different images with the same name stay apart.** They were uploaded to the same place, so one pod could render the other's picture. The uploaded name now carries a mark made from the picture itself; the same picture used again isn't stored twice
- **A pod that dies mid-render no longer hangs the app.** A stopped pod is noticed after 2 minutes, no answer at all (a busy pod, or your own internet) after 10, and a ComfyUI that restarted and forgot the run after 1. The run goes back to the front of the queue and starts over, once: a run that loses its server twice fails with a message, because the workflow itself may be running the server out of memory
- **A dropped download is tried again**, and half a video never shows up in the Library or marks its image as finished
- Cancel during a server failure now reads as cancelled, not as an error
- Tests: `test_run_safety.py` covers all of this against a pretend ComfyUI, no pod needed

---

# Earlier history — ComfyUI Video Creator, up to v2.27.0

### v2.27.0
- **Create with no server running no longer fails with a 404.** Create now checks that ComfyUI answers before anything is uploaded. If it doesn't, the runs stay in the queue (View Queue, reorder, remove and Clear Queue all work on them) and start by themselves, in order, once there is a server
- **RunPod mode: the pod launcher starts by itself**, as it does when the app opens. Pods already running are offered first, otherwise your pods are tried in order (no extra "start a pod?" question). **Keep Trying** holds the queue until a pod frees up, and more runs can be added meanwhile. If you close the launcher or the retry window runs out, the runs stay held and **Start Pod** picks them up. **Switch to Local** moves them to local ComfyUI
- **Local mode: a message says ComfyUI isn't running** and to start it. The app asks every 5 seconds, closes the message and starts the held runs when it is ready
- **A pod that goes away between queued runs doesn't fail the rest of the queue.** The run that couldn't start goes back to the front and the launcher starts. A pod lost in the middle of a render is not covered by this
- Quitting with held runs asks first, because the queue is not saved
- Fix: cancelling the launcher while it waited for ComfyUI on a running pod showed an "Unavailable: cancelled" error

### v2.26.1
- **OpenRouter lists paid models too, with prices.** Fetch Models now lists every OpenRouter text model (about 370), each with 👁 if it can see pictures and its price, e.g. `google/gemini-3.5-flash  👁  · $1.50 / $9.00 per M tokens`; paid ones use the account's credit. **Free models only** brings back the :free list. `:batch` variants (batch API only) and music/image generators are left out
- **Type to filter** in the Model and Vision model boxes (any part of the name, e.g. `gemini flash`)
- **Cost per prompt** under the model boxes, text-only and with the picture (each request carries the ~16k-character H3 guide, so ~5-6k tokens in, ~1k out): about $0.02 a prompt with Gemini 3.5 Flash
- **Credit left** on the account is shown after Fetch Models
- **Copy Keys from Other Apps checks an OpenRouter key before copying it.** The key saved in Prompt Enhancer and Style Randomizer is rejected by OpenRouter (401 "User not found"), so it is skipped with a note to paste the current key. A rejected key anywhere now says it was probably deleted or is from another account; a 402 says the credit has run out

### v2.26.0
- **Premise + Style → a full prompt, looking at the picture.** Ticking 🪄 AI Rewriter now also shows a **Premise** line (what happens, e.g. *they get into a fist fight in the snow*) and a **Style** box, plus **🎬 Write Prompt**, which writes the whole MiniMax H3 prompt (action beats, camera, dialogue, sound) into the prompt box for review. With **👁 Use picture** on, the selected image goes along, so the model sees who is in it and where (Santa on the left, the green creature on the right) and writes about them instead of guessing. The picture is shrunk to 1024 px JPEG before sending
- **Style presets you can grow.** Ten built-in styles (live-action cinematic, action movie, slapstick, 3D animated, anime, claymation, horror, documentary, music video, 1980s VHS); a style you type is added to the top of the list the first time you use it; **Remove Style** takes one out. Premise, style and both ticks are remembered
- **Fresh prompt per image.** With several images selected and a premise filled in, **Create** writes a new prompt for *each* image (same premise and style, looking at that image) and queues each one as soon as its prompt is ready, so the first video renders while the next prompt is being written. The button reads *Writing prompt 2/5…* meanwhile and **■ Stop Writing** ends it after the current one; an error (no key, rate limit, model can't see pictures) stops the batch and says why. Untick it to queue every image with the prompt in the box, as before
- **More AI providers, including free ones.** Settings → AI Prompt Rewriter has a **Provider** choice: LM Studio (local, as before), **OpenRouter** (lists only the free models), **Google Gemini**, **Groq** and **Anthropic**. Each provider keeps its own **Model** and **Vision model** (used when a picture is attached; blank = the Model). **Fetch Models** marks the models that can see pictures with 👁 — LM Studio says which of its models are vision models, OpenRouter reports what each model takes in (music generators such as Lyria are left out). The provider code is a copy of Prompt Enhancer's `providers.py`, extended with picture support (`llm_providers.py`)
- **API keys stay out of the settings file.** They go in `api_keys.json` next to the app beside the RunPod key (gitignored, never copied with the settings). **Copy Keys from Other Apps** fills blank keys from Prompt Enhancer's and Style Randomizer's saved settings
- The 🪄 ✨ Rewrite button (rough idea → prompt) also sends the picture when *Use picture* is on, and works with every provider

### v2.25.1
- **Fix: pods can be moved anywhere in the pod order.** Settings → RunPod's pod list was locked into card groups: ▲ on a pod could not take it past a pod with a different card (e.g. the only RTX 6000 Ada stuck at the bottom under the A100s), and a stopped pod could never go above a running one with the same card. The button silently did nothing. Now ▲▼ move any pod to any row, and the chain tries the pods in exactly that order
- **GPU priority now sorts instead of locking.** Moving a card in the GPU priority list re-sorts the pod list by card (hand order kept within each card); after that every pod can still be moved freely. GPU priority also decides where a pod the saved order has never seen (new or rebuilt) goes: right after the last pod with the same card
- A pod that is already running is still reused before any pod is started; it is just no longer pulled to the top of the list

### v2.25.0
- **Right-click → 🎬 insert a scene tag.** The prompt editor's context menu (Undo / Cut / Copy / Paste…) now ends with a Scenes submenu listing every tag in the library with its scene count. Pick one and `{{tag}}` goes in at the caret — or, with text selected, **replaces the selection**. The selected text is not lost: it is saved as a scene of that tag (skipped if the tag already has one with the same text) and made the current scene, so the prompt still sends exactly what it did before, only now through the marker. **＋ New tag…** asks for a name, creates the tag and does the same, so a shot you just wrote becomes scene 1 of a new tag in one step. Same menu in the ⤢ Expand window

### v2.24.0
- **Scenes loop and a multi-select walks the scene list.** With **Next scene after each video** (was *Next scene after Create*) on, every queued video takes the scene that is current at that moment and the strip steps on before the next one, so selecting 20 images with 5 scenes for `{{fighting}}` queues them as scenes 1-5, 1-5, 1-5, 1-5 (one select, one Create). A batch used to send the same scene to every selected image and step once afterwards
- **Never stops at the end.** Once every scene has been used the ✓ marks clear and a new pass starts: *In order* goes from the last scene back to the first; *Shuffle (no repeats)* picks any scene but the one just used and again avoids repeats within the new pass. The *All scenes used* pop-up and the **↺ Reset used** button on the strip are gone (the 🎬 Scenes… dialog keeps **↺ Clear ✓ used marks** for starting a pass over by hand)
- The log now lists which scene each queued video got, e.g. `Scenes: {{fighting}} used scenes 4, 5, 1, 2 of 5 (looped back to the start); next is 3`

### v2.23.0
- **Search box on the Image → Video grid.** It sits on the Sort / Show all row and filters the thumbnails by the name shown under them, which includes the subfolder (`Living Room\Kissing_73025_808p.png`). Every word you type must appear somewhere in the name, in any order and any case: `living 808` or `christmas 440`. Filtering waits 150 ms after the last key so thousands of tiles don't re-filter on every letter
- Works with **Show all** / the finished-source hiding instead of fighting it: one visibility check (`MediaBrowser._mark_processed`) decides each tile, shown only if it matches the search *and* isn't hidden as done. The search keeps applying through Refresh / F5, sort changes and new results; the reselect-after-refresh no longer brings back a tile the search hides
- A selected tile that the search hides is deselected, so Create / Space can't queue a picture that's off screen
- Status line adds the match count: `2453 images · 168 done hidden · 42 match "living" · 1 selected`
- **Ctrl+F** jumps to the search box on the tab you're on (Image grid search, or the Library's filename filter); **Esc** in either box clears it. The search is not saved, so the grid always opens unfiltered
- **Library filename filter** now uses the same rule: every word must appear, any order (it used to need the exact phrase)
- **Fix: thumbnail caches in subfolders showed up as images.** The image scan skipped only the top-level `thumbnails` folder, so a subfolder's own cache (e.g. `Beach House\thumbnails\…`, made by the Chain Automator or the video loader) was listed as source pictures. Any folder named `thumbnails` is now skipped, the same as the video scan

### v2.22.1
- **Model sync no longer re-uploads files RunPod can't take.** RunPod's S3 joins a multipart upload's parts before it answers, and its proxy gives up after ~100 s (HTTP 524), throwing the half-joined file away. For a big file (measured: 21 GB, in 8 MB or 90 MB parts) that happens every time, so the old 6 retries re-sent the whole file for nothing. Now a 524/504 on the final step gets a 60 s check for a late landing, then the file is reported with how to put it on the pod directly (download it on the pod). Other upload errors keep the normal retries. Ported from AI Image Studio v3.3.4
- **Icon-only buttons now have a short text label.** Buttons that showed only a symbol (↻, …, 🎲, 🗑 and so on) now read e.g. "↻ Refresh" or "Browse" in regular-weight, regular-size text; their fixed widths were dropped so they size to their label. Covers: ↻ Refresh, 🎲 Random, Browse, 📂 Open, 🗑 Delete, and the video player's ⏸ Pause / ▶ Play, ■ Stop, ⛶ Full screen, ⏮ Prev, ⏭ Next.

### v2.22.0
- **Removed the Video → Extend tab.** The app now makes single videos only (Image → Video and Text → Video, plus the Library); extending is the ComfyUI Chain Automator's job. Gone with the tab: the video picker and **Videos** folder setting, the *Video input* mode and *Append the new clip* options, ffmpeg stitching, source-size and codec matching, `_EXT` / `_extended` output names, **Send to Library** / **Hide** / **Unhide** / **Hide short clips** (`extend_marks.py`), and the Library's **Send to Extend** button
- Existing history and favorites keep working: entries saved by earlier versions still match the same run made now, so no duplicate rows and no lost stars. Videos you made by extending stay in the Library with their prompt and settings; **Reuse Settings** on one of them explains that extending was removed
- Your workflows, videos and settings files are not changed. Leftover extend settings in the config and `extend_hidden.json` are simply ignored
- **The EXE is now a one-folder build** (`ComfyUI_Video_Creator.exe` + `_internal\`) so it starts faster. Same folder and file name, so existing shortcuts still work. `build_exe.py` now keeps the previous EXE and `_internal` as timestamped `.bak` names on every deploy, and asks you to close the app if it is running

### v2.21.5
- **Arrow keys skip 2 seconds in the built-in video player.** **→** jumps 2 s forward, **←** jumps 2 s back (clamped to the start/end of the clip), also while the video is full-screen. These keys used to switch to the previous/next clip in a playlist; that moved to **Page Up / Page Down** (the ⏮ ⏭ buttons are unchanged)

### v2.21.4
- **Instant feedback after clicking Run / Extend.** On RunPod the app first compares the workflow's model files with the pod, which can take a minute or two — during that time the old yellow **DONE** bar stayed on screen and the app looked frozen. Now, as soon as you click, the bar switches to the animated busy state with "Preparing — checking models on the pod before starting…" and the same line is written to the log (once per batch, so a multi-select doesn't repeat it). Skipped when a run is already in progress, so a running job's bar is never disturbed

### v2.21.3
- **Queued sources are tagged on the thumbnails.** On Image → Video (and Video → Extend) every picture that is running or waiting in the queue now carries a badge in its top-left corner: a green **▶ RUNNING** for the active run and amber **#1, #2, #3…** for the waiting ones, in queue order. The badges follow the queue as it changes (a run finishes, you reorder, remove or clear in the Queue window), and a source queued twice shows both positions

### v2.21.2
- **The seed a video was actually made with is now saved.** A run on *Random* used to be recorded as just "Seed: random" — the real number only appeared in the run log. Each finished run now writes the seed it used into the workflow's `.prompt_history.json`, per result file (new `seeds` map, next to `sources`). The Library details show it (`Seed: 123456789 (random — this is the one this file got)`), the Prompt History dialog lists it beside each result file, and typing a seed number into the history filter finds the run. To compare other videos on the same seed, set Seed to *Fixed* and enter that number
  - The history row itself still says "Seed random" for a random run, so several runs of one prompt keep sharing one row
  - Random seeds are now drawn from 0 – 2,147,483,647 (was 0 – 4,294,967,295): the Seed box cannot hold anything larger, so about half of all random seeds could not have been re-entered
  - Videos made before this version have no recorded seed and still show "Seed: random"

### v2.21.1
- **Any key or click stops the alert sound.** The sound is there to call you in from another room; once you are at the desk it has done its job. While an alert is playing, pressing any key or clicking anywhere in the app silences it immediately (the key or click still does what it normally does — Space on a thumbnail still queues the run). Qt only sees input while the app has focus, so from another program the first click on the Video Creator window is what stops it

### v2.21.0
- **🧹 Clean up pod folders… (Settings → Models).** One button empties the two folders this app owns on the pod's network volume: `<Output prefix>VideoCreator/` (results — including the first-frame `.png` and `-audio.mp4` intermediates that *Delete results after download* never sees, because the app never downloads them) and `<Input prefix>VideoCreator/` (every source image / video uploaded for a run). It scans first, shows a per-folder count and size, and deletes only after you press **Delete**; a Cancel button stops after the file in flight. Other apps' folders in the bucket (`Merge/`, `image/`, …) and everything on this PC are never touched
  - Refuses to start while a run or model transfer is in progress (the pod is still reading the input folder)
  - Deletes one object per request (RunPod rejects bulk deletes) on a background thread with live progress, then removes the now-empty run folders deepest-first; the result is also written to every tab's log
  - New `s3_input_prefix` setting (default `runpod-slim/ComfyUI/input/`); the S3 client code shared with the per-run delete moved into `remote_cleanup.make_client()`

### v2.20.0
- **Space queues the selected thumbnail.** On the Image → Video and Video → Extend tabs, with exactly one thumbnail selected and the grid focused, Space does what the Create / Extend button does — so you can click or arrow from image to image and tap Space on each. With several selected, Space does nothing (use the button for multi-select); it also does nothing when the button would be disabled

### v2.19.1
- **🎬 Scenes… button moved onto the History / Reload / Save to workflow row** instead of a line of its own. The Scenes strip (◀ scene ▶, options, preview) now appears only when the prompt actually contains a `{{tag}}`, so a prompt without markers looks exactly as before

### v2.19.0
- **Scenes: swap one section of a prompt without leaving the app.** Replaces the round trip through Document Update Placeholder (pick snippet → copy → switch app → Paste from Clipboard → Create). Put `{{tag}}` markers in the prompt (e.g. `…in a {{bedroom}}, lit by {{lights}}…`); each tag has a list of scene snippets, and the one that is *current* is what the marker becomes in the run, in the queue view and in history. The rest of the prompt is untouched
  - **Scenes strip** under the prompt (Image, Video and Text tabs): one row per tag found in the prompt — ◀ / dropdown / ▶ with `n / total (k used)` — plus a one-line *Sends:* preview of the finished prompt. A tag with no scenes shows red with **＋ Add scenes…**
  - **Next scene after Create** (on by default): once a run is queued the current scene is marked used (✓) and every tag moves to its next unused scene, so the loop is: select the images for this scene → Create → select the next group → Create. **In order** or **Shuffle (no repeats)**; when every scene has been used it says so and stays put until **↺ Reset used**. Nothing advances if the repeat guard declined the run
  - **Create refuses to send a literal `{{tag}}`**: a marker with no scene stops the run with a message naming it
  - **🎬 Scenes…** manager: add/delete tags and snippets, optional name per snippet (list label only, never sent), **Import from Paste** (splits a numbered AI reply into named snippets), **Import Placeholder data.json** (merges tags and snippets, skips ones already present), reset used marks
  - One library for all tabs, saved on every change to `scenes.json` next to the config. New modules `scenes.py` (no Qt) and `scene_renderer.py` (copied from Document Update Placeholder's `renderer.py`); 11 tests in `test_scenes.py`
  - 💾 Save to workflow writes the finished text (the scene already filled in), not the marker, so the workflow file stays valid for other tools

### v2.18.2
- **Fix: images that already had a video stayed in the Image → Video picker.** "Finished" was decided only by the workflow's prompt-history file, and runs started from the Library's Reuse Settings were never written to it. The picker now reads the Library folder itself: a video named `<image name>_<workflow>_<stamp>.mp4` in the workflow's folder hides that image (Show all brings it back; deleting the video puts the image back). History still counts as a backup
- Runs started from Reuse Settings now record their result on the entry they were reused from (no new history row)

### v2.18.1
- **Alert sound plays inside the app.** MP3/OGG/FLAC/M4A alert sounds used to open your default media player window; they now play in-process through Qt Multimedia (the same engine as the built-in video player), so nothing external is launched

### v2.18.0
- **📋 Paste from Clipboard button on the prompt box.** Next to ⤢ Expand on every positive prompt (Image, Video and Text tabs): one click replaces the whole prompt with the text on the clipboard, so there is no more click-in / select-all / paste. If the clipboard has no text it tells you and leaves the prompt as it was. The negative prompt (one-line row) does not get the button

### v2.17.2
- **Fix: the Library folder's Browse button (…) opened your user folder instead of the Library folder.** With a workflow that has no runs yet, the Library points at that workflow's own folder, which did not exist yet, so the dialog gave up and started in your home folder. Browse now creates that folder first and opens in it; if it cannot be created (drive missing, no permission) it goes up the path to the nearest folder that does exist, and only uses the home folder when nothing on the path is reachable. The Image / Extend pickers' Browse and the folder pickers in Settings work the same way

### v2.17.1
- **Fix: the model upload/download progress was wrong for any file over 2 GB.** The progress signal carried the byte counts through a 32-bit integer, so an 18.03 GB upload showed "-1911 MB of 855 MB" and a bar stuck near 99%. The counts now arrive intact: real sizes ("9.02 GB of 18.03 GB"), a bar that matches, and a sensible MB/s and time left. The transfer itself was never affected - only the dialog

### v2.17.0
- **Video → Extend: keep track of one set of extensions at a time.** An extension with *Append* ticked saves two files — the short new clip (`…_EXT_<stamp>.mp4`) and the complete video (`…_extended_<stamp>.mp4`) — and both sat in the picker next to every source already extended. A new row under Sort / Show all:
  - **📚 Send to Library** — moves the selected video(s) (the complete ones you want to keep) into the Library folder, inside the active workflow's own folder (`<Library>/<workflow path>/`), after a confirm box listing them and the target. A file already under the Library folder is left alone. Name clashes get `_2`, `_3`; cached thumbnails are dropped and re-made in the new folder; a player showing one of them is closed first. The Library tab and the Extend list refresh, and because the video is now in that workflow's Library folder it counts as the workflow's result (so its source is hidden from the picker by the existing finished-source filter). Also in the right-click menu
  - **Hide** / **Unhide** — take the selected video(s) out of the Extend list by hand, or bring them back (select them with **Show all** ticked, then Unhide). **A source is hidden automatically the moment an extension of it finishes**, so what is left in the list is what you have not extended yet. Kept by file name in `extend_hidden.json` next to the config, so it survives a restart; deleting that file starts a fresh set. Hidden ones count in the `· N done hidden` status
  - **Hide short clips** (on by default, remembered as `extend_hide_clips`) — hides a short `…_EXT_<stamp>` clip when the matching `…_extended_<stamp>` file from the same run is in the same folder. A clip with no complete video beside it (*Append* off, or a failed stitch) is **never** hidden. The status line reads `4 videos · 1 done hidden · 1 short clip hidden`. Show all does not bring the short clips back; untick the box to see them
- Send to Extend (from the Library) still selects a hidden video by un-hiding it, as before
- New module `extend_marks.py` (no Qt): the hidden list and the short-clip matching

### v2.16.0
- **Each workflow has its own Library folder, and "done" is per workflow.** Before, an image counted as finished once *any* workflow had made a video from it, so after running it on workflow 1 it vanished from the picker and could not be tried on workflow 2. Now the Image and Extend pickers hide only the files **the workflow selected on that tab** has already turned into a video that is still in the Library. Switch workflow and the grid re-filters on the spot; the same image stays available for workflow 2 until workflow 2 has made its own. Delete workflow 2's bad video and the image returns for workflow 2 only. "Show all" still shows everything
- **Videos are saved per workflow**: `<Output>/<workflow path without .json>/`, e.g. `Series 1/MiniMax_Makeout_On_Bed_Ext1.json` saves to `<Output>/Series 1/MiniMax_Makeout_On_Bed_Ext1/`. The whole relative path is used because the same file name exists in several workflow subfolders. Stitched extensions land beside their clip, and Library → Reuse Settings still saves back into the video's own folder. Settings → Folders → *Save each workflow's videos in its own folder inside Output* (on by default) turns it off
- **Library has a Workflow selector**: *All workflows*, *Unsorted* (loose in the Library folder) or one workflow's folder. **Follow the active workflow** (on by default) points it at whatever workflow is selected on the Image / Video / Text tab you are on, so you can compare an image against what that workflow already made; picking something else from the list turns following off. A workflow with no runs yet reads "No videos yet for this workflow"
- **🗂 Sort into workflow folders…** (Library → Actions) tidies videos saved loose before this: each workflow's prompt history names the videos it made, so every loose video can be matched to its workflow. It shows the plan first (count per folder, what stays put — videos no history names, claimed by two workflows, or that would overwrite a file) and only moves on Yes. Cached thumbnails travel with the videos, any open player is closed first, and a `_sorted_into_workflow_folders_<time>.txt` list of every move is written to the Library folder. Unmatched videos are left alone
- The Video → Extend picker now lists videos in subfolders too (it points at the Output folder, which now holds the workflow folders). Each folder keeps its own `thumbnails` cache
- Loose videos in the Library root still count as finished for the workflow whose history names them, so nothing reappears before you run the sort

### v2.15.0
- **Delete results from the pod volume once they are downloaded** (new `remote_cleanup.py`). ComfyUI never removes its finished videos from `<ComfyUI>/output` on the network volume, and the volume is billed per GB, so every run left a clip behind. New **Settings → Models → Pod volume cleanup** box: *Delete results from the pod volume after they are downloaded* (**off by default**) and *Output prefix* (default `runpod-slim/ComfyUI/output/`, the output folder inside the bucket). Uses the same S3 connection as model sync
- Safety rules: a file is deleted only if the object is on the volume, the local copy is not empty, and **the local size equals the volume's size** — a truncated download keeps the pod copy and logs why. Only real `output` files (never `temp`/preview), and a path with `..` is refused. After the last file in a run's folder goes, the empty `VideoCreator/<run>` folder is removed too (RunPod leaves directory nodes behind, so it is pruned bottom-up, and only after a listing shows nothing under it). RunPod mode only; a failed cleanup is logged (`Deleted … from the pod volume` / `Pod cleanup: kept …`) and never fails the run. Single-object deletes, because RunPod's bulk delete answers 307

### v2.14.1
- **The video player loads the whole clip into memory before playing it**, so the first play no longer skips and pauses. Streaming an MP4 straight off disk makes the decoder seek between the index and the audio/video chunks; on a hard drive or a just-written file that stutters until the OS has cached it. The player now reads the file sequentially on a background thread (shows "Loading…"), then plays from RAM, and reads the next clip in a playlist while the current one plays so the changeover is smooth too. Files over 1 GB or unreadable ones fall back to streaming. Playing from memory also means the player no longer holds the video file open

### v2.14.0
- **Prompt History: select many rows and Archive (or Delete) them in one go.** Ctrl-click, Shift-click, drag, or Ctrl+A in the list. The buttons follow the selection and say how many: **Archive (12)**, **Delete (12)**. On the Archived tab the same button reads **Unarchive (N)** and brings them all back. The count line shows `N selected`, and after a bulk action the cursor stays where the removed rows were so you can keep working down the list
- **The tick boxes are gone.** They were the old one-at-a-time archive toggle (ticked = shown, unticked = archived) and in practice would not take a click. Archive / Unarchive on the buttons does the same job for one row or a hundred. Use prompt, Use prompt + settings and Favorite still need exactly one row and grey out otherwise
- Bulk Archive/Delete read and write each history file once per action (`set_entries_flag`, `delete_entries`), not once per row

### v2.13.3
- **The sync now tells you what it is doing.** When a model exists on the pod but not on this PC you get a **Model missing locally** box naming each file and its size, saying plainly that the pod run can start without it and that the download is only for running the workflow on local ComfyUI, with **Download, then run** / **Run on the pod without downloading** (default) / Cancel. "Run on the pod" is remembered for the session. Settings → Models → *Always download pod-only models without asking* skips the box
- **Progress dialog says the direction and destination** — `↓ Downloading to this PC — text encoder: text_encoders/…` or `↑ Uploading to the pod — …` — with bytes done of total, **MB/s and time remaining** (rate restarts per file and per retry so a retry is obvious), file N of M, and a note that Cancel stops the transfer now. The window title follows suit (Downloading models to this PC / Uploading models to the pod / Syncing models — N up, M down)
- Downloads the user just agreed to start straight away instead of going through a second "Sync models?" box

### v2.13.2
- **Fixed: a model that exists only on the pod was being downloaded to this PC before every run — and Cancel didn't stop it.** The Flux2 workflows name a 35.58 GB text encoder that lives only on the volume; the sync dutifully started pulling it down, the Cancel button only took effect *after* the current file, and every retry (or re-launch) started the same download again from zero — which looked like "the same file over and over, never the same size"
  - **Downloads are now opt-in** (Settings → Models → *Download pod-only models to this PC as well*, off by default). A pod run only needs the file on the pod, so pod-only files are logged (`N file(s) exist only on the pod (size) — the run uses them there`) and the run starts; uploads of files the pod lacks still happen as before
  - **Cancel aborts the file in flight**, up or down, within a few seconds (the progress callback raises inside boto3; verified it leaves no `.part` file, no stray object and no open multipart upload). Closing the app does the same
  - The progress dialog says when a retry has restarted a file from zero (`attempt 2 of 6 — restarted from 0`)
  - Every model check / sync line is now also written to `video_creator_run.log` (prefixed `SYNC`), so there is a record after the fact
  - Verified against the live volume from this PC: a 20 MB and a 300 MB upload (incl. a name with spaces), a 307 MB download, and cancel-mid-file in both directions, all behave; the pod reports the exact size immediately after each transfer

### v2.13.1
- **Taskbar icon set explicitly.** The title bar / thumbnail showed the red play icon but the taskbar button could sit on a generic icon. After the window is shown the `.ico` is now also pushed straight to it with Win32 `WM_SETICON` (16 px small + 32 px big) in addition to Qt's `setWindowIcon`. EXE not rebuilt yet

### v2.13.0
- **Model check & sync before every RunPod run (Settings → Models).** Grown from the Chain Automator's LoRA check, but for *every* model file a workflow names — checkpoints, diffusion models (`unet_name`), VAEs, text encoders (`clip_name*`), CLIP vision, upscalers, ControlNets and LoRAs, keyed by the loader's input name with the class type breaking ties (`CLIPVisionLoader.clip_name` → `clip_vision`, `UpscaleModelLoader.model_name` → `upscale_models`) — and in **both directions**: a file that is local but not on the pod volume is uploaded, one that is on the volume but not local is downloaded into the local models folder, and a file on neither side is reported. The run starts by itself once every copy has been verified by size. New module `model_sync.py`; the pod volume is read through RunPod's S3 API with the same profile / endpoint / quirks as the S3 Browser and the Chain Automator (1800 s read timeout for the server-side multipart merge, 6 retries with backoff, "already landed" check, `.part` download then rename)
  - **What you see:** a `Sync models with the pod?` box listing each file with its folder and size (↑ upload, ↓ download, ✗ nowhere) and the total to move, with **Sync, then run** / **Run without syncing** / **Cancel**; then a progress dialog (file N of M, MB done of total, Cancel after the current file). Everything is echoed to the tab's log. If the volume can't be listed you're asked whether to run anyway rather than being blocked
  - **Multi-select friendly:** requests that arrive together (one per selected image) are held and checked in one pass against one listing, and the pod listings are cached for two minutes, so a 20-image queue costs one check, not twenty. A check against 66 distinct model refs across all 97 workflows takes about 1.5 s
  - **Local lookup is direct**, not a recursive walk: the first version indexed the whole LoRA folder and took three minutes over the share. Each file is now looked up at its own path (both `diffusion_models/` and `unet/`, `text_encoders/` and `clip/`, since ComfyUI treats them as aliases and an install may have either), and only its parent folder is listed to confirm the spelling — the Linux pod is case-sensitive where Windows is not
  - **Local models folder** = Settings → Models → Models folder, or, blank, the parent of the LoRAs folder. ComfyUI's `extra_model_paths.yaml` is not read; point Models folder at that root if your models live elsewhere
  - A transfer counts as "busy", so the pod's idle stop and spend-limit stop wait for it like a run; closing the app cancels a transfer after the current file
  - Settings gains a **Models** tab: enable toggle, Models folder, AWS profile / endpoint / region / bucket / models prefix, **Import from S3 Browser config…** and **Test connection** (lists the pod's model folders and shows the local root it resolved). Config keys `model_check_enabled`, `models_dir`, `s3_profile_name`, `s3_region`, `s3_endpoint_url`, `s3_bucket_name`, `s3_models_prefix`
  - **Build:** boto3/botocore are no longer excluded from the EXE (they were, to keep it small); the EXE grows by roughly 15 MB

### v2.12.0
- **"Start another" falls back to the pod that's already running.** Choosing *start another* in the launch chooser sets the running pod(s) aside for the sweep. If nothing else could be started, the "No pods available" box now says which set-aside pod is still running (with its uptime and spend) and offers **Use <pod>** as the default button, so the app connects to it instead of being left with no pod until a restart. Keep Trying, Switch to Local and Close are unchanged, and the box reads as before when no set-aside pod is still up.
- **Alert sound when a queue finishes.** When 2 or more runs went through back to back and the last one finishes (DONE, nothing left queued), the Alert sound from Settings → RunPod plays — the same sound as "a pod is available" — and the log says `Queue finished (N runs) — alert sound played`. A single run keeps just the usual Windows beep. Respects the "Play alert sound" tick box.
- **Idle stop for RunPod (Settings → RunPod → Idle stop, 10-minute steps, off by default).** When the last run finishes and nothing is queued — the progress bar reads DONE — a countdown starts; if no new run starts before it runs out, the connected pod is stopped. Any new run cancels the countdown, and the next DONE starts it again. The header spend readout shows `idle, stops 03:40` while it counts, and the log says when it arms, cancels and fires. Meant for overnight queues that finish early on a slow GPU, so an expensive pod doesn't sit idle for hours. Applies to any connected pod (opt-in, like Yes on the quit prompt), and only while the app is running.
- **✚ New blank workflow on the Image → Video and Text → Video tabs.** A new button beside ⧉ Clone asks for a name and folder (same dialog as Clone) and creates a workflow from that tab's blank template, with every prompt (positive and negative) emptied, every LoRA switched off and no history, then selects it. LoRA nodes are never removed, so the graph stays valid: rgthree stack slots go to `None`, a single `lora_name` loader keeps its file at strength 0, and the MiniMax Turbo LoRA is left alone (the Turbo toggle owns it). The template file itself is never changed. New `blank_workflow()` in `workflow_tools.py`.
- **Settings → Prompts → New blank workflow** picks the template for each tab from the Workflows folder (`image_blank_template` / `text_blank_template`). With none set, ✚ New says where to set one; a template that has been deleted shows as `(missing)`.
- **Clearer "Stop the pod?" prompt on quit.** It now says the pod is still running and spells out each button: **Yes** stops the pod, then quits (GPU billing ends); **No** quits and leaves the pod running, which keeps billing until it is stopped in the RunPod console, and the pod can be reconnected at the next launch if it is still up. Cancel is unchanged (stay in the app).
- **The quit prompt now asks about any connected pod, not only one this app started.** Picking "use" on a pod in the launch chooser that the app didn't start (the Chain Automator, the console, or a different copy of the app such as the source `run.bat` vs the EXE, which keep separate session files) used to mean closing the app skipped the prompt and left the pod billing silently. Now Yes stops that pod too. The spend limit still never stops a pod the app didn't start on its own — that stays an explicit choice. "Stop pod on exit" in Settings still turns the prompt off entirely.

### v2.11.2
- **Fix: the prompt "Text size" box did nothing.** The dark theme stylesheet is set on the main window with a fixed `font-size: 10pt` for every widget, and a stylesheet font beats `setFont()`, so the prompt editors stayed at 10pt whatever the spin box said (the value was still saved). The size is now applied as a per-editor stylesheet rule, so the prompt boxes resize live as the value changes. The ⤢ Expand / ⤢ Edit pop-out had the same problem and now opens one point larger than the chosen size (minimum 11pt) as intended.

### v2.11.1
- **Fix: "finished" is now judged by the Library folder alone.** v2.11.0 also counted the Output and Archive folders, so pointing the Library at an empty folder still hid every source that had a video there. Now a source is hidden only when its result file sits in the folder the Library tab is showing — switch the Library to an empty folder and every thumbnail comes back (Image and Extend grids re-check the moment the Library folder changes, from the Library's Browse button or from Settings). Side effect: archiving a video moves it out of the Library, so its source reappears.

### v2.11.0
- **Selected count on every thumbnail grid.** The status line above the grid now reads `181 images · 3 selected` (Image, Extend and Library grids), so a multi-select can be checked at a glance without opening the run panel.
- **Finished sources are hidden on the Image and Extend grids; tick "Show all" to see everything.** A file counts as finished when a prompt-history entry records a result made from it *and* that result file is still in the Output, Library or Archive folder — delete a bad generation and its source reappears. The status line says how many are hidden (`· 57 done hidden`). The tick box is per grid and resets each launch. A grid re-hides as soon as a run finishes, and Send to Extend / Reuse Settings still select a hidden file by un-hiding it. Hidden tiles are never part of a selection (Ctrl+A skips them). The Library grid is unchanged. New module `processed.py` does the history scan (mtime-cached per sidecar).
- The Extend grid's long hint line moved to its own row so the Sort / Show all / status row keeps room.

### v2.10.0
- **Select several videos on the Video → Extend tab and Extend queues one run per video.** The video grid is multi-select now (Ctrl-click, Shift-click, Ctrl+A), exactly like the Image tab. With more than one selected the source line reads `Selected: 3 videos — …   (one run each, in this order)`, the button reads **▶ Extend 3 Videos**, and each run gets its own last-frame thumbnail in the queue view, its own repeat-guard check and (with Append ticked) its own stitch and size match. Runs queue in grid order, not click order; the log says `Queued 3 of 3 selected videos as separate runs`.
- **Fix: a single source set directly no longer leaves an old multi-selection behind.** Send to Extend and Reuse Settings set one source without going through the grid; if several files had been selected earlier, Create would still have queued all of them. Setting one source now resets the list.

### v2.9.0
- **Run Queue: ⤒ Move to Next.** Select any waiting run and press the new button (beside Move Up / Move Down) to jump it to the front, so it is the next thing ComfyUI starts after the current run — no more clicking Move Up 40 times. The run stays selected at position 1, and the button is disabled when it is already first. The running row is untouched.

### v2.8.1
- **Fix: favorites files showed up in the Workflow dropdown.** v2.8.0 added `<workflow>.prompt_favorites.json` beside each workflow, but the folder scanner only knew to skip the `.prompt_history.json` sidecar, so every favorites file was listed as if it were a workflow. Both sidecar suffixes are now held in one place (`SIDECAR_SUFFIXES` in `workflow_tools.py`) and the scanner, the dropdown and the new-workflow name check all use it; `prompt_history.py` imports the suffixes from there rather than keeping its own copy.

### v2.8.0
- **Favorites have their own file.** A starred prompt used to be a flag on its history row, so deleting that row — clearing out old prompts — took the favorite with it. Now ★ Favorite copies the prompt + settings into `<workflow>.prompt_favorites.json` beside the history sidecar, and the Favorites tab lists that file and nothing else. Delete on a history row never touches it; Delete on the Favorites tab (the button reads **Remove favorite** there) removes only the favorite. Archive and the tick box apply to history rows only.
- History rows still show ★ when a favorite with the same prompt and settings exists, and ★ Unfavorite on such a row removes the favorite. The All view still floats starred prompts to the top.
- Existing stars migrate on the first open: every `favorite: true` entry is copied into the favorites file (one per distinct prompt + settings) and the old flag is cleared from history.
- The favorites file records when each prompt was starred (`favorited`), shown at the top of its details.

### v2.7.1
- **Spend and balance readouts are solid light text with a status dot.** The header line (uptime, spend, limit, balance) used to be tinted dim/amber/red by state and sank into the dark background. Now the text is the normal light colour and a ● in front of it carries the state: green within the limit, amber past the warning fraction, red over the limit (amber while retrying a start). The Settings → RunPod balance line does the same: green dot, red under $20.

### v2.7.0
- **Account balance on the Settings → RunPod tab.** A line above the GPU/pod lists reads `Account balance $368.47  |  $2.14/hr  |  ~172h left`, fetched with the pod list (same API key; the REST API has no account endpoint, so this one call goes to RunPod's GraphQL API). The rate and the hours are account-wide — every running pod plus storage — not just the pod this app is using. Turns amber under $20.
- **Balance in the header too.** While a pod is in use the spend readout gains `| balance $368.47`, refreshed on the same once-a-minute poll, with the full account line in its tooltip. Fetched on a thread so the window never waits on it.
- CLI: `python runpod_api.py balance`.

### v2.6.2
- **History dialog: "Hidden" is now "Archived".** The tab, the Hide/Unhide button (now Archive/Unarchive), the tooltips and the Delete prompt all say archive. The sidecar still stores the flag as `hidden`, so nothing on disk changes and older entries read as before.

### v2.6.1
- **One prompt over several images is one history entry again, not one per image.** v2.6.0 made the source image part of the "don't repeat the last entry" rule, so Create over five selected images wrote five entries that differed only in a file name the list never shows. The rule is back to prompt + settings; each finished file's own source is recorded per result (`sources` on the entry), so nothing is lost.
- **Source and App lines dropped from the Prompt History dialog.** The dialog is about the prompt, and an entry can now stand for runs over several images. The Library's file details still show the source, looked up for the exact file on screen (per-result record first, then the entry-level source older sidecars wrote). Library → Reuse Settings on the Video → Extend tab uses the same per-file lookup.
- Sidecar entries written by older versions read fine: they lack `sources` and fall back to the entry's `source`.

### v2.6.0
- **Select several images on the Image → Video tab and Create queues one run per image.** The image grid is multi-select now (Ctrl-click, Shift-click, Ctrl+A). With more than one selected, the source line reads `Selected: 3 images — a.png, b.png, c.png   (one run each, in this order)`, the button reads **▶ Create 3 Videos**, and pressing it does exactly what picking each image and pressing Create would: one run per image, same prompt and settings, queued in grid order (the sort on screen, top-left to bottom-right, not click order). Each run gets its own history entry, its own repeat-guard check and its own queue-view thumbnail; the log says `Queued 3 of 3 selected images as separate runs`. One selected image behaves as before. The Video → Extend tab stays single-select.
- **Fix: a different image under the same prompt got folded into the previous history entry.** The sidecar's "don't append an exact repeat" rule compared prompt and settings but not the source, so running image B right after image A with the same prompt attached B's result to A's entry — and the Library then showed A as B's source. The source is part of the rule now. (Runs of the same image with the same prompt still share one entry, as before.)
- Verified headless with a real MainWindow over a temp folder of three images: single select queues one run; select-all queues three in A→Z order with three distinct fingerprints, three history entries and the right thumbnails; deselecting reverts label and button; the Video tab's grid is still single-select; an empty selection queues nothing. The v2.3–2.5 suites still pass.

### v2.5.0
- **Rename a LoRA or a workflow while the app runs and every dropdown follows.** The `↻ Folder` / `⇣ Server` buttons above the LoRA rows only ever refilled the tab they were pressed on; the shared list changed underneath the other two tabs, whose dropdowns kept the old names until their workflow was reloaded. Now a reload on any tab broadcasts to all three (`loras_changed`), each keeping what it had selected. The workflow `↻` does the same for the workflow dropdown on every tab.
- **A selected LoRA that is no longer in the list is flagged.** After a rename the dropdown still shows the old name (it is what the workflow file says, and a typed name is allowed), so it used to fail quietly at run time. Now the box gets a red edge and its tooltip says `⚠ "old.safetensors" is not in the LoRA list — renamed or removed? Pick its new name.` Picking any listed name clears it.
- **`↻ Lists` in the header, and F5 anywhere:** rescans everything that lists a folder or the server — the workflow dropdowns on all tabs, the LoRA list from the folder and (when a server URL is set) from the server, the Image and Video folders, and the Library — keeping selections and unsaved edits.
- Fix: changing the Workflows folder in Settings reloaded the Image and Video tabs' dropdowns but not the Text tab's.
- Verified headless with a real MainWindow over a temp folder: a LoRA renamed on disk shows under its new name on all three tabs after one `↻ Folder` press with the stale selection flagged on each; picking the new name clears the flag and reaches the run request; a renamed workflow file shows on all tabs after one `↻`; F5 runs with no server; a removed LoRA stays flagged.

### v2.4.4
- Chooser cells are centred, matching the headers — with only a few rows on show it reads better than mixed left/right alignment.

### v2.4.3
- **Chooser columns are character budgets now, and there is a row number.** v2.4.1/2 measured each column against its current text and still elided ("RTX PRO 6000 Black…", "2h 29…", "$2.…"), because the style's own cell margins weren't in the sum. Each column now has a fixed budget in characters — # 3, Pod 25, GPU 25, Up 10, $/hr 10, Spent 10, note 20 — converted to pixels in the real font plus the cell padding and margins, so a normal value never clips and a longer one elides with the full text in its tooltip. The pod name no longer stretches; the note column absorbs any spare width. Rows are numbered 1, 2, 3… in a first column.

### v2.4.2
- **White bar at the left of every cell on the chooser's selected row, gone.** The native Windows widget style paints its own rounded highlight frame per cell on a selected row, whatever the stylesheet says, and the light edge of that frame showed at every cell boundary. The table now uses the Fusion style, which paints exactly what the stylesheet describes, and the per-item focus frame is switched off too.

### v2.4.1
- **Pods-already-running chooser tidied.** The first live showing had the GPU column stretched across most of the width with the pod name, uptime and spend crammed and clipped at the edges. Now the pod name — whatever you called it in the console, so it can be long — takes all the spare width, and every other column is sized to its own widest text in the real font plus padding. Numbers are right-aligned, cells padded, no grid lines, one line per pod (an over-long name elides rather than wraps), rows uniform, the table exactly as tall as its rows (up to six), the selected row in the accent colour, and the dialog between 900 and 1300 px wide.
- The "didn't shut down cleanly" line on the first v2.4.0 launch was expected: the session file it read had been written by v2.3.0, before the left-running flag existed. From now on a pod left up on purpose gets the "You left … running" wording.

### v2.4.0
- **Launch shows what's running and asks, instead of silently grabbing a pod.** With the Chain Automator on one pod and Video Creator wanting another, the old launch check would quietly point this app at whichever pod was up. Now, when any pod on the account is running (and the app is in RunPod mode, or the running pod is the one this app had last time), a **RunPod — pods already running** dialog lists each one with live status — name, GPU, uptime, $/hr, spend so far — marking *this app's pod* and the *current connection*. Four choices:
  - **Use selected** (default; double-click a row does the same) connects to it. The pod this app started last time stays app-owned, so the stop-or-leave question comes back on exit; any other pod is treated as someone else's and never auto-stopped.
  - **Start another pod** leaves every running pod to whatever is using it and walks the usual chain for a stopped one. The running pods are excluded from that chain — and from every Keep-Trying sweep and header-button start for the rest of the session — so "start another" can't come back with the pod you said to leave alone.
  - **Stop selected** stops it on the spot (this app's session file is cleared if it was that pod), then the chooser comes back for whatever is still up, or the plain "start a pod?" prompt if nothing is.
  - **Skip** leaves everything alone; the header button starts a pod later.
  - In Local mode a foreign running pod is only logged, no dialog. When nothing is running, the "Start a RunPod pod?" prompt is unchanged.
- **Honest wording for a pod you chose to leave running.** Answering *No* to "Stop the pod?" on exit now records that choice in the session file, so the next launch opens with "You left tart_RTX_6000 4 running when you last quit." instead of claiming the app "didn't shut down cleanly". A real crash still says so.
- **Launch waits for a pod that is still reporting in.** RunPod flips a pod to RUNNING a few seconds before the container reports its GPU. A pod started moments before the app launched read as unhealthy, was skipped, and the app then offered to start *another* one. The launch check now gives such a pod the same 60 s grace the pod starter got in v2.1.1 (a small cancellable "waiting for its GPU to report" dialog), and only then decides. The zero-GPU trap (RUNNING with an empty GPU list) is still never offered.
- Verified headless against a scripted RunPod with 12 checks: left-running vs crash wording; Use / Start another / Stop / Skip; the stopped pod not being re-offered; a pending pod reporting in and being offered; one that never reports falling through to the start prompt; the zero-GPU pod; Local mode; a vanished session pod; and the start chain neither reusing nor restarting a skipped pod. Dialog layout checked with an offscreen grab at 900 px.

### v2.3.0
- **Average sampler step time, recorded per video.** The run time from v2.2.0 says how long the whole thing took, but most of that is denoising — the rest is model loading, VAE decode and saving — so the part worth comparing is the sampler. The worker now times the gap between consecutive progress events from the sampler nodes and stores three more numbers on the run's history entry: `sampler_steps` (steps run, summed over samplers, so a WAN hi/lo split counts both halves), `step_seconds` (the average per step) and `sampler_seconds` (steps × average — about how long the run spent denoising).
  - **Library detail pane:** the made-from line reads `⏱ generated in 12m 34s (render 11m 50s · 48 steps @ 3.2 s/step)`; the settings dump gains a `Sampler: 48 steps @ 3.2 s/step — about 2m 34s denoising` line. **History window** rows carry the same `⏱` text. The run log's closing line says `Done in 12m 34s (render 11m 50s, 48 steps @ 3.21 s/step)`.
  - Only sampler nodes count (`KSampler`, `KSamplerAdvanced`, `SamplerCustomAdvanced`, the WAN wrappers — any class with "sampler" in its name). ComfyUI now tags each progress event with the node that sent it, so progress from a tiled VAE decode or an API node polling its job is ignored rather than diluting the average. The first event of each sampler pass has no gap to measure (the time before it holds the model load), so an N-step pass is averaged over N−1 gaps; the step count is still N.
  - A run whose workflow has no sampler (the MiniMax H3 API node does its own denoising) records the run and render times as before and simply has no step figure. Entries from v2.2.0 and earlier show what they have.
- Verified offline: a 4-step pass behind a 20 s model load averages exactly the step time; a WAN hi/lo pair with tiled-decode progress between them counts 5 steps and ignores the tiles; an API-node-only run times nothing; a progress bar that resets starts a fresh gap; storage and both display strings round-trip through the history sidecar; v2.2.0 and older entries render unchanged.

### v2.2.0
- **Every video now records how long it took to make.** When a run finishes, the worker hands back two numbers with the output files and they are written onto the run's prompt-history entry next to the result names: `run_seconds` (the whole thing, from Create to the file on disk — upload, queue wait, render, download, stitch) and `render_seconds` (just the ComfyUI part, queued to finished). The gap between them is what the RunPod proxy round-trips cost.
  - **Library detail pane:** the "made from" line under the file info reads `MiniMax_Vid_Creator/MiniMax_Fighting.json  ·  2026-09-12 14:03:11  ·  ⏱ generated in 12m 34s (render 11m 50s)`, and the settings dump below it gains a `Generated in:` line after `Saved:`.
  - **History window:** each row ends with `⏱ 12m 34s (render 11m 50s)`.
  - The render part is left off when it isn't known or is the whole run anyway (a local server with nothing to upload). Entries made before this version have no timing and show nothing new — nothing to migrate. The Chain Automator shares these files and ignores keys it doesn't know.
  - The run log's closing line now says `Done in 12m 34s (render 11m 50s)`.
- `build_exe.py --no-deploy` builds the EXE and leaves it in `dist/` without touching the Apps folder — for a build made while the deployed app is busy running.
- Verified offline: timing written and read back through the history sidecar, the Library lookup by result name, both display strings, sub-minute and equal-render formatting, and entries with no timing (older ones, and runs that report none) left untouched.

### v2.1.1
- **Pod starter no longer rejects a good pod as "started with no GPU attached".** RunPod flips a pod's status to RUNNING a few seconds *before* the container reports in, and until it does the record's `runtime` block (uptime, ports, the attached-GPU list) is null. The health check read a missing block as "no GPU" and `wait_running` judged it on the very first RUNNING reading — so at 09:12 on 2026-09-12 the A100 pod was read RUNNING and stopped in the same second while its card was sitting right there in the console. Now `runpod_api.gpu_state()` tells four cases apart — `ok`, `pending` (RUNNING, no report yet), `none` (the zero-GPU trap: report present, GPU list empty, or `gpu.count` 0) and `off` — and `wait_running` gives a pending pod `RUNTIME_GRACE` (60 s from the first RUNNING reading) to report before giving up. The genuine zero-GPU trap is still rejected on the spot, and a pod that never reports is still stopped so it can't bill unnoticed. The 409 branch of `start_pod` and the header's periodic poll make the same distinction, so a pending pod is neither skipped nor "forgotten".
- Verified offline with a 16-check simulation of the RUNNING-before-runtime sequence (the 09:12 case, never-reports, zero-GPU, `gpu.count` 0, the EXITED grace chained with the new one, and both 409 outcomes), and live against the account by starting a stopped pod with the new wait and stopping it the moment its GPU was confirmed.

### v2.1.0
- **New ✍ Text → Video tab** — third tab, between Video → Extend and the Library. There is nothing to pick from, so there is no thumbnail browser: the run panel (and its prompt editor) takes the whole width. Pick a prompt-only workflow, write the prompt, **Create Video**. Everything the other tabs have works here unchanged — type-to-filter workflow dropdown and ⧉ Clone, ⤢ Expand, the 🪄 AI Rewriter (in T2VA mode, since there is no reference image), LoRA rows, seed / steps / megapixels / length, the Turbo toggle, prompt history with settings, the shared run queue with its repeat guard, the Results list and player.
  - **Output name box** where the other tabs show the selected source. A text-to-video clip has no source to be named after, so type one: `rain_walk` saves as `rain_walk_<workflow>_<timestamp>.mp4`; blank saves as `T2V_<workflow>_<timestamp>.mp4`. Remembered between runs, and part of the repeat check, so the same prompt under two names is two runs.
  - **Only prompt-only workflows run here.** One with a `LoadImage` / `LoadVideo` / folder-loader node is refused — the status line says why and Create stays disabled — because it would run against whatever file name is baked into that node (usually one the server doesn't have) and wouldn't be text-to-video anyway. The worker checks again, so nothing slips through the queue.
  - **Library → 🔁 Reuse Settings knows the tab.** Runs from here write `text_to_video: true` into their history entry, and the embedded-metadata fallback flags a graph with no loader node the same way, so a retry lands on the Text tab with the workflow, prompt and settings restored and saves back into the video's own folder. History rows and the detail pane say "text → video".
  - The queue view lists a text run as `(prompt only → <name>)` in the Source column with no start frame; the "next up" label under the buttons uses the same wording.
  - Config: `text_workflow`, `text_output_name`, `panel_split_text`.
- **Sample workflow** `MiniMax_Vid_Creator/MiniMax_T2V.json` added next to the other MiniMax templates in the Workflow_API folder (not part of this repo), derived from `MiniMax_Sandbox.json` in the same folder: the LoadImage → ImageScaleToTotalPixels → GetImageSize chain is dropped, `MiniMaxH3ImageToVideo`'s optional `first_frame` is left unwired (which is exactly what makes it T2VA), and its width/height now come from the ResolutionSelector that was already in the graph — so the Megapixels box and the selector's aspect ratio decide the frame size. Turbo LoRA, duration and the VHS h265 output are untouched.
- Verified headless against a mock ComfyUI server: 39 checks — workflow gating both ways, two runs (named and blank output name), the graph sent has no loader and no `first_frame`, history flags and result names, queue view with a source-less request, the repeat guard, Reuse Settings routing for text and image entries, the embedded-metadata fallback for both graph kinds, and an offscreen grab of the tab at 1640×960.

### v2.0.0
Two releases' worth of reorganisation — Settings moved to tabs in v1.8.0, and the prompt history becomes something you curate rather than scroll — so the major number moves.

- **The prompt history is now a complete record you curate, not a list you scroll.** History was append-only and all-or-nothing: every run ever made showed in one list, and the only way to shorten it was Delete, which threw the record away. The 📜 History window gains four tabs — **★ Favorites / Recent / All / Hidden** — and two per-entry flags that live in the sidecar file alongside the prompt.
  - **Every row has a tick box. Ticked means it shows; untick it and the entry moves to the Hidden tab.** Nothing leaves the file. The Hidden tab is the way back — tick it there and it returns. Delete still exists for genuinely unwanted entries and now says outright that Hide is the non-destructive option.
  - **★ Favorite** stars a prompt. Favorites are per **template** (the workflow JSON), which is where history already lives — one sidecar per workflow — so starring needs no new concept and works on entries the Chain Automator wrote too. *All templates* in the dropdown gives the cross-template view.
  - **Tab counts are live** (`★ Favorites (7) · Recent (100) · All (342) · Hidden (28)`) and respect the template, date and search filters, so they answer "how much is left after this filter" rather than just how big the file is.
  - **All** puts starred entries at the top, since it's the browse-everything view. **Recent** stays strictly newest-first and capped at 100 — it answers "what did I just run", which floating favourites into it would defeat.
  - The flags are plain `favorite` / `hidden` keys on the entry. The Chain Automator shares these files and ignores keys it doesn't know, and an entry without them reads as visible and unstarred — so nothing needs migrating and older entries just work.
  - Toggling re-reads the file before writing, so a run recorded while the window sat open isn't clobbered by a tick box.
- **The list preview now skips the boilerplate every run off a template shares.** An H3 prompt opens with a long fixed preamble — the reference clause, then the shot-1 framing — so all 58 rows of a template's history read *"For the target video, at 0.00 seconds…"* and the preview said nothing about which run it was. The dialog now works out the opener the rows on screen actually share and starts each preview after it. Measured on real history: 271 characters trimmed on `MiniMax_Fighting` (4 → 8 distinct previews) and 767 on `SexMissionary_after_MO_on_bed` (2 → 10). The prefix only has to be shared by a *majority*, so one hand-edited entry can't drag it back to nothing; rows that don't share it are left untrimmed.
- The history window's workflow dropdown is now labelled **Template**, matching how these files are actually used.

### v1.8.0
- **Pods are now tried by GPU model first: every RTX 6000 before any A100.** The chain used to walk a hand-dragged list of pod *ids*, which meant the preference died the moment a pod was rebuilt — a brand new RTX 6000 got appended to the bottom of the list, behind both A100s, because the order had never seen its id. Settings gains a **GPU priority** list above the pod list: rank the card models once and every pod on the better card is tried before any pod on the lesser one, no matter when it was created.
  - **The pod list below it is now the real chain order**, GPU priority already applied and numbered `1.` to `6.`, so what you see is exactly what the chain will do. Reordering the GPU list re-sorts it live.
  - **▲▼ on a pod moves it within its own card group.** Crossing a boundary is refused with a note pointing at the GPU list, rather than being silently undone on the next redraw.
  - **A running pod still leads its own group** — using it costs nothing to start and nothing to wait for — but running-ness no longer outranks the card. A running A100 does not jump ahead of a stopped RTX 6000; the pre-pass that adopts an already-warm pod walks this same order.
  - **Neither list is a whitelist.** A card model you haven't ranked sorts last, a pod the per-pod order has never seen sorts last within its group, and both cases are logged — but every pod on the account is always tried. A preference must never make hardware invisible, which was the v1.7.3 bug in a new guise.
  - The order is stored as `runpod_gpu_order`. Existing configs have none, so the chain behaves exactly as it did in v1.7.5 until you set one: open **Settings → RunPod**, drag your preferred card to the top, and press OK.
- **Settings is now tabbed — Server / Folders / RunPod / Prompts.** The two-column form had run out of room: adding the GPU list pushed it to 1171px tall, which does not fit a 1080p screen, and every row was squeezed into half the dialog's width. Each tab is only as tall as it needs to be and gets the full width, so the dialog is **1120×797** with 200px to spare.
  - The pod list shows **all six pods at once** with their name, GPU, datacenter and status untruncated — previously three rows and a horizontal scrollbar.
  - Folder paths are readable end to end instead of being cut off mid-path.
- **The pod list fills itself in when you open Settings.** It used to show bare pod ids like `1vp35krguwhra1` until you pressed Refresh — so you could not tell which row was which card, which made ordering by GPU impossible without a fetch first. The fetch now runs automatically on open, on a thread, so opening Settings never blocks on RunPod being reachable. With no API key it says so instead of showing ids.

### v1.7.5
- **Fixed: a source file with `..` in its name generated fine but could never be downloaded.** ComfyUI's `/view` endpoint refuses any filename containing `..` with a 400 — its directory-traversal guard — and rejects it *before* looking for the file. A starting image called `Married... with Children (TV Series 1987-1997).png` therefore produced a perfectly good video on the server that the app could not fetch, failing the run at the very last step after paying for the whole generation. Output names now collapse runs of dots to one (`Married._with_Children_…`); single dots like `v1.2.3_clip` are untouched, since only consecutive ones are refused.
  - Leading and trailing dots are stripped too: Windows silently drops a trailing dot when saving, which would leave the downloaded file's name disagreeing with the one the server reported.
  - Verified against a live pod: the offending name returns 400, the sanitized name returns 404 (accepted, file simply absent).

### v1.7.4
- **The header now shows how much time you have left, not just what you've spent.** With a spend limit set it reads `2h 17m  |  $4.80 / $10.00  |  4h 41m left`, amber at 80% and red at the limit. Hovering gives the hourly rate, roughly what time the limit will be reached, and a reminder that storage bills separately and isn't counted.
- **Spend now tracks the pod you're connected to, not only one the app started.** Previously a pod started by hand in the RunPod console showed no counter at all, because the header only followed pods the app had launched itself.
- **A pod started outside the app is picked up on launch** — including switching the connection to it. If the configured URL points at a pod that's now stopped but another pod is running, the app finds it and repoints the RunPod URL, instead of asking to start a third one. Only one pod runs at a time, so the running one is unambiguously the one in use.
- **Pods the app didn't start are never stopped automatically.** Adopting one records it as unowned: exit won't stop it, crash recovery won't offer to, and hitting the spend limit blocks new runs and warns rather than handing your machine back to the pool. The manual Stop Pod button still works — that's an explicit choice.

### v1.7.3
- **Fixed: a pod created after the priority order was saved was never tried.** The saved order was acting as a whitelist — any pod not in it was skipped entirely, so a brand new pod stayed invisible to the chain until someone happened to press Refresh in Settings. The order is now a *preference*: pods missing from it are appended and tried last (running ones first), so nothing on the account is ever silently ignored. Reordering in Settings still works exactly as before.

### v1.7.2
- **Fixed: a pod that was perfectly able to start got reported as unavailable.** RunPod accepts the start action *before* the pod leaves `EXITED`, so polling its status immediately read the old state — and `EXITED` was in the terminal-failure list. The chain abandoned the pod on its very first poll, while RunPod carried on booting it, which is why the same pod turned up running and "available" in the console moments later. A just-started pod is now given a 30-second grace period before an `EXITED` reading is believed. `ERROR`, `TERMINATED` and the zero-GPU check are unchanged and still reject immediately.
- **Fixed: a pod could be left running and billing.** If a pod came up with its GPU but ComfyUI never answered within the readiness window, the chain moved to the next candidate without stopping it. It is now stopped before moving on.
- **Pod chain progress is now written to `runpod_pod.log`** next to the app, timestamped and trimmed to the last 2000 lines. Previously it existed only in the on-screen log, so an intermittent failure left nothing to investigate afterwards.
- Confirmed RunPod's real capacity wording for a pinned resume: `There are not enough free GPUs on the host machine to start this pod.` — which is classified as "try the next pod", not as an error.

### v1.7.1
- **"Keep trying" when every pod is busy.** All five pods being unavailable is common — they're pinned to specific machines, so you're waiting for one particular card to free up rather than drawing from a pool. The "no pods available" dialog now offers **Keep Trying**, which re-sweeps the whole pod list on an interval until one comes up or the window expires (defaults: every **10 minutes** for **2 hours**, both configurable). The header shows `retrying — next 21:40, until 23:10` and the button becomes **Stop Retrying**.
  - **Alert sound**, ported from the Chain Automator: pick any `.wav` (played inline via `winsound`) or other audio file (handed to the shell), with a Test button. It plays both when a pod is found and when the window expires, so you know the answer from the next room either way — the header and log say which.
  - When a retry succeeds the window **raises and takes focus**, because the pod is billing from that moment.
  - Retry sweeps are silent: no modal dialog every 10 minutes, and the "none available" prompt is not re-asked mid-retry.
  - A key or rate-limit error **stops** the retry rather than repeating the same failure every interval.
  - The retry prompt states what your spend limit will do, and **warns explicitly when no limit is set** — a pod found at 2am with no limit runs until you notice.

### v1.7.0
- **Start and stop your RunPod pod from inside the app.** Previously the pod had to be woken by hand in the RunPod console before the app was any use in RunPod mode. Now the app talks to RunPod's control plane directly (REST v2, plain `requests` — no new dependency and no change to the build): on launch it offers to start a pod, tries your pods **in priority order**, and uses the first one that actually comes up, writing the proxy URL into the config itself. Only *existing* pods are ever started — nothing is created or terminated, since pods are built and approved by hand.
  - **A resume that "succeeds" isn't necessarily usable.** RunPod pins a stopped pod to the one physical machine it was created on. If that machine's GPU was rented out while the pod was stopped, RunPod starts the pod anyway **with no GPU at all** as a data-recovery mode: HTTP 200, status RUNNING, proxy URL up, ComfyUI answering — and billing the whole time while everything crawls on CPU. A pod is only accepted when `status == RUNNING` **and** `gpu.count >= 1` **and** `runtime.gpus` is non-empty; anything else is stopped immediately and the next candidate tried. This is the common failure, not an edge case.
  - **"No pods available" is a normal outcome.** Five stopped pods are five specific machines, not five draws from a pool, so all of them can be busy at once. When the chain is exhausted you're offered a switch to Local rather than shown an error.
  - **Only an unusable API key or a rate limit stops the chain.** Everything else is treated as "this pod can't run right now" and moves to the next candidate. The `POST /pods/{id}/action` request carries no variable parameters, so a `400` there cannot mean "you sent something malformed" — it means capacity, whatever wording RunPod happens to use. A `404` likewise only says *that* pod is gone, not the other four.
  - Progress is logged as `[2/5] trying …` so you can watch it work down the list, and when every pod fails the dialog carries a per-pod breakdown of exactly why each one was rejected.
  - **Double-click a pod in the Settings list** to point the RunPod URL straight at it (the proxy URL is derived from the pod id, so this needs no network call) and switch the mode across.
  - **Live spend readout in the header** — `2h 17m  |  $4.80` — with an optional **session spend limit**. At 80% it warns; at 100% it blocks new runs, lets the current generation finish, then stops the pod. Compute only (storage bills separately), and it needs the app running to act, so it's a safety net rather than a hard cap.
  - **Auto-stop on exit**, and a **crash-recovery check**: the pod the app started is recorded next to the EXE, so if the app dies without its close handler, the next launch spots the still-running pod and offers to stop it.
  - Settings gains a **RunPod pod control** group — fetch your pods, drag them into preference order, set the spend limit, and test the API key (which correctly distinguishes "RunPod is down" from "your key is rejected").
  - The API key lives in `api_keys.json` next to the app, **not** in `video_creator_config.json` — that file gets copied around on every deploy. `RUNPOD_API_KEY` in the environment overrides it.

### v1.6.8
- **Queue view: settings column dropped, prompt widened.** The seed/steps/megapixels/LoRAs column was taking a third of the width to show what's rarely the thing you're scanning for, so it moved to the row's hover tooltip. The prompt column takes that space and now **wraps to three lines** instead of being cut off after one — the thumbnail already makes each row tall enough, and an H3 prompt's opening clause often doesn't say which take it is. Full prompt still on hover.

### v1.6.7
- **The queue view now shows the frame each run starts from.** Reusing one prompt across a batch of different starting images made every text column on those rows read identically — same workflow, same prompt, same settings — so the only thing telling them apart was a filename. Each row now carries a 112×63 thumbnail of its actual starting frame: the source image for an Image → Video run, the source video's **last** frame (where the extension picks up) for a Video → Extend run.
  - Video frames come from the same `<folder>/thumbnails/<name>_last.jpg` cache the Extend grid already builds for the tile you clicked, so queueing a run never shells out to ffmpeg and never stalls the button press. If no cached frame exists (a source outside the browsed folder, or a folder that can't be written to), the cell is simply left blank.
  - Decoded thumbnails are cached per file+mtime, since every queue change rebuilds all the rows.
  - The queue window opens taller (1240×640) to fit about five thumbnail rows, still sized for a 1080p screen.

### v1.6.6
- **The run queue is now visible.** Both tabs share one queue — ComfyUI runs a single prompt at a time — and switching between Image → Video and Video → Extend while stacking runs up made "⏳ 3 queued behind this run" useless for answering the only question that matters: *is the thing I'm about to click already in there?* A new **📋 View Queue** button next to the count opens a live, non-modal list of the queue: the run in progress on top (amber), then every waiting run in the order it will go, each with its **tab, workflow, source file, settings** (seed / steps / megapixels / LoRAs / length) **and prompt**, with the full text on hover.
  - **Rows can be reordered (↑ / ↓), removed individually, or cleared all at once** — previously the only option was blowing away the entire queue. The running row can't be touched from here; cancel it from the tab that owns it, where its log and progress bar are.
  - **Queueing a duplicate now asks first.** Pressing Create/Extend for a run that matches one already running or waiting — same workflow, source, prompt, LoRAs, seed, steps, megapixels, length, input mode and Turbo setting — pops a confirmation naming the match ("queue position 2") instead of silently spending the full render time (and RunPod minutes) generating a video that's already coming. The message says whether the seed is random (result will differ) or fixed (the very same video). The check runs *before* the prompt-history entry is written, so backing out leaves no trace.
  - The inline queue label now names the next run up (`⏳ 3 queued behind this run — next: portrait_01.png (MiniMax_H3)`), and its hover tooltip lists the whole queue in order.
  - Queue log lines carry the full run description now (`Queued #2 — Video → Extend | WAN_Extend | clip_0042.mp4 | Seed: 12345 ...`) instead of just a count.

### v1.6.5
- **Library "Produced by" now falls back to the video's own embedded metadata** when no history entry names the file — which is always true for a video made via Reuse Settings, since those retries deliberately skip history logging. VHS_VideoCombine bakes the exact ComfyUI API prompt it ran into the mp4 itself; the Library now reads that directly out of the file (no ffmpeg/ffprobe needed) and runs it through the same workflow analyzer used to build the run panels, so you get the positive prompt, seed, steps, megapixels, length, and LoRAs (name + strength) even with no history entry at all.

### v1.6.4
- **LoRA picker dropdowns no longer eat the panel's scroll wheel.** Scrolling over a LoRA dropdown while it wasn't focused used to silently change the selected LoRA instead of scrolling the Options + LoRAs panel underneath it. The scroll wheel now only changes the value when you've actually clicked into the box first.
- **Restored the dropdown arrow** on every combo box — a themed `QComboBox::drop-down` with no `down-arrow` rule was rendering with no visible arrow at all, so it didn't read as a dropdown. Added the small CSS-triangle arrow already used in other apps in the repo (e.g. File Rename Mover).
- **LoRA list status now shows both sources at once** — "N from folder   ·   M from server" — instead of the folder count disappearing the moment you fetch from the server (and vice versa).

### v1.6.3
- **Library: Reuse Settings** — a video that didn't come out right no longer means hunting down the source image, copying the prompt by hand, and reselecting every LoRA/seed/step. Selecting a video with a linked history entry enables a new "🔁 Reuse Settings" button that switches to the tab it was made on (Image → Video or Video → Extend), reloads that workflow, prompt, LoRAs, seed, steps, megapixels and length — leaving you to tweak the prompt and press Create/Extend yourself.
  - **Image → Video runs never re-hunt for the original source image.** The image an I2V run started from is often a temp/staged upload that's long gone by the time you review the result, so its recorded filename is never trustworthy. Instead, the finished video's own first frame is extracted via ffmpeg into a temp cache and used as the starting image — guaranteed to exist and guaranteed to match. The extracted frame is shown as a small preview thumbnail next to the source label (new for any image selection, not just reuse) so you can see exactly what's about to run. The temp frame is named with the same `_base_stem()` stripping the Extend chain already uses (peels off the prior run's `_<workflow>_<timestamp>`), so the retry's output name comes back clean instead of doubling up.
  - **Video → Extend runs** still need the real source video (a single frame can't stand in for it), so its recorded filename is looked up in the current Video folder; if it was moved or deleted outside the app, that folder is automatically rescanned so the grid reflects what's actually there instead of erroring out, and the log says so.
  - **Saves back into the Library folder it came from**, not whichever folder happens to be the global Output folder right now — useful once you're juggling several Library folders for different projects/scenes, so a retry lands next to the video it's replacing instead of somewhere else you then have to go find it. The log names the destination folder for the run.
  - Runs started this way are **not** added to prompt history — the finished video already carries the prompt it was generated with, and logging every retry-with-a-tweak would flood the workflow's history with near-duplicates of a prompt that mostly works. History logging resumes automatically the next time a workflow is picked normally or the History dialog is used.

### v1.6.2
- **Turbo LoRA + Sampler toggle** — a new "⚡ Turbo LoRA + Sampler" checkbox appears in Options for any MiniMax H3 workflow that has one (detected automatically, whichever way the workflow file currently has it wired). Uncheck it to bypass the Turbo LoRA and swap in the standard sampler for a real, un-shortcut quality read — no more manually rewiring the graph in ComfyUI's editor to compare. A warning appears when Turbo is off and steps is set below 15, since standard sampling at a turbo-tuned step count looks worse than either option alone.

### v1.6.1
- **The Rewrite button is grayed out until LM Studio is actually reachable** — turning on the AI Rewriter toggle now pings LM Studio's `/v1/models` in the background and enables/disables the button accordingly, with a tooltip explaining why if it's off (not configured, or the server isn't running). LM Studio was never meant to be a requirement to use the app; re-checks automatically whenever you toggle it on, switch workflows, or close Settings.

### v1.6.0
- **AI Prompt Rewriter** — a new "🪄 AI Rewriter" toggle appears on the Prompts pane for any recognized MiniMax H3 workflow (T2VA/I2VA/FL2VA/L2VA/Ref2VA, auto-detected from the workflow's nodes). Turn it on, type a rough scene idea into the same prompt box you already use, hit "✨ Rewrite", and it's replaced with a correctly-formatted production prompt — right down to `<Subject N>`/`<Picture N>` labels and the six-section Ref2VA structure where that applies. For Ref2VA workflows a second field appears asking for a one-line description of the reference image(s), since the writer works from text, not pixels.
  - Runs entirely against a local LM Studio server (Settings → AI Prompt Rewriter: URL + a "Fetch models" button that lists whatever's loaded) — nothing leaves the machine. Off by default; nothing changes for anyone who doesn't turn it on.
  - The system prompt embeds MiniMax's own writing guide in full (reimplemented from the pytraveler/MiniMax-H3-Prompt-Rewriter-ComfyUI node pack's "guide" approach), so it works with *any* instruction-following model already in LM Studio — no task-specific LoRA required.
  - Guards against two real local-model failure modes found while building this: a "thinking" model burning its whole response budget on chain-of-thought and never writing the actual prompt (now flagged with a clear error instead of silently returning nothing), and a weak model copying the guide's own worked example verbatim instead of writing a new one (explicit anti-copy instruction added).
  - Default model is `openai/gpt-oss-20b` — in testing, this MoE model finished a full Ref2VA rewrite in ~7 seconds with clean, well-structured output, versus a dense 27B model that didn't finish even at a 600-second timeout for the same prompt.

### v1.5.6
- **Fixed: the window opened behind other windows on launch.** `raise_()`/`activateWindow()` alone can get silently ignored — Windows blocks a background process from stealing focus unless it looks like the user just pressed a key, which is exactly what happens starting the app from a Stream Deck shortcut. Startup now simulates a harmless Alt key tap immediately before `SetForegroundWindow`, which satisfies that check, so the window actually comes to the front on launch instead of just flashing in the taskbar.

### v1.5.5
- **Moved the queue counter where you're actually looking** — v1.5.4 put it in the top header bar next to Settings, which is easy to miss. It's now its own row directly under the Create Video / Extend Video / Cancel buttons on each tab ("⏳ N queued behind this run" + a Clear Queue button), hidden entirely when nothing's queued. Since the queue is shared between tabs, both tabs' counters stay in sync.

### v1.5.4
- **Run queue** — clicking Create Video/Extend Video while a job is already running no longer pops a "Busy" dialog; it queues the request instead, and the next one auto-starts the moment the current run finishes. ComfyUI only processes one prompt at a time, so Image and Extend tabs share a single queue. A header badge ("N queued", hover for the list) plus a Clear Queue button show what's waiting; each queued job keeps its own prompt/workflow/settings snapshot from the moment it was clicked, so changing the workflow or prompt to queue up the next one doesn't affect jobs already waiting, and results/history attach to the right entry even if the panel's selection has since moved on.
- Create Video/Extend Video buttons now stay enabled while a run is in progress (that's what makes queuing possible) instead of disabling until the active job finishes.

### v1.5.3
- **Finished-run indicator you can catch from across the room** — the progress bar turns amber and reads "DONE" (dark bold text for contrast) when a run completes, plus a system notification sound plays, so you don't need a popup window to tell a run finished while walking by. Starting a new run clears the amber back to the normal red bar.

### v1.5.2
- **Fixed misleading run log** — after queuing, the log kept showing "Queued (...) — waiting for ComfyUI" even once the run was already executing and the progress bar was moving (step/percent updates come from a separate websocket message and never touched that line). ComfyUI's first "executing" event for the run now logs "ComfyUI started processing" so the log matches what the progress bar is showing

### v1.5.1
- **Faster thumbnail loading** — the Library/Extend/Image browser grids now decode/resize (or extract video frames via ffmpeg) across a 6-worker thread pool instead of one file at a time. Biggest win is on a cold cache (first time pointing at a folder, or after files change) since it overlaps several ffmpeg processes / Pillow decodes at once; results still land in the grid in the same sorted order as before

### v1.5.0
- **Library: Archive button** — move the selected video(s) out to a separate Archive folder (set in Settings → Folders → Archive) instead of keeping every generation in the main Library. Meant for clips you want to keep but don't need front-and-center — watch them later in the standalone Desktop Video Browser
  - closes any player currently holding one of the files *before* the move, and deletes the file's cached thumbnail(s) from the Library's `thumbnails/` folder — otherwise a stale tile would linger in the grid and clicking it would try to play a file that's no longer there
  - a name clash in the archive folder is resolved with a `_2`, `_3`, … suffix rather than overwriting
- **Library: filename search + date-created filter.** With hundreds of videos piling up, the grid can now be narrowed by typing part of a filename, and/or by Year / Month / Day of the file's creation date (same two-dropdown pattern as the History dialog's date filter) — both combine, and a "N of M shown" label tracks the current filter

### v1.4.1
- **Fixed: a video you had played could not be deleted until the app was restarted** (`WinError 32 ... being used by another process`). Closing the player only called `stop()`, and on Windows that does not release the file - the media backend keeps the handle until the source is cleared or the player destroyed. Worse, the player window was never destroyed at all: it was parented to the main window and merely hidden on close, so every clip ever opened stayed locked, and starting another video just added a second hidden player on top
  - closing the player now clears its source, detaches the outputs and destroys the player and the window (`WA_DeleteOnClose`); the main window drops its reference the moment it closes
  - deleting a file the player currently holds closes that player first, then deletes - no need to close it yourself
  - the delete retries for up to ~1.2 s while the backend lets go of the handle, so a delete right after a close goes through
  - verified before/after on a real clip: locked while playing, **still locked after `stop()`**, free after the new close, deletable with zero delay
- Quitting the app closes any open player through the same path

### v1.4.0
*Ships everything from 1.3.9 onwards — those builds were interim and never released on their own.*

- **Fixed: deleting a file left its tile behind, and ↻ Refresh didn't clear it.** Two faults, both in the folder scanner:
  - **A rescan never let go of the scan already running.** `refresh()` asked the old loader to stop and waited up to 3 seconds, but a loader sitting in an ffmpeg last-frame extraction can't stop on the spot — and it was still connected to the grid. So it carried on emitting its *previous* listing into the freshly cleared view, deleted files included, and the folder looked like it hadn't been re-read. The loader is now disconnected the moment it's abandoned, so nothing it does afterwards can touch the grid
  - **The video scanner added a tile even when it couldn't make a thumbnail** — a grey placeholder — so a file deleted mid-scan came back as a stuck empty tile. Files that vanish during a scan are now skipped, checked both before and after the (slow) extraction step
- **Deleting in one tab clears the tile in the others.** The Library and the Video → Extend tab usually point at the same folder; the row is dropped from the other views immediately, without either of them rescanning
- Abandoned scans are parked until they actually finish rather than being dropped on the floor — a `QThread` garbage-collected while still running can take the whole app down with it
- The last-frame extraction gets a 30-second timeout (60 for the slow reverse-decode fallback), so a cancelled scan ends promptly instead of blocking on one bad file

### v1.3.14
- **Type-to-filter on the workflow dropdown.** Click the box and start typing: every workflow *containing* what you typed stays in the list, wherever the match falls — `makeout` finds `Video_MiniMax_Makeout on Bed/workflow_segment_01_batch.json`, `segment_03` finds all eleven of them. Case doesn't matter, and the match runs against the whole relative path, so a folder name filters as well as a file name
  - Qt's stock completer only matches from the first character, which is no use when the part you remember sits in the middle of the name
  - clicking the box selects the current entry, so typing replaces it instead of landing mid-word; text that matches nothing snaps back to the selected workflow when you click away
  - the ↻ button, the ⧉ Clone flow and the remembered selection all work exactly as before
- **The LoRA pickers filter the same way**, and there they keep whatever you type — a LoRA that lives on the server but not in your local folder is still accepted

### v1.3.13
- **Delete a file straight from the thumbnail grid**, on the Image → Video and Video → Extend tabs — a bad generation no longer means hunting it down in Explorer. Three ways in:
  - the 🗑 button in the folder row (greyed out until something is selected)
  - right-click a thumbnail → *Delete … (Recycle Bin)*
  - the **Del** key while the grid has focus
- **Deleted files go to the Recycle Bin**, not into thin air — including the Library's existing 🗑 Delete button, which used to remove them permanently. A permanent delete is the fallback only when the shell can't recycle (a network share, a full Bin), and anything that fails is reported by name
- Cached thumbnails for the deleted file (`thumbnails/<stem>.jpg`, `<stem>_last.jpg`, `<stem>_<crc>.jpg`) go with it, so a stale tile can't come back
- The grid drops the row and updates its count without a full folder rescan; the run panel follows the new selection. The Library keeps its single labelled button — the folder-row icon is hidden there rather than doubled up

### v1.3.12
- **Extension clips are marked `EXT`**, right before the timestamp: `<image>_<workflow>_EXT_<YYYYMMDD_HHMMSS>.mp4`. A clip from the Video → Extend tab is now obvious at a glance in the output folder, where before it looked exactly like an Image → Video result. Image runs are unmarked, and the stitched file keeps its own `_extended_<stamp>` name
- The marker is stripped along with the workflow label when the next extension is named, so it appears once and never stacks up

### v1.3.11
- **Extend output names stop growing with every pass.** Each run used to bolt its workflow and timestamp onto the whole previous file name, so extending an extension produced `<image>_<workflow A>_<stamp>_<workflow B>_<stamp>.mp4` (131 characters after one pass) and a chain of four or five runs would blow past the 260-character path limit Windows enforces. A video source now sheds what an earlier run appended and keeps only its own base name, so five chained extensions all land at the same length:
  - `grandfinals..._Video_MiniMax_Makeout_on_Bed_20260905_134013.mp4` → run through the Cumshot workflow → `grandfinals..._workflow_Cumshot_after_MO_on_bed_20260905_160000.mp4`
  - `_extended_<stamp>` is stripped the same way, so extending a stitched file works too
  - only names this app wrote are trimmed: a trailing timestamp is removed only when a known workflow label (or `extended`) sits in front of it, so a camera-style `IMG_20260101_120000.mp4` keeps its name intact
  - image sources are untouched — nothing compounds there
- **Every output name is capped to fit a 250-character path.** In a deep output folder the base name is shortened as far as needed; the workflow label, timestamp and extension are never cut, so files stay identifiable and the run can't fail on a path error

### v1.3.10
- **The Extend tab now checks the source video's codec against what the workflow is about to save.** The log opens every video run with `Source: 704x736 24fps h264`, and:
  - with *Append the new clip* ticked, the workflow **about to run** is retuned to match — `Output format: video/h265-mp4 -> video/h264-mp4 to match the source video (h264)`. Only the in-memory copy is touched; the workflow file on disk is never rewritten (use ⧉ Clone for that)
  - the replacement keeps the container and the encoder family, so `video/nvenc_hevc-mp4` becomes `video/nvenc_h264-mp4`, not plain h264
  - the options are read from the server that will run the job (`/object_info`), so a format that pod doesn't have is never written into the graph. If it has no match, the run says so instead of failing
  - with Append unticked it just notes the mismatch and changes nothing
  - a frame-rate difference (24 fps workflow, 16 fps source) is reported too, but never changed — that would alter the clip's speed
- **The stitched file keeps the source's codec family.** Extending an h265 video used to produce an h264 `_extended.mp4` several times the size; hevc sources are now written with libx265 (crf 20, `hvc1` tag), everything else with libx264 (crf 18)
- `probe()` reports the video codec, so `VideoProps` now carries `vcodec`

### v1.3.9
- **Fixed: "Append the new clip" failed with `ffmpeg concat failed ... Media type mismatch`.** When both clips carried audio (every MiniMax H3 clip does), the filter graph handed ffmpeg all the video streams and then all the audio streams. `concat` wants each segment's streams together — video, audio, video, audio — so it refused to link the graph and no `_extended.mp4` was written. The streams are now interleaved per segment
- **The new clip is generated at the source video's frame size when Append is ticked.** The Megapixels box was shrinking the extension (a 704x736 source produced a 640x672 clip at 0.40 MP), so the join needed an upscale. The source's own size is used instead — the log says `Appending - matching the source's 704x736: megapixels 0.494 (was 0.4)`, the run summary reads `MP: source video's size`, and the Megapixels box is left alone for every other run
- Stitching is harder to break in general:
  - a clip whose aspect ratio differs is fitted inside the first clip's frame and padded with black instead of being stretched
  - audio is resampled to one common format (48 kHz stereo), so clips recorded at different rates still join
  - a clip with no audio track gets matching silence, instead of the whole stitch losing its sound
  - odd frame sizes are rounded down to even, which libx264 requires
  - when ffmpeg still refuses, the error now lists each part's size, fps, duration and audio state plus the filter graph, so the cause is readable from the dialog

### v1.3.8
- **⧉ Clone button next to the workflow dropdown.** Copy the selected workflow under a new name and start editing the copy — the workflow you like is left exactly as it was. The dialog takes the new name (pre-filled with `<name> copy`; a name already in use is refused rather than silently overwritten), the destination subfolder of the Workflows folder (the original's folder by default), and two options:
  - *Start from the prompts, LoRAs and settings shown in the panel* (on by default) — whatever is on screen, saved or not, is written into the clone. Off makes a byte-for-byte copy of the file on disk
  - *Copy the prompt history too* — off by default; the original's history stays readable from 📜 History either way
- The clone becomes the tab's selected workflow the moment the dialog closes, is remembered across restarts, and appears in the other tab's dropdown too — without disturbing that tab's own selection or unsaved edits

### v1.3.7
- **Negative prompt is now a pop-out, not a box on the main window.** WAN 2.2 and other video workflows need a negative prompt, but it is boilerplate that hardly ever changes — so it collapses to a single row: the label, a one-line preview of the current text, and a **⤢ Edit** button that opens the same large editing window the positive prompt uses. The full text is still sent to ComfyUI, saved by "Save to workflow", and recorded in history exactly as before
- The whole Prompts pane therefore goes to the positive prompt, which is what gets rewritten every run. On a workflow with both prompts the positive editor went from roughly 60px to ~315px on a tall window (~170px on a 1080p screen) — a single-prompt MiniMax graph already had the pane to itself and gains a little too
- Options + LoRAs take at most 40% of the splitter (was 50%); that pane scrolls, and the splitter stays draggable and remembered per tab

### v1.3.6
- Progress bar no longer runs backwards near the end of a job. ComfyUI's post-sampling nodes (VAE decode, video save) emit step counts of their own; those were being folded back into the sampler count, so the bar dropped from e.g. 77% to 66% and the label flipped back to "Step 6/6". They now fill their own slice of the bar — the label reads "Saving video... 40/81" — and the bar only ever moves forward, reaching 100% when the finished file has been downloaded

### v1.3.5
- History dialog filters: **Workflow** (current workflow by default, "All workflows", or any other workflow that has history — with entry counts; entries from other workflows show their workflow name) and **Date** (All dates, or Year / Month / Day with a second dropdown listing only the periods that have entries, with counts). Text search applies on top of both. Delete removes the entry from whichever workflow file it belongs to

### v1.3.4
- Image → Video and Video → Extend tabs open with the thumbnail pane two columns wide so the prompt and settings panel gets the room; drag the divider or resize the window for more thumbnails

### v1.3.3
- The player now auto-closes at the end of the video everywhere, including playback from a tab's Results list (v1.3.2 only did it for the Library)
- "Save to workflow" log line now lists everything it wrote (prompts, LoRAs, steps, megapixels, length)

### v1.3.2
- Library playback closes the player automatically when the last selected video finishes (single video or playlist) — no more dismissing a window sitting on the final frame. Playback from a tab's Results list still stays open

### v1.3.1
- New app icon: crimson rounded tile with a white play triangle and film-strip perforations, generated with Z-Image Turbo on the RunPod ComfyUI (source kept as `app_icon_source.png`; `make_icon.py` rebuilds the multi-size `.ico` from it with rounded transparent corners). Embedded in the EXE and used by the window, taskbar, Start Menu and desktop shortcut

### v1.3.0
- **Steps control** in Options (next to Seed): shows the sampler step count found in the workflow (`KSampler`, `KSamplerAdvanced`, `BasicScheduler`…) and applies the value you set to every sampler node on each run — bump it for quality, drop it for quick tests, without opening the workflow. WAN 2.2 hi/lo `KSamplerAdvanced` pairs keep their split point proportional (8 steps split at 4 → 12 steps split at 6); a boundary at or past the old count still means "to the end". Hidden for workflows with no step input (e.g. fixed 4-step Turbo samplers)
- **Megapixels control** (same row as Length/Duration): shows the `megapixels` value of the workflow's `ImageScaleToTotalPixels` / `ResolutionSelector` nodes and applies what you set to all of them per run — small for quick tests, large for production. Hidden when the workflow has no numeric `megapixels` input (fixed width/height WAN graphs)
- Steps and Megapixels are written by "Save to workflow", recorded in every history entry, shown in the "Next run →" summary and the Library's Produced-by pane, and restored by "Use prompt + settings"
- The progress bar's step total now reflects the patched step count

### v1.2.0
- **Library tab** (modeled on the Chain Automator's): thumbnail grid of finished videos — the Output folder by default, or any folder (Settings > Folders > Library, or the … button on the tab) — with sort, multi-select, **Play** (selected videos back-to-back as a playlist, double-click plays one), **Delete** (with confirmation; removes cached thumbnails too), **Open Folder**, **Refresh**, and **Send to Extend**, which switches to the Video → Extend tab with that video selected as the source (switching the Extend folder if the video lives elsewhere)
- Library details pane: file size, resolution, fps, duration, audio yes/no, and a **Produced by** box showing the prompt, LoRAs/strengths, seed and length the video was generated with — looked up by result file name across every workflow's prompt history
- The Library refreshes itself when a run finishes
- Build script deploys even while the app is running: the in-use EXE is renamed aside (`ComfyUI_Video_Creator.old.exe`) and the new one copied in; the next launch picks it up

### v1.1.0
- **LoRA picker**: every LoRA node in the selected workflow (`LoraLoaderModelOnly`, `LoraLoader`, rgthree `Lora Loader Stack`, `MiniMaxH3TurboLoRA`) gets a row with an editable dropdown of LoRA files and its strength spinner(s). The list comes from the LoRAs folder (new Settings > Folders > LoRAs) or, with ⇣ Server, from the connected ComfyUI (`/models/loras`) so RunPod mode shows what the pod actually has. Changes apply per run; "Save to workflow" writes them into the JSON
- **Prompt history with settings**: every run (and every Save to workflow) appends an entry to the workflow's `<name>.prompt_history.json` — the same sidecar file the Chain Automator uses — recording the prompts, seed, length/duration, every LoRA + strength, mode, video input mode and source file; the result file name is attached when the run finishes. Exact repeats of the previous entry are not duplicated. New 📜 History dialog: search, preview, **Use prompt** or **Use prompt + settings** (restores LoRAs, strengths, seed and length), delete
- **Bigger prompt area**: the right panel is now a draggable vertical splitter — Prompts above, Options + LoRAs below (scrolls when short on room); the split position is remembered per tab. Each prompt has an **⤢ Expand** button that opens it in a large separate editor window
- A "Next run →" summary line under the workflow status always shows the LoRAs/strengths, seed and length the next run will use
- **Extend tab thumbnails now show each video's last frame** (the extension's starting point) with a hint under the sort box; cached as `<stem>_last.jpg` so they never clash with the Chain Automator's first-frame cache, and regenerated when the video changes
- Log and Results now sit side by side under the progress bar to give the prompts more vertical room

### v1.0.0
- Initial release. Standalone single-shot ComfyUI API workflow runner, deliberately separate from the Chain Automator so the two can evolve without affecting each other
- **Image → Video tab**: thumbnail grid of a chosen image folder (sortable, cached thumbnails shared with the Chain Automator's cache layout), pick a workflow, run
- **Video → Extend tab**: thumbnail grid of a chosen video folder; the selected video feeds the workflow either as its last frame (into a `LoadImage` / folder-loader node) or as the whole file (into a `LoadVideo` / `VHS_LoadVideo` node) — auto-detected, with a manual override. Optional "append the new clip to the source video" produces `<name>_extended_<stamp>.mp4` via ffmpeg concat (normalized size/fps, audio kept when both parts have it)
- **Workflow dropdown** lists every `.json` under the Workflows folder (subfolders included, prompt-history files skipped); UI-format exports are rejected with a message telling you to use Workflow > Export (API)
- Batch-style workflows that read a folder (`LoadImageListFromDir //Inspire`) work too: the single image is staged into a fresh run folder (uploaded to `input/VideoCreator/<run>` on RunPod, copied to a local staging folder otherwise) and the loader is pointed at it
- Prompt editor auto-built from the workflow: CLIPTextEncode positive/negative, MiniMax H3 `prompt`, PrimitiveStringMultiline; edits apply per run, "Save to workflow" writes them back into the JSON; adjustable text size
- Seed: random per run or fixed (with 🎲); Length/Duration control when the workflow exposes `WanImageToVideo.length` or an H3 "Float (duration)" node
- Local and RunPod modes with separate URLs and a "Test connection" button; results are always downloaded to the configured Output folder and named `<source>_<workflow>_<stamp>.mp4`
- Live websocket step progress (cumulative across multi-sampler WAN hi/lo passes, plus post-sampler decode/encode/save phases) with HTTP-polling fallback; Cancel interrupts the job on the server
- Built-in video player for results, Open Folder shortcuts, run log (`video_creator_run.log`, last 50 runs) next to the EXE
- Dark red theme; config `video_creator_config.json` lives next to the EXE; `ffmpeg.exe` shipped next to the EXE (configured path → app-local → PATH)
