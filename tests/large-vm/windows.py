#!/usr/bin/env python3
"""windows.py: the titles of the windows that the window manager of $DISPLAY has, one per line. (agent-desktop lists only
programs that report to the accessibility bus, and Firefox does that only when somebody asks for it.)"""
import ctypes

x = ctypes.CDLL("libX11.so.6")
L, P = ctypes.c_ulong, ctypes.c_void_p
x.XOpenDisplay.restype = P
x.XDefaultRootWindow.argtypes, x.XDefaultRootWindow.restype = [P], L
x.XInternAtom.argtypes, x.XInternAtom.restype = [P, ctypes.c_char_p, ctypes.c_int], L
x.XGetWindowProperty.argtypes = [P, L, L, ctypes.c_long, ctypes.c_long, ctypes.c_int, L] + [P] * 5
handler = ctypes.CFUNCTYPE(ctypes.c_int, P, P)(lambda *_: 0)  # a window may close while this asks
x.XSetErrorHandler(handler)
d = x.XOpenDisplay(None)
if not d:
    raise SystemExit("no display")


def prop(window, name, kind):
    t, f, n, rest, data = L(), ctypes.c_int(), L(), L(), P()
    x.XGetWindowProperty(d, window, x.XInternAtom(d, name, 0), 0, 4096, 0, 0, *map(ctypes.byref, (t, f, n, rest, data)))
    return ctypes.cast(data, ctypes.POINTER(kind))[: n.value] if data.value else []


for w in prop(x.XDefaultRootWindow(d), b"_NET_CLIENT_LIST", L):
    print(bytes(prop(w, b"_NET_WM_NAME", ctypes.c_ubyte)).decode(errors="replace"))
