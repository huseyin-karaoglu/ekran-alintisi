"""Görünür pencere listesi: GNOME Shell köprüsü → XWayland (python-xlib) → boş.

Kaynak sırası:
1. `ea-windowlist@ekranalintisi.dev` GNOME eklentisi (tüm uygulamalar: native Wayland + XWayland),
   `org.gnome.Shell` üzerinde `com.ekranalintisi.Windows.List` D-Bus metodu (gdbus ile).
2. XWayland pencereleri (`app.x11windows`, python-xlib) — eklenti yokken de çalışır.

Her iki kaynak da üstteki pencere önce olacak şekilde sözlük listesi döndürür:
{"x","y","w","h","title","cls","stack"} (stack: büyük = üstte).
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import time

from . import x11windows

_CACHE: dict = {"t": 0.0, "items": []}
_TTL = 1.2


def _from_extension(timeout: float = 1.5) -> list[dict]:
    gdbus = shutil.which("gdbus")
    if not gdbus or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return []
    try:
        r = subprocess.run([gdbus, "call", "--session", "--dest", "org.gnome.Shell",
                            "--object-path", "/com/ekranalintisi/Windows",
                            "--method", "com.ekranalintisi.Windows.List"],
                           capture_output=True, text=True, timeout=timeout)
    except Exception:  # noqa: BLE001
        return []
    out = (r.stdout or "").strip()
    if r.returncode != 0 or not out.startswith("("):
        return []
    try:
        val = ast.literal_eval(out.rstrip(","))
        raw = val[0] if isinstance(val, tuple) else val
        items = json.loads(raw)
    except Exception:  # noqa: BLE001
        return []
    n = len(items)
    out_items: list[dict] = []
    for i, it in enumerate(items):          # eklenti üstteki önce verir; stack: büyük = üstte
        try:
            out_items.append({"x": int(it["x"]), "y": int(it["y"]), "w": int(it["w"]), "h": int(it["h"]),
                              "title": str(it.get("title", "")), "cls": str(it.get("cls", "")),
                              "stack": n - i, "src": "extension"})
        except Exception:  # noqa: BLE001
            continue
    return out_items


# Uygulama penceresi OLMAYAN kabuk/yardımcı yüzeyler (pencere seçiminde ve menüde görünmez)
_BAD_CLASSES = {"gnome-shell", "gjs", "mutter", "xdg-desktop-portal", "xdg-desktop-portal-gnome",
                "xwaylandvideobridge", "gnome-shell-calendar-server", "nautilus-desktop"}
_BAD_TITLES = {"gnome shell", "mutter", "xwayland videobridge"}


def _is_app_window(it: dict) -> bool:
    """Yalnız gerçek uygulama pencereleri: kabuk panelleri, masaüstü katmanı, minik yardımcılar elenir."""
    cls = str(it.get("cls") or "").strip().lower()
    title = str(it.get("title") or "").strip().lower()
    if cls in _BAD_CLASSES or title in _BAD_TITLES:
        return False
    w, h = int(it.get("w", 0)), int(it.get("h", 0))
    if w < 120 or h < 80:
        return False
    return True


def list_windows(use_cache: bool = True) -> list[dict]:
    now = time.monotonic()
    if use_cache and now - _CACHE["t"] < _TTL:
        return list(_CACHE["items"])
    items = _from_extension()
    if not items:
        items = x11windows.list_windows()
        for i, it in enumerate(items):
            it["src"] = "x11"
    items = [it for it in items if _is_app_window(it)]
    _CACHE["t"] = now
    _CACHE["items"] = items
    return list(items)


def app_label(it: dict) -> str:
    """Menüde görünecek uygulama adı: pencere başlığı (yoksa sınıf adı)."""
    title = str(it.get("title") or "").strip()
    cls = str(it.get("cls") or "").strip()
    if title and cls and cls.lower() not in title.lower():
        return f"{title} — {cls}"
    return title or cls or "Pencere"


def app_key(it: dict) -> str:
    """Uygulama penceresini menüden seçip sonra bulmak için anahtar (sınıf + başlık)."""
    return f"{it.get('cls', '')}\x1f{it.get('title', '')}"


def app_windows(use_cache: bool = True) -> list[dict]:
    """Menüde listelenecek açık uygulama pencereleri (üstteki önce)."""
    return list_windows(use_cache)


def find_window(key: str, use_cache: bool = False) -> dict | None:
    """Menüde seçilen anahtardan güncel pencereyi bulur (pencere taşınmış/kapanmış olabilir)."""
    items = list_windows(use_cache)
    for it in items:
        if app_key(it) == key:
            return it
    want_cls, _, want_title = key.partition("\x1f")
    for it in items:                      # başlık eşleşmesi (sınıf adı değişmiş olabilir)
        if want_title and str(it.get("title") or "") == want_title:
            return it
    if want_cls:                          # aynı uygulamanın (sınıfın) ilk penceresi
        for it in items:
            if str(it.get("cls") or "") == want_cls:
                return it
    return None


def source() -> str:
    """Etkin pencere listesi kaynağı (tanılama için)."""
    return _CACHE["items"][0]["src"] if _CACHE["items"] else "none"
