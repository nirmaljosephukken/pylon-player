"""Subtitle lines from a subtitle file: jump to the previous or next line or play a line again (the way
language learners use mpv), a list of every line to click, and a second subtitle file shown at the top of
the picture while VLC shows the first one at the bottom (English and Japanese at once, say).

libVLC 3 never hands subtitle text to the app, so all of this works from subtitle files (next to the
video, added, or downloaded), not from subtitles inside the video file."""
import bisect
import os

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen,
                           QRegion)
from PySide6.QtWidgets import (QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QVBoxLayout)

from .util import find_subtitle_candidates, fmt_time, is_url, match_subtitle, parse_subtitles
from .widgets import OverlayWindow

AGAIN_MS = 1500        # Previous line within this long of a line's start goes to the line before it
LEAD_MS = 50           # land just after a line's start, so it's on screen


def local_subtitles(engine) -> list[str]:
    """The subtitle files on this computer that go with the video playing: the one next to it with the
    same name (VLC loads that by itself), then the ones added or downloaded, the newest last."""
    cur = engine.current
    files = []
    if cur and not is_url(cur):
        found = match_subtitle(cur, find_subtitle_candidates(cur), "starts")
        if found:
            files.append(found)
    files += [p for p in engine.extra_subs if p not in files and not is_url(p)]
    return [p for p in files if os.path.isfile(p)]


def subtitle_file(engine) -> str:
    """The subtitle file VLC is showing for this video: the last one added, else the one next to the
    video with the same name."""
    files = local_subtitles(engine)
    return files[-1] if files else ""


class CueCache:
    """Parsed subtitle files, read again only when the file changes."""

    def __init__(self):
        self._cache = {}

    def get(self, path: str) -> list:
        if not path:
            return []
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            return []
        hit = self._cache.get(path)
        if hit and hit[0] == stamp:
            return hit[1]
        cues = sorted(((int(a), int(b), t) for a, b, t in parse_subtitles(path) or ()), key=lambda c: c[:2])
        self._cache[path] = (stamp, cues)
        return cues


def line_target(cues, t: int, delay: int, which: str):
    """Where to jump for "prev", "next" or "again" from time t (ms) with a subtitle delay (ms), or None."""
    if not cues:
        return None
    starts = [c[0] + delay for c in cues]
    i = bisect.bisect_right(starts, t) - 1          # the last line that has started
    if which == "next":
        j = i + 1
        return starts[j] + LEAD_MS if j < len(cues) else None
    if i < 0:
        return starts[0] + LEAD_MS if which == "again" else None
    if which == "again":
        return starts[i] + LEAD_MS
    if t - starts[i] < AGAIN_MS + LEAD_MS:          # just after it started: the one before
        i -= 1
    return starts[i] + LEAD_MS if i >= 0 else None


def text_at(cues, t: int, delay: int = 0) -> str:
    """The line on screen at time t, or "" (with overlapping lines, the one that started last)."""
    starts = [c[0] + delay for c in cues]
    i = bisect.bisect_right(starts, t) - 1
    for a, b, text in reversed(cues[max(0, i - 8):i + 1]):
        if a + delay <= t < b + delay:
            return text
    return ""


class SecondSubtitle(OverlayWindow):
    """The second subtitle file's line, drawn at the top of the picture: white with a dark outline."""

    def __init__(self, owner):
        super().__init__(owner)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.text = ""
        self.px = 24

    def set_line(self, text: str, px: int):
        text = (text or "").replace("\\N", "\n")
        if text == self.text and px == self.px:
            return
        self.text, self.px = text, px
        self._shape()
        self.update()

    def layout_lines(self, width: float) -> list[str]:
        font = self._font()
        fm = QFontMetricsF(font)
        out = []
        for para in self.text.split("\n"):
            words, line = para.split(), ""
            for w in words:
                cand = f"{line} {w}".strip()
                if line and fm.horizontalAdvance(cand) > width:
                    out.append(line)
                    line = w
                else:
                    line = cand
            if line:
                out.append(line)
        return out

    def _font(self) -> QFont:
        f = QFont(self.font())
        f.setPixelSize(max(10, int(self.px)))
        f.setBold(True)
        return f

    def text_path(self) -> QPainterPath:
        font = self._font()
        fm = QFontMetricsF(font)
        y = 6 + fm.ascent()
        path = QPainterPath()
        for line in self.layout_lines(self.width() - 24):
            path.addText(QPointF((self.width() - fm.horizontalAdvance(line)) / 2, y), font, line)
            y += fm.lineSpacing()
        return path

    def outline(self) -> float:
        return max(2.0, self.px / 8)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._shape()

    def _shape(self):
        """Clip the window to the letters and their outline, so nothing but the text covers the picture where
        the desktop can't draw see-through windows."""
        if not self.text:
            return
        stroker = QPainterPathStroker()
        stroker.setWidth(self.outline() * 2 + 2)
        shape = stroker.createStroke(self.text_path()).united(self.text_path())
        region = QRegion()
        for poly in shape.toFillPolygons():
            region = region.united(QRegion(poly.toPolygon(), Qt.WindingFill))
        self.setMask(region)

    def paintEvent(self, e):
        if not self.text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = self.text_path()
        p.setPen(QPen(QColor(0, 0, 0, 230), self.outline(), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.fillPath(path, QColor("#FFF6D8"))
        p.end()

    def height_for(self, width: int) -> int:
        fm = QFontMetricsF(self._font())
        return int(len(self.layout_lines(width - 24)) * fm.lineSpacing() + 14)


class SubtitleLinesDialog(QDialog):
    """Every line of the subtitle file, with its time. Click one to go there; the line playing now is
    picked as the video plays."""
    jump = Signal(int)

    def __init__(self, win, path: str, cues: list):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(f"Subtitle lines · {os.path.basename(path)}")
        self.resize(460, 560)
        self.cues = cues
        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a word")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        font = self.list.font()
        if hasattr(font, "setFeature") and hasattr(QFont, "Tag"):    # digits of one width, so times line up (Qt 6.7+)
            font.setFeature(QFont.Tag("tnum"), 1)
            self.list.setFont(font)
        for a, _b, text in cues:
            flat = text.replace("\n", " ").replace("\\N", " ")
            item = QListWidgetItem(f"{fmt_time(a)}   {flat}")
            item.setData(Qt.UserRole, a)
            self.list.addItem(item)
        self.list.itemActivated.connect(self._go)
        self.list.itemClicked.connect(self._go)
        lay.addWidget(self.list, 1)
        st = win.store
        keys = " and ".join(k for k in (st.shortcut("sub_prev_line"), st.shortcut("sub_next_line")) if k)
        self.note = QLabel("Click a line to go there." + (f" {keys} step through the lines." if keys else ""))
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self._follow = QTimer(self)
        self._follow.setInterval(400)
        self._follow.timeout.connect(self._track)
        self._follow.start()
        self._last = -1

    def _go(self, item):
        ms = item.data(Qt.UserRole)
        if ms is not None:
            self.jump.emit(int(ms) + self.win.engine.live["sub_delay"] + LEAD_MS)

    def _filter(self, text):
        low = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(low) and low not in it.text().lower())

    def _track(self):
        e = self.win.engine
        if not e.current or self.search.text().strip() or self.list.underMouse():
            return
        t = e.time() - e.live["sub_delay"]
        starts = [c[0] for c in self.cues]
        i = bisect.bisect_right(starts, t) - 1
        if i >= 0 and i != self._last:
            self._last = i
            self.list.setCurrentRow(i)
            self.list.scrollToItem(self.list.item(i), QListWidget.PositionAtCenter)

