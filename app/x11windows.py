"""XWayland/X11 pencere geometrileri (python-xlib ile, isteğe bağlı).

GNOME Wayland native pencereler için pencere listesi API'si vermez; ancak XWayland üzerinde
çalışan uygulamalar (Chrome, Electron, VS Code, JetBrains, oyunlar…) `_NET_CLIENT_LIST` içinde
görünür ve gerçek geometrileriyle seçilebilir. Gizli (minimize) pencereler atlanır.
"""
from __future__ import annotations

import os


def list_windows(display_name: str | None = None) -> list[dict]:
    """Görünür X11 pencereleri: üstteki önce. Hata/eksik ortamda boş liste döner."""
    try:
        from Xlib import X, display as xdisplay
    except Exception:  # noqa: BLE001
        return []
    name = display_name or os.environ.get("DISPLAY") or ":0"
    try:
        d = xdisplay.Display(name)
    except Exception:  # noqa: BLE001
        return []
    try:
        root = d.screen().root
        atom = d.intern_atom
        a_list = atom("_NET_CLIENT_LIST")
        a_stack = atom("_NET_CLIENT_LIST_STACKING")
        a_state = atom("_NET_WM_STATE")
        a_type = atom("_NET_WM_WINDOW_TYPE")
        type_ok = {atom("_NET_WM_WINDOW_TYPE_NORMAL"), atom("_NET_WM_WINDOW_TYPE_DIALOG"),
                   atom("_NET_WM_WINDOW_TYPE_UTILITY")}
        hidden = atom("_NET_WM_STATE_HIDDEN")

        def values(w, a):
            p = w.get_full_property(a, X.AnyPropertyType)
            return list(p.value) if p is not None else []

        stack = values(root, a_stack)
        order = {wid: i for i, wid in enumerate(stack)}  # büyük = üstte
        wids = values(root, a_list) or stack
        out: list[dict] = []
        for wid in wids:
            try:
                w = d.create_resource_object("window", wid)
                attrs = w.get_attributes()
                if attrs.map_state != X.IsViewable:
                    continue
                states = values(w, a_state)
                if hidden in states:
                    continue
                types = values(w, a_type)
                if types and not (set(types) & type_ok):
                    continue
                geo = w.get_geometry()
                if geo.width < 64 or geo.height < 64:
                    continue
                t = w.translate_coords(root, 0, 0)
                x, y = -t.x, -t.y
                cls = w.get_wm_class() or ()
                out.append({
                    "x": int(x), "y": int(y), "w": int(geo.width), "h": int(geo.height),
                    "title": (w.get_wm_name() or "") if isinstance(w.get_wm_name(), str) else "",
                    "cls": cls[0] if cls else "",
                    "stack": order.get(wid, 0),
                })
            except Exception:  # noqa: BLE001
                continue
        out.sort(key=lambda it: -it["stack"])  # üstteki önce
        return out
    except Exception:  # noqa: BLE001
        return []
    finally:
        try:
            d.close()
        except Exception:  # noqa: BLE001
            pass
