"""Auto crop (#100): find black bars that are part of the picture itself and cut them off.

Some files carry their bars inside the picture: a 4:3 show uploaded as 16:9 with black sides, a film
with bars top and bottom, a phone video with black sides. VLC sees a 16:9 picture, so the aspect ratio
and crop choices can't take them away exactly, and libVLC 3 has no automatic crop.

Pylon looks at a few pictures spread over the file (with the seek previews' second, silent player),
finds the rows and columns at each edge that are black in every one of them, and crops those off with
VLC's "left+top+right+bottom" form. Pictures that are dark all over (a fade, a night scene) are left
out, and an edge counts only if all the pictures agree, so a dark scene can't cut into the picture.
It only reads local files: a stream can't be jumped around in without disturbing what's playing."""
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QTransform

from . import engine as engine_mod
from .background import BackgroundJob
from .thumbs import FrameGrabber

LOOK_W = 640                 # the width the pictures are looked at in
SAMPLES = (0.12, 0.23, 0.34, 0.45, 0.56, 0.67, 0.78, 0.89)   # where in the file, as parts of its length
DARK = 40                    # a pixel this dark (0 to 255) counts as black
MOST = 0.98                  # a row or column is black when this much of it is
MIN_BAR = 0.01               # bars thinner than this part of the side are left alone
MAX_BAR = 0.45               # never crop more than this from one edge


def _black_lines(img: QImage) -> int:
    """How many rows from the top of img are black."""
    w = img.width()
    dark = bytes(range(DARK + 1))
    stride = img.bytesPerLine()
    mem = bytes(img.constBits())
    n = 0
    for y in range(img.height()):
        row = mem[y * stride:y * stride + w]
        if len(row.translate(None, dark)) > w * (1 - MOST):
            break
        n += 1
    return n


def _upside_down(img: QImage) -> QImage:
    if hasattr(img, "flipped"):                  # Qt 6.9 and later
        return img.flipped(Qt.Orientation.Vertical)
    return img.mirrored(False, True)


def edges(img: QImage):
    """(left, top, right, bottom) black lines at each edge of one picture, or None when it's dark all over."""
    g = img.convertToFormat(QImage.Format_Grayscale8)
    h, w = g.height(), g.width()
    top = _black_lines(g)
    if top >= h:
        return None
    bottom = _black_lines(_upside_down(g))
    turned = g.transformed(QTransform().rotate(90))        # the left edge becomes the top
    left = _black_lines(turned)
    right = _black_lines(_upside_down(turned))
    if left >= w:
        return None
    return left, top, right, bottom


def find_borders(images, src_size):
    """(left, top, right, bottom) in source pixels that every picture agrees is black, (0, 0, 0, 0) for
    none, or None when there weren't enough pictures that aren't dark all over."""
    found = [e for e in (edges(img) for img in images) if e is not None]
    if len(found) < 2:
        return None
    sw, sh = src_size
    iw, ih = images[0].width(), images[0].height()
    out = []
    for k in range(4):
        lines = min(e[k] for e in found)
        across, src = (iw, sw) if k in (0, 2) else (ih, sh)
        if lines < across * MIN_BAR:
            out.append(0)
            continue
        lines = min(lines, int(across * MAX_BAR))
        px = -(-lines * src // across)           # round up: a sliver of bar left over shows more than a sliver cut
        out.append(px + (px & 1))                # even, for the colour planes
    left, top, right, bottom = out
    if left + right >= sw or top + bottom >= sh:
        return None
    return left, top, right, bottom


class BorderFinder(QObject, BackgroundJob):
    """Looks for black bars in a local file in the background; found(path, borders) says what it saw
    (borders as for find_borders)."""
    found = Signal(str, object)

    def __init__(self, parent=None):
        QObject.__init__(self, parent)
        BackgroundJob.__init__(self)
        self.path = None

    def start(self, path: str, length_ms: int, src_size) -> bool:
        self.cancel()
        if engine_mod.vlc is None or not path or length_ms <= 0 or not all(src_size):
            return False
        sw, sh = src_size
        h = max(2, int(round(LOOK_W * sh / sw / 2)) * 2)
        self.path = path
        self._start_worker(self._run, path, length_ms, (sw, sh), (LOOK_W, h))
        return True

    def cancel(self, wait: bool = False):
        self._stop_worker(wait)
        self.path = None

    def _run(self, path, length_ms, src_size, look, stop: threading.Event):
        borders = None
        grabber = FrameGrabber(path, look[0], look[1], stop)
        try:
            if grabber.open():
                images = []
                for part in SAMPLES:
                    img, _ = grabber.capture(int(length_ms * part))
                    if img is None:
                        break
                    images.append(img)
                if not stop.is_set():
                    borders = find_borders(images, src_size)
        except Exception:
            borders = None
        finally:
            grabber.close()
        if not stop.is_set():
            self.found.emit(path, borders)
