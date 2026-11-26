"""ASS subtitle generation (karaoke-style word highlight) + optional title card."""
from __future__ import annotations

from pathlib import Path

from app.services.analyzer import flatten_words

PUNCT_BREAK = (".", "?", "!", ",", ";", ":", "…")

# colours are &HAABBGGRR. In ASS karaoke, Primary = already-spoken word, Secondary = upcoming words.
STYLES = {
    "classic":  dict(font="Arial", size=72, bold=1, primary="&H0000D7FF", secondary="&H00FFFFFF", outline=5, shadow=2, align=2, margin_v=380, upper=False),
    "bold_pop": dict(font="Arial Black", size=96, bold=1, primary="&H0000FFFF", secondary="&H00FFFFFF", outline=8, shadow=0, align=5, margin_v=0, upper=True),
    "minimal":  dict(font="Arial", size=58, bold=0, primary="&H00FFFFFF", secondary="&H00FFFFFF", outline=3, shadow=1, align=2, margin_v=300, upper=False),
}
STYLE_NAMES = list(STYLES)


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _clean(text: str) -> str:
    return text.replace("{", "(").replace("}", ")").replace("\\", "").replace("\n", " ").strip()


def words_in_range(segments: list[dict], start: float, end: float) -> list[dict]:
    return [w for w in flatten_words(segments) if w["end"] > start and w["start"] < end and w["word"].strip()]


def group_words(words: list[dict], max_words: int = 4) -> list[list[dict]]:
    """Group into lines of 2-4 words, breaking on punctuation or pauses."""
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        brk = (
            len(cur) >= max_words
            or (len(cur) >= 2 and w["word"].strip().endswith(PUNCT_BREAK))
            or (nxt is not None and nxt["start"] - w["end"] > 0.7)
        )
        if brk or nxt is None:
            groups.append(cur)
            cur = []
    # merge a trailing single-word group into the previous one when it fits
    if len(groups) >= 2 and len(groups[-1]) == 1 and len(groups[-2]) < max_words:
        groups[-2].extend(groups.pop())
    return groups


def _wrap_title(title: str, width: int = 22) -> str:
    lines, cur = [], ""
    for word in _clean(title).split():
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return "\\N".join(lines[:3])


def build_ass(words: list[dict], clip_start: float, clip_end: float, style: str = "classic",
              title: str | None = None, show_subtitles: bool = True, title_seconds: float = 1.5) -> str:
    st = STYLES.get(style, STYLES["classic"])
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Sub,{st['font']},{st['size']},{st['primary']},{st['secondary']},&H00000000,&H80000000,{st['bold']},0,0,0,100,100,0,0,1,{st['outline']},{st['shadow']},{st['align']},60,60,{st['margin_v']},1
Style: Title,Arial Black,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,6,3,8,70,70,260,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    events: list[str] = []
    if title:
        events.append(f"Dialogue: 1,{_ts(0)},{_ts(title_seconds)},Title,,0,0,0,,{{\\fad(150,250)}}{_wrap_title(title)}")
    if show_subtitles:
        groups = group_words([w for w in words if clip_start - 0.05 <= w["start"] <= clip_end + 0.05])
        for gi, g in enumerate(groups):
            g_start = g[0]["start"] - clip_start
            g_end = g[-1]["end"] - clip_start
            if gi + 1 < len(groups):  # hold the line until the next one starts (avoids flicker on tiny gaps)
                nxt = groups[gi + 1][0]["start"] - clip_start
                if 0 < nxt - g_end < 0.35:
                    g_end = nxt
            parts = []
            for i, w in enumerate(g):
                nxt_start = g[i + 1]["start"] if i + 1 < len(g) else w["end"]
                k = max(1, int(round((nxt_start - w["start"]) * 100)))
                text = _clean(w["word"])
                if st["upper"]:
                    text = text.upper()
                parts.append(f"{{\\k{k}}}{text}")
            events.append(f"Dialogue: 0,{_ts(g_start)},{_ts(g_end)},Sub,,0,0,0,,{' '.join(parts)}")
    return header + "\n".join(events) + "\n"


def write_ass(path: Path, *args, **kwargs) -> Path:
    path.write_text(build_ass(*args, **kwargs), encoding="utf-8")
    return path


def build_srt(words: list[dict], clip_start: float) -> str:
    """Plain SRT export (same grouping) for use in other editors."""
    def ts(t: float) -> str:
        ms = int(round(max(0, t) * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    out = []
    for i, g in enumerate(group_words(words), 1):
        out.append(f"{i}\n{ts(g[0]['start'] - clip_start)} --> {ts(g[-1]['end'] - clip_start)}\n"
                   + " ".join(_clean(w["word"]) for w in g) + "\n")
    return "\n".join(out)
