"""Recent files in the Windows taskbar's jump list (right-click Pylon's taskbar button or Start entry),
the way VLC and MPC-HC do it. Picking one opens it in the Pylon that's already running.

ICustomDestinationList from shobjidl.h through COM with ctypes (wincom.py): a "Recent" category of
shell links to Pylon with the file as its argument. Windows keeps the list itself, so it is there
even while Pylon is closed. Files you removed from the jump list are left out, as Windows asks. Nothing
here runs on Linux or macOS, or when history is turned off."""
import ctypes
import os
import sys

from .util import display_name, is_url
from .wincom import GUID

APP_ID = "Pylon.App"            # main.py gives Pylon's process this id, so the list belongs to Pylon
MAX_ITEMS = 10
CLSID_DESTINATION_LIST = "{77f10cf0-3db5-4966-b520-b7c54fd35ed6}"
IID_CUSTOM_DESTINATION_LIST = "{6332debf-87b5-4670-90c0-5e57b408a49e}"
CLSID_OBJECT_COLLECTION = "{2d3468c1-36a7-43b6-ac24-d3f02fd9607a}"
IID_OBJECT_COLLECTION = "{5632b1a4-e38a-400a-928a-d4cd63230295}"
IID_OBJECT_ARRAY = "{92ca9dcd-5622-4bba-a805-5e9f541bd8c9}"
CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_SHELL_LINK = "{000214F9-0000-0000-C000-000000000046}"
IID_PROPERTY_STORE = "{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}"
PKEY_TITLE = ("{F29F85E0-4FF9-1068-AB91-08002B27B3D9}", 2)
QUERY_INTERFACE = 0
# vtable slots (IUnknown is 0-2)
DL_SET_APP_ID, DL_BEGIN, DL_APPEND_CATEGORY, DL_COMMIT, DL_REMOVED, DL_DELETE, DL_ABORT = 3, 4, 5, 8, 9, 10, 11
OA_COUNT, OA_GET_AT, OC_ADD = 3, 4, 5
SL_GET_ARGUMENTS, SL_SET_DESCRIPTION, SL_SET_ARGUMENTS, SL_SET_ICON, SL_SET_PATH = 10, 7, 11, 17, 20
PS_SET_VALUE, PS_COMMIT = 6, 7
VT_LPWSTR = 31


def launcher() -> tuple[str, str]:
    """(program, arguments before the file) that start Pylon: Pylon.exe next to main.py, or else the
    Python running Pylon with main.py."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exe = os.path.join(here, "Pylon.exe")
    if os.path.isfile(exe):
        return exe, ""
    py = sys.executable
    w = os.path.join(os.path.dirname(py), "pythonw.exe")
    return (w if os.path.isfile(w) else py), quote(os.path.join(here, "main.py"))


def quote(arg: str) -> str:
    """One command-line argument, quoted the way Windows splits them."""
    if arg and not any(c in arg for c in ' \t"'):
        return arg
    out, slashes = '"', 0
    for c in arg:
        if c == "\\":
            slashes += 1
            continue
        out += "\\" * (slashes * 2 + 1 if c == '"' else slashes) + c
        slashes = 0
    return out + "\\" * (slashes * 2) + '"'


def recent_files(recent: list[dict], removed: set[str] = frozenset(), limit: int = MAX_ITEMS) -> list[str]:
    """The files for the jump list: newest first, files on this computer that still exist, not ones
    you removed from the jump list (Windows refuses a list with those in it)."""
    out = []
    for r in recent:
        p = r.get("path") or ""
        network = p.startswith(("\\\\", "//"))      # not checked: an offline share would hold Pylon up
        if p and not is_url(p) and (network or os.path.exists(p)) and os.path.normcase(p) not in removed and p not in out:
            out.append(p)
        if len(out) >= limit:
            break
    return out


class JumpList:
    """Keeps Pylon's jump list in step with Recently played. Every call is checked and does nothing if
    Windows says no, so a jump list problem never gets in the way of playing."""

    def __init__(self, enabled: bool = False):
        self.enabled = enabled and sys.platform == "win32"     # main.py turns it on; checks leave it off
        self._last = None

    def update(self, recent: list[dict], icon_path: str = "") -> bool:
        if not self.enabled:
            return False
        try:
            return self._update(recent, icon_path)
        except Exception:
            return False

    def clear(self) -> bool:
        """Empty the list (history turned off or cleared)."""
        if not self.enabled:
            return False
        self._last = None
        try:
            from . import wincom
            dl = wincom.create(CLSID_DESTINATION_LIST, IID_CUSTOM_DESTINATION_LIST)
            if dl is None:
                return False
            try:
                return wincom.call(dl, DL_DELETE, [ctypes.c_wchar_p], APP_ID) >= 0
            finally:
                wincom.call(dl, wincom.RELEASE, [])
        except Exception:
            return False

    def _update(self, recent, icon_path) -> bool:
        from . import wincom
        dl = wincom.create(CLSID_DESTINATION_LIST, IID_CUSTOM_DESTINATION_LIST)
        if dl is None:
            return False
        objs = []
        try:
            wincom.call(dl, DL_SET_APP_ID, [ctypes.c_wchar_p], APP_ID)
            slots, removed = ctypes.c_uint(), ctypes.c_void_p()
            if wincom.call(dl, DL_BEGIN, [ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                           ctypes.byref(slots), ctypes.byref(wincom.guid(IID_OBJECT_ARRAY)), ctypes.byref(removed)) < 0:
                return False
            gone = self._removed_files(wincom, removed)
            files = recent_files(recent, gone, min(MAX_ITEMS, slots.value or MAX_ITEMS))
            if files == self._last:
                wincom.call(dl, DL_ABORT, [])
                return True
            coll = wincom.create(CLSID_OBJECT_COLLECTION, IID_OBJECT_COLLECTION)
            if coll is None:
                wincom.call(dl, DL_ABORT, [])
                return False
            objs.append(coll)
            exe, pre = launcher()
            for p in files:
                link = self._link(wincom, exe, (pre + " " if pre else "") + quote(p), display_name(p), p, icon_path or exe)
                if link is not None:
                    objs.append(link)
                    wincom.call(coll, OC_ADD, [ctypes.c_void_p], link)
            if files:
                hr = wincom.call(dl, DL_APPEND_CATEGORY, [ctypes.c_wchar_p, ctypes.c_void_p], "Recent", coll)
                if hr < 0:
                    wincom.call(dl, DL_ABORT, [])
                    return False
            ok = wincom.call(dl, DL_COMMIT, []) >= 0
            if ok:
                self._last = files
            return ok
        finally:
            for o in objs:
                wincom.call(o, wincom.RELEASE, [])
            wincom.call(dl, wincom.RELEASE, [])

    @staticmethod
    def _removed_files(wincom, removed) -> set[str]:
        """The files you removed from the jump list, read back from their links' arguments."""
        gone = set()
        if not removed.value:
            return gone
        try:
            n = ctypes.c_uint()
            wincom.call(removed, OA_COUNT, [ctypes.POINTER(ctypes.c_uint)], ctypes.byref(n))
            for i in range(n.value):
                link = ctypes.c_void_p()
                if wincom.call(removed, OA_GET_AT, [ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                               i, ctypes.byref(wincom.guid(IID_SHELL_LINK)), ctypes.byref(link)) < 0 or not link.value:
                    continue
                buf = ctypes.create_unicode_buffer(32768)
                if wincom.call(link, SL_GET_ARGUMENTS, [ctypes.c_wchar_p, ctypes.c_int], buf, len(buf)) >= 0:
                    gone.add(os.path.normcase(split_last_argument(buf.value)))
                wincom.call(link, wincom.RELEASE, [])
        finally:
            wincom.call(removed, wincom.RELEASE, [])
        return gone

    @staticmethod
    def _link(wincom, exe, args, title, path, icon):
        link = wincom.create(CLSID_SHELL_LINK, IID_SHELL_LINK)
        if link is None:
            return None
        wincom.call(link, SL_SET_PATH, [ctypes.c_wchar_p], exe)
        wincom.call(link, SL_SET_ARGUMENTS, [ctypes.c_wchar_p], args)
        wincom.call(link, SL_SET_DESCRIPTION, [ctypes.c_wchar_p], path[:259])
        wincom.call(link, SL_SET_ICON, [ctypes.c_wchar_p, ctypes.c_int], icon, 0)
        store = ctypes.c_void_p()
        if wincom.call(link, QUERY_INTERFACE, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                       ctypes.byref(wincom.guid(IID_PROPERTY_STORE)), ctypes.byref(store)) >= 0 and store.value:
            key = PropertyKey(wincom.guid(PKEY_TITLE[0]), PKEY_TITLE[1])
            value = PropVariant()
            value.vt = VT_LPWSTR
            text = ctypes.create_unicode_buffer(title)      # lives until the store has copied it
            value.ptr = ctypes.cast(text, ctypes.c_void_p)
            wincom.call(store, PS_SET_VALUE, [ctypes.POINTER(PropertyKey), ctypes.POINTER(PropVariant)],
                        ctypes.byref(key), ctypes.byref(value))
            wincom.call(store, PS_COMMIT, [])
            wincom.call(store, wincom.RELEASE, [])
        return link


def split_last_argument(args: str) -> str:
    """The file from a link's arguments: the last argument, without its quotes."""
    args = args.strip()
    if args.endswith('"'):
        start = args.rfind('"', 0, len(args) - 1)
        return args[start + 1:-1].replace('\\"', '"') if start >= 0 else args.strip('"')
    return args.rsplit(" ", 1)[-1]


class PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", ctypes.c_ulong)]


class PropVariant(ctypes.Structure):
    """PROPVARIANT holding one pointer (here a wide string, VT_LPWSTR)."""
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("ptr", ctypes.c_void_p), ("pad", ctypes.c_void_p)]
