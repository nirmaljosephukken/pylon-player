"""The settings panel's 1.9 parts: subtitle lines, a second subtitle file and read aloud (Subtitles), sound channels,
pitch and song loudness (Audio), banding and noise (Video), skipping the intro and credits, saving a clip,
recording a stream and the sleep timer's ending (Playback)."""
import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QWidget)

from . import theme
from .engine import CHANNELS, MAX_PITCH, REPLAY_GAIN
from .icons import icon
from .speech import RATE_STEPS
from .sub_lines import subtitle_file
from .util import fmt_time, is_url
from .widgets import ChipGroup, muted, section
from .window_extras import sleep_actions, then_text

CHOOSE_FILE = "\x00choose"


def _buttons(*specs):
    """A row of buttons from (text, tooltip, callback) or (text, tooltip, callback, icon name)."""
    row = QHBoxLayout()
    row.setSpacing(6)
    out = []
    for text, tip, fn, *glyph in specs:
        b = QPushButton(text)
        if glyph:
            b.setIcon(icon(glyph[0], theme.TEXT, 14))
        b.setToolTip(tip)
        b.clicked.connect(fn)
        row.addWidget(b)
        out.append(b)
    return row, out


def semitones(v: int) -> str:
    return "Normal" if not v else f"{v:+d} semitone{'s' if abs(v) != 1 else ''}"


class SidebarExtrasMixin:
    # ================================================================ subtitles
    def _extras_subtitles(self, lay):
        win = self.win
        lay.addWidget(section("Lines"))
        row, (self.line_prev, self.line_again, self.line_next) = _buttons(
            ("Previous", "", lambda: win.do("sub_prev_line", key=False),
             "chevron_left"),
            ("Again", "", lambda: win.do("sub_replay_line", key=False), "repeat_one"),
            ("Next", "", lambda: win.do("sub_next_line", key=False),
             "chevron_right"))
        self.line_next.setLayoutDirection(Qt.RightToLeft)      # the arrow after the word
        self._line_tips = {self.line_prev: ("Go to the previous subtitle line", "sub_prev_line"),
                           self.line_again: ("Play this line again", "sub_replay_line"),
                           self.line_next: ("Go to the next subtitle line", "sub_next_line")}
        lay.addLayout(row)
        self.line_list = QPushButton("All lines…")
        self.line_list.setToolTip("Every line of the subtitle file, with a search box. Click one to go there.")
        self.line_list.clicked.connect(lambda: win.do("sub_lines", key=False))
        lay.addWidget(self.line_list)
        lay.addWidget(section("Second subtitles"))
        self.second_combo = QComboBox()
        self.second_combo.setToolTip("Another subtitle file shown at the top of the picture, e.g. English "
                                     "at the bottom and Japanese at the top")
        self.second_combo.activated.connect(self._second_picked)
        lay.addWidget(self.second_combo)
        self.lines_note = muted("")
        lay.addWidget(self.lines_note)
        self.refresh_sub_lines()

    def refresh_sub_lines(self):
        e, win = self.engine, self.win
        has_file = bool(subtitle_file(e)) if e.current else False
        for b in (self.line_prev, self.line_again, self.line_next, self.line_list):
            b.setEnabled(has_file)
        for b, (tip, action) in self._line_tips.items():          # the keys as they are set now
            key = self.store.shortcut(action)
            b.setToolTip(f"{tip} ({key})" if key else tip)
        c = self.second_combo
        c.blockSignals(True)
        c.clear()
        c.addItem("Off", "")
        for p in win.second_sub_choices() if e.current else []:
            c.addItem(os.path.basename(p), p)
        if win.second_sub_path and c.findData(win.second_sub_path) < 0:
            c.addItem(os.path.basename(win.second_sub_path), win.second_sub_path)
        c.addItem("Choose a file…", CHOOSE_FILE)
        c.setCurrentIndex(max(0, c.findData(win.second_sub_path)))
        c.setEnabled(bool(e.current) and not is_url(e.current or ""))
        c.blockSignals(False)
        # only said when it matters: the buttons above are greyed out
        note = "" if not e.current or has_file else ("Lines need a subtitle file: add one, download one, or put "
                                                    "it next to the video. Subtitles inside the video can't be used.")
        self.lines_note.setText(note)
        self.lines_note.setVisible(bool(note))

    def _second_picked(self, i):
        path = self.second_combo.itemData(i)
        if path == CHOOSE_FILE:
            self.win.choose_second_subs()
        else:
            self.win.set_second_subs(path or "")
        self.refresh_sub_lines()

    # ================================================================ read aloud (#103)
    def _extras_read_aloud(self, lay):
        """Each line of the subtitle file said as it comes up, with the computer's own voices."""
        from .sidebar import ValueSlider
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

    # ================================================================ audio
    def _extras_audio(self, lay):
        lay.addWidget(section("Channels"))
        self.channels = ChipGroup([(label, k) for k, (label, _n) in CHANNELS.items()], cols=2, tips={
            "": "Normal: the sound as it is in the file.",
            "swap": "Swap left and right: for headphones worn the other way, or speakers wired the wrong way.",
            "left": "Left only: the left channel in both ears.",
            "right": "Right only: the right channel in both ears.",
            "mono": "Mono: everything in both ears, for one earbud or hearing on one side."})
        self.channels.select(self.store.setting("channels") or "")
        self.channels.picked.connect(self._channels_picked)
        lay.addWidget(self.channels)
        self.surround = QCheckBox("Surround sound for headphones")
        self.surround.setToolTip("Places 5.1 and 7.1 sound around you in headphones instead of mixing it flat. "
                                 "Changing it restarts what's playing at the same spot.")
        self.surround.setChecked(bool(self.store.setting("headphone_surround")))
        self.surround.toggled.connect(self._surround_toggled)
        lay.addWidget(self.surround)

        lay.addWidget(section("Pitch"))
        from .sidebar import ValueSlider
        self.pitch = ValueSlider(-MAX_PITCH, MAX_PITCH, 1, 0, semitones, nudge=1, reset=0)
        self._pitch_timer = QTimer(self)
        self._pitch_timer.setSingleShot(True)
        self._pitch_timer.setInterval(700)
        self._pitch_timer.timeout.connect(self._apply_pitch)
        self.pitch.changed.connect(lambda _v: self._pitch_timer.start())
        lay.addWidget(self.pitch)
        lay.addWidget(muted("Higher or lower without changing the speed, to sing along in your key. "
                            "Changing it restarts what's playing at the same spot."))

        lay.addWidget(section("Songs at the same loudness"))
        self.replay_gain = ChipGroup([(v, k) for k, v in REPLAY_GAIN.items()], cols=3, tips={
            "": "Off: songs play as loud as they were made.",
            "track": "Each song: every song at the same loudness, from its ReplayGain tag.",
            "album": "Each album: albums at the same loudness, keeping the quiet and loud songs in an album."})
        self.replay_gain.select(self.store.setting("replay_gain") or "")
        self.replay_gain.picked.connect(self._replay_gain_picked)
        lay.addWidget(self.replay_gain)
        lay.addWidget(muted("Uses the ReplayGain tags that music players and taggers write into songs."))

    def pick_channels(self, mode):
        """From the Audio menu: as if the chip was clicked."""
        self.channels.select(mode)
        self._channels_picked(mode)

    def _channels_picked(self, mode):
        restarted = self.engine.set_channels(mode)
        label = CHANNELS.get(mode, CHANNELS[""])[0]
        self.win.toast(f"Channels: {label}" + ("" if restarted or not self.engine.current or mode != "mono"
                                                else ", from the next file"))

    def _surround_toggled(self, on):
        self.engine.set_option_restart("headphone_surround", bool(on))
        self.win.toast("Headphone surround on" if on else "Headphone surround off")

    def _apply_pitch(self):
        v = self.pitch.value()
        if v != self.engine.pitch:
            self.engine.set_pitch(v)
            self.win.toast(f"Pitch: {semitones(v)}")

    def _replay_gain_picked(self, mode):
        self.engine.set_option_restart("replay_gain", mode)
        self.win.toast(f"Same loudness: {REPLAY_GAIN.get(mode, 'Off')}")

    # ================================================================ video
    def _extras_video(self, lay):
        lay.addWidget(section("Clean up the picture"))
        self.deband = QCheckBox("Smooth colour banding")
        self.deband.setToolTip("Smooths the steps in skies and dark gradients of old or heavily squeezed video")
        self.denoise = QCheckBox("Reduce noise")
        self.denoise.setToolTip("Calms grain and noise in old recordings and low-light video")
        for box, key in ((self.deband, "deband"), (self.denoise, "denoise")):
            box.setChecked(bool(self.store.setting(key)))
            box.toggled.connect(lambda on, k=key: self._clean_toggled(k, on))
            lay.addWidget(box)
        lay.addWidget(muted("Both use a little more of the computer's power. Changing them restarts the video "
                            "at the same spot."))

    def _clean_toggled(self, key, on):
        self.engine.set_option_restart(key, bool(on))
        name = "Smooth banding" if key == "deband" else "Reduce noise"
        self.win.toast(f"{name}: {'on' if on else 'off'}")

    # ================================================================ playback
    def _extras_after_ab(self, lay):
        row, (self.save_clip_btn, self.record_btn) = _buttons(
            ("Save as a clip", "Save the part between A and B as a video file in your Videos folder",
             lambda: self.win.do("save_clip", key=False)),
            ("Record stream", "Record the stream you're watching to your Videos folder",
             lambda: self.win.do("record", key=False)))
        lay.addLayout(row)
        self.refresh_record()

    def refresh_record(self):
        e, win = self.engine, self.win
        a, b = win.ab_loop
        self.save_clip_btn.setEnabled(bool(e.current) and not is_url(e.current or "") and a is not None
                                      and b is not None)
        recording = win.recorder.busy()
        self.record_btn.setText("Stop recording" if recording else "Record stream")
        self.record_btn.setEnabled(recording or (bool(e.current) and is_url(e.current or "")))

    def _extras_skips(self, lay):
        lay.addWidget(section("Skip intro and credits"))
        row, (self.intro_btn, self.credits_btn) = _buttons(
            ("Intro ends here", "Every file in this folder starts from this point",
             lambda: self.win.toast(self.win.set_show_skip("intro"))),
            ("Credits start here", "Every file in this folder ends this long before its end",
             lambda: self.win.toast(self.win.set_show_skip("credits"))))
        lay.addLayout(row)
        self.skips_label = muted("")
        lay.addWidget(self.skips_label)
        row2, (self.intro_clear, self.credits_clear) = _buttons(
            ("Don't skip the intro", "", lambda: self.win.toast(self.win.set_show_skip("intro", clear=True))),
            ("Don't skip the credits", "", lambda: self.win.toast(self.win.set_show_skip("credits", clear=True))))
        lay.addLayout(row2)
        self.refresh_skips()

    def refresh_skips(self):
        e = self.engine
        local = bool(e.current) and not is_url(e.current or "")
        intro, credits = self.win.show_skips()
        for b in (self.intro_btn, self.credits_btn):
            b.setEnabled(local)
        self.intro_clear.setVisible(bool(intro))
        self.credits_clear.setVisible(bool(credits))
        if not local:
            text = "Play an episode, then mark where its intro ends or its credits start. Every file in the " \
                   "folder is skipped the same way."
        elif not intro and not credits:
            text = "Nothing is skipped in this folder. Chapters called Opening or Intro get a Skip intro button."
        else:
            parts = []
            if intro:
                parts.append(f"starts at {fmt_time(intro)}")
            if credits:
                parts.append(f"skips the last {fmt_time(credits)}")
            text = "Every file in this folder " + " and ".join(parts) + "."
        self.skips_label.setText(text)

    def _extras_sleep(self, lay):
        self.sleep_action = QComboBox()
        for k in sleep_actions():
            self.sleep_action.addItem(f"Then: {then_text(k)}", k)
        i = self.sleep_action.findData(self.store.setting("sleep_action"))
        self.sleep_action.setCurrentIndex(max(0, i))
        self.sleep_action.setToolTip("What happens when the timer ends. Sleep and shut down wait 30 seconds, "
                                     "so you can cancel.")
        self.sleep_action.activated.connect(self._sleep_action_picked)
        lay.addWidget(self.sleep_action)
        self.sleep_fade = QCheckBox("Turn the sound down over the last minute")
        self.sleep_fade.setChecked(bool(self.store.setting("sleep_fade")))
        self.sleep_fade.toggled.connect(lambda on: self.store.set_setting("sleep_fade", bool(on)))
        lay.addWidget(self.sleep_fade)

    def _sleep_action_picked(self, i):
        self.store.set_setting("sleep_action", self.sleep_action.itemData(i))
        self.win._show_sleep_end_of_file()          # "At the end of this file: ..." says the new ending

    def set_sleep_text(self, text):
        self.sleep_label.setText(text)
        self.sleep_label.setVisible(bool(text))

    def extras_on_media(self):
        self.refresh_sub_lines()
        self.refresh_skips()
        self.refresh_record()
        self.pitch.set_value(self.engine.pitch)
