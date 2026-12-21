import shutil
import subprocess
import tempfile

from flask import abort, current_app

from app import video

CHUNK = 64 * 1024
PREROLL = 5.0
COPY_VIDEO = ("yuv420p", "yuvj420p")
COPY_AUDIO = (None, "aac", "mp3")
OUT = ["-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"]


def available():
    return shutil.which("ffmpeg") is not None


def command(path, start, full=False):
    info = video.probe(path)
    known = info["media"] is True
    video_stream = info["video"] or {}
    audio_stream = info["audio"] or {}
    copy_video = not full and known and video_stream.get("codec") == "h264" and video_stream.get("pix_fmt") in COPY_VIDEO
    copy_audio = not full and known and audio_stream.get("codec") in COPY_AUDIO
    pre = start if copy_video else max(0.0, start - PREROLL)
    args = []
    if known and not info["video"]:
        args += ["-vn"]
    elif copy_video:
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
        if max_height and video_stream.get("height", 0) > max_height:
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
