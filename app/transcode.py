import json
import shutil
import subprocess
import tempfile

from flask import abort, current_app

CHUNK = 64 * 1024
PREROLL = 5.0
COPY_VIDEO = ("yuv420p", "yuvj420p")
COPY_AUDIO = (None, "aac", "mp3")
OUT = ["-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"]
_probe_cache = {}


def available():
    return shutil.which("ffmpeg") is not None


def probe(path):
    key = str(path)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    cached = _probe_cache.get(key)
    if cached and cached[0] == mtime:
        return cached[1]
    info = None
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", "stream=codec_type,codec_name,pix_fmt,height",
                "-of", "json",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        if result.returncode == 0:
            streams = json.loads(result.stdout or "{}").get("streams", [])
            video = next((s for s in streams if s.get("codec_type") == "video"), {})
            audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
            info = {
                "vcodec": video.get("codec_name"),
                "pix_fmt": video.get("pix_fmt"),
                "height": video.get("height") or 0,
                "acodec": audio.get("codec_name"),
            }
    except Exception:
        info = None
    _probe_cache[key] = (mtime, info)
    return info


def command(path, start, full=False):
    probed = probe(path)
    info = probed or {}
    copy_video = not full and probed is not None and info.get("vcodec") == "h264" and info.get("pix_fmt") in COPY_VIDEO
    copy_audio = not full and probed is not None and info.get("acodec") in COPY_AUDIO
    pre = start if copy_video else max(0.0, start - PREROLL)
    args = []
    if copy_video:
        args += ["-c:v", "copy"]
    else:
        args += [
            "-c:v", "libx264",
            "-preset", current_app.config["TRANSCODE_PRESET"],
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-g", "50",
        ]
        max_height = current_app.config["TRANSCODE_MAX_HEIGHT"]
        if max_height and info.get("height", 0) > max_height:
            args += ["-vf", f"scale=-2:{max_height}"]
    args += ["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "192k"]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if copy_video:
        cmd += ["-noaccurate_seek"]
    cmd += ["-ss", f"{pre:.3f}", "-i", str(path), *args]
    if start > pre:
        cmd += ["-ss", f"{start - pre:.3f}"]
    return [*cmd, *OUT]


class Session:
    def __init__(self, proc, stderr, log):
        self.proc = proc
        self.stderr = stderr
        self.log = log
        self.first = b""

    def read(self):
        return self.proc.stdout.read1(CHUNK)

    def error(self):
        self.stderr.seek(0)
        return self.stderr.read().decode("utf-8", "replace").strip()

    def close(self):
        code = self.proc.poll()
        if code is None:
            self.proc.kill()
            code = self.proc.wait()
        try:
            self.proc.stdout.close()
        except OSError:
            pass
        if code not in (0, -9):
            err = self.error()
            if err:
                self.log.warning("transcode: ffmpeg exited %s: %s", code, err[-1500:])
        self.stderr.close()

    def chunks(self):
        try:
            if self.first:
                yield self.first
            while True:
                chunk = self.read()
                if not chunk:
                    break
                yield chunk
        finally:
            self.close()


def start(path, start, full=False):
    if not available():
        abort(503, description="ffmpeg is not installed on the server")
    stderr = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(command(path, start, full), stdout=subprocess.PIPE, stderr=stderr)
    except OSError as e:
        stderr.close()
        abort(503, description=f"Cannot start ffmpeg: {e}")
    session = Session(proc, stderr, current_app.logger)
    try:
        session.first = session.read()
    except Exception:
        session.close()
        raise
    if not session.first:
        err = session.error()
        session.close()
        current_app.logger.warning("transcode: no output for %s: %s", path, err[-1500:])
        abort(422, description="ffmpeg could not convert this video")
    return session
