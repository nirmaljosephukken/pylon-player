"""Main window: stage (home / video / now playing) between the library on the
left and the settings sidebar on the right, with floating top and bottom
bars that appear when you move the mouse and vanish when you move away."""
import os
import sys
import time

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QKeySequence, QShortcut, QRegion
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QMainWindow, QStackedWidget, QVBoxLayout,
                               QWidget)

from . import APP_NAME, overlay, theme
from .controls import BottomBar, TopBar
from .engine import Engine
from .home import HomePage, NowPlayingPage
from .library import LibraryPanel
from .sidebar import SettingsSidebar
from .store import DEFAULT_SHORTCUTS, QUEUE_MODES
from .util import fmt_time, is_audio, parse_jump, is_disc, is_url, win_enable_close, win_set_topmost
from .stage import PAGE_AUDIO, PAGE_HOME, PAGE_VIDEO, VideoSurface  # noqa: F401  (tests import these from here)
from .autocrop import BorderFinder
from .read_aloud import ReadAloud
from .thumbs import ThumbnailMaker
from .updates import UpdateChecker
from .waveform import WaveformMaker
from .media_controls import MediaControls
from .widgets import IconButton, JumpBox, SeekPreview, Toast
from .window_actions import ActionsMixin
from .window_extras import ExtrasMixin
from .window_menus import MenusMixin
from .window_more import MoreMixin
from .window_panels import PanelsMixin
from .play_queue import PlayQueue
from .window_playback import PlaybackMixin, StreamProbe
from .window_system import SystemMixin

VSR_FULLSCREEN_RETRIES_MS = (600, 1500)    # extra Super Resolution redraws in full screen (#42)
WINDOW_MOVE_HIDE_S = 0.25                   # floating bars stay hidden this long after the window moves (#59)


def fitted_size(sw, sh, aspect, whole=True):
    """The size of a picture with this aspect ratio fitted inside sw x sh, touching two sides. The one rule
    for where the picture goes (#42): the Super Resolution area, the "fills the screen" test and the
    zoom/pan maths all use it. `whole` rounds to whole pixels, at least 1 and never past the area."""
    if sw / sh > aspect:
        w, h = sh * aspect, sh
    else:
        w, h = sw, sw / aspect
    if whole:
        w, h = max(1, min(sw, round(w))), max(1, min(sh, round(h)))
    return w, h

MEDIA_KEYS = {Qt.Key_MediaTogglePlayPause: "toggle", Qt.Key_MediaPlay: "toggle", Qt.Key_MediaPause: "pause",
              Qt.Key_MediaNext: "next", Qt.Key_MediaPrevious: "previous", Qt.Key_MediaStop: "stop"}



# A second key that does the same as a shortcut: the keypad's Enter for Return, and Ctrl with + for Ctrl+=,
# which is what the keypad's + and the + key of many keyboards send (#39).
SHORTCUT_ALIASES = {"Return": "Enter", "Ctrl+=": "Ctrl++"}

class MainWindow(SystemMixin, MenusMixin, PanelsMixin, PlaybackMixin, ActionsMixin, ExtrasMixin, MoreMixin, QMainWindow):
    def __init__(self, store):
        super().__init__()
        # Window state that Qt events can read before the rest is built, or that is set on first use.
        self.video = None                # the video page, made below
        self._vsr_late = []              # redraws after a full-screen resize (#42), made below
        self._vsr_told = False           # a "Super Resolution paused" message is showing for full screen
        self._bars_visible = False
        self._shown_once = False
        self._overlay_fixes = 0          # times the bars were put back since they were last shown (#40)
        self._overlay_checks = 0         # times we asked where the window manager put them (#81)
        self._pin_state = None           # whether the bars were last laid out pinned (#68)
        self._moving_until = 0.0         # the window is being dragged until then (#59)
        self._was_max = False            # maximized before full screen
        self._cast_menu = None           # the Cast menu while it's open
        self._shortcuts = []
        self._resume_title = None        # the DVD/Blu-ray title the resume point belongs to
        self._action_table = None        # do()'s handlers, by action name
        self._shut_down = False
        self.store = store                     # main() has applied the theme and accent already
        self.setWindowTitle(APP_NAME)
        self.resize(1200, 740)
        self.setMinimumSize(640, 400)
        self.setAcceptDrops(True)

        self.engine = Engine(store, self)      # starts VLC once, with the saved subtitle style
        self.stream_probe = StreamProbe(self)
        self.stream_probe.finished.connect(self._stream_probed)

        self.play_queue = PlayQueue()          # self.queue and self.qindex are its items and index
        self.queue_mode = self.store.setting("queue_mode") if self.store.setting("queue_mode") in QUEUE_MODES else "next"
        self.hide_ui = False
        self._pip = None
        self._last_mouse = QPoint()
        self._last_move = 0.0
        self._force_show_until = 0.0
        self._resume_until = 0.0
        self._resume_ms = 0
        self._track_prefs = ("", "")
        self._live_folder = None        # folder of the file playing, to tell when another show starts (H3)
        self._hold_rate = None          # the speed to go back to after holding for 2x
        self._hold_key = None           # the key that started it, whose release ends it
        self._jump_box = None           # the box for typing a time to jump to
        self.media_keys = MediaControls(self)     # media keys and the system's media controls
        self.read_aloud = ReadAloud(self)         # subtitles read aloud with the computer's voices (#103)
        # a new video, or subtitles added or downloaded for it: work out which file to read
        self.engine.media_changed.connect(lambda _t: QTimer.singleShot(60, self.read_aloud.refresh))
        self.engine.subtitle_added.connect(self.read_aloud.refresh, Qt.QueuedConnection)
        self.media_keys.position_source = lambda: self.engine.time() if self.engine.current else 0
        self.media_keys.command.connect(self.media_command)
        self.media_keys.seek_to.connect(lambda ms: self.engine.seek(ms) if self.engine.current else None)
        self._prefs_applied = False
        self._live_applied = False
        self._sleep_deadline = None
        self._sleep_end_of_file = False
        self._last_saved = 0.0
        self._overlay_geo = None
        self.ab_loop = [None, None]      # A–B repeat: start and end in ms
        self._ab_jumped = 0.0
        self._in_menu = False            # a disc is showing its menu

        # ---------------- layout
        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.setCentralWidget(central)

        self.stage = QStackedWidget()
        self.stage.setObjectName("Stage")
        self.stage.setMinimumWidth(240)
        self.home = None  # created after library (home uses it)
        self.video = VideoSurface(store)
        self.now_playing = NowPlayingPage(self)

        # overlays (separate translucent windows over the video)
        self.top = TopBar(self)
        self.bottom = BottomBar(self)
        self.bottom.cone.set_max(self.engine.max_volume())
        for bar in (self.top, self.bottom):
            bar.setMouseTracking(True)
            bar.installEventFilter(self)
        self.osd = Toast(self)
        self.seek_preview = SeekPreview(self)
        self.thumbs = ThumbnailMaker(self)
        self.borders = BorderFinder(self)        # the auto crop's look at the picture (#100)
        self.borders.found.connect(self._auto_crop_found)
        self._announce_crop = False              # say what the auto crop found, once it's picked
        self.thumbs.frame_ready.connect(self._hover_frame_ready)
        self._hover_at = None
        self._hover_rest = QTimer(self)          # a pointer resting on the seek bar gets its exact frame
        self._hover_rest.setSingleShot(True)
        self._hover_rest.setInterval(150)
        self._hover_rest.timeout.connect(self._hover_rested)
        self.waves = WaveformMaker(self)
        self.waves.ready.connect(self._wave_ready, Qt.QueuedConnection)
        self.waves.silence.connect(self._silence_ready, Qt.QueuedConnection)
        self.waves.loudness.connect(self.engine.set_loudness, Qt.QueuedConnection)    # night mode
        self._trim = None                # (start, end) ms of a song's sound without its silence (#86)
        self._trim_started = self._trim_ended = False
        self.updater = UpdateChecker(self.store, self)
        self.updater.found.connect(self._update_found)
        self.updater.none.connect(self._update_none)
        self.updater.failed.connect(self._update_failed)
        self._update_release = None      # a newer release we know about
        self._manual_update_check = False

        self._init_extras()               # window_extras.py
        self.library = LibraryPanel(self)
        self.home = HomePage(self)
        self.stage.addWidget(self.home)
        self.stage.addWidget(self.video)
        self.stage.addWidget(self.now_playing)
        self.sidebar = SettingsSidebar(self)
        self._make_panel_slots()          # the panels slide in their slots (#54, #63)
        self.library.show_queue_mode(self.queue_mode)

        # The stage sits in a column of its own. Pinned bars are laid out above and below it there,
        # as ordinary parts of the window, instead of floating over the video (#81).
        self.middle = QWidget()
        self.middle_lay = QVBoxLayout(self.middle)
        self.middle_lay.setContentsMargins(0, 0, 0, 0)
        self.middle_lay.setSpacing(0)
        self.middle_lay.addWidget(self.stage, 1)
        lay.addWidget(self.lib_slot)
        lay.addWidget(self.middle, 1)
        lay.addWidget(self.side_slot)

        # ---------------- wiring
        self.video.action.connect(lambda action: self.do(action, key=False))
        self.video.pressed.connect(self._drop_slider_focus)
        self.video.hold.connect(lambda on: self.hold_fast(on))
        self.video.context.connect(self.show_context_menu)
        self.video.wheel.connect(lambda d: self.do("vol_up" if d > 0 else "vol_down", key=False))
        self.video.zoom_wheel.connect(self._zoom_wheel)
        # VLC 3's Super Resolution mode doesn't redraw at a new size after the video
        # area is resized: the picture stays the old size, or goes black (#42).
        # Restart the video output once the resize has settled.
        self._vsr_timer = QTimer(self)
        self._vsr_timer.setSingleShot(True)
        self._vsr_timer.setInterval(150)
        self._vsr_timer.timeout.connect(self._vsr_refresh)
        # In full screen some GPUs are still settling after 150 ms, and the picture stays
        # black (#42), so redraw again a little later. Restarting these on every resize
        # means they run once the panel has finished moving.
        for ms in VSR_FULLSCREEN_RETRIES_MS:
            t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(ms)
            t.timeout.connect(self._vsr_refresh)
            self._vsr_late.append(t)
        # Super Resolution goes black whenever VLC has to letterbox the picture in its video area (#42),
        # so with it on, Pylon draws the black bars itself and sizes VLC's area to the picture.
        # Fill window crops the picture to the video page's shape, so it follows the window (#100)
        self.video.resized.connect(lambda: self.engine.set_area(self.video.width(), self.video.height()))
        self.video.resized.connect(self._fit_video)
        self.engine.picture_changed.connect(self._fit_video)
        self.engine.wake_picture.connect(self._wake_picture)
        self.engine.vout_changed.connect(lambda _n: QTimer.singleShot(250, self._sync_audio_page), Qt.QueuedConnection)
        # ...and it's set aside where it would go black: bars Pylon made in full screen, upscaling in a window.
        self._vsr_policy_timer = QTimer(self)
        self._vsr_policy_timer.setSingleShot(True)
        self._vsr_policy_timer.setInterval(500)
        self._vsr_policy_timer.timeout.connect(self._vsr_policy)
        for sig in (self.video.resized, self.engine.picture_changed, self.stage.currentChanged):
            sig.connect(lambda *_: self._vsr_policy_timer.start())
        self.stage.currentChanged.connect(lambda _i: self._fit_video())
        self.video.resized.connect(self._vsr_resized)
        QGuiApplication.instance().applicationStateChanged.connect(self._pip_app_state)
        self.video.pan.connect(self._pan_video)
        # a new file starts unzoomed; the sidebar's crop and zoom choices end interactive zoom
        self.engine.media_changed.connect(
            lambda _t: QTimer.singleShot(0, lambda: self.video.set_zoomed(bool(self.engine.izoom))))
        self.sidebar.zoom.picked.connect(lambda _v: self.video.set_zoomed(False))
        self.sidebar.crop.picked.connect(lambda _v: self.video.set_zoomed(False))

        t, b = self.top, self.bottom
        t.library_clicked.connect(lambda: self.toggle_library())
        t.folder_clicked.connect(lambda: self.browse_folder(self.current_folder()))
        t.pip_clicked.connect(self.toggle_pip)
        t.fullscreen_clicked.connect(self.toggle_fullscreen)
        t.menu_clicked.connect(lambda: self.show_main_menu(self.top.btn_menu))
        t.minimize_clicked.connect(self.minimize_window)
        t.close_clicked.connect(self.close_media)
        b.play_clicked.connect(lambda: self.do("play_pause", key=False))
        b.prev_clicked.connect(lambda: self.do("prev", key=False))
        b.next_clicked.connect(lambda: self.do("next", key=False))
        b.subs_clicked.connect(self.show_subs_menu)
        b.audio_clicked.connect(self.show_audio_menu)
        b.queue_clicked.connect(lambda: self.toggle_queue())
        b.sidebar_clicked.connect(lambda: self.toggle_sidebar())
        b.mute_clicked.connect(lambda: self.do("mute", key=False))
        b.resume_clicked.connect(self._accept_resume)
        b.speed_clicked.connect(lambda: self.open_sidebar_tab("playback"))
        b.time_clicked.connect(self.show_jump_box)
        b.seek.seek_requested.connect(self.engine.seek)
        b.seek.hovered.connect(self._seek_hover)
        b.seek.hover_left.connect(self.seek_preview.defer_hide)
        self.seek_preview.clicked.connect(self.engine.seek)
        b.cone.volume_changed.connect(self._cone_volume)
        b.set_volume(self.engine.volume(), False)

        e = self.engine
        # Queued: VLC can fire these from inside our own call into it (e.g. stop()),
        # and calling back into VLC from there would deadlock.
        e.state_changed.connect(self._on_state, Qt.QueuedConnection)
        e.length_changed.connect(lambda _: self.bottom.set_time(e.time(), e.length()), Qt.QueuedConnection)
        e.tracks_changed.connect(self._on_tracks, Qt.QueuedConnection)
        e.renderers_changed.connect(self._renderers_changed, Qt.QueuedConnection)

        self.install_shortcuts()
        QApplication.instance().installEventFilter(self)    # to see the key held for 2x speed being let go

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(50)
        self._ui_timer.timeout.connect(self._ui_tick)
        self._ui_timer.start()
        self._time_timer = QTimer(self)
        self._time_timer.setInterval(250)
        self._time_timer.timeout.connect(self._time_tick)
        self._time_timer.start()

        saved = [x for x in store.data.get("queue", []) if isinstance(x, dict) and x.get("path")]
        if saved:
            self.queue = saved
            self.library.refresh_queue()

        self.show_home()

    # ================================================================ startup
    def showEvent(self, e):
        super().showEvent(e)
        if not self._shown_once:
            self._shown_once = True
            self._dark_titlebar()
            self.engine.set_window(int(self.video.canvas.winId()))
            if self.store.setting("media_controls"):
                self.media_keys.start(int(self.winId()))
                self.taskbar.start(int(self.winId()))      # Windows: progress and buttons on the taskbar
            if self.can_integrate_desktop() and self.store.setting("desktop_entry") not in (None, "", os.environ.get("APPIMAGE")):
                self.install_desktop_entry(quiet=True)   # the AppImage was moved or updated
            if not self.engine.ok:
                QTimer.singleShot(200, self._vlc_missing)
            elif not self.store.setting("onboarded"):
                QTimer.singleShot(300, self._welcome)
            if not os.environ.get("PYLON_NO_UPDATE_CHECK"):
                QTimer.singleShot(8000, self._auto_update_check)
            if sys.platform == "win32":     # the installer an update left in the temporary folder (#92)
                QTimer.singleShot(8000, self.remove_old_installers)


    def apply_theme(self):
        theme.set_theme(self.store.setting("theme"), self.store.setting("theme_tint"))
        theme.set_accent(self.store.setting("accent"))
        QApplication.instance().setStyleSheet(theme.stylesheet())
        widgets = self.findChildren(IconButton)
        for ov in (self.top, self.bottom):
            widgets += ov.findChildren(IconButton)
        for w in widgets:
            w.refresh()
        self.home.refresh()
        self.library.refresh_library()
        self.library.refresh_queue()
        self.bottom.update()
        self.bottom.cone.update()
        self.bottom.apply_glow()
        self.top.update()
        self.osd.update()
        if self.library.current_section() == "music":
            self.library.refresh_music()

    # ================================================================ pages / panels
    def show_home(self):
        self.osd.hide()
        self.home.refresh()
        self.stage.setCurrentIndex(PAGE_HOME)
        self._set_bars(False)

    def close_media(self):
        """Unload what is playing and go back to the home page, keeping the queue (#61)."""
        e = self.engine
        if not e.current:
            self.show_home()
            return
        if self._pip:
            self.toggle_pip()
        if self.isFullScreen():
            self.toggle_fullscreen()
        self._save_position()
        self.thumbs.cancel()
        self.borders.cancel()
        self.waves.cancel()
        self.bottom.seek.set_wave([])
        self.ab_loop = [None, None]
        self._show_ab()
        self.bottom.resume.hide()
        e.close()
        self.top.set_title("")
        self.top.set_folder("")
        self.bottom.set_playing(False)
        self.bottom.set_time(0, 0)
        self.setWindowTitle(APP_NAME)
        self.media_keys.update(status="stopped", title="", artist="", length=0, position=0)
        self.library.refresh_queue()
        self.library.refresh_library()
        self.show_home()

    def show_player(self):
        if not self.engine.current:
            return
        self.stage.setCurrentIndex(PAGE_VIDEO if self.engine.has_video() or not is_audio(self.engine.current) else PAGE_AUDIO)
        self._poke()

    # ---------------------------------------------------------------- interactive zoom (#39)
    def _picture_rect(self):
        """Where the (cropped) picture sits inside the video surface, letterboxed."""
        e = self.engine
        vw, vh = (e.izoom["w"], e.izoom["h"]) if e.izoom else e.video_size()
        sw, sh = self.video.width(), self.video.height()
        if not vw or not vh or not sw or not sh:
            return None
        w, h = fitted_size(sw, sh, vw / vh, whole=False)
        return QRectF((sw - w) / 2, (sh - h) / 2, w, h)

    def zoom_video(self, factor, pos=None):
        e = self.engine
        if not e.current or not e.video_size()[0]:
            return
        r = self._picture_rect()
        fx = fy = 0.5
        if pos is not None and r is not None:
            fx, fy = (pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height()
        z = e.zoom_at(factor, fx, fy)
        self.video.set_zoomed(z > 1.0)
        self.sidebar.zoom.select(None if z > 1.0 else e.live["zoom"])
        self.toast(f"Zoom: {round(z * 100)}%" if z > 1.0 else "Zoom: off")

    def reset_zoom(self):
        if self.engine.izoom:
            self.engine.reset_zoom()
            self.toast("Zoom: off")
        self.video.set_zoomed(False)
        self.sidebar.zoom.select(self.engine.live["zoom"])

    def _zoom_wheel(self, delta, pos):
        if delta:
            self.zoom_video(1.25 ** (delta / 120), pos)

    def _pan_video(self, d):
        r = self._picture_rect()
        if r is not None and r.width() and r.height():
            self.engine.pan_by(d.x() / r.width(), d.y() / r.height())

    def browse_folder(self, folder):
        if not folder:
            self.toggle_library(True)
            return
        self.toggle_library(True)
        self.library.open_folder(folder)

    def current_folder(self):
        cur = self.engine.current
        if cur and not is_url(cur):
            return os.path.dirname(cur)
        return None

    # ================================================================ overlays
    def _poke(self, seconds: float = 0):
        self._last_move = time.monotonic()
        if seconds:
            self._force_show_until = time.monotonic() + seconds

    def _set_bars(self, visible: bool):
        if visible == self._bars_visible:
            return
        self._bars_visible = visible
        self._overlay_fixes = 0          # each show may be moved again (#40)
        self._overlay_checks = 0         # and checked again against where the window manager put it (#81)
        if not visible:
            self.seek_preview.hide()
        for w in (self.top, self.bottom):
            if visible:
                w.show()
                w.raise_()
            else:
                w.hide()

    def _overlay_mode_changed(self):
        """The floating windows switched to bypassing the window manager (#81): rebuild them."""
        for w in (self.top, self.bottom, self.osd, self.seek_preview):
            w.follow_mode()
        self._bars_visible = None        # shown again on the next tick
        self._overlay_geo = None

    def _check_overlay_placement(self, tl: QPoint, h: int):
        """Floating bars must be where Pylon put them. Some window managers place such windows
        themselves and ignore later moves (COSMIC on Wayland, #81). Ask the X server where the bars
        really are, a couple of times after they're shown, and stop asking the window manager if it
        moved them."""
        if (not self._bars_visible or self.top.docked or overlay.bypass()
                or self._overlay_checks >= 3):
            return
        self._overlay_checks += 1
        dpr = self.devicePixelRatioF() or 1.0
        want = {self.top: tl, self.bottom: QPoint(tl.x(), tl.y() + h - BottomBar.HEIGHT)}
        for bar, p in want.items():
            real = overlay.real_position(bar)
            if real is None:
                return
            if abs(real[0] / dpr - p.x()) > 2 or abs(real[1] / dpr - p.y()) > 2:
                if self._overlay_checks >= 2 and overlay.switch_to_bypass("the window manager moved the bars"):
                    self._overlay_mode_changed()
                return

    def _place_overlays(self, drift: QPoint = QPoint()):
        left, right = self._panel_cover()        # panels floating over the video (#42)
        tl = self.stage.mapToGlobal(QPoint(left, 0)) + drift
        w, h = max(1, self.stage.width() - left - right), self.stage.height()
        self.top.folder_chip.setVisible(w >= 480 and bool(self.top.folder_chip.text()))
        self.top.btn_pip.setVisible(w >= 260)
        self.top.title.setVisible(w >= 340)
        for button in (self.bottom.btn_prev, self.bottom.btn_next, self.bottom.time):
            button.setVisible(w >= 360)
        for button in (self.bottom.btn_subs, self.bottom.btn_audio, self.bottom.btn_mute, self.bottom.cone):
            button.setVisible(w >= 620)
        self.bottom.resume.setVisible(w >= 900 and time.monotonic() < self._resume_until)
        self.bottom.speed.setVisible(w >= 760 and abs(self.engine.live["rate"] - 1.0) > 1e-3)
        for bar in (self.top, self.bottom):
            bar.layout().activate()
            bar.setMinimumWidth(0 if bar.docked else bar.layout().minimumSize().width())
        self.osd.anchor = QPoint(tl.x() + 20, tl.y() + TopBar.HEIGHT + 10)
        if self.top.docked:              # pinned: the layout places the bars (#81)
            self._overlay_geo = None
            return
        self._check_overlay_placement(tl, h)
        geo = (tl.x(), tl.y(), w, h)
        if geo == self._overlay_geo and not self._bars_moved(tl, h):
            return
        if geo != self._overlay_geo:
            self._overlay_fixes = 0
        self._overlay_geo = geo
        self.top.setGeometry(QRect(tl.x(), tl.y(), w, TopBar.HEIGHT))
        self.bottom.setGeometry(QRect(tl.x(), tl.y() + h - BottomBar.HEIGHT, w, BottomBar.HEIGHT))
        # Layout minimum sizes can make a tool window wider than the stage.
        # Clip the actual native windows as well as setting their geometry.
        self.top.setMask(QRegion(0, 0, w, TopBar.HEIGHT))
        self.bottom.setMask(QRegion(0, 0, w, BottomBar.HEIGHT))
        if self.osd.isVisible():
            self.osd.move(self.osd.anchor)

    def _bars_moved(self, tl: QPoint, h: int) -> bool:
        """True when the system moved a visible bar away from where we put it.

        macOS keeps a window out of the menu bar strip when it is shown, even in full
        screen, which left a gap above the top bar (#40). Put it back, but give up after
        a few tries so a system that insists doesn't cost a move on every tick."""
        if not self._bars_visible or self.top.docked or self._overlay_fixes >= 5:
            return False
        moved = (self.top.pos() != tl or
                 self.bottom.pos() != QPoint(tl.x(), tl.y() + h - BottomBar.HEIGHT))
        if moved:
            self._overlay_fixes += 1
        return moved

    def _pinned(self) -> bool:
        """Controls stay put (and opaque) in a normal window when the user asked for it."""
        return (bool(self.store.setting("pin_controls")) and not self.isFullScreen() and not self._pip
                and self.stage.currentIndex() != PAGE_HOME)

    def _apply_pin(self):
        pinned = self._pinned()
        if pinned != self._pin_state:
            self._pin_state = pinned
            # Pinned bars are laid out above and below the video as ordinary parts of the window, so the
            # video sits between them (#68) and no window manager can put them anywhere else (#81).
            # Shrinking the video emits VideoSurface.resized, which redraws a Super Resolution picture
            # at the new size (#42).
            if pinned:
                self.top.dock(self.middle)
                self.bottom.dock(self.middle)
                self.middle_lay.insertWidget(0, self.top)
                self.middle_lay.addWidget(self.bottom)
            else:
                for bar in (self.top, self.bottom):
                    self.middle_lay.removeWidget(bar)
                    bar.undock()
            for bar in (self.top, self.bottom):
                bar.solid = pinned
                bar.update()
            self._bars_visible = None        # shown or hidden again by this tick
            self._overlay_geo = None

    def _ui_tick(self):
        page = self.stage.currentIndex()
        self._apply_pin()
        self._check_ab()                 # Repeat a part keeps going while minimized or hidden (#73)
        self._second_tick()              # the second subtitles' line (window_extras.py)
        if page == PAGE_HOME or self.isMinimized() or not self.isVisible():
            self.video.unsetCursor()
            self._set_bars(False)
            if self.osd.isVisible() and (self.isMinimized() or not self.isVisible()):
                self.osd.hide()
            return
        now = time.monotonic()
        drift = self.video.x11_drift()
        if drift.manhattanLength() > 2:     # the window is being dragged and Qt hasn't been told (#59)
            self._moving_until = now + WINDOW_MOVE_HIDE_S
            self._overlay_geo = None
        else:
            drift = QPoint()
        self._place_overlays(drift)
        pos = QCursor.pos()
        if pos != self._last_mouse:
            self._last_mouse = pos
            self._last_move = now
        stage_rect = QRect(self.stage.mapToGlobal(QPoint(0, 0)), self.stage.size())
        inside = stage_rect.contains(pos)
        active = QApplication.activeWindow() is self or QApplication.activePopupWidget() is not None \
            or self.top.isActiveWindow() or self.bottom.isActiveWindow()
        delay = int(self.store.setting("hide_delay_ms")) / 1000
        near_bar = inside and (pos.y() - stage_rect.top() < TopBar.HEIGHT + 24
                               or stage_rect.bottom() - pos.y() < BottomBar.HEIGHT + 24)
        show = False
        if not self.hide_ui:
            if self._pinned():
                show = True
            elif QApplication.activePopupWidget() is not None:
                show = True
            elif now < self._force_show_until:
                show = True
            elif page == PAGE_AUDIO:
                show = True
            elif inside and active and (now - self._last_move < delay or near_bar):
                show = True
        if show and not self._pinned() and now < self._moving_until:
            show = False                 # the window is being dragged (#59)
        if show and not self._pinned() and overlay.bypass() and not self._app_active():
            show = False                 # bars that bypass the window manager would float over other apps (#81)
        self._set_bars(show)
        if overlay.bypass() and not self._app_active():
            self.osd.hide()
            self.seek_preview.hide()
        self._update_video_cursor(page, inside, show)

    def _app_active(self) -> bool:
        return QGuiApplication.applicationState() == Qt.ApplicationActive

    def _update_video_cursor(self, page, inside, show):
        # hide the pointer over the video in fullscreen when bars are gone
        if (self.isFullScreen() and page == PAGE_VIDEO and inside and not show
                and QApplication.activeWindow() is self
                and QApplication.activeModalWidget() is None
                and QApplication.activePopupWidget() is None):
            self.video.setCursor(Qt.BlankCursor)
        else:
            self.video.unsetCursor()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._overlay_geo = None
        if not self.isVisible():
            return
        # The bars are separate windows that the 50 ms tick puts back over the video, so while the
        # window is dragged they trail behind it, more so when VLC keeps Pylon busy reading from a
        # network share (#59). Pinned bars are moved straight away; floating bars hide until the
        # window stops moving.
        if self._pinned():
            self._place_overlays()
        elif not self.windowState() & (Qt.WindowFullScreen | Qt.WindowMaximized | Qt.WindowMinimized):
            self._moving_until = time.monotonic() + WINDOW_MOVE_HIDE_S
            self._set_bars(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._overlay_geo = None
        self._place_floating_panels()

    def changeEvent(self, e):
        super().changeEvent(e)
        self._overlay_geo = None
        if e.type() == e.Type.WindowStateChange:
            self.top.set_fullscreen(self.isFullScreen())
            self._sync_panel_mode()

    def toast(self, text: str, key: str = ""):
        if self.stage.currentIndex() == PAGE_HOME or self.isMinimized():
            return
        self._place_overlays()
        self.osd.show_message(text, key)

    # ================================================================ shortcuts / actions
    def install_shortcuts(self):
        self.top.label_keys(self.store)
        self.bottom.label_keys(self.store)
        for sc in self._shortcuts:
            sc.setEnabled(False)
            sc.deleteLater()
        self._shortcuts = []
        taken = {self.store.shortcut(a) for a in DEFAULT_SHORTCUTS}
        for action in DEFAULT_SHORTCUTS:
            seq = self.store.shortcut(action)
            if not seq:
                continue
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WindowShortcut)
            sc.setAutoRepeat(action in ("seek_fwd", "seek_back", "vol_up", "vol_down", "frame_next", "frame_prev",
                                        "sub_delay_plus", "sub_delay_minus", "audio_delay_plus",
                                        "audio_delay_minus", "speed_up", "speed_down"))
            sc.activated.connect(lambda a=action: self.do(a))
            self._shortcuts.append(sc)
            alias = SHORTCUT_ALIASES.get(seq)
            if alias and alias not in taken:   # the keypad Enter key too; Ctrl and + zooms in like Ctrl and = (#39)
                sc2 = QShortcut(QKeySequence(alias), self)
                sc2.setContext(Qt.WindowShortcut)
                sc2.setAutoRepeat(False)
                sc2.activated.connect(lambda a=action: self.do(a))
                self._shortcuts.append(sc2)
        # the keyboard's media keys, while Pylon is in front (the system's controls cover the rest)
        for key, cmd in MEDIA_KEYS.items():
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WindowShortcut)
            sc.setAutoRepeat(False)
            sc.activated.connect(lambda c=cmd: self.media_keys.from_key(c))
            self._shortcuts.append(sc)

    # ---------------------------------------------------------------- A–B repeat
    def ab_step(self) -> str | None:
        """L: the first press marks the start, the second the end, the third switches the loop off."""
        a, b = self.ab_loop
        if not self.engine.current:
            return None
        if a is None:
            return self.set_ab_point("a")
        if b is None:
            return self.set_ab_point("b")
        return self.clear_ab()

    def set_ab_point(self, which: str, ms: int | None = None) -> str:
        e = self.engine
        t = e.time() if ms is None else int(ms)
        a, b = self.ab_loop
        if which == "a":
            a = t
            if b is not None and b <= a + 300:
                b = None
        else:
            if a is None:
                a = 0
            if t <= a + 300:
                return "The end of the part has to come after its start"
            b = t
        self.ab_loop = [a, b]
        self._show_ab()
        if b is None:
            key = self.store.shortcut("ab_loop")
            return f"Repeat from {fmt_time(a)}" + (f". Press {key} at the end of the part" if key else "")
        return f"Repeating {fmt_time(a)} – {fmt_time(b)}"

    def clear_ab(self) -> str:
        self.ab_loop = [None, None]
        self._show_ab()
        return "Repeat off"

    def _show_ab(self):
        self.bottom.seek.set_ab(*self.ab_loop)
        self.sidebar.show_ab(*self.ab_loop)

    def _check_ab(self):
        a, b = self.ab_loop
        e = self.engine
        if b is None or not e.is_playing() or time.monotonic() - self._ab_jumped < 0.6:
            return
        if e.time() >= b:
            self._ab_jumped = time.monotonic()
            e.seek(a)

    # ---------------------------------------------------------------- waveform
    def _wants_wave(self, cur) -> bool:
        mode = self.store.setting("seek_waveform")
        return mode != "off" and (mode == "all" or is_audio(cur))

    def _wants_trim(self, cur) -> bool:
        return bool(self.store.setting("trim_silence")) and is_audio(cur)

    def start_waveform(self):
        """Read the file's sound in the background, for the waveform in the seek bar, for where a song's
        silence ends and starts (#86), and for how loud it is when, for night mode."""
        e = self.engine
        cur = e.current
        if not cur or is_url(cur) or is_disc(cur) or not (self._wants_wave(cur) or self._wants_trim(cur)
                                                          or self.store.setting("night_mode")):
            self.waves.cancel()
            self.bottom.seek.set_wave([])
            return
        self.waves.start(cur)

    def _wave_ready(self, path, peaks):
        if path == self.engine.current:
            self.bottom.seek.set_wave(peaks if self._wants_wave(path) else [])

    # ---------------------------------------------------------------- trim silence (#86)
    # ---------------------------------------------------------------- type a time to jump to
    def show_jump_box(self):
        e = self.engine
        if not e.current or not e.is_seekable():
            return
        if self._jump_box is None:
            self._jump_box = JumpBox(self)
            self._jump_box.jump.connect(self.jump_to_text)
        self._set_bars(True)
        self._poke(6)
        self._jump_box.open_at(self.bottom.time, fmt_time(e.time()))

    def jump_to_text(self, text: str):
        e = self.engine
        ms = parse_jump(text, e.time(), e.length())
        if ms is None:
            if text.strip():
                self.toast("Type a time like 1:02:10, 130, +30 or 50%")
            return
        e.seek(ms)
        self.bottom.set_time(ms, e.length())
        self.toast(f"Jumped to {fmt_time(ms)}")

    def set_night_mode(self, on: bool) -> str:
        """Night mode on or off (#89); the Audio tab's switch and Shift+N come here."""
        self.engine.set_night_mode(on)
        if on:
            self.start_waveform()                 # night mode follows the file's loudness
            if self.waves.path == self.engine.current and self.waves.level:
                self.engine.set_loudness(self.waves.path, self.waves.level)
        box = self.sidebar.night_mode
        if box.isChecked() != bool(on):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        return "Night mode on: loud and quiet parts evened out" if on else "Night mode off"

    def set_audio_only(self, on: bool) -> str:
        """Audio only on or off (#95): the sound without the picture, kept for every file until turned off.
        The Audio tab's switch, the menu and its shortcut come here."""
        self.engine.set_audio_only(on)
        box = self.sidebar.audio_only
        if box.isChecked() != bool(on):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        e = self.engine
        if on and e.current and self.stage.currentIndex() == PAGE_VIDEO:
            self.now_playing.load(e.current, e.meta())
            self.stage.setCurrentIndex(PAGE_AUDIO)
        return "Audio only: the picture is off until you turn it back on" if on else "Audio only off"

    # ---------------------------------------------------------------- hold for 2x speed
    HOLD_RATE = 2.0

    def hold_fast(self, on: bool, key: bool = False):
        """Play at 2x while a key or the mouse button is held on the video, then go back to the speed
        you had. key: started by the hold_fast shortcut, which ends when that key is let go."""
        e = self.engine
        if on:
            if self._hold_rate is not None or not e.current or not e.is_playing():
                return
            self._hold_rate = e.live["rate"]
            self._hold_key = self._shortcut_key("hold_fast") if key else None
            e.set_rate(self.HOLD_RATE)
            self.bottom.set_speed(self.HOLD_RATE)
            self.toast("2× speed while held")
        elif self._hold_rate is not None:
            rate, self._hold_rate, self._hold_key = self._hold_rate, None, None
            e.set_rate(rate)
            self.bottom.set_speed(rate)

    def _shortcut_key(self, action):
        """The main key (without Shift, Ctrl…) of an action's shortcut, or None."""
        seq = QKeySequence(self.store.shortcut(action) or "")
        return seq[0].key() if seq.count() else None

    def set_trim_silence(self, on: bool):
        self.store.set_setting("trim_silence", bool(on))
        cur = self.engine.current
        if on and cur and is_audio(cur):
            self.start_waveform()
            if self.waves.path == cur and self.waves.bounds:
                self._silence_ready(cur, *self.waves.bounds)
        elif not on:
            self._trim = None
        self.toast("Skipping silence at the start and end of songs" if on else "Songs play from start to end")

    def _silence_ready(self, path, start, end, total):
        if path != self.engine.current or not self._wants_trim(path):
            return
        # only worth it for a real gap: a short breath before the music or after it stays
        self._trim = (start if start >= 300 else 0, end if total - end >= 600 else None)
        if end - start < 1000:
            self._trim = None
        self._trim_start()

    def _trim_start(self):
        """Jump past the silence before the music, once, if playback is still in it."""
        e = self.engine
        if not self._trim or self._trim_started or not self._trim[0] or e.state() != "playing":
            return
        self._trim_started = True
        if e.time() < self._trim[0] - 100:
            e.seek(self._trim[0])

    def _trim_tick(self):
        """At the start of the silence after the music, end the song as if it had reached its end."""
        e = self.engine
        if not self._trim or self._trim_ended or self._trim[1] is None or not e.is_playing():
            return
        if self.ab_loop[1] is not None:
            return                          # a repeated part decides where playback goes
        if e.time() >= self._trim[1]:
            self._trim_ended = True
            e.finish()

    # ---------------------------------------------------------------- discs
    def _disc_tick(self):
        """Note when a disc enters or leaves its menu, and say how to use it."""
        menu = self.engine.in_menu()
        if menu != self._in_menu:
            self._in_menu = menu
            if menu:
                self.toast("Disc menu: choose with the arrow keys, Enter to play")
            self.sidebar.refresh_disc()

    def go_disc_menu(self):
        if self.engine.disc_menu():
            self.toast("Disc menu")

    def play_title(self, idx):
        self.engine.set_title(idx)
        self.sidebar.refresh_disc()

    # ---------------------------------------------------------------- casting
    def _renderers_changed(self):
        if self._cast_menu is not None:
            self._fill_cast_menu(self._cast_menu)

    def cast_to(self, renderer):
        e = self.engine
        e.cast_to(renderer)
        self.top.set_casting(renderer["name"] if renderer else "")
        self.toast(f"Casting to {renderer['name']}" if renderer else "Playing on this computer")

    def set_rate(self, r: float, from_ui=False, osd=True):
        r = max(0.25, min(4.0, float(r)))
        self.engine.set_rate(r)
        self.bottom.set_speed(r)
        if not from_ui:
            self.sidebar.set_speed_ui(r)
        else:
            self.sidebar.speed_chips.select(int(round(r * 100)))
        if osd and not from_ui:
            self.toast(f"Speed {r:g}x")

    def _cone_volume(self, v):
        self.engine.set_volume(v)
        self.engine.set_muted(False)
        self.bottom.set_volume(v, False)

    def set_queue_mode(self, mode, announce=True):
        """What happens when an item ends (#48): stop, shuffle, play in order, or loop it."""
        if mode not in QUEUE_MODES:
            return
        was = self.queue_mode
        self.queue_mode = mode
        # Only In order puts the queue back in order. Stop and Loop leave a shuffled queue as it is
        # (#84), and Shuffle after them carries on with that order instead of mixing it again.
        if mode == "shuffle" and was != "shuffle" and not self.library.shuffled:
            self.library.shuffle_on()
        elif mode == "next":
            self.library.shuffle_off()
        self.library.show_queue_mode(mode)
        self.sidebar.queue_mode.select(mode)
        if announce:
            self.toast(QUEUE_MODES[mode][1])

    def cycle_queue_mode(self):
        order = list(QUEUE_MODES)
        self.set_queue_mode(order[(order.index(self.queue_mode) + 1) % len(order)])

    # ================================================================ fullscreen / PiP
    def toggle_fullscreen(self):
        if self._pip:
            self.toggle_pip()
        if self.isFullScreen():
            if self._was_max:
                self.showMaximized()
            else:
                self.showNormal()
            self._leave_fullscreen_screen()
        else:
            self._was_max = self.isMaximized()
            self._show_fullscreen()            # on the screen Preferences name, if any
        self.top.set_fullscreen(self.isFullScreen())
        self._overlay_geo = None

    def minimize_window(self):
        """Minimize, from full screen too (#93): coming back from the taskbar returns to full screen."""
        if self.isMinimized():
            return
        self.hold_fast(False)
        for w in (self.top, self.bottom, self.osd):
            if not getattr(w, "docked", False):
                w.hide()
        self.setWindowState(self.windowState() | Qt.WindowMinimized)

    def toggle_pip(self):
        if self._pip is None:
            # from full screen, come back to the window as it was before full screen: maximized or not (L2)
            was_max = self._was_max if self.isFullScreen() else self.isMaximized()
            if self.isFullScreen():
                self.showNormal()
            self._pip = {"geo": self.saveGeometry(), "lib": self.lib_slot.is_open,
                         "side": self.side_slot.is_open, "max": was_max,
                         "flags": self.windowFlags()}
            self.lib_slot.set_open(False, False)
            self.side_slot.set_open(False, False)
            if self.isMaximized():
                self.showNormal()
            scr = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            w = int(self.store.setting("pip_width") or 480)      # the mini player's size (1.9.1)
            h = w * 9 // 16
            self._set_frameless(True)          # borderless: drag to move, edges to resize (#42)
            self.setMinimumSize(320, 180)
            self.resize(w, h)
            self.move(scr.right() - w - 24, scr.bottom() - h - 56)
            self._topmost(True)
            self.video.pip = True
            self.top.btn_pip.setChecked(True)
            self.toast("Picture in picture   Esc to return")
        else:
            st = self._pip
            self._pip = None
            self.video.pip = False
            self.video.unsetCursor()
            self._set_frameless(False)
            self.setMinimumSize(640, 400)
            self._topmost(self._on_top_now)
            self._restore_frame(st["flags"])
            self.restoreGeometry(st["geo"])
            if st["max"]:
                self.showMaximized()
            self.lib_slot.set_open(st["lib"], False)
            self.side_slot.set_open(st["side"], False)
            self.top.btn_pip.setChecked(False)
        self._overlay_geo = None

    def _restore_frame(self, flags):
        """Give the window back exactly the frame it had before picture in picture, close button
        included (#71). On Windows the X could stay greyed out after the borderless window got its
        frame back, so Pylon also turns it on again directly, and once more after the window settles."""
        flags = Qt.WindowFlags(flags) & ~(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        flags |= Qt.WindowCloseButtonHint
        handle = self.windowHandle()
        if self.windowFlags() != flags or (handle is not None and handle.flags() != flags):
            self.overrideWindowFlags(flags)   # no rebuild: VLC keeps the window it draws into
            if handle is not None:
                handle.setFlags(flags)
        if sys.platform == "win32":
            win_enable_close(int(self.winId()))
            QTimer.singleShot(250, lambda: self._pip is None and win_enable_close(int(self.winId())))

    def _vsr_on(self) -> bool:
        """Super Resolution is switched on (Windows only)."""
        return sys.platform == "win32" and bool(self.store.setting("rtx_upscale"))

    def _vsr_active(self) -> bool:
        """Super Resolution is on and upscaling a video that's showing now."""
        e = self.engine
        return (self._vsr_on() and e.ok and not e.vsr_paused and bool(e.current)
                and self.stage.currentIndex() == PAGE_VIDEO and e.has_video())

    def _picture_fills_screen(self):
        """True if the picture, fitted to the video page, covers it to the pixel; None if not known yet."""
        e, v = self.engine, self.video
        sw, sh = v.width(), v.height()
        if sw <= 0 or sh <= 0 or not e.ok:
            return None
        if e.live["zoom"]:
            return False                 # a fixed zoom such as 1x: VLC sizes the picture itself
        shape = e.picture_shape()
        if shape is None:
            return None
        w, h = fitted_size(sw, sh, float(shape["aspect"]))
        return abs(w - sw) <= 2 and abs(h - sh) <= 2

    def _picture_as_made(self) -> bool:
        """The picture is shown the way the file has it: no aspect ratio, crop, zoom, rotation or flip.
        VLC then adds any black bars itself, exactly as VLC on its own does with a film that isn't the
        shape of the screen, and Super Resolution keeps working there (#42)."""
        e = self.engine
        L = e.live
        return not (L["aspect"] or L["crop"] or L["zoom"] or e.izoom or e.transform)

    def _picture_upscaled(self):
        """True if VLC would draw the picture bigger than the video has pixels, which is when it hands
        the picture to Super Resolution (VLC's own test: a source side shorter than the place it's drawn
        in); None if not known yet."""
        e, v = self.engine, self.video
        if e.izoom:
            return True
        if e.live["zoom"]:
            return e.live["zoom"] > 1
        shape = e.picture_shape()
        sw, sh = v.width(), v.height()
        if shape is None or sw <= 0 or sh <= 0:
            return None
        (vw, vh), (left, top, right, bottom) = shape["src"], shape["crop"]
        cw, ch = vw - left - right, vh - top - bottom
        if e._turned():
            cw, ch = ch, cw
        dpr = v.devicePixelRatioF() or 1.0
        w, h = fitted_size(round(sw * dpr), round(sh * dpr), float(shape["aspect"]))
        return cw < w or ch < h

    def _vsr_policy(self):
        """When RTX Super Resolution can show a picture (#42, #82). It works like VLC on its own: in full
        screen, with VLC's video covering the whole screen and the picture either filling it or shown as
        the file has it (VLC adds the bars itself). It goes black in full screen when Pylon changes the
        picture's shape and leaves bars (an aspect ratio, crop, fixed zoom or turn), and in a window
        whenever it really upscales (#82). There Super Resolution is set aside, so the picture shows with
        normal scaling, and it comes back in full screen once it can work there. In a window it upscales
        nothing while the picture is smaller than the video, so it's left as it is then: each change
        restarts VLC (it reads the setting only when it starts)."""
        e = self.engine
        if not self._vsr_on() or not e.ok or not e.current or self.stage.currentIndex() != PAGE_VIDEO \
                or not e.has_video() or self._pip:
            return
        full = self.isFullScreen()
        if full:
            fills = self._picture_fills_screen()
            if fills is None:
                return
            ok = fills or self._picture_as_made()
        else:
            up = self._picture_upscaled()
            if up is None or (not up and e.vsr_paused):
                return                   # bringing it back would restart VLC to upscale nothing
            ok = not up
        if not e.set_vsr_paused(not ok):
            return
        if full and not ok:
            self._vsr_told = True
            self.toast("Super Resolution paused: it only works when the picture fills the screen")
        elif ok and self._vsr_told:
            self._vsr_told = False
            self.toast("Super Resolution is back")

    def _fit_video(self):
        """With Super Resolution on, size VLC's video area to the picture, centred, with Pylon's own black
        bars around it (#42). The engine then picks an aspect ratio that fills the area to the pixel, so a
        picture that fills the screen covers it with no stray one-pixel bar. In full screen, a picture
        shown as the file has it that leaves bars gets VLC's area as the whole screen instead, and VLC adds
        the bars itself, the way VLC on its own does. Without Super Resolution, VLC's area fills the page."""
        if self.video is None:
            return
        v, e = self.video, self.engine
        shape = e.picture_shape() if self._vsr_active() else None
        sw, sh = v.width(), v.height()
        if shape is not None and self.isFullScreen() and self._picture_fills_screen() is False:
            shape = None
        if shape is None or sw <= 0 or sh <= 0:
            v.fit_canvas(None)
            e.set_fit(None)
            return
        w, h = fitted_size(sw, sh, float(shape["aspect"]))
        v.fit_canvas(QRect((sw - w) // 2, (sh - h) // 2, w, h))
        e.set_fit(v.canvas.device_size())

    def _wake_picture(self):
        """Make VLC lay out its picture again without anything visible changing (#82). Some Windows drivers
        show subtitles over a black picture for hardware-decoded 10-bit HEVC until VLC's video area changes
        size, which is why opening a panel brought the picture back. Shrink the area by two pixels and put it
        straight back. With Super Resolution on, the area must never letterbox, so redraw that way instead."""
        e, v = self.engine, self.video
        if not e.ok or not e.current or self.stage.currentIndex() != PAGE_VIDEO or self.isMinimized():
            return
        if self._vsr_active():
            e.refresh_upscaler()
            return
        g = v.canvas.geometry()
        if g.width() < 8 or g.height() < 8:
            return
        v.canvas.setGeometry(g.adjusted(0, 0, 0, -2))
        QTimer.singleShot(150, lambda: v.fit_canvas(v.fit_rect))   # VLC checks its area each frame

    def _vsr_resized(self):
        if self._vsr_active():
            self._vsr_timer.start()
            if self.isFullScreen():
                for t in self._vsr_late:
                    t.start()

    def _vsr_refresh(self):
        if self._vsr_active() and not self.isMinimized():
            self.engine.refresh_upscaler()

    def _set_flag(self, flag, on: bool):
        """Change a window flag. On Linux, QWidget.setWindowFlag() rebuilds the X11 window when the
        stay-on-top flag changes, and VLC loses the video window it draws into, so the picture stays
        black until Pylon restarts (#60). The window itself can take the new flags without that."""
        handle = self.windowHandle()
        if sys.platform in ("win32", "darwin") or handle is None:
            self.setWindowFlag(flag, on)
            self.show()
            self.engine.set_window(int(self.video.canvas.winId()))
            return
        flags = (self.windowFlags() | flag) if on else (self.windowFlags() & ~flag)
        self.overrideWindowFlags(flags)       # keep Qt's record in step without rebuilding the window
        handle.setFlags(flags)

    def _set_frameless(self, on: bool):
        if bool(self.windowFlags() & Qt.FramelessWindowHint) == on:
            return
        self._set_flag(Qt.FramelessWindowHint, on)

    def pip_edges(self, gpos: QPoint):
        """Which window edges are under the pointer in borderless picture in picture."""
        if not self._pip:
            return Qt.Edges()
        r, m = self.frameGeometry(), 8
        edges = Qt.Edges()
        if gpos.x() - r.left() < m:
            edges |= Qt.LeftEdge
        elif r.right() - gpos.x() < m:
            edges |= Qt.RightEdge
        if gpos.y() - r.top() < m:
            edges |= Qt.TopEdge
        elif r.bottom() - gpos.y() < m:
            edges |= Qt.BottomEdge
        return edges

    @staticmethod
    def edge_cursor(edges):
        if edges in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            return Qt.SizeFDiagCursor
        if edges in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
            return Qt.SizeBDiagCursor
        if edges & (Qt.LeftEdge | Qt.RightEdge):
            return Qt.SizeHorCursor
        if edges & (Qt.TopEdge | Qt.BottomEdge):
            return Qt.SizeVerCursor
        return None

    def pip_grab(self, gpos: QPoint, move: bool = True) -> bool:
        """Start resizing from an edge, or moving the window. Returns True if started."""
        handle = self.windowHandle()
        if not self._pip or handle is None:
            return False
        edges = self.pip_edges(gpos)
        if edges:
            return bool(handle.startSystemResize(edges))
        return bool(move and handle.startSystemMove())

    def eventFilter(self, obj, e):
        if self._hold_key is not None and e.type() == QEvent.KeyRelease and not e.isAutoRepeat() \
                and e.key() == self._hold_key:
            self.hold_fast(False)           # the held key was let go
        elif self._hold_rate is not None and e.type() == QEvent.ApplicationDeactivate:
            self.hold_fast(False)           # switched away while holding: no key release will come
        # In borderless picture in picture the bars' empty areas move the window,
        # and their outer edges resize it.
        if self._pip and obj in (self.top, self.bottom):
            t = e.type()
            if t == QEvent.MouseButtonPress and e.button() == Qt.LeftButton:
                if self.pip_grab(e.globalPosition().toPoint()):
                    return True
            elif t == QEvent.MouseMove and not e.buttons():
                cur = self.edge_cursor(self.pip_edges(e.globalPosition().toPoint()))
                if cur is not None:
                    obj.setCursor(cur)
                else:
                    obj.unsetCursor()
        return super().eventFilter(obj, e)

    def _topmost(self, on: bool):
        """Keep picture in picture above other apps (#66). On Windows Pylon used to set this only through
        the Windows API, so Qt still thought the window was an ordinary one, and the API call could quietly
        fail. Now Qt is told too, without rebuilding the window (VLC keeps the window it draws into), and
        the API call has proper argument types and is checked."""
        if sys.platform == "win32":
            handle = self.windowHandle()
            if handle is not None:
                flags = (self.windowFlags() | Qt.WindowStaysOnTopHint) if on else \
                    (self.windowFlags() & ~Qt.WindowStaysOnTopHint)
                self.overrideWindowFlags(flags)
                handle.setFlags(flags)
            if win_set_topmost(int(self.winId()), on) or handle is not None:
                return
        if bool(self.windowFlags() & Qt.WindowStaysOnTopHint) != on:
            self._set_flag(Qt.WindowStaysOnTopHint, on)

    def _pip_app_state(self, state):
        """Switching to another app must not push picture in picture behind it (#66): say so again.
        It also ends a drag on the seek bar, which Windows never tells us ended (#72)."""
        if state != Qt.ApplicationActive:
            self.bottom.seek.end_drag()
        if self._pip and state != Qt.ApplicationActive and sys.platform == "win32":
            win_set_topmost(int(self.winId()), True)

    # ================================================================ closing
    def shutdown(self):
        """Save where you are and stop VLC, once: on closing the window, or when the app quits without
        closing it (log-off). VLC's threads stop before Qt tears down the window VLC draws into."""
        if self._shut_down:
            return
        self._shut_down = True
        self.media_keys.stop()
        self.read_aloud.close()
        self._extras_shutdown()
        # let the background readers' VLC instances go before VLC and Qt shut down
        self.thumbs.cancel(wait=True)
        self.borders.cancel(wait=True)
        self.waves.cancel(wait=True)
        self.library.music.stop(wait=True)
        self._save_position()
        self.store.data["queue"] = [{k: v for k, v in q.items() if k in ("path", "title")} for q in self.queue][:500]
        self.engine.shutdown()
        self.store.save_now()

    def closeEvent(self, e):
        self.shutdown()
        for w in (self.top, self.bottom, self.osd, self.second_sub):
            w.close()
        self.video.unsetCursor()
        super().closeEvent(e)
