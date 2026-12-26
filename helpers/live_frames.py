#!/usr/bin/python3
"""Canlı renk akışı: GNOME Screencast → özel pipeline → FIFO → ham RGB kareler (stdout).

Neden? Renk seçicide ekran görüntüsü dosyası yazmadan, ekranı dondurmadan imlecin
altındaki rengi ANLIK göstermek için. GNOME'un `PickColor` yöntemi rengi ancak
tıklamadan sonra döndürür; `Screencast` ise özel `pipeline` seçeneğiyle ham kareleri
bize akıtır. `filesink` hedefi bizim oluşturduğumuz FIFO'dur (`<stem>.undefined`,
GNOME 50 özel pipeline'da uzantı eklemez) — diske hiçbir dosya yazılmaz, kareler
borudan geçer, `draw-cursor=false` olduğu için imleç kareye girmez.

Protokol:
    live_frames.py <stem> <W> <H> [fps]
    stderr: "READY <fifo>" (kayıt başladı) | "ERR ..." ; stdout: W*H*3 baytlık RGB kareler
    stdin "STOP" veya SIGTERM → StopScreencast, çıkış
"""
import os
import signal
import sys
import threading
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

DEST = "org.gnome.Shell.Screencast"
PATH = "/org/gnome/Shell/Screencast"
IFACE = "org.gnome.Shell.Screencast"
EXTS = (".undefined", ".webm", ".mp4", "")


def log(msg: str):
    print(msg, file=sys.stderr, flush=True)


def main(argv) -> int:
    if len(argv) < 4:
        log("kullanım: live_frames.py <stem> <W> <H> [fps]")
        return 2
    stem = os.path.abspath(os.path.expanduser(argv[1]))
    try:
        W, H = int(argv[2]), int(argv[3])
        fps = int(argv[4]) if len(argv) > 4 else 10
    except ValueError:
        log("ERR geçersiz sayı")
        return 2
    frame_size = W * H * 3
    paths = [stem + e for e in EXTS]
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass
    for p in paths:
        try:
            os.mkfifo(p)
        except OSError as exc:
            log(f"ERR fifo {p}: {exc}")
            return 1

    stop = threading.Event()
    active = {"path": None}
    out = sys.stdout.buffer
    lock = threading.Lock()

    def reader(path: str):
        try:
            with open(path, "rb", buffering=0) as f:
                active["path"] = path
                buf = bytearray()
                while not stop.is_set():
                    chunk = f.read(frame_size)
                    if not chunk:
                        break
                    buf += chunk
                    while len(buf) >= frame_size:
                        frame = bytes(buf[:frame_size])
                        del buf[:frame_size]
                        with lock:
                            out.write(frame)
                            out.flush()
        except BrokenPipeError:
            stop.set()
        except Exception as exc:  # noqa: BLE001
            log(f"reader {path}: {exc}")

    for p in paths:
        threading.Thread(target=reader, args=(p,), daemon=True).start()
    time.sleep(0.15)

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    opts = {
        "framerate": GLib.Variant("i", max(1, min(30, fps))),
        "draw-cursor": GLib.Variant("b", False),
        "pipeline": GLib.Variant(
            "s", f"videoconvert ! videoscale ! videorate ! "
                 f"video/x-raw,format=RGB,width={W},height={H},framerate={max(1, min(30, fps))}/1"),
    }

    def stop_cast():
        try:
            bus.call_sync(DEST, PATH, IFACE, "StopScreencast", None,
                          GLib.VariantType("(b)"), Gio.DBusCallFlags.NONE, 4000, None)
        except Exception:  # noqa: BLE001
            pass

    def by_stdin():
        for line in sys.stdin:
            if line.strip().upper() == "STOP":
                break
        stop.set()
        stop_cast()
        os._exit(0)

    threading.Thread(target=by_stdin, daemon=True).start()

    def on_term(_sig, _frm):
        stop.set()
        stop_cast()
        os._exit(0)

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    try:
        ret = bus.call_sync(DEST, PATH, IFACE, "Screencast", GLib.Variant("(sa{sv})", (stem, opts)),
                            GLib.VariantType("(bs)"), Gio.DBusCallFlags.NONE, 15000, None)
        ok, _path = ret.unpack()
    except Exception as exc:  # noqa: BLE001
        log(f"ERR {exc}")
        return 1
    if not ok:
        log("ERR Screencast reddedildi")
        return 1
    deadline = time.time() + 5.0
    while time.time() < deadline and active["path"] is None:
        time.sleep(0.05)
    log(f"READY {active['path'] or stem}")
    while not stop.is_set():
        time.sleep(0.2)
    stop_cast()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
