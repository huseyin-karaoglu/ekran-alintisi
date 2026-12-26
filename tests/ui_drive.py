"""X11/XWayland XTEST ile fare/klavye enjeksiyonu — arayüzü gerçek girdiyle sınamak için.

Yalnızca X11 (veya XWayland'e bağlı) uygulamalara etki eder. Kullanım:

    python tests/ui_drive.py drag 500 300 1100 700
    python tests/ui_drive.py click 300 300
    python tests/ui_drive.py key Escape
    python tests/ui_drive.py key ctrl+Return
"""
from __future__ import annotations

import sys
import time

from Xlib import X, XK, display
from Xlib.ext import xtest


def _move(d, root, x, y):
    xtest.fake_input(d, X.MotionNotify, detail=0, root=root, x=int(x), y=int(y))
    d.sync()
    time.sleep(0.012)


def drag(x0, y0, x1, y1, steps: int = 24):
    d = display.Display()
    root = d.screen().root
    _move(d, root, x0, y0)
    xtest.fake_input(d, X.ButtonPress, 1)
    d.sync()
    time.sleep(0.08)
    for i in range(1, steps + 1):
        t = i / steps
        _move(d, root, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    time.sleep(0.08)
    xtest.fake_input(d, X.ButtonRelease, 1)
    d.sync()
    d.close()


def click(x, y):
    d = display.Display()
    root = d.screen().root
    _move(d, root, x, y)
    xtest.fake_input(d, X.ButtonPress, 1)
    d.sync()
    time.sleep(0.06)
    xtest.fake_input(d, X.ButtonRelease, 1)
    d.sync()
    d.close()


def _kc(d, name: str):
    name = name.strip()
    aliases = {"ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L",
               "enter": "Return", "esc": "Escape", "return": "Return", "esc": "Escape"}
    ks = XK.string_to_keysym(aliases.get(name.lower(), name))
    if ks == 0:
        raise SystemExit(f"bilinmeyen tuş: {name}")
    return d.keysym_to_keycode(ks)


def key(combo: str):
    d = display.Display()
    parts = combo.split("+")
    codes = [_kc(d, p) for p in parts]
    for c in codes:
        xtest.fake_input(d, X.KeyPress, c)
        d.sync()
        time.sleep(0.03)
    for c in reversed(codes):
        xtest.fake_input(d, X.KeyRelease, c)
        d.sync()
        time.sleep(0.02)
    d.close()


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        raise SystemExit(2)
    if a[0] == "drag":
        drag(*[float(v) for v in a[1:5]])
    elif a[0] == "click":
        click(float(a[1]), float(a[2]))
    elif a[0] == "key":
        key(a[1])
    else:
        raise SystemExit(f"bilinmeyen komut: {a[0]}")
    print("ok")
