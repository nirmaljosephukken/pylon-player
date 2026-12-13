"""1.8.2: auto crop (#100), more accurate seek previews (#100 comment), Network buffer for HLS/DASH (#99 question).

- #100: Crop > Auto finds black bars that are part of the picture itself (a 4:3 show uploaded as 16:9) in a few
  pictures spread over the file and crops them off with VLC's "left+top+right+bottom" form. A picture that is
  dark all over doesn't count, and an edge is cut only as far as every picture agrees.
- Seek previews: the worker waits until VLC is really at a jump's target before taking a picture, files it
  under the time it shows, and a hover shows only a frame close to the pointer; a resting pointer gets that
  exact frame.
- Network buffer: HLS and DASH keep 15 s behind live and up to 30 s ahead anyway, so 30 and 60 s stretch those.
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication
from app import engine
REAL_VLC = engine.vlc
engine.vlc = None
from app import autocrop, thumbs
from app.autocrop import BorderFinder, edges, find_borders
from app.engine import Engine
from app.store import AUTO_CROP, Store, ratio_label
from app.thumbs import FrameGrabber, ThumbnailMaker, to_jpeg
from app.window import MainWindow

app = QApplication.instance() or QApplication([])


def wait(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def picture(w, h, box, colour=QColor(150, 110, 70)):
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.fillRect(*box, colour)
    p.end()
    return img


def write_y4m(path, w, h, seconds, fps, box=None, luma_for_second=None):
    """A raw YUV4MPEG2 video VLC can play and jump around in, made without any encoder. Inside box (x, y, w, h)
    the picture has luma luma_for_second(s) (s = the second the frame belongs to), outside it is black."""
    x0, y0, bw, bh = box or (0, 0, w, h)
    with open(path, "wb") as f:
        f.write(f"YUV4MPEG2 W{w} H{h} F{fps}:1 Ip A1:1 C420jpeg\n".encode())
        chroma = bytes([128]) * ((w // 2) * (h // 2) * 2)
        for i in range(seconds * fps):
            v = luma_for_second(i // fps) if luma_for_second else 160
            row_in = bytes([0]) * x0 + bytes([v]) * bw + bytes([0]) * (w - x0 - bw)
            black = bytes([0]) * w
            luma = b"".join(row_in if y0 <= y < y0 + bh else black for y in range(h))
            f.write(b"FRAME\n" + luma + chroma)


class FindBars(unittest.TestCase):
    def test_sides_of_a_4_3_picture_in_a_16_9_frame(self):
        img = picture(640, 360, (80, 0, 480, 360))
        self.assertEqual(edges(img), (80, 0, 80, 0))
        # in source pixels (1920x1080: 240 each side), rounded up and even
        self.assertEqual(find_borders([img, img], (1920, 1080)), (240, 0, 240, 0))

    def test_top_and_bottom_and_uneven_bars(self):
        img = picture(640, 360, (0, 45, 640, 270))
        self.assertEqual(edges(img), (0, 45, 0, 45))
        self.assertEqual(find_borders([img, img], (1280, 720)), (0, 90, 0, 90))
        img = picture(640, 360, (12, 0, 600, 360))
        self.assertEqual(edges(img), (12, 0, 28, 0))

    def test_every_picture_must_agree(self):
        wide = picture(640, 360, (80, 0, 480, 360))
        dim_scene = picture(640, 360, (140, 0, 360, 360))     # darker edges in one scene only
        self.assertEqual(find_borders([wide, dim_scene, wide], (640, 360)), (80, 0, 80, 0))

    def test_dark_pictures_are_left_out(self):
        dark = picture(640, 360, (0, 0, 0, 0))
        self.assertIsNone(edges(dark))
        img = picture(640, 360, (80, 0, 480, 360))
        self.assertIsNone(find_borders([dark, img, dark], (640, 360)))        # only one picture to go by
        self.assertEqual(find_borders([dark, img, img], (640, 360)), (80, 0, 80, 0))

    def test_thin_lines_and_no_bars(self):
        full = picture(640, 360, (0, 0, 640, 360))
        self.assertEqual(find_borders([full, full], (1920, 1080)), (0, 0, 0, 0))
        sliver = picture(640, 360, (3, 2, 634, 356))          # under 1% of a side: left alone
        self.assertEqual(find_borders([sliver, sliver], (640, 360)), (0, 0, 0, 0))

    def test_a_bright_detail_in_the_bar_doesnt_stop_it(self):
        img = picture(640, 360, (80, 0, 480, 360))
        p = QPainter(img)
        p.fillRect(10, 300, 3, 3, QColor(255, 255, 255))     # a channel logo's dot: 9 pixels of a 360-pixel column
        p.end()
        self.assertEqual(edges(img), (80, 0, 80, 0))


class EngineCrop(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.e = Engine(Store(str(Path(self.temp.name) / "data.json")))

    def tearDown(self):
        self.temp.cleanup()

    def test_auto_crop_geometry(self):
        e = self.e
        e.live["crop"] = AUTO_CROP
        self.assertIsNone(e._crop_geometry())                    # nothing found yet: no crop
        self.assertEqual(e._crop_borders(1920, 1080, 1), (0, 0, 0, 0))
        e.set_auto_borders((240, 0, 240, 0))
        self.assertEqual(e._crop_geometry(), "240+0+240+0")
        self.assertEqual(e._crop_borders(1920, 1080, 1), (240, 0, 240, 0))
        e.set_auto_borders((0, 0, 0, 0))
        self.assertIsNone(e._crop_geometry())
        e.live["crop"] = "4:3"
        self.assertEqual(e._crop_geometry(), "4:3")
        self.assertEqual(ratio_label(AUTO_CROP), "Auto")

    def test_network_buffer_for_adaptive_streams(self):
        e, url = self.e, "https://cdn.example/live/index.m3u8"
        for secs, want in ((1, []), (5, [":network-caching=5000"]), (10, [":network-caching=10000"]),
                           (30, [":network-caching=30000", ":adaptive-livedelay=30000"]),
                           (60, [":network-caching=60000", ":adaptive-livedelay=60000", ":adaptive-maxbuffer=60000"])):
            e.store.set_setting("network_buffer", secs)
            self.assertEqual(e.media_options(url), want, secs)
        self.assertEqual(e.media_options(str(Path(self.temp.name) / "film.mkv")), [])


class Previews(unittest.TestCase):
    def maker(self, step=10_000, frames=None, extra=None):
        m = ThumbnailMaker()
        m.path, m.step, m.length_ms = "film.mkv", step, 600_000
        for i, t in (frames or {}).items():
            m.frames[i] = to_jpeg(QImage(8, 8, QImage.Format_RGB32))
            m.timestamps[i] = t
        for t in extra or ():
            m.extra[t] = QImage(8, 8, QImage.Format_RGB32)
        return m

    def test_only_close_frames_are_shown(self):
        m = self.maker(frames={0: 0, 8: 80_000})            # the first, coarse pass: every 8th frame
        self.assertEqual(m.preview_at(1000)[1], 0)
        self.assertEqual(m.preview_at(79_000)[1], 80_000)
        self.assertEqual(m.preview_at(40_000), (None, None))  # 40 s from any frame: show only the time
        self.assertEqual(thumbs.near_ms(10_000), 7500)
        self.assertEqual(thumbs.near_ms(2000), 1500)

    def test_frames_are_found_by_the_time_they_show(self):
        # frame 3 was meant for 30 s but shows 33 s: a hover at 33 s gets it, filed under 33 s
        m = self.maker(frames={3: 33_000, 4: 40_000})
        self.assertEqual(m.preview_at(33_500)[1], 33_000)
        self.assertEqual(m.preview_at(37_000)[1], 40_000)

    def test_resting_hover_asks_for_the_exact_frame(self):
        m = self.maker(frames={0: 0, 8: 80_000}, extra=[41_200])
        started = []
        with patch.object(m, "_start_worker", lambda *a: started.append(a[1:])), patch.object(m, "busy", lambda: False), \
                patch.object(thumbs.engine_mod, "vlc", object()):
            m.request(41_000)                                 # a close frame is there already
            self.assertEqual(started, [])
            m.request(60_000)
            self.assertEqual(m._want, 60_000)
            self.assertEqual(started, [("film.mkv", True, False)])  # a worker for hovers only
            m.request(10 ** 9)                                # never past the end
            self.assertEqual(m._want, 600_000 - 500)
        self.assertEqual(m._take_want(), 600_000 - 500)
        self.assertIsNone(m._take_want())
        m.path = None
        m.request(5000)                                       # nothing open
        self.assertIsNone(m._want)

    def test_no_worker_without_vlc(self):
        m = self.maker()
        with patch.object(m, "_start_worker") as start:
            m.request(300_000)
        start.assert_not_called()


class WindowCrop(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.temp.name) / "data.json"))
        self.store.set_setting("onboarded", True)
        with patch.object(MainWindow, "_welcome", lambda self: None), patch.object(MainWindow, "_vlc_missing"):
            self.win = MainWindow(self.store)
        self.win._vlc_missing = lambda: None
        self.toasts = []
        self.win.toast = lambda text, *a, **k: self.toasts.append(text)
        self.win._ui_timer.stop()
        self.film = str(Path(self.temp.name) / "Show" / "Pokemon 01.mp4")

    def tearDown(self):
        self.win.thumbs.cancel()
        self.win.borders.cancel()
        self.win.close()
        self.temp.cleanup()

    def test_auto_is_in_the_crop_row(self):
        self.assertEqual(self.win.sidebar.crop.values[:3], ["", AUTO_CROP, "fill"])

    def test_choosing_auto(self):
        w, e = self.win, self.win.engine
        e.current = self.film
        started = []
        with patch.object(e, "length", lambda: 1_500_000), patch.object(e, "video_size", lambda: (1920, 1080)), \
                patch.object(w.borders, "start", lambda *a: started.append(a) or True):
            self.assertEqual(w.choose_crop(AUTO_CROP), "Crop: Auto, looking for black bars")
        self.assertEqual(e.live["crop"], AUTO_CROP)
        self.assertEqual(started, [(self.film, 1_500_000, (1920, 1080))])
        w._auto_crop_found(self.film, (240, 0, 240, 0))
        self.assertEqual(e.auto_borders, (240, 0, 240, 0))
        self.assertEqual(self.toasts, ["Crop: Auto cut off the black bars"])
        w._auto_crop_found(self.film, (0, 0, 0, 0))           # said once per pick, not on every file
        self.assertEqual(self.toasts, ["Crop: Auto cut off the black bars"])
        # an answer for a file that isn't playing any more is dropped
        w._auto_crop_found("other.mkv", (10, 0, 10, 0))
        self.assertEqual(e.auto_borders, (0, 0, 0, 0))

    def test_other_answers_and_other_crops(self):
        w, e = self.win, self.win.engine
        e.current = self.film
        with patch.object(e, "length", lambda: 1_500_000), patch.object(e, "video_size", lambda: (1920, 1080)), \
                patch.object(w.borders, "start", lambda *a: True):
            w.choose_crop(AUTO_CROP)
            w._auto_crop_found(self.film, None)
            # picked again on the same file: the answer is known, so it is said straight away
            self.assertEqual(w.choose_crop(AUTO_CROP), "Crop: Auto found no black bars")
            w._auto_crop_found(self.film, (0, 0, 0, 0))
        self.assertEqual(self.toasts, ["Crop: Auto couldn't tell, the pictures were too dark"])
        e.auto_borders = (240, 0, 240, 0)
        self.assertEqual(w.choose_crop(AUTO_CROP), "Crop: Auto cut off the black bars")
        self.assertEqual(w.choose_crop("4:3"), "Crop: 4:3")
        self.assertEqual(w.choose_crop(""), "Crop: None")
        e.current, e.auto_borders = "https://cdn.example/live/index.m3u8", None     # as open() does
        self.assertEqual(w.choose_crop(AUTO_CROP), "Crop: finding black bars works on files on this computer")

    def test_a_preset_with_auto_starts_looking(self):
        w, e = self.win, self.win.engine
        e.current = self.film
        started = []
        with patch.object(e, "length", lambda: 1_500_000), patch.object(e, "video_size", lambda: (1920, 1080)), \
                patch.object(e, "apply_live", lambda: None), \
                patch.object(w.borders, "start", lambda *a: started.append(a) or True):
            w.apply_preset({"crop": AUTO_CROP}, live=True)
        self.assertEqual(started, [(self.film, 1_500_000, (1920, 1080))])

    def test_next_crop_key_steps_past_auto(self):
        w, e = self.win, self.win.engine
        e.current = self.film
        seen = []
        for _ in range(len(w.sidebar.crop.values) + 1):
            seen.append(w._act_cycle_chip("cycle_crop"))
            self.assertNotEqual(e.live["crop"], AUTO_CROP)
        self.assertEqual(seen[0], "Crop: 16:9")
        self.assertIn("Crop: Fill window", seen)                # 1.9.0: after the ratios
        self.assertIn("Crop: None", seen)
        e.live["crop"] = AUTO_CROP                              # picked in the panel: the key goes on from the start
        self.assertEqual(w._act_cycle_chip("cycle_crop"), "Crop: 16:9")


@unittest.skipIf(REAL_VLC is None, "needs VLC")
class RealVlc(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.d = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_finds_the_bars_in_a_real_file(self):
        film = self.d / "four by three.y4m"
        write_y4m(film, 320, 180, 20, 5, box=(40, 0, 240, 180), luma_for_second=lambda s: 90 + 6 * s)
        got = []
        with patch.object(engine, "vlc", REAL_VLC), patch.object(autocrop.engine_mod, "vlc", REAL_VLC), \
                patch.object(thumbs.engine_mod, "vlc", REAL_VLC):
            f = BorderFinder()
            f.found.connect(lambda p, b: got.append((p, b)))
            self.assertTrue(f.start(str(film), 20_000, (320, 180)))
            for _ in range(300):
                if got:
                    break
                wait(100)
            f.cancel(wait=True)
        self.assertTrue(got, "no answer within 30 s")
        path, borders = got[0]
        self.assertEqual(path, str(film))
        left, top, right, bottom = borders
        self.assertTrue(38 <= left <= 44 and 38 <= right <= 44, borders)
        self.assertEqual((top, bottom), (0, 0))

    def test_previews_show_the_time_they_were_taken_at(self):
        film = self.d / "counting.y4m"
        # each second of the video has its own brightness, so a picture tells which second it is from
        write_y4m(film, 160, 90, 40, 5, luma_for_second=lambda s: 20 + 5 * s)
        stop = __import__("threading").Event()
        with patch.object(thumbs.engine_mod, "vlc", REAL_VLC):
            g = FrameGrabber(str(film), 160, 90, stop)
            try:
                self.assertTrue(g.open())
                for target in (30_000, 4000, 22_000, 36_000, 12_000):
                    img, shown_ms = g.capture(target)
                    shade = QColor(img.pixel(80, 45)).green()
                    # VLC turns video luma (16 to 235) into 0 to 255
                    second = min(range(40), key=lambda s: abs((20 + 5 * s - 16) * 255 / 219 - shade))
                    self.assertLessEqual(abs(shown_ms - target), thumbs.ARRIVE_MS + 400, (target, shown_ms))
                    # the picture is from the time it is filed under (within a second either way)
                    self.assertLessEqual(abs(second * 1000 - shown_ms), 1500, (target, shown_ms, second))
            finally:
                g.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
