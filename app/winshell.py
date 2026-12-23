"""Pylon's name on the Windows taskbar. main.py gives Pylon's process the id "Pylon.App" (its own
taskbar button, and the jump list belongs to it). Two things make a pinned Pylon the same button:

- the window says how to start Pylon again (Pylon.exe), with what name and icon, so pinning the running
  window pins Pylon and not the Python inside it;
- Pylon's own shortcuts (Start menu, desktop, pinned to the taskbar) carry the same id, so the window
  opens on its pinned button instead of a second one next to it. Only shortcuts that start this
  Pylon.exe are touched, and only when they don't have the id yet.

Everything is COM through ctypes (wincom.py); every failure is ignored, so this never gets in the way
of playing. Nothing here runs on Linux or macOS."""
import ctypes
import os
import sys

from .jumplist import APP_ID, PropertyKey, PropVariant, VT_LPWSTR, launcher

PKEY_APP_USER_MODEL = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
RELAUNCH_COMMAND, RELAUNCH_ICON, RELAUNCH_NAME, APP_USER_MODEL_ID = 2, 3, 4, 5
IID_PROPERTY_STORE = "{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}"
CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
IID_SHELL_LINK = "{000214F9-0000-0000-C000-000000000046}"
IID_PERSIST_FILE = "{0000010b-0000-0000-C000-000000000046}"
QUERY_INTERFACE = 0
PS_GET_VALUE, PS_SET_VALUE, PS_COMMIT = 5, 6, 7
SL_GET_PATH = 3
PF_LOAD, PF_SAVE = 5, 6
STGM_READWRITE = 2


def shortcut_folders() -> list[str]:
    """Where Pylon's own shortcuts are: the Start menu, the desktop and the taskbar's pinned items."""
    appdata = os.environ.get("APPDATA", "")
    out = [os.path.join(os.path.expanduser("~"), "Desktop")]
    if appdata:
        out += [os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs"),
                os.path.join(appdata, r"Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar")]
    return out


def same_file(a: str, b: str) -> bool:
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _key(pid: int):
    from . import wincom
    return PropertyKey(wincom.guid(PKEY_APP_USER_MODEL), pid)


def _set(wincom, store, pid: int, text: str) -> bool:
    value = PropVariant()
    value.vt = VT_LPWSTR
    buf = ctypes.create_unicode_buffer(text)            # lives until the store has copied it
    value.ptr = ctypes.cast(buf, ctypes.c_void_p)
    key = _key(pid)
    return wincom.call(store, PS_SET_VALUE, [ctypes.POINTER(PropertyKey), ctypes.POINTER(PropVariant)],
                       ctypes.byref(key), ctypes.byref(value)) >= 0


def _get(wincom, store, pid: int) -> str:
    value = PropVariant()
    key = _key(pid)
    if wincom.call(store, PS_GET_VALUE, [ctypes.POINTER(PropertyKey), ctypes.POINTER(PropVariant)],
                   ctypes.byref(key), ctypes.byref(value)) < 0:
        return ""
    try:
        return ctypes.wstring_at(value.ptr) if value.vt == VT_LPWSTR and value.ptr else ""
    finally:
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(value))


def set_window_identity(hwnd: int, icon: str) -> bool:
    """Tell the taskbar how to start Pylon again from this window: Pylon.exe, "Pylon" and Pylon's icon."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        from . import wincom
        exe, pre = launcher()
        shell32 = ctypes.windll.shell32
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long
        store = ctypes.c_void_p()
        if shell32.SHGetPropertyStoreForWindow(ctypes.c_void_p(hwnd), ctypes.byref(wincom.guid(IID_PROPERTY_STORE)),
                                               ctypes.byref(store)) < 0 or not store.value:
            return False
        try:
            command = f'"{exe}"' + (" " + pre if pre else "")
            ok = _set(wincom, store, APP_USER_MODEL_ID, APP_ID)
            ok = _set(wincom, store, RELAUNCH_COMMAND, command) and ok
            ok = _set(wincom, store, RELAUNCH_NAME, "Pylon") and ok
            if os.path.basename(exe).lower() == "pylon.exe":
                icon = f"{exe},0"                        # the icon inside Pylon.exe, as the shortcuts use
            ok = _set(wincom, store, RELAUNCH_ICON, icon or exe) and ok
            return ok
        finally:
            wincom.call(store, wincom.RELEASE, [])
    except Exception:
        return False


def stamp_shortcut(path: str, exe: str) -> bool:
    """Give a shortcut to this Pylon.exe the taskbar id; True when it was changed."""
    from . import wincom
    link = wincom.create(CLSID_SHELL_LINK, IID_SHELL_LINK)
    if link is None:
        return False
    objs = [link]
    try:
        pf = ctypes.c_void_p()
        if wincom.call(link, QUERY_INTERFACE, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                       ctypes.byref(wincom.guid(IID_PERSIST_FILE)), ctypes.byref(pf)) < 0 or not pf.value:
            return False
        objs.append(pf)
        if wincom.call(pf, PF_LOAD, [ctypes.c_wchar_p, ctypes.c_ulong], path, STGM_READWRITE) < 0:
            return False
        buf = ctypes.create_unicode_buffer(1024)
        if wincom.call(link, SL_GET_PATH, [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong],
                       buf, len(buf), None, 0) < 0 or not same_file(buf.value, exe):
            return False
        store = ctypes.c_void_p()
        if wincom.call(link, QUERY_INTERFACE, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                       ctypes.byref(wincom.guid(IID_PROPERTY_STORE)), ctypes.byref(store)) < 0 or not store.value:
            return False
        objs.append(store)
        if _get(wincom, store, APP_USER_MODEL_ID) == APP_ID:
            return False                                 # already right: the file is left as it is
        if not _set(wincom, store, APP_USER_MODEL_ID, APP_ID) or wincom.call(store, PS_COMMIT, []) < 0:
            return False
        return wincom.call(pf, PF_SAVE, [ctypes.c_wchar_p, ctypes.c_int], None, 1) >= 0
    finally:
        for o in reversed(objs):
            wincom.call(o, wincom.RELEASE, [])


def stamp_shortcuts() -> int:
    """Give Pylon's own shortcuts the taskbar id. Only for an installed Pylon (Pylon.exe next to main.py)."""
    if sys.platform != "win32":
        return 0
    exe, pre = launcher()
    if pre or not os.path.basename(exe).lower() == "pylon.exe":
        return 0
    done = 0
    for folder in shortcut_folders():
        try:
            pinned = folder.endswith("TaskBar")          # pinned items may have any name; elsewhere only Pylon's
            names = [n for n in os.listdir(folder) if n.lower().endswith(".lnk") and (pinned or n.lower().startswith("pylon"))]
        except OSError:
            continue
        for n in names:
            try:
                done += stamp_shortcut(os.path.join(folder, n), exe)
            except Exception:
                pass
    return done
