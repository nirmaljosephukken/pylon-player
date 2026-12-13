"""Right-hand settings sidebar with five tabs: Subtitles, Audio, Video,
Playback, Bookmarks. Everything you tweak while watching lives here instead
of in a dialog that covers the video. A preset row at the top saves the
current tweaks for a show and re-applies them on every episode."""
import os

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFontComboBox, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                               QSlider, QTabWidget, QVBoxLayout, QWidget)

from . import theme
from .colour_dialog import choose_colour
from .engine import (CUSTOM_EQ, DEFAULT_SUB_STYLE, EQ_RANGE, NAV_ACTIVATE, NAV_DOWN, NAV_LEFT, NAV_RIGHT, NAV_UP,
                     VISUALIZERS)
from .icons import icon
from .sidebar_extras import SidebarExtrasMixin
from .speech import RATE_STEPS
from .util import (SPEED_PRESETS, subtitle_query, find_subtitle_candidates, fmt_delay, fmt_time, is_url,
                   match_subtitle, parse_subtitles)
from .store import AUTO_CROP, FILL_CROP, QUEUE_MODES, join_crop, ratio_label, split_crop
from .widgets import ChipGroup, IconButton, SubtitleTimeline, muted, section, subtitle_search_menu

# The picture sliders at their middle: no change to the picture (brightness etc. in percent, hue in degrees)
NEUTRAL_PICTURE = {"brightness": 100, "contrast": 100, "saturation": 100, "gamma": 100, "hue": 0}


def scroll_page():
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    inner = QWidget()
    lay = QVBoxLayout(inner)
    lay.setContentsMargins(18, 12, 18, 18)
    lay.setSpacing(8)
    sc.setWidget(inner)
    return sc, lay


class KeySlider(QSlider):
    """A slider that the arrow keys move one step at a time once it has been clicked (#79).
    Left and Right normally jump the video, so they only go to the slider while it has the focus;
    clicking the video, pressing Esc or closing the panel gives them back (see MainWindow.do)."""

    STEP_KEYS = (Qt.Key_Left, Qt.Key_Right)

    def __init__(self, orientation=Qt.Horizontal):
        super().__init__(orientation)
        self.setFocusPolicy(Qt.ClickFocus)

    def _own(self, e) -> bool:
        return e.key() in self.STEP_KEYS and not (e.modifiers() & ~Qt.KeypadModifier)

    def event(self, e):
        # Window shortcuts (seek on Left/Right) win unless the focused widget claims the key first.
        if e.type() == QEvent.ShortcutOverride and self._own(e):
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if self._own(e):
            # Left always goes down and Right up, for vertical sliders too
            self.triggerAction(QSlider.SliderSingleStepAdd if e.key() == Qt.Key_Right
                               else QSlider.SliderSingleStepSub)
            e.accept()
            return
        super().keyPressEvent(e)


class ValueSlider(QWidget):
    """Slider with a live value label and optional -/+ nudge buttons."""
    changed = Signal(int)

    def __init__(self, lo, hi, step, value, fmt=str, nudge: int | None = None, reset: int | None = None):
        super().__init__()
        self.fmt = fmt
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.slider = KeySlider(Qt.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step * 5)
        self.slider.setValue(value)
        self.label = QLabel(fmt(value))
        self.label.setObjectName("Value")
        self.label.setMinimumWidth(56)
        self.label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.step = step
        if nudge:
            b1 = IconButton("minus", f"-{nudge}", size=14, box=24)
            b1.clicked.connect(lambda: self.set_value(self.slider.value() - nudge, emit=True))
            lay.addWidget(b1)
        lay.addWidget(self.slider, 1)
        if nudge:
            b2 = IconButton("plus", f"+{nudge}", size=14, box=24)
            b2.clicked.connect(lambda: self.set_value(self.slider.value() + nudge, emit=True))
            lay.addWidget(b2)
        lay.addWidget(self.label)
        if reset is not None:
            br = IconButton("rotate", "Reset", size=14, box=24)
            br.clicked.connect(lambda: self.set_value(reset, emit=True))
            lay.addWidget(br)
        self.slider.valueChanged.connect(self._on)

    def _on(self, v):
        if self.step > 1:
            snapped = round(v / self.step) * self.step
            if snapped != v:
                self.slider.setValue(snapped)
                return
        self.label.setText(self.fmt(v))
        self.changed.emit(v)

    def set_value(self, v, emit=False):
        v = max(self.slider.minimum(), min(self.slider.maximum(), int(v)))
        if not emit:
            self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)
        self.label.setText(self.fmt(v))

    def value(self):
        return self.slider.value()


EQ_TIPS = {   # one line per VLC preset, from the shape of its curve (#38)
    "Flat": "every band level, just a little louder.",
    "Classical": "natural lows and mids, softer highs.",
    "Club": "warm, full mids without extra bass.",
    "Dance": "big bass with the upper mids pulled back.",
    "Full bass": "heavy low end, much softer highs.",
    "Full bass and treble": "boosted lows and highs, dipped mids.",
    "Full treble": "bright and crisp, with the bass cut.",
    "Headphones": "extra punch and sparkle for headphones.",
    "Large Hall": "strong bass and low mids, like a big room.",
    "Live": "forward mids for a concert feel.",
    "Party": "only the deepest bass and the top end boosted.",
    "Pop": "vocals forward, slightly softer highs.",
    "Reggae": "a lift around 1 to 2 kHz, lower mids dipped.",
    "Rock": "punchy bass and bright highs, scooped mids.",
    "Ska": "bright highs, light bass.",
    "Soft": "gentle bass and airy highs.",
    "Soft rock": "warm lows, softened upper mids.",
    "Techno": "deep bass and bright highs, dipped mids.",
}


def _freq_label(hz: float) -> str:
    return f"{hz / 1000:g}k" if hz >= 1000 else f"{hz:g}".split(".")[0]


class EqualizerPanel(QWidget):
    """Preamp plus VLC's 10 equalizer bands, in half-dB steps (#38)."""
    changed = Signal(dict)

    def __init__(self, freqs: list[float]):
        super().__init__()
        self.freqs = freqs or [31.25, 62.5, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
        steps = int(EQ_RANGE * 2)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(muted("Preamp"))
        head.addStretch(1)
        reset = QPushButton("Flat")
        reset.setToolTip("Set every band and the preamp back to 0 dB")
        reset.setCursor(Qt.PointingHandCursor)
        reset.clicked.connect(lambda: (self.set_curve({"preamp": 0.0, "bands": [0.0] * 10}), self._emit()))
        head.addWidget(reset)
        lay.addLayout(head)
        self.preamp = ValueSlider(-steps, steps, 1, 0, lambda v: f"{v / 2:+g} dB")
        self.preamp.changed.connect(lambda _v: self._emit())
        self.preamp.slider.setToolTip("Preamp. Double-click to reset to 0 dB")
        self.preamp.slider.installEventFilter(self)
        lay.addWidget(self.preamp)
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(2)
        self.bands = []
        self.values = []
        for i, hz in enumerate(self.freqs[:10]):
            val = QLabel("0")
            val.setAlignment(Qt.AlignCenter)
            val.setStyleSheet(f"color: {theme.MUTED}; font-size: 10px;")
            sl = KeySlider(Qt.Vertical)
            sl.setRange(-steps, steps)
            sl.setPageStep(4)
            sl.setFixedHeight(120)
            sl.setToolTip(f"{_freq_label(hz)}Hz. Double-click to reset to 0 dB")
            sl.installEventFilter(self)
            sl.valueChanged.connect(lambda v, lab=val: (lab.setText(f"{v / 2:+g}" if v else "0"), self._emit()))
            name = QLabel(_freq_label(hz))
            name.setAlignment(Qt.AlignCenter)
            name.setStyleSheet(f"color: {theme.FAINT}; font-size: 10px;")
            grid.addWidget(val, 0, i)
            grid.addWidget(sl, 1, i, Qt.AlignHCenter)
            grid.addWidget(name, 2, i)
            self.bands.append(sl)
            self.values.append(val)
        lay.addLayout(grid)
        lay.addWidget(muted("Drag a band up or down, from -20 to +20 dB. Double-click a slider "
                            "to reset it. Saved presets for a show remember this curve too."))
        self._quiet = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)       # apply while dragging, without flooding VLC
        self._timer.timeout.connect(lambda: self.changed.emit(self.curve()))

    def eventFilter(self, obj, e):
        # Double-click a band or the preamp to put just that slider back to 0 dB (#45).
        if e.type() == QEvent.MouseButtonDblClick and (obj in self.bands or obj is self.preamp.slider):
            obj.setValue(0)
            return True
        return super().eventFilter(obj, e)

    def curve(self) -> dict:
        return {"preamp": self.preamp.value() / 2, "bands": [b.value() / 2 for b in self.bands]}

    def set_curve(self, curve: dict | None):
        curve = curve or {"preamp": 0.0, "bands": [0.0] * 10}
        self._quiet = True
        self.preamp.set_value(round(curve["preamp"] * 2))
        for b, lab, v in zip(self.bands, self.values, curve["bands"]):
            b.setValue(round(v * 2))
            lab.setText(f"{round(v * 2) / 2:+g}" if round(v * 2) else "0")
        self._quiet = False

    def _emit(self):
        if not self._quiet:
            self._timer.start()


class SettingsSidebar(SidebarExtrasMixin, QWidget):
    WIDTH = 340
    TABS = ("subtitles", "audio", "video", "playback", "bookmarks")    # in the order they are shown

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.engine = win.engine
        self.store = win.store
        self.setObjectName("Panel")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(self.WIDTH)
        self._cues_path = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # header
        head = QHBoxLayout()
        head.setContentsMargins(18, 10, 10, 6)
        title = QLabel("Settings")
        title.setObjectName("H2")
        head.addWidget(title)
        head.addStretch(1)
        close = IconButton("close", "Close", size=16)
        close.clicked.connect(lambda: win.toggle_sidebar(False))
        head.addWidget(close)
        root.addLayout(head)

        # preset row
        pr = QHBoxLayout()
        pr.setContentsMargins(18, 0, 18, 10)
        pr.setSpacing(6)
        self.preset_combo = QComboBox()
        self.preset_combo.setToolTip("Presets keep subtitle timing, styles, tracks and filters for a show")
        self.preset_combo.activated.connect(self._preset_picked)
        save = IconButton("save", "Save current settings as a preset for this show", size=16)
        save.clicked.connect(self.save_preset)
        delete = IconButton("trash", "Delete this preset", size=16)
        delete.clicked.connect(self.delete_preset)
        pr.addWidget(QLabel("Preset"))
        pr.addWidget(self.preset_combo, 1)
        pr.addWidget(save)
        pr.addWidget(delete)
        root.addLayout(pr)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setUsesScrollButtons(False)
        self.tabs.tabBar().setElideMode(Qt.ElideNone)
        self.tabs.tabBar().setFocusPolicy(Qt.NoFocus)
        self.tabs.tabBar().setDrawBase(False)       # the base line was drawn half-way across, above the tabs
        root.addWidget(self.tabs, 1)
        self._build_subtitles()
        self._build_audio()
        self._build_video()
        self._build_playback()
        self._build_bookmarks()
        tab_names = self.TABS
        selected = self.store.setting("settings_startup_tab")
        if selected == "last":
            selected = self.store.setting("settings_last_tab")
        self.tabs.setCurrentIndex(tab_names.index(selected) if selected in tab_names else 0)
        self.tabs.currentChanged.connect(lambda i: self.store.set_setting("settings_last_tab", tab_names[i]))
        for cb in self.findChildren(QComboBox):     # long track names must not widen the panel
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(8)
            cb.setMinimumWidth(0)
        self.refresh_presets()
        self.load_sub_style(self.engine.sub_style)    # the saved look shows before anything has played (M1)

        self.store.setting_changed.connect(self._setting_changed)
        # Track changes reach the sidebar through the window (_on_tracks), once, and only rebuild the
        # lists while the panel is shown; opening it refreshes them (H9).
        self.engine.media_changed.connect(lambda _: QTimer.singleShot(50, self.on_media_changed))

    def _setting_changed(self, key, value):
        """Settings that Preferences edits too: show the new value here (M27)."""
        if key in ("sub_lang", "audio_lang"):
            box = self.sub_lang if key == "sub_lang" else self.audio_lang
            if box.currentText().strip() != value:
                box.blockSignals(True)
                box.setCurrentText(value)
                box.blockSignals(False)
        elif key in ("binge", "repeat_queue"):
            box = self.binge if key == "binge" else self.repeat_queue
            if box.isChecked() != bool(value):
                box.blockSignals(True)
                box.setChecked(bool(value))
                box.blockSignals(False)

    # ================================================================ subtitles
    def _build_subtitles(self):
        page, lay = scroll_page()
        self.tabs.addTab(page, "Subtitles")

        lay.addWidget(section("Track"))
        self.sub_combo = QComboBox()
        self.sub_combo.activated.connect(lambda i: self.engine.set_sub(self.sub_combo.itemData(i)))
        lay.addWidget(self.sub_combo)
        row = QHBoxLayout()
        add = QPushButton("Add subtitles…")
        add.setIcon(icon("plus", theme.TEXT, 14))
        add.clicked.connect(lambda: self.win.open_subtitle_dialog())
        online = QPushButton("Find online")
        online.setIcon(icon("globe", theme.TEXT, 14))
        online.setToolTip("Search a subtitle site for this title in your browser")
        online.setMenu(subtitle_search_menu(online, self.store, lambda: subtitle_query(self.engine.current or ""),
                                            self.download_subtitles))
        row.addWidget(add)
        row.addWidget(online)
        lay.addLayout(row)

        lay.addWidget(section("Timing"))
        lay.addWidget(muted("Pause when someone starts talking, then drag the timeline until their line sits under the white playhead."))
        self.sub_timeline = SubtitleTimeline()
        self.sub_timeline.delay_changed.connect(self._sub_delay_from_timeline)
        lay.addWidget(self.sub_timeline)
        self.sub_delay = ValueSlider(-10000, 10000, 50, 0, fmt_delay, nudge=50, reset=0)
        self.sub_delay.changed.connect(self._set_sub_delay)
        lay.addWidget(self.sub_delay)
        self._extras_subtitles(lay)          # lines and a second subtitle file (sidebar_extras.py)

        # #103: each line of the subtitle file said as it comes up, with the computer's own voices
        lay.addWidget(section("Read aloud"))
        self.ra_on = QCheckBox("Read the subtitles aloud")
        self.ra_on.setToolTip("Says each subtitle line as it comes up, with the voices your computer already has")
        self.ra_on.toggled.connect(lambda on: self.win.toast(self.win.set_read_aloud(on)))
        lay.addWidget(self.ra_on)
        self.ra_note = muted("")
        self.ra_note.setWordWrap(True)
        lay.addWidget(self.ra_note)
        self.ra_box = QWidget()
        g = QGridLayout(self.ra_box)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        self.ra_file = QComboBox()
        self.ra_file.setToolTip("The subtitle file that's read aloud")
        self.ra_file.activated.connect(lambda i: self.win.read_aloud.pick(self.ra_file.itemData(i)))
        self.ra_voice = QComboBox()
        self.ra_voice.activated.connect(lambda i: self.win.read_aloud.set_voice(self.ra_voice.itemData(i)))
        self.ra_rate = QComboBox()
        for pct in RATE_STEPS:
            self.ra_rate.addItem(f"{pct}%", pct)
        self.ra_rate.setToolTip("How fast the voice speaks. A long line with little time is read a bit faster, "
                                "so it's finished before the next one")
        self.ra_rate.activated.connect(lambda i: self.win.read_aloud.set_rate(self.ra_rate.itemData(i)))
        for row, (label, w) in enumerate((("File", self.ra_file), ("Voice", self.ra_voice), ("Speed", self.ra_rate))):
            g.addWidget(QLabel(label), row, 0)
            g.addWidget(w, row, 1)
            # long file and voice names mustn't widen the panel
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(6)
            w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        g.setColumnStretch(1, 1)
        g.addWidget(QLabel("Volume"), 3, 0)
        self.ra_volume = ValueSlider(0, 100, 5, 100, lambda v: f"{v}%")
        self.ra_volume.changed.connect(lambda v: self.win.read_aloud.set_volume(v))
        g.addWidget(self.ra_volume, 3, 1)
        self.ra_skip = QCheckBox("Skip sound descriptions")
        self.ra_skip.setToolTip("Leaves out [door slams], (LAUGHS), ♪ music ♪ and speaker names such as JOHN:")
        self.ra_skip.toggled.connect(lambda on: self.win.read_aloud.set_skip_sounds(on))
        g.addWidget(self.ra_skip, 4, 0, 1, 2)
        lay.addWidget(self.ra_box)
        self._ra_filled = False
        self.win.read_aloud.changed.connect(self.refresh_read_aloud)

        lay.addWidget(section("Look"))
        mode = QHBoxLayout()
        self.size_rel = QRadioButton("Relative size")
        self.size_px = QRadioButton("Exact size (px)")
        self.size_rel.setChecked(True)
        mode.addWidget(self.size_rel)
        mode.addWidget(self.size_px)
        lay.addLayout(mode)
        self.size_scale = ValueSlider(40, 300, 10, 100, lambda v: f"{v}%")
        self.size_pxv = ValueSlider(10, 120, 1, 32, lambda v: f"{v}px")
        self.size_pxv.hide()
        self.size_rel.toggled.connect(lambda on: (self.size_scale.setVisible(on), self.size_pxv.setVisible(not on)))
        lay.addWidget(self.size_scale)
        lay.addWidget(self.size_pxv)

        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        self.font_combo = QFontComboBox()
        self.font_combo.setEditable(False)
        self.font_default = QCheckBox("Default font")
        self.font_default.setChecked(True)
        self.font_default.toggled.connect(lambda on: self.font_combo.setEnabled(not on))
        self.font_combo.setEnabled(False)
        g.addWidget(QLabel("Font"), 0, 0)
        g.addWidget(self.font_combo, 0, 1)
        g.addWidget(self.font_default, 1, 1)
        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self._pick_color)
        self._sub_color = "#FFFFFF"
        self._paint_color_btn()
        g.addWidget(QLabel("Color"), 2, 0)
        g.addWidget(self.color_btn, 2, 1)
        self.outline = QComboBox()
        for label, v in (("None", 0), ("Thin", 2), ("Normal", 4), ("Thick", 6)):
            self.outline.addItem(label, v)
        self.outline.setCurrentIndex(2)
        g.addWidget(QLabel("Outline"), 3, 0)
        g.addWidget(self.outline, 3, 1)
        self.bold = QCheckBox("Bold")
        g.addWidget(self.bold, 4, 1)
        lay.addLayout(g)
        lay.addWidget(QLabel("Background box"))
        self.bg = ValueSlider(0, 255, 5, 0, lambda v: f"{round(v / 2.55)}%")
        lay.addWidget(self.bg)
        lay.addWidget(QLabel("Distance from bottom"))
        self.margin = ValueSlider(0, 300, 5, 0, lambda v: f"{v}px")
        lay.addWidget(self.margin)
        apply = QPushButton("Apply look")
        apply.setObjectName("Primary")
        apply.clicked.connect(self.apply_sub_style)
        lay.addWidget(apply)
        lay.addWidget(muted("Applying the look restarts the video at the same spot (the VLC engine reads fonts at start-up)."))

        lay.addWidget(section("Every episode"))
        lay.addWidget(muted("Pick a language to switch to automatically, e.g. eng, en, English. Use \"off\" to start with subtitles off."))
        self.sub_lang = QComboBox()
        self.sub_lang.setEditable(True)
        self.sub_lang.addItems(["", "off", "eng", "English", "hin", "mal", "spa", "fre", "jpn"])
        self.sub_lang.setCurrentText(self.store.setting("sub_lang"))
        self.sub_lang.currentTextChanged.connect(lambda t: self.store.set_setting("sub_lang", t.strip()))
        lay.addWidget(self.sub_lang)
        lay.addStretch(1)

    def refresh_read_aloud(self):
        """Show the read aloud settings: on or off, the file it reads and why it can't (#103)."""
        ra, st = self.win.read_aloud, self.store
        if not self._ra_filled:
            # The voices are looked up the first time this is shown
            self._ra_filled = True
            self.ra_voice.clear()
            for vid, name in ra.voice.voices():
                self.ra_voice.addItem(name, vid)
            self.ra_voice.setCurrentIndex(max(0, self.ra_voice.findData(st.setting("read_aloud_voice") or "")))
            self.ra_rate.setCurrentIndex(max(0, self.ra_rate.findData(st.setting("read_aloud_rate") or 100)))
            self.ra_volume.set_value(int(st.setting("read_aloud_volume")))
            self.ra_skip.blockSignals(True)
            self.ra_skip.setChecked(bool(st.setting("read_aloud_skip_sounds")))
            self.ra_skip.blockSignals(False)
        can = ra.available()
        self.ra_on.blockSignals(True)
        self.ra_on.setChecked(ra.on() and can)
        self.ra_on.setEnabled(can)
        self.ra_on.blockSignals(False)
        self.ra_file.clear()
        for path in ra.files:
            self.ra_file.addItem(os.path.basename(path), path)
        self.ra_file.setCurrentIndex(max(0, self.ra_file.findData(ra.source)))
        if not can:
            note = ra.reason()
        elif not self.engine.current:
            note = "Reads the subtitle file of the video you play."
        elif not ra.files:
            note = ("This video has no subtitle file to read. Add one or find one online. Subtitles inside "
                    "the video file can't be read aloud.")
        else:
            note = ""
        self.ra_note.setText(note)
        self.ra_note.setVisible(bool(note))
        self.ra_box.setEnabled(can)
        self.ra_file.setEnabled(len(ra.files) > 1)

    def _set_sub_delay(self, ms):
        self.engine.set_sub_delay(ms)
        self.sub_timeline.set_state(self.engine.time(), ms)

    def _sub_delay_from_timeline(self, ms):
        self.engine.set_sub_delay(ms)
        self.sub_delay.set_value(ms)

    def set_sub_delay_ui(self, ms):
        self.sub_delay.set_value(ms)
        self.sub_timeline.set_state(self.engine.time(), ms)

    def _pick_color(self):
        c = choose_colour(self.store, self._sub_color, self, "Subtitle color")
        if c.isValid():
            self._sub_color = c.name()
            self._paint_color_btn()

    def _paint_color_btn(self):
        px = QPixmap(14, 14)
        px.fill(QColor(self._sub_color))
        self.color_btn.setIcon(QIcon(px))
        self.color_btn.setText(self._sub_color.upper())

    def sub_style_from_ui(self) -> dict:
        return {
            "size_mode": "relative" if self.size_rel.isChecked() else "precise",
            "scale": self.size_scale.value(),
            "px": self.size_pxv.value(),
            "font": "" if self.font_default.isChecked() else self.font_combo.currentFont().family(),
            "color": self._sub_color,
            "outline": self.outline.currentData(),
            "background": self.bg.value(),
            "bold": self.bold.isChecked(),
            "margin": self.margin.value(),
        }

    def load_sub_style(self, st: dict):
        st = {**DEFAULT_SUB_STYLE, **(st or {})}
        self.size_rel.setChecked(st["size_mode"] == "relative")
        self.size_px.setChecked(st["size_mode"] == "precise")
        self.size_scale.set_value(st["scale"])
        self.size_pxv.set_value(st["px"])
        self.font_default.setChecked(not st["font"])
        if st["font"]:
            self.font_combo.setCurrentFont(QFont(st["font"]))
        self._sub_color = st["color"]
        self._paint_color_btn()
        i = self.outline.findData(st["outline"])
        self.outline.setCurrentIndex(i if i >= 0 else 2)
        self.bold.setChecked(bool(st["bold"]))
        self.bg.set_value(st["background"])
        self.margin.set_value(st["margin"])

    def apply_sub_style(self):
        self.engine.sub_style = self.sub_style_from_ui()
        self.store.set_setting("sub_style", dict(self.engine.sub_style))
        self.engine.rebuild()
        self.win.toast("Subtitle look applied")

    # ================================================================ audio
    def _build_audio(self):
        page, lay = scroll_page()
        self.tabs.addTab(page, "Audio")
        lay.addWidget(section("Track"))
        self.audio_combo = QComboBox()
        self.audio_combo.activated.connect(lambda i: self.engine.set_audio(self.audio_combo.itemData(i)))
        lay.addWidget(self.audio_combo)
        lay.addWidget(section("Output"))
        self.device_combo = QComboBox()
        self.device_combo.activated.connect(lambda i: self.engine.set_device(self.device_combo.itemData(i)))
        lay.addWidget(self.device_combo)
        lay.addWidget(section("Timing"))
        self.audio_delay = ValueSlider(-5000, 5000, 50, 0, fmt_delay, nudge=50, reset=0)
        self.audio_delay.changed.connect(self.engine.set_audio_delay)
        lay.addWidget(self.audio_delay)
        lay.addWidget(section("Night mode"))
        # loud scenes turned down, quiet talk brought up (night.py)
        self.night_mode = QCheckBox("Even out loud and quiet parts")
        self.night_mode.setToolTip("Pylon reads the file's sound first (a few seconds for a film), then turns "
                                   "loud scenes down before they arrive and brings quiet talk up. Not for "
                                   "streams or discs.")
        self.night_mode.setChecked(bool(self.store.setting("night_mode")))
        self.night_mode.toggled.connect(lambda on: self.win.toast(self.win.set_night_mode(on)))
        lay.addWidget(self.night_mode)
        lay.addWidget(muted("Quiet dialogue comes up and loud scenes come down, so you don't have to keep "
                            "changing the volume. What's playing continues from the same spot."))
        lay.addWidget(section("Audio only"))
        # sound without the picture, for streams on a slow connection or a laptop on battery (#95)
        self.audio_only = QCheckBox("Play the sound only, without the picture")
        self.audio_only.setObjectName("audio_only")
        self.audio_only.setToolTip("Pylon doesn't decode the picture, so it uses less power, and Now Playing "
                                   "shows instead of the video. It stays on for every file until you turn it off.")
        self.audio_only.setChecked(bool(self.store.setting("audio_only")))
        self.audio_only.toggled.connect(lambda on: self.win.toast(self.win.set_audio_only(on)))
        lay.addWidget(self.audio_only)
        lay.addWidget(section("Sound"))
        names = self.engine.eq_presets()
        short = {"Full bass and treble": "Bass and treble", "Full bass": "Bass boost", "Full treble": "Treble boost"}
        opts = [("Off", -1)] + [(short.get(n, n), i) for i, n in enumerate(names)] + [("Custom", CUSTOM_EQ)]
        tips = {i: f"{n}: {EQ_TIPS[n]}" for i, n in enumerate(names) if n in EQ_TIPS}
        tips[-1] = "Off: the sound as it is in the file."
        tips[CUSTOM_EQ] = "Custom: shape the sound yourself with 10 bands."
        self.eq = ChipGroup(opts, cols=2, tips=tips)
        self.eq.picked.connect(self._set_eq)
        self.eq.select(-1)
        lay.addWidget(self.eq)
        self.eq_custom = EqualizerPanel(self.engine.eq_bands())
        self.eq_custom.changed.connect(self._custom_eq_changed)
        self.eq_custom.hide()
        lay.addWidget(self.eq_custom)
        self._eq_save_timer = QTimer(self)
        self._eq_save_timer.setSingleShot(True)
        self._eq_save_timer.setInterval(600)
        self._eq_save_timer.timeout.connect(
            lambda: self.store.set_setting("eq_custom", self.engine.live.get("eq_custom")))
        self._extras_audio(lay)              # channels, pitch, songs at the same loudness
        lay.addWidget(section("Visualization"))
        # VLC's visualizations while sound with no video plays (#85)
        self.visualizer = ChipGroup([(v[0], k) for k, v in VISUALIZERS.items()], cols=3,
                                    tips={"": "Off: songs show their cover and details.",
                                          "goom": "Goom: not in every VLC build.",
                                          "glspectrum": "3D spectrum: needs OpenGL, not in every VLC build."})
        self.visualizer.picked.connect(self._set_visualizer)
        self.visualizer.select(self.store.setting("visualizer") or "")
        lay.addWidget(self.visualizer)
        lay.addWidget(muted("Shown instead of the cover while a song or other sound without video plays."))
        lay.addWidget(section("Silence"))
        # Leading and trailing silence in songs (#86)
        self.trim_silence = QCheckBox("Skip silence at the start and end of songs")
        self.trim_silence.setChecked(bool(self.store.setting("trim_silence")))
        self.trim_silence.toggled.connect(self.win.set_trim_silence)
        lay.addWidget(self.trim_silence)
        lay.addWidget(muted("Pylon listens to each song once in the background, then skips the quiet part "
                            "before the music starts and moves on when only silence is left."))
        lay.addWidget(section("Every episode"))
        lay.addWidget(muted("Audio language to pick automatically, e.g. jpn, eng, Hindi."))
        self.audio_lang = QComboBox()
        self.audio_lang.setEditable(True)
        self.audio_lang.addItems(["", "eng", "English", "jpn", "hin", "mal", "tam", "spa"])
        self.audio_lang.setCurrentText(self.store.setting("audio_lang"))
        self.audio_lang.currentTextChanged.connect(lambda t: self.store.set_setting("audio_lang", t.strip()))
        lay.addWidget(self.audio_lang)
        lay.addStretch(1)

    def _set_eq(self, idx):
        if idx == CUSTOM_EQ:
            e = self.engine
            if e.live["eq"] != CUSTOM_EQ:
                # your saved curve, or else start from the preset you were on
                curve = e.clean_curve(self.store.setting("eq_custom")) or e.eq_preset_curve(e.live["eq"])
                e.live["eq_custom"] = curve
            self.engine.set_eq(CUSTOM_EQ)
            self.eq_custom.set_curve(self.engine.live["eq_custom"])
            self.eq_custom.show()
            self.win.toast("Equalizer: Custom")
            return
        self.eq_custom.hide()
        self.engine.set_eq(idx)
        name = "Off" if idx < 0 else self.engine.eq_presets()[idx]
        self.win.toast(f"Equalizer: {name}")

    def _set_visualizer(self, key):
        e = self.engine
        restarted = e.set_visualizer(key)
        if restarted:            # the music page comes back once the new player has started without one
            for ms in (1200, 2500):
                QTimer.singleShot(ms, self.win._sync_audio_page)
        name = VISUALIZERS[key][0]
        if not key:
            self.win.toast("Visualization off")
        elif restarted or not e.current:
            self.win.toast(f"Visualization: {name}")
            if restarted:
                QTimer.singleShot(3000, lambda: self._check_visualizer(key))
        else:
            self.win.toast(f"Visualization: {name}, from the next song")

    def _check_visualizer(self, key):
        """Goom and 3D spectrum aren't in every VLC build: say so instead of leaving nothing to see."""
        e = self.engine
        if (self.store.setting("visualizer") == key and e.current and e.is_playing()
                and e.video_track_count() == 0 and not e.visualizing()):
            self.win.toast(f"{VISUALIZERS[key][0]} isn't available in this VLC")

    def _custom_eq_changed(self, curve):
        self.engine.set_custom_eq(curve)
        self._eq_save_timer.start()

    # ================================================================ video
    def _build_video(self):
        page, lay = scroll_page()
        self.tabs.addTab(page, "Video")
        lay.addWidget(section("Track"))
        self.video_combo = QComboBox()
        self.video_combo.activated.connect(lambda i: self.engine.set_video(self.video_combo.itemData(i)))
        lay.addWidget(self.video_combo)

        lay.addWidget(section("Aspect ratio"))
        self.aspect = ChipGroup([], cols=3)
        self.aspect.picked.connect(lambda v: (self.engine.set_aspect(v), self.win.toast(f"Aspect ratio: {ratio_label(v) or 'Auto'}")))
        lay.addWidget(self.aspect)

        lay.addWidget(section("Crop and zoom"))
        self.crop = ChipGroup([], cols=3, tips={
            "": "Show the whole picture",
            AUTO_CROP: "Find the black bars that are part of the picture itself and cut them off",
            FILL_CROP: "Crop the picture to the shape of the window, so it fills it with no black bars"})
        self.crop.picked.connect(self._crop_picked)
        lay.addWidget(self.crop)
        # The crop chain (#100): take off black bars baked into the picture, then crop what's left
        self.crop_bars = QCheckBox("Cut off black bars first")
        self.crop_bars.setToolTip("With a ratio or Fill picked, Pylon first finds the black bars that are part of the "
                                  "picture itself (like Auto), then crops the rest of the picture to that shape")
        self.crop_bars.setChecked(bool(self.store.setting("crop_bars_first")))
        self.crop_bars.toggled.connect(self._crop_bars_toggled)
        lay.addWidget(self.crop_bars)
        self.refresh_ratio_rows()
        self.aspect.select("")
        self.crop.select("")
        self.zoom = ChipGroup([("Fit", 0.0), ("0.5x", 0.5), ("1x", 1.0), ("2x", 2.0)], cols=4)
        self.zoom.picked.connect(lambda v: (self.engine.set_zoom(v), self.win.toast(f"Zoom: {'Fit' if not v else f'{v:g}x'}")))
        self.zoom.select(0.0)
        lay.addWidget(self.zoom)

        lay.addWidget(section("Picture"))
        self.pic_presets = ChipGroup([("Original", "orig"), ("Vivid", "vivid"), ("Bright", "bright"),
                                      ("Cinema", "cinema"), ("Soft", "soft"), ("Mono", "mono")], cols=3)
        self.pic_presets.picked.connect(self._pic_preset)
        self.pic_presets.select("orig")
        lay.addWidget(self.pic_presets)
        self.adj = {}
        for key, label, lo, hi, default in (("brightness", "Brightness", 0, 200, 100),
                                            ("contrast", "Contrast", 0, 200, 100),
                                            ("saturation", "Saturation", 0, 200, 100),
                                            ("gamma", "Gamma", 50, 150, 100),
                                            ("hue", "Hue", -180, 180, 0)):
            lay.addWidget(QLabel(label))
            s = ValueSlider(lo, hi, 1, default, (lambda v: f"{v}°") if key == "hue" else (lambda v: f"{v}%"), reset=default)
            s.changed.connect(self._adjust_changed)
            self.adj[key] = s
            lay.addWidget(s)

        lay.addWidget(section("Sharpen"))
        # 0 to 1.5 in steps of 0.05 (#36): VLC's sharpen strength changes a lot per step
        self.sharpen = ValueSlider(0, 30, 1, 0, lambda v: "Off" if v == 0 else f"{v / 20:.2f}", reset=0)
        self._sharpen_timer = QTimer(self)
        self._sharpen_timer.setSingleShot(True)
        self._sharpen_timer.setInterval(700)
        self._sharpen_timer.timeout.connect(self._apply_sharpen)
        self.sharpen.changed.connect(lambda _v: self._sharpen_timer.start())
        lay.addWidget(self.sharpen)
        lay.addWidget(muted("Makes soft or low-resolution video look crisper. Changing it restarts the video at the same spot."))
        self._extras_video(lay)              # banding and noise

        lay.addWidget(section("Rotate and flip"))
        # Turning and mirroring are separate choices, so Flip H goes with 90° or 270° too (#83)
        self.rotate = ChipGroup([("Normal", 0), ("90°", 90), ("180°", 180), ("270°", 270)], cols=4)
        self.rotate.picked.connect(lambda v: self._set_transform(rotate=v))
        self.rotate.select(0)
        lay.addWidget(self.rotate)
        flips = QHBoxLayout()
        flips.setSpacing(6)
        self.flip_h = QPushButton("Flip H")
        self.flip_v = QPushButton("Flip V")
        for b, key, tip in ((self.flip_h, "flip_h", "Mirror the picture left to right"),
                            (self.flip_v, "flip_v", "Mirror the picture upside down")):
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.clicked.connect(lambda on, k=key: self._set_transform(**{k: on}))
            flips.addWidget(b)
        lay.addLayout(flips)
        lay.addWidget(muted("The flips mirror the picture as you see it, after turning. "
                            "Rotating or flipping restarts the video at the same spot."))

        lay.addWidget(section("Deinterlace"))
        self.deint = QComboBox()
        for label, v in (("Off", ""), ("Yadif (good)", "yadif"), ("Yadif 2x (smooth)", "yadif2x"),
                         ("Blend", "blend"), ("Bob", "bob"), ("Linear", "linear")):
            self.deint.addItem(label, v)
        self.deint.activated.connect(lambda i: self.engine.set_deinterlace(self.deint.itemData(i)))
        lay.addWidget(self.deint)

        snap = QPushButton("Take a snapshot")
        snap.setIcon(icon("snapshot", theme.TEXT, 14))
        snap.clicked.connect(lambda: self.win.do("snapshot", key=False))
        lay.addWidget(snap)
        lay.addStretch(1)

    _PIC = {
        "orig": None,
        "vivid": {"brightness": 100, "contrast": 112, "saturation": 140, "gamma": 100, "hue": 0},
        "bright": {"brightness": 118, "contrast": 100, "saturation": 105, "gamma": 120, "hue": 0},
        "cinema": {"brightness": 96, "contrast": 120, "saturation": 92, "gamma": 90, "hue": 0},
        "soft": {"brightness": 104, "contrast": 88, "saturation": 90, "gamma": 105, "hue": 0},
        "mono": {"brightness": 100, "contrast": 110, "saturation": 0, "gamma": 100, "hue": 0},
    }

    def _pic_preset(self, key):
        vals = self._PIC[key] or NEUTRAL_PICTURE
        for k, s in self.adj.items():
            s.set_value(vals[k])
        self._adjust_changed(None, from_preset=key == "orig")
        self.win.toast(f"Picture: {key.title() if key != 'orig' else 'Original'}")

    def _adjust_changed(self, _v=None, from_preset=False):
        vals = {k: s.value() for k, s in self.adj.items()}
        if from_preset or vals == NEUTRAL_PICTURE:
            self.engine.set_adjust(None)
            return
        self.engine.set_adjust({"brightness": vals["brightness"] / 100, "contrast": vals["contrast"] / 100,
                                "saturation": vals["saturation"] / 100, "gamma": vals["gamma"] / 100,
                                "hue": float(vals["hue"])})

    def _apply_sharpen(self):
        v = self.sharpen.value() / 20
        if abs(v - self.engine.sharpen) < 0.01:
            return
        self.engine.sharpen = v
        self.engine.rebuild()
        self.win.toast("Sharpen: off" if v == 0 else f"Sharpen: {v:.2f}")

    def _set_transform(self, **change):
        """Turn and mirror the picture (#83): rotate is 0, 90, 180 or 270; flip_h and flip_v switch on and off
        by themselves, so any rotation can be mirrored."""
        e = self.engine
        before = e.transform
        for k, v in change.items():
            setattr(e, k, v)
        self.show_transform()
        if e.transform != before:
            e.rebuild()
        parts = [f"{e.rotate}°" if e.rotate else ""] + [n for n, on in (("flipped", e.flip_h),
                                                                         ("flipped vertically", e.flip_v)) if on]
        text = ", ".join(p for p in parts if p)
        self.win.toast("Rotation: " + (text[0].upper() + text[1:] if text else "Normal"))

    def show_transform(self):
        e = self.engine
        self.rotate.select(e.rotate)
        self.flip_h.setChecked(e.flip_h)
        self.flip_v.setChecked(e.flip_v)

    # ================================================================ playback
    def _build_playback(self):
        page, lay = scroll_page()
        self.tabs.addTab(page, "Playback")
        self._build_disc(lay)
        lay.addWidget(section("Speed"))
        self.speed = ValueSlider(25, 400, 5, 100, lambda v: f"{v / 100:g}x", reset=100)
        self.speed.changed.connect(lambda v: self.win.set_rate(v / 100, from_ui=True))
        lay.addWidget(self.speed)
        self.speed_chips = ChipGroup([(f"{r:g}x", round(r * 100)) for r in SPEED_PRESETS], cols=3)
        self.speed_chips.picked.connect(lambda v: self.win.set_rate(v / 100))
        lay.addWidget(self.speed_chips)

        lay.addWidget(section("Repeat a part (A–B)"))
        ab = QHBoxLayout()
        ab.setSpacing(6)
        self.ab_start = QPushButton("Start (A)")
        self.ab_end = QPushButton("End (B)")
        self.ab_off = QPushButton("Off")
        for b, fn in ((self.ab_start, lambda: self.win.toast(self.win.set_ab_point("a"))),
                      (self.ab_end, lambda: self.win.toast(self.win.set_ab_point("b"))),
                      (self.ab_off, lambda: self.win.toast(self.win.clear_ab()))):
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            ab.addWidget(b)
        lay.addLayout(ab)
        self.ab_label = muted("")
        lay.addWidget(self.ab_label)
        self._extras_after_ab(lay)           # save the part as a clip, record a stream
        self.show_ab(None, None)
        self._extras_skips(lay)

        lay.addWidget(section("Sleep timer"))
        self.sleep = ChipGroup([("Off", 0), ("15 min", 15), ("30 min", 30), ("45 min", 45), ("1 hour", 60),
                                ("End of file", -1)], cols=3)
        self.sleep.picked.connect(self.win.set_sleep_timer)
        self.sleep.select(0)
        lay.addWidget(self.sleep)
        self._extras_sleep(lay)
        self.sleep_label = muted("")
        self.sleep_label.hide()                  # no empty gap while no timer runs
        lay.addWidget(self.sleep_label)

        lay.addWidget(section("When a file ends"))
        self.binge = QCheckBox("Play the next file in the folder automatically")
        self.binge.setChecked(bool(self.store.setting("binge")))
        self.binge.toggled.connect(lambda on: self.store.set_setting("binge", on))
        lay.addWidget(self.binge)
        # Same choice as the button above the queue (#48)
        self.queue_mode = ChipGroup([(v[0], k) for k, v in QUEUE_MODES.items()], cols=2,
                                    tips={k: v[1] for k, v in QUEUE_MODES.items()})
        self.queue_mode.picked.connect(self.win.set_queue_mode)
        self.queue_mode.select(self.win.queue_mode)
        lay.addWidget(self.queue_mode)
        self.repeat_queue = QCheckBox("Start the queue again when it reaches the end")
        self.repeat_queue.setChecked(bool(self.store.setting("repeat_queue")))
        self.repeat_queue.toggled.connect(lambda on: self.store.set_setting("repeat_queue", on))
        lay.addWidget(self.repeat_queue)

        lay.addWidget(section("Media info"))
        self.meta = QLabel("Nothing playing")
        self.meta.setWordWrap(True)
        self.meta.setMinimumWidth(10)
        self.meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.meta.setStyleSheet(f"color: {theme.MUTED}; line-height: 150%;")
        lay.addWidget(self.meta)
        lay.addStretch(1)

    def show_ab(self, a, b):
        key = self.store.shortcut("ab_loop")
        if a is None:
            text = "Mark the start and end of a part to play it again and again" + (f" ({key})." if key else ".")
        elif b is None:
            text = f"From {fmt_time(a)}. Now mark the end."
        else:
            text = f"Repeating {fmt_time(a)} – {fmt_time(b)}"
        self.ab_label.setText(text)
        self.ab_end.setEnabled(a is not None)
        self.ab_off.setEnabled(a is not None)
        self.ab_start.setText("Start (A)" if a is None else "Move start (A)")
        self.refresh_record()

    # ---------------------------------------------------------------- discs
    def _build_disc(self, lay):
        """Titles and menu buttons for a DVD (.iso or a VIDEO_TS folder); hidden for other files."""
        self.disc_box = QWidget()
        box = QVBoxLayout(self.disc_box)
        box.setContentsMargins(0, 0, 0, 6)
        box.setSpacing(6)
        box.addWidget(section("Disc"))
        self.title_combo = QComboBox()
        self.title_combo.setToolTip("Titles on this disc")
        self.title_combo.activated.connect(lambda i: self.win.play_title(self.title_combo.itemData(i)))
        box.addWidget(self.title_combo)
        pad = QGridLayout()
        pad.setSpacing(4)
        self.disc_buttons = []
        for label, tip, mode, r, c in (("▲", "Up", NAV_UP, 0, 1), ("◀", "Left", NAV_LEFT, 1, 0),
                                       ("OK", "Choose (Enter)", NAV_ACTIVATE, 1, 1), ("▶", "Right", NAV_RIGHT, 1, 2),
                                       ("▼", "Down", NAV_DOWN, 2, 1)):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=mode: self.engine.navigate(m))
            pad.addWidget(b, r, c)
            self.disc_buttons.append(b)
        menu = QPushButton("Disc menu")
        menu.setFocusPolicy(Qt.NoFocus)
        menu.setCursor(Qt.PointingHandCursor)
        menu.clicked.connect(self.win.go_disc_menu)
        self.disc_menu_btn = menu
        pad.addWidget(menu, 2, 2)
        box.addLayout(pad)
        self.disc_hint = muted("In the disc's menu, the arrow keys and Enter work too.")
        box.addWidget(self.disc_hint)
        lay.addWidget(self.disc_box)
        self.disc_box.hide()

    def refresh_disc(self):
        e = self.engine
        titles = e.titles()
        self.disc_box.setVisible(e.is_disc())
        if not e.is_disc():
            return
        self.title_combo.blockSignals(True)
        self.title_combo.clear()
        cur = e.title()
        for i, name, dur, menu in titles:
            self.title_combo.addItem(f"{name}    {fmt_time(dur)}" if dur and not menu else name, i)
        k = self.title_combo.findData(cur)
        if k >= 0:
            self.title_combo.setCurrentIndex(k)
        if not titles:
            self.title_combo.addItem("Reading the disc…", -1)
        self.title_combo.blockSignals(False)
        self.disc_menu_btn.setEnabled(any(m for *_x, m in titles))

    def set_speed_ui(self, rate):
        self.speed.set_value(int(round(rate * 100)))
        self.speed_chips.select(int(round(rate * 100)))

    def refresh_meta(self):
        e = self.engine
        if not e.current:
            self.meta.setText("Nothing playing")
            return
        m = e.meta()
        w, h = e.video_size()
        rows = []
        for k, label in (("title", "Title"), ("artist", "Artist"), ("album", "Album"), ("genre", "Genre"),
                         ("date", "Year"), ("now_playing", "Now playing")):
            if m.get(k):
                rows.append(f"<b style='color:{theme.TEXT}'>{label}</b>&nbsp;&nbsp;{m[k]}")
        if w and h:
            rows.append(f"<b style='color:{theme.TEXT}'>Resolution</b>&nbsp;&nbsp;{w} × {h}")
        rows.append(f"<b style='color:{theme.TEXT}'>Length</b>&nbsp;&nbsp;{fmt_time(e.length())}")
        loc = e.current.replace("\\", "\\\u200b").replace("/", "/\u200b")
        rows.append(f"<b style='color:{theme.TEXT}'>Location</b>&nbsp;&nbsp;{loc}")
        self.meta.setText("<br>".join(rows))

    # ================================================================ bookmarks
    def _build_bookmarks(self):
        page, lay = scroll_page()
        self.tabs.addTab(page, "Bookmarks")
        add = QPushButton(self._bookmark_label())
        self._bookmark_button = add
        add.setObjectName("Primary")
        add.setIcon(icon("bookmark_add", theme.on_accent(), 14))
        add.clicked.connect(lambda: self.win.do("bookmark", key=False))
        lay.addWidget(add)
        lay.addWidget(muted("Click to jump. Double-click to rename."))
        self.bm_list = QListWidget()
        self.bm_list.setObjectName("InsetList")
        self.bm_list.setSizeAdjustPolicy(QListWidget.AdjustToContents)
        self.bm_list.setMinimumHeight(44)
        self.bm_list.setMaximumHeight(260)
        self.bm_list.itemClicked.connect(lambda it: self.engine.seek(it.data(Qt.UserRole)))
        self.bm_list.itemDoubleClicked.connect(self._rename_bookmark)
        self.bm_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bm_list.customContextMenuRequested.connect(self._bm_menu)
        lay.addWidget(self.bm_list)
        lay.addWidget(section("Chapters"))
        self.ch_list = QListWidget()
        self.ch_list.setObjectName("InsetList")
        self.ch_list.setSizeAdjustPolicy(QListWidget.AdjustToContents)
        self.ch_list.setMinimumHeight(44)
        self.ch_list.setMaximumHeight(320)
        self.ch_list.itemClicked.connect(self._chapter_clicked)
        lay.addWidget(self.ch_list)
        lay.addStretch(1)

    def _bookmark_label(self):
        key = self.store.shortcut("bookmark")
        return "Add bookmark here" + (f"   {key}" if key else "")

    def refresh_bookmarks(self):
        self._bookmark_button.setText(self._bookmark_label())    # the key may have been changed
        self.bm_list.clear()
        path = self.engine.current
        items = self.store.bookmarks(path) if path else []
        for b in items:
            it = QListWidgetItem(icon("bookmark", theme.accent(), 16), f"{fmt_time(b['t'])}    {b['name']}")
            it.setData(Qt.UserRole, b["t"])
            self.bm_list.addItem(it)
        if not items:
            it = QListWidgetItem("No bookmarks yet")
            it.setFlags(Qt.NoItemFlags)
            self.bm_list.addItem(it)
        self.win.bottom.seek.markers = [b["t"] for b in items]
        self.win.bottom.seek.update()

    def _rename_bookmark(self, it):
        if it.data(Qt.UserRole) is None:
            return
        path = self.engine.current
        items = self.store.bookmarks(path)
        row = self.bm_list.row(it)
        if row >= len(items):
            return
        name, ok = QInputDialog.getText(self, "Rename bookmark", "Name", text=items[row]["name"])
        if ok and name.strip():
            items[row]["name"] = name.strip()
            self.store.set_bookmarks(path, items)
            self.refresh_bookmarks()

    def _bm_menu(self, pos):
        it = self.bm_list.itemAt(pos)
        if not it or it.data(Qt.UserRole) is None:
            return
        m = QMenu(self)
        m.addAction("Rename", lambda: self._rename_bookmark(it))
        m.addAction("Delete", lambda: self._delete_bookmark(self.bm_list.row(it)))
        m.exec(self.bm_list.mapToGlobal(pos))

    def _delete_bookmark(self, row):
        path = self.engine.current
        items = self.store.bookmarks(path)
        if 0 <= row < len(items):
            del items[row]
            self.store.set_bookmarks(path, items)
            self.refresh_bookmarks()

    def _chapter_clicked(self, it):
        idx, start = it.data(Qt.UserRole)
        if start >= 0:
            self.engine.seek(start)
        else:
            self.engine.set_chapter(idx)

    def refresh_chapters(self):
        self.ch_list.clear()
        chs = self.engine.chapters()
        for idx, name, start in chs:
            label = f"{fmt_time(start)}    {name}" if start >= 0 else name
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, (idx, start))
            self.ch_list.addItem(it)
        if not chs:
            it = QListWidgetItem("No chapters in this file")
            it.setFlags(Qt.NoItemFlags)
            self.ch_list.addItem(it)
        self._mark_chapters(chs)

    def _mark_chapters(self, chs):
        """Chapter ticks on the seek bar, which shows even while this panel is hidden."""
        self.win.bottom.seek.chapters = [s for _, _, s in chs if s > 0]
        self.win.bottom.seek.update()

    def refresh_tracks_if_shown(self):
        """Rebuild the track lists if the panel is open; otherwise only the seek bar's chapter ticks
        (opening the panel rebuilds everything)."""
        if self.isVisible():
            self.refresh_tracks()
        else:
            self._mark_chapters(self.engine.chapters())

    # ================================================================ shared
    def on_media_changed(self):
        self.refresh_bookmarks()
        self.refresh_tracks_if_shown()
        self.refresh_presets()
        self.set_sub_delay_ui(self.engine.live["sub_delay"])
        self.audio_delay.set_value(self.engine.live["audio_delay"])
        self.load_cues()
        self.extras_on_media()

    def download_subtitles(self):
        from .dialogs import download_subtitle_for_current      # dialogs imports widgets that import us
        download_subtitle_for_current(self.win)

    def load_cues(self):
        subs = self.engine.extra_subs
        path = subs[-1] if subs else None
        cur = self.engine.current
        if not path and cur and not is_url(cur):
            # VLC loads same-name subtitle files by itself; show those too
            path = match_subtitle(cur, find_subtitle_candidates(cur), "starts")
        if path and path != self._cues_path:
            self.sub_timeline.set_cues(parse_subtitles(path))
        elif not path:
            self.sub_timeline.set_cues([])
        self._cues_path = path

    def refresh_tracks(self):
        def fill(combo, items, current):
            combo.blockSignals(True)
            combo.clear()
            for tid, name in items:
                combo.addItem(name or f"Track {tid}", tid)
            i = combo.findData(current)
            if i >= 0:
                combo.setCurrentIndex(i)
            if not items:
                combo.addItem("None available", -1)
            combo.blockSignals(False)
        fill(self.sub_combo, self.engine.sub_tracks(), self.engine.current_sub())
        fill(self.audio_combo, self.engine.audio_tracks(), self.engine.current_audio())
        fill(self.video_combo, self.engine.video_tracks(), self.engine.current_video())
        devs = self.engine.audio_devices()
        cur = self.engine.current_device()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for dev, desc in devs:
            self.device_combo.addItem(desc or dev or "Default", dev)
        i = self.device_combo.findData(cur)
        if i >= 0:
            self.device_combo.setCurrentIndex(i)
        if not devs:
            self.device_combo.addItem("Default output", "")
        self.device_combo.blockSignals(False)
        self.refresh_chapters()
        self.refresh_meta()
        self.load_cues()
        self.refresh_read_aloud()
        self.refresh_disc()

    def tick(self):
        """Called a few times per second while the sidebar is open."""
        if self.tabs.currentIndex() == 0:
            self.sub_timeline.set_state(self.engine.time(), self.engine.live["sub_delay"])

    # ---------------------------------------------------------------- presets
    def refresh_presets(self):
        names = sorted(self.store.data["presets"].keys())
        folder = self.win.current_folder()
        active, _ = self.store.preset_for_folder(folder) if folder else (None, None)
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        self.preset_combo.addItem("No preset", "")
        for n in names:
            self.preset_combo.addItem(n, n)
        i = self.preset_combo.findData(active or "")
        self.preset_combo.setCurrentIndex(max(0, i))
        self.preset_combo.blockSignals(False)

    def current_settings(self) -> dict:
        def track_name(items, cur):
            for tid, name in items:
                if tid == cur:
                    return name
            return ""
        e = self.engine
        return {
            "sub_delay": e.live["sub_delay"],
            "audio_delay": e.live["audio_delay"],
            "rate": e.live["rate"],
            "eq": e.live["eq"],
            "eq_custom": e.live["eq_custom"] if e.live["eq"] == CUSTOM_EQ else None,
            "aspect": e.live["aspect"],
            "crop": e.live["crop"],
            "zoom": e.live["zoom"],
            "adjust": e.live["adjust"],
            "deinterlace": e.live["deinterlace"],
            "sharpen": e.sharpen,
            "sub_style": self.sub_style_from_ui(),
            "sub_track": "off" if e.current_sub() == -1 else track_name(e.sub_tracks(), e.current_sub()),
            "audio_track": track_name(e.audio_tracks(), e.current_audio()),
        }

    def save_preset(self):
        folder = self.win.current_folder()
        suggestion = self.preset_combo.currentData() or (os.path.basename(folder) if folder else "My preset")
        name, ok = QInputDialog.getText(self, "Save preset",
                                        "Name (it will be used for every file in this folder):", text=suggestion)
        if not ok or not name.strip():
            return
        name = name.strip()
        self.store.data["presets"][name] = self.current_settings()
        if folder:
            self.store.data["folder_preset"][folder] = name
        self.store.save("presets")
        self.refresh_presets()
        self.win.toast(f"Preset “{name}” saved for this show")

    def delete_preset(self):
        name = self.preset_combo.currentData()
        if not name:
            return
        if QMessageBox.question(self, "Delete preset", f"Delete the preset “{name}”?") != QMessageBox.Yes:
            return
        self.store.data["presets"].pop(name, None)
        for f, n in list(self.store.data["folder_preset"].items()):
            if n == name:
                del self.store.data["folder_preset"][f]
        self.store.save("presets")
        self.refresh_presets()

    def _preset_picked(self, i):
        name = self.preset_combo.itemData(i)
        folder = self.win.current_folder()
        if folder:
            if name:
                self.store.data["folder_preset"][folder] = name
            else:
                self.store.data["folder_preset"].pop(folder, None)
            self.store.save("presets")
        if name:
            self.win.apply_preset(self.store.data["presets"].get(name, {}), live=True)
            self.win.toast(f"Preset: {name}")

    def _crop_picked(self, shape):
        """A chip in the crop row: No crop and Auto as they are; a ratio or Fill after the black bars are
        cut off when "Cut off black bars first" is ticked (#100)."""
        value = shape if shape in ("", AUTO_CROP) else join_crop(self.crop_bars.isChecked(), shape)
        self.win.toast(self.win.choose_crop(value))

    def _crop_bars_toggled(self, on):
        self.store.set_setting("crop_bars_first", bool(on))
        bars, shape = split_crop(self.engine.live["crop"])
        if shape and bars != bool(on) and self.engine.current:
            self.win.toast(self.win.choose_crop(join_crop(on, shape)))

    def select_crop(self, value):
        """Show a crop value in the crop row and the black bars box."""
        bars, shape = split_crop(value)
        self.crop.select(shape or (AUTO_CROP if bars else ""))
        if shape:
            self.crop_bars.blockSignals(True)
            self.crop_bars.setChecked(bars)
            self.crop_bars.blockSignals(False)

    def refresh_ratio_rows(self):
        """Show the aspect ratios and crops chosen in Preferences > Playback (#62)."""
        self.aspect.set_options([("Auto", "")] + self.store.ratio_choices("aspect"))
        # Auto cuts off black bars that are part of the picture itself (#100)
        self.crop.set_options([("No crop", ""), ("Auto", AUTO_CROP), ("Fill", FILL_CROP)] + self.store.ratio_choices("crop"))

    def sync_from_engine(self):
        """Reflect engine.live in the controls (after a preset is applied)."""
        L = self.engine.live
        self.set_sub_delay_ui(L["sub_delay"])
        self.audio_delay.set_value(L["audio_delay"])
        self.set_speed_ui(L["rate"])
        self.eq.select(L["eq"])
        self.eq_custom.setVisible(L["eq"] == CUSTOM_EQ)
        if L["eq"] == CUSTOM_EQ:
            self.eq_custom.set_curve(self.engine.clean_curve(L.get("eq_custom")) or self.engine.eq_preset_curve(-1))
        self.aspect.select(L["aspect"])
        self.select_crop(L["crop"])
        self.zoom.select(L["zoom"])
        i = self.deint.findData(L["deinterlace"])
        self.deint.setCurrentIndex(max(0, i))
        adj = L["adjust"]
        vals = (NEUTRAL_PICTURE if not adj else
                {"brightness": round(adj["brightness"] * 100), "contrast": round(adj["contrast"] * 100),
                 "saturation": round(adj["saturation"] * 100), "gamma": round(adj["gamma"] * 100),
                 "hue": round(adj["hue"])})
        for k, s in self.adj.items():
            s.set_value(vals[k])
        self.load_sub_style(self.engine.sub_style)
        self.show_transform()
        self.sharpen.set_value(round(self.engine.sharpen * 20))
