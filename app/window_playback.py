"""Main window: opening things, the queue, playing a file and what happens when it ends."""
import os
import random
import threading
import time

from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QMessageBox

from . import APP_NAME
from .dialogs import StreamDialog, SubtitleDialog
from .engine import MAX_SHARPEN, PICTURE_DEFAULTS
from .library_widgets import media_filter
from .stage import PAGE_AUDIO, PAGE_HOME, PAGE_VIDEO
from .store import ratio_label, resume_point, split_crop
from .updates import fetch_text
from .util import (PLAYLIST_EXTS, parse_command_line, SUB_EXTS, display_name, find_subtitle_candidates, fmt_time, is_audio, is_disc,
                   is_dvd_folder, is_media, is_url, list_media, match_subtitle, natural_key, norm, parse_m3u,
                   expand_playlists, read_playlist, sort_key_by_name)


class StreamProbe(QObject):
    """Fetches an online .m3u/.m3u8 in a worker thread to see whether it lists channels."""
    finished = Signal(str, str, object)       # url, name, [(name, url)] or None (on the GUI thread)
    _done = Signal(int, str, str, object)     # from the worker thread; Qt queues it to the GUI thread

    def __init__(self, parent=None):
        super().__init__(parent)
        self._token = 0
        self._done.connect(self._deliver)

    def start(self, url: str, name: str):
        self._token += 1
        threading.Thread(target=self._run, args=(self._token, url, name), daemon=True).start()

    def _run(self, token, url, name):
        try:
            channels = parse_m3u(fetch_text(url))
        except Exception:
            channels = None
        self._done.emit(token, url, name, channels)

    def _deliver(self, token, url, name, channels):
        if token == self._token:              # only the latest request counts
            self.finished.emit(url, name, channels)


def crop_message(shape: str, borders) -> str:
    """What the toast says once the auto crop has looked for black bars (borders None: it couldn't tell),
    for Auto (shape "") or a crop chain (a ratio or Fill after the bars, #100)."""
    if not shape:
        if borders is None:
            return "Crop: Auto couldn't tell, the pictures were too dark"
        return "Crop: Auto cut off the black bars" if any(borders) else "Crop: Auto found no black bars"
    then = f", cropped to {ratio_label(shape)}"
    if borders is None:
        return f"Crop: couldn't find black bars, the pictures were too dark{then}"
    return f"Crop: cut off the black bars{then}" if any(borders) else f"Crop: no black bars found{then}"


class PlaybackMixin:
    # The queue lives in self.play_queue (app/play_queue.py); these keep the short names working.
    @property
    def queue(self) -> list[dict]:
        return self.play_queue.items

    @queue.setter
    def queue(self, items):
        self.play_queue.items = items

    @property
    def qindex(self) -> int:
        return self.play_queue.index

    @qindex.setter
    def qindex(self, i):
        self.play_queue.index = i

    # ================================================================ opening
    def open_file_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open", "", media_filter())
        if not files:
            return
        if len(files) == 1 and os.path.splitext(files[0])[1].lower() in PLAYLIST_EXTS:
            self.open_playlist_file(files[0])
        elif len(files) == 1:
            self.play_from_folder(files[0])
        else:
            files.sort(key=lambda p: natural_key(os.path.basename(p)))
            self.set_queue(self.queue_entries(files), 0, any_start=True)

    @staticmethod
    def queue_entries(paths) -> list[dict]:
        """Queue entries for these paths, with every playlist among them replaced by its entries
        where it was, so a playlist never sits in the queue as one item that can't play."""
        return [{"path": p, "title": n} if n else {"path": p} for n, p in expand_playlists(paths) if p]

    def open_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Open folder")
        if d:
            self.play_folder(os.path.normpath(d))

    def open_stream_dialog(self):
        d = StreamDialog(self)
        if d.exec() and d.url.text().strip():
            url = d.url.text().strip()
            name = d.name.text().strip() or display_name(url)
            if d.save.isChecked():
                self.library.save_stream(url, name, toast=False)
            self.open_stream(url, name)

    def open_clipboard(self):
        text = QGuiApplication.clipboard().text().strip().strip('"')
        if not text:
            self.toast("Clipboard is empty")
        elif os.path.exists(text):
            if os.path.isdir(text):
                self.play_folder(text)
            else:
                self.play_from_folder(text)
        elif "://" in text:
            self.open_stream(text)
        else:
            QMessageBox.information(self, "Clipboard", "The clipboard doesn't contain a link or a file path.")

    def open_stream(self, url: str, name: str = ""):
        low = url.lower().split("?")[0]
        if low.endswith((".m3u", ".m3u8")) and url.startswith("http"):
            # It may be a list of channels: look in a worker thread, so a slow server can't freeze the
            # window (H3); _stream_probed carries on. A newer open_stream makes this answer stale.
            self.stream_probe.start(url, name)
            self.toast("Opening…")
            return
        self._play_stream(url, name)

    def _play_stream(self, url: str, name: str = ""):
        self.set_queue([{"path": url, "title": name or display_name(url)}], 0)

    def _stream_probed(self, url: str, name: str, channels):
        if channels:
            saved = self.library.stream_entry(url)
            if saved is not None and saved.get("count") != len(channels):
                saved["count"] = len(channels)          # show the channel count in Streams (#44)
                self.store.save("streams")
                self.library.refresh_streams()
            self.set_queue([{"path": u, "title": n} for n, u in channels], 0)
            self.toggle_queue(True)
            self.toast(f"Loaded {len(channels)} channels into the queue")
        else:
            self._play_stream(url, name)                # a plain HLS stream: VLC plays it

    def open_playlist_file(self, path):
        q = [{"path": p, "title": n} for n, p in read_playlist(path)]
        if q:
            self.set_queue(q, 0)
            if len(q) > 1 and all(is_url(x["path"]) for x in q):
                self.toggle_queue(True)
                QTimer.singleShot(400, lambda: self.toast(
                    f"Loaded {len(q)} channels. To keep them, drop the file on the Streams tab"))
        else:
            self.set_queue([{"path": path}], 0)

    def play_saved_stream(self, url):
        """Play something saved in Streams: a channel list goes into the queue (#44)."""
        s = self.library.stream_entry(url)
        if s is None:
            self.open_stream(url)
        elif s.get("channels"):
            self.set_queue([{"path": c["url"], "title": c["name"]} for c in s["channels"]], 0)
            self.toggle_queue(True)
            self.toast(f"{s['name']}: {len(s['channels'])} channels")
        else:
            self.open_stream(s["url"], s["name"])

    def enqueue_items(self, items):
        """Add queue entries that keep their names, like channels from a list."""
        if not items:
            return
        items = [dict(x) for x in items]
        if self.queue_mode == "shuffle":
            self._shuffle_in(items, ordered=False)
        else:
            self.queue.extend(items)
        self.library.refresh_queue()
        self.toast(f"Added {len(items)} to the queue")
        if not self.engine.current:
            self.play_queue_index(self._first_of(items))

    def play_folder(self, folder):
        folder = norm(folder)
        if is_dvd_folder(folder):          # a copied DVD plays as a disc, with its menu
            self.set_queue([{"path": folder}], 0)
            return
        files = list_media(folder)
        if not files:
            self.browse_folder(folder)
            self.toast("No media files directly in that folder")
            return
        self.set_queue([{"path": f} for f in files], 0, any_start=True)

    def play_playlist(self, name):
        items = self.store.data["playlists"].get(name, [])
        if not items:
            return
        # pick up where you left off: the first item you haven't finished
        start = next((i for i, p in enumerate(items)
                      if is_url(p) or not self.store.position(norm(p)).get("watched")), 0)
        self.set_queue([{"path": p} for p in items], start)
        self.toggle_queue(True)
        if start > 0:
            QTimer.singleShot(500, lambda: self.toast(f"Continuing “{name}” at item {start + 1} of {len(items)}"))

    def play_from_folder(self, path, start_ms=None):
        """Play a file and queue the rest of its folder so the next episode is ready."""
        path = norm(path)
        if is_url(path):
            self.open_stream(path)
            return
        if not os.path.exists(path):
            QMessageBox.warning(self, "File not found", f"Can't find:\n{path}")
            return
        if os.path.isdir(path):
            self.play_folder(path)
            return
        for i, q in enumerate(self.queue):
            if os.path.normcase(q["path"]) == os.path.normcase(path):
                self.play_queue_index(i, start_ms=start_ms)
                return
        files = list_media(os.path.dirname(path)) if self.store.setting("binge") else [path]
        if path not in files:
            files = [path]
        self.queue = [{"path": f} for f in files]
        self.library.reset_shuffle()
        self.qindex = files.index(path)
        if self.queue_mode == "shuffle":
            self.library.shuffle_on()
        self.play_queue_index(self.qindex, start_ms=start_ms)

    # ---------------------------------------------------------------- queue
    def set_queue(self, items, index, keep_playing=False, any_start=False):
        """Make these items the queue and play the one at index. any_start: nobody picked where to
        start (Play folder, Play an album or artist), so in Shuffle mode the first one is random
        too, instead of always the first song (#76)."""
        self.queue = [{**it, "path": norm(it["path"])} for it in items]
        self.library.reset_shuffle()
        self.qindex = index if 0 <= index < len(self.queue) else -1
        if any_start and self.queue_mode == "shuffle" and len(self.queue) > 1:
            self.qindex = random.randrange(len(self.queue))
        if self.queue_mode == "shuffle":
            self.library.shuffle_on()
        self.library.refresh_queue()
        if not keep_playing and self.qindex >= 0:
            self.play_queue_index(self.qindex)

    def enqueue(self, paths, play_next=False):
        self.enqueue_entries(self.queue_entries(paths), play_next)

    def enqueue_entries(self, entries, play_next=False):
        """Add queue entries ({"path", optional "title"}) next, or where they belong in the queue."""
        items = [{**it, "path": norm(it["path"])} for it in entries if it.get("path")]
        if not items:
            return
        if play_next and self.qindex >= 0:
            self.queue[self.qindex + 1:self.qindex + 1] = items
        elif self.queue_mode == "shuffle":
            self._shuffle_in(items)
        else:
            # an episode joins the others from its folder in name order, not the end of the queue (#57)
            self.play_queue.merge_in_order(items)
        self.library.refresh_queue()
        self.toast(f"Added {len(items)} to the queue" if len(items) > 1 else f"Added “{display_name(items[0]['path'])}” to the queue")
        if not self.engine.current:
            self.play_queue_index(max(0, self.qindex + 1) if play_next and self.qindex >= 0
                                  else self._first_of(items))

    def _shuffle_in(self, items, ordered=True):
        self.play_queue.shuffle_in(items, ordered)

    def _first_of(self, items) -> int:
        """Where the first of these items now sits in the queue (the earliest one, when shuffled in)."""
        ids = {id(x) for x in items}
        return next(i for i, q in enumerate(self.queue) if id(q) in ids)

    def sort_queue_by_name(self):
        """Put the whole queue in name order (#57); what's playing keeps playing."""
        if len(self.queue) < 2:
            return
        if self.queue_mode == "shuffle":      # a sorted queue isn't a shuffled one
            self.set_queue_mode("next", announce=False)
        cur = self.queue[self.qindex] if 0 <= self.qindex < len(self.queue) else None
        self.queue.sort(key=lambda q: sort_key_by_name(q["path"], q.get("title", "")))
        if cur is not None:
            self.qindex = next(i for i, q in enumerate(self.queue) if q is cur)
        self.library.refresh_queue()
        self.toast("Queue sorted by name")

    def insert_into_queue(self, paths, row):
        """Files, links or playlists dropped on the queue at row; a playlist brings its entries there."""
        items = [{**it, "path": norm(it["path"])} for it in self.queue_entries(
            [p for p in paths if p and (is_url(p) or is_media(p) or os.path.splitext(p)[1].lower() in PLAYLIST_EXTS)])]
        if not items:
            return
        row = max(0, min(row, len(self.queue)))
        self.queue[row:row] = items
        if self.qindex >= row:
            self.qindex += len(items)
        self.library.refresh_queue()
        if not self.engine.current:
            self.play_queue_index(row)

    def reorder_queue(self, order):
        cur = self.queue[self.qindex]["path"] if 0 <= self.qindex < len(self.queue) else None
        by_path = {}
        for q in self.queue:
            by_path.setdefault(q["path"], []).append(q)
        new = []
        for p in order:
            lst = by_path.get(p)
            if lst:
                new.append(lst.pop(0))
        self.queue = new
        self.qindex = next((i for i, q in enumerate(new) if q["path"] == cur), -1)
        self.library.refresh_queue()

    def remove_from_queue(self, rows):
        cur = self.queue[self.qindex] if 0 <= self.qindex < len(self.queue) else None
        self.queue = [q for i, q in enumerate(self.queue) if i not in set(rows)]
        self.qindex = next((i for i, q in enumerate(self.queue) if q is cur), -1)
        self.library.refresh_queue()

    def play_queue_index(self, i, start_ms=None):
        if not (0 <= i < len(self.queue)):
            return
        self.qindex = i
        item = self.queue[i]
        self.play_path(item["path"], start_ms=start_ms, title=item.get("title", ""))
        self.library.refresh_queue()

    def play_next(self, user=False):
        if self.qindex + 1 < len(self.queue):
            self.play_queue_index(self.qindex + 1)
            return True
        if self.store.setting("repeat_queue") and self.queue:
            self.play_queue_index(0)
            return True
        cur = self.engine.current
        if cur and not is_url(cur) and (self.store.setting("binge") or user):
            nxt = self._folder_neighbour(cur, +1)
            if nxt:
                self.queue.append({"path": nxt})
                self.play_queue_index(len(self.queue) - 1)
                return True
        if user:
            self.toast("End of the queue")
        return False

    def play_prev(self):
        """Past 3 seconds the first press starts the file again, unless Preferences says not to (#64)."""
        prev = self._previous_item()
        restart = self.engine.time() > 3000 and self.store.setting("prev_restarts")
        if restart or (prev is None and self.engine.current):
            self.engine.seek(0)
            self.toast("Back to the start" + ("  ·  press again for the previous item" if restart and prev else ""))
            return
        if prev is None:
            return
        where, target = prev
        if where == "queue":
            self.play_queue_index(target)
        else:
            self.queue.insert(0, {"path": target})
            self.play_queue_index(0)

    def _previous_item(self):
        """("queue", index) or ("folder", path) for what Previous goes to, or None."""
        if self.qindex > 0:
            return "queue", self.qindex - 1
        cur = self.engine.current
        prev = self._folder_neighbour(cur, -1) if cur and not is_url(cur) else None
        return ("folder", prev) if prev else None

    @staticmethod
    def _folder_neighbour(path: str, step: int):
        """The media file `step` places from `path` in its folder's name order, or None (M14)."""
        files = list_media(os.path.dirname(path))
        if path not in files:
            return None
        i = files.index(path) + step
        return files[i] if 0 <= i < len(files) else None

    # ---------------------------------------------------------------- playing
    def play_path(self, path, start_ms=None, title=""):
        path = norm(path)
        if not self.engine.ok:
            self._vlc_missing()
            return
        if self.resolve_first(path, start_ms, title):     # a Dailymotion link: its stream is looked up first (#102)
            return
        self._save_position()
        e = self.engine
        self._resume_until = 0.0
        self._resume_ms = 0
        self._resume_title = None
        self.bottom.resume.hide()
        if self.thumbs.path != path:
            self.thumbs.cancel()
        if self.borders.path != path:
            self.borders.cancel()
        if e.current != path:
            self.ab_loop = [None, None]          # a repeat belongs to one file
            self._show_ab()
        if self.waves.path != path:
            self.waves.cancel()
            self.bottom.seek.set_wave([])
        disc = is_disc(path)

        # where to start
        if start_ms is None:
            start_ms = 0
            pos = self.store.position(path)
            p = resume_point(pos)
            if p:
                mode = self.store.setting("resume")
                if disc:
                    # a disc opens at its menu; its title and time are picked up once it plays
                    self._resume_title = pos.get("title")
                    if mode == "always" and self._resume_title is not None:
                        QTimer.singleShot(1500, lambda t=self._resume_title, ms=p: self._resume_disc(t, ms))
                    elif mode == "ask":
                        self._resume_ms = p
                elif mode == "always":
                    start_ms = p
                elif mode == "ask":
                    self._resume_ms = p

        # per-show preset, or a clean slate for timing
        folder = None if is_url(path) else os.path.dirname(path)
        name, preset = self.store.preset_for_folder(folder) if folder else (None, None)
        e.live["sub_delay"] = 0
        e.live["audio_delay"] = 0
        self._track_prefs = ("", "")
        if folder != self._live_folder:
            # another show: its picture starts from the defaults, not the last show's preset or tweaks (H3)
            e.live.update(PICTURE_DEFAULTS)
            self._live_folder = folder
            if not preset:
                self.sidebar.sync_from_engine()
        if preset:
            self.apply_preset(preset, live=False)
        self.folder_speed_on_open(folder, preset)        # "Use this speed for this folder" (1.9.1)

        # subtitles we know about
        subs = []
        if not is_url(path) and not disc:
            mapped = self.store.data["sub_map"].get(path)
            if mapped and os.path.exists(mapped):
                subs.append(mapped)
            else:
                level = self.store.setting("sub_match")
                if level != "off":
                    best = match_subtitle(path, find_subtitle_candidates(path), level)
                    # VLC already loads same-name files next to the video by itself
                    if best and not (os.path.dirname(best) == os.path.dirname(path)
                                     and os.path.splitext(os.path.basename(best))[0] == os.path.splitext(os.path.basename(path))[0]):
                        subs.append(best)

        self._prefs_applied = False
        self._live_applied = False
        audio = is_audio(path)
        sound_only = audio or bool(self.store.setting("audio_only"))      # audio only shows Now Playing (#95)
        self.stage.setCurrentIndex(PAGE_AUDIO if sound_only else PAGE_VIDEO)
        self.bottom.set_quality(0, 0)
        self._overlay_geo = None
        self._trim = None
        self._trim_started = self._trim_ended = False
        if not disc:
            start_ms = self.skip_start(path, start_ms)      # the folder's intro, if it has one
        e.open(path, start_ms=start_ms, subs=subs, title=title)
        if self._wants_trim(path):
            self.start_waveform()        # early, so the silence before the music can still be skipped (#86)
        self.store.add_recent(path, title)
        self.store.count_play(path)
        self._in_menu = False

        shown = title or display_name(path)
        self.media_keys.update(**self._media_info(path, shown, audio))
        self.top.set_title(shown)
        self.setWindowTitle(f"{shown}  ·  {APP_NAME}")
        self.top.set_folder(os.path.basename(folder) if folder else ("Stream" if is_url(path) else ""))
        self.bottom.set_time(start_ms, 0)
        if sound_only:
            self.now_playing.load(path, {})
        if self._resume_ms:
            self.bottom.resume.setText(f"Continue from {fmt_time(self._resume_ms)}")
            self._resume_until = time.monotonic() + 8
            self.bottom.resume.setVisible(self.stage.width() >= 900)
            self._poke(8)
            QTimer.singleShot(8000, self.bottom.resume.hide)
        else:
            self._poke(2)
        if preset:
            QTimer.singleShot(400, lambda: self.toast(f"Preset: {name}"))
        if self.library.isVisible():
            self.library.refresh_library()

    def _media_info(self, path, shown, audio) -> dict:
        """What the system's media controls show: the song's title and artist, or the video's name and folder."""
        if audio:
            m = self.library.music
            song = m.songs.get(path, {})
            artist = m.artist_of(song) if song else ""
            return {"title": m.title_of(path, song) if song else shown, "artist": artist if artist != "Unknown artist"
                    else "", "audio": True}
        folder = "" if is_url(path) else os.path.basename(os.path.dirname(path))
        return {"title": shown, "artist": folder, "audio": False}

    def media_command(self, cmd: str):
        """A media key or a button in the system's media controls."""
        e = self.engine
        if cmd == "raise":
            if self.isMinimized():
                self.showNormal()
            self.raise_()
            self.activateWindow()
        elif cmd == "toggle" or (cmd == "play" and not e.is_playing()) or (cmd == "pause" and e.is_playing()):
            if e.current or self.queue:
                self.do("play_pause", key=False)
        elif cmd in ("next", "previous", "stop"):
            self.do({"previous": "prev"}.get(cmd, cmd), key=False)

    def _accept_resume(self):
        if self._resume_ms and self._resume_title is not None:
            self._resume_disc(self._resume_title, self._resume_ms)
        elif self._resume_ms:
            self.engine.seek(self._resume_ms)
            self.toast(f"Continuing from {fmt_time(self._resume_ms)}")
        self._resume_until = 0.0
        self._resume_ms = 0
        self.bottom.resume.hide()

    def _resume_disc(self, title, ms):
        """Go back to the title you were watching on a disc, then to where you stopped in it."""
        e = self.engine
        if not e.is_disc():
            return
        e.set_title(int(title))
        QTimer.singleShot(800, lambda: e.seek(ms))

        def check():   # a jump made while a disc title is still starting can be lost; try once more
            if e.is_disc() and e.title() == int(title) and e.time() < ms - 3000:
                e.seek(ms)
        QTimer.singleShot(1800, check)
        self.toast(f"Continuing from {fmt_time(ms)}")

    def apply_preset(self, p: dict, live: bool):
        e = self.engine
        for k in ("sub_delay", "audio_delay", "rate", "eq", "aspect", "crop", "zoom", "adjust", "deinterlace"):
            if k in p:
                e.live[k] = p[k]
        if "eq_custom" in p:
            e.live["eq_custom"] = e.clean_curve(p["eq_custom"])
        style = p.get("sub_style")
        needs_new_player = bool(style) and style != e.sub_style
        if needs_new_player:
            e.sub_style = dict(style)
        # sharpen is a VLC filter, so a change needs a fresh player too
        if "sharpen" in p:
            try:
                sharpen = max(0.0, min(MAX_SHARPEN, float(p.get("sharpen") or 0)))
            except (TypeError, ValueError):
                sharpen = 0.0
            if abs(sharpen - e.sharpen) > 0.01:
                e.sharpen = sharpen
                needs_new_player = True
        self._track_prefs = (p.get("sub_track", ""), p.get("audio_track", ""))
        self.bottom.set_speed(e.live["rate"])
        self.sidebar.sync_from_engine()
        if live:
            if needs_new_player and e.current:
                e.rebuild()
            else:
                e.apply_live()
            self._apply_track_prefs()
            self.start_auto_crop()
        elif needs_new_player:
            e.recreate()

    def _apply_track_prefs(self):
        e = self.engine
        sub_name, audio_name = self._track_prefs
        sub_lang = self.store.setting("sub_lang") or ""
        audio_lang = self.store.setting("audio_lang") or ""

        def pick(tracks, exact, lang):
            real = [(t, n) for t, n in tracks if t != -1]
            if exact:
                for t, n in real:
                    if n == exact:
                        return t
            if lang:
                low = lang.lower()
                for t, n in real:
                    if low in n.lower():
                        return t
            return None

        if sub_name == "off" or (not sub_name and sub_lang.lower() == "off"):
            e.set_sub(-1)
        else:
            # an external file we added wins over language guessing
            if not (e.extra_subs and not sub_name):
                t = pick(e.sub_tracks(), sub_name, sub_lang)
                if t is not None:
                    e.set_sub(t)
        t = pick(e.audio_tracks(), audio_name, audio_lang)
        if t is not None:
            e.set_audio(t)
        self.sidebar.refresh_tracks_if_shown()

    def _on_tracks(self):
        if not self._prefs_applied and self.engine.state() == "playing":
            self._prefs_applied = True
            QTimer.singleShot(350, self._apply_track_prefs)
        QTimer.singleShot(120, self.sidebar.refresh_tracks_if_shown)

    def _on_state(self, state):
        e = self.engine
        self.bottom.set_playing(state == "playing")
        if state in ("playing", "paused", "stopped", "ended", "error"):
            self.media_keys.update(status={"playing": "playing", "paused": "paused"}.get(state, "stopped"),
                                   length=e.length(), position=e.time())
        if state == "playing":
            self._trim_start()
            if not self._live_applied:
                self._live_applied = True
                e.apply_live_once()
                self.sidebar.sync_from_engine()
                QTimer.singleShot(900, self._after_start)
            if not self._prefs_applied:
                self._prefs_applied = True
                QTimer.singleShot(600, self._apply_track_prefs)
        elif state == "paused":
            self._save_position()
            self._poke(0.5)
        elif state == "ended":
            self._on_ended()
        elif state == "error":
            if e.current and is_url(e.current):
                # A dead channel shouldn't jump to the next one (#50): stay put so the
                # list doesn't move, and let the user pick another stream.
                self.toast("Couldn't play this stream")
            else:
                self.toast("Couldn't play this file")
                if self.queue_mode in ("next", "shuffle"):
                    QTimer.singleShot(1500, lambda: self.play_next() if self.qindex + 1 < len(self.queue) else None)

    # ---------------------------------------------------------------- seek previews
    def start_previews(self, tries=0):
        e = self.engine
        if not self.store.setting("seek_previews") or not e.current or is_url(e.current) or is_disc(e.current):
            return
        if self.thumbs.path == e.current:
            return
        if e.length() <= 0 and tries < 5:      # length not known yet
            QTimer.singleShot(1000, lambda: self.start_previews(tries + 1))
            return
        self.thumbs.start(e.current, e.length(), e.video_size(), bool(self.store.setting("accurate_previews")))

    def restart_previews(self):
        """The preview settings changed: make the open file's previews again the new way."""
        self.thumbs.cancel()
        self.start_previews()

    def _seek_hover(self, ms, x):
        seek = self.bottom.seek
        g = seek.mapToGlobal(QPoint(int(x), 0))
        img = None
        note = ""
        self._hover_at = (ms, x)
        if self.store.setting("seek_previews") and self.thumbs.path == self.engine.current:
            img, captured_ms = self.thumbs.preview_at(ms)
            if captured_ms is not None:
                ms = captured_ms
            elif self.thumbs.accurate and not self.thumbs.done():
                # Accurate previews only (#100): no picture until the one for this spot is made
                note = f"Previews {int(self.thumbs.progress() * 100)}%"
            self._hover_rest.start()        # the pointer resting here asks for this exact frame
        left = self.mapToGlobal(QPoint(0, 0)).x()
        line_top = g.y() + seek.height() - 10     # the visible bar sits at the bottom of the widget
        self.seek_preview.show_at(g.x(), line_top - 5, ms, img, left + 8, left + self.width() - 8, note)

    # ---------------------------------------------------------------- auto crop (#100)
    def choose_crop(self, value: str) -> str:
        """A crop picked in the settings panel or with the Next crop key; returns what the toast says.
        Auto, and a ratio or Fill after "Cut off black bars first", look through the file for black bars
        that are part of the picture (#100); the rest are cut straight away."""
        e = self.engine
        e.set_crop(value)
        self.sidebar.select_crop(value)
        bars, shape = split_crop(value)
        if not bars:
            self.borders.cancel()
            return f"Crop: {ratio_label(value) or 'None'}"
        if e.auto_borders is not None:          # already looked at this file
            self._announce_crop = False
            return crop_message(shape, e.auto_borders)
        self._announce_crop = True
        return self.start_auto_crop() or (f"Crop: looking for black bars, then {ratio_label(shape)}" if shape
                                          else "Crop: Auto, looking for black bars")

    def start_auto_crop(self, tries=0) -> str:
        """With a crop that cuts off black bars on, look for them in the file playing. Returns why it can't, or ""."""
        e = self.engine
        if not split_crop(e.live["crop"])[0] or not e.current:
            return ""
        if is_url(e.current) or is_disc(e.current):
            return "Crop: finding black bars works on files on this computer"
        if e.auto_borders is not None or (self.borders.path == e.current and self.borders.busy()):
            return ""
        if (e.length() <= 0 or not all(e.video_size())) and tries < 5:      # not known yet
            QTimer.singleShot(1000, lambda: self.start_auto_crop(tries + 1))
            return ""
        if not self.borders.start(e.current, e.length(), e.video_size()):
            return "Crop: couldn't read this file to find black bars"
        return ""

    def _auto_crop_found(self, path, borders):
        e = self.engine
        bars, shape = split_crop(e.live["crop"])
        if path != e.current or not bars:
            return
        e.set_auto_borders(borders or (0, 0, 0, 0))
        if not self._announce_crop:
            return
        self._announce_crop = False
        self.toast(crop_message(shape, borders))

    def _hover_rested(self):
        """The pointer stayed on the seek bar: grab the frame there unless a preview is close already."""
        if self.seek_preview.isVisible() and self._hover_at is not None:
            self.thumbs.request(self._hover_at[0])

    def _hover_frame_ready(self):
        """An exact frame arrived: show it if the pointer is still over the seek bar."""
        if self.seek_preview.isVisible() and self._hover_at is not None:
            ms, x = self._hover_at
            self._seek_hover(ms, x)
            self._hover_rest.stop()

    def _after_start(self):
        e = self.engine
        if e.current and self.stage.currentIndex() != PAGE_HOME:
            has_video = e.has_video()
            if not has_video:
                self.now_playing.load(e.current, e.meta())
                self.stage.setCurrentIndex(PAGE_AUDIO)
            elif self.stage.currentIndex() == PAGE_AUDIO:
                self.stage.setCurrentIndex(PAGE_VIDEO)
            if has_video and not e.visualizing():     # no seek pictures for a visualization (#85)
                self.start_previews()
                self.start_auto_crop()
            self.start_waveform()
            meta_title = e.meta().get("now_playing") or ""
            if meta_title and is_url(e.current):
                self.top.set_title(f"{e.current_title or display_name(e.current)}  ·  {meta_title}")
        self.sidebar.refresh_tracks_if_shown()

    def _sync_audio_page(self):
        """Sound with no video shows the music page, or the video page while a visualization plays (#85).
        VLC makes or drops the visualization's video output when the player starts, or restarts after the
        visualization changes."""
        e = self.engine
        if not e.current or not e.ok or self.stage.currentIndex() == PAGE_HOME or e.video_track_count() > 0:
            return
        if e.visualizing():
            if self.stage.currentIndex() != PAGE_VIDEO:
                self.stage.setCurrentIndex(PAGE_VIDEO)
        elif self.stage.currentIndex() == PAGE_VIDEO and not e.has_video() and e.state() in ("playing", "paused"):
            self.now_playing.load(e.current, e.meta())
            self.stage.setCurrentIndex(PAGE_AUDIO)

    def _on_ended(self):
        e = self.engine
        self.bin_when_finished(e.current)     # opt-in: a finished file goes to the Recycle Bin (#107)
        if e.current and not is_url(e.current) and self.store.setting("remember_history"):
            ln = e.length()                   # a stream has no place to come back to (M2)
            self.store.set_position(e.current, ln, ln)
            self.store.set_watched(e.current, True)
        if self._sleep_end_of_file:
            self._sleep_end_of_file = False
            self.sidebar.sleep.select(0)
            self.sidebar.set_sleep_text("")
            self.sleep_timer_ended()
            return
        if self.queue_mode == "loop" and e.current:
            if self.qindex >= 0:
                self.play_queue_index(self.qindex)
            else:
                self.play_path(e.current, start_ms=0)
            return
        if self.queue_mode == "none" or self.stop_after_this(e.current) or not self.play_next():
            self.bottom.set_playing(False)
            self._poke(4)

    def _save_position(self):
        e = self.engine
        if e.current and not is_url(e.current):
            ln, t = e.length(), e.time()
            disc = e.is_disc()
            if disc and e.in_menu():
                return                        # a menu loop isn't a place to come back to
            if ln > 0 and t > 0:
                self.store.set_position(e.current, t, ln)
                if disc:
                    self.store.data["positions"][e.current]["title"] = e.title()

    def _time_tick(self):
        e = self.engine
        if not e.current:
            return
        if self._bars_visible or self.stage.currentIndex() == PAGE_AUDIO:
            self.bottom.set_time(e.time(), e.length())
        if self._bars_visible:
            w, h = e.video_size() if self.stage.currentIndex() == PAGE_VIDEO and not e.visualizing() else (0, 0)
            self.bottom.set_quality(w, h)        # a stream can change quality as it plays (#94)
        if self.stage.currentIndex() == PAGE_AUDIO:
            self.now_playing.set_time(e.time())
        e.night_tick()
        self._upnext_tick()
        if self.sidebar.isVisible():
            self.sidebar.tick()
        if e.is_disc():
            self._disc_tick()
        self._trim_tick()
        now = time.monotonic()
        if e.is_playing() and now - self._last_saved > 5:
            self._last_saved = now
            self._save_position()
        if self._sleep_deadline:
            self._sleep_tick(now)
        self._extras_time_tick()

    # ================================================================ subtitles
    def open_subtitle_dialog(self, scope=None, folder=None):
        if scope is None:
            scope = "file" if self.engine.current and not is_url(self.engine.current) else "folder"
        SubtitleDialog(self, scope=scope, folder=folder).exec()

    # ================================================================ drag and drop
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = []
        for u in e.mimeData().urls():
            paths.append(u.toLocalFile() if u.isLocalFile() else u.toString())
        if not paths and e.mimeData().hasText():
            paths = [e.mimeData().text().strip()]
        self.open_paths(paths)

    def open_command_line(self, argv):
        """Files and links from Pylon's command line, or from a second Pylon started with them. Understands the
        VLC options browser extensions such as "Open in VLC" add (#91): the page as referrer, the browser's
        user agent and a title. They are kept for this session, so the link also plays again from the queue."""
        targets, opts, titles = parse_command_line(argv)
        for url, o in opts.items():
            self.engine.url_options[url] = o
        if len(targets) == 1 and is_url(targets[0]) and (opts or titles):
            url = targets[0]
            if opts:
                self._play_stream(url, titles.get(url, ""))     # a stream a page plays: no channel-list check
            else:
                self.open_stream(url, titles.get(url, ""))
            return
        self.open_paths(targets)

    def open_paths(self, paths):
        paths = [norm(p) for p in paths if p]
        # only things Pylon can actually play: media, playlists, subtitles, folders, links
        ok_ext = SUB_EXTS | PLAYLIST_EXTS
        paths = [p for p in paths if is_url(p) or os.path.isdir(p) or is_media(p)
                 or os.path.splitext(p)[1].lower() in ok_ext]
        if not paths:
            return
        subs = [p for p in paths if os.path.splitext(p)[1].lower() in SUB_EXTS]
        if subs and len(subs) == len(paths):
            if self.engine.current and len(subs) == 1:
                self.engine.add_subtitle(subs[0])
                if not is_url(self.engine.current):
                    self.store.data["sub_map"][self.engine.current] = subs[0]
                    self.store.save()
                self.sidebar.load_cues()
                self.toast(f"Subtitles: {os.path.basename(subs[0])}")
            else:
                self.open_subtitle_dialog(scope="folder")
            return
        if len(paths) == 1:
            p = paths[0]
            if os.path.isdir(p):
                self.play_folder(p)
            elif os.path.splitext(p)[1].lower() in PLAYLIST_EXTS:
                self.open_playlist_file(p)
            elif is_url(p):
                self.open_stream(p)
            else:
                self.play_from_folder(p)
            return
        if not any(is_url(p) for p in paths):
            # Windows hands dropped or "Open with" files over in selection order,
            # so episodes could land out of order (#43). Sort them like a folder.
            paths.sort(key=lambda p: natural_key(os.path.basename(p)))
        files = []
        for p in paths:
            files.extend(list_media(p) if os.path.isdir(p) else [p])
        files = [f for f in files if is_url(f) or is_media(f) or os.path.splitext(f)[1].lower() in PLAYLIST_EXTS]
        if self.engine.current and self.engine.is_playing():
            self.enqueue(files)
        else:
            self.set_queue(self.queue_entries(files), 0, any_start=True)
