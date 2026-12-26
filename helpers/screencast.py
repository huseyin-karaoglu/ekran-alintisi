#!/usr/bin/python3
"""GNOME Shell'in org.gnome.Shell.Screencast D-Bus API'si ile ekran kaydı.

Neden bu arayüz? GNOME 50 Wayland'de x11grab/scrot yerel Wayland pencerelerini
görmez, ScreenCast portalı ise her kayıtta onay penceresi açar. Bu arayüz
oturum açık kullanıcı için izinlidir (org.gnome.Shell.Screenshot kapalıdır,
Screencast açıktır) ve onay sormadan tüm monitörü VP8/webm olarak kaydeder.
Kayıt tam ekran alınır; uygulama seçilen bölgeyi ffmpeg ile kırpar.

Protokol (stdin/stdout üzerinden basit satır tabanlı):
    screencast.py <cikti.webm> [fps] [x,y,w,h]
    -> "READY" yazdırır, kayıt başlar (x,y,w,h verilirse ScreencastArea ile o bölge)
    stdin'e "STOP" gelince (veya SIGTERM) StopScreencast çağırır, "DONE" yazdırıp çıkar.
"""
import os
import sys
import threading
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

DEST = "org.gnome.Shell.Screencast"
PATH = "/org/gnome/Shell/Screencast"
IFACE = "org.gnome.Shell.Screencast"


def main(argv):
    if len(argv) < 2:
        print("kullanım: screencast.py <cikti.webm> [fps]", file=sys.stderr)
        return 2
    out = os.path.abspath(os.path.expanduser(argv[1]))
    fps = int(argv[2]) if len(argv) > 2 else 30
    area = None
    if len(argv) > 3 and argv[3].strip():
        try:
            ax, ay, aw, ah = (int(float(v)) for v in argv[3].split(","))
            if aw > 0 and ah > 0:
                area = (ax, ay, aw, ah)
        except Exception:  # noqa: BLE001
            area = None
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    try:
        os.unlink(out)
    except FileNotFoundError:
        pass

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    opts = {
        "framerate": GLib.Variant("i", fps),
        "draw-cursor": GLib.Variant("b", True),
        "pipeline": GLib.Variant(
            "s",
            "videoconvert ! videorate ! vp8enc deadline=1 cpu-used=8 threads=4 "
            "keyframe-mode=1 keyframe-max-dist=30 ! webmmux",
        ),
    }
    try:
        template = out[:-5] if out.lower().endswith(".webm") else out
        if area:
            ret = bus.call_sync(
                DEST, PATH, IFACE, "ScreencastArea",
                GLib.Variant("(iiiisa{sv})", (area[0], area[1], area[2], area[3], template, opts)),
                GLib.VariantType("(bs)"),
                Gio.DBusCallFlags.NONE, 20000, None,
            )
        else:
            ret = bus.call_sync(
                DEST, PATH, IFACE, "Screencast",
                GLib.Variant("(sa{sv})", (template, opts)),
                GLib.VariantType("(bs)"),
                Gio.DBusCallFlags.NONE, 20000, None,
            )
    except Exception as exc:  # noqa: BLE001
        print(f"ERR {exc}", file=sys.stderr)
        return 1
    ok, path = ret.unpack()[:2]
    if not ok:
        print("ERR screencast başlamadı", file=sys.stderr)
        return 1
    actual = path or (out[:-5] + ".webm" if out.lower().endswith(".webm") else out + ".webm")
    if actual != out and os.path.exists(actual):
        os.replace(actual, out)

    print("READY", flush=True)
    stop_evt = threading.Event()
    loop = GLib.MainLoop()

    def wait_stdin():
        try:
            while True:
                line = sys.stdin.readline()
                if not line or line.strip().upper() == "STOP":
                    break
        finally:
            stop_evt.set()
            GLib.idle_add(loop.quit)

    t = threading.Thread(target=wait_stdin, daemon=True)
    t.start()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 15, lambda *_: (loop.quit(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 2, lambda *_: (loop.quit(), False)[1])
    loop.run()
    try:
        bus.call_sync(DEST, PATH, IFACE, "StopScreencast", None,
                      GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 5000, None)
    except Exception:  # noqa: BLE001
        pass
    if actual != out and os.path.exists(actual):
        os.replace(actual, out)
    # gnome-shell dosyayı sonlandırmak için ~100-300ms ister
    for _ in range(40):
        if os.path.exists(out) and os.path.getsize(out) > 1000:
            break
        time.sleep(0.1)
    time.sleep(0.4)
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
