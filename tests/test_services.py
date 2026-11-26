import json

import pytest

from app.schemas import ProjectCreate
from app.services import analyzer, clipper, downloader, llm, music, scoring, subtitles
from app.services.analyzer import LLMHighlight


# ---- URL allow-list --------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "http://youtube.com/watch?v=dQw4w9WgXcQ&t=30",
    "https://youtu.be/dQw4w9WgXcQ?si=abc", "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
])
def test_valid_youtube_urls_normalised(url):
    assert downloader.validate_youtube_url(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.mark.parametrize("url", [
    "https://evil.com/watch?v=dQw4w9WgXcQ", "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com@evil.com/watch?v=dQw4w9WgXcQ", "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
    "file:///C:/Windows/win.ini", "https://www.youtube.com/", "https://www.youtube.com/watch?v=a;rm -rf /",
    "https://www.youtube.com:8080/watch?v=dQw4w9WgXcQ", "javascript:alert(1)", "not a url",
])
def test_invalid_urls_rejected(url):
    with pytest.raises(ValueError):
        downloader.validate_youtube_url(url)


# ---- schemas ---------------------------------------------------------------------
def test_project_create_ranges():
    assert ProjectCreate(url="https://youtu.be/dQw4w9WgXcQ").num_clips == 5
    for bad in ({"num_clips": 0}, {"num_clips": 16}, {"min_len": 14}, {"max_len": 61}, {"min_len": 40, "max_len": 20},
                {"subtitle_style": "comic"}, {"language": "x1"}):
        with pytest.raises(ValueError):
            ProjectCreate(url="https://youtu.be/dQw4w9WgXcQ", **bad)


# ---- analyzer --------------------------------------------------------------------
def make_segments(total=300, words_per_sentence=8, word_len=0.5):
    """Sentences of 8 words (4s) back to back, one segment per sentence."""
    segs, t, i = [], 0.0, 0
    while t + words_per_sentence * word_len <= total:
        words = [{"start": round(t + k * word_len, 3), "end": round(t + (k + 1) * word_len - 0.05, 3),
                  "word": f" w{i}_{k}" + ("." if k == words_per_sentence - 1 else "")} for k in range(words_per_sentence)]
        segs.append({"start": t, "end": t + words_per_sentence * word_len, "text": "x", "words": words})
        t += words_per_sentence * word_len
        i += 1
    return segs


def test_sentence_boundaries_and_snap():
    segs = make_segments()
    starts, ends = analyzer.sentence_boundaries(segs)
    assert starts[0] == 0 and starts[1] == pytest.approx(4.0)
    s, e = analyzer.snap(10.3, 41.0, starts, ends, 20, 45, 300)
    assert s == pytest.approx(12.0) or s == pytest.approx(8.0)
    assert s in starts and e in ends and 20 <= e - s <= 45


def test_snap_respects_max_length_and_rejects_too_short():
    segs = make_segments()
    starts, ends = analyzer.sentence_boundaries(segs)
    s, e = analyzer.snap(0, 200, starts, ends, 15, 30, 300)
    assert e - s <= 30
    assert analyzer.snap(298, 299, starts, ends, 20, 45, 300) is None


def test_refine_removes_overlaps_sorts_by_quality_and_limits():
    segs = make_segments()
    raw = [
        LLMHighlight(start=0, end=30, title="A", quality=6),
        LLMHighlight(start=5, end=35, title="overlaps A", quality=9),   # best, wins the overlap
        LLMHighlight(start=100, end=130, title="B", quality=7),
        LLMHighlight(start=200, end=230, title="C", quality=3),
        LLMHighlight(start=-5, end=10, title="bad", quality=10),
        LLMHighlight(start=50, end=40, title="inverted", quality=10),
    ]
    out = analyzer.refine(raw, segs, 300, num_clips=2, min_len=20, max_len=45)
    assert [h["title"] for h in out] == ["overlaps A", "B"]
    assert all(20 * 0.8 <= h["end"] - h["start"] <= 45 for h in out)


def test_make_windows_overlap():
    segs = make_segments(total=1500)
    wins = analyzer.make_windows(segs)
    assert len(wins) >= 3
    assert wins[1][0] == analyzer.WINDOW_SECONDS - analyzer.OVERLAP_SECONDS


def test_llm_highlight_normalises_category_and_quality():
    h = LLMHighlight(start=1, end=30, title="t", category="Hilarious", quality="abc")
    assert h.category == "hook" and h.quality == 5.0


def test_llm_json_retry_with_corrective_prompt(monkeypatch):
    calls = []

    def fake_post(model, messages, timeout):
        calls.append(len(messages))
        return "not json at all" if len(calls) == 1 else json.dumps(
            {"highlights": [{"start": 1, "end": 31, "title": "ok", "category": "funny", "reason": "r"}]})

    monkeypatch.setattr(llm, "_post_chat", fake_post)
    res = llm.chat_json("m", "sys", "user", analyzer.LLMHighlightList)
    assert res.highlights[0].title == "ok"
    assert calls == [2, 4]  # second attempt carries the corrective message


def test_llm_gives_up_after_retries(monkeypatch):
    monkeypatch.setattr(llm, "_post_chat", lambda *a, **k: "{}")
    with pytest.raises(llm.LLMError):
        llm.chat_json("m", "s", "u", analyzer.LLMHighlightList, retries=1)


def test_find_highlights_end_to_end_with_stub_llm(monkeypatch):
    segs = make_segments(total=900)

    def fake_chat(model, system, user, schema, **kw):
        return schema.model_validate({"highlights": [
            {"start": 30, "end": 60, "title": "one", "category": "story", "reason": "r", "hook_text": "h", "quality": 8},
            {"start": 500, "end": 530, "title": "two", "category": "debate", "reason": "r", "quality": 9}]})

    monkeypatch.setattr(llm, "chat_json", fake_chat)
    out = analyzer.find_highlights(segs, 900, 2, 20, 45, "m")
    assert [h["title"] for h in out] == ["two", "one"]


def test_find_highlights_propagates_unavailable(monkeypatch):
    def boom(*a, **k):
        raise llm.LLMUnavailable("Ollama is not reachable")
    monkeypatch.setattr(llm, "chat_json", boom)
    with pytest.raises(llm.LLMUnavailable):
        analyzer.find_highlights(make_segments(), 300, 2, 20, 45, "m")


# ---- scoring ---------------------------------------------------------------------
def test_score_combines_clamped_subscores(monkeypatch):
    payload = {"hook": {"score": 30, "explanation": "great"}, "curiosity": {"score": 20, "explanation": "x"},
               "emotion": {"score": "15", "explanation": "y"}, "shareability": {"score": -4, "explanation": "z"}}
    monkeypatch.setattr(llm, "_post_chat", lambda *a, **k: json.dumps(payload))
    score, bd = scoring.score_clip("m", "some text")
    assert score == 25 + 20 + 15 + 0 and set(bd) == {"hook", "curiosity", "emotion", "engagement"}
    assert bd["hook"]["explanation"] == "great"


def test_score_falls_back_to_heuristic_when_llm_down(monkeypatch):
    def down(*a, **k):
        raise llm.LLMUnavailable("down")
    monkeypatch.setattr(llm, "_post_chat", down)
    score, bd = scoring.score_clip("m", "Why does this happen? Wow!", "hook", 8)
    assert 0 < score <= 100 and all(0 <= v["score"] <= 25 for v in bd.values())


# ---- subtitles -------------------------------------------------------------------
def test_group_words_sizes():
    words = [{"start": i * 0.4, "end": i * 0.4 + 0.35, "word": f"w{i}" + ("," if i == 6 else "")} for i in range(12)]
    groups = subtitles.group_words(words)
    assert all(1 <= len(g) <= 4 for g in groups) and sum(len(g) for g in groups) == 12


def test_ass_contains_karaoke_title_and_styles():
    words = [{"start": 10 + i * 0.4, "end": 10.35 + i * 0.4, "word": f" word{i}"} for i in range(8)]
    for style in subtitles.STYLE_NAMES:
        ass = subtitles.build_ass(words, 9.7, 14, style, title="My {great} title that is fairly long")
        assert "[Events]" in ass and "\\k" in ass and "Style: Title" in ass and "Dialogue: 1" in ass
        assert "{great}" not in ass  # override braces sanitised
    assert "WORD0" in subtitles.build_ass(words, 9.7, 14, "bold_pop")
    assert "\\k" not in subtitles.build_ass(words, 9.7, 14, "classic", title="T", show_subtitles=False).split("[Events]")[1]


def test_ass_timestamp_format_and_srt():
    assert subtitles._ts(3661.5) == "1:01:01.50"
    words = [{"start": 1.0, "end": 1.4, "word": "Hello"}, {"start": 1.5, "end": 2.0, "word": "world."}]
    assert "00:00:00,000 --> 00:00:01,000" in subtitles.build_srt(words, 1.0)


# ---- clipper ---------------------------------------------------------------------
def test_filter_graph_structure(tmp_path):
    spec = clipper.RenderSpec(source=tmp_path / "s.mp4", out_path=tmp_path / "o.mp4", start=10, end=40,
                              video_duration=100, ass_name="a.ass", workdir=tmp_path)
    assert spec.cut_start == pytest.approx(9.7) and spec.cut_end == pytest.approx(40.5)
    fc, has_music = clipper.build_filter_complex(spec, None)
    assert not has_music and "boxblur" in fc and "1080:1920" in fc and "ass=a.ass" in fc and "[vout]" in fc
    spec.music = tmp_path / "m.mp3"
    fc, has_music = clipper.build_filter_complex(spec, None)
    assert has_music and "sidechaincompress" in fc and "[aout]" in fc and "afade=t=in" in fc
    fc, _ = clipper.build_filter_complex(spec, (300, 608, 1080))
    assert "crop=608:1080:300:0" in fc


def test_preroll_clamped_to_video_bounds(tmp_path):
    spec = clipper.RenderSpec(source=tmp_path / "s", out_path=tmp_path / "o", start=0.1, end=99.9, video_duration=100)
    assert spec.cut_start == 0 and spec.cut_end == 100


def test_music_resolution_blocks_traversal(env):
    assert music.resolve_track("../storage/x.mp3") is None and music.resolve_track(None) is None
