"""Read subtitles aloud (#103): the subtitle file Pylon has for the video (one added, downloaded from
OpenSubtitles, or found next to it) is read from start to end and each line is said as it comes up,
with the computer's own voices (see speech.py). Subtitles inside the video file can't be read: libVLC 3
never hands their text to the app."""
import os

from PySide6.QtCore import QObject, QTimer, Signal

from .speech import SubtitleReader, make_voice
from .util import find_subtitle_candidates, is_url, match_subtitle, parse_subtitles

TICK_MS = 100


class ReadAloud(QObject):
    changed = Signal()          # the files to read from, or the one picked, changed

    def __init__(self, win):
        super().__init__(win)
        self.win, self.engine, self.store = win, win.engine, win.store
        self._voice = None
        self.reader = None
        self.files: list[str] = []
        self.source = ""            # the subtitle file being read
        self._for = None            # the video the file list belongs to
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)

    # ------------------------------------------------------------------ the voice
    @property
    def voice(self):
        """The speech engine, made the first time it's needed."""
        if self._voice is None:
            self._voice = make_voice()
            self._voice.set_voice(self.store.setting("read_aloud_voice") or "")
            self._voice.set_rate(self.store.setting("read_aloud_rate") or 100)
            self._voice.set_volume(self.store.setting("read_aloud_volume"))
            self.reader = SubtitleReader(self._voice)
            self.reader.skip_sounds = bool(self.store.setting("read_aloud_skip_sounds"))
            if self.source:
                self.reader.set_cues(parse_subtitles(self.source))
        return self._voice

    def available(self) -> bool:
        return self.voice.available()

    def reason(self) -> str:
        return self.voice.reason

    def set_voice(self, vid):
        self.store.set_setting("read_aloud_voice", vid or "")
        self.voice.set_voice(vid or "")

    def set_rate(self, pct):
        self.store.set_setting("read_aloud_rate", int(pct))
        self.voice.set_rate(pct)

    def set_volume(self, v):
        self.store.set_setting("read_aloud_volume", int(v))
        self.voice.set_volume(v)

    def set_skip_sounds(self, on):
        self.store.set_setting("read_aloud_skip_sounds", bool(on))
        self.voice                  # noqa: B018 - makes the reader
        self.reader.skip_sounds = bool(on)

    # ------------------------------------------------------------------ on and off
    def on(self) -> bool:
        return bool(self.store.setting("read_aloud"))

    def set_on(self, on: bool) -> str:
        """Turn reading aloud on or off; returns what the toast says."""
        on = bool(on)
        if on and not self.available():
            self.store.set_setting("read_aloud", False)
            self.changed.emit()
            return f"Read aloud: {self.reason()}"
        self.store.set_setting("read_aloud", on)
        self.refresh()
        self.changed.emit()
        if not on:
            return "Read aloud: off"
        if not self.source:
            return "Read aloud: on, but this video has no subtitle file to read"
        return f"Read aloud: reading {os.path.basename(self.source)}"

    # ------------------------------------------------------------------ which file
    def refresh(self):
        """Work out which subtitle files the video has, and start or stop reading. Called when a video
        opens, when subtitles are added or downloaded, and when the setting changes."""
        e = self.engine
        cur = e.current
        files = []
        if cur and not is_url(cur):
            found = match_subtitle(cur, find_subtitle_candidates(cur), "starts")
            if found:
                files.append(found)        # the one VLC loads by itself, with the same name
        files += [p for p in e.extra_subs if p not in files and not is_url(p)]
        files = [p for p in files if os.path.isfile(p)]
        new_video = cur != self._for
        self._for = cur
        source = self.source
        if new_video or source not in files:
            source = e.extra_subs[-1] if e.extra_subs and e.extra_subs[-1] in files else (files[0] if files else "")
        elif files != self.files and files and files[-1] not in self.files:
            source = files[-1]              # a subtitle file just added or downloaded is read from now on
        self.files = files
        if source != self.source or new_video:
            self._use(source)
        self._run()
        self.changed.emit()

    def pick(self, path: str):
        if path in self.files and path != self.source:
            self._use(path)
            self.changed.emit()

    def _use(self, path):
        self.source = path or ""
        if self.reader is not None:
            self.reader.set_cues(parse_subtitles(self.source) if self.source else [])

    def _run(self):
        active = self.on() and bool(self.source) and bool(self.engine.current)
        if active and self.available():
            if not self.timer.isActive():
                self.reader.stop()
                self.timer.start()
        else:
            self.timer.stop()
            if self.reader is not None:
                self.reader.stop()

    def tick(self):
        e = self.engine
        if not e.ok or not e.current or not self.reader:
            return
        self.reader.set_delay(e.live["sub_delay"])
        self.reader.update(e.time(), e.is_playing(), e.rate())

    def close(self):
        self.timer.stop()
        if self._voice is not None:
            self._voice.close()
