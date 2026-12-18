# ClickMaker architecture

Windows desktop clone of the OpusClip core loop. Single user, local-first.

## Stack

| layer | choice | why |
| --- | --- | --- |
| Shell | Electron (plain JS main + preload) | native file dialogs, tray, auto-start, OAuth windows |
| UI | React 18 + TypeScript + Vite + Tailwind | Garden's stack |
| Engine | Python 3.12, FastAPI + uvicorn on 127.0.0.1, random port + per-launch token | FFmpeg, Whisper, OpenCV and AI SDK ecosystem is Python |
| DB | SQLite (WAL) in `%APPDATA%\ClickMaker\clickmaker.db` | zero setup, survives restarts |
| Secrets | Windows Credential Manager via `keyring`, file fallback | API keys and OAuth tokens never in the DB |
| Media | FFmpeg 7 (BtbN GPL build, has AMF/NVENC/QSV) | encode/decode, filters, libass captions |
| Transcribe | faster-whisper (CPU int8 on AMD) or OpenAI whisper-1 (cloud) or user SRT | word timestamps |
| Clip AI | Claude / OpenAI / Ollama, chosen in Settings; offline heuristic fallback | app always works, even with no key |
| Reframe | OpenCV face detection on 2 fps low-res frames, smoothed path, sendcmd crop | cheap on 4K/10 h inputs |

## Large files and UHD

- The source is never copied or uploaded. Projects store its path; FFmpeg seeks with `-ss` before `-i`.
- Audio is extracted once to 16 kHz mono FLAC; video analysis decodes at 2 fps scaled to 480 px wide.
- Each clip segment is its own fast-seek input; segments are concatenated in one filter graph.
- Previews render at 540x960 (fast). Exports render on demand at 1080x1920, 2160x3840 (UHD) or native.
- Encoder auto-pick: `hevc_amf`/`h264_amf` (AMD) > NVENC > QSV > libx264/libx265. UHD H.264 uses level 5.2, 45 Mbps.
- UHD honesty: a 9:16 crop of 16:9 4K is 1215x2160 of real pixels; UHD vertical upscales it with lanczos. Fit layout and vertical 4K sources are native UHD.

## Pipeline stages (Project.stage)

`queued -> import (probe, audio) -> transcribe -> curate -> refine (snap, reframe tracks) -> render (previews) -> complete`
Failures set `failed` with error; retry resumes at the failed stage because each stage's output is persisted.

## Schema (SQLite)

```sql
projects(id TEXT PK, title, source_path, duration_ms, width, height, fps, has_audio,
  language, stage, progress REAL, stage_detail, error, model, prompt, recipe_id, brand_kit_id,
  curation_json, render_json, srt_path, created_at, updated_at)
words(project_id, idx, start_ms, end_ms, text, PRIMARY KEY(project_id, idx))
clips(id TEXT PK, project_id, run_id, rank, title, description, hashtags_json, hook_text,
  ranges_json, duration_ms, score, score_hook, score_flow, score_value, score_trend,
  score_relevance, reason, reaction, edit_json, preview_path, thumb_path, created_at, updated_at)
reframe(clip_id PK, track_json, layout)
brand_kits(id PK, name, is_default, json, created_at)
recipes(id PK, name, is_builtin, is_default, json, created_at)
collections(id PK, name, created_at)  collection_items(collection_id, clip_id, PK both)
social_accounts(id PK, platform, ext_id, name, avatar, meta_json, status, created_at)
posts(id PK, clip_id, account_id, title, description, privacy, publish_at, status,
  ext_url, error, attempts, created_at, updated_at)
jobs(id PK, kind, ref_id, status, progress, detail, error, result_json, created_at, updated_at)
```

## Engine API (all need header `X-CM-Token`, media URLs take `?t=`)

```
GET  /health   GET /system   GET|PUT /settings   POST /settings/test-ai
POST /probe                      {path}
GET  /projects  POST /projects   GET|DELETE /projects/{id}
POST /projects/{id}/cancel | retry | reprompt
GET  /projects/{id}/transcript   GET /projects/{id}/clips?sort=score|time
GET|PATCH /clips/{id}   POST /clips/{id}/preview
POST /exports  {clip_ids, quality, codec, out_dir, srt, xml}
GET  /jobs/{id}   GET /jobs?active=1
GET  /media?path=&t=            (range requests, data dir + project sources only)
CRUD /brand-kits  /recipes  /collections (+ /collections/{id}/items)
GET  /social/accounts   POST /social/connect/{youtube|tiktok}   POST /social/connect/meta {user_token}
DELETE /social/accounts/{id}
GET|POST /posts   DELETE /posts/{id}   POST /posts/{id}/retry
```

## Posting

| platform | auth | upload |
| --- | --- | --- |
| YouTube | Google OAuth installed app, loopback redirect, your own client ID | resumable `videos.insert`, `#Shorts` |
| TikTok | Login Kit Desktop, `http://127.0.0.1:<port>/callback/`, PKCE (hex SHA256) | Content Posting API FILE_UPLOAD, 10 MB chunks; unaudited apps post SELF_ONLY |
| Instagram Reels | Facebook Login (desktop window, `login_success.html`), page -> IG business id | `media?upload_type=resumable` -> rupload -> `media_publish` |
| Facebook Page Reels | same login, page token | `video_reels` start -> rupload -> finish |

Scheduled posts run inside the engine while ClickMaker is open or minimised to the tray. ClickMaker can
start with Windows. Posts missed while the PC was off go out on next start (flagged "late").

## Build order

1. Engine pipeline on a real file (thin slice: import -> clips -> preview).
2. UI: Home, Submit, Project/Results, Export.
3. Editor, Brand kits, Recipes, Collections.
4. Accounts, Post dialog, Calendar, scheduler.
