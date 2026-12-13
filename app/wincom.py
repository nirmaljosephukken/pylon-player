"""The few COM calls Pylon makes on Windows with ctypes, shared by the Windows voices (speech.py) and the
taskbar's progress and buttons (taskbar.py): make an object, and call a method by its place in the
object's table of methods (its vtable slot, from the Windows SDK headers). Only imported on Windows."""
import ctypes
import uuid

RELEASE = 2                    # IUnknown::Release, the same slot in every COM object


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]


def guid(text: str) -> GUID:
    g = GUID()
    ctypes.memmove(ctypes.byref(g), uuid.UUID(text).bytes_le, 16)
    return g


def create(clsid: str, iid: str):
    """A new COM object (in-process), or None. Qt has already made the window's thread a single-threaded
    apartment, so CoInitializeEx only answers S_FALSE or RPC_E_CHANGED_MODE there."""
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoInitializeEx(None, 2)
    ptr = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(guid(clsid)), None, 1, ctypes.byref(guid(iid)), ctypes.byref(ptr))
    return ptr if hr >= 0 and ptr.value else None


def call(obj, slot: int, argtypes, *args) -> int:
    """Call the method in vtable slot `slot` of a COM object; returns its HRESULT."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[slot])
    return fn(obj, *args)
