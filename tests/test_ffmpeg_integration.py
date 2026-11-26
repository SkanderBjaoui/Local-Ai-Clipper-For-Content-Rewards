"""Runs the real FFmpeg binary on a synthetic video (skipped if FFmpeg is not installed)."""
import json
import shutil
import subprocess

import pytest

from app.config import get_settings
from app.services import clipper, subtitles
from app.services.ffmpeg import run_ffmpeg

pytestmark = pytest.mark.skipif(shutil.which(get_settings().ffmpeg_path) is None, reason="ffmpeg not installed")


def probe(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        pytest.skip("ffprobe missing")
    out = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    d = tmp_path_factory.mktemp("media")
    src = d / "src.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=14", "-f", "lavfi", "-i", "sine=f=330:d=14",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", src])
    music = d / "bgm.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=f=110:d=5", music])
    return src, music


def _render(tmp_path, source, **kw):
    src, music = source
    words = [{"start": 3 + i * 0.4, "end": 3.35 + i * 0.4, "word": f" word{i}"} for i in range(16)]
    spec = clipper.RenderSpec(source=src, out_path=tmp_path / "out.mp4", start=3, end=11, video_duration=14,
                              workdir=tmp_path, **kw)
    if kw.pop("with_music", False):
        spec.music = music
    subtitles.write_ass(tmp_path / "c.ass", words, spec.cut_start, spec.cut_end, "bold_pop", title="Hello world title")
    spec.ass_name = "c.ass"
    seen = []
    clipper.render(spec, progress_cb=seen.append)
    return spec, seen


def test_render_vertical_with_blur_subtitles_and_progress(tmp_path, source):
    spec, seen = _render(tmp_path, source)
    info = probe(tmp_path / "out.mp4")
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"], v["codec_name"]) == (1080, 1920, "h264")
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert float(info["format"]["duration"]) == pytest.approx(spec.duration, abs=0.3)
    assert seen and seen[-1] > 0.9


def test_render_with_music_ducking_and_thumbnail(tmp_path, source):
    src, music = source
    spec = clipper.RenderSpec(source=src, out_path=tmp_path / "m.mp4", start=2, end=10, video_duration=14,
                              workdir=tmp_path, music=music)
    clipper.render(spec)
    assert any(s["codec_type"] == "audio" for s in probe(tmp_path / "m.mp4")["streams"])
    clipper.make_thumbnail(tmp_path / "m.mp4", tmp_path / "t.jpg")
    assert (tmp_path / "t.jpg").stat().st_size > 1000


def test_spaces_in_paths(tmp_path, source):
    src, _ = source
    d = tmp_path / "my project dir"
    d.mkdir()
    spec = clipper.RenderSpec(source=src, out_path=d / "o p.mp4", start=1, end=7, video_duration=14, workdir=d)
    ass = "c.ass"
    subtitles.write_ass(d / ass, [], 0, 6, title="Spaces ok")
    spec.ass_name = ass
    clipper.render(spec)
    assert (d / "o p.mp4").exists()
