"""The dictation that belongs to the operating system. It types straight into the text field that has the focus."""

import ctypes
import ctypes.util
import sys


def start() -> bool:
    """Open Apple's or Windows' dictation. False where there is none; must be called from the interface thread."""
    try:
        if sys.platform == "darwin":
            return _apple()
        if sys.platform == "win32":
            return _windows()
    except (OSError, AttributeError):
        pass
    return False


def _apple() -> bool:
    """The same as Edit > Start Dictation. When dictation is off, macOS itself offers to switch it on."""
    objc = ctypes.CDLL(ctypes.util.find_library("objc"))
    for function in (objc.objc_getClass, objc.sel_registerName):
        function.restype, function.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
    pointer = ctypes.c_void_p

    def send(target, name: bytes, *args, result=pointer):
        call = ctypes.CFUNCTYPE(result, pointer, pointer, *[pointer] * len(args))(("objc_msgSend", objc))
        return call(target, objc.sel_registerName(name), *args)

    app = send(objc.objc_getClass(b"NSApplication"), b"sharedApplication")
    if not app or not send(app, b"respondsToSelector:", objc.sel_registerName(b"startDictation:"),
                           result=ctypes.c_bool):
        return False
    send(app, b"startDictation:", None, result=None)
    return True


def _windows() -> bool:
    """Voice typing opens and closes with Windows key + H."""
    press, up, windows, h = ctypes.windll.user32.keybd_event, 2, 0x5B, 0x48
    for key, flag in ((windows, 0), (h, 0), (h, up), (windows, up)):
        press(key, 0, flag, 0)
    return True
