#!/usr/bin/python3
"""Sessiz ekran görüntüsü: GNOME Shell Screencast ile ~0.35 s'lik kayıt → PNG kare.

Neden? xdg-desktop-portal Screenshot GNOME'da deklanşör sesi ve beyaz parlama
efekti çalıyor. org.gnome.Shell.Screencast ikisini de yapmaz; kısa bir kayıttan
ilk sağlam kareyi ffmpeg ile PNG'ye çeviririz.

Kullanım: still_shot.py <cikti.png> [ms=350]
Çıkış: 0 → dosya hazır, stdout'a yol; !=0 → hata (çağıran portal yedeğine düşer).
"""
import os
import subprocess
import sys
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

DEST = "org.gnome.Shell.Screencast"
PATH = "/org/gnome/Shell/Screencast"
IFACE = "org.gnome.Shell.Screencast"
PIPE = ("videoconvert ! videorate ! vp8enc deadline=1 cpu-used=8 threads=4 "
        "keyframe-mode=1 keyframe-max-dist=10 ! webmmux")


def _extract(webm: str, png: str) -> bool:
    for args in (["-vf", "select=eq(n\\,1)"], []):
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", webm] + args +
                           ["-frames:v", "1", "-update", "1", png],
                           capture_output=True, text=True, timeout=15)
        if r.returncode == 0 and os.path.exists(png) and os.path.getsize(png) > 200:
            return True
    return False


def main(argv):
    if len(argv) < 2:
        print("kullanım: still_shot.py <cikti.png> [ms]", file=sys.stderr)
        return 2
    out = os.path.abspath(os.path.expanduser(argv[1]))
    ms = int(argv[2]) if len(argv) > 2 else 350
    webm = out[:-4] + ".webm" if out.lower().endswith(".png") else out + ".webm"
    for p in (webm, out):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    opts = {
        "framerate": GLib.Variant("i", 15),
        "draw-cursor": GLib.Variant("b", True),
        "pipeline": GLib.Variant("s", PIPE),
    }
    template = webm[:-5] if webm.lower().endswith(".webm") else webm
    try:
        ret = bus.call_sync(DEST, PATH, IFACE, "Screencast",
                            GLib.Variant("(sa{sv})", (template, opts)),
                            GLib.VariantType("(bs)"), Gio.DBusCallFlags.NONE, 15000, None)
    except Exception as exc:  # noqa: BLE001
        print(f"ERR {exc}", file=sys.stderr)
        return 1
    ok, actual = ret.unpack()[:2]
    if not ok or not actual:
        print("ERR screencast başlamadı", file=sys.stderr)
        return 1
    time.sleep(max(0, ms) / 1000.0)
    try:
        bus.call_sync(DEST, PATH, IFACE, "StopScreencast", None,
                      GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 5000, None)
    except Exception:  # noqa: BLE001
        pass
    deadline = time.time() + 4.0
    while time.time() < deadline:
        if os.path.exists(actual) and os.path.getsize(actual) > 1000:
            break
        time.sleep(0.05)
    time.sleep(0.15)                       # muxer son paketi yazsın
    if not _extract(actual, out):
        print("ERR kare çıkarılamadı", file=sys.stderr)
        try:
            os.unlink(actual)
        except OSError:
            pass
        return 1
    try:
        os.unlink(actual)
    except OSError:
        pass
    print(out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
