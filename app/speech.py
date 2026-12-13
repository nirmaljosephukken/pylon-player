"""Read subtitles aloud (#103) with the voices the computer already has. Nothing is added to Pylon's
downloads and nothing has to be installed or allowed:

- Windows: the Speech API (SAPI 5) that comes with Windows, through its COM interface with ctypes. It
  speaks with the Windows voices (the ones in Settings > Time & language > Speech), also the newer
  "OneCore" ones where SAPI accepts them.
- macOS: the `say` command every Mac has, with the voices from System Settings > Accessibility > Spoken
  Content.
- Linux: `espeak-ng` or `espeak` if there is one, else `spd-say` (Speech Dispatcher, which most desktops
  have for their screen reader). Without any of them the option is greyed out and says why.

The speech engines only make sound; which subtitle line to say and when is SubtitleReader's job.
"""
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time

RATE_STEPS = (50, 75, 100, 125, 150, 175, 200)   # speaking speed, in % of the voice's normal speed
SPOKEN_EARLY_MS = 700       # after a jump, a line that began this recently is still said
CHARS_PER_SECOND = 15       # about how fast a voice reads at normal speed
MAX_BOOST = 1.8             # a long line with little time is read up to this much faster
SEEK_SLACK_MS = 1500        # the time moving this much more (or less) than expected counts as a jump
KEEP_SPEAKING_MS = 400      # a line is said only while it's on screen, give or take this much

_SOUND_TAG = re.compile(r"\[[^\]]*\]|\([A-Z][A-Z\s,'!?.-]*\)|♪[^♪]*♪?|[♪♫#]")
_SPEAKER = re.compile(r"^\s*[A-Z][A-Z0-9 .'-]{1,24}:\s+")
_ASS_TAG = re.compile(r"\{[^}]*\}")
_HTML_TAG = re.compile(r"<[^>]+>")


def clean_line(text: str, skip_sounds: bool = True) -> str:
    """What to say for one subtitle cue: no styling tags or line-break codes, no leading dialogue dashes,
    and with skip_sounds no sound descriptions ([door slams], (LAUGHS), ♪ music ♪) or speaker names
    in capitals (JOHN: ...), which hearing-impaired subtitles carry."""
    t = _HTML_TAG.sub("", _ASS_TAG.sub("", text or "")).replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
    if skip_sounds:
        t = _SOUND_TAG.sub(" ", t)
        t = _SPEAKER.sub("", t)
    t = re.sub(r"(^|(?<=[.!?…\"'])\s)[-–—]+\s*", r"\1", t.strip())   # "- Hi. - Hello." -> "Hi. Hello."
    t = re.sub(r"\s+", " ", t).strip(" -–—")
    return t if re.search(r"\w", t) else ""


def _clean_env():
    """The environment for a speech program: without the AppImage's own libraries, which a system
    program must not load."""
    env = dict(os.environ)
    appdir = env.get("APPDIR")
    if appdir and env.get("LD_LIBRARY_PATH"):
        keep = [p for p in env["LD_LIBRARY_PATH"].split(":") if p and not p.startswith(appdir)]
        if keep:
            env["LD_LIBRARY_PATH"] = ":".join(keep)
        else:
            env.pop("LD_LIBRARY_PATH")
    for k in ("PYTHONHOME", "PYTHONPATH", "QT_PLUGIN_PATH"):
        env.pop(k, None)
    return env


class Voice:
    """A speech engine. speak() interrupts whatever it's saying, so the voice never falls behind."""
    name = ""
    reason = ""                  # why it can't speak, shown under the greyed-out option

    def __init__(self):
        self.rate = 100          # % of normal speed
        self.volume = 100        # 0 to 100
        self.voice = ""

    def available(self) -> bool:
        return not self.reason

    def voices(self) -> list[tuple[str, str]]:
        """(id, name shown) for each voice; the first entry, "", is the computer's default voice."""
        return [("", "Default voice")]

    def set_voice(self, vid: str):
        self.voice = vid or ""

    def set_rate(self, pct: int):
        self.rate = max(RATE_STEPS[0], min(RATE_STEPS[-1], int(pct)))

    def set_volume(self, v: int):
        self.volume = max(0, min(100, int(v)))

    def line_rate(self, boost: float = 1.0) -> int:
        """The speed for one line: the speed picked, sped up for a long line that has little time."""
        return max(RATE_STEPS[0], min(300, round(self.rate * max(1.0, boost))))

    def speak(self, text: str, boost: float = 1.0):
        raise NotImplementedError

    def stop(self):
        pass

    def pause(self):
        self.stop()

    def resume(self):
        pass

    def close(self):
        self.stop()


class NoVoice(Voice):
    def __init__(self, reason: str):
        super().__init__()
        self.reason = reason

    def voices(self):
        return []

    def speak(self, text, boost=1.0):
        pass


# ---------------------------------------------------------------------------------------------- Windows
class SapiVoice(Voice):
    """Windows' own speech (SAPI 5) through COM, with ctypes: ISpVoice from sapi.h. Everything runs on
    the window's thread (Qt sets it up as a COM single-threaded apartment); Speak with SPF_ASYNC returns
    at once and SAPI speaks on its own thread."""
    name = "Windows speech"
    CLSID_SpVoice = "{96749377-3391-11D2-9EE3-00C04F797396}"
    IID_ISpVoice = "{6C44DF74-72B9-4992-A1EC-EF996E0422D4}"
    CLSID_SpObjectToken = "{EF411752-3736-4CB4-9C8C-8EF4CCB58EFE}"
    IID_ISpObjectToken = "{14056589-E16C-11D2-BB90-00C04F8EE6C0}"
    # vtable slots: IUnknown 0-2, ISpNotifySource 3-9, ISpEventSource 10-12, then ISpVoice's own
    RELEASE, PAUSE, RESUME, SET_VOICE, SPEAK, SET_RATE, SET_VOLUME, WAIT = 2, 16, 17, 18, 20, 28, 30, 32
    SET_ID = 15            # ISpObjectToken::SetId (IUnknown 0-2, ISpDataKey 3-14)
    SPF_ASYNC, SPF_PURGEBEFORESPEAK, SPF_IS_NOT_XML = 1, 2, 16
    TOKENS = (r"SOFTWARE\Microsoft\Speech\Voices\Tokens", r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens")

    def __init__(self):
        super().__init__()
        import ctypes
        import uuid
        self.ct = ctypes
        self.ptr = ctypes.c_void_p()
        self.token = None
        self._paused = False
        self._applied = (None, None)
        self._uuid = uuid
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoInitializeEx(None, 2)                   # already done by Qt: S_FALSE or RPC_E_CHANGED_MODE
        self.ole32 = ole32
        hr = ole32.CoCreateInstance(ctypes.byref(self._guid(self.CLSID_SpVoice)), None, 1,
                                    ctypes.byref(self._guid(self.IID_ISpVoice)), ctypes.byref(self.ptr))
        if hr < 0 or not self.ptr.value:
            self.ptr = None
            self.reason = "Windows speech isn't working on this PC"

    def _guid(self, s):
        ct = self.ct

        class GUID(ct.Structure):
            _fields_ = [("data", ct.c_ubyte * 16)]
        g = GUID()
        ct.memmove(ct.byref(g), self._uuid.UUID(s).bytes_le, 16)
        return g

    def _call(self, obj, slot, argtypes, *args) -> int:
        ct = self.ct
        vtbl = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
        fn = ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *argtypes)(vtbl[slot])
        return fn(obj, *args)

    def voices(self):
        import winreg
        out, seen = [("", "Default voice")], set()
        for path in self.TOKENS:
            try:
                key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
            except OSError:
                continue
            with key:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(key, i)
                    except OSError:
                        break
                    i += 1
                    try:
                        name = winreg.QueryValue(key, sub) or sub
                    except OSError:
                        name = sub
                    short = name.replace(" Desktop", "")
                    if short not in seen:
                        seen.add(short)
                        out.append((rf"HKEY_LOCAL_MACHINE\{path}\{sub}", short))
        return out

    def _apply(self, boost=1.0):
        """Hand SAPI the voice, speed and volume picked, when they changed."""
        ct = self.ct
        if self._applied[0] != self.voice:
            token = ct.c_void_p()
            ok = False
            if self.voice:
                hr = self.ole32.CoCreateInstance(ct.byref(self._guid(self.CLSID_SpObjectToken)), None, 1,
                                                 ct.byref(self._guid(self.IID_ISpObjectToken)), ct.byref(token))
                if hr >= 0 and token.value:
                    ok = self._call(token, self.SET_ID, (ct.c_wchar_p, ct.c_wchar_p, ct.c_int),
                                    None, self.voice, 0) >= 0
                    ok = ok and self._call(self.ptr, self.SET_VOICE, (ct.c_void_p,), token) >= 0
            if not ok:
                self._call(self.ptr, self.SET_VOICE, (ct.c_void_p,), None)    # the default voice
            if token.value:
                self._call(token, self.RELEASE, ())
            self._applied = (self.voice, self._applied[1])
        settings = (self.line_rate(boost), self.volume)
        if self._applied[1] != settings:
            # SAPI's rate goes from -10 (a third of normal speed) to 10 (three times)
            self._call(self.ptr, self.SET_RATE, (ct.c_long,), sapi_rate(settings[0]))
            self._call(self.ptr, self.SET_VOLUME, (ct.c_ushort,), self.volume)
            self._applied = (self._applied[0], settings)

    def speak(self, text, boost=1.0, wait=False):
        if not self.ptr:
            return
        self._apply(boost)
        if self._paused:
            self._call(self.ptr, self.RESUME, ())
            self._paused = False
        flags = self.SPF_PURGEBEFORESPEAK | self.SPF_IS_NOT_XML | (0 if wait else self.SPF_ASYNC)
        return self._call(self.ptr, self.SPEAK, (self.ct.c_wchar_p, self.ct.c_ulong, self.ct.c_void_p),
                          text, flags, None)

    def stop(self):
        if self.ptr:
            if self._paused:
                self._call(self.ptr, self.RESUME, ())
                self._paused = False
            # Speaking nothing (NULL) with "purge before speak" ends what it's saying
            self._call(self.ptr, self.SPEAK, (self.ct.c_wchar_p, self.ct.c_ulong, self.ct.c_void_p),
                       None, self.SPF_PURGEBEFORESPEAK | self.SPF_ASYNC, None)

    def pause(self):
        if self.ptr and not self._paused:
            self._call(self.ptr, self.PAUSE, ())
            self._paused = True

    def resume(self):
        if self.ptr and self._paused:
            self._call(self.ptr, self.RESUME, ())
            self._paused = False

    def close(self):
        if self.ptr:
            self.stop()
            self._call(self.ptr, self.RELEASE, ())
            self.ptr = None


def sapi_rate(pct: int) -> int:
    """SAPI's -10..10 speed for a % of normal speed (10 steps make it three times as fast)."""
    return max(-10, min(10, round(10 * math.log(pct / 100) / math.log(3))))


# ---------------------------------------------------------------------------------------------- programs
class ProgramVoice(Voice):
    """A speech program run once per line (say on a Mac, espeak-ng or spd-say on Linux). A new line ends
    the program saying the last one; pausing stops the program where it is and carries on after."""

    def __init__(self, program: str):
        super().__init__()
        self.program = program
        self.proc = None
        self._voices = None

    def command(self, text: str, rate: int) -> list[str]:
        raise NotImplementedError

    def speak(self, text, boost=1.0):
        self.stop()
        if not text:
            return
        try:
            self.proc = subprocess.Popen(self.command(text, self.line_rate(boost)), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, env=_clean_env(), start_new_session=True)
        except OSError:
            self.proc = None

    def speaking(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _signal(self, sig):
        if self.speaking():
            try:
                os.killpg(self.proc.pid, sig)
            except (OSError, AttributeError):
                try:
                    self.proc.send_signal(sig)
                except OSError:
                    pass

    def stop(self):
        if self.speaking():
            self._signal(signal.SIGCONT)
            self._signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self._signal(signal.SIGKILL)
        self.proc = None

    def pause(self):
        self._signal(signal.SIGSTOP)

    def resume(self):
        self._signal(signal.SIGCONT)

    def _list(self, args, parse):
        if self._voices is None:
            self._voices = [("", "Default voice")]
            try:
                out = subprocess.run([self.program, *args], capture_output=True, text=True, timeout=5,
                                     env=_clean_env()).stdout
                self._voices += parse(out)
            except (OSError, subprocess.SubprocessError):
                pass
        return self._voices


class SayVoice(ProgramVoice):
    name = "macOS speech"

    def command(self, text, rate):
        cmd = [self.program, "-r", str(round(185 * rate / 100))]
        if self.voice:
            cmd += ["-v", self.voice]
        # say has no volume switch, but takes an embedded volume command
        return cmd + ["--", f"[[volm {self.volume / 100:.2f}]] {text}"]

    def voices(self):
        def parse(out):
            found = []
            for line in out.splitlines():
                m = re.match(r"^(.+?)\s+([a-z]{2,3}_[A-Za-z0-9]+)\s+#", line)
                if m:
                    found.append((m.group(1).strip(), f"{m.group(1).strip()} ({m.group(2)})"))
            return found
        return self._list(["-v", "?"], parse)


class EspeakVoice(ProgramVoice):
    name = "eSpeak"

    def command(self, text, rate):
        cmd = [self.program, "-s", str(round(175 * rate / 100)), "-a", str(round(self.volume * 2))]
        if self.voice:
            cmd += ["-v", self.voice]
        return cmd + ["--", text]

    def voices(self):
        def parse(out):
            found = []
            for line in out.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4 and parts[0].isdigit():
                    found.append((parts[1], f"{parts[3].replace('_', ' ')} ({parts[1]})"))
            return found
        return self._list(["--voices"], parse)


class SpdVoice(ProgramVoice):
    """Speech Dispatcher's spd-say. Lines go as "text" messages, which a newer one interrupts."""
    name = "Speech Dispatcher"

    def command(self, text, rate):
        cmd = [self.program, "-w", "-P", "text",
               "-r", str(max(-100, min(100, round(100 * math.log(rate / 100) / math.log(3))))),
               "-i", str(self.volume * 2 - 100)]
        if self.voice:
            cmd += ["-l", self.voice]
        return cmd + ["--", text]

    def voices(self):
        def parse(out):
            langs = []
            for line in out.splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 2 and re.match(r"^[a-z]{2,3}(-[A-Za-z0-9]+)?$", parts[1]) and parts[1] not in langs:
                    langs.append(parts[1])
            return [(lang, lang) for lang in sorted(langs)]
        return self._list(["-L"], parse)

    def pause(self):
        self.stop()         # a stopped spd-say client may leave Speech Dispatcher mid-line; start afresh


def make_voice() -> Voice:
    """The speech engine for this computer, or a NoVoice saying why there isn't one."""
    try:
        if sys.platform == "win32":
            return SapiVoice()
        if sys.platform == "darwin":
            say = shutil.which("say") or ("/usr/bin/say" if os.path.exists("/usr/bin/say") else "")
            return SayVoice(say) if say else NoVoice("This Mac has no say command")
        for prog, cls in (("espeak-ng", EspeakVoice), ("espeak", EspeakVoice), ("spd-say", SpdVoice)):
            path = shutil.which(prog)
            if path:
                return cls(path)
        return NoVoice("Needs a speech program: install espeak-ng or speech-dispatcher from your "
                       "software centre, then restart Pylon")
    except Exception:
        return NoVoice("Speech isn't working on this computer")


# ---------------------------------------------------------------------------------------------- timing
class SubtitleReader:
    """Says each subtitle line as it comes up, following the playback time: jumps, pauses, speed changes
    and the subtitle delay. It works from the whole subtitle file, not from what's on screen, so every
    line is said once, when it starts, even when two start together or the picture is hidden.

    update() is called a few times a second with VLC's time. VLC's time moves in steps, so between them
    the reader counts on from the clock, at the playing speed."""

    def __init__(self, voice: Voice, clock=time.monotonic):
        self.voice = voice
        self.clock = clock
        self.cues: list[tuple[int, int, str]] = []
        self.skip_sounds = True
        self.delay = 0
        self.next = 0               # the first cue not said yet
        self.last_t = None          # the time last update() worked out, and when
        self.last_at = 0.0
        self._vlc_t = None
        self._vlc_at = 0.0
        self.paused = False
        self.said = []              # (time, text) of what it said, newest last (for checks), at most 50

    def set_cues(self, cues):
        # by time; lines that start together stay in the file's order
        self.cues = sorted(((int(a), int(b), t) for a, b, t in cues or ()), key=lambda c: c[:2])
        self.voice.stop()
        self.last_t = None
        self.next = 0

    def set_delay(self, ms: int):
        """The subtitle delay changed: lines are said that much later. Carry on from where the time is."""
        if int(ms) != self.delay:
            self.delay = int(ms)
            self.last_t = None

    def _seek_to(self, t):
        """Pick up after a jump: the next line is the first one that starts from a moment ago."""
        lo, hi = 0, len(self.cues)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.cues[mid][0] + self.delay < t - SPOKEN_EARLY_MS:
                lo = mid + 1
            else:
                hi = mid
        self.next = lo

    def now(self, vlc_ms: int, rate: float) -> int:
        """VLC's time, counted on from the clock while VLC's own number hasn't moved."""
        at = self.clock()
        if vlc_ms != self._vlc_t:
            self._vlc_t, self._vlc_at = vlc_ms, at
            return vlc_ms
        return int(vlc_ms + min(1000.0, (at - self._vlc_at) * 1000 * rate))

    def update(self, vlc_ms: int, playing: bool, rate: float = 1.0):
        if not playing:
            if not self.paused:
                self.paused = True
                self.voice.pause()
            self._vlc_t = None
            return
        t = self.now(int(vlc_ms), rate)
        at = self.clock()
        if self.paused:
            # Playing again: the time stood still meanwhile, so a jump made while paused still shows
            self.paused = False
            self.last_at = at
            self.voice.resume()
        if self.last_t is None:
            self._seek_to(t)
        else:
            expected = self.last_t + (at - self.last_at) * 1000 * rate
            if t < self.last_t - 300 or abs(t - expected) > SEEK_SLACK_MS * max(1.0, rate):
                self.voice.stop()       # a jump: what it was saying belongs somewhere else
                self._seek_to(t)
        self.last_t, self.last_at = t, at
        lines, until = [], 0
        while self.next < len(self.cues) and self.cues[self.next][0] + self.delay <= t:
            start, end, text = self.cues[self.next]
            self.next += 1
            if end + self.delay + KEEP_SPEAKING_MS >= t:       # still on screen
                line = clean_line(text, self.skip_sounds)
                if line:
                    lines.append(line)
                    until = max(until, end + self.delay)
        if lines:
            text = " ".join(lines)
            self.voice.speak(text, self.boost(text, t, until, rate))
            self.said.append((t, text))
            del self.said[:-50]

    def boost(self, text: str, t: int, until: int, rate: float) -> float:
        """How much faster to read a line so it's done before the next one starts (which would cut it
        off), or by the time it leaves the screen, whichever is later. Up to MAX_BOOST."""
        if self.next < len(self.cues):
            until = max(until, self.cues[self.next][0] + self.delay)
        room = (until - t) / max(0.25, rate)          # real milliseconds until then
        need = len(text) / CHARS_PER_SECOND * 1000 * 100 / max(1, self.voice.rate)
        if room <= 0 or need <= room:
            return 1.0
        return min(MAX_BOOST, need / room)

    def stop(self):
        self.voice.stop()
        self.last_t = None
        self._vlc_t = None
        self.paused = False
