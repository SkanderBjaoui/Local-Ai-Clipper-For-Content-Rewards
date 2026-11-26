# Graph Report - Content_creation_APP  (2026-11-25)

## Corpus Check
- 55 files · ~22,022 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 7 file(s) not represented in the graph (top: (none) 2, .ini 2, .example 1)

## Summary
- 558 nodes · 1736 edges · 30 communities (18 shown, 12 thin omitted)
- Extraction: 98% EXTRACTED · 2% INFERRED · 0% AMBIGUOUS · INFERRED: 40 edges (avg confidence: 0.87)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `cafd118d`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- User
- post
- render_clip_files
- llm.py
- Settings
- pipeline.py
- test_pipeline.py
- create_app
- test_services.py
- subtitles.py
- scoring.py
- rate_limit.py
- schemas/__init__.py
- analyzer.py
- JobRunner
- ClipForge
- LLMHighlight
- app.js
- downloader.py
- paths.py
- app_settings.py
- stubbed

## God Nodes (most connected - your core abstractions)
1. `User` - 52 edges
2. `login()` - 38 edges
3. `post()` - 37 edges
4. `get_settings()` - 34 edges
5. `make_user()` - 34 edges
6. `render()` - 31 edges
7. `log_action()` - 27 edges
8. `get()` - 25 edges
9. `create_project_from_file()` - 22 edges
10. `render_clip_files()` - 21 edges

## Surprising Connections (you probably didn't know these)
- `Rules that must not regress` --references--> `_transcribe()`  [INFERRED]
  CLAUDE.md → app/services/pipeline.py
- `Rules that must not regress` --references--> `resolve_user_file()`  [INFERRED]
  CLAUDE.md → app/services/paths.py
- `Rules that must not regress` --references--> `csrf_token()`  [INFERRED]
  CLAUDE.md → tests/conftest.py
- `Rules that must not regress` --references--> `validate_youtube_url()`  [INFERRED]
  CLAUDE.md → app/services/downloader.py
- `fake_chat()` --calls--> `LLMError`  [EXTRACTED]
  tests/test_pipeline.py → app/services/llm.py

## Import Cycles
- None detected.

## Communities (30 total, 12 thin omitted)

### Community 0 - "User"
Cohesion: 0.08
Nodes (58): client_ip(), get_csrf_token(), get_current_user(), get_current_user_optional(), login_user(), require_admin(), verify_csrf(), hash_password() (+50 more)

### Community 1 - "post"
Cohesion: 0.10
Nodes (44): csrf_token(), login(), make_project(), make_user(), post(), _api_post(), test_admin_cannot_lock_out_last_admin_or_self(), test_admin_deactivate_blocks_login() (+36 more)

### Community 2 - "render_clip_files"
Cohesion: 0.07
Nodes (33): get_settings(), build_filter_complex(), detect_face_crop_x(), _detect_face_crop_x(), make_thumbnail(), render(), RenderSpec, ffmpeg_bin() (+25 more)

### Community 3 - "llm.py"
Cohesion: 0.18
Nodes (9): chat_json(), list_models(), LLMError, LLMUnavailable, _post_chat(), down(), boom(), test_llm_gives_up_after_retries() (+1 more)

### Community 5 - "pipeline.py"
Cohesion: 0.09
Nodes (18): Base, AuditLog, Clip, Job, Highlight, Transcript, Setting, breakdown() (+10 more)

### Community 6 - "test_pipeline.py"
Cohesion: 0.10
Nodes (25): Project, ProjectOptions, _analyze(), _cleanup(), _download(), PipelineError, _render(), run_project() (+17 more)

### Community 7 - "create_app"
Cohesion: 0.12
Nodes (12): init_engine(), create_app(), http_error(), lifespan(), unhandled(), validation_error(), _run_migrations(), _wants_json() (+4 more)

### Community 8 - "test_services.py"
Cohesion: 0.33
Nodes (7): make_segments(), test_find_highlights_end_to_end_with_stub_llm(), test_find_highlights_propagates_unavailable(), test_make_windows_overlap(), test_refine_removes_overlaps_sorts_by_quality_and_limits(), test_sentence_boundaries_and_snap(), test_snap_respects_max_length_and_rejects_too_short()

### Community 9 - "subtitles.py"
Cohesion: 0.19
Nodes (11): clip_text(), build_ass(), build_srt(), _clean(), group_words(), _ts(), words_in_range(), _wrap_title() (+3 more)

### Community 10 - "scoring.py"
Cohesion: 0.17
Nodes (8): combine(), heuristic(), score_clip(), ScoreResult, SubScore, test_score_combines_clamped_subscores(), test_score_falls_back_to_heuristic_when_llm_down(), down()

### Community 12 - "schemas/__init__.py"
Cohesion: 0.16
Nodes (4): ProjectCreate, _ProjectSettings, ProjectUpload, test_project_create_ranges()

### Community 13 - "analyzer.py"
Cohesion: 0.29
Nodes (9): find_highlights(), flatten_words(), make_windows(), _nearest(), _overlap(), refine(), sentence_boundaries(), snap() (+1 more)

### Community 15 - "ClipForge"
Cohesion: 0.18
Nodes (10): 1. Install (Windows 10/11, PowerShell), 2. Run, 3. User guide, 4. Configuration (`.env`), 5. Troubleshooting, 6. Architecture, 7. Tests, 8. Development with graphify (+2 more)

### Community 16 - "LLMHighlight"
Cohesion: 0.33
Nodes (3): LLMHighlight, LLMHighlightList, test_llm_highlight_normalises_category_and_quality()

### Community 17 - "app.js"
Cohesion: 0.33
Nodes (6): api(), barChart(), css(), hbar(), pollList(), toast()

### Community 18 - "downloader.py"
Cohesion: 0.11
Nodes (11): download(), DownloadError, DownloadResult, validate_youtube_url(), ClipForge – notes for AI assistants, Commands, Rules that must not regress, Use the knowledge graph first (+3 more)

### Community 24 - "paths.py"
Cohesion: 0.09
Nodes (25): dashboard(), api_project(), api_projects(), _check_quota(), create_project(), create_project_from_file(), _music_options(), admin_get_project() (+17 more)

### Community 25 - "app_settings.py"
Cohesion: 0.46
Nodes (5): defaults(), get_all(), get_bool(), get_int(), set_many()

## Knowledge Gaps
- **12 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `get_settings()` connect `render_clip_files` to `User`, `llm.py`, `Settings`, `pipeline.py`, `test_pipeline.py`, `create_app`, `paths.py`, `app_settings.py`?**
  _High betweenness centrality (0.068) - this node is a cross-community bridge._
- **Should `User` be split into smaller, more focused modules?**
  _Cohesion score 0.07815230961298376 - nodes in this community are weakly interconnected._
- **Why does `User` connect `User` to `paths.py`, `pipeline.py`, `test_pipeline.py`?**
  _High betweenness centrality (0.044) - this node is a cross-community bridge._
- **Should `post` be split into smaller, more focused modules?**
  _Cohesion score 0.1033182503770739 - nodes in this community are weakly interconnected._
- **Why does `post()` connect `post` to `User`, `paths.py`, `pipeline.py`?**
  _High betweenness centrality (0.029) - this node is a cross-community bridge._
- **Should `render_clip_files` be split into smaller, more focused modules?**
  _Cohesion score 0.073224043715847 - nodes in this community are weakly interconnected._
- **Should `pipeline.py` be split into smaller, more focused modules?**
  _Cohesion score 0.08763693270735524 - nodes in this community are weakly interconnected._