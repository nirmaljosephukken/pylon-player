"""The holidays (1.9.1): light snow falling over the Home screen from 1 December to 6 January, and
"Your year in Pylon", a look back at what you watched and listened to this year, worked out on your own
computer from the history Pylon already keeps (resume points and play counts). Nothing is sent anywhere."""
import datetime
import os
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from . import theme
from .store import WATCHED_FRACTION
from .util import is_audio, is_url, pretty_title

SNOW_FLAKES = 70          # flakes on a full-size Home screen (fewer on a small one)
SNOW_FPS = 30
SEASON_END = (1, 6)       # the snow and the year's recap card stay until 6 January


def in_season(today: datetime.date | None = None) -> bool:
    """1 December to 6 January."""
    d = today or datetime.date.today()
    return d.month == 12 or (d.month, d.day) <= SEASON_END


def recap_year(today: datetime.date | None = None) -> int:
    """The year the recap looks back on: this year, or last year in the first days of January."""
    d = today or datetime.date.today()
    return d.year - 1 if (d.month, d.day) <= SEASON_END else d.year


# ---------------------------------------------------------------- snow
class Snowfall(QWidget):
    """Snowflakes drifting down over another widget. It lets every click through, and only runs while it
    is on screen, so it costs nothing when you're watching something."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.flakes = []
        self._rng = random.Random()
        self._timer = QTimer(self)
        self._timer.setInterval(1000 // SNOW_FPS)
        self._timer.timeout.connect(self.step)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())

    def eventFilter(self, obj, e):
        if obj is self.parent() and e.type() == e.Type.Resize:
            self.setGeometry(obj.rect())
            self.flakes = []
        return False

    def _new_flake(self, top: bool):
        w, h = max(1, self.width()), max(1, self.height())
        r = self._rng.uniform(1.2, 3.4)
        return [self._rng.uniform(0, w), -r if top else self._rng.uniform(0, h), r,
                self._rng.uniform(18, 46) * (r / 2.4),          # fall speed, px per second: big flakes fall faster
                self._rng.uniform(0, 6.28), self._rng.uniform(0.35, 0.85)]   # sway phase, opacity

    def start(self):
        self.show()
        self.lower()                  # behind the page: cards and text stay clear
        if not self._timer.isActive():
            self._timer.start()

    def stop(self):
        self._timer.stop()
        self.hide()

    def running(self) -> bool:
        return self._timer.isActive()

    def step(self, dt: float = 1 / SNOW_FPS):
        want = max(12, min(SNOW_FLAKES, self.width() * self.height() // 18000))
        while len(self.flakes) < want:
            self.flakes.append(self._new_flake(top=False))
        del self.flakes[want:]
        h = self.height()
        for f in self.flakes:
            f[1] += f[3] * dt
            f[4] += dt * 1.3
            f[0] += 0.35 * f[2] * (1 if int(f[4]) % 2 else -1) * dt * 10
            if f[1] - f[2] > h:
                f[:] = self._new_flake(top=True)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for x, y, r, _v, _ph, a in self.flakes:
            c = QColor(255, 255, 255)
            c.setAlphaF(a)
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), r, r)
        p.end()


# ---------------------------------------------------------------- your year in Pylon
def _show_of(path: str) -> tuple[str, bool]:
    """(what it is, is it an episode): the show's name for an episode, else the film's or video's title."""
    title, _sep, code = pretty_title(path).partition("  ·  ")
    return (title or pretty_title(path)), bool(code)


def year_stats(data: dict, year: int) -> dict:
    """What you watched and listened to in `year`, from Pylon's own history (data.json). Watch time is
    how far you got in each file (a file watched twice counts once), so it is a fair guess, not a log."""
    start = time.mktime(datetime.date(year, 1, 1).timetuple())
    end = time.mktime(datetime.date(year + 1, 1, 1).timetuple())
    shows, films, songs = {}, {}, {}
    video_s = music_s = 0.0
    finished = 0
    months = [0.0] * 12
    positions = data.get("positions", {})
    for path, e in positions.items():
        t = e.get("t", 0)
        if not (start <= t < end) or is_url(path):
            continue
        ln, pos = max(0, e.get("len", 0)), max(0, e.get("pos", 0))
        done = bool(e.get("watched")) or (ln and pos >= ln * WATCHED_FRACTION)
        secs = (ln if done else min(pos, ln or pos)) / 1000
        if is_audio(path):
            continue                          # songs are counted from their plays below
        video_s += secs
        finished += 1 if done else 0
        months[datetime.date.fromtimestamp(t).month - 1] += secs
        name, episode = _show_of(path)
        bucket = shows if episode else films
        b = bucket.setdefault(name, {"s": 0.0, "n": 0})
        b["s"] += secs
        b["n"] += 1
    for path, e in data.get("plays", {}).items():
        t = e.get("t", 0)
        if not (start <= t < end) or not is_audio(path):
            continue
        n = int(e.get("n", 0))
        ln = positions.get(path, {}).get("len", 0) / 1000 or 210      # a song of unknown length: 3½ minutes
        music_s += n * ln
        songs[pretty_title(path)] = songs.get(pretty_title(path), 0) + n
    extra = data.get("year_extra", {}).get(str(year), {})      # files moved to the Recycle Bin since
    video_s += extra.get("s", 0)
    finished += extra.get("n", 0)
    for name, s in extra.get("shows", {}).items():
        b = shows.setdefault(name, {"s": 0.0, "n": 0})
        b["s"] += s
        b["n"] += 1
    top = lambda d, key: sorted(d.items(), key=key, reverse=True)
    busiest = max(range(12), key=lambda i: months[i]) if any(months) else -1
    return {
        "year": year,
        "video_hours": video_s / 3600,
        "music_hours": music_s / 3600,
        "finished": finished,
        "episodes": sum(b["n"] for b in shows.values()),
        "shows": [(n, b["s"] / 3600, b["n"]) for n, b in top(shows, lambda kv: kv[1]["s"])][:5],
        "films": [(n, b["s"] / 3600) for n, b in top(films, lambda kv: kv[1]["s"])][:5],
        "songs": top(songs, lambda kv: kv[1])[:5],
        "busiest_month": datetime.date(year, busiest + 1, 1).strftime("%B") if busiest >= 0 else "",
        "plays": sum(songs.values()),
    }


def note_trashed(data: dict, path: str, entry: dict):
    """A file going to the Recycle Bin takes its resume point with it; keep what it adds to the year's
    recap first (#107 bins finished files on its own)."""
    t = entry.get("t", 0)
    if not t or is_audio(path) or is_url(path):
        return
    ln, pos = entry.get("len", 0), entry.get("pos", 0)
    done = bool(entry.get("watched")) or (ln and pos >= ln * WATCHED_FRACTION)
    secs = (ln if done else pos) / 1000
    year = str(datetime.date.fromtimestamp(t).year)
    y = data.setdefault("year_extra", {}).setdefault(year, {"s": 0.0, "n": 0, "shows": {}})
    y["s"] += secs
    y["n"] += 1 if done else 0
    name, episode = _show_of(path)
    if episode:
        y["shows"][name] = y["shows"].get(name, 0) + secs
    for old in [k for k in data["year_extra"] if not k.isdigit() or int(k) < int(year) - 1]:
        data["year_extra"].pop(old, None)        # only this year and last year are ever shown


def hours_text(h: float) -> str:
    if h >= 10:
        return f"{h:,.0f} hours"
    if h >= 1:
        return f"{h:.1f} hours".replace(".0 ", " ")
    m = round(h * 60)
    return f"{m} minute{'s' if m != 1 else ''}"


RECAP_W, RECAP_H = 720, 900       # RECAP_H is the tallest it gets; a quiet year makes a shorter picture


def recap_rows(stats: dict) -> list[tuple[str, list]]:
    return [(t, r) for t, r in (
        ("Your top shows", [(n, f"{c} episode{'s' if c != 1 else ''}") for n, _h, c in stats["shows"][:4]]),
        ("Films and videos", [(n, hours_text(h)) for n, h in stats["films"][:3]]),
        ("On repeat", [(n, f"{c} play{'s' if c != 1 else ''}") for n, c in stats["songs"][:3]])) if r]


def recap_height(stats: dict) -> int:
    rows = recap_rows(stats)
    h = 344 + sum(38 + 32 * len(r) + 18 for _t, r in rows) + 40 + 80
    return max(560, min(RECAP_H, h))


def recap_image(stats: dict, accent: str, scale: float = 1.0) -> QImage:
    """The year's recap as one picture: shown in the window, and saved as a PNG to share."""
    RECAP_H = recap_height(stats)
    img = QImage(int(RECAP_W * scale), int(RECAP_H * scale), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(scale)
    img.fill(QColor("#0B1410"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    g = QLinearGradient(0, 0, 0, RECAP_H)
    g.setColorAt(0, QColor("#16261E"))
    g.setColorAt(1, QColor("#0A0F0D"))
    p.fillRect(QRectF(0, 0, RECAP_W, RECAP_H), g)
    rng = random.Random(stats["year"])            # the same snow every time for the same year
    for _ in range(90):
        c = QColor(255, 255, 255)
        fx, fy = rng.uniform(0, RECAP_W), rng.uniform(0, RECAP_H)
        inside = 40 < fx < RECAP_W - 40 and 40 < fy < RECAP_H - 40    # faint where the words are
        c.setAlphaF(rng.uniform(0.05, 0.16) if inside else rng.uniform(0.15, 0.6))
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        r = rng.uniform(1, 3)
        p.drawEllipse(QPointF(fx, fy), r, r)
    red, gold = QColor("#E2463C"), QColor("#F2C14E")
    acc = QColor(accent)

    def text(x, y, w, s, size, colour, bold=False, align=Qt.AlignLeft):
        f = QFont()
        f.setPixelSize(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QPen(colour))
        p.drawText(QRectF(x, y, w, size * 1.5), int(align | Qt.AlignVCenter) | int(Qt.TextSingleLine),
                   p.fontMetrics().elidedText(s, Qt.ElideRight, int(w)))

    light, muted = QColor("#F4F1EA"), QColor("#A9B5AE")
    text(48, 44, 624, "PYLON", 18, gold, True)
    text(48, 74, 624, f"Your {stats['year']} in Pylon", 44, light, True)
    text(48, 140, 624, "Merry Christmas, and thank you for watching with Pylon.", 18, muted)
    y = 196
    second = ((hours_text(stats["music_hours"]), "of music") if stats["music_hours"] or not stats["episodes"]
              else (f"{stats['episodes']:,}", "episodes"))            # no music this year: no "0 minutes" tile
    tiles = ((hours_text(stats["video_hours"]), "of video"), second, (f"{stats['finished']:,}", "watched to the end"))
    for i, (big, small) in enumerate(tiles):
        x = 48 + i * 212
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 18))
        p.drawRoundedRect(QRectF(x, y, 196, 112), 10, 10)
        text(x + 16, y + 18, 170, big, 30, (red, acc, gold)[i], True)
        text(x + 16, y + 66, 170, small, 15, muted)
    y += 148

    def ranked(title, rows):
        nonlocal y
        if not rows:
            return
        text(48, y, 624, title, 20, gold, True)
        y += 38
        for i, (name, note) in enumerate(rows):
            text(48, y, 30, f"{i + 1}", 18, muted, True)
            text(80, y, 440, name, 18, light)
            text(520, y, 152, note, 16, muted, align=Qt.AlignRight)
            y += 32
        y += 18

    for title, rows in recap_rows(stats):
        ranked(title, rows)
    if stats["busiest_month"]:
        text(48, min(y, RECAP_H - 120), 624, f"Your busiest month was {stats['busiest_month']}.", 18, light)
    if not (stats["shows"] or stats["films"] or stats["songs"]):
        text(48, y, 624, "Nothing played this year yet. Next year's recap starts now.", 18, light)
    text(48, RECAP_H - 64, 624, "Made on this computer from Pylon's own history. Nothing was sent anywhere.", 13, muted)
    p.end()
    return img


class YearDialog(QDialog):
    """Your year in Pylon, with a button to save it as a picture."""

    def __init__(self, win, year: int):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(f"Your {year} in Pylon")
        self.stats = year_stats(win.store.data, year)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        self.view = _RecapView(self)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        save = QPushButton("Save as a picture")
        save.setObjectName("Primary")
        save.clicked.connect(self.save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addWidget(save)
        row.addWidget(close)
        lay.addLayout(row)
        scr = (win.screen().availableGeometry().height() if win.screen() else 900) - 120
        rh = recap_height(self.stats)
        h = max(420, min(rh, scr))
        self.resize(int(h * RECAP_W / rh) + 32, h + 64)          # the picture's own shape, no empty bands
        self._img = None

    def image(self) -> QImage:
        if self._img is None:                                     # drawn once, not on every repaint
            self._img = recap_image(self.stats, theme.accent(), max(1.0, self.devicePixelRatioF() or 1.0) * 1.5)
        return self._img

    def save(self):
        from .window_actions import snapshot_dir
        path = os.path.join(snapshot_dir(), f"Pylon {self.stats['year']} recap.png")
        ok = recap_image(self.stats, theme.accent(), 2.0).save(path, "PNG")
        from .util import short_path
        self.win.toast(f"Saved to {short_path(os.path.dirname(path))}" if ok else "Couldn't save the picture")
        if ok:
            self.saved_to = path
        return ok


class _RecapView(QWidget):
    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg

    def paintEvent(self, _e):
        img = self.dlg.image()
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rh = recap_height(self.dlg.stats)
        s = min(self.width() / RECAP_W, self.height() / rh)
        w, h = RECAP_W * s, rh * s
        p.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), img)
        p.end()
