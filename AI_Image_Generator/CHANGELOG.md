# Changelog — AI Image Studio

## v3.3.5 — 2026-12-25
- **Works with pods whose ComfyUI asks for a password** (RunPod's newer ComfyUI images; before, "401 Client Error: Unauthorized"). The app looks the pod's `COMFYUI_PASSWORD` up on RunPod with the API key it already has. It is kept in memory only, never in the settings or a log, and only goes to the pod it belongs to. Pods without a password work as before
- **A started pod gets 10 minutes to load ComfyUI, instead of 5**, for slow days of RunPod's storage
- Tests: `test_pod_password.py`. Ported from Video Creator Multi v0.3.1 and v0.3.2

## v3.3.4 — 2026-12-04
- **Finish / alert sound: played in-app, any key stops it.** Ported the Video Creator's `alerts.py` (Qt Multimedia). An .mp3 alert used to open the default media player, out of the app's reach; now it plays inside the app and any key press or mouse click in the app silences it (the key still does what it normally does).
- **Model sync: no more pointless re-uploads after RunPod's merge timeout.** A CompleteMultipartUpload that ends in HTTP 524/504 gets a 60 s check for a late landing, then the file is reported with how to put it on the pod directly (pod-side download) instead of being re-sent up to 6 times. Measured: a 21 GB model in 8 MB or 90 MB parts failed the join 130 s after the last byte both times; a 1.17 GB VAE joined in 17 s.

## v3.3.3 — 2026-12-04
- **MiniMax H3 Image workflows.** New `t2i_minimax_h3_image.json` (Text to Image) and `edit_minimax_h3_image[_2ref|_3ref|_4ref].json` (Scene Composer, 1–4 reference pictures, referred to as `<Picture 1>`…`<Picture 4>` in the prompt). The app now treats `MiniMaxH3ImageConditioning` as a size node (32-px grid), so the size presets reach H3 and reference pictures go up untouched instead of being stretched to the preset; its `images.image_N` inputs are optional, so an empty reference slot is cut out cleanly.
- **Icon-only buttons now have a short text label.** Buttons that showed only a symbol (↻, …, 🎲, 🗑 and so on) now read e.g. "↻ Refresh" or "Browse" in regular-weight, regular-size text; their fixed widths were dropped so they size to their label. Covers: ↻ Reload, 🎲 Random, Browse, ✕ Remove / Clear and 🗑 Clear on the three generator tabs; ↻ Refresh and Browse in Settings.
