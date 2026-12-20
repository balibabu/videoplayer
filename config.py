import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

DEFAULT_EXTENSIONS = None
DEFAULT_IGNORED_EXTENSIONS = (
    ".srt", ".vtt", ".ass", ".ssa", ".sub", ".sbv", ".idx",
    ".nfo", ".txt", ".html", ".htm", ".pdf", ".doc", ".docx", ".xml", ".json",
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tbn",
    ".zip", ".rar", ".7z", ".tar", ".gz", ".torrent", ".url", ".db",
)
DEFAULT_SUBTITLE_EXTENSIONS = (".srt", ".vtt")


def _parse_extensions(value, default=DEFAULT_EXTENSIONS):
    if not value:
        return default
    if value.strip() == "*":
        return None
    return tuple(
        ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
        for ext in value.split(",")
        if ext.strip()
    )


def _as_bool(value, default=False):
    return (value or str(default)).strip().lower() in ("1", "true", "yes", "on")


def _browse_root():
    raw = (os.getenv("BROWSE_ROOT") or "").strip()
    if not raw:
        try:
            return Path.home().resolve()
        except (RuntimeError, OSError):
            return Path("/")
    try:
        path = Path(raw).expanduser().resolve()
        return path if path.is_dir() else Path("/")
    except (RuntimeError, OSError, ValueError):
        return Path("/")


class Config:
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = int(os.getenv("PORT", "8080"))
    DEBUG = _as_bool(os.getenv("DEBUG"))

    AUTH_USERNAME = os.getenv("AUTH_USERNAME", "admin")
    AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "password123")
    AUTH_REALM = os.getenv("AUTH_REALM", "MX Player Server Login")

    VIDEO_DIR = Path(os.getenv("VIDEO_DIR", str(BASE_DIR))).expanduser().resolve()
    THUMB_DIR = Path(os.getenv("THUMB_DIR", str(VIDEO_DIR / ".thumbnails"))).expanduser().resolve()
    SUPPORTED_EXTENSIONS = _parse_extensions(os.getenv("SUPPORTED_EXTENSIONS"))
    IGNORED_EXTENSIONS = _parse_extensions(os.getenv("IGNORED_EXTENSIONS"), DEFAULT_IGNORED_EXTENSIONS)
    SUBTITLE_EXTENSIONS = _parse_extensions(os.getenv("SUBTITLE_EXTENSIONS"), DEFAULT_SUBTITLE_EXTENSIONS)

    FOLDERS_FILE = Path(os.getenv("FOLDERS_FILE", str(BASE_DIR / ".folders.json"))).expanduser().resolve()
    BROWSE_ROOT = _browse_root()

    THUMB_WIDTH = int(os.getenv("THUMB_WIDTH", "480"))
    THUMB_QUALITY = int(os.getenv("THUMB_QUALITY", "3"))

    TRANSCODE_PRESET = os.getenv("TRANSCODE_PRESET", "veryfast")
    TRANSCODE_MAX_HEIGHT = int(os.getenv("TRANSCODE_MAX_HEIGHT", "1080"))
