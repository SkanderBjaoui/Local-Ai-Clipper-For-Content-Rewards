# ClipForge

Turn long YouTube videos into short vertical (9:16) clips for Shorts, TikTok and Reels — **entirely on your own Windows PC**, with free local tools only:
yt-dlp → faster-whisper → Ollama (local LLM) → FFmpeg. No cloud, no API keys, no subscriptions.

* Multi-user (each user only ever sees their own projects/clips) with an administrator role
* Karaoke-style burned-in subtitles, blurred-background or face-tracking reframing, optional music with ducking, title card, progress bar
* Viral score (hook / curiosity / emotion / engagement) per clip, explained by the LLM
* Dark/light UI, live progress, admin dashboard with usage charts, audit log and settings

## 1. Install (Windows 10/11, PowerShell)

```powershell
# 1) Python 3.11+  (3.13 tested)
winget install Python.Python.3.12

# 2) FFmpeg  (reopen the terminal afterwards so PATH updates)
winget install Gyan.FFmpeg
ffmpeg -version

# 3) Ollama + a model
winget install Ollama.Ollama
ollama pull qwen2.5:7b-instruct   # or: ollama pull llama3.1:8b
```

No winget? Download FFmpeg from <https://www.gyan.dev/ffmpeg/builds/>, unzip, and either add its `bin` folder to PATH or set
`FFMPEG_PATH=C:\ffmpeg\bin\ffmpeg.exe` in `.env`.

## 2. Run

```powershell
cd "path\to\Content_creation_APP"
.\run.ps1
```

If PowerShell blocks the script: `Set-ExecutionPolicy -Scope Process Bypass` and run it again.

`run.ps1` creates `.venv`, installs dependencies (only when `requirements.txt` changes), creates `.env` with a random `SECRET_KEY`, checks FFmpeg and Ollama, applies the Alembic migrations and starts the server on **http://localhost:8000**.
Options: `.\run.ps1 -Port 8080`, `.\run.ps1 -SkipInstall`.

On first visit you are asked to create the **administrator** account. The Whisper model (~75 MB for `tiny`, ~460 MB for `small`) is downloaded automatically the first time you process a video.

## 3. User guide

1. **New project** → paste a YouTube link **or upload a video file from your PC** (mp4, mov, mkv, webm, avi, m4v), choose number of clips (1–15), clip length (15–60 s), subtitle style, framing, music, language.
2. Watch the pipeline (download → transcribe → analyse → render) on the project page; you can close the tab, jobs continue in the background and resume after a restart.
3. Open a clip: preview in 9:16, see the viral-score breakdown, edit title/caption, toggle subtitles / change style / pick music and **Regenerate**, **Download MP4**, or delete.
4. Admins: **Admin → Users** (roles, activate/deactivate, quotas, reset password, delete), **Overview** (charts), **Audit log**, **Settings** (Whisper/Ollama model, max video length, registration toggle, default quota, music library upload).

Music: an admin uploads royalty-free tracks under *Admin → Settings* (stored in `storage/music/`). Users then choose a track per project/clip. Only upload music you have the rights to use.

## 4. Configuration (`.env`)

| Key | Default | Meaning |
|---|---|---|
| `SECRET_KEY` | generated | Signs session cookies. Keep it private. |
| `DATABASE_URL` | `sqlite:///clipforge.db` | SQLAlchemy URL |
| `STORAGE_DIR` | `storage` | Per-user workspaces in `storage/users/{user_id}/{project_id}/` |
| `OLLAMA_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `qwen2.5:7b-instruct` | Defaults; admin can change the model in the UI |
| `WHISPER_MODEL` / `WHISPER_DEVICE` | `small` / `auto` | `tiny…large-v3`; `auto`, `cpu` or `cuda` |
| `FFMPEG_PATH` | `ffmpeg` | Name on PATH or full path |
| `MAX_VIDEO_MINUTES` | `120` | Longer videos are rejected |
| `MAX_UPLOAD_MB` | `4096` | Largest accepted uploaded video file |
| `ALLOW_REGISTRATION` | `false` | Public sign-up (admin can toggle in the UI) |
| `DELETE_SOURCE_AFTER_PROCESSING` | `false` | Delete the downloaded video when clips are done (also a per-project checkbox). Note: clips can no longer be re-rendered afterwards. |

## 5. Troubleshooting

**"FFmpeg was not found"** — `winget install Gyan.FFmpeg`, reopen the terminal, check `ffmpeg -version`; or set `FFMPEG_PATH`.

**"Ollama is not reachable" / "model not installed"** — start Ollama (tray icon, or `ollama serve`) and run `ollama pull qwen2.5:7b-instruct`. The model name must match *Admin → Settings → Ollama model* (`ollama list` shows installed names). Failed projects have a **Retry** button that skips finished stages.

**Download fails / "Sign in to confirm you're not a bot"** — YouTube changes often: `.\.venv\Scripts\python -m pip install -U yt-dlp`.

**Slow transcription** — use `WHISPER_MODEL=base` or `tiny` (Admin → Settings), or use a GPU. `small` on a modern CPU is roughly 1–2× real-time. Only one job runs at a time on purpose.

**CUDA setup (NVIDIA)** — if a GPU is detected but its CUDA 12 libraries are missing (`cublas64_12.dll not found`) ClipForge logs a warning and automatically falls back to CPU. To actually use the GPU:
```powershell
.\.venv\Scripts\python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*
```
then add the `…\.venv\Lib\site-packages\nvidia\cublas\bin` and `…\cudnn\bin` folders to PATH (or install the CUDA 12 toolkit + cuDNN 9), restart, and set `WHISPER_DEVICE=cuda`.

**Face-tracking crop shows a blurred background instead** — no clear face was found in the clip (it needs a frontal face in ≥ 1/3 of sampled frames); this is a deliberate fallback.

**Locked out?** Stop the server and delete the user rows from `clipforge.db`, or set a new password from another admin account. If the only admin is lost, delete all `role='admin'` users and restart: the first-run setup page reappears.

## 6. Architecture

```
app/
  main.py        app factory, middleware (session, security headers, first-run redirect), error pages
  config.py      .env settings          database.py   engine/session
  models/        users, projects(+transcripts, highlights), clips, jobs, audit_log, settings
  schemas/       Pydantic request models (validated ranges)
  auth/          argon2 hashing, signed session cookie, CSRF, rate limiter, get_current_user / require_admin
  routers/       auth, dashboard, projects, clips, admin
  services/      access (ownership-enforcing data layer), downloader, transcriber, analyzer, llm, clipper,
                 subtitles, music, scoring, pipeline, stats, app_settings, paths, ffmpeg
  workers/       single-thread job runner (state lives in the DB, resumes after restart)
  templates/ static/   server-rendered Jinja2 + plain CSS/JS (no CDN, strict CSP)
migrations/      Alembic
tests/           pytest (auth, roles, ownership isolation, services, real-FFmpeg integration)
```

Key decisions
* **Ownership**: every project/clip query goes through `services/access.py` and filters on `user_id`; other users' resources return **404**. Media is served only through authenticated routes (`FileResponse`, HTTP Range) and the stored path must resolve inside the owner's workspace. `storage/` is never mounted as static files.
* **Security**: argon2id, HTTP-only signed session cookie (session is reset on login), CSRF token on every state-changing request, 5 failed logins / 15 min / IP, strict `youtube.com`/`youtu.be` allow-list, subprocess argument lists only, sanitised file names, security headers + CSP (`script-src 'self'`), quota check before download, audit log for logins, project/clip actions and admin actions.
* **Rendering**: one FFmpeg encode per clip (reframe + eq + ASS subtitles/title card + progress bar + music ducking via `sidechaincompress`), libx264 CRF 20, AAC, `+faststart`, 0.3 s pre-roll / 0.5 s post-roll. Seeking uses `-ss` before `-i` with re-encode, which is frame-accurate in modern FFmpeg and much faster than output seeking on long sources.
* **Analysis**: 9-minute overlapping windows → Ollama `format: "json"` → Pydantic validation with corrective retries → snapped to sentence boundaries via word timestamps → length-constrained, overlap-free, ranked by LLM quality. If the LLM is down during scoring a heuristic score is used.

## 7. Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```
The FFmpeg integration tests are skipped automatically if FFmpeg is not installed.

## 8. Development with graphify

[graphify](https://graphify.com) turns this codebase into a queryable knowledge graph (AST-only for code, **no LLM/API key needed**), so AI assistants and humans can ask "what calls what" without reading every file.

```powershell
.\.venv\Scripts\graphify update .                       # (re)build graphify-out/ after code changes — incremental
.\.venv\Scripts\graphify query "how is a clip rendered"  # BFS over the graph
.\.venv\Scripts\graphify explain "run_project()"         # plain-language node summary
.\.venv\Scripts\graphify path "login()" "log_action()"   # shortest dependency path
.\.venv\Scripts\graphify god-nodes                       # architectural hubs
```
Outputs live in `graphify-out/` (`GRAPH_REPORT.md`, `graph.json`, interactive `graph.html`). `.graphifyignore` excludes the venv, storage and migrations.
To use it as a Claude Code skill (`/graphify`), run once: `.\.venv\Scripts\graphify install`.
`CLAUDE.md` already tells assistants to consult the graph first.

## 9. Known limitations
* Sources are YouTube links or uploaded files; one job at a time (by design, to avoid CPU/GPU contention).
* Quality of highlights depends on the local LLM; 7–8B models are decent, bigger is better.
* Face tracking uses a static per-clip crop (Haar cascade), not per-frame tracking.
* Subtitle fonts depend on fonts installed in Windows (Arial / Arial Black).
* The login rate limiter is in-memory (resets on restart; single process).
* Intended for `localhost`. Behind a public proxy, set cookies to HTTPS-only (`https_only=True` in `main.py`) and add TLS.
