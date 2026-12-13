"""Seek-bar previews.

A second, silent libVLC player decodes the open video in the background and
grabs small frames at regular intervals (video callbacks write each frame into
a buffer we own). Frames are cached on disk as one JPEG "contact sheet" per
file, so reopening a file shows previews instantly.

libVLC 3 has no thumbnail API, which is why this uses its own player. It only
runs for local video files, and never touches the main player.

Accurate previews only (1.9.0, #100): an opt-in mode that makes a preview for every second of the video
(at most 3,600, so one every 2 s for a two-hour film) before relying on any, and only shows a preview
taken within a fraction of a second of where the pointer is. Until the preview for a spot exists, the
time is shown with how far along the previews are. Previews are kept as small JPEGs, in memory and in an
append-only cache file, so a long film's thousands of frames don't fill the memory, and a file closed
halfway carries on from where it stopped next time.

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

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Signal
from PySide6.QtGui import QImage

from . import engine as engine_mod
from .background import BackgroundJob, cache_dir, file_key, prune_cache

THUMB_W = 320          # pixels; shown at about half size on normal screens
MAX_THUMBS = 150
MIN_STEP_MS = 2000
ACCURATE_STEP_MS = 1000  # accurate previews only: one per second...
MAX_ACCURATE = 3600      # ...but no more than this many per file
ACCURATE_NEAR_MS = 600   # and one is shown only this close to the pointer
CACHE_FILES = 300      # keep at most this many files' previews on disk
CACHE_BYTES = 1 << 30  # and at most this much (1 GB), oldest first
CACHE_VERSION = 4      # 1.9.0: JPEG frames in an append-only file, so a long film never needs one huge sheet
SAVE_EVERY = 100       # write the cache's index after this many new frames
ARRIVE_MS = 1200       # VLC counts as being at a jump's target once its time is this close
ARRIVE_ACCURATE_MS = 300
EXTRA_FRAMES = 120     # exact frames grabbed for resting hovers, kept for the open file only
JPEG_QUALITY = 82
DECODED = 12           # decoded previews kept ready for the hover


def near_ms(step: int, accurate: bool = False) -> int:
    """How far from the pointer a preview may be and still be shown."""
    if accurate:
        return ACCURATE_NEAR_MS
    return max(1500, int(step * 0.75))


def plan(length_ms: int, accurate: bool) -> tuple[int, int]:
    """(step between previews in ms, how many) for a file of length_ms."""
    if accurate:
        step = max(ACCURATE_STEP_MS, -(-length_ms // MAX_ACCURATE))
        return step, max(1, min(MAX_ACCURATE, length_ms // step))
    step = max(MIN_STEP_MS, length_ms // MAX_THUMBS)
    return step, min(MAX_THUMBS, max(1, length_ms // step))


def to_jpeg(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG", JPEG_QUALITY)
    buf.close()
    return bytes(ba.data())


def from_jpeg(data: bytes) -> QImage:
    img = QImage()
    img.loadFromData(data, "JPG")
    return img


def prune_previews(folder: str, keep_files: int = CACHE_FILES, keep_bytes: int = CACHE_BYTES):
    """Keep the most recently used previews within keep_files files and keep_bytes bytes. Contact sheets
    from before 1.9.0 (.jpg with a .json) aren't read any more, so they go."""
    try:
        old = [n for n in os.listdir(folder) if n.endswith(".jpg") or (n.endswith(".json") and not n.endswith(".pv.json"))]
    except OSError:
        return
    for n in old:
        try:
            os.remove(os.path.join(folder, n))
        except OSError:
            pass
    prune_cache(folder, ".pv", keep_files, (".pv.json",), keep_bytes)


# One writer per cache file. A worker that was cancelled finishes its frame and writes its index after the
# window has moved on, so a new worker for the same file (reopened, or the setting turned off and on again
# within a few seconds) waits for it before it reads where the file ends or starts it afresh.
_WRITERS: dict[str, threading.Lock] = {}
_WRITERS_GUARD = threading.Lock()


def _writer_lock(blob_path: str) -> threading.Lock:
    with _WRITERS_GUARD:
        return _WRITERS.setdefault(blob_path, threading.Lock())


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
        self.accurate = False
        self.size = (THUMB_W, 180)
        self.timestamps: dict[int, int] = {}
        self.frames: dict[int, bytes] = {}    # index -> JPEG
        self.extra: dict[int, QImage] = {}    # exact frames for resting hovers: real time -> image
        self.total = 0
        self.length_ms = 0
        self._want = None                     # a time a resting hover asked for
        self._decoded: dict[tuple, QImage] = {}
        self._lock = threading.Lock()         # guards path, frames and timestamps against the worker

    # ------------------------------------------------------------------ public
    def start(self, path: str, length_ms: int, video_size: tuple[int, int], accurate: bool = False):
        """Begin making previews for `path` (cancels any file in progress). accurate: a preview for every
        second, and only ones close to the pointer are shown (#100)."""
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
            self._decoded = {}
            self._want = None
        self.length_ms = length_ms
        self.size = (THUMB_W, h)
        self.accurate = bool(accurate)
        self.step, self.total = plan(length_ms, self.accurate)
        resume = self._load_cache()
        if resume and len(self.frames) >= self.total:
            return
        self._start_worker(self._run, path, False, resume)

    def cancel(self, wait: bool = False):
        """Stop making previews. The worker finishes on its own, so the window doesn't wait (M33)."""
        self._stop_worker(wait)
        with self._lock:
            self.path = None
            self.frames = {}
            self.timestamps = {}
            self.extra = {}
            self._decoded = {}
            self._want = None

    def progress(self) -> float:
        """How much of the previews are made, 0 to 1."""
        with self._lock:
            return min(1.0, len(self.frames) / self.total) if self.total else 0.0

    def done(self) -> bool:
        return self.progress() >= 1.0

    def _image(self, key, data):
        """A decoded preview, from the few kept ready (decoding one takes about a millisecond)."""
        img = self._decoded.get(key)
        if img is None:
            img = from_jpeg(data)
            self._decoded[key] = img
            while len(self._decoded) > DECODED:
                self._decoded.pop(next(iter(self._decoded)))
        return img

    def preview_at(self, ms: int):
        """The frame nearest to ms and the time it really shows, or (None, None) when no frame is close
        enough. Previews used to show the nearest frame however far away it was, so while they were still
        being made a hover could show a picture a minute off, and a different one a moment later."""
        with self._lock:
            if self.step <= 0:
                return None, None
            best = None                         # (time, kind, key)
            for i in self.frames:
                t = self.timestamps.get(i, i * self.step)
                if best is None or abs(t - ms) < abs(best[0] - ms):
                    best = (t, "f", i)
            for t in self.extra:
                if best is None or abs(t - ms) < abs(best[0] - ms):
                    best = (t, "x", t)
            if best is None or abs(best[0] - ms) > near_ms(self.step, self.accurate):
                return None, None
            t, kind, key = best
            if kind == "x":
                return self.extra[key], t
            return self._image((self.path, key), self.frames[key]), t

    def has_close(self, ms: int, within: int = ARRIVE_MS) -> bool:
        img, t = self.preview_at(ms)
        return img is not None and abs(t - ms) <= within

    def request(self, ms: int):
        """Grab the frame at ms next (the pointer rests on the seek bar there). The worker keeps its own
        player open for this once the previews are made, and starts again for a file read from the cache."""
        within = ARRIVE_ACCURATE_MS if self.accurate else ARRIVE_MS
        if engine_mod.vlc is None or not self.path or self.has_close(ms, within):
            return
        with self._lock:
            self._want = max(0, min(int(ms), max(0, self.length_ms - 500)))
        if not self.busy():
            self._start_worker(self._run, self.path, True, False)

    def _take_want(self):
        with self._lock:
            w, self._want = self._want, None
            return w

    # ------------------------------------------------------------------ cache
    def _cache_paths(self, path):
        base = os.path.join(_cache_dir(), file_key(path) + ("-a" if self.accurate else ""))
        return base + ".pv", base + ".pv.json"

    def _load_cache(self) -> bool:
        """Read this file's previews made earlier: all of them, or as far as they got. True if any."""
        blob, meta = self._cache_paths(self.path)
        try:
            with open(meta, encoding="utf-8") as f:
                info = json.load(f)
            if (info.get("version") != CACHE_VERSION or info.get("step") != self.step
                    or info.get("w") != self.size[0] or not info.get("frames")):
                return False
            with open(blob, "rb") as f:
                data = f.read()
        except (OSError, ValueError):
            return False
        frames, stamps = {}, {}
        try:
            for i, t, off, n in info["frames"]:
                if off + n > len(data) or not 0 <= i < self.total:
                    continue
                frames[int(i)] = data[off:off + n]
                stamps[int(i)] = int(t)
        except (TypeError, ValueError):
            return False
        with self._lock:
            self.frames, self.timestamps = frames, stamps
        self.size = (info["w"], info.get("h", self.size[1]))
        try:
            os.utime(blob)
        except OSError:
            pass
        return bool(frames)

    def _write_index(self, meta, entries, size, step):
        tmp = meta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": CACHE_VERSION, "w": size[0], "h": size[1], "step": step,
                       "frames": entries}, f, separators=(",", ":"))
        os.replace(tmp, meta)

    # ------------------------------------------------------------------ worker
    def _order(self, have=()):
        """Every 8th frame first (so the whole bar gets previews quickly), then the rest; ones already
        made are left out."""
        coarse = list(range(0, self.total, 8))
        return [i for i in coarse + [i for i in range(self.total) if i % 8] if i not in have]

    def _run(self, path, hovers_only, resume, stop):
        try:
            self._grab(path, stop, hovers_only, resume)
        except Exception:
            pass

    def _grab(self, path, stop, hovers_only=False, resume=False):
        w, h = self.size
        step = self.step
        within = ARRIVE_ACCURATE_MS if self.accurate else ARRIVE_MS
        grabber = FrameGrabber(path, w, h, stop)
        blob_path, meta = self._cache_paths(path)
        entries, blob, offset = [], None, 0
        locked = None
        try:
            if not grabber.open():
                return

            def hover():
                want = self._take_want()
                if want is None:
                    return False
                img, captured_ms = grabber.capture(want, within)
                if img is not None:
                    with self._lock:
                        if self.path == path:
                            self.extra[captured_ms] = img
                            while len(self.extra) > EXTRA_FRAMES:
                                self.extra.pop(next(iter(self.extra)))
                    self.frame_ready.emit()
                return True

            todo = []
            if not hovers_only:
                with self._lock:
                    have = dict(self.frames) if resume else {}
                todo = self._order(have)
                if todo:
                    writer = _writer_lock(blob_path)
                    while not writer.acquire(timeout=0.1):
                        if stop.is_set():
                            return
                    locked = writer
                    if resume:          # carry on: the blob keeps what's there, the index is written anew
                        offset = os.path.getsize(blob_path)
                        try:
                            with open(meta, encoding="utf-8") as f:
                                entries = [e for e in json.load(f)["frames"] if e[0] in have]
                        except (OSError, ValueError, KeyError):
                            entries = []
                        blob = open(blob_path, "ab")
                    else:
                        prune_previews(_cache_dir())
                        try:
                            os.remove(meta)     # an index from before would point into the new file
                        except OSError:
                            pass
                        blob = open(blob_path, "wb")
            new = 0
            for i in todo:
                if stop.is_set():
                    break
                while hover() and not stop.is_set():
                    pass
                img, captured_ms = grabber.capture(i * step, within)
                if img is None:
                    break
                data = to_jpeg(img)
                with self._lock:
                    if self.path == path:
                        self.frames[i] = data
                        self.timestamps[i] = captured_ms
                blob.write(data)
                entries.append([i, captured_ms, offset, len(data)])
                offset += len(data)
                new += 1
                if new % SAVE_EVERY == 0:
                    blob.flush()
                    self._write_index(meta, entries, (w, h), step)
            if blob is not None:
                blob.close()
                blob = None
                if entries:
                    self._write_index(meta, entries, (w, h), step)
            if locked is not None:
                locked.release()
                locked = None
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
            if blob is not None:
                try:
                    blob.close()
                    if entries:
                        self._write_index(meta, entries, (w, h), step)
                except OSError:
                    pass
            if locked is not None:
                locked.release()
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

    def capture(self, target, within=ARRIVE_MS):
        """Jump to target and take the first pictures VLC shows there: (image, the time it shows), or
        (None, None) when stopped. VLC counts as there once its time is within `within` ms."""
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
            if abs(player.get_time() - target) <= within:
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
