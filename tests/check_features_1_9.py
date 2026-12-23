"""1.9.0 feature edition: the features other players have that Pylon can do with VLC, Qt and the system alone.

- Skip the intro and credits of every file in a folder, and Skip intro during a chapter called Opening/Intro.
- Subtitle lines: previous, next and again, a list of every line, and a second subtitle file at the top.
- Sound channels (swap, left, right, mono), headphone surround, pitch, ReplayGain for songs.
- Smooth colour banding and noise reduction (VLC's gradfun and hqdn3d filters).
- Copy the picture, move a file to the Recycle Bin, save the A–B part as a clip and record a stream.
- The sleep timer fades the sound out and can quit, sleep or shut down after a 30 s countdown.
- The window sized to the video, full screen on a chosen screen, and the Windows taskbar's progress and buttons.
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QMessageBox
from app import engine
REAL_VLC = engine.vlc
engine.vlc = None
from app import clips, taskbar, window_extras
from app.clips import Recorder, clip_prefix, safe_name, sout_options
from app.engine import CHANNELS, Engine
from app.store import DEFAULT_SHORTCUTS, Store
from app.sub_lines import CueCache, line_target, subtitle_file, text_at
from app.taskbar import Taskbar, progress_steps
from app.window import MainWindow
from app.window_extras import intro_skip_target, power_command, sleep_actions, window_size_for

app = QApplication.instance() or QApplication([])


def wait(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def make_window(temp):
    store = Store(str(Path(temp) / "data.json"))
    store.set_setting("onboarded", True)
    with patch.object(MainWindow, "_welcome", lambda self: None), patch.object(MainWindow, "_vlc_missing"):
        win = MainWindow(store)
    win._vlc_missing = lambda: None
    win._ui_timer.stop()
    win._time_timer.stop()
    win.resize(640, 400)            # small, for the 150% laptop
    return win


def close_window(win):
    win.thumbs.cancel()
    win.borders.cancel()
    win.close()


SRT = ("1\n00:00:02,000 --> 00:00:04,000\nFirst line\n\n2\n00:00:10,000 --> 00:00:12,000\nSecond line\n\n"
       "3\n00:00:20,000 --> 00:00:23,000\nThird line\n")


# ============================================================================================ pure parts
class Skips(unittest.TestCase):
    def test_store_keeps_them_per_folder(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(str(Path(d) / "data.json"))
            self.assertEqual(s.show_skips("/shows/a"), (0, 0))
            s.set_show_skip("/shows/a", "intro", 90_000)
            s.set_show_skip("/shows/a", "credits", 120_000)
            self.assertEqual(s.show_skips("/shows/a"), (90_000, 120_000))
            self.assertEqual(s.show_skips("/shows/b"), (0, 0))
            s.set_show_skip("/shows/a", "intro", 0)
            self.assertEqual(s.show_skips("/shows/a"), (0, 120_000))
            s.set_show_skip("/shows/a", "credits", 0)
            self.assertNotIn("/shows/a", s.data["show_skips"])
            s.data["show_skips"]["/x"] = {"intro": "junk", "credits": -5}     # a hand-edited file
            self.assertEqual(s.show_skips("/x"), (0, 0))

    def test_intro_chapter(self):
        chapters = [(0, " Opening"), (90_000, "Part A"), (1_300_000, "Ending")]
        self.assertEqual(intro_skip_target(chapters, 5_000), 90_000)
        self.assertIsNone(intro_skip_target(chapters, 95_000))
        self.assertIsNone(intro_skip_target(chapters, 1_310_000))
        for name in ("OP", "Intro", "Opening Credits", "opening song"):
            self.assertEqual(intro_skip_target([(0, "Recap"), (10, name), (50, "A")], 20), 50, name)
        self.assertIsNone(intro_skip_target([(0, "Operation"), (10, "A")], 5))      # a word that starts with op
        self.assertIsNone(intro_skip_target([(0, "Prologue")], 5))


class Lines(unittest.TestCase):
    CUES = [(2000, 4000, "a"), (10000, 12000, "b"), (20000, 23000, "c")]

    def test_jumps(self):
        c = self.CUES
        self.assertEqual(line_target(c, 11000, 0, "next"), 20050)
        self.assertEqual(line_target(c, 11000, 0, "prev"), 2050)        # just after b started: the one before
        self.assertEqual(line_target(c, 15000, 0, "prev"), 10050)       # well into b: b again
        self.assertEqual(line_target(c, 15000, 0, "again"), 10050)
        self.assertIsNone(line_target(c, 21000, 0, "next"))
        self.assertIsNone(line_target(c, 1000, 0, "prev"))
        self.assertEqual(line_target(c, 1000, 0, "next"), 2050)
        self.assertEqual(line_target(c, 1000, 0, "again"), 2050)
        # the subtitle delay moves every line
        self.assertEqual(line_target(c, 11000, 500, "next"), 20550)
        self.assertEqual(line_target(c, 10200, 500, "prev"), 2550)
        self.assertIsNone(line_target([], 0, 0, "next"))

    def test_text_at_and_overlaps(self):
        c = self.CUES + [(21000, 22000, "overlap")]
        c.sort()
        self.assertEqual(text_at(c, 3000), "a")
        self.assertEqual(text_at(c, 5000), "")
        self.assertEqual(text_at(c, 21500), "overlap")
        self.assertEqual(text_at(c, 22500), "c")
        self.assertEqual(text_at(c, 2200, delay=500), "")
        self.assertEqual(text_at(c, 2600, delay=500), "a")

    def test_cache_reads_again_when_the_file_changes(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.srt"
            f.write_text(SRT, encoding="utf-8")
            cache = CueCache()
            self.assertEqual([t for *_x, t in cache.get(str(f))], ["First line", "Second line", "Third line"])
            f.write_text("1\n00:00:01,000 --> 00:00:02,000\nNew\n", encoding="utf-8")
            os.utime(f, (time.time() + 5, time.time() + 5))
            self.assertEqual([t for *_x, t in cache.get(str(f))], ["New"])
            self.assertEqual(cache.get(str(Path(d) / "missing.srt")), [])
            self.assertEqual(cache.get(""), [])


class WindowSizes(unittest.TestCase):
    def test_sizes(self):
        # 1280x720 at 100%, nothing around it, plenty of room
        self.assertEqual(window_size_for((1280, 720), 1.0, 1.0, (0, 0), (1920, 1040)), (1280, 720))
        self.assertEqual(window_size_for((1280, 720), 0.5, 1.0, (0, 0), (1920, 1040)), (640, 360))
        # 150% display scaling: 1280 real pixels are 853 of Qt's
        self.assertEqual(window_size_for((1280, 720), 1.0, 1.5, (0, 0), (1280, 700)), (853, 480))
        # 200% of 1080p doesn't fit: as big as fits, same shape, panels around it kept
        self.assertEqual(window_size_for((1920, 1080), 2.0, 1.0, (300, 0), (1920, 1040)), (1920, 911))
        # as big as fits: here the height limits it
        self.assertEqual(window_size_for((1920, 1080), 0.0, 1.0, (0, 40), (1600, 900)), (1529, 900))
        self.assertIsNone(window_size_for((0, 0), 1.0, 1.0, (0, 0), (100, 100)))
        self.assertIsNone(window_size_for((10, 10), 1.0, 1.0, (200, 0), (100, 100)))


class Clips(unittest.TestCase):
    def test_names_and_options(self):
        self.assertEqual(safe_name('Show: "Episode" 1?  '), "Show Episode 1")
        self.assertEqual(safe_name("..."), "video")
        self.assertEqual(len(safe_name("x" * 200)), 60)
        with tempfile.TemporaryDirectory() as d:
            p = clip_prefix(d, "Ep 1", 61_000, 75_500)
            self.assertEqual(os.path.basename(p), "Ep 1 1.01-1.15")
            Path(p + ".mp4").write_bytes(b"x")
            self.assertEqual(os.path.basename(clip_prefix(d, "Ep 1", 61_000, 75_500)), "Ep 1 1.01-1.15 (2)")
            self.assertEqual(os.path.basename(clip_prefix(d, "Ep 1", 3_661_000, 3_700_000)), "Ep 1 1.01.01-1.01.40")
            self.assertRegex(os.path.basename(clip_prefix(d, "Live", None, None)), r"^Live \d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d$")
        opts = sout_options(r"C:\Videos\Pylon\a}b", 1000, 2500)
        self.assertEqual(opts[0], r":sout=#record{dst-prefix=C:\\Videos\\Pylon\\a\}b}")
        self.assertIn(":start-time=1.000", opts)
        self.assertIn(":stop-time=2.500", opts)
        self.assertNotIn(":start-time=0.000", sout_options("/x"))

    @unittest.skipIf(REAL_VLC is None, "needs VLC")
    def test_real_clip(self):
        import shutil
        import subprocess
        if not shutil.which("ffmpeg"):
            self.skipTest("needs ffmpeg to make a video")
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25",
                            "-f", "lavfi", "-i", "sine", "-t", "12", "-c:v", "libx264", "-g", "25", "-c:a", "aac",
                            str(src)], check=True)
            done, failed = [], []
            with patch.object(engine, "vlc", REAL_VLC):
                r = Recorder()
                r.finished.connect(done.append)
                r.failed.connect(failed.append)
                self.assertTrue(r.start(str(src), clip_prefix(d, "src", 4000, 7000), 4000, 7000))
                end = time.monotonic() + 20
                while not done and not failed and time.monotonic() < end:
                    wait(100)
            self.assertEqual(failed, [])
            self.assertTrue(done and os.path.getsize(done[0]) > 1000, done)
            out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                  done[0]], capture_output=True, text=True, encoding="utf-8").stdout
            self.assertAlmostEqual(float(out), 3.0, delta=1.2)     # starts at the keyframe at or before A


class Taskbars(unittest.TestCase):
    def test_progress_steps(self):
        self.assertEqual(progress_steps(0, 0), (0, 0))
        self.assertEqual(progress_steps(500, 1000), (500, 1000))
        self.assertEqual(progress_steps(5000, 1000), (1000, 1000))
        self.assertEqual(progress_steps(-5, 1000), (0, 1000))

    def test_only_on_windows(self):
        t = Taskbar()
        if sys.platform != "win32":
            self.assertFalse(t.start(1))
            t.update(True, 1, 2, True)          # nothing to tell
            t.close()
            return
        from PySide6.QtWidgets import QWidget
        w = QWidget()
        w.show()
        wait(200)
        self.assertTrue(t.start(int(w.winId())))
        t.update(True, 30_000, 60_000, True)
        t.update(False, 31_000, 60_000, True)
        self.assertEqual(t._shown[:3], (taskbar.TBPF_PAUSED, 517, 1000))
        t.close()
        w.close()

    def test_buttons_are_added_once_and_hidden_when_turned_off(self):
        """Windows only lets a window add its taskbar buttons once: turning the setting off hides them, and
        on again shows them with an update (faked COM, so it runs everywhere)."""
        import ctypes
        calls = []

        class Com:
            RELEASE = 2

            @staticmethod
            def call(_ptr, slot, _argtypes, *args):
                if slot in (taskbar.ADD_BUTTONS, taskbar.UPDATE_BUTTONS):
                    flags = args[2]._obj[0].dwFlags
                    calls.append((slot, flags))
                else:
                    calls.append((slot,))
                return 0
        t = Taskbar()
        t.ct, t.com, t.hwnd, t.ptr = ctypes, Com, 4242, object()
        t._hicon = lambda name: 0
        taskbar._HAS_BUTTONS.discard(4242)
        t._add_buttons()
        self.assertEqual(calls[-1][0], taskbar.ADD_BUTTONS)
        t.close()
        self.assertIn((taskbar.UPDATE_BUTTONS, taskbar.THBF_HIDDEN), calls)
        self.assertIsNone(t.ptr)
        t.ptr = object()                      # turned on again
        t._add_buttons()
        self.assertEqual(calls[-1], (taskbar.UPDATE_BUTTONS, taskbar.THBF_DISABLED))
        self.assertEqual([c[0] for c in calls].count(taskbar.ADD_BUTTONS), 1)
        t.ptr = None
        taskbar._HAS_BUTTONS.discard(4242)

    def test_icons_are_png(self):
        self.assertTrue(taskbar.icon_png("play").startswith(b"\x89PNG"))


class Power(unittest.TestCase):
    def test_commands(self):
        with patch.object(sys, "platform", "linux"):
            self.assertEqual(power_command("sleep"), ["systemctl", "suspend"])
            self.assertEqual(power_command("shutdown"), ["systemctl", "poweroff"])
            self.assertIn("shutdown", sleep_actions())
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(power_command("shutdown"), ["shutdown", "/s", "/t", "0"])
            self.assertIsNone(power_command("sleep"))          # powrprof's SetSuspendState
        with patch.object(sys, "platform", "darwin"):
            self.assertEqual(power_command("sleep"), ["pmset", "sleepnow"])
            self.assertNotIn("shutdown", sleep_actions())      # would need permission to control the Mac


# ============================================================================================ the engine
class EngineOptions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.temp.name) / "data.json"))
        self.e = Engine(self.store)

    def tearDown(self):
        self.temp.cleanup()

    def test_audio_and_video_options(self):
        e, s = self.e, self.store
        self.assertFalse([a for a in e._args() if a.startswith(("--audio-filter", "--audio-replay"))])
        s.set_setting("channels", "mono")
        s.set_setting("headphone_surround", True)
        e.pitch = 3
        s.set_setting("replay_gain", "album")
        args = e._args()
        self.assertIn("--audio-filter=mono:headphone:scaletempo_pitch", args)
        self.assertIn("--pitch-shift=3", args)
        self.assertIn("--audio-replay-gain-mode=album", args)
        e.pitch = 99
        self.assertIn("--pitch-shift=12", e._args())
        s.set_setting("replay_gain", "junk")
        self.assertFalse([a for a in e._args() if a.startswith("--audio-replay")])
        s.set_setting("deband", True)
        s.set_setting("denoise", True)
        e.sharpen = 0.5
        self.assertIn("--video-filter=sharpen:gradfun:hqdn3d", e._args())

    def test_changes_restart_only_when_needed(self):
        e = self.e
        restarts = []
        e.rebuild = lambda: restarts.append(1)
        e.current = "/x.mkv"
        with patch.object(Engine, "ok", new_callable=PropertyMock, return_value=True):
            channel = []

            class P:
                def audio_set_channel(self, n):
                    channel.append(n)
            e.player = P()
            self.assertFalse(e.set_channels("swap"))
            self.assertEqual(channel[-1], CHANNELS["swap"][1])
            self.assertTrue(e.set_channels("mono"))               # mono is an audio filter: a new player
            self.assertTrue(e.set_channels("left"))               # and leaving it too
            self.assertFalse(e.set_channels("right"))
            self.assertEqual(self.store.setting("channels"), "right")
            self.assertTrue(e.set_pitch(-2))
            self.assertFalse(e.set_pitch(-2))
            self.assertTrue(e.set_option_restart("deband", True))
            self.assertFalse(e.set_option_restart("deband", True))
            e.player = None
        self.assertEqual(len(restarts), 4)
        e.current = None
        self.assertFalse(e.set_option_restart("denoise", True))   # nothing playing: the next file
        self.assertTrue(e._args_stale)

    def test_fade_keeps_your_volume(self):
        e = self.e
        sent = []

        class P:
            def audio_set_volume(self, v):
                sent.append(v)

            def audio_get_volume(self):
                return sent[-1] if sent else 80
        with patch.object(Engine, "ok", new_callable=PropertyMock, return_value=True):
            e.player = P()
            e._audio_ready_at = 0
            e.set_volume(80)
            self.assertEqual(sent[-1], 80)
            e.set_fade(0.5)
            self.assertEqual(sent[-1], 40)
            self.assertEqual(e.volume(), 80)               # what you set, not what plays
            e.set_fade(0.1)
            self.assertEqual(sent[-1], 8)
            e.set_fade(1.0)
            self.assertEqual(sent[-1], 80)
            self.assertEqual(self.store.setting("volume"), 80)
            e.player = None


# ============================================================================================ the window
class WindowFeatures(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name) / "Show"
        self.dir.mkdir()
        self.film = self.dir / "Episode 01.mkv"
        self.film.write_bytes(b"x")
        self.srt = self.dir / "Episode 01.srt"
        self.srt.write_text(SRT, encoding="utf-8")
        self.ja = self.dir / "Episode 01.ja.srt"
        self.ja.write_text(SRT.replace("line", "ライン"), encoding="utf-8")
        self.win = make_window(self.temp.name)
        self.toasts = []
        self.win.toast = lambda text, *a, **k: self.toasts.append(text)
        e = self.win.engine
        self.t = [0]
        self.seeks = []
        e.time = lambda: self.t[0]
        e.length = lambda: 1_400_000
        e.seek = lambda ms: (self.seeks.append(ms), self.t.__setitem__(0, ms))

    def tearDown(self):
        close_window(self.win)
        self.temp.cleanup()

    def test_actions_are_in_the_shortcut_list(self):
        table = self.win._actions()
        for a in ("sub_prev_line", "sub_next_line", "sub_replay_line", "sub_lines", "second_subs", "skip_intro",
                  "copy_frame", "save_clip", "record", "trash", "window_fit"):
            self.assertIn(a, DEFAULT_SHORTCUTS)
            self.assertIn(a, table)
        self.assertEqual(DEFAULT_SHORTCUTS["sub_next_line"][1], "Alt+Right")
        self.assertEqual(DEFAULT_SHORTCUTS["trash"][1], "")          # never by accident

    def test_skip_intro_and_credits(self):
        w, e = self.win, self.win.engine
        e.current = str(self.film)
        self.assertEqual(w.set_show_skip("intro"), "Play to the end of the intro first")
        self.t[0] = 90_000
        self.assertEqual(w.set_show_skip("intro"), "Every file in this folder starts at 1:30")
        self.t[0] = 1_280_000
        self.assertEqual(w.set_show_skip("credits"), "The last 2:00 of every file in this folder is skipped")
        self.assertEqual(w.store.show_skips(str(self.dir)), (90_000, 120_000))
        self.assertIn("starts at 1:30 and skips the last 2:00", w.sidebar.skips_label.text())
        # a new episode starts after the intro, unless it resumes later than that
        other = str(self.dir / "Episode 02.mkv")
        self.assertEqual(w.skip_start(other, 0), 90_000)
        self.assertEqual(w.skip_start(other, 500_000), 500_000)
        self.assertEqual(w.skip_start("https://x.test/a.m3u8", 0), 0)
        # the credits: as if the file ended
        ended = []
        w._on_ended = lambda: ended.append(e.current)
        e.is_playing = lambda: True
        e.pause = lambda: None
        e.chapters = lambda: []
        self.t[0] = 1_200_000
        w._skip_tick()
        self.assertEqual(ended, [])
        self.t[0] = 1_281_000
        w._skip_tick()
        w._skip_tick()
        self.assertEqual(ended, [str(self.film)])                     # once
        self.assertIn("Skipped the credits", self.toasts)
        # the Skip intro button and key during a chapter called Opening
        e.chapters = lambda: [(0, "Opening", 0), (1, "Part A", 95_000)]
        self.t[0] = 10_000
        w._skip_tick()
        self.assertFalse(w.bottom.skip.isHidden())
        self.assertEqual(w.skip_intro(), "Skipped the intro")
        self.assertEqual(self.seeks[-1], 95_000)
        w._skip_tick()
        self.assertTrue(w.bottom.skip.isHidden())
        e.chapters = lambda: []
        self.assertEqual(w.skip_intro(), "No intro to skip here")
        self.t[0] = 1000
        self.assertEqual(w.skip_intro(), "Skipped the intro")          # the folder's own intro
        self.assertEqual(self.seeks[-1], 90_000)
        w.set_show_skip("intro", clear=True)
        self.assertEqual(w.store.show_skips(str(self.dir)), (0, 120_000))

    def test_line_jumps_list_and_second_subtitles(self):
        w, e = self.win, self.win.engine
        e.current = str(self.film)
        self.assertEqual(subtitle_file(e), str(self.srt))
        self.t[0] = 11_000
        self.assertEqual(w.sub_line("next"), "Next line")
        self.assertEqual(self.seeks[-1], 20_050)
        self.t[0] = 15_000
        self.assertEqual(w.sub_line("again"), "This line again")
        self.assertEqual(self.seeks[-1], 10_050)
        w.sidebar.refresh_sub_lines()
        self.assertTrue(w.sidebar.line_next.isEnabled())
        items = [w.sidebar.second_combo.itemText(i) for i in range(w.sidebar.second_combo.count())]
        self.assertEqual(items[0], "Off")
        self.assertIn("Episode 01.ja.srt", items)
        self.assertEqual(items[-1], "Choose a file…")
        # the list of lines jumps where you click
        w.show_sub_lines()
        dlg = [c for c in w.children() if c.__class__.__name__ == "SubtitleLinesDialog"][-1]
        self.assertEqual(dlg.list.count(), 3)
        dlg.search.setText("third")
        self.assertEqual([dlg.list.item(i).isHidden() for i in range(3)], [True, True, False])
        dlg._go(dlg.list.item(2))
        self.assertEqual(self.seeks[-1], 20_050)
        dlg.close()
        # the second file at the top
        self.assertIsNone(w.toggle_second_subs())
        self.assertEqual(w.second_sub_path, str(self.ja))
        self.assertEqual(w.sidebar.second_combo.currentData(), str(self.ja))   # the panel shows it too
        w.show()
        w.stage.setCurrentIndex(1)
        wait(100)
        self.t[0] = 21_000
        w._second_tick()
        self.assertEqual(w.second_sub.text, "Third ライン")
        self.assertTrue(w.second_sub.isVisible())
        self.t[0] = 30_000
        w._second_tick()
        self.assertFalse(w.second_sub.isVisible())
        w.toggle_second_subs()
        self.assertEqual(w.second_sub_path, "")
        self.assertEqual(w.sidebar.second_combo.currentData(), "")
        # the line list follows the file: one list at a time, closed when another file starts
        w.show_sub_lines()
        w.show_sub_lines()
        wait(50)
        dlgs = [c for c in w.children() if c.__class__.__name__ == "SubtitleLinesDialog" and c.isVisible()]
        self.assertEqual(len(dlgs), 1)
        w._extras_new_media()
        wait(50)
        self.assertIsNone(w._lines_dlg)
        # other episodes' files in a shared Subs folder aren't offered as second subtitles
        subs = self.dir / "Subs"
        subs.mkdir()
        for name in ("Show S01E02.en.srt", "Show S01E01.en.srt", "English.srt"):
            (subs / name).write_text(SRT, encoding="utf-8")
        ep = self.dir / "Show S01E01.mkv"
        ep.write_bytes(b"x")
        e.current = str(ep)
        names = [os.path.basename(p) for p in w.second_sub_choices()]
        self.assertIn("Show S01E01.en.srt", names)
        self.assertIn("English.srt", names)
        self.assertNotIn("Show S01E02.en.srt", names)
        e.current = str(self.film)
        import shutil
        shutil.rmtree(subs)
        # no subtitle file: says so
        self.srt.unlink()
        self.ja.unlink()
        self.assertIn("need a subtitle file", w.sub_line("next"))
        self.assertIn("No second subtitle file", w.toggle_second_subs())

    def test_copy_frame(self):
        w, e = self.win, self.win.engine
        e.current = str(self.film)
        w.stage.setCurrentIndex(1)

        def snap(path):
            img = QImage(8, 6, QImage.Format_RGB32)
            img.fill(0x336699)
            return img.save(path)
        e.snapshot = snap
        self.assertEqual(w.copy_frame(), "Picture copied")
        self.assertEqual(QApplication.clipboard().image().size().width(), 8)
        e.snapshot = lambda p: False
        self.assertEqual(w.copy_frame(), "Couldn't copy the picture")

    def test_recycle_bin(self):
        w, e = self.win, self.win.engine
        other = self.dir / "Episode 02.mkv"
        other.write_bytes(b"y")
        w.store.add_recent(str(other), "")
        w.queue = [{"path": str(self.film)}, {"path": str(other)}]
        w.qindex = 0
        trashed = []
        with patch.object(window_extras.QFile, "moveToTrash",
                          lambda p: (trashed.append(p), os.remove(p), (True, "bin/" + p))[2]):
            w.trash_path(str(other))
        self.assertEqual(trashed, [str(other)])
        self.assertEqual([q["path"] for q in w.queue], [str(self.film)])
        self.assertNotIn(str(other), [r["path"] for r in w.store.data["recent"]])
        self.assertIn("Moved Episode 02", self.toasts[-1])
        # the file playing: let go of it first, then it goes
        e.current = str(self.film)
        moved = []
        w.play_next = lambda user=False: False
        w.close_media = lambda: moved.append("closed")
        with patch.object(window_extras.QFile, "moveToTrash", lambda p: (trashed.append(p), True)[1]):
            self.assertIsNone(w.trash_current())
            self.assertEqual(moved, ["closed"])
            wait(1100)
        self.assertEqual(trashed[-1], str(self.film))
        e.current = "https://x.test/live"
        self.assertIn("Only files", w.trash_current())
        # a folder (a DVD folder in Recent) is never moved
        folder = self.dir / "DVD"
        folder.mkdir()
        with patch.object(window_extras.QFile, "moveToTrash", lambda p: (trashed.append(p), True)[1]):
            self.assertFalse(w.trash_file(str(folder)))
        self.assertNotEqual(trashed[-1], str(folder))

    def test_clip_and_record_messages(self):
        w, e = self.win, self.win.engine
        e.current = str(self.film)
        self.assertIn("Mark a part", w.save_clip())
        self.assertIn("Recording is for streams", w.toggle_record())
        w.ab_loop = [10_000, 20_000]
        started = []
        w.clipper.start = lambda target, prefix, a, b: (started.append((target, a, b)), True)[1]
        with patch.object(clips, "clips_dir", lambda: self.temp.name), \
                patch.object(window_extras, "clips_dir", lambda: self.temp.name):
            self.assertEqual(w.save_clip(), "Saving 0:10 – 0:20 as a clip")
        self.assertEqual(started, [(str(self.film), 10_000, 20_000)])
        e.current = "https://x.test/live.m3u8"
        self.assertIn("record a stream instead", w.save_clip())
        rec = []
        w.recorder.start = lambda target, prefix, a=None, b=None, extra=None: (rec.append(extra), True)[1]
        w.recorder.busy = lambda: bool(rec)
        e.url_options[e.current] = [":http-referrer=https://x.test/"]
        with patch.object(window_extras, "clips_dir", lambda: self.temp.name):
            self.assertEqual(w.toggle_record(), "Recording the stream to your Videos folder")
        self.assertIn(":http-referrer=https://x.test/", rec[0])
        self.assertEqual(w.sidebar.record_btn.text(), "Stop recording")
        w.recorder.stop = lambda: rec.clear()
        self.assertIsNone(w.toggle_record())      # the recorder's own "Recording saved to …" stays up
        self.assertEqual(w.sidebar.record_btn.text(), "Record stream")

    def test_window_size_and_full_screen_screen(self):
        w, e = self.win, self.win.engine
        w.show()
        wait(100)
        e.current = str(self.film)
        e.video_size = lambda: (480, 270)
        e._turned = lambda: False
        dpr = w.devicePixelRatioF()
        self.assertEqual(w.size_window_to_video(1.0), "Window: 100%")
        wait(100)
        self.assertAlmostEqual(w.video.width(), max(w.minimumWidth(), round(480 / dpr)), delta=2)
        e.video_size = lambda: (0, 0)
        self.assertEqual(w.size_window_to_video(1.0), "No picture to size the window to")
        self.assertIsNone(w.fullscreen_screen())
        w.store.set_setting("fullscreen_screen", "no such screen")
        self.assertIsNone(w.fullscreen_screen())
        self.assertEqual(w.screen_choices()[0], ("", "The screen Pylon is on"))
        self.assertGreaterEqual(len(w.screen_choices()), 2)

    def test_sleep_timer_endings(self):
        w, e = self.win, self.win.engine
        fades = []
        e.set_fade = fades.append
        e.pause = lambda: None
        w.store.set_setting("sleep_action", "quit")
        w.set_sleep_timer(15)
        w._sleep_tick(w._sleep_deadline - 30)
        self.assertAlmostEqual(fades[-1], 0.5, places=2)
        self.assertEqual(w.sidebar.sleep_label.text(), "Quitting in 0:30")
        closed = []
        w.close = lambda: closed.append(1)
        w._sleep_tick(w._sleep_deadline + 1)
        self.assertEqual(fades[-1], 1.0)
        self.assertIn("Sleep timer: quitting", self.toasts)
        wait(1300)
        self.assertEqual(closed, [1])
        # shut down waits and can be cancelled
        w.store.set_setting("sleep_action", "shutdown" if "shutdown" in sleep_actions() else "sleep")
        done = []
        w.do_power = done.append
        w.sleep_timer_ended()
        self.assertIsNotNone(w._power_box)
        self.assertIn("30 seconds", w._power_box.text())
        w._power_box.reject()
        wait(50)
        self.assertEqual(done, [])
        self.assertTrue(any(t.startswith("Sleep timer: won't") for t in self.toasts))
        # when the countdown runs out it goes ahead, without saying it won't
        self.toasts.clear()
        with patch.object(window_extras, "POWER_WAIT_S", 1):
            w.sleep_timer_ended()
            self.assertEqual(w._power_box.button(QMessageBox.Cancel).icon().isNull(), True)
            wait(2300)
        self.assertEqual(len(done), 1)
        self.assertIsNone(w._power_box)
        self.assertFalse(any("won't" in t for t in self.toasts), self.toasts)
        # fading turned off during the last minute: the full volume comes back
        w.set_sleep_timer(15)
        w._sleep_tick(w._sleep_deadline - 30)
        self.assertLess(fades[-1], 1.0)
        w.store.set_setting("sleep_fade", False)
        w._sleep_tick(w._sleep_deadline - 29)
        self.assertEqual(fades[-1], 1.0)
        w.store.set_setting("sleep_fade", True)
        w.set_sleep_timer(0)
        # the panel's choice
        i = w.sidebar.sleep_action.findData("pause")
        w.sidebar.sleep_action.activated.emit(i)
        self.assertEqual(w.store.setting("sleep_action"), "pause")
        # "at the end of this file" says the ending picked now, also when it's changed afterwards
        w.set_sleep_timer(-1)
        self.assertEqual(w.sidebar.sleep_label.text(), "At the end of this file: pause")
        w.sidebar.sleep_action.activated.emit(w.sidebar.sleep_action.findData("quit"))
        self.assertEqual(w.sidebar.sleep_label.text(), "At the end of this file: quit Pylon")
        w.set_sleep_timer(0)
        w.sidebar.sleep_action.activated.emit(w.sidebar.sleep_action.findData("pause"))
        self.assertEqual(w.sidebar.sleep_label.text(), "")

    def test_panel_parts_and_menus(self):
        w, e = self.win, self.win.engine
        sb = w.sidebar
        restarted = []
        e.set_option_restart = lambda k, v: (restarted.append((k, v)), w.store.set_setting(k, v))[0]
        sb.deband.setChecked(True)
        sb.replay_gain.picked.emit("track")
        self.assertEqual(restarted, [("deband", True), ("replay_gain", "track")])
        sb._channels_picked("swap")
        self.assertEqual(w.store.setting("channels"), "swap")
        self.assertEqual(self.toasts[-1], "Channels: Swap left and right")
        e.current = str(self.film)
        sb.extras_on_media()
        self.assertTrue(sb.intro_btn.isEnabled())
        self.assertFalse(sb.save_clip_btn.isEnabled())
        self.assertFalse(sb.record_btn.isEnabled())
        for build in (w.build_subs_menu, w.build_audio_menu, w.build_repeat_menu):
            m = build()
            self.assertTrue(m.actions())
        names = [a.text() for a in w.build_subs_menu().actions()]
        self.assertIn("Lines", names)
        self.assertIn("Second subtitles", names)

    def test_preferences(self):
        from app.dialogs import PreferencesDialog
        from PySide6.QtWidgets import QCheckBox, QComboBox
        dlg = PreferencesDialog(self.win)
        fit = dlg.findChild(QCheckBox, "fit_window")
        fit.setChecked(True)
        self.assertTrue(self.win.store.setting("fit_window"))
        where = dlg.findChild(QComboBox, "fullscreen_screen")
        self.assertEqual(where.itemData(0), "")
        dlg.close()


# ============================================================================================ fourth review pass
class FourthPass(unittest.TestCase):
    def test_srt_styling_tags_are_left_out(self):
        """{\\an8} and <i> in an SRT file don't show in the second subtitles or the All lines window."""
        from app.util import parse_subtitles
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.srt"
            f.write_text("1\n00:00:01,000 --> 00:00:03,000\n{\\an8}<i>Up here</i>\n\n"
                         "2\n00:00:04,000 --> 00:00:05,000\nA {brace} stays\n", encoding="utf-8")
            self.assertEqual([t for *_x, t in parse_subtitles(str(f))], ["Up here", "A {brace} stays"])

    @unittest.skipIf(REAL_VLC is None, "needs VLC")
    def test_chapters_are_read_without_leaking(self):
        """The Skip intro button asks for the chapters four times a second; python-vlc's own call never frees
        them, so the engine reads them itself and frees the list."""
        import shutil
        import subprocess
        try:
            import resource                 # memory use, as the system counts it (not on Windows)
        except ImportError:
            self.skipTest("measures memory with Linux's and macOS's resource module")
        if not shutil.which("ffmpeg"):
            self.skipTest("needs ffmpeg to make a video")
        with tempfile.TemporaryDirectory() as d:
            meta = Path(d) / "meta.txt"
            meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=Opening\n"
                            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=4000\nEND=8000\ntitle=Part A\n", encoding="utf-8")
            src = Path(d) / "ch.mkv"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-t", "8", "-i",
                            "testsrc=size=160x120:rate=10", "-i", str(meta), "-map", "0", "-map_metadata", "1",
                            "-map_chapters", "1", str(src)], check=True)
            inst = REAL_VLC.Instance(["--vout=dummy", "--aout=dummy", "--quiet"])
            player = inst.media_player_new()
            player.set_media(inst.media_new_path(str(src)))
            player.play()
            try:
                end = time.monotonic() + 10
                while player.get_chapter_count() < 2 and time.monotonic() < end:
                    wait(100)

                class Fake(Engine):
                    ok = True
                e = Fake.__new__(Fake)
                e.player = player
                with patch.object(engine, "vlc", REAL_VLC):
                    self.assertEqual([(i, n.strip(), t) for i, n, t in e.chapters()], [(0, "Opening", 0), (1, "Part A", 4000)])
                    for _ in range(2_000):              # warm up first: the player's own buffers settle
                        e.chapters()
                    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    for _ in range(30_000):
                        e.chapters()
                    grown = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before
                self.assertLess(grown, 2500, "KB")      # python-vlc's own call grows about 5,000 KB here
            finally:
                player.stop()
                player.release()
                inst.release()


class TrashInMenus(unittest.TestCase):
    """Move to the Trash removes the file itself, so in every list's menu it has a group of its own, apart
    from Remove from queue and Remove from Recent (which only forget the entry)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.file = Path(self.temp.name) / "Episode 01.mkv"
        self.file.write_bytes(b"x")
        self.win = make_window(self.temp.name)
        self.lib = self.win.library

    def tearDown(self):
        close_window(self.win)
        self.temp.cleanup()

    def menu(self, module, fn, lst):
        from PySide6.QtWidgets import QMenu
        shown = []

        class Recording(QMenu):
            def exec(menu, *args):
                shown.append(menu)
        with patch(module + ".QMenu", Recording):
            fn(lst.visualItemRect(lst.item(0)).center())
        return shown[0]

    def alone(self, m):
        acts = m.actions()
        i = next(i for i, a in enumerate(acts) if a.text().startswith("Move to the"))
        self.assertTrue(acts[i - 1].isSeparator(), [a.text() for a in acts])
        self.assertTrue(i == len(acts) - 1 or acts[i + 1].isSeparator(), [a.text() for a in acts])
        return [a.text() for a in acts]

    def test_queue_and_recent(self):
        w = self.win
        w.show()
        w.toggle_library(True)
        w.set_queue([{"path": str(self.file)}], -1)
        wait(100)
        self.alone(self.menu("app.library_queue", self.lib._queue_menu, self.lib.queue))
        w.store.add_recent(str(self.file), "")
        self.lib.refresh_recent()
        texts = self.alone(self.menu("app.library", self.lib._recent_menu, self.lib.recent_list))
        self.assertTrue(texts[-1].startswith("Move to the"))        # the last entry, after Remove from Recent
        self.assertIn("Remove from Recent", texts)

    def test_channels_apart_from_the_outputs(self):
        acts = self.win.build_audio_menu().actions()
        i = next(i for i, a in enumerate(acts) if a.text() == "Channels")
        self.assertTrue(acts[i - 1].isSeparator())


if __name__ == "__main__":
    unittest.main(verbosity=2)
