"""Thumbnail sheet (1.9.1), like MPC-HC's "Save thumbnails" and PotPlayer's: one picture with a grid of
frames from the whole video, each with its time, and a header with the file's name, size, length and
picture size. Saved next to snapshots, in Pictures\\Pylon.

The frames come from the same silent second player the seek previews use (thumbs.FrameGrabber), in a
worker thread; the sheet is drawn on the window's thread once they're in."""
import os

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import thumbs
from .background import BackgroundJob
from .util import display_name, fmt_time

SHEET_GRIDS = {"3x3": (3, 3), "4x4": (4, 4), "5x5": (5, 5), "4x6": (4, 6)}   # columns x rows
TILE_W = 480               # each frame's width in the sheet, in pixels
HEADER_H = 96
GAP = 6


def sheet_times(length_ms: int, count: int) -> list[int]:
    """Evenly spread times, in the middle of each slice, so the first frame isn't the black start and the
    last isn't the closing credits' last frame."""
    if length_ms <= 0 or count <= 0:
        return []
    return [int(length_ms * (i + 0.5) / count) for i in range(count)]


def sheet_name(title: str, folder: str) -> str:
    """A free file name in folder: "<title> thumbnails.jpg", then "<title> thumbnails 2.jpg" and so on."""
    safe = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in title).strip(" .") or "Pylon"
    base = os.path.join(folder, f"{safe[:120]} thumbnails")
    path, n = base + ".jpg", 2
    while os.path.exists(path):
        path, n = f"{base} {n}.jpg", n + 1
    return path


def size_text(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024
    return ""


def compose(frames: list[tuple[QImage, int]], cols: int, header: list[str], accent: str) -> QImage:
    """The sheet: a header, then the frames left to right, top to bottom, each with its time."""
    if not frames:
        return QImage()
    fw, fh = frames[0][0].width(), frames[0][0].height()
    th = round(TILE_W * fh / max(1, fw))
    rows = -(-len(frames) // cols)
    w = GAP + cols * (TILE_W + GAP)
    h = HEADER_H + rows * (th + GAP) + GAP
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("#101010"))
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setRenderHint(QPainter.TextAntialiasing)
    f = QFont()
    f.setPixelSize(26)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QPen(QColor(accent)))
    title = p.fontMetrics().elidedText(header[0], Qt.ElideMiddle, w - 2 * 16)
    p.drawText(QRectF(16, 12, w - 32, 34), int(Qt.AlignLeft | Qt.AlignVCenter), title)
    f.setPixelSize(17)
    f.setBold(False)
    p.setFont(f)
    p.setPen(QPen(QColor("#BDBDBD")))
    p.drawText(QRectF(16, 50, w - 32, 30), int(Qt.AlignLeft | Qt.AlignVCenter),
               p.fontMetrics().elidedText("   ·   ".join(x for x in header[1:] if x), Qt.ElideRight, w - 32))
    f.setPixelSize(18)
    f.setBold(True)
    p.setFont(f)
    for i, (frame, ms) in enumerate(frames):
        x = GAP + (i % cols) * (TILE_W + GAP)
        y = HEADER_H + (i // cols) * (th + GAP)
        p.drawImage(QRectF(x, y, TILE_W, th), frame)
        label = fmt_time(ms)
        tw = p.fontMetrics().horizontalAdvance(label) + 14
        box = QRectF(x + TILE_W - tw - 6, y + th - 30, tw, 24)
        p.fillRect(box, QColor(0, 0, 0, 170))
        p.setPen(QPen(QColor("#FFFFFF")))
        p.drawText(box, int(Qt.AlignCenter), label)
    p.end()
    return img


class SheetMaker(QObject, BackgroundJob):
    """Takes the frames for one sheet in the background."""
    frames_ready = Signal(str, object)     # path, [(QImage, ms)] (on the window's thread)
    failed = Signal(str)                   # why
    _done = Signal(str, object, object)    # from the worker

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        BackgroundJob.__init__(self)
        self._done.connect(self._deliver)

    def start(self, path: str, length_ms: int, video_size: tuple[int, int], count: int) -> bool:
        if self.busy() or not path or length_ms <= 0:
            return False
        vw, vh = video_size
        if vw <= 0 or vh <= 0:
            vw, vh = 16, 9
        w = 480
        h = max(2, round(w * vh / vw / 2) * 2)
        self._start_worker(self._run, path, sheet_times(length_ms, count), (w, h))
        return True

    def cancel(self, wait: bool = False):
        self._stop_worker(wait)

    def _run(self, path, times, size, stop):
        frames, why = [], ""
        grabber = thumbs.FrameGrabber(path, size[0], size[1], stop)
        try:
            if not grabber.open():
                why = "the video wouldn't open"
            else:
                for t in times:
                    img, at = grabber.capture(t, thumbs.ARRIVE_ACCURATE_MS)
                    if img is None:
                        break
                    frames.append((img, at if at else t))
        except Exception as e:      # noqa: BLE001 - a broken file must not take the window down
            why = str(e) or "the video couldn't be read"
        finally:
            grabber.close()
        if stop.is_set():
            return
        self._done.emit(path, frames, why)

    def _deliver(self, path, frames, why):
        if frames:
            self.frames_ready.emit(path, frames)
        else:
            self.failed.emit(why or "no pictures came out of the video")


def header_lines(path: str, title: str, length_ms: int, video_size: tuple[int, int]) -> list[str]:
    try:
        size = size_text(os.path.getsize(path))
    except OSError:
        size = ""
    vw, vh = video_size
    return [title or display_name(path), os.path.basename(path), size, fmt_time(length_ms),
            f"{vw} × {vh}" if vw and vh else ""]
