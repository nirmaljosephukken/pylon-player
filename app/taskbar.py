"""Windows taskbar extras: the video's progress in Pylon's taskbar button, and Previous, Play/Pause and
Next buttons under the window's taskbar preview, the way MPC-HC and VLC do it.

It is ITaskbarList3 from shobjidl.h through COM with ctypes (like the Windows voices in speech.py), on
the window's own thread. The buttons send WM_COMMAND to the window, which a native event filter picks up.
Nothing here runs on Linux or macOS."""
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QBuffer, QByteArray, QIODevice, QObject, Signal
from PySide6.QtWidgets import QApplication

CLSID_TASKBAR = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
IID_TASKBAR3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"
# vtable slots: IUnknown 0-2, ITaskbarList 3-7, ITaskbarList2 8, then ITaskbarList3's own
RELEASE, HR_INIT, SET_PROGRESS_VALUE, SET_PROGRESS_STATE, ADD_BUTTONS, UPDATE_BUTTONS = 2, 3, 9, 10, 15, 16
TBPF_NOPROGRESS, TBPF_NORMAL, TBPF_PAUSED = 0, 2, 8
THB_ICON, THB_TOOLTIP, THB_FLAGS = 2, 4, 8
THBF_ENABLED, THBF_DISABLED = 0, 1
WM_COMMAND, THBN_CLICKED = 0x0111, 0x1800
BUTTONS = (("prev", "Previous"), ("toggle", "Play"), ("next", "Next"))
BUTTON_BASE = 0x5100           # our buttons' ids, out of the way of anything else


def icon_png(name: str, size: int = 32) -> bytes:
    """One of Pylon's icons as PNG bytes, white, for a taskbar button."""
    from .icons import icon
    pix = icon(name, "#FFFFFF", size).pixmap(size, size)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    pix.save(buf, "PNG")
    buf.close()
    return bytes(data)


def progress_steps(pos: int, length: int) -> tuple[int, int]:
    """What the taskbar is told: done and total, in thousandths, so small changes don't make calls."""
    if length <= 0:
        return 0, 0
    return max(0, min(1000, round(pos * 1000 / length))), 1000


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def nativeEventFilter(self, event_type, message):
        try:
            if bytes(event_type) == b"windows_generic_MSG":
                self.owner._native(int(message))
        except Exception:
            pass
        return False, 0


class Taskbar(QObject):
    clicked = Signal(str)        # "prev", "toggle" or "next"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ptr = None
        self.hwnd = 0
        self._filter = None
        self._icons = {}
        self._added = False
        self._shown = None        # (state, done, total, playing, has media) last sent
        self._created_msg = 0

    @staticmethod
    def supported() -> bool:
        return sys.platform == "win32"

    # ------------------------------------------------------------------ COM
    def start(self, hwnd: int) -> bool:
        if not self.supported() or self.ptr is not None:
            return self.ptr is not None
        import ctypes
        import uuid
        self.ct, self._uuid = ctypes, uuid
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CoInitializeEx(None, 2)
        ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(self._guid(CLSID_TASKBAR)), None, 1,
                                    ctypes.byref(self._guid(IID_TASKBAR3)), ctypes.byref(ptr))
        if hr < 0 or not ptr.value:
            return False
        self.ptr = ptr
        if self._call(HR_INIT, ()) < 0:
            self.close()
            return False
        self.hwnd = int(hwnd)
        user32 = ctypes.windll.user32
        user32.RegisterWindowMessageW.restype = ctypes.c_uint
        self._created_msg = user32.RegisterWindowMessageW("TaskbarButtonCreated")
        self._filter = _Filter(self)
        QApplication.instance().installNativeEventFilter(self._filter)
        self._add_buttons()        # the button usually exists already; if not, TaskbarButtonCreated adds them
        return True

    def _guid(self, s):
        ct = self.ct

        class GUID(ct.Structure):
            _fields_ = [("data", ct.c_ubyte * 16)]
        g = GUID()
        ct.memmove(ct.byref(g), self._uuid.UUID(s).bytes_le, 16)
        return g

    def _call(self, slot, argtypes, *args) -> int:
        ct = self.ct
        vtbl = ct.cast(self.ptr, ct.POINTER(ct.POINTER(ct.c_void_p)))[0]
        fn = ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *argtypes)(vtbl[slot])
        return fn(self.ptr, *args)

    def _hicon(self, name: str):
        if name not in self._icons:
            ct = self.ct
            data = icon_png(name)
            user32 = ct.windll.user32
            user32.CreateIconFromResourceEx.restype = ct.c_void_p
            user32.CreateIconFromResourceEx.argtypes = [ct.c_char_p, ct.c_uint, ct.c_int, ct.c_uint,
                                                        ct.c_int, ct.c_int, ct.c_uint]
            # icon resources may be PNG since Vista
            self._icons[name] = user32.CreateIconFromResourceEx(data, len(data), 1, 0x00030000, 32, 32, 0)
        return self._icons[name]

    def _buttons(self, playing: bool, has_media: bool):
        ct = self.ct

        class THUMBBUTTON(ct.Structure):
            _fields_ = [("dwMask", ct.c_uint32), ("iId", ct.c_uint), ("iBitmap", ct.c_uint),
                        ("hIcon", ct.c_void_p), ("szTip", ct.c_wchar * 260), ("dwFlags", ct.c_uint32)]
        arr = (THUMBBUTTON * len(BUTTONS))()
        for i, (key, tip) in enumerate(BUTTONS):
            name = {"prev": "prev", "next": "next"}.get(key, "pause" if playing else "play")
            arr[i].dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
            arr[i].iId = BUTTON_BASE + i
            arr[i].hIcon = self._hicon(name)
            arr[i].szTip = "Pause" if key == "toggle" and playing else tip
            arr[i].dwFlags = THBF_ENABLED if has_media else THBF_DISABLED
        return arr

    def _add_buttons(self):
        if self.ptr is None:
            return
        playing, has_media = (self._shown or (0, 0, 0, False, False))[3:]
        arr = self._buttons(playing, has_media)
        hr = self._call(ADD_BUTTONS, (self.ct.c_void_p, self.ct.c_uint, self.ct.c_void_p),
                        self.hwnd, len(arr), self.ct.byref(arr))
        self._added = hr >= 0
        self._shown = None         # send the progress again too

    def _native(self, address: int):
        from ctypes import wintypes
        msg = wintypes.MSG.from_address(address)
        if int(msg.hWnd or 0) != self.hwnd:
            return
        if msg.message == self._created_msg and self._created_msg:
            self._add_buttons()     # Explorer restarted, or the button was made after we started
        elif msg.message == WM_COMMAND and (msg.wParam >> 16) & 0xFFFF == THBN_CLICKED:
            i = (msg.wParam & 0xFFFF) - BUTTON_BASE
            if 0 <= i < len(BUTTONS):
                self.clicked.emit(BUTTONS[i][0])

    # ------------------------------------------------------------------ what's shown
    def update(self, playing: bool, pos: int, length: int, has_media: bool):
        """The progress (paused shows yellow) and the play button, sent only when something changed."""
        if self.ptr is None:
            return
        done, total = progress_steps(pos, length) if has_media else (0, 0)
        state = TBPF_NOPROGRESS if not total else (TBPF_NORMAL if playing else TBPF_PAUSED)
        now = (state, done, total, bool(playing), bool(has_media))
        last = self._shown
        if now == last:
            return
        ct = self.ct
        if last is None or last[0] != state:
            self._call(SET_PROGRESS_STATE, (ct.c_void_p, ct.c_int), self.hwnd, state)
        if total and (last is None or last[1:3] != (done, total) or last[0] != state):
            self._call(SET_PROGRESS_VALUE, (ct.c_void_p, ct.c_ulonglong, ct.c_ulonglong), self.hwnd, done, total)
        if self._added and (last is None or last[3:] != now[3:]):
            arr = self._buttons(playing, has_media)
            self._call(UPDATE_BUTTONS, (ct.c_void_p, ct.c_uint, ct.c_void_p), self.hwnd, len(arr), ct.byref(arr))
        self._shown = now

    def close(self):
        if self._filter is not None:
            try:
                QApplication.instance().removeNativeEventFilter(self._filter)
            except Exception:
                pass
            self._filter = None
        if self.ptr is not None:
            try:
                self._call(SET_PROGRESS_STATE, (self.ct.c_void_p, self.ct.c_int), self.hwnd, TBPF_NOPROGRESS)
                self._call(RELEASE, ())
            except Exception:
                pass
            self.ptr = None
        for h in self._icons.values():
            try:
                self.ct.windll.user32.DestroyIcon(self.ct.c_void_p(h))
            except Exception:
                pass
        self._icons = {}
