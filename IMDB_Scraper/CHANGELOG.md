# Changelog — IMDB Photo Downloader

## v1.2.9 — 2026-12-20
- Fixed galleries returning "0 images" (e.g. Best Friends Whenever). IMDB now answers hidden browsers with a "Let's confirm you are human" page. The app opens a visible, undisguised browser window, tells you when IMDB is asking, waits up to 5 minutes for you to finish it (a Begin button, then a picture puzzle), then continues. The browser profile is kept so the check may not be needed every time.
- If the check is not completed, the whole queue stops instead of asking IMDB again.
- Removed the "full-resolution" option. It opened every photo's own page under a second apart and saved a copy resized to exactly 1000 px wide. The gallery address already gives the original, so that is now always used, with no extra page visits.
- Every wait between page loads, scrolls, photo downloads and retries is now at least 5 seconds. Cancel works during waits.
- An empty result now says "Nothing downloaded" instead of "Complete", and an error on one URL no longer re-enables Download while the queue is still running.
- **Icon-only buttons now have a short text label.** Buttons that showed only a symbol (↻, …, 🎲, 🗑 and so on) now read e.g. "↻ Refresh" or "Browse" in regular-weight, regular-size text; their fixed widths were dropped so they size to their label. Covers: the download-folder Browse button.
