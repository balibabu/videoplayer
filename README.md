# MX Player Server

A self-hosted local video streaming server with an MX Player style web UI. Point it at folders on the machine, and it scans them for videos, generates thumbnails and durations with ffmpeg, and streams everything to any browser on your LAN — with seek support, playlist controls, and keyboard shortcuts.

## Features

- Pick video folders from the browser — browse the server filesystem or type a path; folders are remembered across restarts (`.folders.json`)
- Every file type is listed, not a fixed list — odd containers like `.m2ts`, `.ts`, `.flv`, `.rmvb` or extension-less files show up too; sidecars (`.srt`, `.nfo`, `.jpg`, archives…) and dotfiles are skipped, and compatibility mode makes unusual codecs playable
- Folder library UI with tabs, search, per-folder view, and remove buttons
- Lazy thumbnail generation and duration probing (ffmpeg/ffprobe), cached on disk and in memory
- HTTP range streaming, so seeking works in the player
- Custom web player: prev/next, volume, speed, picture-in-picture, fullscreen, double-tap ±10s gestures, keyboard shortcuts
- Subtitles: a `.srt`/`.vtt` file named exactly like the video (`movie.mp4` → `movie.srt`) loads automatically; other tracks next to the video (`movie.en.srt`) or any `.srt`/`.vtt` elsewhere on the server can be picked from the CC menu
- Compatibility mode: when the browser can't decode a file (HEVC/H.265, 10-bit, Xvid, AC-3/DTS audio…) the server live-converts it with ffmpeg and streams H.264/AAC — switched on automatically on playback errors or when the browser only plays the audio (black picture), or manually for files that play without sound
- Basic auth protection for every route

## Requirements

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)
- `ffmpeg` and `ffprobe` on `PATH` (thumbnails and durations silently degrade if missing; compatibility mode returns HTTP 503)

## How It Works

The app is a Flask application factory split into small modules:

| Module | Responsibility |
|---|---|
| `run.py` | Entry point; creates the app and starts the dev server |
| `config.py` | `Config` class; loads all values from `.env` (with sane defaults) |
| `app/__init__.py` | `create_app()` factory; registers the blueprint |
| `app/auth.py` | Basic auth check, challenge, and `@requires_auth` decorator |
| `app/state.py` | Folder store persisted in `FOLDERS_FILE` (add/remove/list) |
| `app/video.py` | Library scanning, video IDs, ffprobe duration cache, ffmpeg thumbnails |
| `app/subtitles.py` | Discovers subtitle files next to a video, serves them as WebVTT (SRT is converted on the fly) |
| `app/transcode.py` | Probes codecs with ffprobe and streams a browser-friendly ffmpeg conversion of a video |
| `app/routes.py` | Page + JSON/streaming routes |
| `app/templates/index.html` | Tailwind dark UI, folder picker dialog, custom player |

Flow: on page load the server scans all configured folders and embeds the library as JSON in the page. Cards render instantly (name, size, type); the browser then lazily fetches `/api/thumb/<id>` (generates and caches a JPEG on first hit) and `/api/meta/<id>` (ffprobe duration, cached by mtime). Playback streams via `/stream/<id>` with range requests.

Videos are addressed by a short MD5 of their absolute path, so filenames with odd characters are never a problem. Thumbnails live in `THUMB_DIR` keyed by the same hash and are reused across restarts.

## Subtitles

When a video opens, the player asks the server for subtitle files that sit in the same folder and share the video's name:

| Video | Subtitle file | Behaviour |
| |---|---|
| `movie.mp4` | `movie.srt` or `movie.vtt` | Loaded and switched on automatically |
| `movie.mp4` | `movie.en.srt`, `movie.es.vtt` | Listed in the CC menu as *English*, *Spanish*; not switched on automatically |

Matching is case-insensitive. The CC button in the player lists every discovered track plus **Off**. **Load from server…** opens a server file browser (the same one as *Choose Folder*, starting in the video's folder) that lists every `.srt`/`.vtt` alongside the subfolders, so a subtitle with a different name or one kept in a `Subs/` folder is two clicks away — it is streamed from the server as WebVTT and attached to the current video only; nothing is copied or moved. Press `C` to toggle subtitles.

## Compatibility Mode

Browsers only decode a handful of codecs (H.264 8-bit, VP8/VP9, AV1, AAC/MP3/Opus). Files that ffplay handles fine — HEVC, Hi10P, MPEG-4/Xvid in `.avi`, H.264 with AC-3/DTS audio — fail in the browser, play silently, or play the audio track over a black picture. For those, the player switches to **compatibility mode**:

- **Automatic** — the player switches to `/transcode/<id>` and keeps the position when either the `<video>` element reports a decode error, or the browser turns out to render no picture: an unsupported video stream is silently dropped by the browser, which then reports `videoWidth === 0` and never presents a frame while the audio keeps playing (and the playlist would simply advance at the end). The player checks both right after the metadata loads and again a few seconds into playback, but only when the server confirms the file really has a video stream, so audio files are left alone. If the smart conversion below still fails, it retries once with a full re-encode.
- **Manual** — the **Compat** button in the player toggles it for files that play but have no audio (unsupported AC-3/DTS tracks don't raise an error). The mode stays on for prev/next in the same session and resets when the player is closed.

The server runs `ffprobe` first and does the cheapest sufficient conversion:

| Source | What ffmpeg does |
| |---|---|
| H.264 8-bit + AAC/MP3/no audio | Stream copy (remux to fragmented MP4, no quality loss, near-zero CPU) |
| H.264 8-bit + AC-3/DTS/… | Copy video, re-encode audio to AAC only |
| Audio only (e.g. an `.mp3` with cover art) | Video ignored, audio copied or encoded to AAC |
| Anything else (HEVC, 10-bit, Xvid…) | Re-encode to H.264 (`libx264`, `-preset veryfast`, ≤ `TRANSCODE_MAX_HEIGHT`) + AAC |

The output is a fragmented MP4 streamed over HTTP, so playback starts within a second or two. Browsers expose no seekable range on such a live stream (Chrome does even when fully buffered), so seeking restarts the conversion from the chosen time (`?t=`) and the previous ffmpeg process is killed on disconnect; the position is frame-accurate when the video is re-encoded, and lands on the nearest keyframe *before* it (up to a few seconds early) when the video stream is copied. Transcoding is CPU-heavy — one ffmpeg per stream — so on a weak server lower `TRANSCODE_MAX_HEIGHT` or use a faster `TRANSCODE_PRESET` (`superfast`, `ultrafast`).

## Development

```bash
cp .env.example .env       # then edit credentials
uv sync
uv run python run.py
```

Open `http://localhost:8080` and sign in with `AUTH_USERNAME` / `AUTH_PASSWORD`. The dev server auto-reloads templates when `DEBUG=true`.

## Production

Use a WSGI server instead of the Flask dev server:

```bash
uv add gunicorn
uv run gunicorn --workers 2 --threads 8 --timeout 120 --bind 0.0.0.0:8080 run:app
```

Example systemd unit (`/etc/systemd/system/mxplayer.service`):

```ini
[Unit]
Description=MX Player Server
After=network.target

[Service]
User=youruser
WorkingDirectory=/opt/mxplayer
ExecStart=/opt/mxplayer/.venv/bin/gunicorn --workers 2 --threads 8 --timeout 120 --bind 0.0.0.0:8080 run:app
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now mxplayer
```

Notes:

- Set a strong, unique `AUTH_PASSWORD` before exposing the server beyond localhost.
- Basic auth travels as plain text; front it with a TLS reverse proxy (Caddy/nginx) if it leaves your machine.
- `/api/browse` lists directories to authenticated users — set `BROWSE_ROOT` to limit where browsing starts. With `subs=1` it also lists subtitle files, and `/api/subtitle-file` serves any `.srt`/`.vtt` by path (same auth).
- Compatibility mode needs `ffmpeg` and `ffprobe` on `PATH` and holds one server thread plus one ffmpeg process per stream; run gunicorn with `--threads` (as above), not single-threaded sync workers.

## Configuration

All values live in `.env` (see `.env.example`):

| Variable | Default | Description |
|---|---|---|
| `HOST` | `0.0.0.0` | Bind address |
| `PORT` | `8080` | Listen port |
| `DEBUG` | `false` | Flask debug mode |
| `AUTH_USERNAME` / `AUTH_PASSWORD` | `admin` / `password123` | Basic auth credentials |
| `AUTH_REALM` | `MX Player Server Login` | Auth realm string |
| `VIDEO_DIR` | app directory | Seed folder used on first run |
| `THUMB_DIR` | `<VIDEO_DIR>/.thumbnails` | Thumbnail cache directory |
| `SUPPORTED_EXTENSIONS` | `*` | `*` lists every file; or restrict to a comma-separated list (`.mp4,.mkv`) |
| `IGNORED_EXTENSIONS` | `.srt,.vtt,.nfo,.jpg,…` | Sidecar and non-video files never listed (subtitle extensions are always ignored) |
| `SUBTITLE_EXTENSIONS` | `.srt,.vtt` | Subtitle extensions discovered next to videos (browsers render only SRT and VTT) |
| `FOLDERS_FILE` | `.folders.json` | Persisted list of UI-added folders |
| `BROWSE_ROOT` | home directory | Starting directory of the folder picker |
| `THUMB_WIDTH` | `480` | Thumbnail width in px (height auto) |
| `THUMB_QUALITY` | `3` | JPEG quality (2 = best, 31 = worst) |
| `TRANSCODE_PRESET` | `veryfast` | libx264 preset used by compatibility mode |
| `TRANSCODE_MAX_HEIGHT` | `1080` | Videos taller than this are downscaled when transcoding (`0` disables) |

## API

All endpoints require basic auth.

| Endpoint | Description |
|---|---|
| `GET /` | Web UI |
| `GET /api/library` | Folders + videos as JSON |
| `GET /api/browse?path=…&subs=1` | List subdirectories (with video counts) for the picker; `subs=1` also lists subtitle files |
| `POST /api/folders` `{"path": "…"}` | Add a folder to the library |
| `DELETE /api/folders` `{"path": "…"}` | Remove a folder |
| `GET /api/meta/<id>` | ffprobe summary: `duration` (seconds), `media` (ffprobe could read it), `video` (has a real video stream) |
| `GET /api/thumb/<id>` | Thumbnail JPEG (generated on demand) |
| `GET /api/subtitles/<id>` | Subtitle tracks discovered next to the video |
| `GET /api/subtitles/<id>/<file>` | Subtitle file served as WebVTT (SRT converted) |
| `GET /api/subtitle-file?path=…` | Any `.srt`/`.vtt` on the server served as WebVTT |
| `GET /stream/<id>` | Video stream with range support |
| `GET /transcode/<id>?t=…&full=1` | Live ffmpeg conversion as fragmented MP4, starting at `t` seconds (`full=1` forces a re-encode) |

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Space` | Play / pause |
| `←` / `→` | Seek −5s / +5s |
| `↑` / `↓` | Volume up / down |
| `N` / `P` | Next / previous video |
| `F` | Fullscreen |
| `M` | Mute |
| `C` | Toggle subtitles |
| `Esc` | Close player |
