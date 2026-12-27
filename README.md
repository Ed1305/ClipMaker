# ClickMaker

Windows desktop app that turns long videos into vertical, HD, ranked shorts (no subtitles burned in) and posts them to
YouTube Shorts, TikTok, Instagram Reels and Facebook Reels. Built clean-room from OpusClip's public
docs (see `replica/`).

## Setup (once)

1. Double-click **setup.bat**. It installs, if missing: Python 3.12 and Node.js (via winget), the engine's
   Python packages, FFmpeg (BtbN GPL build with AMD AMF / NVIDIA NVENC / Intel QSV encoders), the face
   detector and the Whisper "small" speech model, then builds the app and puts a **ClickMaker** shortcut
   on your desktop. Expect 5–15 minutes and roughly 2 GB of downloads.
2. Open ClickMaker from the shortcut (or `start.bat`).
3. Go to **Settings → Clip AI** and pick Claude, OpenAI or Ollama, paste a key and click **Test
   connection**. Without one, ClickMaker still works using its offline picker, but the AI picks are much better.

## Using it

1. **Home** → drop a video or click **Choose video**. Files stay where they are; nothing is copied.
   Tested up to 60 min of 4K here. 10 h / 10 GB+ sources work the same way: the source is streamed and seeked, never loaded into memory.
2. **Submit screen**: pick a recipe, optional prompt ("moments about faith and fear"), genre, clip length,
   aspect, brand kit, hook/reframe/filler/pause toggles. Already have a transcript? Use your SRT
   to skip transcription.
3. **Get clips**. Stages: import → transcribe → find moments → track speakers → HD clips (1080×1920). Clips appear
   as they finish; a 1080p export of an unchanged clip just copies that file. Cancel or Retry at any time; Retry resumes from the stage that stopped.
4. **Results**: sorted by virality score (0–99, with Hook / Flow / Value / Trend and prompt match). Like,
   dislike (hides), grid/list, timeline order, multi-select, collections, **Re-prompt** (reuses the transcript).
5. **Editor**: click words in the transcript to cut or keep them (jump cuts), shift-click to extend,
   ±2s/±0.5s nudges, hook text, layout (Fill / Split / Fit), aspect, manual
   framing, music. Save → re-renders the HD clip.
6. **Export**: 1080p, **4K UHD (2160×3840)** or native, plus optional SRT and Premiere/DaVinci XML.
7. **Post / schedule** from any clip; see everything in **Calendar**.

### Subtitles in English

**Settings → Transcription → Subtitle language** (and the **Subtitles** choice on each video). With
**English**, speech in French or any other language is translated to English by Whisper; a mix such as a
preacher and an interpreter is handled piece by piece. **Same as spoken** keeps the old behaviour.
The `medium` Whisper model translates noticeably better than `small`. Filler and pause removal are skipped
for translated videos, because translated words don't line up with the speech word for word.

### OBS live (clip the service without uploading)

1. In OBS: **Tools → WebSocket Server Settings** → tick **Enable WebSocket server** (OBS 28 or later).
   Note the port (4455) and the password (**Show Connect Info**).
2. Optional, for clips ready minutes after the service: **Settings → Output → Recording → Recording Format**
   = **MKV** or **Hybrid MP4** (a plain MP4 can only be read once OBS finishes it), and leave
   **Automatically split file** off.
3. In ClipMaker: **OBS live** → **Connect to OBS**, enter the port and password, **Save changes**.
4. Click **Start Streaming** in OBS as usual. With **Follow the live stream** on (the default), ClipMaker asks
   OBS to record alongside the stream (the stream doesn't change) and transcribes while you're live. A
   recording you start yourself with **Start Recording** is followed too. Press **Sermon starts now** /
   **Sermon ends now** (or **Ctrl+Alt+S** / **Ctrl+Alt+E**, which work while OBS is in front) so worship and
   announcements aren't clipped.
5. Click **Stop Streaming**. ClipMaker stops the recording it started (never one you started yourself),
   makes a project, picks the clips, saves them into a dated folder (default `Videos\ClickMaker\OBS`) and,
   if **Post after the service** is on, schedules the best ones on the accounts you picked. They show in
   **Calendar**, where you can still change or delete them.

ClipMaker never changes OBS settings. It only reads the stream and recording status, and starts/stops a
recording to follow the live stream. Recordings stay in OBS's recording folder (about 1 to 4 GB an hour,
depending on OBS's recording quality). The app has to be open (or in the tray) during the service.

### About UHD

- Exports go through your Radeon's AMF encoder. Many AMD cards can't encode H.264 at 2160×3840
  (portrait), so ClickMaker tests the real size and switches to HEVC on the GPU, then to CPU x264/x265 if
  needed. You don't have to do anything.
- Real pixels: a 9:16 crop of a 16:9 4K video is 1215×2160. **4K UHD** upscales that to 2160×3840 with
  Lanczos (sharp, platform-friendly); **Native** keeps 1216×2160 untouched. Vertical 4K sources and the
  Fit layout are true UHD.
- Previews are 540×960 for speed. The full-quality render happens on export or post.

## Posting setup (your own developer apps, free)

Each platform only allows posting through an app you register. Paste the keys in **Settings → Posting apps**, then connect in **Accounts**.

**YouTube Shorts**
1. https://console.cloud.google.com → new project → enable **YouTube Data API v3**.
2. OAuth consent screen → External → add your Google account as a test user.
3. Credentials → Create OAuth client ID → **Desktop app** → copy the client ID and secret.
4. Limits: uploads from a new, unaudited API project are locked to **private** until you pass Google's
   YouTube API audit. Uploads have their own default limit of 100 a day per project.
   While the consent screen is in "Testing", sign-ins expire after 7 days (reconnect, or publish the consent screen).

**TikTok**
1. https://developers.tiktok.com → Manage apps → create an app.
2. Add **Login Kit** (Desktop) with redirect URI `http://127.0.0.1:*/callback/`, and **Content Posting
   API** with Direct Post. Scopes: `user.info.basic`, `video.publish`.
3. Until TikTok audits the app, posts must be private (`SELF_ONLY`) and the TikTok account itself must be set to private.

**Instagram Reels + Facebook Reels**
1. https://developers.facebook.com → create an app (Business type) → add **Facebook Login** and **Instagram Graph API**.
2. Facebook Login settings: Client OAuth login **on**, Embedded browser OAuth login **on**, valid redirect
   URI `https://www.facebook.com/connect/login_success.html`.
3. Copy the App ID and App secret into Settings. While the app is in Development mode it works for you (an app admin) without review.
4. Instagram must be a **Professional** (Business or Creator) account linked to a Facebook Page. One
   sign-in connects every Page and its linked Instagram account.

**Scheduling**: scheduled posts go out while ClickMaker is open or in the tray (closing the window keeps it in
the tray). Turn on **Settings → Start with Windows**. Posts that were due while the PC was off go out when ClickMaker starts again.

## Folders

```
ClickMaker\
  setup.bat / setup.ps1   one-time setup
  start.bat               launch
  app\                    Electron + React UI (electron\main.cjs starts the engine)
  engine\                 Python engine (FastAPI on 127.0.0.1 with a per-launch token)
    clickmaker\           pipeline, curate (AI + offline), reframe, captions, render, social, api
    bin\ffmpeg\           FFmpeg (downloaded by setup)
  replica\                recon map, feature matrix, architecture
%APPDATA%\ClickMaker\     database, previews, models, settings, engine.log
```

API keys and social tokens are stored in Windows Credential Manager, not in the database.

## Troubleshooting

- **"The processing engine didn't start"**: run setup.bat again, then check `%APPDATA%\ClickMaker\engine.log`.
- **Transcription is slow**: AMD cards can't run Whisper's GPU path, so it runs on the CPU. Use the `base`
  model for speed, OpenAI cloud transcription, or load your own SRT.
- **Whisper download failed**: it retries on first use, or run `engine\.venv\Scripts\python -m clickmaker.prefetch small`.
- **A clip has the wrong framing**: in the Editor, open Layout → Manual framing, or switch to Fit.

## Installer and download page

**Release a new version** (builds the installer for you, free):
1. Push a version tag: `git tag v1.0.0` then `git push origin v1.0.0`.
2. GitHub Actions (`.github/workflows/release.yml`) builds `ClipMaker-Setup.exe` on a Windows runner,
   with portable Python, FFmpeg and the face detector inside, and attaches it to a GitHub Release.
3. The download page links to `releases/latest/download/ClipMaker-Setup.exe`, so it always serves the newest one.

To build without releasing, open **Actions → Windows installer → Run workflow** and download the installer from the run.

**Build it on your own PC**: `powershell -ExecutionPolicy Bypass -File .\packaging\bundle-runtime.ps1`, then
`cd app && npm run dist`. The installer lands in `app\dist`. If `engine\.venv` exists it is bundled and used
first, and then that PC's Python 3.12 has to stay installed, so delete `.venv` first for an installer to share.

**Download page**: a static page in `site/`. On Vercel, set the project's Root Directory to `site`
(Settings → Build and Deployment). `site/vercel.json` does the rest; there's nothing to build.

The installer isn't code-signed, so Windows SmartScreen shows "Windows protected your PC" until
people click **More info → Run anyway**.
