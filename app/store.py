"""JSON persistence in the per-OS data folder (see data_dir)."""
import json
import os
import sys
import time

from PySide6.QtCore import QObject, QTimer, Signal

from .paths import data_dir
from .util import display_name, is_audio, is_media, is_url

MAX_VOLUMES = (85, 100, 125, 150, 200)   # the volume limits Preferences offers (#47, #89)
START_VOLUMES = (0, 30, 50, 70, 85, 100)  # "Volume when Pylon starts": 0 = the volume it had when it closed
NETWORK_BUFFERS = (1, 3, 5, 10, 30, 60)   # "Network buffer" in seconds (#95); VLC allows up to 60
STREAM_HEIGHTS = (0, 1080, 720, 480)      # "Highest stream quality": 0 = no limit (#94)

# What the queue does when an item ends (#48), in the order the queue button cycles through them:
# key -> (short name, what it does, icon)
QUEUE_MODES = {
    "none": ("Stop", "Stop when this item ends", "mode_stop"),
    "shuffle": ("Shuffle", "Shuffle: play the queue in random order", "shuffle"),
    "next": ("In order", "Play the queue in order", "mode_next"),
    "loop": ("Loop", "Loop: play this item again and again", "repeat_one"),
}

# Home screen sections (#53): key -> (title, setting that shows it), in their default order.
HOME_SECTIONS = {
    "continue": ("Continue watching", "home_continue"),
    "recent": ("Recently played", "home_recent"),
    "library": ("Your library", "home_library"),
    "playlists": ("Playlists", "home_playlists"),
    "music": ("Music", "home_music"),
    "streams": ("Streams", "home_streams"),
}

# Picture shapes for the aspect ratio and crop rows (#62): VLC's classic list plus 21:9,
# the usual ones first, then wider, square last. key -> (label, VLC value).
# Preferences > Playback picks which ones the rows show.
RATIOS = {
    "16:9": ("16:9", "16:9"),
    "16:10": ("16:10", "16:10"),
    "4:3": ("4:3", "4:3"),
    "5:4": ("5:4", "5:4"),
    "5:3": ("5:3", "5:3"),
    "1.85:1": ("1.85:1", "185:100"),
    "2.21:1": ("2.21:1", "221:100"),
    "21:9": ("21:9", "21:9"),
    "2.35:1": ("2.35:1", "235:100"),
    "2.39:1": ("2.39:1", "239:100"),
    "1:1": ("1:1", "1:1"),
}


# Crop values beyond a plain ratio (#100). "auto" cuts off black bars that are part of the picture itself;
# "fill" crops the picture to the shape of the window, so it fills it with no bars. A ratio or "fill" can
# come after the black bars are cut off, written "auto+16:10" or "auto+fill": what's left of the picture
# once the bars are gone is then cut to that shape (the crop chain asked for in #100).
AUTO_CROP = "auto"
FILL_CROP = "fill"
CHAIN = "+"


def split_crop(value: str) -> tuple[bool, str]:
    """(cut off black bars first, the shape to crop to: a ratio, "fill" or "") for a crop value."""
    value = value or ""
    if value == AUTO_CROP:
        return True, ""
    if value.startswith(AUTO_CROP + CHAIN):
        return True, value[len(AUTO_CROP + CHAIN):]
    return False, value


def join_crop(bars: bool, shape: str) -> str:
    """The crop value for black bars cut off (or not), then cropped to shape."""
    if not bars:
        return shape or ""
    return AUTO_CROP + CHAIN + shape if shape else AUTO_CROP


def ratio_label(value: str) -> str:
    """The name shown for an aspect ratio or crop value, e.g. 2.21:1 for VLC's 221:100."""
    bars, shape = split_crop(value)
    if bars:                            # the auto crop (#100), maybe followed by a shape
        return f"{ratio_label(shape)} after the black bars" if shape else "Auto"
    if value == FILL_CROP:
        return "Fill window"
    return next((label for label, v in RATIOS.values() if v == value), value)


DEFAULT_SHORTCUTS = {
    "play_pause": ("Play / pause", "Space"),
    "seek_fwd": ("Jump forward (10 s, or as set in Preferences)", "Right"),
    "seek_back": ("Jump back (10 s, or as set in Preferences)", "Left"),
    "seek_fwd_long": ("Long jump forward (1 min, or as set)", "Ctrl+Right"),
    "seek_back_long": ("Long jump back (1 min, or as set)", "Ctrl+Left"),
    "frame_next": ("Next frame", "E"),
    "frame_prev": ("Previous frame", "Shift+E"),
    "vol_up": ("Volume up", "Up"),
    "vol_down": ("Volume down", "Down"),
    "mute": ("Mute", "M"),
    "next": ("Next in queue", "N"),
    "prev": ("Previous in queue", "P"),
    "fullscreen": ("Fullscreen", "F"),
    "fullscreen_enter": ("Fullscreen (second key)", "Return"),
    "exit_fullscreen": ("Leave fullscreen", "Esc"),
    "pip": ("Picture in picture", "Ctrl+P"),
    "hide_ui": ("Hide the interface", "H"),
    "speed_up": ("Faster", "]"),
    "speed_down": ("Slower", "["),
    "speed_reset": ("Normal speed", "="),
    "sub_delay_plus": ("Subtitles later (+50 ms)", "J"),
    "sub_delay_minus": ("Subtitles earlier (-50 ms)", "G"),
    "audio_delay_plus": ("Audio later (+50 ms)", "K"),
    "audio_delay_minus": ("Audio earlier (-50 ms)", "Shift+K"),
    "cycle_sub": ("Next subtitle track", "V"),
    "cycle_audio": ("Next audio track", "B"),
    "cycle_aspect": ("Next aspect ratio", "A"),       # same keys as VLC (#56)
    "cycle_crop": ("Next crop", "C"),
    "ab_loop": ("Repeat a part (A–B): set start, end, off", "L"),
    "bookmark": ("Add bookmark", "Ctrl+B"),
    "library": ("Show or hide library panel", "Ctrl+L"),
    "sidebar": ("Show or hide settings panel", "Ctrl+T"),
    "queue": ("Show queue", "Ctrl+Q"),
    "panels": ("Show or hide both side panels", "Ctrl+Shift+L"),
    "zoom_in": ("Zoom in", "Ctrl+="),
    "zoom_out": ("Zoom out", "Ctrl+-"),
    "zoom_reset": ("Reset zoom", "Ctrl+0"),
    "open_file": ("Open file", "Ctrl+O"),
    "open_folder": ("Open folder", "Ctrl+F"),
    "open_stream": ("Open network stream", "Ctrl+N"),
    "snapshot": ("Take a snapshot", "Shift+S"),
    "shortcuts": ("Show keyboard shortcuts", "F1"),
    "preferences": ("Open Preferences", "Ctrl+,"),
    "stop": ("Stop", "S"),
    "close_media": ("Close the video and go home", "Ctrl+W"),   # #61
    "hold_fast": ("Hold for 2× speed", "Shift+Space"),
    "go_to_time": ("Type a time to jump to", "Ctrl+G"),
    "night_mode": ("Night mode (even out loud and quiet)", "Shift+N"),
    "download_subs": ("Download subtitles (OpenSubtitles.com)", "Shift+D"),
    "minimize": ("Minimize the window", ""),                 # #93
    "quit": ("Quit Pylon", ""),
    "audio_only": ("Audio only (no picture)", ""),          # #95
    "read_aloud": ("Read subtitles aloud on or off", "Shift+R"),   # #103
    "sub_prev_line": ("Previous subtitle line", "Alt+Left"),
    "sub_next_line": ("Next subtitle line", "Alt+Right"),
    "sub_replay_line": ("Play this subtitle line again", "Alt+Down"),
    "sub_lines": ("List of subtitle lines", ""),
    "second_subs": ("Second subtitles on or off", ""),
    "skip_intro": ("Skip the intro", ""),
    "copy_frame": ("Copy the picture", "Ctrl+Shift+C"),
    "save_clip": ("Save the repeated part (A–B) as a clip", ""),
    "record": ("Record the stream on or off", ""),
    "trash": ("Move this file to the Recycle Bin (Trash)", ""),
    "window_fit": ("Window size to the video", ""),
    "thumb_sheet": ("Save a thumbnail sheet of the video", ""),
    "year_recap": ("Your year in Pylon", ""),
}

DEFAULT_SETTINGS = {
    "custom_palette": [],
    "eq_custom": None,            # the user's own 10-band equalizer curve (#38)
    "library_startup_tab": "library",
    "settings_startup_tab": "subtitles",
    "library_last_tab": "library",
    "settings_last_tab": "subtitles",
    "library_sort": "name",
    "mouse_single": "play_pause",
    "mouse_double": "fullscreen",
    "mouse_middle": "none",
    "mouse_back": "none",
    "mouse_forward": "none",
    "mouse_right": "menu",      # right-click on the video: "menu" opens the menu, or any action above (#93)
    "accent": "#FF8800",
    "sub_match": "episode",
    "prev_restarts": True,      # Previous first goes back to the start when a file is past 3 s (#64)
    "aspect_choices": ["16:9", "16:10", "4:3", "21:9", "2.35:1", "1:1"],    # shown in the Video tab (#62)
    "crop_choices": ["16:9", "16:10", "4:3", "2.21:1", "2.39:1", "1:1"],
    "crop_bars_first": False,   # a crop ratio or Fill first cuts off black bars baked into the picture (#100)
    "binge": True,              # play the next file in the folder when one ends
    "resume": "ask",            # ask | always | never
    "osd_shortcuts": True,      # show which key was pressed in on-screen messages
    "hide_delay_ms": 1600,
    "volume": 80,
    "max_volume": 125,          # 85, 100, 125, 150 or 200 (#47, #89)
    "queue_mode": "next",       # mode the queue button starts in: none | shuffle | next | loop (#48)
    "repeat_queue": False,      # start the queue again when it reaches the end
    "remember_history": True,
    "home_continue": True,
    "home_recent": True,
    "home_playlists": True,
    "home_library": True,
    "home_music": True,
    "home_streams": True,
    "home_order": [],           # home section order, empty = the default (#53)
    "simple_queue_names": False,
    "sub_lang": "",             # preferred subtitle language, e.g. "eng"
    "audio_lang": "",
    "hw_decoding": True,
    "battery_saver": False,     # lighter software decoding: skip H.264's loop filter, fast decoding (#97)
    "audio_only": False,        # play the sound only, without decoding the picture (#95)
    "network_buffer": 1,        # seconds of a stream VLC keeps ahead (#95); 1 is VLC's own default
    "max_stream_height": 0,     # highest picture an adaptive (HLS/DASH) stream may pick; 0 = no limit (#94)
    "vlc_extra_args": "",       # extra VLC options typed in Preferences, like PYLON_VLC_ARGS (#95)
    "music_skip_folders": [],   # folders left out of the music scan (#96)
    "visualizer": "",           # picture to show while sound with no video plays, see engine.VISUALIZERS (#85)
    "trim_silence": False,      # skip silence at the start and end of songs (#86)
    "night_mode": False,        # even out loud and quiet parts with VLC's compressor (#89)
    "start_volume": 0,          # volume each time Pylon starts; 0 = the volume it had when it closed
    "media_controls": True,     # media keys and the system's media controls (Windows overlay, MPRIS)
    "opensubtitles_key": "",    # OpenSubtitles.com API key for downloading subtitles in Pylon
    "opensubtitles_user": "",   # optional OpenSubtitles.com account, for a higher daily download limit
    "opensubtitles_password": "",
    "read_aloud": False,        # read subtitle lines aloud with the computer's voices (#103)
    "read_aloud_voice": "",     # "" = the computer's default voice
    "read_aloud_rate": 100,     # % of the voice's normal speed
    "read_aloud_volume": 100,
    "read_aloud_skip_sounds": True,   # leave out [door slams], ♪ music ♪ and speaker names
    "lyrics": True,             # show synced .lrc lyrics next to a song when there are some
    "channels": "",             # sound channels: "" normal, swap, left, right or mono (engine.CHANNELS)
    "headphone_surround": False,   # surround sound placed around you in headphones
    "replay_gain": "",          # songs (track) or albums (album) at the same loudness; "" = off
    "deband": False,            # smooth colour banding (VLC's gradfun filter)
    "denoise": False,           # reduce noise (VLC's hqdn3d filter)
    "sleep_action": "pause",    # what the sleep timer does: pause, quit, sleep or shutdown
    "sleep_fade": True,         # turn the sound down over the last minute before the sleep timer ends
    "fit_window": False,
    "auto_trash": "",           # a file that plays to the end goes to the Recycle Bin: "", "videos" or "all" (#107)
    "pause_minimized": False,   # pause a video while the window is minimized, and carry on when it's back
    "on_top": "never",          # keep the window above other apps: never, always, or while a video plays
    "jump_short": 10,           # seconds the Left and Right keys jump
    "jump_long": 60,            # seconds Ctrl+Left and Ctrl+Right jump
    "sheet_grid": "4x4",        # thumbnail sheet: columns x rows (thumb_sheet.SHEET_GRIDS)
    "holiday_snow": True,
    "pip_width": 480,           # picture in picture (the mini player): 320, 480 or 640 wide
    "pip_progress": True,       # a thin progress line along its bottom edge, always shown       # light snow over the Home screen from 1 December to 6 January        # size the window to each new video (not maximized or full screen)
    "fullscreen_screen": "",    # the screen full screen goes to, by name; "" = the one the window is on
    "rtx_upscale": False,              # Windows: VLC's Super Resolution upscaling (#42)
    "sub_site_star": "",        # preferred subtitle site, starred in Find online; "" = none (#54)
    "onboarded": False,
    "vlc_dir": "",
    "desktop_entry": "",
    "seek_previews": True,      # preview pictures when hovering the seek bar
    "accurate_previews": False, # a preview for every second, and only ones that match the pointer (#100)
    "seek_waveform": "audio",   # waveform in the seek bar: "audio" (songs), "all" (videos too) or "off"
    "theme": "dark",            # dark | black | warm | midnight | custom
    "theme_tint": "",           # colour for the custom theme
    "animate_panels": True,     # the library and settings panels slide in and out (#54, #63)
    "pin_controls": False,      # keep the bars shown (and the video clear of them) outside fullscreen
    "check_updates": True,      # ask GitHub once a day whether a newer Pylon is out
    "last_update_check": 0,
    "skipped_version": "",
    "sub_style": {},            # subtitle look from the Subtitles tab; {} = the engine's default style
}

# The resume rule, in one place: a file is offered to resume once it is more than RESUME_MIN_MS in and
# not yet RESUME_MAX_FRACTION done; it counts as watched past WATCHED_FRACTION.
RESUME_MIN_MS = 10_000
RESUME_MAX_FRACTION = 0.93
WATCHED_FRACTION = 0.9


def is_finished(entry: dict) -> bool:
    """A positions entry that is watched, or played so far that it wouldn't be resumed."""
    ln, pos = entry.get("len", 0), entry.get("pos", 0)
    return bool(entry.get("watched") or (ln and pos >= ln * RESUME_MAX_FRACTION))


def resume_point(entry: dict) -> int:
    """Where to resume a positions entry, in ms, or 0 when it shouldn't be resumed."""
    ln, pos = entry.get("len", 0), entry.get("pos", 0)
    if ln and RESUME_MIN_MS < pos < ln * RESUME_MAX_FRACTION and not entry.get("watched"):
        return int(pos)
    return 0


# How many files the store remembers positions and play counts for (oldest are dropped first).
MAX_POSITIONS = 2000
MAX_PLAYS = 2000


def _same_type(default, value) -> bool:
    """Whether a loaded value can stand in for the default: same JSON type (an int may be a float,
    None defaults take anything)."""
    if default is None:
        return True
    if isinstance(default, bool) or isinstance(value, bool):
        return isinstance(default, bool) and isinstance(value, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    return isinstance(value, type(default))


def saved_setting(key: str, path: str | None = None):
    """One saved setting, read without a Store (VLC is loaded before there is one): from data.json, or
    its last good copy, and only if it has the default's type; otherwise the default."""
    path = path or os.path.join(data_dir(), "data.json")
    default = DEFAULT_SETTINGS.get(key)
    for candidate in (path, path + ".bak"):
        try:
            with open(candidate, encoding="utf-8") as f:
                settings = json.load(f).get("settings", {})
        except (OSError, ValueError, AttributeError):
            continue
        value = settings.get(key, default) if isinstance(settings, dict) else default
        return value if _same_type(default, value) else default
    return default


class Store(QObject):
    changed = Signal(str)                   # a section of data.json changed: "settings", "recent", "library"...
    setting_changed = Signal(str, object)   # one setting changed: key, new value (M27)

    def __init__(self, path: str | None = None):
        super().__init__()
        self.path = path or os.path.join(data_dir(), "data.json")
        self.load_error = ""           # why data.json couldn't be read, if it couldn't
        self.corrupt_copy = ""         # where the unreadable file was kept
        self.restored_backup = False   # loaded data.json.bak instead
        self.data = {
            "settings": dict(DEFAULT_SETTINGS),
            "shortcuts": {},
            "library_folders": [],
            "pinned": [],            # library folders pinned to the top
            "pins": {},              # pinned items in other tabs: streams, playlists, artists, albums (#52)
            "recent": [],            # [{path, t}]
            "positions": {},         # path -> {pos, len, watched, t} (+ title for discs)
            "plays": {},             # path -> {n: times played, t: last time}, for music sorting
            "listen_hidden": {},     # album key or song path -> when it was removed from Continue listening (#55)
            "presets": {},           # name -> settings dict
            "folder_preset": {},     # folder -> preset name
            "folder_speed": {},      # folder -> playback speed for every file there (1.9.1)
            "year_extra": {},
            "folder_seen": {},       # library folder -> when you last looked in it, for "New" episodes        # year -> what files moved to the Recycle Bin add to the year's recap
            "show_skips": {},        # folder -> {"intro": ms, "credits": ms}: skipped in every file there
            "bookmarks": {},         # path -> [{t, name}]
            "playlists": {},         # name -> [paths]
            "sub_map": {},           # video path -> subtitle path
            "streams": [],           # [{name, url}]
            "queue": [],             # saved queue between sessions
        }
        self._load()
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(800)
        self._save_timer.timeout.connect(self.save_now)

    # ---------- io ----------
    def _read(self, path: str):
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
        if not isinstance(loaded, dict):
            raise ValueError("data.json does not hold an object")
        return loaded

    def _load(self):
        """Read data.json. A file that can't be parsed is kept as data.json.corrupt-<time> (so the next
        save doesn't overwrite the user's library) and the last good copy, data.json.bak, is used."""
        loaded = None
        if os.path.exists(self.path):
            try:
                loaded = self._read(self.path)
            except (OSError, ValueError) as e:
                self.load_error = f"{type(e).__name__}: {e}"
                kept = f"{self.path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
                try:
                    os.replace(self.path, kept)
                    self.corrupt_copy = kept
                except OSError:
                    pass
                print(f"data.json could not be read ({self.load_error}); kept as {kept}", file=sys.stderr)
        if loaded is None and os.path.exists(self.path + ".bak"):
            try:
                loaded = self._read(self.path + ".bak")
                self.restored_backup = True
            except (OSError, ValueError):
                loaded = None
        if loaded:
            self._merge(loaded)
        self._tidy()

    def _merge(self, loaded: dict):
        """Take the loaded values whose type matches the default's, so an old or hand-edited file
        (e.g. "recent": {} or "volume": "80") can't crash code far away from here."""
        for k, v in loaded.items():
            if k == "settings":
                if not isinstance(v, dict):
                    continue
                for sk, sv in v.items():
                    if _same_type(DEFAULT_SETTINGS.get(sk, sv), sv):
                        self.data["settings"][sk] = sv
            elif k not in self.data or _same_type(self.data[k], v):
                self.data[k] = v

    def _tidy(self):
        """Drop history and queue entries that aren't media (e.g. main.py opened by mistake) or aren't
        entries at all."""
        def media(e):
            p = e.get("path", "") if isinstance(e, dict) else ""
            return bool(p) and isinstance(p, str) and (is_url(p) or is_media(p))
        self.data["recent"] = [r for r in self.data["recent"] if media(r)]
        self.data["queue"] = [q for q in self.data["queue"] if media(q)]

    def _prune(self):
        """Keep positions and play counts for the most recent files only, so data.json doesn't grow forever."""
        for key, limit in (("positions", MAX_POSITIONS), ("plays", MAX_PLAYS)):
            d = self.data.get(key) or {}
            if len(d) > limit:
                def when(p):
                    e = d[p]
                    t = e.get("t", 0) if isinstance(e, dict) else 0
                    return t if isinstance(t, (int, float)) else 0
                keep = set(sorted(d, key=when, reverse=True)[:limit])
                self.data[key] = {p: e for p, e in d.items() if p in keep}

    def save(self, section: str = ""):
        self._save_timer.start()
        if section:
            self.changed.emit(section)

    def save_now(self):
        self._prune()
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
            if os.path.exists(self.path):
                try:
                    os.replace(self.path, self.path + ".bak")   # the last good copy, used if data.json breaks
                except OSError:
                    pass
            os.replace(tmp, self.path)
        except OSError:
            pass

    # ---------- settings ----------
    def setting(self, key):
        return self.data["settings"].get(key, DEFAULT_SETTINGS.get(key))

    def set_setting(self, key, value):
        """Change a setting, save it and tell everyone showing it. All setting changes go through here."""
        self.data["settings"][key] = value
        self.save("settings")
        self.setting_changed.emit(key, value)

    def shortcut(self, action: str) -> str:
        sc = self.data["shortcuts"]
        if action in sc:
            return sc[action]
        default = DEFAULT_SHORTCUTS[action][1]
        # a key the user already gave to something else wins over a newer default (A and C in 1.5.1)
        if default and any(k == default for a, k in sc.items() if a != action):
            return ""
        return default

    def menu_label(self, text: str, action: str) -> str:
        """A menu item's text with the key the user has for `action` on the right (shortcuts can be remapped)."""
        key = self.shortcut(action)
        return f"{text}\t{key}" if key else text

    def tip(self, text: str, *actions: str, joiner: str = " and ") -> str:
        """A tooltip with the keys for `actions`, e.g. "Library (Ctrl+L)"; just the text when none is set."""
        keys = [k for k in (self.shortcut(a) for a in actions) if k]
        return f"{text} ({joiner.join(keys)})" if keys else text

    # ---------- history ----------
    def add_recent(self, path: str, title: str = ""):
        if not self.setting("remember_history"):
            return
        rec = [r for r in self.data["recent"] if r["path"] != path]
        entry = {"path": path, "t": time.time()}
        if title and is_url(path):
            entry["title"] = title   # the name it was played under, for streams that aren't saved (#67)
        rec.insert(0, entry)
        self.data["recent"] = rec[:60]
        self.save("recent")

    def stream_name(self, url: str) -> str:
        """The name the user gave a saved stream, or a channel in a saved channel list (#67)."""
        for s in self.data["streams"]:
            if s["url"] == url and not s.get("channels"):
                return s.get("name") or ""
            for c in s.get("channels") or ():
                if c["url"] == url:
                    return c.get("name") or ""
        return ""

    def recent_title(self, r: dict, fallback=display_name) -> str:
        """Label for a Recently played entry: a stream's saved name, then the name it was played under,
        then the label made from the path or address (#67)."""
        p = r["path"]
        if is_url(p):
            return self.stream_name(p) or r.get("title") or fallback(p)
        return fallback(p)

    def set_position(self, path: str, pos: int, length: int):
        if not path or not self.setting("remember_history"):
            return
        entry = self.data["positions"].get(path, {})
        watched = entry.get("watched", False) or (length > 0 and pos / length > WATCHED_FRACTION)
        self.data["positions"][path] = {"pos": int(pos), "len": int(length), "watched": watched, "t": time.time()}
        self.save()

    def position(self, path: str) -> dict:
        return self.data["positions"].get(path, {})

    def count_play(self, path: str):
        """One more play of this file (Recently played and Most played in Music)."""
        if not path or not self.setting("remember_history"):
            return
        e = self.data.setdefault("plays", {}).setdefault(path, {"n": 0, "t": 0})
        e["n"] = int(e.get("n", 0)) + 1
        e["t"] = time.time()
        self.save()

    def plays(self, path: str) -> dict:
        return self.data.get("plays", {}).get(path, {})

    def set_watched(self, path: str, watched: bool):
        e = self.data["positions"].setdefault(path, {"pos": 0, "len": 0, "t": time.time()})
        e["watched"] = watched
        if not watched:
            e["pos"] = 0
        self.save("library")

    def home_order(self) -> list[str]:
        """Home section keys in the order you chose; anything new goes at the end."""
        saved = [k for k in (self.setting("home_order") or []) if k in HOME_SECTIONS]
        return list(dict.fromkeys(saved)) + [k for k in HOME_SECTIONS if k not in saved]

    def ratio_choices(self, kind: str) -> list[tuple[str, str]]:
        """(label, value) for the aspect ratio or crop row (kind "aspect" or "crop"), in RATIOS order (#62)."""
        shown = set(self.setting(kind + "_choices") or [])
        return [RATIOS[k] for k in RATIOS if k in shown]

    def continue_watching(self, limit=12) -> list[dict]:
        out = []
        for p, e in self.data["positions"].items():
            if is_audio(p):
                continue           # songs have their own row under Music: Continue listening (#55)
            if resume_point(e):
                out.append({"path": p, **e})
        out.sort(key=lambda e: -e.get("t", 0))
        return out[:limit]

    def clear_history(self):
        self.data["recent"] = []
        self.data["positions"] = {}
        self.data["plays"] = {}
        self.save("recent")

    # ---------- bookmarks ----------
    def bookmarks(self, path: str) -> list[dict]:
        return self.data["bookmarks"].get(path, [])

    def set_bookmarks(self, path: str, items: list[dict]):
        self.data["bookmarks"][path] = sorted(items, key=lambda b: b["t"])
        self.save("bookmarks")

    # ---------- skip intro and credits ----------
    def show_skips(self, folder: str) -> tuple[int, int]:
        """(intro, credits) in ms for every file in this folder: the intro ends at `intro`, the credits are
        the last `credits` ms. 0 = none."""
        d = self.data["show_skips"].get(folder) if folder else None
        if not isinstance(d, dict):
            return 0, 0
        def ms(v):
            return int(v) if isinstance(v, (int, float)) and v > 0 else 0
        return ms(d.get("intro")), ms(d.get("credits"))

    def set_show_skip(self, folder: str, which: str, ms: int):
        """Set or clear (ms 0) the intro end or the credits length for a folder."""
        if not folder or which not in ("intro", "credits"):
            return
        d = dict(self.data["show_skips"].get(folder) or {})
        if ms > 0:
            d[which] = int(ms)
        else:
            d.pop(which, None)
        if d:
            self.data["show_skips"][folder] = d
        else:
            self.data["show_skips"].pop(folder, None)
        self.save("show_skips")

    # ---------- presets ----------
    def preset_for_folder(self, folder: str):
        name = self.data["folder_preset"].get(folder)
        return (name, self.data["presets"].get(name)) if name else (None, None)
