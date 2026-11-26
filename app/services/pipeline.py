"""Orchestrates download -> transcribe -> analyse -> render. Each stage is resumable and recorded in `jobs`."""
from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy.orm import Session

from app import database
from app.config import get_settings
from app.models import Clip, Highlight, Job, Project, Transcript, User
from app.schemas import ProjectOptions
from app.services import analyzer, app_settings, clipper, downloader, llm, music, paths, scoring, subtitles, transcriber
from app.services.ffmpeg import FFmpegError
from app.utils import from_json, utcnow

log = logging.getLogger("clipforge.pipeline")

# progress budget per stage (percent of the whole project)
BANDS = {"downloading": (0, 20), "transcribing": (20, 50), "analyzing": (50, 60), "rendering": (60, 100)}


class PipelineError(RuntimeError):
    """A failure with a message that is safe and useful to show to the user."""


class StageTracker:
    def __init__(self, db: Session, project: Project, job: Job, lo: int, hi: int):
        self.db, self.project, self.job, self.lo, self.hi = db, project, job, lo, hi
        self._last_pct = -1
        self._last_t = 0.0

    def update(self, fraction: float, force: bool = False) -> None:
        fraction = max(0.0, min(1.0, fraction))
        pct = int(self.lo + (self.hi - self.lo) * fraction)
        now = time.monotonic()
        if not force and (pct == self._last_pct or now - self._last_t < 0.7):
            return
        self._last_pct, self._last_t = pct, now
        self.project.progress = pct
        self.job.progress = int(fraction * 100)
        self.db.commit()

    def log(self, message: str) -> None:
        self.job.log = (self.job.log or "") + message + "\n"
        self.db.commit()


@contextmanager
def stage(db: Session, project: Project, name: str, job_type: str | None = None):
    lo, hi = BANDS[name]
    job = Job(project_id=project.id, type=job_type or name, status="running", progress=0, started_at=utcnow(), log="")
    db.add(job)
    project.status = name
    project.progress = lo
    project.error_message = None
    db.commit()
    tracker = StageTracker(db, project, job, lo, hi)
    try:
        yield tracker
    except Exception as exc:
        db.rollback()
        job.status, job.finished_at = "failed", utcnow()
        job.log = (job.log or "") + f"ERROR: {exc}\n"
        db.commit()
        raise
    job.status, job.progress, job.finished_at = "completed", 100, utcnow()
    project.progress = hi
    db.commit()


# ---------------------------------------------------------------------------------
def run_project(project_id: int) -> None:
    db = database.SessionLocal()
    try:
        project = db.get(Project, project_id)
        if project is None or project.status == "completed":
            return
        user = db.get(User, project.user_id)
        opts = ProjectOptions.model_validate(from_json(project.options_json, {}))
        cfg = app_settings.get_all(db)
        try:
            _download(db, project, user, opts, cfg)
            _transcribe(db, project, opts, cfg)
            _analyze(db, project, opts, cfg)
            _render(db, project, user, opts, cfg)
            _cleanup(db, project, opts)
            project.status, project.progress, project.error_message = "completed", 100, None
            db.commit()
        except Exception as exc:  # noqa: BLE001 - everything must end in a visible failed state
            db.rollback()
            if isinstance(exc, (PipelineError, downloader.DownloadError, FFmpegError, llm.LLMError)):
                msg = str(exc)
            else:
                log.exception("Pipeline crashed for project %s", project_id)
                msg = f"Unexpected error: {exc}"
            fresh = db.get(Project, project_id)
            if fresh is not None:  # may have been deleted while running
                fresh.status, fresh.error_message = "failed", msg[:1000]
                db.commit()
    finally:
        db.close()


def _download(db: Session, project: Project, user: User, opts: ProjectOptions, cfg: dict) -> None:
    if paths.resolve_user_file(project.user_id, project.local_video_path):
        return  # resumable: already downloaded (uploaded files are stored at creation time)
    if project.is_upload:
        raise PipelineError("The uploaded video file is missing; please upload it again as a new project.")
    with stage(db, project, "downloading") as st:
        used_mb = paths.user_storage_bytes(user.id) / (1024 * 1024)
        if used_mb >= user.storage_quota_mb:
            raise PipelineError(f"Storage quota reached ({used_mb:.0f} of {user.storage_quota_mb} MB). Delete old projects or ask an admin.")
        wd = paths.project_dir(user.id, project.id)
        res = downloader.download(project.source_url, wd, int(cfg["max_video_minutes"]), opts.language,
                                  progress_cb=st.update)
        project.video_title = res.title[:500]
        project.uploader = (res.uploader or "")[:200] or None
        project.duration_seconds = res.duration
        project.local_video_path = paths.rel(res.path)
        if not project.title:
            project.title = res.title[:200]
        st.log(f"Downloaded '{res.title}' ({res.duration:.0f}s)" + (" with YouTube subtitles" if res.subtitle_path else ""))


def _transcribe(db: Session, project: Project, opts: ProjectOptions, cfg: dict) -> None:
    if project.transcript is not None:
        return
    video = paths.resolve_user_file(project.user_id, project.local_video_path)
    if video is None:
        raise PipelineError("The source video is missing; please create the project again.")
    with stage(db, project, "transcribing") as st:
        wav = video.parent / "audio.wav"
        st.update(0.0, force=True)
        transcriber.extract_audio(video, wav)
        st.update(0.05, force=True)
        result = transcriber.transcribe(
            wav, cfg["whisper_model"], get_settings().whisper_device,
            None if opts.language == "auto" else opts.language, project.duration_seconds or 0,
            progress_cb=lambda f: st.update(0.05 + 0.95 * f))
        if not result["segments"]:
            raise PipelineError("No speech was detected in this video.")
        # assign via the relationship so the already-loaded `project.transcript` (None) is updated too
        project.transcript = Transcript(language=result["language"], full_text=result["text"],
                                        segments_json=json.dumps(result["segments"]))
        db.commit()
        st.log(f"Transcribed {len(result['segments'])} segments ({result['language']}) on {result['device']}")


def _segments(project: Project) -> list[dict]:
    return from_json(project.transcript.segments_json, []) if project.transcript else []


def _analyze(db: Session, project: Project, opts: ProjectOptions, cfg: dict) -> None:
    if project.highlights:
        return
    with stage(db, project, "analyzing") as st:
        try:
            found = analyzer.find_highlights(_segments(project), project.duration_seconds or 0, opts.num_clips,
                                             opts.min_len, opts.max_len, cfg["ollama_model"], progress_cb=st.update)
        except RuntimeError as exc:
            raise PipelineError(str(exc)) from exc
        for h in found:
            db.add(Highlight(project_id=project.id, start_time=h["start"], end_time=h["end"], title=h["title"][:300],
                             reason=h["reason"], category=h["category"], hook_text=h["hook_text"], quality=h["quality"]))
        db.commit()
        db.refresh(project)
        st.log(f"Selected {len(found)} highlights")


def clip_text(segments: list[dict], start: float, end: float) -> str:
    words = subtitles.words_in_range(segments, start, end)
    return " ".join(w["word"].strip() for w in words)


def render_clip_files(project: Project, clip: Clip, segments: list[dict], progress_cb=None) -> None:
    """(Re)render one clip's MP4 + thumbnail from the stored source video."""
    opts = ProjectOptions.model_validate(from_json(project.options_json, {}))
    source = paths.resolve_user_file(project.user_id, project.local_video_path)
    if source is None:
        raise PipelineError("The source video was deleted after processing, so this clip cannot be re-rendered.")
    out_dir = paths.project_dir(project.user_id, project.id) / "clips"
    out_dir.mkdir(exist_ok=True)
    spec = clipper.RenderSpec(
        source=source, out_path=out_dir / f"clip_{clip.id}.tmp.mp4", start=clip.start_time, end=clip.end_time,
        video_duration=project.duration_seconds or 0, workdir=out_dir, reframe=opts.reframe,
        music=music.resolve_track(clip.music_track),
    )
    words = subtitles.words_in_range(segments, spec.cut_start, spec.cut_end)
    ass = f"clip_{clip.id}.ass"
    subtitles.write_ass(out_dir / ass, words, spec.cut_start, spec.cut_end, style=clip.subtitle_style,
                        title=clip.title, show_subtitles=clip.has_subtitles)
    spec.ass_name = ass
    clipper.render(spec, progress_cb=progress_cb)
    final = out_dir / f"clip_{clip.id}.mp4"
    os.replace(spec.out_path, final)
    thumb = out_dir / f"clip_{clip.id}.jpg"
    clipper.make_thumbnail(final, thumb)
    clip.file_path, clip.thumbnail_path = paths.rel(final), paths.rel(thumb)
    clip.duration_seconds = spec.duration


def _render(db: Session, project: Project, user: User, opts: ProjectOptions, cfg: dict) -> None:
    segments = _segments(project)
    existing = {c.highlight_id for c in project.clips if c.status == "ready"}
    todo = [h for h in project.highlights if h.id not in existing]
    if not todo:
        return
    db.query(Clip).filter(Clip.project_id == project.id, Clip.status != "ready").delete()  # stale failed/partial rows
    db.commit()
    with stage(db, project, "rendering") as st:
        track = music.resolve_track(opts.music_track) if opts.music and cfg.get("music_enabled") == "true" else None
        ok = 0
        for i, h in enumerate(todo):
            clip = Clip(project_id=project.id, user_id=user.id, highlight_id=h.id, title=h.title,
                        caption=h.hook_text or h.reason, start_time=h.start_time, end_time=h.end_time,
                        has_subtitles=opts.subtitles, subtitle_style=opts.subtitle_style,
                        music_track=track.name if track else None, status="rendering")
            db.add(clip)
            db.commit()
            try:
                text = clip_text(segments, h.start_time, h.end_time)
                clip.viral_score, bd = scoring.score_clip(cfg["ollama_model"], text, h.hook_text, h.quality)
                clip.score_breakdown_json = json.dumps(bd)
                render_clip_files(project, clip, segments,
                                  progress_cb=lambda f, i=i: st.update((i + f) / len(todo)))
                clip.status = "ready"
                ok += 1
            except Exception as exc:  # noqa: BLE001 - one bad clip must not sink the project
                log.warning("Clip render failed for highlight %s: %s", h.id, exc)
                clip.status, clip.error = "failed", str(exc)[:500]
                st.log(f"Clip {i + 1} failed: {exc}")
            db.commit()
            st.update((i + 1) / len(todo), force=True)
        if ok == 0:
            raise PipelineError("Every clip failed to render: " + (db.query(Clip).filter_by(project_id=project.id).first().error or "unknown error"))


def _cleanup(db: Session, project: Project, opts: ProjectOptions) -> None:
    wd = paths.project_dir(project.user_id, project.id, create=False)
    (wd / "audio.wav").unlink(missing_ok=True)
    delete_source = opts.delete_source or get_settings().delete_source_after_processing
    ready = db.query(Clip).filter_by(project_id=project.id, status="ready").count()
    if delete_source and ready:
        src = paths.resolve_user_file(project.user_id, project.local_video_path)
        if src:
            src.unlink(missing_ok=True)
        for f in wd.glob("source.*"):
            f.unlink(missing_ok=True)
        project.local_video_path = None
        db.commit()


# ---------------------------------------------------------------------------------
def rerender_clip(clip_id: int) -> None:
    """Background job: re-render one clip after its subtitle settings were changed."""
    db = database.SessionLocal()
    try:
        clip = db.get(Clip, clip_id)
        if clip is None:
            return
        project = db.get(Project, clip.project_id)
        job = Job(project_id=project.id, type="rerender", status="running", started_at=utcnow(), log=f"clip {clip.id}\n")
        db.add(job)
        db.commit()
        try:
            render_clip_files(project, clip, _segments(project))
            clip.status, clip.error = "ready", None
            job.status = "completed"
        except Exception as exc:  # noqa: BLE001
            clip.status, clip.error = "failed", str(exc)[:500]
            job.status, job.log = "failed", job.log + f"ERROR: {exc}\n"
        job.progress, job.finished_at = 100, utcnow()
        db.commit()
    finally:
        db.close()
