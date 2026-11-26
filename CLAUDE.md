# ClipForge – notes for AI assistants

Local FastAPI app: YouTube → faster-whisper → Ollama → FFmpeg 9:16 clips. See README.md for architecture and decisions.

## Use the knowledge graph first
`graphify-out/GRAPH_REPORT.md` and `graphify-out/graph.json` describe the code structure. Before grepping broadly:
- `.venv\Scripts\graphify query "<question>"`, `explain "<symbol>"`, `path "A" "B"`, `affected "X"`
- After changing code run `.venv\Scripts\graphify update .` (AST only, no API key) to refresh it.

## Rules that must not regress
- Every project/clip read/write goes through `app/services/access.py` (filters by `user_id`, returns 404 for foreign resources). Add tests in `tests/test_ownership.py` for any new user-owned route.
- All POST/PUT/DELETE routers need `Depends(verify_csrf)`; forms include `csrf_token`, fetch sends `X-CSRF-Token`.
- Never pass user input to a shell; FFmpeg/yt-dlp via argument lists. URLs only via `downloader.validate_youtube_url`; uploads (`POST /api/projects/upload`) use a server-chosen file name, an extension allow-list, a size cap, the user quota and an ffmpeg probe.
- No inline `<script>` and no CDN assets (CSP is `script-src 'self'`).
- Serve media only via authenticated routes using `paths.resolve_user_file`.
- Pipeline stages must stay resumable (skip finished work). When adding rows that a lazy-loaded relationship already cached, assign through the relationship (see `_transcribe`).

## Commands
- Run: `.\run.ps1`  ·  Tests: `.\.venv\Scripts\python -m pytest -q`
- New migration: `.\.venv\Scripts\python -m alembic revision --autogenerate -m "msg"`
- Dependency pins that matter: `opencv-python-headless<5` (Haar cascades), transcriber reads WAV itself (PyAV API drift).
