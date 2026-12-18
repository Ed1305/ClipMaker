# Recon map: OpusClip (opus.pro), rebuilt as a Windows desktop app

Scope: the core loop only. Import a long video, let AI find the best moments, turn them into
vertical captioned shorts with a virality score, polish them, then export or post/schedule to
social platforms. Billing, credits, teams, mobile apps and Opus's newer generative products
(Agent Opus, Opus Labs, dubbing, eye-contact) are out of v1.
For: Garden's own use first (single user, local-first, runs on his Windows PC). Sellable later.
Platform translation: web SaaS (original) -> Windows desktop (clone). Processing moves from their
cloud to the user's machine plus whichever AI APIs he chooses.
Date: 2026-12-14
Method: public sources only (help center, its llms.txt index, public OpenAPI spec, pricing page,
learning center, ToS). No account login, no app code, no network logging. `replica/screens/` is
empty: if you have your own OpusClip account, take reference screenshots of S03, S05, S07, S09
yourself and drop them there.

## Terms check

OpusClip's ToS bars scraping/crawling the service, reverse-engineering its models or algorithms,
and using its *output* to develop competing models. This recon only read public docs, which is
fine. Rules for the build: never feed OpusClip-generated clips or scores into your own training
or prompt-tuning data, and never script against their site. Their public API docs were read for
the data model only.

## Sources

| # | source | URL | notes |
| --- | --- | --- | --- |
| 1 | help center index (llms.txt) | https://help.opus.pro/llms.txt | ~250 articles; best feature list |
| 2 | intro / core workflow | https://help.opus.pro/docs/article/introduction-to-opusclip.md | upload -> customise -> get clips -> edit -> post |
| 3 | OpusClip 4.0 changes | https://help.opus.pro/docs/article/what-changed-in-opusclip-4-0.md | Submit page is now Recipe-first; Brand Templates renamed Brand Kits |
| 4 | Recipes | https://help.opus.pro/docs/article/how-to-use-recipes.md | saved edit pipeline + optional Brand Kit |
| 5 | Virality score | https://help.opus.pro/docs/article/virality-score.md | 0-99; Hook, Flow, Value, Trend; grid/list; sorted by score |
| 6 | ClipAnything | https://help.opus.pro/docs/article/9947095-clip-anything.md | multimodal scene analysis + prompts; reframe 9:16 / 1:1 / 16:9 |
| 7 | Result page walkthrough | https://help.opus.pro/docs/article/get-clips-faq-1.md | titles/descriptions, transcript, like/dislike, sort by score or timeline |
| 8 | Clip length | https://help.opus.pro/docs/article/select-clip-length.md | default Auto (0-3 min) |
| 9 | Local uploads | https://help.opus.pro/docs/article/local-file-uploads.md | 10 GB, 10 h, MP4; no non-integer fps |
| 10 | Layouts | https://help.opus.pro/docs/article/apply-the-layouts.md | Fill / PIP / Split per clip or per segment |
| 11 | Scheduling | https://help.opus.pro/docs/article/schedule-clips.md | from results page or Calendar |
| 12 | Credits | https://help.opus.pro/docs/article/how-are-credits-consumed.md | 1 credit per source minute |
| 13 | Public OpenAPI spec | https://help.opus.pro/api-reference/openapi.json | project stages, clip fields, curation/render prefs, social posting |
| 14 | Pricing | https://www.opus.pro/pricing | which features are gated (= which matter) |
| 15 | Learning center | https://www.opus.pro/learning-center | tutorials: upload, co-pilot, ClipAnything, prompts |
| 16 | Terms of service | https://www.opus.pro/terms-of-service | clauses 8-10 (scraping, reverse eng., competing models) |

## Core loop

Drop in a long video, get back 10+ ranked, captioned, auto-reframed vertical shorts you can post
in one click.

## Screens

Desktop equivalents of the web screens. IDs are stable.

| ID | screen | how to reach | purpose | key components | states to build |
| --- | --- | --- | --- | --- | --- |
| S01 | Home / Projects | app launch, sidebar "Home" | import box at top + list of past projects | DropZone, LinkInput, ProjectCard grid, StageBadge, search | empty (first run), filled, processing cards, failed card |
| S02 | Import | drop a file / paste link on S01 | pick source, validate it | FilePicker, LinkInput, VideoMetaPreview (duration, fps, res), language select | idle, validating, unsupported (non-integer fps, too long), ready |
| S03 | Submit / Recipe | after import | decide *how* clips are made before processing | RecipePicker, model toggle (Prompt/Smart vs Basic), PromptInput, GenreSelect, ClipLengthSelect (Auto 0-3m...), TimeframeRangeSlider, AspectRatioToggle, BrandKitSelect, feature toggles (captions, emoji, keyword highlight, hook, B-roll, filler/silence removal), Topic keywords, "Get clips" button | default recipe, custom recipe, missing API key warning |
| S04 | Processing | after "Get clips"; also a card on S01 | show pipeline progress | StageStepper (Queued, Import, Transcribe, Curate, Refine/Reframe, Render), progress bar, ETA, cancel, log toggle | queued, running per stage, stalled, failed (retry), complete |
| S05 | Results | open a completed project | review generated clips | Grid/List toggle, ClipCard (9:16 preview, score badge, title, duration), sort (score / timeline order), filter, like/dislike, multi-select, bulk export, "Schedule", transcript side panel | loading, filled, all disliked (hidden), zero clips found (prompt too narrow) |
| S06 | Clip detail | click a ClipCard | one clip in depth | player, score breakdown (Hook / Flow / Value / Trend / prompt relevance), AI title + description + hashtags (regenerate, copy), transcript excerpt, prev/next clip | filled, regenerating copy |
| S07 | Editor | "Edit" on a clip | fine-tune the short | canvas preview, transcript editor (delete words = cut), timeline with segments, trim/extend handles, Layout menu (Fill/Fit/Split/PIP/Screen), manual reframe + subject tracking toggle, caption style panel, emoji/keyword highlight, text overlay, intro/outro card, music, B-roll, undo/redo, keyboard shortcuts | loading, editing, unsaved changes, rendering |
| S08 | Export dialog | "Export" from S05/S06/S07 | get files out | resolution (720/1080/4K), format, include SRT, Premiere/DaVinci XML, output folder, bulk progress | idle, rendering N of M, done (open folder), error |
| S09 | Post / Schedule dialog | "Post" from S05/S06 | publish a clip | account multi-select, per-platform title/description/hashtags, privacy (YouTube public/unlisted/private), thumbnail picker, Post now vs date-time picker | no accounts connected, ready, posting, posted (link), failed (reason) |
| S10 | Calendar | sidebar "Calendar" | see/manage scheduled posts | month/week view, post chips with platform icons, popup with Edit/Delete, "Schedule from here" | empty, filled, failed post badge |
| S11 | Social accounts | sidebar or S09 "Connect" | OAuth-link platforms | platform tiles (YouTube, TikTok, Instagram, Facebook Page, LinkedIn, X), connected account rows, reconnect/disconnect | not connected, connecting (browser handoff), connected, token expired |
| S12 | Brand Kits | sidebar "Brand" | reusable look | kit list, kit editor: logo + position, caption font/colour/stroke/shadow/size, highlight colours, default layout, intro/outro, music, watermark | none, list, editing |
| S13 | Recipes | S03 "See all recipes" / sidebar | reusable pipeline | built-in recipes, custom recipes, recipe editor (clipping settings + feature toggles), rename/duplicate/delete | built-in only, with custom |
| S14 | Collections | sidebar | group clips across projects | collection list, clip grid, add/remove, export all | empty, filled |
| S15 | Settings | sidebar | app config | AI provider + API keys, local model paths, GPU/CPU toggle, default output folder, storage used + clean-up, language, notifications, about/updates | first-run, saved, invalid key |

Total: 15 screens.

## Flows

```
F01 Turn a long video into shorts (the core loop)
    S01 -> S02 -> S03 -> S04 -> S05
    happy path clicks: 3 (drop file, pick recipe/accept default, Get clips)
    edge: file > 10 h or huge; non-integer fps / VFR (normalise with FFmpeg rather than reject);
          no speech (music/gaming) -> needs visual analysis; unsupported language;
          AI API down / key invalid; app closed mid-processing (resume from last stage);
          zero clips match the prompt

F02 Pick the best clips
    S05 -> S06 -> back to S05
    happy path clicks: 1 per clip (sort is already by score)
    edge: user dislikes all; wants timeline order; wants more clips -> re-prompt same video
          without re-transcribing

F03 Edit a clip
    S05 -> S07 -> (save) S05
    happy path clicks: ~4 (open, change caption style, trim, save)
    edge: transcript edit should not break overlays (elements anchored to footage);
          speaker leaves frame -> tracking fallback; two speakers -> split layout

F04 Export clips
    S05 (multi-select) -> S08 -> open folder
    happy path clicks: 3
    edge: disk full; 4K source vs 1080 target; burned-in vs separate SRT

F05 Post a clip now
    S05 -> S09 -> post -> link shown
    happy path clicks: 3 (Post, tick accounts, Publish)
    edge: no account connected (inline connect); TikTok requires app audit for public posts;
          Instagram needs Business/Creator account; YouTube posts as normal video if >3 min or
          not vertical; platform rate limits

F06 Schedule clips
    S05 -> S09 (pick date/time) -> S10
    happy path clicks: 4
    edge: PC is OFF at the scheduled time (biggest desktop-specific problem, see hard parts);
          time zone; delete/edit before publish

F07 Connect a social account
    S11 -> system browser OAuth -> back to S11
    edge: user cancels; expired token; Facebook page permissions missing

F08 Create a Brand Kit             S12 -> edit -> save -> selectable on S03
F09 Save a custom Recipe           S03 -> tweak toggles -> "Save as recipe" -> S13
F10 Prompt-based clipping          S03 (type "every time he talks about faith") -> S04 -> S05
F11 Clip only a timeframe          S03 range slider -> S04 -> S05
F12 Export to Premiere / DaVinci   S05 -> S08 (XML option)
```

12 flows.

## Components

| component | variants | states | used on |
| --- | --- | --- | --- |
| Button | primary, secondary, ghost, danger, icon | default, hover, focus, disabled, loading | all |
| DropZone | large (S01), compact | idle, drag-over, invalid file, uploading | S01, S02, S10 |
| ProjectCard | - | processing (stage + %), complete (thumb + clip count), failed | S01 |
| StageStepper | horizontal, compact | pending, active, done, failed | S04, S01 |
| ClipCard | grid, list row | default, hover-play, selected, liked, disliked/hidden, rendering | S05, S14 |
| ScoreBadge | big, small | colour by band (e.g. 90+, 70-89, <70) | S05, S06 |
| ScoreBreakdown | - | Hook/Flow/Value/Trend bars + prompt relevance | S06 |
| VideoPlayer | 9:16, 1:1, 16:9 | loading, playing, paused, error | S02, S05, S06, S07 |
| TranscriptView | read-only, editable | word highlight on playback, selected range, deleted words struck | S05, S06, S07 |
| Timeline | - | segments, playhead, trim handles, zoom, snap | S07 |
| CaptionStylePicker | preset grid, custom | selected | S03, S07, S12 |
| LayoutMenu | Fill, Fit, Split, PIP, Screen | selected, unavailable (Split in 16:9) | S07, S12 |
| RecipePicker | inline, full list | selected, custom badge | S03, S13 |
| Toggle / Select / RangeSlider / ColorPicker / FontPicker | - | default, disabled | S03, S07, S12, S15 |
| AccountChip | per platform | connected, expired, selected | S09, S11 |
| DateTimePicker | - | valid, past time error | S09, S10 |
| Calendar | month, week | empty day, has posts, failed post | S10 |
| Modal / Dialog | - | open, busy | S08, S09 |
| Toast | success, error, info | - | all |
| Sidebar nav | expanded, collapsed | active item | all |
| EmptyState | per screen | - | S01, S05, S10, S14 |

## Inferred data model

From the public OpenAPI spec plus help articles. Adapted for a local desktop app (SQLite).

```
Project       id, title, source_platform (local_file | youtube_link | gdrive), source_path/uri,
              duration_ms, fps, width, height, language (auto | iso-639),
              stage (pending | queued | import | transcribe | curate | refine | render | complete | stalled | failed),
              progress, error, model (prompt | basic), recipe_id, brand_kit_id,
              curation_pref (json), render_pref (json), created_at, updated_at
              evidence: OpenAPI ClipProjectRepresentation (stage enum, sourcePlatform, curationPref,
                        renderPref, importPref), local uploads article
              confidence: high

CurationPref  genre (Auto, Q&A, Commentary, Marketing, Webinar, Motivational speech, Podcast,
              Academic, Listicle, Product reviews, How-to, Comedy, Sports commentary, Church,
              News, Vlog, Gaming, Others), clip_length (auto 0-3m | <30s | 30-60s | 60-90s | 90s-3m ...),
              range {start_sec, end_sec}, topic_keywords[], prompt, enable_auto_hook
              evidence: OpenAPI CurationPreferenceDto, clip length article, ClipAnything
              confidence: high (genre enum exact); clip length buckets: guess

RenderPref    aspect (portrait | landscape | square), layout flags (auto, fill, fit, split, three,
              four, screen), fit_crop_ratio, caption {enabled, uppercase, highlight, emoji},
              font {family, size, color, stroke, shadow}, highlight_color {primary, secondary},
              watermark, broll
              evidence: OpenAPI RenderPreferenceDto + FontDto
              confidence: high

TranscriptWord project_id, idx, text, start_ms, end_ms, speaker, confidence
              evidence: "Download transcripts & subtitles", transcript export word/paragraph schemas
              confidence: medium (fields guessed; schema exists, body not read)

Clip          id, project_id, run_id (one per (re)prompt run), title, description, hashtags[],
              text (transcript excerpt), time_ranges [[start,end],...] (can be non-contiguous),
              duration_ms, keywords[], genre, subgenre, prompt_name,
              score_total (0-99), score_hook, score_flow, score_value, score_trend, score_relevance,
              reaction (none | liked | disliked), edit_state (json: cuts, layout per segment,
              reframe keyframes, overlays, music, captions), preview_path, export_path,
              created_at, updated_at
              evidence: OpenAPI ExportableClipRepresentation (timeRanges, title, text, hashtags,
                        genre), virality score article, results walkthrough
              confidence: high for fields; time_ranges as array means clips can stitch segments

ReframeTrack  clip_id, keyframes [{t_ms, x, y, w, h}], subject_id, mode (auto | manual)
              evidence: Manual Reframe, Subject Tracking articles
              confidence: medium (guess at shape)

Recipe        id, name, is_builtin, is_default, clipping {model, prompt, genre, clip_length},
              toggles {captions, hook, motion_graphics, broll, filler_removal, silence_removal,
              speech_cleanup, music}, brand_kit_id (nullable = "No brand kit")
              evidence: Recipes article, 4.0 changes
              confidence: high

BrandKit      id, name, is_default, logo_path, logo_position, render_pref (json), intro_path,
              outro_path, music_path, custom_fonts[]
              evidence: Brand Kit, BrandTemplateRepresentation, custom fonts article
              confidence: high

Collection    id, name, created_at        CollectionItem  collection_id, clip_id
              evidence: OpenAPI Collection, Collections article      confidence: high

SocialAccount id, platform (youtube | tiktok | instagram_business | facebook_page | linkedin | x),
              ext_user_id, ext_user_name, sub_account_id (page/channel), avatar_url,
              access_token (encrypted, Windows DPAPI), refresh_token, expires_at, status
              evidence: OpenAPI social accounts (platform enum)      confidence: high

Post          id, clip_id, social_account_id, title, description, hashtags, privacy
              (public | private | unlisted), thumbnail_path, publish_at (null = now),
              status (scheduled | publishing | published | failed | cancelled), ext_post_url, error
              evidence: OpenAPI post-tasks + publish-schedules, postDetail      confidence: high

Job           id, project_id/clip_id, type (process | render | export | post | copy_gen | censor),
              status (queued | processing | concluded | failed), progress, error, attempts
              evidence: OpenAPI job status enums      confidence: high
```

Relationships: Project 1-n TranscriptWord, Project 1-n Clip, Clip 1-1 ReframeTrack,
Recipe n-1 BrandKit, Project n-1 Recipe, Collection n-n Clip, Clip 1-n Post,
SocialAccount 1-n Post, Project/Clip 1-n Job.

## Feature matrix

See `features.csv`. Must: 30, should: 22, could: 14, skip: 12.

## How the "AI" part maps to things you can actually build

Not their code (we don't have it). This is the clean-room equivalent of each published behaviour.

| OpusClip behaviour (public) | clean-room approach on Windows |
| --- | --- |
| Transcribe, 20+ languages | faster-whisper (local, GPU if present) with word timestamps, or a cloud STT API |
| Find viral moments + titles | LLM over the timestamped transcript: propose candidate segments, then score each on Hook/Flow/Value/Trend with a rubric prompt; return JSON |
| Multimodal "ClipAnything" (non-speech moments) | sample frames every N seconds, caption them with a vision model, merge with audio energy / scene cuts (PySceneDetect), then same LLM pass |
| Auto reframe / subject tracking | face + person detection per frame (MediaPipe / YOLO), smooth the crop path, switch to split layout when 2 speakers |
| Animated captions, emoji, keyword highlight | generate ASS subtitles (word-by-word karaoke) and burn with FFmpeg/libass |
| Filler & silence removal | filler words from transcript + silence detect in FFmpeg -> cut list |
| Render | FFmpeg filter graphs (crop, scale, overlay, ass), NVENC when available |
| Premiere / DaVinci export | write FCP7 XML / FCPXML from the cut list |
| Posting | official APIs only: YouTube Data API, TikTok Content Posting API, Instagram Graph API, Facebook Pages API, LinkedIn, X API |

## Out of scope (cannot or should not be cloned)

- OpusClip's trained models and their virality data. You build your own scoring rubric; you never
  train on their output (ToS clause 10).
- Their stock B-roll library, music catalogue and AI voices: licensed content. Use your own
  folders, free libraries with proper licences (Pexels/Pixabay APIs) or generate.
- Billing, credits, plans, affiliates, teams/SSO: not needed for a personal desktop tool.
- iOS/Android apps, Agent Opus, Opus Labs (Motion Studio, Product Ad Studio, Live Clipping).
- Video dubbing / voice clone, eye-contact correction, AI upscaling: possible later, heavy GPU work.
- Their social-platform app approvals: you must register your own developer apps on each platform
  (TikTok and Meta review your app before public posting).
- Zoom/StreamYard/Google Drive importers and Zapier: partner integrations, later if ever.

## Size

Screens 15, flows 12, entities 12.

Hard parts:
1. **Clip-selection quality.** The whole product is "are the picked moments actually good". Expect
   most iteration here: prompt design, segment boundaries that start on a hook and end cleanly,
   a scoring rubric that ranks sensibly.
2. **Auto-reframe that doesn't look robotic.** Smoothing the crop path, speaker switching, split
   layout for two people, fallback when nobody is in frame.
3. **Social posting from a desktop app.** OAuth via system browser with a localhost redirect,
   per-platform app review (TikTok, Meta), and *scheduling when the PC may be off*: either a
   background Windows service/tray app that wakes to post, or a tiny cloud scheduler that holds
   the rendered file.
Also: long-video performance on a normal PC (10 h input, GPU vs CPU paths), a capable editor
(S07 is a mini NLE), resumable pipeline jobs.

Size: full parity is **XL** (rescope). Recommended v1 is **L (about a quarter)**: S01-S06, S08,
S09 (YouTube + TikTok), S11, S12, S15 with all must rows; the editor (S07) starts as trim +
caption style + layout only. Should rows come after.
