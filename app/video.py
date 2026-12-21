import hashlib
import json
import subprocess
from pathlib import Path

from flask import current_app

from app import state

_meta_cache = {}
_paths = {}
PROBE_ENTRIES = "format=duration:stream=codec_type,codec_name,pix_fmt,height:stream_disposition=attached_pic"


def extensions():
    exts = current_app.config["SUPPORTED_EXTENSIONS"]
    return set(exts) if exts else None


def ignored():
    return set(current_app.config["IGNORED_EXTENSIONS"]) | set(current_app.config["SUBTITLE_EXTENSIONS"])


def is_video_file(f):
    ext = f.suffix.lower()
    if f.name.startswith(".") or ext in ignored():
        return False
    exts = extensions()
    return exts is None or ext in exts


def video_id(path):
    return hashlib.md5(str(path).encode("utf-8")).hexdigest()[:16]


def format_size(num):
    size = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def _no_info():
    return {"duration": None, "media": None, "video": None, "audio": None}


def probe(path):
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return _no_info()
    key = str(path)
    cached = _meta_cache.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    info = _no_info()
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", PROBE_ENTRIES,
                "-of", "json",
                str(path),
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30
        )
        info["media"] = result.returncode == 0
        if info["media"]:
            data = json.loads(result.stdout or "{}")
            streams = data.get("streams", [])
            video = next(
                (
                    s
                    for s in streams
                    if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
                ),
                None,
            )
            audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
            try:
                info["duration"] = float(data.get("format", {}).get("duration"))
            except (TypeError, ValueError):
                pass
            if video:
                info["video"] = {
                    "codec": video.get("codec_name"),
                    "pix_fmt": video.get("pix_fmt"),
                    "height": video.get("height") or 0,
                }
            if audio:
                info["audio"] = {"codec": audio.get("codec_name")}
    except Exception:
        info = _no_info()
    _meta_cache[key] = (mtime, info)
    return info


def ensure_thumbnail(path):
    thumb_dir = Path(current_app.config["THUMB_DIR"])
    thumb_dir.mkdir(parents=True, exist_ok=True)
    thumb_path = thumb_dir / (video_id(path) + ".jpg")
    if thumb_path.exists():
        return thumb_path
    duration = probe(path)["duration"] or 0.0
    seek_pos = max(1.0, duration / 2.0) if duration > 2 else 0.0
    cmd = [
        "ffmpeg",
        "-y",
        "-ss", str(seek_pos),
        "-i", str(path),
        "-vframes", "1",
        "-vf", f"scale={current_app.config['THUMB_WIDTH']}:-2",
        "-q:v", str(current_app.config["THUMB_QUALITY"]),
        str(thumb_path),
    ]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    except Exception:
        return None
    return thumb_path if thumb_path.exists() else None


def library():
    _paths.clear()
    videos = []
    for folder in state.get_folders():
        try:
            files = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for f in files:
            if not f.is_file() or not is_video_file(f):
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            cached = _meta_cache.get(str(f))
            vid = video_id(f)
            _paths[vid] = f
            videos.append(
                {
                    "id": vid,
                    "name": f.name,
                    "folder": folder.name or str(folder),
                    "path": str(folder),
                    "ext": f.suffix.lstrip(".").upper() or "VIDEO",
                    "size": format_size(st.st_size),
                    "duration": cached[1]["duration"] if cached and cached[0] == st.st_mtime else None,
                }
            )
    videos.sort(key=lambda v: (v["folder"].lower(), v["name"].lower()))
    folders = [
        {
            "name": p.name or str(p),
            "path": str(p),
            "count": sum(1 for v in videos if v["path"] == str(p)),
        }
        for p in state.get_folders()
    ]
    return {"videos": videos, "folders": folders}


def get_video(vid):
    path = _paths.get(vid)
    if path is None:
        library()
        path = _paths.get(vid)
    return path if path and path.is_file() else None
