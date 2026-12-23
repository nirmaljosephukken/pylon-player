"""Main window, the 1.9.1 features: a finished file can go to the Recycle Bin by itself (#107), Dailymotion
links (#102), free TV lists from iptv-org (#105), a thumbnail sheet of the whole video, recent files in the
Windows jump list, pause while minimized, keep the window on top, your own jump lengths, and for the
holidays your year in Pylon."""
import os
import sys
import threading
import time

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from . import overlay, theme
from .dailymotion import DailymotionError, is_dailymotion, resolve
from .holiday import YearDialog, recap_year
from .iptv import FreeChannelsDialog
from .jumplist import JumpList
from .stage import PAGE_VIDEO
from .thumb_sheet import SHEET_GRIDS, SheetMaker, compose, header_lines, sheet_name
from .updates import fetch_text
from .util import display_name, is_audio, is_disc, is_url, pretty_title, short_path

AUTO_TRASH = {"": "Never", "videos": "Videos", "all": "Videos and songs"}   # what goes to the Bin when it ends (#107)
ON_TOP = {"never": "Never", "always": "Always", "playing": "While a video plays"}
JUMP_SHORT = (3, 5, 10, 15, 20, 30)        # seconds, Left and Right
JUMP_LONG = (30, 60, 120, 300, 600)        # seconds, Ctrl+Left and Ctrl+Right
UPNEXT_S = 10                              # Up next shows in the last 10 seconds of an episode...
UPNEXT_MIN_MS = 5 * 60_000                 # ...of 5 minutes or more
RESOLVED_FOR_S = 60                        # a looked-up stream address is used for this long, then looked up again


def jump_text(s: int) -> str:
    return f"{s // 60} min" if s >= 60 and s % 60 == 0 else f"{s}s"


def wants_bin(setting: str, path: str) -> bool:
    """Should this finished file go to the Recycle Bin by itself? Files on this computer only, never a
    disc or a stream, and songs only with "Videos and songs"."""
    if not setting or not path or is_url(path) or is_disc(path) or not os.path.isfile(path):
        return False
    return setting == "all" or not is_audio(path)


class LinkResolver(QObject):
    """Looks up a site's own stream address for a page link in a worker thread (Dailymotion, #102)."""
    found = Signal(str, str, str, object)   # page link, stream address, title, subtitles
    failed = Signal(str, str)               # page link, why
    _done = Signal(int, str, object)

    def __init__(self, parent=None, fetch=fetch_text):
        super().__init__(parent)
        self._token = 0
        self.fetch = fetch
        self._done.connect(self._deliver)

    def start(self, url: str):
        self._token += 1
        threading.Thread(target=self._run, args=(self._token, url), daemon=True).start()

    def _run(self, token, url):
        try:
            result = resolve(url, self.fetch)
        except DailymotionError as e:
            result = str(e)
        except Exception:
            result = "Couldn't reach Dailymotion"
        self._done.emit(token, url, result)

    def _deliver(self, token, url, result):
        if token != self._token:             # only the latest link counts
            return
        if isinstance(result, str):
            self.failed.emit(url, result)
        else:
            self.found.emit(url, *result)


class MiniProgress(QWidget):
    """A floating 3-pixel line over the bottom of the video (Qt can't draw over VLC's own window)."""
    HEIGHT = 3

    def __init__(self, parent=None):
        super().__init__(parent, overlay.flags())        # a child of the window, so it stays above it
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.value = 0.0

    def set_value(self, v: float):
        v = max(0.0, min(1.0, v))
        if abs(v - self.value) > 1e-4:
            self.value = v
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 255))
        p.fillRect(0, 0, int(self.width() * self.value), self.height(), theme.brush(0, self.width()))
        p.end()


class _StateFilter(QObject):
    """Tells the window when it is minimized or brought back (pause while minimized)."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win

    def eventFilter(self, obj, e):
        if obj is self.win and e.type() == QEvent.WindowStateChange:
            QTimer.singleShot(0, self.win._minimized_changed)
        return False


class MoreMixin:
    def _init_more(self):
        self._upnext_stop = ""               # the file after which Up next was cancelled: stop there
        self.bottom.upnext_clicked.connect(lambda: self.play_next(user=True))
        self.bottom.upnext_cancel.connect(self._upnext_cancelled)
        self.mini_line = MiniProgress(self)      # the mini player's always-there progress line
        self._sleep_chapter_end = None       # the sleep timer waits for this chapter end (ms), if set
        self._on_top_now = False             # the window is kept above other apps
        self._bin_pending = ""               # a finished file waiting to go to the Recycle Bin (#107)
        self._paused_by_minimize = False
        self._resolved_at = {}               # page link -> when its stream was looked up
        self.resolver = LinkResolver(self)
        self.resolver.found.connect(self._link_resolved)
        self.resolver.failed.connect(lambda _u, why: self.toast(f"Dailymotion: {why}"))
        self._resolving = None               # (page link, start_ms, title) being looked up
        self.sheets = SheetMaker(self)
        self.sheets.frames_ready.connect(self._sheet_frames)
        self.sheets.failed.connect(lambda why: self.toast(f"Couldn't make the thumbnail sheet: {why}"))
        self._sheet_for = None
        self.jumplist = JumpList()
        self._jump_timer = QTimer(self)
        self._jump_timer.setSingleShot(True)
        self._jump_timer.setInterval(2500)
        self._jump_timer.timeout.connect(self.update_jump_list)
        self.store.changed.connect(lambda section: self._jump_timer.start() if section in ("recent", "") else None)
        self.store.setting_changed.connect(self._more_setting_changed)
        self.installEventFilter(_StateFilter(self))
        self.engine.state_changed.connect(lambda _s: self.apply_on_top())

    def start_jump_list(self):
        """Only the real Pylon (main.py) keeps the Windows jump list and its taskbar identity, never a
        check's test window."""
        self.jumplist.enabled = sys.platform == "win32"
        if self.jumplist.enabled:
            self._jump_timer.start(4000)
            QTimer.singleShot(1500, self.taskbar_identity)

    def taskbar_identity(self):
        """Pinning Pylon pins Pylon (not Python), and a pinned Pylon opens on its own button (winshell.py)."""
        from . import winshell
        ico = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pylon.ico")
        winshell.set_window_identity(int(self.winId()), ico if os.path.isfile(ico) else "")
        try:
            winshell.stamp_shortcuts()
        except Exception:
            pass

    def _more_actions(self, quiet) -> dict:
        return {
            "thumb_sheet": lambda _a: self.save_thumbnail_sheet(),
            "year_recap": quiet(self.show_year_recap),
        }

    def _more_setting_changed(self, key, _value):
        if key == "on_top":
            self.apply_on_top()
        elif key == "remember_history":
            self.update_jump_list()

    def _more_shutdown(self):
        self.mini_line.close()
        self.sheets.cancel(wait=True)
        self._jump_timer.stop()

    # ================================================================ finished files to the Recycle Bin (#107)
    def bin_when_finished(self, path: str):
        """Called as a file ends by itself. Once Pylon has moved on (and let go of the file, which Windows
        keeps locked while it's open), the file goes to the Recycle Bin. Not when the queue loops it."""
        if not wants_bin(self.store.setting("auto_trash"), path) or self.queue_mode == "loop":
            return
        self._bin_pending = path
        QTimer.singleShot(900, self._bin_finished)

    def _bin_finished(self):
        path, self._bin_pending = self._bin_pending, ""
        if not path or not os.path.isfile(path):
            return
        e = self.engine
        if e.current == path:
            if e.state() in ("playing", "opening", "buffering"):
                return                       # it's playing again (started over): keep it
            self.close_media()               # it ended and nothing came next: let go of it first
            QTimer.singleShot(700, lambda: self._trash_and_say(path))
            return
        self._trash_and_say(path)

    # ================================================================ Dailymotion links (#102)
    def resolve_first(self, path: str, start_ms, title: str) -> bool:
        """True when path is a Dailymotion link whose stream must be looked up first; play_path is called
        again once it is."""
        if not is_dailymotion(path):
            return False
        if time.monotonic() - self._resolved_at.get(path, -1e9) < RESOLVED_FOR_S and path in self.engine.resolved:
            return False
        self._resolving = (path, start_ms, title)
        self.resolver.start(path)
        self.toast("Opening Dailymotion…")
        return True

    def _link_resolved(self, url, stream, title, subs):
        want = self._resolving
        if not want or want[0] != url:
            return
        self._resolving = None
        self.engine.resolved[url] = stream
        self._resolved_at[url] = time.monotonic()
        name = want[2] or title or display_name(url)
        for q in self.queue:                 # the queue and Recently played show the video's real name
            if q.get("path") == url and (not q.get("title") or q.get("title") == display_name(url)):
                q["title"] = name
        self.play_path(url, want[1], name)
        if subs:                             # Dailymotion's own subtitles, to pick in the Subtitles menu
            QTimer.singleShot(1500, lambda: [self.engine.add_subtitle(u, select=False) for _l, u in subs[:4]]
                              if self.engine.current == url else None)

    # ================================================================ mini player
    def _mini_tick(self):
        """In picture in picture, a thin progress line along the bottom edge while the bars are hidden."""
        line, e = self.mini_line, self.engine
        want = bool(self._pip) and self.store.setting("pip_progress") and not self._bars_visible \
            and not self.isMinimized() and e.length() > 0 and self.stage.currentIndex() == PAGE_VIDEO
        if not want:
            if line.isVisible():
                line.hide()
            return
        tl = self.stage.mapToGlobal(QPoint(0, self.stage.height() - MiniProgress.HEIGHT))
        line.setGeometry(tl.x(), tl.y(), self.stage.width(), MiniProgress.HEIGHT)
        line.set_value(e.time() / max(1, e.length()))
        if not line.isVisible():
            line.show()
            line.raise_()

    # ================================================================ Up next
    def upcoming(self):
        """The name of what plays when this file ends, or None: the next queue item, the start of the queue
        again, or the next file in the folder, as play_next would pick."""
        if self.queue_mode in ("none", "loop") or self._sleep_end_of_file or self._sleep_chapter_end is not None:
            return None
        if self.qindex + 1 < len(self.queue):
            q = self.queue[self.qindex + 1]
        elif self.store.setting("repeat_queue") and self.queue:
            q = self.queue[0]
        else:
            cur = self.engine.current
            nxt = self._folder_neighbour(cur, +1) if cur and not is_url(cur) and self.store.setting("binge") else None
            q = {"path": nxt} if nxt else None
        if not q or q.get("path") == self.engine.current:
            return None
        return q.get("title") or pretty_title(q["path"]).replace("  ·  ", " · ")

    def _upnext_tick(self):
        self._mini_tick()
        e, b = self.engine, self.bottom
        show = None
        cur = e.current
        if cur and not is_url(cur) and not is_audio(cur) and not e.is_disc() and cur != self._upnext_stop:
            ln, t = e.length(), e.time()
            end = ln
            _intro, credits = self.show_skips()
            if credits and ln > credits + 10_000:
                end = ln - credits               # the credits are skipped, so the next one starts there
            left = (end - t) / max(0.25, e.rate() or 1.0)
            if ln >= UPNEXT_MIN_MS and 0 < left <= UPNEXT_S * 1000 and e.is_playing():
                name = self.upcoming()
                if name:
                    show = f"Up next: {name}  ·  {max(1, int(left / 1000 + 0.99))} s"
        if show:
            room = min(360, self.stage.width() - 640)        # what the bar has left beside its buttons
            if room < 150:                                   # a small window: just the countdown
                show = "Up next  ·  " + show.rsplit("  ·  ", 1)[-1]
            b.upnext.setText(b.upnext.fontMetrics().elidedText(show, Qt.ElideMiddle, max(150, room)))
            self._resume_until = 0                           # one chip at a time at the end of a file
            b.resume.hide()
            if b.upnext.isHidden():
                b.upnext.show()
                b.upnext_x.show()
                self._poke(UPNEXT_S)
        elif not b.upnext.isHidden():
            b.upnext.hide()
            b.upnext_x.hide()

    def _upnext_cancelled(self):
        self._upnext_stop = self.engine.current or ""
        self.bottom.upnext.hide()
        self.bottom.upnext_x.hide()
        self.toast("Stopping after this one")

    def stop_after_this(self, path) -> bool:
        """True once, for the file whose Up next was cancelled."""
        if path and path == self._upnext_stop:
            self._upnext_stop = ""
            return True
        return False

    # ================================================================ audiobooks: sleep at the end of the chapter
    def chapter_end_ms(self):
        """Where the chapter playing now ends (the next one's start, or the file's end for the last one),
        or None for a file without chapters."""
        e = self.engine
        starts = sorted(c[2] for c in e.chapters())
        if len(starts) < 2:
            return None
        t = e.time()
        return next((s for s in starts if s > t + 500), e.length() or None)

    def chapter_left_s(self) -> float:
        e = self.engine
        end = self._sleep_chapter_end or 0
        return max(0.0, (end - e.time()) / 1000 / max(0.25, e.rate() or 1.0))

    # ================================================================ speed per folder
    def add_folder_speed_entry(self, menu):
        e = self.engine
        folder = "" if not e.current or is_url(e.current) else os.path.dirname(e.current)
        if not folder:
            return
        speeds = self.store.data.setdefault("folder_speed", {})
        menu.addSeparator()
        if folder in speeds:
            menu.addAction(f"Stop using {speeds[folder]:g}x for this folder", lambda: self.set_folder_speed(folder, None))
        else:
            a = menu.addAction(f"Use {e.rate():g}x for every file in this folder",
                               lambda: self.set_folder_speed(folder, e.rate()))
            a.setEnabled(abs(e.rate() - 1.0) > 1e-3)

    def set_folder_speed(self, folder: str, rate):
        speeds = self.store.data.setdefault("folder_speed", {})
        if rate is None:
            speeds.pop(folder, None)
            self.toast("This folder plays at the normal speed again")
        else:
            speeds[folder] = round(float(rate), 2)
            self.toast(f"Every file in {os.path.basename(folder) or folder} plays at {rate:g}x")
        self.store.save("presets")

    def folder_speed_on_open(self, folder, preset):
        """A remembered folder speed wins over the preset's; leaving such a folder goes back to 1x."""
        e = self.engine
        rate = (self.store.data.get("folder_speed") or {}).get(folder) if folder else None
        if rate:
            e.live["rate"] = float(rate)
        elif getattr(self, "_speed_folder", None) and not (preset and "rate" in preset):
            e.live["rate"] = 1.0
        self._speed_folder = folder if rate else None
        self.bottom.set_speed(e.live["rate"])

    # ================================================================ free TV lists (#105)
    def add_free_channels(self):
        d = FreeChannelsDialog(self)
        if not d.exec():
            return None
        url, name = d.choice()
        if self.library.stream_entry(url) is None:
            self.library.save_stream(url, name, toast=False)
        self.play_saved_stream(url)
        return url

    # ================================================================ thumbnail sheet
    def save_thumbnail_sheet(self):
        e = self.engine
        if not e.current or is_url(e.current) or is_disc(e.current):
            return "Thumbnail sheets are for video files on this computer"
        if not e.has_video() or e.visualizing():
            return "This file has no picture for a thumbnail sheet"
        if self.sheets.busy():
            return "A thumbnail sheet is still being made"
        cols, rows = SHEET_GRIDS.get(self.store.setting("sheet_grid"), SHEET_GRIDS["4x4"])
        size = e.video_size()
        if not self.sheets.start(e.current, e.length(), size, cols * rows):
            return "Couldn't make a thumbnail sheet of this file"
        self._sheet_for = (e.current, e.current_title or display_name(e.current), e.length(), size, cols)
        return "Making a thumbnail sheet…"

    def _sheet_frames(self, path, frames):
        info = self._sheet_for
        self._sheet_for = None
        if not info or info[0] != path:
            return
        _p, title, length, size, cols = info
        img = compose(frames, cols, header_lines(path, title, length, size), theme.accent())
        from .window_actions import snapshot_dir
        out = sheet_name(title, snapshot_dir())
        if img.isNull() or not img.save(out, "JPG", 90):
            self.toast("Couldn't save the thumbnail sheet")
            return
        self.last_sheet = out
        self.toast(f"Thumbnail sheet saved to {short_path(os.path.dirname(out))}")

    # ================================================================ jump list (Windows)
    def update_jump_list(self):
        if not self.jumplist.enabled:
            return
        if not self.store.setting("remember_history"):
            self.jumplist.clear()
            return
        ico = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pylon.ico")
        self.jumplist.update(self.store.data.get("recent", []), ico if os.path.isfile(ico) else "")

    # ================================================================ minimized and on top
    def _minimized_changed(self):
        e = self.engine
        if self.isMinimized():
            if (self.store.setting("pause_minimized") and e.is_playing() and not self._pip
                    and self.stage.currentIndex() == PAGE_VIDEO and e.has_video() and not e.visualizing()):
                e.toggle()
                self._paused_by_minimize = True
        elif self._paused_by_minimize:
            self._paused_by_minimize = False
            if not e.is_playing() and e.current:
                e.toggle()

    def wants_on_top(self) -> bool:
        mode = self.store.setting("on_top")
        if mode == "always":
            return True
        e = self.engine
        return mode == "playing" and e.is_playing() and e.has_video() and self.stage.currentIndex() == PAGE_VIDEO

    def apply_on_top(self):
        if self._pip:
            return                           # picture in picture is always on top anyway
        want = self.wants_on_top()
        if want != getattr(self, "_on_top_now", False):
            self._on_top_now = want
            self._topmost(want)

    # ================================================================ jump lengths
    def jump_ms(self, action: str) -> int:
        long = action.endswith("_long")
        s = int(self.store.setting("jump_long" if long else "jump_short") or (60 if long else 10))
        return (s if action.startswith("seek_fwd") else -s) * 1000

    # ================================================================ your year in Pylon
    def show_year_recap(self, year: int | None = None):
        d = YearDialog(self, year or recap_year())
        self._year_dlg = d
        d.exec()
        self._year_dlg = None
