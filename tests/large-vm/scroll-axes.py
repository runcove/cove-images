"""Print which scroll axes the X server's test pointer has: "horizontal", "vertical", both or nothing."""
import ctypes as c


class Info(c.Structure):
    _fields_ = [("deviceid", c.c_int), ("name", c.c_char_p), ("use", c.c_int), ("attachment", c.c_int),
                ("enabled", c.c_int), ("num_classes", c.c_int), ("classes", c.POINTER(c.POINTER(c.c_int)))]


x, xi = c.CDLL("libX11.so.6"), c.CDLL("libXi.so.6")
x.XOpenDisplay.restype = c.c_void_p
xi.XIQueryDevice.restype = c.POINTER(Info)
xi.XIQueryDevice.argtypes = [c.c_void_p, c.c_int, c.POINTER(c.c_int)]
xi.XIQueryVersion.argtypes = [c.c_void_p, c.POINTER(c.c_int), c.POINTER(c.c_int)]
display = x.XOpenDisplay(None)
if not display:
    raise SystemExit("the X server can't be reached")
if xi.XIQueryVersion(display, c.byref(c.c_int(2)), c.byref(c.c_int(2))):
    raise SystemExit("no version 2 of the input extension")
count = c.c_int()
devices = xi.XIQueryDevice(display, 0, c.byref(count))  # 0: all devices
pointers = [d for d in devices[:count.value] if b"XTEST pointer" in d.name]
if not pointers:
    raise SystemExit("no test pointer")
# A class starts with type, sourceid, number, scroll_type; type 3 is a scroll axis.
found = {k[3] for d in pointers for k in d.classes[:d.num_classes] if k[0] == 3}
print(" ".join(n for t, n in ((2, "horizontal"), (1, "vertical")) if t in found))
