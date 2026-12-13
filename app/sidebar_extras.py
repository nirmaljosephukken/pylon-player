"""The settings panel's 1.9 parts: subtitle lines and a second subtitle file (Subtitles), sound channels,
pitch and song loudness (Audio), banding and noise (Video), skipping the intro and credits, saving a clip,
recording a stream and the sleep timer's ending (Playback)."""
import os

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QPushButton

from .engine import CHANNELS, MAX_PITCH, REPLAY_GAIN
from .sub_lines import subtitle_file
from .util import fmt_time, is_url
from .widgets import ChipGroup, muted, section
from .window_extras import sleep_actions

CHOOSE_FILE = "\x00choose"


def _buttons(*specs):
    row = QHBoxLayout()
    row.setSpacing(6)
    out = []
    for text, tip, fn in specs:
        b = QPushButton(text)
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
            ("◀ Previous", "Go to the previous subtitle line (Alt+Left)", lambda: win.do("sub_prev_line", key=False)),
            ("Again", "Play this line again (Alt+Down)", lambda: win.do("sub_replay_line", key=False)),
            ("Next ▶", "Go to the next subtitle line (Alt+Right)", lambda: win.do("sub_next_line", key=False)))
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
        if not e.current:
            self.lines_note.setText("")
        elif has_file:
            self.lines_note.setText("Lines come from the subtitle file. Subtitles inside the video can't be "
                                    "used for these.")
        else:
            self.lines_note.setText("These need a subtitle file: add one, download one, or put it next to "
                                    "the video.")

    def _second_picked(self, i):
        path = self.second_combo.itemData(i)
        if path == CHOOSE_FILE:
            self.win.choose_second_subs()
        else:
            self.win.set_second_subs(path or "")
        self.refresh_sub_lines()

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
        for k, label in sleep_actions().items():
            self.sleep_action.addItem(f"Then: {label.lower()}" if k != "pause" else "Then: pause", k)
        i = self.sleep_action.findData(self.store.setting("sleep_action"))
        self.sleep_action.setCurrentIndex(max(0, i))
        self.sleep_action.setToolTip("What happens when the timer ends. Sleep and shut down wait 30 seconds, "
                                     "so you can cancel.")
        self.sleep_action.activated.connect(
            lambda i: self.store.set_setting("sleep_action", self.sleep_action.itemData(i)))
        lay.addWidget(self.sleep_action)
        self.sleep_fade = QCheckBox("Turn the sound down over the last minute")
        self.sleep_fade.setChecked(bool(self.store.setting("sleep_fade")))
        self.sleep_fade.toggled.connect(lambda on: self.store.set_setting("sleep_fade", bool(on)))
        lay.addWidget(self.sleep_fade)

    def set_sleep_text(self, text):
        self.sleep_label.setText(text)
        self.sleep_label.setVisible(bool(text))

    def extras_on_media(self):
        self.refresh_sub_lines()
        self.refresh_skips()
        self.refresh_record()
        self.pitch.set_value(self.engine.pitch)
