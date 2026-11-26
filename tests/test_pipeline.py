"""Pipeline orchestration with the heavy tools stubbed (network, Whisper, Ollama, FFmpeg)."""
import json

import pytest

from app.models import Clip, Project
from app.services import clipper, downloader, llm, pipeline, transcriber

from conftest import make_user
from test_services import make_segments


@pytest.fixture
def stubbed(monkeypatch):
    def fake_download(url, workdir, max_minutes, language=None, progress_cb=None):
        workdir.mkdir(parents=True, exist_ok=True)
        f = workdir / "source.mp4"
        f.write_bytes(b"video")
        if progress_cb:
            progress_cb(0.5)
        return downloader.DownloadResult(f, "Stub video", 200.0, "Chan", "en", None)

    monkeypatch.setattr(downloader, "download", fake_download)
    monkeypatch.setattr(transcriber, "extract_audio", lambda v, w: w.write_bytes(b"wav"))
    monkeypatch.setattr(transcriber, "transcribe", lambda *a, **k: {
        "language": "en", "text": "hello", "segments": make_segments(200), "device": "cpu"})

    def fake_chat(model, system, user, schema, **kw):
        if schema.__name__ == "LLMHighlightList":
            return schema.model_validate({"highlights": [
                {"start": 20, "end": 50, "title": "First", "category": "story", "reason": "r", "quality": 9},
                {"start": 100, "end": 130, "title": "Second", "category": "funny", "reason": "r", "quality": 6}]})
        raise llm.LLMError("no scoring in tests")  # -> heuristic score

    monkeypatch.setattr(llm, "chat_json", fake_chat)

    def fake_render(spec, progress_cb=None):
        spec.out_path.write_bytes(b"mp4")
        if progress_cb:
            progress_cb(1.0)

    monkeypatch.setattr(clipper, "render", fake_render)
    monkeypatch.setattr(clipper, "make_thumbnail", lambda v, o, at=0.9: o.write_bytes(b"jpg"))


def _project(db, **opts):
    u = make_user(db, "alice")
    p = Project(user_id=u.id, source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", status="queued",
                options_json=json.dumps({"num_clips": 2, "min_len": 20, "max_len": 45, **opts}))
    db.add(p)
    db.commit()
    return u, p


def test_full_run_completes_with_clips_jobs_and_cleanup(db, stubbed):
    u, p = _project(db)
    pipeline.run_project(p.id)
    db.expire_all()
    p = db.get(Project, p.id)
    assert p.status == "completed" and p.progress == 100 and p.error_message is None
    assert p.title == "Stub video" and p.transcript.language == "en" and len(p.highlights) == 2
    assert [j.type for j in p.jobs] == ["downloading", "transcribing", "analyzing", "rendering"]
    assert all(j.status == "completed" for j in p.jobs)
    clips = db.query(Clip).filter_by(project_id=p.id).order_by(Clip.viral_score.desc()).all()
    assert len(clips) == 2 and all(c.status == "ready" and c.user_id == u.id and 0 < c.viral_score <= 100 for c in clips)
    assert not (pipeline.paths.project_dir(u.id, p.id, create=False) / "audio.wav").exists()  # cleanup


def test_rerun_is_resumable_and_does_not_duplicate(db, stubbed, monkeypatch):
    u, p = _project(db)
    pipeline.run_project(p.id)
    p = db.get(Project, p.id)
    db.refresh(p)
    p.status = "queued"
    db.commit()
    monkeypatch.setattr(downloader, "download", lambda *a, **k: pytest.fail("download must be skipped"))
    pipeline.run_project(p.id)
    db.expire_all()
    assert db.query(Clip).filter_by(project_id=p.id).count() == 2


def test_delete_source_option(db, stubbed):
    u, p = _project(db, delete_source=True)
    pipeline.run_project(p.id)
    db.expire_all()
    p = db.get(Project, p.id)
    assert p.status == "completed" and p.local_video_path is None
    assert not (pipeline.paths.project_dir(u.id, p.id, create=False) / "source.mp4").exists()


def test_failure_is_recorded_with_helpful_message(db, stubbed, monkeypatch):
    def down(*a, **k):
        raise llm.LLMUnavailable("Ollama is not reachable at http://localhost:11434. Start Ollama and try again.")
    monkeypatch.setattr(llm, "chat_json", down)
    u, p = _project(db)
    pipeline.run_project(p.id)
    db.expire_all()
    p = db.get(Project, p.id)
    assert p.status == "failed" and "Ollama" in p.error_message
    assert {j.type: j.status for j in p.jobs}["analyzing"] == "failed"
    assert p.transcript is not None  # finished stages are kept for Retry


def test_quota_blocks_download(db, stubbed):
    u, p = _project(db)
    u.storage_quota_mb = 100
    db.commit()
    (pipeline.paths.user_dir(u.id)).mkdir(parents=True, exist_ok=True)
    (pipeline.paths.user_dir(u.id) / "big.bin").write_bytes(b"0" * (101 * 1024 * 1024))
    pipeline.run_project(p.id)
    db.expire_all()
    p = db.get(Project, p.id)
    assert p.status == "failed" and "quota" in p.error_message.lower()
