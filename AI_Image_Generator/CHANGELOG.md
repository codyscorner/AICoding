# Changelog — AI Image Studio

## v3.3.3 — 2026-12-04
- **MiniMax H3 Image workflows.** New `t2i_minimax_h3_image.json` (Text to Image) and `edit_minimax_h3_image[_2ref|_3ref|_4ref].json` (Scene Composer, 1–4 reference pictures, referred to as `<Picture 1>`…`<Picture 4>` in the prompt). The app now treats `MiniMaxH3ImageConditioning` as a size node (32-px grid), so the size presets reach H3 and reference pictures go up untouched instead of being stretched to the preset; its `images.image_N` inputs are optional, so an empty reference slot is cut out cleanly.
- **Icon-only buttons now have a short text label.** Buttons that showed only a symbol (↻, …, 🎲, 🗑 and so on) now read e.g. "↻ Refresh" or "Browse" in regular-weight, regular-size text; their fixed widths were dropped so they size to their label. Covers: ↻ Reload, 🎲 Random, Browse, ✕ Remove / Clear and 🗑 Clear on the three generator tabs; ↻ Refresh and Browse in Settings.
