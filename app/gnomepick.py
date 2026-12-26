"""GNOME Shell'in saydam renk seçicisi: org.gnome.Shell.Screenshot.PickColor.

GNOME 45+ bu D-Bus yöntemiyle ekranı dondurmayan, görünmez (saydam) bir katman açar:
imleç renk örnekleyici simgesine dönüşür, altındaki rengi canlı gösterir; tıklanan
pikselin rengi `(a{sv} color=(ddd))` olarak 0..1 aralığında döner. Uygulama ekran
görüntüsü dosyası yazmaz, ekran kararmaz; Esc ile iptal edilir (D-Bus hatası
"Operation was cancelled").
"""
from __future__ import annotations

import re
import shutil

DEST = "org.gnome.Shell.Screenshot"
OBJ = "/org/gnome/Shell/Screenshot"
METHOD = "org.gnome.Shell.Screenshot.PickColor"


def available() -> bool:
    """gdbus var mı (GNOME oturumu ayrıca `command` çağrısının yanıtıyla sınanır)."""
    return bool(shutil.which("gdbus"))


def command(timeout_s: int = 120) -> list[str]:
    return ["gdbus", "call", "--session", "--dest", DEST, "--object-path", OBJ,
            "--method", METHOD, "--timeout", str(timeout_s)]


def parse(output: str) -> tuple[int, int, int] | None:
    """gdbus çıktısı `({'color': <(0.5, 0.25, 0.75)>},)` → (128, 64, 191)."""
    m = re.search(r"\(\s*([0-9.eE+-]+)\s*,\s*([0-9.eE+-]+)\s*,\s*([0-9.eE+-]+)\s*\)", output or "")
    if not m:
        return None
    try:
        vals = [max(0, min(255, int(round(float(x) * 255)))) for x in m.groups()]
    except ValueError:
        return None
    return vals[0], vals[1], vals[2]


def is_cancel(err: str) -> bool:
    e = (err or "").lower()
    return "cancel" in e or "iptal" in e


def is_timeout(err: str) -> bool:
    """D-Bus yanıtı gelmeden süre doldu (kullanıcı hiç tıklamadı) — iptal sayılır."""
    e = (err or "").lower()
    return "timeout" in e or "timed out" in e or "zaman aşım" in e


def run(timeout_s: int = 120):
    """Senkron çağrı (test/CLI için): (rgb|None, iptal_mi, hata_metni)."""
    import subprocess
    try:
        r = subprocess.run(command(timeout_s), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, timeout=timeout_s + 10)
    except Exception as exc:  # noqa: BLE001
        return None, False, str(exc)
    if r.returncode == 0:
        rgb = parse(r.stdout)
        return (rgb, False, "") if rgb else (None, False, r.stdout.strip()[:200])
    return None, is_cancel(r.stderr), r.stderr.strip()[:200]
