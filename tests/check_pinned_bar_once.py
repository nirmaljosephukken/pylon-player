"""1.8.2, #99: with "Keep the controls visible" on, opening the Library drew the top bar twice on Windows, the
second copy a panel's width to the right, over the first one's title.

Qt makes the neighbours of a native widget native too, so the pinned bars, which sit beside the stage that holds
VLC's native video window, became native windows of their own, and Windows drew such a bar again at the old
offset when the Library pushed it across. Pylon now asks Qt to keep those neighbours as ordinary widgets
(AA_DontCreateNativeWidgetSiblings): only VLC's video and panels floating over it are native.
"""
import ast
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication

QApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)       # as main.py does
app = QApplication.instance() or QApplication([])
from app import engine
engine.vlc = None
from app.store import Store
from app.window import PAGE_VIDEO, MainWindow


def wait(ms=100):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class MainSetsIt(unittest.TestCase):
    def test_main_sets_the_attribute_before_making_the_app(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        lines = {}
        for node in ast.walk(main):
            if isinstance(node, ast.Call):
                src = ast.unparse(node)
                if "AA_DontCreateNativeWidgetSiblings" in src and "setAttribute" in src:
                    lines.setdefault("attr", node.lineno)
                if src.startswith("PylonApp("):
                    lines.setdefault("app", node.lineno)
        self.assertIn("attr", lines, "main.py doesn't keep native widgets' neighbours ordinary")
        self.assertLess(lines["attr"], lines["app"], "the attribute must be set before the app is made")


class PinnedBars(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.temp.name) / "data.json"))
        self.store.set_setting("onboarded", True)
        self.store.set_setting("pin_controls", True)
        with patch.object(MainWindow, "_welcome", lambda self: None), patch.object(MainWindow, "_vlc_missing"):
            self.win = MainWindow(self.store)
        self.win._vlc_missing = lambda: None
        self.win.toast = lambda *a, **k: None
        self.win.resize(1100, 620)
        self.win.show()
        self.win._ui_timer.stop()
        self.win.stage.setCurrentIndex(PAGE_VIDEO)
        self.win._ui_tick()
        wait()

    def tearDown(self):
        self.win.thumbs.cancel()
        self.win.close()
        self.temp.cleanup()

    def test_only_the_video_is_native(self):
        w = self.win
        self.assertTrue(w.top.docked)
        self.assertTrue(w.video.internalWinId(), "VLC's video needs its own window")
        w.toggle_library(True)
        wait(400)
        w._ui_tick()
        wait()
        for name in ("top", "bottom", "middle", "stage"):
            self.assertFalse(getattr(w, name).internalWinId(), f"{name} became a native window")
        self.assertEqual(w.top.mapTo(w, w.top.rect().topLeft()).x(), w.lib_slot.width())
        self.assertEqual(w.top.width(), w.middle.width())
        w.toggle_library(False)
        wait(400)
        w._ui_tick()
        self.assertEqual(w.top.mapTo(w, w.top.rect().topLeft()).x(), 0)

    def test_floating_bars_stay_windows_of_their_own(self):
        w = self.win
        self.store.set_setting("pin_controls", False)
        w._ui_tick()
        wait()
        self.assertFalse(w.top.docked)
        self.assertTrue(w.top.isWindow())


if __name__ == "__main__":
    unittest.main(verbosity=2)
