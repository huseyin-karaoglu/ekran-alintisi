"""GNOME özel kısayollarını (gsettings) kurar/kaldırır ve durumunu bildirir.

Kısayollar uygulama içinden düzenlenebilir: tuş dizileri `settings["keys"]` içinde
`shortcuts.GROUPS` kimlikleriyle ("sys_snip", "sys_video", "sys_color") tutulur;
burada Qt dizisi ("Meta+Shift+S") GNOME biçimine ("<Super><Shift>s") çevrilir.
"""
from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
# (gsettings anahtarı, görünen ad, kısayol kimliği, komut)
BINDINGS = [
    ("ekran-alintisi-snip", "Ekran alıntısı", "sys_snip", "snip"),
    ("ekran-alintisi-video", "Ekran kaydı", "sys_video", "video"),
    ("ekran-alintisi-color", "Renk seçici", "sys_color", "color"),
]

_QT_MODS = {
    "ctrl": "<Control>", "control": "<Control>", "alt": "<Alt>", "shift": "<Shift>",
    "meta": "<Super>", "super": "<Super>",
}
_QT_KEYS = {
    "print": "Print", "space": "space", "esc": "Escape", "escape": "Escape",
    "return": "Return", "enter": "Return", "delete": "Delete", "del": "Delete",
    "tab": "Tab", "backspace": "BackSpace", "home": "Home", "end": "End",
    "pageup": "Page_Up", "pagedown": "Page_Down", "insert": "Insert", "ins": "Insert",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "=": "equal", "-": "minus", ",": "comma", ".": "period", "/": "slash",
    "\\": "backslash", "`": "grave", "[": "bracketleft", "]": "bracketright",
    "'": "apostrophe", ";": "semicolon",
}


def to_gnome(seq_text: str) -> str:
    """Qt tuş dizisi ("Meta+Shift+S") → GNOME hızlandırıcısı ("<Super><Shift>s").

    Bilinmeyen değiştirici/tuş → boş dize (o kısayol GNOME'a kurulmaz).
    """
    parts = [p for p in (seq_text or "").split("+") if p]
    if not parts:
        return ""
    key, mods = parts[-1], parts[:-1]
    out = []
    for m in mods:
        g = _QT_MODS.get(m.lower())
        if not g:
            return ""
        out.append(g)
    k = _QT_KEYS.get(key.lower())
    if k is None:
        if len(key) == 1:
            k = key.lower()
        elif re.fullmatch(r"[Ff]\d{1,2}", key):
            k = key.upper()
        else:
            return ""
    return "".join(out) + k


def pretty(seq_text: str) -> str:
    """Gösterim: Qt'nin "Meta" adı GNOME dilinde "Super"."""
    return (seq_text or "").replace("Meta+", "Super+").replace("Meta", "Super") or "kapalı"


def _gsettings(*args: str) -> subprocess.CompletedProcess:
    """gsettings çağrısı: d-bus yanıt vermezse araç donmasın diye 4 sn zaman aşımı."""
    try:
        return subprocess.run(["gsettings", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, timeout=4)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return subprocess.CompletedProcess(["gsettings", *args], 1, "", str(exc))


def _get() -> list[str]:
    r = _gsettings("get", SCHEMA, "custom-keybindings")
    if r.returncode != 0:
        return []
    raw = r.stdout.strip()
    if raw.startswith("@as"):
        raw = raw[3:].strip()
    try:
        val = ast.literal_eval(raw)
        return list(val) if isinstance(val, (list, tuple)) else []
    except Exception:  # noqa: BLE001
        return []


def _set_list(items: list[str]) -> None:
    _gsettings("set", SCHEMA, "custom-keybindings", "[" + ", ".join(f"'{i}'" for i in items) + "]")


def launcher_path() -> str:
    found = shutil.which("ekran-alintisi")
    if found:
        return found
    p = Path.home() / ".local" / "bin" / "ekran-alintisi"
    if p.exists():
        return str(p)
    root = Path(__file__).resolve().parent.parent
    return str(root / "bin" / "ekran-alintisi")


def _binding_for(sid: str, settings) -> str:
    """Kısayol kimliğinin GNOME bağlaması (boş dize → kapalı)."""
    from . import shortcuts
    seq = shortcuts.defaults().get(sid, "") if settings is None else shortcuts.seq(settings, sid)
    return to_gnome(seq)


def install(settings=None) -> dict:
    res = {"ok": [], "errors": [], "off": []}
    if not shutil.which("gsettings"):
        res["errors"].append("gsettings bulunamadı")
        return res
    cur = _get()
    binp = launcher_path()
    for key, name, sid, cmd in BINDINGS:
        path = f"{BASE}{key}/"
        binding = _binding_for(sid, settings)
        if not binding:                     # kısayol kapalıysa GNOME'dan da kaldır
            if path in cur:
                cur.remove(path)
            res["off"].append(key)
            continue
        r1 = _gsettings("set", f"{SCHEMA}.custom-keybinding:{path}", "name", name)
        r2 = _gsettings("set", f"{SCHEMA}.custom-keybinding:{path}", "command", f"{binp} {cmd}")
        r3 = _gsettings("set", f"{SCHEMA}.custom-keybinding:{path}", "binding", binding)
        for r in (r1, r2, r3):
            if r.returncode != 0:
                res["errors"].append(r.stderr.strip() or "gsettings hatası")
                break
        else:
            res["ok"].append(key)
            if path not in cur:
                cur.append(path)
    _set_list(cur)
    return res


def uninstall() -> dict:
    res = {"ok": [], "errors": []}
    cur = _get()
    keep = []
    for p in cur:
        if any(p.endswith(k + "/") for k, *_ in BINDINGS):
            res["ok"].append(p)
        else:
            keep.append(p)
    if shutil.which("gsettings"):
        _set_list(keep)
    return res


def status(settings=None) -> dict:
    cur = _get()
    out = {}
    for key, _name, sid, _cmd in BINDINGS:
        path = f"{BASE}{key}/"
        binding = _binding_for(sid, settings)
        if not binding:                     # kapalıysa kurulu sayılmaz; artık kalmasın yeter
            out[key] = path not in cur
            continue
        ok = path in cur
        if ok and shutil.which("gsettings"):
            r = _gsettings("get", f"{SCHEMA}.custom-keybinding:{path}", "binding")
            ok = r.stdout.strip().strip("'").lower() == binding.lower()
        out[key] = bool(ok)
    return out


def apply(settings=None) -> dict | None:
    """Kısayollar GNOME'a kuruluysa ayardaki yeni tuşlarla yeniden kurar."""
    try:
        st = status(settings)
    except Exception:  # noqa: BLE001
        return None
    if any(st.values()):
        return install(settings)
    return None


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    if action == "install":
        print(install())
    elif action == "uninstall":
        print(uninstall())
    else:
        print(status())
