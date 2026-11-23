"""Seek-bar previews.

A second, silent libVLC player decodes the open video in the background and
grabs small frames at regular intervals (video callbacks write each frame into
a buffer we own). Frames are cached on disk as one JPEG "contact sheet" per
file, so reopening a file shows previews instantly.

libVLC 3 has no thumbnail API, which is why this uses its own player. It only
runs for local video files, and never touches the main player.

Accuracy (1.8.2): after each jump the worker waits until VLC is really at the new time before it
takes a picture, so a frame from before the jump is never kept, and each preview is filed under the
time it really shows. A hover only shows a frame close to where the pointer is; when the pointer
rests between two frames, the worker grabs that exact spot next.
"""
import ctypes
import json
import os
import threading
import time

from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QImage, QPainter

from . import engine as engine_mod
from .background import BackgroundJob, cache_dir, file_key, prune_cache

THUMB_W = 320          # pixels; shown at about half size on normal screens
MAX_THUMBS = 150
MIN_STEP_MS = 2000
COLS = 10
CACHE_FILES = 300      # keep at most this many sheets on disk
ARRIVE_MS = 1200       # VLC counts as being at a jump's target once its time is this close
EXTRA_FRAMES = 120     # exact frames grabbed for resting hovers, kept for the open file only


def near_ms(step: int) -> int:
    """How far from the pointer a preview may be and still be shown."""
    return max(1500, int(step * 0.75))


def _cache_dir() -> str:
    return cache_dir("thumbs")


class ThumbnailMaker(QObject, BackgroundJob):
    """Makes and serves preview frames for one file at a time."""
    frame_ready = Signal()      # an exact frame asked for with request() has arrived

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        BackgroundJob.__init__(self)
        self.path = None
        self.step = 0
        self.size = (THUMB_W, 180)
        self.timestamps: dict[int, int] = {}
        self.frames: dict[int, QImage] = {}   # index -> image
        self.extra: dict[int, QImage] = {}    # exact frames for resting hovers: real time -> image
        self.total = 0
        self.length_ms = 0
        self._want = None                     # a time a resting hover asked for
        self._lock = threading.Lock()         # guards path, frames and timestamps against the worker

    # ------------------------------------------------------------------ public
    def start(self, path: str, length_ms: int, video_size: tuple[int, int]):
        """Begin making previews for `path` (cancels any file in progress)."""
        self.cancel()
        vlc = engine_mod.vlc
        if vlc is None or not path or length_ms <= 0 or not os.path.isfile(path):
            return
        vw, vh = video_size if video_size and video_size[0] > 0 and video_size[1] > 0 else (16, 9)
        h = max(60, min(320, int(round(THUMB_W * vh / vw / 2)) * 2))
        with self._lock:
            self.path = path
            self.frames = {}
            self.timestamps = {}
            self.extra = {}
            self._want = None
        self.length_ms = length_ms
        self.size = (THUMB_W, h)
        self.step = max(MIN_STEP_MS, length_ms // MAX_THUMBS)
        self.total = min(MAX_THUMBS, max(1, length_ms // self.step))
        if self._load_cache():
            return
        self._start_worker(self._run, path, False)

    def cancel(self, wait: bool = False):
        """Stop making previews. The worker finishes on its own, so the window doesn't wait (M33)."""
        self._stop_worker(wait)
        with self._lock:
            self.path = None
            self.frames = {}
            self.timestamps = {}
            self.extra = {}
            self._want = None

    def preview_at(self, ms: int):
        """The frame nearest to ms and the time it really shows, or (None, None) when no frame is close
        enough. Previews used to show the nearest frame however far away it was, so while they were still
        being made a hover could show a picture a minute off, and a different one a moment later."""
        with self._lock:
            if self.step <= 0:
                return None, None
            best = None
            for i, img in self.frames.items():
                t = self.timestamps.get(i, i * self.step)
                if best is None or abs(t - ms) < abs(best[1] - ms):
                    best = (img, t)
            for t, img in self.extra.items():
                if best is None or abs(t - ms) < abs(best[1] - ms):
                    best = (img, t)
            if best is None or abs(best[1] - ms) > near_ms(self.step):
                return None, None
            return best

    def has_close(self, ms: int, within: int = ARRIVE_MS) -> bool:
        img, t = self.preview_at(ms)
        return img is not None and abs(t - ms) <= within

    def request(self, ms: int):
        """Grab the frame at ms next (the pointer rests on the seek bar there). The worker keeps its own
        player open for this once the previews are made, and starts again for a file read from the cache."""
        if engine_mod.vlc is None or not self.path or self.has_close(ms):
            return
        with self._lock:
            self._want = max(0, min(int(ms), max(0, self.length_ms - 500)))
        if not self.busy():
            self._start_worker(self._run, self.path, True)

    def _take_want(self):
        with self._lock:
            w, self._want = self._want, None
            return w

    # ------------------------------------------------------------------ cache
    def _sheet_paths(self, path):
        base = os.path.join(_cache_dir(), file_key(path))
        return base + ".jpg", base + ".json"

    def _load_cache(self) -> bool:
        jpg, meta = self._sheet_paths(self.path)
        try:
            with open(meta, encoding="utf-8") as f:
                info = json.load(f)
            # version 3 (1.8.2): older sheets could hold pictures from before a jump, so they're made again
            if info.get("version") != 3 or info.get("step") != self.step or info.get("w") != self.size[0]:
                return False
            sheet = QImage(jpg)
            if sheet.isNull():
                return False
        except (OSError, ValueError):
            return False
        w, h = info["w"], info["h"]
        for i in info["have"]:
            r, c = divmod(i, COLS)
            self.frames[i] = sheet.copy(QRect(c * w, r * h, w, h))
            self.timestamps[i] = int(info["timestamps"][str(i)])
        self.size = (w, h)
        try:
            os.utime(jpg)
        except OSError:
            pass
        return True

    def _save_cache(self, path, frames, size, step, timestamps):
        if not frames:
            return
        w, h = size
        rows = (max(frames) // COLS) + 1
        sheet = QImage(w * COLS, h * rows, QImage.Format_RGB32)
        sheet.fill(Qt.black)
        p = QPainter(sheet)
        for i, img in frames.items():
            r, c = divmod(i, COLS)
            p.drawImage(c * w, r * h, img)
        p.end()
        jpg, meta = self._sheet_paths(path)
        if sheet.save(jpg, "JPG", 82):
            with open(meta, "w", encoding="utf-8") as f:
                json.dump({"version": 3, "w": w, "h": h, "step": step,
                           "have": sorted(frames), "timestamps": timestamps}, f)
            prune_cache(_cache_dir(), ".jpg", CACHE_FILES, (".json",))

    # ------------------------------------------------------------------ worker
    def _order(self):
        """Every 8th frame first (so the whole bar gets previews quickly), then the rest."""
        coarse = list(range(0, self.total, 8))
        return coarse + [i for i in range(self.total) if i % 8]

    def _run(self, path, hovers_only, stop):
        try:
            self._grab(path, stop, hovers_only)
        except Exception:
            pass

    def _grab(self, path, stop, hovers_only=False):
        w, h = self.size
        step = self.step
        frames = {}
        timestamps = {}
        grabber = FrameGrabber(path, w, h, stop)
        try:
            if not grabber.open():
                return

            def hover():
                want = self._take_want()
                if want is None:
                    return False
                img, captured_ms = grabber.capture(want)
                if img is not None:
                    with self._lock:
                        if self.path == path:
                            self.extra[captured_ms] = img
                            while len(self.extra) > EXTRA_FRAMES:
                                self.extra.pop(next(iter(self.extra)))
                    self.frame_ready.emit()
                return True

            for i in ([] if hovers_only else self._order()):
                if stop.is_set():
                    break
                while hover() and not stop.is_set():
                    pass
                img, captured_ms = grabber.capture(i * step)
                if img is None:
                    break
                with self._lock:
                    if self.path == path:
                        self.frames[i] = img
                        self.timestamps[i] = captured_ms
                frames[i] = img
                timestamps[i] = captured_ms
            if frames and not stop.is_set():
                self._save_cache(path, frames, (w, h), step, timestamps)
            # The previews are made: stay ready for resting hovers, paused, until the file changes
            idle = time.time()
            while not stop.is_set() and time.time() - idle < 600:
                grabber.pause()
                if hover():
                    idle = time.time()
                else:
                    time.sleep(0.05)
        except Exception:
            pass
        finally:
            grabber.close()


class FrameGrabber:
    """A second, silent libVLC player that decodes a local file into a buffer of our own, for pictures
    at chosen times (seek previews, and the auto crop's look at the picture). Used from a worker thread."""

    def __init__(self, path: str, w: int, h: int, stop: threading.Event):
        self.path, self.w, self.h, self.stop = path, w, h, stop
        self.size = w * h * 4
        self.buf = (ctypes.c_ubyte * self.size)()       # VLC decodes into this one
        self.shown = (ctypes.c_ubyte * self.size)()     # the last finished picture, copied under shown_lock
        self.shown_lock = threading.Lock()
        self.count = 0
        self.inst = self.player = None
        vlc = engine_mod.vlc

        @vlc.CallbackDecorators.VideoLockCb
        def lock(opaque, planes):
            planes[0] = ctypes.cast(self.buf, ctypes.c_void_p).value
            return None

        @vlc.CallbackDecorators.VideoUnlockCb
        def unlock(opaque, picture, planes):
            pass

        @vlc.CallbackDecorators.VideoDisplayCb
        def display(opaque, picture):
            # Copy the finished picture, so reading it can't catch VLC halfway through the next (M33)
            with self.shown_lock:
                ctypes.memmove(self.shown, self.buf, self.size)
            self.count += 1

        self._callbacks = (lock, unlock, display)        # kept alive as long as the player

    def open(self) -> bool:
        """Start decoding; True once the first picture is in."""
        vlc = engine_mod.vlc
        self.inst = vlc.Instance(["--no-audio", "--no-spu", "--no-osd", "--no-sub-autodetect-file",
                                  "--no-video-title-show", "--no-snapshot-preview", "--avcodec-hw=none",
                                  "--no-stats", "--quiet"])
        self.player = self.inst.media_player_new()
        self.player.video_set_callbacks(*self._callbacks, None)
        self.player.video_set_format("RV32", self.w, self.h, self.w * 4)
        media = self.inst.media_new_path(self.path)
        media.add_option(":no-audio")
        self.player.set_media(media)
        self.player.play()
        t0 = time.time()
        while self.count == 0 and not self.stop.is_set() and time.time() - t0 < 8:
            time.sleep(0.02)
        return self.count > 0

    def capture(self, target):
        """Jump to target and take the first pictures VLC shows there: (image, the time it shows), or
        (None, None) when stopped."""
        vlc, player = engine_mod.vlc, self.player
        if player.get_state() in (vlc.State.Ended, vlc.State.Error):
            player.stop()
            player.play()
        if player.get_state() == vlc.State.Paused:
            player.set_pause(0)
        player.set_time(int(target))
        ts = time.time()
        # Pictures from before the jump can still arrive; wait until VLC is really there (1.8.2)
        while not self.stop.is_set() and time.time() - ts < 3.0:
            if abs(player.get_time() - target) <= ARRIVE_MS:
                break
            time.sleep(0.01)
        n0, ts = self.count, time.time()
        while self.count < n0 + 2 and not self.stop.is_set() and time.time() - ts < 2.0:
            time.sleep(0.01)
        if self.stop.is_set():
            return None, None
        time.sleep(0.02)
        captured_ms = max(0, player.get_time())
        with self.shown_lock:
            data = bytes(self.shown)
        return QImage(data, self.w, self.h, self.w * 4, QImage.Format_RGB32).copy(), captured_ms

    def pause(self):
        if self.player is not None and self.player.get_state() == engine_mod.vlc.State.Playing:
            self.player.set_pause(1)

    def close(self):
        try:
            if self.player is not None:
                self.player.stop()
                self.player.release()
            if self.inst is not None:
                self.inst.release()
        except Exception:
            pass
        self.player = self.inst = None
