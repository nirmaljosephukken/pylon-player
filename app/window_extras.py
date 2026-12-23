"""Main window, the 1.9 features: skip the intro and credits of every episode, subtitle line jumps and a list
of lines, a second subtitle file at the top, copy the picture, move a file to the Recycle Bin, save the
A–B part as a clip and record a stream, the sleep timer's endings, the window sized to the video, full
screen on a chosen screen, and the Windows taskbar's progress and buttons."""
import os
import re
import subprocess
import sys
import tempfile
import time

from PySide6.QtCore import QFile, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon, QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from .clips import Recorder, clip_prefix, clips_dir
from .holiday import note_trashed
from .stage import PAGE_AUDIO, PAGE_VIDEO
from .sub_lines import CueCache, SecondSubtitle, SubtitleLinesDialog, line_target, subtitle_file, text_at
from .taskbar import Taskbar
from .util import (SUB_EXTS, display_name, find_subtitle_candidates, fmt_time, is_url, natural_key, short_path,
                   subtitles_for, trash_word)

INTRO_CHAPTER = re.compile(r"^\s*(op|opening|intro|introduction|opening credits|title sequence)\b", re.I)
CREDITS_MIN_LEFT_MS = 10_000   # a file must be longer than its credits by this much before they're skipped
FADE_S = 60                    # the sleep timer turns the sound down over its last minute
POWER_WAIT_S = 30              # the computer sleeps or shuts down after this long, unless you cancel
# what the sleep timer does when it ends: (what it's called, what the countdown says)
SLEEP_ACTIONS = {"pause": ("Pause", "Pausing"), "quit": ("Quit Pylon", "Quitting"),
                 "sleep": ("Put the computer to sleep", "Sleeping"), "shutdown": ("Shut down the computer", "Shutting down")}


def sleep_actions() -> dict:
    """The sleep timer's endings this system offers, key -> name. macOS can only shut down through an app
    that asks for permission to control the computer, so it isn't offered there."""
    return {k: name for k, (name, _verb) in SLEEP_ACTIONS.items() if not (k == "shutdown" and sys.platform == "darwin")}


def then_text(key: str) -> str:
    """The sleep timer's ending as the second half of a sentence: "quit Pylon", "put the computer to sleep"."""
    name = SLEEP_ACTIONS.get(key, SLEEP_ACTIONS["pause"])[0]
    return name[0].lower() + name[1:]


def power_command(action: str) -> list[str] | None:
    """The system's own command to sleep or shut down, or None to do it another way (Windows sleep)."""
    if sys.platform == "win32":
        return ["shutdown", "/s", "/t", "0"] if action == "shutdown" else None
    if sys.platform == "darwin":
        return ["pmset", "sleepnow"] if action == "sleep" else None
    return ["systemctl", "suspend" if action == "sleep" else "poweroff"]


def window_size_for(video: tuple[int, int], factor: float, dpr: float, chrome: tuple[int, int],
                    avail: tuple[int, int]) -> tuple[int, int] | None:
    """The window size (logical pixels) that shows the video at `factor` of its real size, with the
    window's other parts (`chrome`) around it, made smaller to fit the screen's free area if needed;
    factor 0 = as big as fits. None when there's no picture."""
    vw, vh = video
    if vw <= 0 or vh <= 0:
        return None
    dpr = dpr or 1.0
    room_w, room_h = avail[0] - chrome[0], avail[1] - chrome[1]
    if room_w <= 0 or room_h <= 0:
        return None
    w, h = vw / dpr * (factor or 1e9), vh / dpr * (factor or 1e9)
    scale = min(1.0, room_w / w, room_h / h)
    return round(w * scale) + chrome[0], round(h * scale) + chrome[1]


def intro_skip_target(chapters, t: int):
    """chapters: [(start_ms, name)]. Where the chapter after the one playing at t starts, if the one playing
    is called Opening, Intro, OP and the like; else None."""
    for i, (start, name) in enumerate(chapters):
        nxt = chapters[i + 1][0] if i + 1 < len(chapters) else None
        if start <= t and (nxt is None or t < nxt):
            return nxt if nxt is not None and INTRO_CHAPTER.search(name or "") else None
    return None


class ExtrasMixin:
    def _init_extras(self):
        self.cue_cache = CueCache()
        self.second_sub = SecondSubtitle(self)
        self.second_sub_path = ""          # the second subtitle file for this video, or ""
        self._credits_done = None          # the file whose credits were skipped already
        self._fitted_for = None            # the file the window was last sized to
        self._fs_back = None               # the window's place before full screen on another screen
        self._power_box = None
        self._lines_dlg = None             # the open list of subtitle lines, if any
        self.clipper = Recorder(self)
        self.clipper.finished.connect(lambda f: self.toast(f"Clip saved to {short_path(os.path.dirname(f))}"))
        self.clipper.failed.connect(lambda why: self.toast(f"Couldn't save the clip: {why}"))
        self.recorder = Recorder(self)
        self.recorder.finished.connect(lambda f: self.toast(f"Recording saved to {short_path(os.path.dirname(f))}"))
        self.recorder.failed.connect(lambda why: self.toast(f"Couldn't record: {why}"))
        self.taskbar = Taskbar(self)
        self.taskbar.clicked.connect(lambda cmd: self.media_command({"prev": "previous"}.get(cmd, cmd)))
        self.bottom.skip_clicked.connect(lambda: self.do("skip_intro", key=False))
        self.engine.media_changed.connect(self._extras_new_media)
        self.engine.vout_changed.connect(lambda _n: QTimer.singleShot(300, self._auto_fit_window), Qt.QueuedConnection)
        self._init_more()                   # window_more.py: the 1.9.1 features

    def _extra_actions(self, quiet) -> dict:
        """The 1.9 actions for the window's action table (window_actions.py); quiet(fn) shows no message."""
        return {
            "sub_prev_line": lambda _a: self.sub_line("prev"),
            "sub_next_line": lambda _a: self.sub_line("next"),
            "sub_replay_line": lambda _a: self.sub_line("again"),
            "sub_lines": quiet(self.show_sub_lines),
            "second_subs": lambda _a: self.toggle_second_subs(),
            "skip_intro": lambda _a: self.skip_intro(),
            "copy_frame": lambda _a: self.copy_frame(),
            "save_clip": lambda _a: self.save_clip(),
            "record": lambda _a: self.toggle_record(),
            "trash": lambda _a: self.trash_current(),
            "window_fit": lambda _a: self.size_window_to_video(1.0),
        }

    def say(self, msg):
        """Show a message, if there is one (a menu entry calling a method that returns why it can't)."""
        if msg:
            self.toast(msg)

    def _extras_new_media(self, _target=""):
        self.second_sub_path = ""
        self.second_sub.set_line("", self.second_sub.px)
        self.second_sub.hide()
        self._credits_done = None
        self.bottom.skip.hide()
        if self._lines_dlg is not None:     # its lines belong to the file that was playing
            self._lines_dlg.close()

    # ================================================================ skip intro and credits
    def show_skips(self) -> tuple[int, int]:
        cur = self.engine.current
        if not cur or is_url(cur):
            return 0, 0
        return self.store.show_skips(os.path.dirname(cur))

    def skip_start(self, path: str, start_ms: int) -> int:
        """Where a file starts: after the folder's intro, if it would start inside it."""
        if not path or is_url(path):
            return start_ms
        intro, _credits = self.store.show_skips(os.path.dirname(path))
        if intro and start_ms < intro:
            QTimer.singleShot(900, lambda: self.toast(f"Skipped the intro ({fmt_time(intro)})"))
            return intro
        return start_ms

    def set_show_skip(self, which: str, clear: bool = False) -> str:
        """Mark where the intro ends, or where the credits start, at the current time, for every file in
        this folder."""
        e = self.engine
        if not e.current or is_url(e.current):
            return "Skipping works for files on this computer"
        folder = os.path.dirname(e.current)
        t, ln = e.time(), e.length()
        if clear:
            self.store.set_show_skip(folder, which, 0)
            msg = "Intro: not skipped" if which == "intro" else "Credits: not skipped"
        elif which == "intro":
            if t < 1000:
                return "Play to the end of the intro first"
            self.store.set_show_skip(folder, "intro", t)
            msg = f"Every file in this folder starts at {fmt_time(t)}"
        else:
            if ln <= 0 or ln - t < 1000:
                return "Play to the start of the credits first"
            self.store.set_show_skip(folder, "credits", ln - t)
            msg = f"The last {fmt_time(ln - t)} of every file in this folder is skipped"
        self.sidebar.refresh_skips()
        return msg

    def _intro_chapter(self):
        """The start of the next chapter when the chapter playing now is an intro or opening, else None."""
        e = self.engine
        chapters = [(start, name) for _i, name, start in e.chapters() if start >= 0]
        if len(chapters) < 2:
            return None
        return intro_skip_target(chapters, e.time())

    def skip_intro(self):
        e = self.engine
        if not e.current:
            return None
        nxt = self._intro_chapter()
        if nxt is not None:
            e.seek(nxt)
            return "Skipped the intro"
        intro, _c = self.show_skips()
        if intro and e.time() < intro:
            e.seek(intro)
            return "Skipped the intro"
        return "No intro to skip here"

    def _skip_tick(self):
        """Skip the credits; show Skip intro during a chapter called Opening or Intro."""
        e = self.engine
        if not e.current or not e.is_playing():
            return
        _intro, credits = self.show_skips()
        ln = e.length()
        if credits and ln > credits + CREDITS_MIN_LEFT_MS and self._credits_done != e.current \
                and e.time() >= ln - credits:
            self._credits_done = e.current
            self.toast("Skipped the credits")
            e.pause()
            self._on_ended()                # as if it ended by itself: next episode, loop, sleep timer...
        in_intro = self._intro_chapter() is not None
        if in_intro == self.bottom.skip.isHidden():
            self.bottom.skip.setVisible(in_intro)
            if in_intro:
                self._poke(4)

    # ================================================================ subtitle lines
    def current_cues(self):
        path = subtitle_file(self.engine)
        return path, self.cue_cache.get(path)

    def sub_line(self, which: str):
        e = self.engine
        if not e.current:
            return None
        path, cues = self.current_cues()
        if not cues:
            return "Line jumps need a subtitle file (added, downloaded, or next to the video)"
        target = line_target(cues, e.time(), e.live["sub_delay"], which)
        if target is None:
            return "No line before this" if which == "prev" else ("No more lines" if which == "next" else None)
        e.seek(max(0, target))
        return {"prev": "Previous line", "next": "Next line", "again": "This line again"}[which]

    def show_sub_lines(self):
        path, cues = self.current_cues()
        if not cues:
            self.toast("The list of lines needs a subtitle file (added, downloaded, or next to the video)")
            return
        if self._lines_dlg is not None:
            self._lines_dlg.close()
        dlg = SubtitleLinesDialog(self, path, cues)
        dlg.jump.connect(self.engine.seek)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.destroyed.connect(lambda *_: setattr(self, "_lines_dlg", None))
        self._lines_dlg = dlg
        dlg.show()

    # ================================================================ a second subtitle file
    def second_sub_choices(self) -> list[str]:
        """Subtitle files that could show at the top: those next to the video and those added."""
        cur = self.engine.current
        if not cur or is_url(cur):
            return []
        # only this video's own files, not the other episodes' in a shared Subs folder
        files = sorted((p for p in subtitles_for(cur, find_subtitle_candidates(cur)) if os.path.isfile(p)),
                       key=lambda p: natural_key(os.path.basename(p)))
        files += [p for p in self.engine.extra_subs if p not in files and not is_url(p) and os.path.isfile(p)]
        return files

    def set_second_subs(self, path: str):
        self.second_sub_path = path or ""
        self.sidebar.refresh_sub_lines()        # the panel's box says it too, when picked in the menu or by key
        if not path:
            self.second_sub.hide()
            self.toast("Second subtitles off")
            return
        self.cue_cache.get(path)
        self.toast(f"Second subtitles: {os.path.basename(path)}")

    def choose_second_subs(self):
        cur = self.engine.current
        start = os.path.dirname(cur) if cur and not is_url(cur) else ""
        pattern = "Subtitles (" + " ".join(f"*{x}" for x in sorted(SUB_EXTS)) + ")"
        path, _ = QFileDialog.getOpenFileName(self, "Second subtitles", start, pattern)
        if path:
            self.set_second_subs(path)

    def toggle_second_subs(self):
        if self.second_sub_path:
            self.set_second_subs("")
            return None
        main = subtitle_file(self.engine)
        others = [p for p in self.second_sub_choices() if p != main]
        if others:
            self.set_second_subs(others[0])
            return None
        return "No second subtitle file next to this video: add one from the Subtitles menu"

    def _second_tick(self):
        w = self.second_sub
        e = self.engine
        if (not self.second_sub_path or not e.current or self.stage.currentIndex() != PAGE_VIDEO
                or self.isMinimized() or not self.isVisible() or self._pip):
            if w.isVisible():
                w.hide()
            return
        cues = self.cue_cache.get(self.second_sub_path)
        text = text_at(cues, e.time(), e.live["sub_delay"])
        left, right = self._panel_cover()
        tl = self.stage.mapToGlobal(QPoint(left, 0))
        sw, sh = max(1, self.stage.width() - left - right), self.stage.height()
        px = max(14, min(44, round(sh * 0.045)))
        w.set_line(text, px)
        if not text:
            if w.isVisible():
                w.hide()
            return
        width = min(sw - 40, max(320, round(sw * 0.8)))
        height = w.height_for(width)
        top = tl.y() + (68 if self._bars_visible else 18)
        rect = QRect(tl.x() + (sw - width) // 2, top, width, height)
        if w.geometry() != rect:
            w.setGeometry(rect)
        if not w.isVisible():
            w.show()
            w.raise_()

    # ================================================================ copy the picture
    def copy_frame(self):
        e = self.engine
        if not e.current or self.stage.currentIndex() != PAGE_VIDEO:
            return "Nothing to copy"
        tmp = os.path.join(tempfile.gettempdir(), f"pylon-frame-{os.getpid()}.png")
        if not e.snapshot(tmp):
            return "Couldn't copy the picture"
        image = QImage(tmp)
        try:
            os.remove(tmp)
        except OSError:
            pass
        if image.isNull():
            return "Couldn't copy the picture"
        QApplication.clipboard().setImage(image)
        return "Picture copied"

    # ================================================================ Recycle Bin
    def trash_file(self, path: str) -> bool:
        """Move a file to the Recycle Bin (or Trash), so it can be brought back."""
        if not path or is_url(path) or not os.path.isfile(path):     # a file, never a folder (a DVD folder)
            return False
        try:
            done = QFile.moveToTrash(path)
        except Exception:
            done = False
        if isinstance(done, tuple):
            done = done[0]
        if not done:
            return False
        rows = [i for i, q in enumerate(self.queue) if q.get("path") == path]
        if rows:
            self.remove_from_queue(rows)
        self.store.data["recent"] = [r for r in self.store.data["recent"] if r.get("path") != path]
        note_trashed(self.store.data, path, self.store.data["positions"].pop(path, {}))   # still in the year's recap
        self.store.save("recent")
        if self.library.isVisible():
            self.library.refresh_library()
        return True

    def _trash_and_say(self, path: str):
        name = display_name(path)
        self.toast(f"Moved {name} to the {trash_word()}" if self.trash_file(path)
                   else f"Couldn't move {name} to the {trash_word()}")

    def trash_path(self, path: str):
        """From a menu: the file playing now is let go of first (Windows keeps open files locked)."""
        if path == self.engine.current:
            self.trash_current()
        else:
            self._trash_and_say(path)

    def trash_current(self):
        e = self.engine
        path = e.current
        if not path or is_url(path) or e.is_disc():
            return f"Only files on this computer can go to the {trash_word()}"
        if not self.play_next():
            self.close_media()
        QTimer.singleShot(900, lambda: self._trash_and_say(path))
        return None

    # ================================================================ clips and recording
    def save_clip(self):
        e = self.engine
        a, b = self.ab_loop
        if not e.current or a is None or b is None:
            return "Mark a part with Repeat a part (A–B) first, then save it"
        if is_url(e.current):
            return "Clips can be saved from files on this computer; record a stream instead"
        if self.clipper.busy():
            return "A clip is still being saved"
        title = e.current_title or display_name(e.current)
        prefix = clip_prefix(clips_dir(), title, a, b)
        if not self.clipper.start(e.current, prefix, a, b):
            return None
        return f"Saving {fmt_time(a)} – {fmt_time(b)} as a clip"

    def toggle_record(self):
        e = self.engine
        if self.recorder.busy():
            self.recorder.stop()            # its finished or failed message says where it went
            self.sidebar.refresh_record()
            return None
        if not e.current or not is_url(e.current):
            return "Recording is for streams; for a file, save a part as a clip"
        title = e.current_title or display_name(e.current)
        extra = list(e.url_options.get(e.current, ())) + [o for o in e.media_options(e.current)
                                                         if not o.startswith(":no-video")]
        if not self.recorder.start(e.resolved.get(e.current, e.current), clip_prefix(clips_dir(), title, None, None), extra=extra):
            return None
        self.sidebar.refresh_record()
        return "Recording the stream to your Videos folder"

    # ================================================================ window size and full screen
    def size_window_to_video(self, factor: float, quiet: bool = False):
        """Size the window to show the video at 50%, 100% or 200%, or as big as fits (0)."""
        e = self.engine
        if self.isFullScreen() or self._pip or not e.current:
            return None
        vw, vh = e.video_size()
        if vw <= 0 or vh <= 0:
            return None if quiet else "No picture to size the window to"
        if e._turned():
            vw, vh = vh, vw
        if self.isMaximized():
            self.showNormal()
        scr = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        frame = self.frameGeometry().size() - self.size()
        chrome = (self.width() - self.video.width(), self.height() - self.video.height())
        size = window_size_for((vw, vh), factor, self.devicePixelRatioF(),
                               chrome, (scr.width() - frame.width(), scr.height() - frame.height()))
        if not size:
            return None
        w, h = max(self.minimumWidth(), size[0]), max(self.minimumHeight(), size[1])
        geo = self.geometry()
        cx, cy = geo.center().x(), geo.center().y()
        x = min(max(scr.left(), cx - w // 2), scr.right() - w - frame.width())
        y = min(max(scr.top(), cy - h // 2), scr.bottom() - h - frame.height())
        self.setGeometry(QRect(max(scr.left(), x), max(scr.top(), y), w, h))
        self._overlay_geo = None
        if quiet:
            return None
        return "Window: as big as fits" if not factor else f"Window: {round(factor * 100)}%"

    def _auto_fit_window(self):
        """Preferences > Interface: size the window to each new video, at most as big as the screen."""
        e = self.engine
        if (not self.store.setting("fit_window") or not e.current or self._fitted_for == e.current
                or self.isFullScreen() or self.isMaximized() or self._pip
                or self.stage.currentIndex() != PAGE_VIDEO):
            return
        if e.video_size()[0] > 0:
            self._fitted_for = e.current
            self.size_window_to_video(1.0, quiet=True)

    def fullscreen_screen(self):
        """The screen full screen goes to, from Preferences, if it's connected and isn't this one."""
        name = self.store.setting("fullscreen_screen") or ""
        if not name:
            return None
        for scr in QGuiApplication.screens():
            if scr.name() == name:
                return scr if scr is not self.screen() else None
        return None

    def _show_fullscreen(self):
        scr = self.fullscreen_screen()
        if scr is not None:
            self._fs_back = (self.saveGeometry(), self.isMaximized())
            if self.isMaximized():
                self.showNormal()
            g = scr.availableGeometry()
            self.move(g.topLeft() + QPoint(40, 40))
            if self.windowHandle():
                self.windowHandle().setScreen(scr)
        self.showFullScreen()

    def _leave_fullscreen_screen(self):
        """Back on the screen the window was on before full screen went to another one."""
        if self._fs_back is not None:
            geo, was_max = self._fs_back
            self._fs_back = None
            self.restoreGeometry(geo)
            if was_max:
                self.showMaximized()

    @staticmethod
    def screen_choices() -> list[tuple[str, str]]:
        out = [("", "The screen Pylon is on")]
        for i, scr in enumerate(QGuiApplication.screens(), 1):
            g = scr.geometry()
            label = scr.model() or scr.manufacturer() or f"Screen {i}"
            out.append((scr.name(), f"{i}: {label} ({g.width()}×{g.height()})"))
        return out

    # ================================================================ sleep timer
    def set_sleep_timer(self, minutes):
        self._sleep_chapter_end = None
        if minutes == -2:                   # end of this chapter, for audiobooks and long files (1.9.1)
            end = self.chapter_end_ms()
            if end is None:
                minutes = -1
                self.sidebar.sleep.select(-1)
                self.toast("No chapters here, so at the end of this file instead")
            else:
                self._sleep_chapter_end = end
                self._sleep_end_of_file = False
                self._sleep_deadline = time.monotonic() + self.chapter_left_s()
                self.engine.set_fade(1.0)
                self.toast("Sleep at the end of this chapter")
                return
        self._sleep_end_of_file = minutes == -1
        self._sleep_deadline = time.monotonic() + minutes * 60 if minutes and minutes > 0 else None
        self.engine.set_fade(1.0)
        self._show_sleep_end_of_file()
        if minutes == 0:
            self.sidebar.set_sleep_text("")
            self.toast("Sleep timer off")
        elif minutes == -1:
            self.toast("Sleep at the end of this file")
        else:
            self.toast(f"Sleep in {minutes} min")

    def _show_sleep_end_of_file(self):
        """The panel's line for "at the end of this file", with the ending picked now (it can be changed)."""
        if self._sleep_end_of_file:
            self.sidebar.set_sleep_text(f"At the end of this file: {then_text(self.store.setting('sleep_action'))}")

    def _sleep_tick(self, now: float):
        if self._sleep_chapter_end is not None:      # follows jumps and speed changes
            self._sleep_deadline = now + self.chapter_left_s()
        left = self._sleep_deadline - now
        if left <= 0:
            self._sleep_deadline = self._sleep_chapter_end = None
            self.sidebar.sleep.select(0)
            self.sidebar.set_sleep_text("")
            self.sleep_timer_ended()
            return
        # the fade, or back to the full volume if it was turned off during the last minute
        self.engine.set_fade(left / FADE_S if self.store.setting("sleep_fade") and left < FADE_S else 1.0)
        verb = SLEEP_ACTIONS.get(self.store.setting("sleep_action"), SLEEP_ACTIONS["pause"])[1]
        self.sidebar.set_sleep_text(f"{verb} in {fmt_time(left * 1000)}")

    def sleep_timer_ended(self):
        """Pause, then do what Preferences say: nothing more, quit, sleep or shut down."""
        e = self.engine
        e.pause()
        e.set_fade(1.0)
        action = self.store.setting("sleep_action")
        if action not in sleep_actions() or action == "pause":
            self.toast("Sleep timer: paused")
        elif action == "quit":
            self.toast("Sleep timer: quitting")
            QTimer.singleShot(1200, self.close)
        else:
            self._ask_power(action)

    def _ask_power(self, action: str):
        """A box that counts down before the computer sleeps or shuts down; Cancel stops it."""
        word = "sleep" if action == "sleep" else "shut down"
        box = QMessageBox(QMessageBox.NoIcon, "Sleep timer", "", QMessageBox.Cancel, self)
        box.setWindowModality(Qt.NonModal)
        box.button(QMessageBox.Cancel).setIcon(QIcon())      # plain, like Pylon's other boxes
        left = [POWER_WAIT_S]

        def tick():
            if left[0] <= 0:
                timer.stop()
                box.rejected.disconnect()       # it closes because the time is up, not because of Cancel
                box.done(0)
                self._power_box = None
                self.do_power(action)
                return
            box.setText(f"The computer will {word} in {left[0]} seconds.")
            left[0] -= 1
        timer = QTimer(box)
        timer.setInterval(1000)
        timer.timeout.connect(tick)
        box.rejected.connect(lambda: (timer.stop(), self.toast(f"Sleep timer: won't {word}")))
        box.finished.connect(lambda _r: setattr(self, "_power_box", None))
        tick()
        timer.start()
        self._power_box = box
        box.show()

    def do_power(self, action: str) -> bool:
        self._save_position()
        self.store.save_now()
        cmd = power_command(action)
        try:
            if cmd is None and sys.platform == "win32":
                import ctypes
                return bool(ctypes.windll.powrprof.SetSuspendState(False, False, False))
            if cmd:
                kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}   # no console window
                subprocess.Popen(cmd, **kw)
                return True
        except Exception:
            pass
        self.toast("The computer didn't let Pylon do that")
        return False

    # ================================================================ the taskbar
    def _extras_time_tick(self):
        self._skip_tick()
        if self.taskbar.ptr is not None:
            e = self.engine
            has = bool(e.current) and self.stage.currentIndex() in (PAGE_VIDEO, PAGE_AUDIO)
            self.taskbar.update(e.is_playing(), e.time() if has else 0, e.length() if has else 0, has)

    def _extras_shutdown(self):
        self._more_shutdown()
        for r in (self.recorder, self.clipper):
            r.stop()
        self.taskbar.close()
        if self._power_box is not None:
            self._power_box.reject()

