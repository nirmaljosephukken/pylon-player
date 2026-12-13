"""1.9.0: crop chain and accurate previews (#100), subtitles read aloud (#103).

- #100 crop chain: with "Cut off black bars first" ticked, a crop ratio or Fill first takes off the black bars
  baked into the picture (as Auto finds them), then cuts what's left to the ratio, or to the window's shape for
  Fill. VLC gets it as one "left+top+right+bottom" crop. A plain ratio still goes to VLC as before.
- #100 accurate previews only: a preview for every second (at most 3,600), shown only when taken within 0.6 s
  of the pointer; until then the time and how far along the previews are. Kept as JPEGs in an append-only
  cache that a file closed halfway carries on from.
- #103 read aloud: the subtitle file is read from start to end and each line is said as it comes up, following
  jumps, pauses, speed and the subtitle delay, with the computer's own voices (Windows speech, say on a Mac,
  espeak-ng or Speech Dispatcher on Linux). On Windows this also speaks through the real Windows speech, silently.
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from app import engine
REAL_VLC = engine.vlc
engine.vlc = None
from app import speech, thumbs
from app.engine import Engine
from app.speech import (EspeakVoice, NoVoice, SayVoice, SpdVoice, SubtitleReader, Voice, clean_line, make_voice,
                        sapi_rate)
from app.store import AUTO_CROP, FILL_CROP, Store, join_crop, ratio_label, split_crop
from app.thumbs import ThumbnailMaker, plan, prune_previews, to_jpeg
from app.window import MainWindow

app = QApplication.instance() or QApplication([])
HERE = Path(__file__).resolve().parent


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
    win.resize(640, 400)            # small, for the 150% laptop
    return win


def close_window(win):
    win.thumbs.cancel()
    win.borders.cancel()
    win.close()


# ============================================================================================ crop chain
class CropValues(unittest.TestCase):
    def test_split_join_and_labels(self):
        for value, parts in (("", (False, "")), (AUTO_CROP, (True, "")), ("16:10", (False, "16:10")),
                             ("auto+16:10", (True, "16:10")), (FILL_CROP, (False, FILL_CROP)),
                             ("auto+fill", (True, FILL_CROP)), ("221:100", (False, "221:100"))):
            self.assertEqual(split_crop(value), parts, value)
            self.assertEqual(join_crop(*parts), value)
        self.assertEqual(ratio_label("auto+16:10"), "16:10 after the black bars")
        self.assertEqual(ratio_label("auto+fill"), "Fill window after the black bars")
        self.assertEqual(ratio_label("auto+221:100"), "2.21:1 after the black bars")
        self.assertEqual(ratio_label(FILL_CROP), "Fill window")
        self.assertEqual(ratio_label(AUTO_CROP), "Auto")


class EngineChain(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.e = Engine(Store(str(Path(self.temp.name) / "data.json")))
        self.e.video_size = lambda: (1920, 1080)

    def tearDown(self):
        self.temp.cleanup()

    def test_bars_then_a_ratio(self):
        # The #100 case: a 4:3 show inside a 16:9 file, wanted at 16:10 on a 16:10 screen
        e = self.e
        e.live["crop"] = "auto+16:10"
        e.auto_borders = (240, 0, 240, 0)                 # what Auto found: a 1440x1080 (4:3) picture
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (240, 90, 240, 90))   # 1440x900 = 16:10
        self.assertEqual(e._crop_geometry(), "240+90+240+90")
        e.live["crop"] = "auto+16:9"
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (240, 135, 240, 135))  # 1440x810
        # a ratio wider than the picture cuts the sides instead
        e.live["crop"] = "auto+1:1"
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (420, 0, 420, 0))

    def test_bars_not_found_yet_or_none(self):
        e = self.e
        e.live["crop"] = "auto+16:10"
        e.auto_borders = None                              # still looking: the ratio on the whole picture
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (0, 0, 0, 0)[:0] or (96, 0, 96, 0))
        e.auto_borders = (0, 0, 0, 0)
        self.assertEqual(e._crop_geometry(), "96+0+96+0")

    def test_plain_ratio_is_cut_by_vlc_as_before(self):
        e = self.e
        e.live["crop"] = "16:10"
        e.auto_borders = (240, 0, 240, 0)                  # ignored without the black bars box
        self.assertEqual(e._crop_geometry(), "16:10")
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (96, 0, 96, 0))
        # an anamorphic PAL picture: the same sums as VLC's VoutDisplayCropRatio
        sar = Fraction(64, 45)
        e.live["crop"] = "4:3"
        vw, vh, num, den = 720, 576, 4, 3
        scaled_w = vh * num * sar.denominator // den // sar.numerator
        left = (vw - scaled_w) // 2
        self.assertEqual(e._crop_borders(vw, vh, sar), (left, 0, vw - left - scaled_w, 0))

    def test_fill_window(self):
        e = self.e
        e.live["crop"] = FILL_CROP
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (0, 0, 0, 0))    # window size not known
        e.area = (1600, 1000)
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (96, 0, 96, 0))
        e.area = (1000, 1000)
        self.assertEqual(e._crop_geometry(), "420+0+420+0")
        e.live["crop"] = "auto+fill"
        e.auto_borders = (240, 0, 240, 0)
        e.area = (1600, 1000)
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (240, 90, 240, 90))
        # a picture turned a quarter is cropped before VLC turns it, so the window's shape is turned too
        e.live["crop"] = FILL_CROP
        e.transform = "90"
        e.area = (1000, 1600)
        self.assertEqual(e._crop_borders(1920, 1080, Fraction(1)), (96, 0, 96, 0))

    @patch.object(Engine, "ok", new_callable=PropertyMock, return_value=True)
    def test_area_changes_recrop_only_for_fill(self, _ok):
        e = self.e
        calls = []
        e._apply_crop = lambda: calls.append(e.live["crop"])
        e.live["crop"] = "16:10"
        e.set_area(800, 500)
        self.assertEqual(calls, [])
        e.live["crop"] = FILL_CROP
        e.set_area(1600, 1000)                             # same shape: same crop
        self.assertEqual(calls, [])
        e.set_area(1000, 1000)
        self.assertEqual(calls, [FILL_CROP])
        e.set_area(0, 0)
        self.assertIsNone(e.area)


class WindowChain(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.win = make_window(self.temp.name)
        self.toasts = []
        self.win.toast = lambda text, *a, **k: self.toasts.append(text)
        self.film = str(Path(self.temp.name) / "Show" / "Pokemon 01.mp4")
        self.started = []
        e = self.win.engine
        e.current = self.film
        self.patches = [patch.object(e, "length", lambda: 1_500_000), patch.object(e, "video_size", lambda: (1920, 1080)),
                        patch.object(self.win.borders, "start", lambda *a: self.started.append(a) or True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        close_window(self.win)
        self.temp.cleanup()

    def test_ticking_the_box_then_a_ratio(self):
        w, e, sb = self.win, self.win.engine, self.win.sidebar
        sb.crop_bars.setChecked(True)
        self.assertTrue(w.store.setting("crop_bars_first"))
        self.assertEqual(e.live["crop"], "")                # nothing picked yet: nothing happens
        sb._crop_picked("16:10")
        self.assertEqual(e.live["crop"], "auto+16:10")
        self.assertEqual(self.toasts[-1], "Crop: looking for black bars, then 16:10")
        self.assertEqual(len(self.started), 1)
        w._auto_crop_found(self.film, (240, 0, 240, 0))
        self.assertEqual(e.auto_borders, (240, 0, 240, 0))
        self.assertEqual(self.toasts[-1], "Crop: cut off the black bars, cropped to 16:10")
        self.assertEqual(e._crop_geometry(), "240+90+240+90")
        # Fill next: the bars are known for this file, so it's straight away
        sb._crop_picked(FILL_CROP)
        self.assertEqual(e.live["crop"], "auto+fill")
        self.assertEqual(self.toasts[-1], "Crop: cut off the black bars, cropped to Fill window")
        # unticking keeps the shape and drops the bars
        sb.crop_bars.setChecked(False)
        self.assertEqual(e.live["crop"], FILL_CROP)
        self.assertEqual(self.toasts[-1], "Crop: Fill window")
        sb.crop_bars.setChecked(True)
        self.assertEqual(e.live["crop"], "auto+fill")

    def test_no_crop_and_auto_ignore_the_box(self):
        e, sb = self.win.engine, self.win.sidebar
        sb.crop_bars.setChecked(True)
        sb._crop_picked(AUTO_CROP)
        self.assertEqual(e.live["crop"], AUTO_CROP)
        sb._crop_picked("")
        self.assertEqual(e.live["crop"], "")

    def test_rows_follow_the_value(self):
        sb = self.win.sidebar
        sb.select_crop("auto+4:3")
        self.assertTrue(sb.crop_bars.isChecked())
        self.assertEqual(sb.crop.values[sb.crop.group.checkedId()], "4:3")
        sb.select_crop("4:3")
        self.assertFalse(sb.crop_bars.isChecked())
        sb.select_crop(AUTO_CROP)
        self.assertEqual(sb.crop.values[sb.crop.group.checkedId()], AUTO_CROP)

    def test_next_crop_key_keeps_the_box(self):
        w, e = self.win, self.win.engine
        w.store.set_setting("crop_bars_first", True)
        self.assertEqual(w._act_cycle_chip("cycle_crop"), "Crop: looking for black bars, then 16:9")
        self.assertEqual(e.live["crop"], "auto+16:9")
        w._auto_crop_found(self.film, (240, 0, 240, 0))
        w._act_cycle_chip("cycle_crop")
        self.assertEqual(e.live["crop"], "auto+16:10")
        e.live["crop"] = "auto+1:1"                         # the last ratio: Fill comes after the ratios
        w._act_cycle_chip("cycle_crop")
        self.assertEqual(e.live["crop"], "auto+fill")
        w._act_cycle_chip("cycle_crop")
        self.assertEqual(e.live["crop"], "")
        self.assertEqual(len(self.started), 1)              # looked through the file once

    def test_presets_and_streams(self):
        w, e = self.win, self.win.engine
        with patch.object(e, "apply_live", lambda: None):
            w.apply_preset({"crop": "auto+16:10"}, live=True)
        self.assertEqual(len(self.started), 1)
        self.assertTrue(w.sidebar.crop_bars.isChecked())
        e.current, e.auto_borders = "https://cdn.example/show.m3u8", None
        self.assertEqual(w.choose_crop("auto+16:10"), "Crop: finding black bars works on files on this computer")

    def test_window_size_reaches_the_engine(self):
        w = self.win
        w.video.resize(500, 300)
        w.video.resized.emit()
        self.assertEqual(w.engine.area, (w.video.width(), w.video.height()))


# ============================================================================================ previews
class FakeGrabber:
    """Stands in for FrameGrabber: each picture's brightness says the time it was taken at."""
    made = []

    def __init__(self, path, w, h, stop):
        self.w, self.h, self.stop = w, h, stop
        FakeGrabber.made.append(self)
        self.captured = []

    def open(self):
        return True

    def capture(self, target, within=thumbs.ARRIVE_MS):
        if self.stop.is_set():
            return None, None
        self.captured.append(target)
        img = QImage(self.w, self.h, QImage.Format_RGB32)
        img.fill(QColor(target // 1000 % 256, 0, 0))
        if FakeGrabber.stop_after and len(self.captured) >= FakeGrabber.stop_after:
            self.stop.set()
        return img, target + 40

    def pause(self):
        pass

    def close(self):
        pass


FakeGrabber.stop_after = 0


class AccuratePreviews(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cache = Path(self.temp.name) / "thumbs"
        self.cache.mkdir()
        self.film = Path(self.temp.name) / "film.mkv"
        self.film.write_bytes(b"x" * 100)
        self.patches = [patch.object(thumbs, "_cache_dir", lambda: str(self.cache)),
                        patch.object(thumbs, "FrameGrabber", FakeGrabber),
                        patch.object(thumbs.engine_mod, "vlc", object())]
        for p in self.patches:
            p.start()
        FakeGrabber.made, FakeGrabber.stop_after = [], 0

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.temp.cleanup()

    def test_plan(self):
        self.assertEqual(plan(1_440_000, False), (9600, 150))       # a 24-minute episode, as before
        self.assertEqual(plan(1_440_000, True), (1000, 1440))      # one a second
        self.assertEqual(plan(10_800_000, True), (3000, 3600))     # a three-hour film: at most 3,600
        self.assertEqual(plan(7_200_000, True), (2000, 3600))
        self.assertEqual(plan(500, True), (1000, 1))
        self.assertEqual(thumbs.near_ms(1000, True), 600)

    def run_maker(self, accurate=True, length=60_000):
        m = ThumbnailMaker()
        m.start(str(self.film), length, (1920, 1080), accurate)
        for _ in range(200):
            if not m.busy() or (FakeGrabber.made and FakeGrabber.made[-1].stop.is_set()):
                break
            if m.done():
                break
            time.sleep(0.02)
        return m

    def test_only_close_previews_and_progress(self):
        FakeGrabber.stop_after = 20
        m = self.run_maker()
        m.cancel(wait=True)
        m = ThumbnailMaker()
        with patch.object(m, "_start_worker", lambda *a: None):
            m.start(str(self.film), 60_000, (1920, 1080), True)    # reads what was made, doesn't carry on here
        self.assertTrue(m.accurate)
        self.assertEqual(m.total, 60)
        self.assertAlmostEqual(m.progress(), 20 / 60)
        self.assertFalse(m.done())
        # the first 20 made: every 8th second, then 1-7, 9-15, ...
        img, t = m.preview_at(16_000)
        self.assertEqual(t, 16_040)
        self.assertEqual(QColor(img.pixel(5, 5)).red() // 4, 16 // 4)    # the picture from 16 s (JPEG rounds)
        self.assertEqual(m.preview_at(16_700), (None, None))                 # 0.66 s off: not accurate enough
        self.assertEqual(m.preview_at(20_500), (None, None))
        m.accurate = False
        self.assertEqual(m.preview_at(16_700)[1], 16_040)                     # the usual previews would show it

    def test_a_file_closed_halfway_carries_on(self):
        FakeGrabber.stop_after = 25
        m = self.run_maker()
        m.cancel(wait=True)
        first = FakeGrabber.made[0].captured
        self.assertEqual(len(first), 25)
        FakeGrabber.stop_after = 0
        m = self.run_maker()
        for _ in range(200):
            if m.done():
                break
            time.sleep(0.02)
        self.assertTrue(m.done(), m.progress())
        second = FakeGrabber.made[1].captured
        self.assertEqual(len(second), 35)                   # only the ones still missing
        self.assertFalse(set(first) & set(second))
        m.cancel(wait=True)
        # and next time everything comes from the cache, with no worker
        FakeGrabber.made = []
        m = ThumbnailMaker()
        m.start(str(self.film), 60_000, (1920, 1080), True)
        self.assertTrue(m.done())
        self.assertFalse(m.busy())
        self.assertEqual(FakeGrabber.made, [])
        self.assertEqual(sorted(m.timestamps.values()), [i * 1000 + 40 for i in range(60)])
        names = sorted(os.listdir(self.cache))
        self.assertEqual(len(names), 2, names)
        self.assertTrue(names[0].endswith("-a.pv") and names[1].endswith("-a.pv.json"), names)
        # the usual previews are a separate cache, so switching back and forth keeps both
        m.cancel(wait=True)
        m = self.run_maker(accurate=False)
        m.cancel(wait=True)
        self.assertEqual(len(os.listdir(self.cache)), 4)

    def test_a_cancelled_worker_never_mixes_up_the_cache(self):
        """The file reopened while a cancelled worker is still taking its last picture: the new worker waits
        for it, so the cache it leaves never points at another second's picture (third review pass)."""
        import threading
        gate, holding = threading.Event(), threading.Event()

        class SlowFirst(FakeGrabber):
            def capture(self, target, within=thumbs.ARRIVE_MS):
                if self is FakeGrabber.made[0] and len(self.captured) == 10:
                    holding.set()
                    gate.wait(5)                    # a picture still on its way when the file is closed
                    self.captured.append(target)
                    img = QImage(self.w, self.h, QImage.Format_RGB32)
                    img.fill(QColor(target // 1000 % 256, 0, 0))
                    return img, target + 40
                return super().capture(target, within)

        with patch.object(thumbs, "FrameGrabber", SlowFirst):
            a = ThumbnailMaker()
            a.start(str(self.film), 60_000, (1920, 1080), True)
            self.assertTrue(holding.wait(5))
            a.cancel()                              # doesn't wait, as when the window opens another file
            b = ThumbnailMaker()
            b.start(str(self.film), 60_000, (1920, 1080), True)
            time.sleep(0.3)
            gate.set()
            for _ in range(300):
                if b.done() and not a.busy():
                    break
                time.sleep(0.02)
            self.assertTrue(b.done(), b.progress())
            b.cancel(wait=True)
            a.cancel(wait=True)
        c = ThumbnailMaker()
        with patch.object(c, "_start_worker", lambda *a: None):
            c.start(str(self.film), 60_000, (1920, 1080), True)
        self.assertTrue(c.done(), c.progress())
        for sec in range(60):
            img, t = c.preview_at(sec * 1000)
            self.assertEqual(t, sec * 1000 + 40)
            self.assertEqual(QColor(img.pixel(5, 5)).red() // 4, sec // 4, sec)

    def test_prune(self):
        for n in ("old.jpg", "old.json"):                   # 1.8.2 contact sheets
            (self.cache / n).write_bytes(b"x")
        for i, size in enumerate((500, 400, 300)):
            (self.cache / f"f{i}.pv").write_bytes(b"x" * size)
            (self.cache / f"f{i}.pv.json").write_text("{}", encoding="utf-8")
            os.utime(self.cache / f"f{i}.pv", (1000 + i, 1000 + i))
        prune_previews(str(self.cache), keep_files=10, keep_bytes=750)
        self.assertEqual(sorted(os.listdir(self.cache)), ["f1.pv", "f1.pv.json", "f2.pv", "f2.pv.json"])
        prune_previews(str(self.cache), keep_files=1)
        self.assertEqual(sorted(os.listdir(self.cache)), ["f2.pv", "f2.pv.json"])

    def test_jpeg_round_trip_is_small(self):
        img = QImage(320, 180, QImage.Format_RGB32)
        img.fill(QColor(90, 120, 30))
        data = to_jpeg(img)
        self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertLess(len(data), 20_000)


class WindowPreviews(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.win = make_window(self.temp.name)

    def tearDown(self):
        close_window(self.win)
        self.temp.cleanup()

    def test_setting_reaches_the_maker_and_the_hover_says_how_far(self):
        w, e = self.win, self.win.engine
        e.current = str(Path(self.temp.name) / "film.mkv")
        got = []
        with patch.object(e, "length", lambda: 60_000), patch.object(e, "video_size", lambda: (1920, 1080)), \
                patch.object(w.thumbs, "start", lambda *a: got.append(a)):
            w.start_previews()
            w.store.set_setting("accurate_previews", True)
            w.restart_previews()
        self.assertEqual([a[3] for a in got], [False, True])
        w.thumbs.path, w.thumbs.accurate, w.thumbs.step, w.thumbs.total = e.current, True, 1000, 60
        w.thumbs.frames = {i: b"" for i in range(15)}
        shown = []
        with patch.object(w.seek_preview, "show_at", lambda *a: shown.append(a)):
            w._seek_hover(30_000, 10)
        self.assertEqual(shown[-1][2], 30_000)
        self.assertIsNone(shown[-1][3])
        self.assertEqual(shown[-1][-1], "Previews 25%")
        w.thumbs.cancel()

    def test_preferences_box(self):
        from app.dialogs import PreferencesDialog
        w = self.win
        dlg = PreferencesDialog(w)
        try:
            from PySide6.QtWidgets import QCheckBox
            box = next(b for b in dlg.findChildren(QCheckBox) if b.text() == "Accurate previews only")
            with patch.object(w, "restart_previews") as restart:
                box.setChecked(True)
            self.assertTrue(w.store.setting("accurate_previews"))
            restart.assert_called_once()
            self.assertIn("every second", box.toolTip())
        finally:
            dlg.close()


@unittest.skipIf(REAL_VLC is None, "needs VLC")
class RealVlcAccurate(unittest.TestCase):
    def test_every_second_and_each_picture_from_its_time(self):
        sys.path.insert(0, str(HERE))
        from check_autocrop_previews import write_y4m
        with tempfile.TemporaryDirectory() as d:
            film = Path(d) / "counting.y4m"
            write_y4m(film, 160, 90, 12, 5, luma_for_second=lambda s: 20 + 15 * s)
            with patch.object(thumbs.engine_mod, "vlc", REAL_VLC), patch.object(thumbs, "_cache_dir", lambda: d):
                m = ThumbnailMaker()
                m.start(str(film), 12_000, (160, 90), True)
                for _ in range(600):
                    if m.done():
                        break
                    wait(100)
                self.assertTrue(m.done(), m.progress())
                for i in range(m.total):
                    img, t = m.preview_at(i * 1000 + 100)
                    self.assertIsNotNone(img, i)
                    self.assertLessEqual(abs(t - i * 1000), thumbs.ARRIVE_ACCURATE_MS + 200, (i, t))
                    shade = QColor(img.pixel(80, 45)).green()
                    second = min(range(12), key=lambda s: abs((20 + 15 * s - 16) * 255 / 219 - shade))
                    self.assertLessEqual(abs(second * 1000 - t), 1000, (i, t, second))
                m.cancel(wait=True)


# ============================================================================================ read aloud
class FakeVoice(Voice):
    def __init__(self):
        super().__init__()
        self.log = []

    def speak(self, text, boost=1.0):
        self.log.append(("say", text, round(boost, 2)))

    def stop(self):
        self.log.append(("stop",))

    def pause(self):
        self.log.append(("pause",))

    def resume(self):
        self.log.append(("resume",))

    def said(self):
        return [x[1] for x in self.log if x[0] == "say"]


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Lines(unittest.TestCase):
    def test_clean_line(self):
        self.assertEqual(clean_line("<i>Hello</i> there"), "Hello there")
        self.assertEqual(clean_line("{\\an8}Up here\\Nand here"), "Up here and here")
        self.assertEqual(clean_line("- Hi.\n- Hello."), "Hi. Hello.")
        self.assertEqual(clean_line("[DOOR SLAMS]"), "")
        self.assertEqual(clean_line("♪ la la la ♪"), "")
        self.assertEqual(clean_line("JOHN: Get down! (GUNSHOT)"), "Get down!")
        self.assertEqual(clean_line("JOHN: Get down! (GUNSHOT)", skip_sounds=False), "JOHN: Get down! (GUNSHOT)")
        self.assertEqual(clean_line("It's 5:30 now."), "It's 5:30 now.")
        self.assertEqual(clean_line("Well - maybe."), "Well - maybe.")
        self.assertEqual(clean_line("   "), "")

    def test_sapi_rate(self):
        self.assertEqual([sapi_rate(p) for p in (50, 100, 150, 200, 300)], [-6, 0, 4, 6, 10])


class Reader(unittest.TestCase):
    CUES = [(1000, 2500, "One."), (3000, 4000, "Two."), (3000, 4000, "<i>Too.</i>"), (6000, 7000, "[THUNDER]"),
            (8000, 9500, "Three."), (20_000, 22_000, "Four."), (30_000, 31_000, "Five.")]

    def setUp(self):
        self.voice, self.clock = FakeVoice(), Clock()
        self.r = SubtitleReader(self.voice, self.clock)
        self.r.set_cues(self.CUES)

    def play(self, start, end, step=100, rate=1.0, vlc_step=250):
        """Play from start to end: VLC's time moves in vlc_step steps, the reader is asked every step ms."""
        t = start
        while t <= end:
            self.r.update(t - t % vlc_step, True, rate)
            t += step * rate
            self.clock.t += step / 1000

    def test_every_line_once_on_time(self):
        self.play(0, 35_000)
        self.assertEqual(self.voice.said(), ["One.", "Two. Too.", "Three.", "Four.", "Five."])
        # each said within a tick of its start, though VLC's time only moves every 250 ms
        times = [t for t, _ in self.r.said]
        for got, want in zip(times, (1000, 3000, 8000, 20_000, 30_000)):
            self.assertTrue(want <= got <= want + 150, (got, want))

    def test_jumps(self):
        self.play(0, 3500)
        self.voice.log.clear()
        self.r.update(19_900, True)           # jump forward: nothing in between is said
        self.clock.t += 0.1
        self.play(20_000, 21_000)
        self.assertEqual(self.voice.log[0], ("stop",))
        self.assertEqual(self.voice.said(), ["Four."])
        self.voice.log.clear()
        self.r.update(500, True)              # back to the start: said again
        self.clock.t += 0.1
        self.play(600, 3200)
        self.assertEqual(self.voice.said(), ["One.", "Two. Too."])
        self.voice.log.clear()
        self.r.update(20_500, True)           # into the middle of a line that began 0.5 s ago: still said
        self.clock.t += 0.1
        self.r.update(20_600, True)
        self.assertEqual(self.voice.said(), ["Four."])
        self.voice.log.clear()
        self.r.update(8_900, True)            # 0.9 s into a line: too late, it would be out of step
        self.clock.t += 0.1
        self.play(9_000, 15_000)
        self.assertEqual(self.voice.said(), [])

    def test_pause_and_resume(self):
        self.play(0, 1100)
        self.r.update(1100, False)
        self.r.update(1100, False)
        self.assertEqual(self.voice.log[-1], ("pause",))
        self.assertEqual(self.voice.log.count(("pause",)), 1)
        self.clock.t += 30                    # a long pause isn't taken for a jump
        self.play(1100, 3100)
        self.assertIn(("resume",), self.voice.log)
        self.assertNotIn(("stop",), self.voice.log[self.voice.log.index(("resume",)):])
        self.assertEqual(self.voice.said(), ["One.", "Two. Too."])

    def test_speed_and_delay(self):
        self.play(0, 35_000, rate=2.0)
        self.assertEqual(self.voice.said(), ["One.", "Two. Too.", "Three.", "Four.", "Five."])
        self.voice.log.clear()
        self.r.set_cues(self.CUES)
        self.r.set_delay(2000)                # subtitles 2 s later: so is the voice
        self.play(0, 4500)
        self.assertEqual(self.voice.said(), ["One."])
        self.assertTrue(3000 <= self.r.said[-1][0] <= 3150, self.r.said[-1])

    def test_sound_descriptions_can_be_said(self):
        self.r.skip_sounds = False
        self.play(5000, 7000)
        self.assertEqual(self.voice.said(), ["[THUNDER]"])

    def test_long_line_with_little_time_is_read_faster(self):
        long = "This is a really rather long line of dialogue that nobody could say in one second."
        self.r.set_cues([(1000, 2000, long), (2200, 3000, "Next.")])
        self.play(0, 2500)
        boosts = [x[2] for x in self.voice.log if x[0] == "say"]
        self.assertEqual(boosts[0], speech.MAX_BOOST)
        self.assertEqual(boosts[1], 1.0)
        self.assertEqual(self.voice.line_rate(speech.MAX_BOOST), 180)
        self.assertEqual(self.voice.line_rate(0.5), 100)


class Engines(unittest.TestCase):
    def test_commands(self):
        v = EspeakVoice("/usr/bin/espeak-ng")
        v.set_rate(150)
        v.set_volume(50)
        v.set_voice("en-gb")
        self.assertEqual(v.command("Hi", v.line_rate()), ["/usr/bin/espeak-ng", "-s", "262", "-a", "100", "-v", "en-gb", "--", "Hi"])
        s = SayVoice("/usr/bin/say")
        s.set_volume(40)
        self.assertEqual(s.command("Hi", 100), ["/usr/bin/say", "-r", "185", "--", "[[volm 0.40]] Hi"])
        d = SpdVoice("/usr/bin/spd-say")
        self.assertEqual(d.command("-Hi", 300), ["/usr/bin/spd-say", "-w", "-P", "text", "-r", "100", "-i", "100", "--", "-Hi"])

    def test_voice_lists(self):
        s = SayVoice("/usr/bin/say")
        out = ("Alex                en_US    # Most people recognize me by my voice.\n"
               "Amélie              fr_CA    # Bonjour, je m’appelle Amélie.\n"
               "Eddy (English (UK)) en_GB    # Hello! My name is Eddy.\n")
        with patch.object(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, "")):
            self.assertEqual(s.voices(), [("", "Default voice"), ("Alex", "Alex (en_US)"), ("Amélie", "Amélie (fr_CA)"),
                                          ("Eddy (English (UK))", "Eddy (English (UK)) (en_GB)")])
        e = EspeakVoice("espeak-ng")
        out = ("Pty Language       Age/Gender VoiceName          File                 Other Languages\n"
               " 5  af              --/M      Afrikaans          gmw/af\n"
               " 2  en-gb           --/M      English_(Great_Britain) gmw/en            (en 2)\n")
        with patch.object(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, "")):
            self.assertEqual(e.voices(), [("", "Default voice"), ("af", "Afrikaans (af)"),
                                          ("en-gb", "English (Great Britain) (en-gb)")])

    def test_no_speech_program(self):
        with patch.object(sys, "platform", "linux"), patch.object(speech.shutil, "which", lambda p: None):
            v = make_voice()
        self.assertIsInstance(v, NoVoice)
        self.assertFalse(v.available())
        self.assertIn("espeak-ng", v.reason)

    def test_appimage_libraries_are_left_out(self):
        env = {"APPDIR": "/tmp/.mount_Pylon", "LD_LIBRARY_PATH": "/tmp/.mount_Pylon/usr/lib:/opt/lib",
               "PYTHONHOME": "/x", "HOME": "/home/me"}
        with patch.dict(os.environ, env, clear=True):
            got = speech._clean_env()
        self.assertEqual(got["LD_LIBRARY_PATH"], "/opt/lib")
        self.assertNotIn("PYTHONHOME", got)

    @unittest.skipUnless(sys.platform.startswith("linux") and speech.shutil.which("espeak-ng"), "needs espeak-ng")
    def test_real_espeak_starts_and_stops(self):
        v = make_voice()
        self.assertIsInstance(v, EspeakVoice)
        self.assertGreater(len(v.voices()), 5)
        v.set_volume(0)
        v.speak("This is a long sentence that takes a few seconds to say, so it is still going when we stop it.")
        time.sleep(0.2)
        v.pause()
        v.resume()
        v.stop()
        self.assertFalse(v.speaking())

    @unittest.skipUnless(sys.platform == "win32", "Windows speech")
    def test_real_windows_speech(self):
        v = make_voice()
        self.assertTrue(v.available(), v.reason)
        voices = v.voices()
        self.assertEqual(voices[0], ("", "Default voice"))
        self.assertGreater(len(voices), 1, "Windows lists no voices")
        v.set_volume(0)                                     # silent
        self.assertGreaterEqual(v.speak("Pylon", wait=True), 0)
        for vid, _name in voices[1:3]:
            v.set_voice(vid)
            self.assertGreaterEqual(v.speak("Hi", wait=True), 0, vid)
        v.set_voice("")
        v.set_rate(200)
        v.speak("This line is cut short by stop.")
        v.pause()
        v.resume()
        v.stop()
        v.close()


class WindowReadAloud(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        d = Path(self.temp.name) / "Show"
        d.mkdir()
        self.film = d / "Episode 01.mkv"
        self.film.write_bytes(b"x")
        self.srt = d / "Episode 01.srt"
        self.srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello.\n\n2\n00:00:03,000 --> 00:00:04,000\nBye.\n", encoding="utf-8")
        self.win = make_window(self.temp.name)
        self.toasts = []
        self.win.toast = lambda text, *a, **k: self.toasts.append(text)
        self.voice = FakeVoice()
        self.patch = patch.object(speech, "make_voice", lambda: self.voice)
        self.patch2 = patch("app.read_aloud.make_voice", lambda: self.voice)
        self.patch.start()
        self.patch2.start()

    def tearDown(self):
        self.patch.stop()
        self.patch2.stop()
        close_window(self.win)
        self.temp.cleanup()

    def test_reads_the_file_next_to_the_video_then_an_added_one(self):
        w, e, ra = self.win, self.win.engine, self.win.read_aloud
        e.current = str(self.film)
        ra.refresh()
        self.assertEqual(ra.files, [str(self.srt)])
        self.assertEqual(ra.source, str(self.srt))
        self.assertFalse(ra.timer.isActive())               # off until turned on
        self.assertEqual(w.do("read_aloud"), None)
        self.assertEqual(self.toasts[-1], "Read aloud: reading Episode 01.srt")
        self.assertTrue(ra.timer.isActive())
        self.assertTrue(w.sidebar.ra_on.isChecked())
        with patch.object(e, "time", lambda: 1050), patch.object(e, "is_playing", lambda: True), \
                patch.object(e, "rate", lambda: 1.0), patch.object(Engine, "ok", new_callable=PropertyMock, return_value=True):
            ra.tick()
        self.assertEqual(self.voice.said(), ["Hello."])
        # a downloaded subtitle file is read from then on
        other = Path(self.temp.name) / "Episode 01.en.srt"
        other.write_text("1\n00:00:05,000 --> 00:00:06,000\nHola.\n", encoding="utf-8")
        e.extra_subs.append(str(other))
        ra.refresh()
        self.assertEqual(ra.source, str(other))
        self.assertEqual([w.sidebar.ra_file.itemText(i) for i in range(w.sidebar.ra_file.count())],
                         ["Episode 01.srt", "Episode 01.en.srt"])
        ra.pick(str(self.srt))
        self.assertEqual(ra.source, str(self.srt))
        w.sidebar.ra_on.setChecked(False)
        self.assertFalse(w.store.setting("read_aloud"))
        self.assertFalse(ra.timer.isActive())
        self.assertEqual(self.toasts[-1], "Read aloud: off")

    def test_no_file_and_no_voice(self):
        w, e, ra = self.win, self.win.engine, self.win.read_aloud
        self.srt.unlink()
        e.current = str(self.film)
        ra.refresh()
        self.assertEqual(w.set_read_aloud(True), "Read aloud: on, but this video has no subtitle file to read")
        self.assertIn("can't be read aloud", w.sidebar.ra_note.text())
        ra._voice = NoVoice("Needs a speech program")
        self.assertEqual(w.set_read_aloud(True), "Read aloud: Needs a speech program")
        self.assertFalse(w.store.setting("read_aloud"))
        w.sidebar.refresh_read_aloud()
        self.assertFalse(w.sidebar.ra_on.isEnabled())

    def test_settings_and_menu(self):
        w, ra = self.win, self.win.read_aloud
        ra.set_rate(150)
        ra.set_volume(40)
        ra.set_voice("en-gb")
        ra.set_skip_sounds(False)
        self.assertEqual((self.voice.rate, self.voice.volume, self.voice.voice), (150, 40, "en-gb"))
        self.assertFalse(ra.reader.skip_sounds)
        self.assertEqual(w.store.setting("read_aloud_rate"), 150)
        m = w.build_subs_menu()
        texts = [a.text() for a in m.actions()]
        self.assertIn("Read aloud\tShift+R", texts)


if __name__ == "__main__":
    unittest.main(verbosity=2)
