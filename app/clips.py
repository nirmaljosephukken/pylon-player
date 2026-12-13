"""Save a part of a video as a file of its own (the A–B part), and record a stream while you watch it.

Both use VLC's own Record stream output (the one behind VLC's Record button) in a second, silent libVLC
player: it copies the picture and sound as they are, without re-encoding, and picks a container that
holds them. A clip starts at the keyframe at or before A, so it can begin a moment early. Recording a
stream reads it a second time, so it uses the connection twice."""
import glob
import os
import re
import time

from PySide6.QtCore import QObject, QStandardPaths, QTimer, Signal

from . import APP_NAME

POLL_MS = 300


def clips_dir() -> str:
    """Pylon's folder in the system's Videos folder (made if missing)."""
    videos = (QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
              or os.path.join(os.path.expanduser("~"), "Videos"))
    folder = os.path.join(videos, APP_NAME)
    os.makedirs(folder, exist_ok=True)
    return folder


def safe_name(text: str, limit: int = 60) -> str:
    """A file name part without characters Windows refuses."""
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", text or "")
    text = re.sub(r"\s+", " ", text).strip(" .")
    return (text[:limit].rstrip(" .") or "video")


def clock(ms: int) -> str:
    s = max(0, int(ms)) // 1000
    return f"{s // 3600}.{s // 60 % 60:02d}.{s % 60:02d}" if s >= 3600 else f"{s // 60}.{s % 60:02d}"


def clip_prefix(folder: str, title: str, a: int | None, b: int | None) -> str:
    """Where a clip or recording goes, without its extension (VLC adds the container's)."""
    if a is not None and b is not None:
        name = f"{safe_name(title)} {clock(a)}-{clock(b)}"
    else:
        name = f"{safe_name(title)} {time.strftime('%Y-%m-%d %H.%M.%S')}"
    base = os.path.join(folder, name)
    n, out = 2, base
    while glob.glob(glob.escape(out) + ".*"):
        out, n = f"{base} ({n})", n + 1
    return out


def sout_options(prefix: str, a: int | None = None, b: int | None = None) -> list[str]:
    """The media options that make a player write to a file instead of showing it."""
    dst = prefix.replace("\\", "\\\\").replace("}", "\\}")
    opts = [f":sout=#record{{dst-prefix={dst}}}", ":sout-all", ":sout-keep"]
    if a is not None:
        opts.append(f":start-time={max(0, a) / 1000:.3f}")
    if b is not None:
        opts.append(f":stop-time={b / 1000:.3f}")
    return opts


class Recorder(QObject):
    """One clip being saved or one stream being recorded."""
    finished = Signal(str)          # the file written
    failed = Signal(str)            # why

    def __init__(self, parent=None):
        super().__init__(parent)
        self.instance = self.player = None
        self.prefix = ""
        self.kind = ""              # "clip" or "record"
        self.started = 0.0
        self.span = 0               # a clip's length in ms, for its progress
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)

    def busy(self) -> bool:
        return self.player is not None

    def start(self, target: str, prefix: str, a: int | None = None, b: int | None = None,
              extra: list[str] | None = None, kind: str = "clip") -> bool:
        from . import engine
        vlc = engine.vlc
        if vlc is None or self.busy():
            return False
        try:
            self.instance = vlc.Instance(["--quiet", "--no-video-title-show", "--no-stats"])
            if "://" in target:
                media = self.instance.media_new(target)
            else:
                media = self.instance.media_new_path(target)
            for opt in sout_options(prefix, a, b) + list(extra or ()):
                media.add_option(opt)
            self.player = self.instance.media_player_new()
            self.player.set_media(media)
            if self.player.play() < 0:
                raise RuntimeError("VLC wouldn't start")
        except Exception as e:
            self._release()
            self.failed.emit(str(e) or "VLC couldn't save it")
            return False
        self.prefix, self.kind, self.started = prefix, kind, time.monotonic()
        self.span = (b - a) if a is not None and b is not None else 0
        self._timer.start()
        return True

    def progress(self) -> float:
        """How far a clip is, 0 to 1 (VLC copies faster than real time)."""
        if not self.player or not self.span:
            return 0.0
        try:
            pos = float(self.player.get_position())
        except Exception:
            return 0.0
        return max(0.0, min(1.0, pos))

    def elapsed(self) -> float:
        return time.monotonic() - self.started if self.busy() else 0.0

    def stop(self):
        """Finish a recording now (the file is closed properly)."""
        if self.busy():
            self._done()

    def _poll(self):
        from . import engine
        vlc = engine.vlc
        try:
            state = self.player.get_state()
        except Exception:
            state = None
        if state in (vlc.State.Ended, vlc.State.Stopped):
            self._done()
        elif state == vlc.State.Error:
            self._timer.stop()
            self._release()
            self.failed.emit("VLC couldn't read or write it")

    def _done(self):
        self._timer.stop()
        try:
            self.player.stop()        # closes the file properly
        except Exception:
            pass
        self._release()
        files = [f for f in glob.glob(glob.escape(self.prefix) + ".*") if os.path.getsize(f) > 0]
        if files:
            self.finished.emit(max(files, key=os.path.getmtime))
        else:
            for f in glob.glob(glob.escape(self.prefix) + ".*"):
                try:
                    os.remove(f)
                except OSError:
                    pass
            self.failed.emit("nothing was written")

    def _release(self):
        for obj in (self.player, self.instance):
            try:
                if obj is not None:
                    obj.release()
            except Exception:
                pass
        self.player = self.instance = None
