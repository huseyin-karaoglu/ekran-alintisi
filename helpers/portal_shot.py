#!/usr/bin/python3
"""Tam ekran görüntüsünü xdg-desktop-portal (GNOME Wayland) üzerinden alır.

Kullanım:  portal_shot.py <cikti.png> [--cursor]
Stdout:    alınan dosyanın yolu
Çıkış kodu: 0 başarı, 1 hata (hata mesajı stderr'de)

Neden portal? GNOME Wayland'de X11 araçları (scrot, x11grab) yalnızca XWayland
pencerelerini görür; org.gnome.Shell.Screenshot D-Bus'u da normal
kullanıcılara kapalıdır ("Screenshot is not allowed"). Portal, GNOME'un
kendi ekran görüntüsü altyapısını kullanır ve onay penceresi açmaz
(interactive=false).
"""
import os
import random
import string
import sys
import urllib.parse

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

PORTAL = "org.freedesktop.portal.Desktop"
OBJ = "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.portal.Screenshot"


def take(interactive=False, timeout=120.0):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    sender = bus.get_unique_name().lstrip(":").replace(".", "_")
    token = "ea" + "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
    opts = {
        "handle_token": GLib.Variant("s", token),
        "interactive": GLib.Variant("b", interactive),
    }
    ret = bus.call_sync(
        PORTAL, OBJ, IFACE, "Screenshot",
        GLib.Variant("(sa{sv})", ("", opts)),
        GLib.VariantType("(o)"),
        Gio.DBusCallFlags.NONE, -1, None,
    )
    req_path = ret.unpack()[0] or f"{OBJ}/request/{sender}/{token}"
    loop = GLib.MainLoop()
    out = {}

    def on_response(_c, _s, _p, _i, _sig, params):
        code, results = params.unpack()
        out["code"] = code
        out["uri"] = results.get("uri")
        loop.quit()
        return None

    sub = bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response",
                               req_path, None, Gio.DBusSignalFlags.NONE, on_response)

    def bail():
        out["timeout"] = True
        loop.quit()
        return False

    src = GLib.timeout_add(int(timeout * 1000), bail)
    loop.run()
    GLib.source_remove(src)
    bus.signal_unsubscribe(sub)
    if out.get("timeout"):
        raise TimeoutError("portal yanıt vermedi")
    if out.get("code") != 0 or not out.get("uri"):
        raise RuntimeError(f"portal reddetti (code={out.get('code')})")
    path = urllib.parse.unquote(urllib.parse.urlparse(out["uri"]).path)
    return path


def main(argv):
    if len(argv) < 2:
        print("kullanım: portal_shot.py <cikti.png> [--cursor]", file=sys.stderr)
        return 2
    dst = os.path.abspath(os.path.expanduser(argv[1]))
    try:
        tmo = 120.0
        for i, a in enumerate(argv):
            if a == "--timeout" and i + 1 < len(argv):
                tmo = float(argv[i + 1])
        src = take(interactive="--interactive" in argv, timeout=tmo)
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        with open(src, "rb") as fsrc, open(dst, "wb") as fdst:
            fdst.write(fsrc.read())
        print(dst)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"portal_shot: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
