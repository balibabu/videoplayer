import re
from pathlib import Path

from flask import Response, abort, current_app, request

TIMESTAMP = re.compile(r"(\d{2}:\d{2}:\d{2}),(\d{3})")

LANGUAGES = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "br": "Portuguese (BR)",
    "ru": "Russian",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "zh-hans": "Chinese (Simplified)",
    "zh-hant": "Chinese (Traditional)",
    "hi": "Hindi",
    "ne": "Nepali",
    "ar": "Arabic",
    "nl": "Dutch",
    "sv": "Swedish",
    "tr": "Turkish",
    "pl": "Polish",
    "id": "Indonesian",
    "th": "Thai",
    "vi": "Vietnamese",
    "ta": "Tamil",
    "te": "Telugu",
    "bn": "Bengali",
    "ur": "Urdu",
}


def extensions():
    return set(current_app.config["SUBTITLE_EXTENSIONS"])


def _describe(suffix):
    code = suffix.split(".")[0]
    if code in LANGUAGES:
        return LANGUAGES[code], code
    if 2 <= len(code) <= 3 and code.isalpha():
        return code.upper(), code
    return suffix.replace("-", " ").replace(".", " ").title(), ""


def discover(video_path):
    video_path = Path(video_path)
    try:
        siblings = video_path.parent.iterdir()
    except OSError:
        return []
    exts = extensions()
    stem = video_path.stem.lower()
    tracks = []
    for f in siblings:
        if not f.is_file() or f.suffix.lower() not in exts:
            continue
        sub_stem = f.stem.lower()
        if sub_stem == stem:
            label, language, default = "", "", True
        elif sub_stem.startswith(stem + "."):
            label, language = _describe(sub_stem[len(stem) + 1 :])
            default = False
        else:
            continue
        tracks.append(
            {"file": f.name, "label": label, "language": language, "default": default}
        )
    tracks.sort(key=lambda t: (not t["default"], t["file"].lower()))
    return tracks


def _usable(file):
    if file.is_file() and file.suffix.lower() in extensions():
        return file
    return None


def resolve(video_path, filename):
    try:
        folder = Path(video_path).resolve().parent
        file = (folder / filename).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return _usable(file) if file.parent == folder else None


def by_path(raw):
    try:
        return _usable(Path(raw).expanduser().resolve())
    except (OSError, RuntimeError, ValueError):
        return None


def decode(raw):
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def to_vtt(file):
    text = decode(file.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
    if text.lstrip().upper().startswith("WEBVTT"):
        return text
    return "WEBVTT\n\n" + TIMESTAMP.sub(r"\1.\2", text).lstrip("\n")


def vtt_response(file):
    try:
        body = to_vtt(file)
        stat = file.stat()
    except OSError:
        abort(404)
    resp = Response(body, mimetype="text/vtt")
    resp.set_etag(f"w-{int(stat.st_mtime)}-{stat.st_size}")
    resp.cache_control.no_cache = True
    return resp.make_conditional(request)
