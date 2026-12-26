"""Uygulama sabitleri, yollar ve ayarlar (Win11 Ekran Alıntısı Aracı karşılığı)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "Ekran Alıntısı"
APP_ID = "ekran-alintisi"
VERSION = "1.0.0"

ROOT = Path(__file__).resolve().parent.parent
HELPERS = ROOT / "helpers"
ASSETS = ROOT / "assets"
SYSTEM_PYTHON = "/usr/bin/python3"          # gi (PyGObject) sistemde burada
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_ID
CONFIG_FILE = CONFIG_DIR / "config.json"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / APP_ID
IPC_NAME = f"{APP_ID}-{os.getuid()}"

MODE_LABELS = {
    "rect": "Dikdörtgen",
    "freeform": "Serbest biçimli",
    "window": "Pencere",
    "full": "Tam ekran",
    "video": "Video",
    "color": "Renk seçici",
}
MODE_ORDER = ["rect", "freeform", "window", "full", "video"]
AUDIO_SOURCES = {
    "none": "Sessiz (ses kaydı yok)",
    "mic": "Mikrofon",
    "system": "Sistem sesi (hoparlör çıkışı)",
    "both": "Mikrofon + Sistem sesi",
}


def audio_flags(settings) -> tuple[bool, bool]:
    """(mikrofon, sistem sesi) — eski `mic_default` ayarıyla geriye uyumlu."""
    src = str(settings.get("audio_source", "") or "")
    if src not in AUDIO_SOURCES:
        src = "mic" if settings.get("mic_default") else "none"
    return src in ("mic", "both"), src in ("system", "both")
DELAY_VALUES = [0, 1, 3, 5, 10]
DEFAULT_PROFILE = "Varsayılan"

# Profil dosyasına kaydedilen ayar anahtarları (recent/profiles/profile hariç)
PROFILE_KEYS = [
    "mode", "delay", "perfect", "quick_mark", "auto_save", "snips_dir", "videos_dir",
    "html_add_url", "copy_to_clipboard", "video_fps", "video_format", "mic_default", "audio_source",
    "video_volume", "video_muted", "ocr_lang", "tray",
    "name_prefix", "silent_capture",
    "theme", "pen_color", "pen_size", "hl_color", "hl_size", "shape_color", "shape_size",
    "shape_fill", "emoji_size",
]

DEFAULTS = {
    "mode": "rect",
    "delay": 0,
    "perfect": False,
    "quick_mark": False,
    "auto_save": True,
    "snips_dir": str(Path.home() / "Pictures" / "Screenshots"),
    "videos_dir": str(Path.home() / "Videos" / "Ekran Kayıtları"),
    "html_add_url": False,
    "copy_to_clipboard": True,
    "video_fps": 30,
    "video_format": "mp4",           # mp4 (varsayılan) | webm | mkv | mov | avi
    "name_prefix": "",               # boş: dosya adı yalnız tarih-saat
    "silent_capture": True,          # sessiz/efektsiz ekran görüntüsü (portal parlaması yok)
    "mic_default": False,
    "audio_source": "system",        # none | mic | system | both  (system = hoparlör çıkışı/monitör)
    "video_volume": 100,             # oynatıcı ses düzeyi (0-100)
    "video_muted": False,            # oynatıcı sessize alınmış mı
    "ocr_lang": "tr",
    "tray": True,
    "pen_color": "#e81123",
    "pen_size": 4,
    "hl_color": "#fff100",
    "hl_size": 18,
    "shape_color": "#e81123",
    "shape_size": 4,
    "shape_fill": False,
    "emoji_size": 44,
    "theme": "auto",                # "dark" | "light" | "auto" (sistem)
    "save_filter": "",              # son kullanılan "Farklı kaydet" türü
    "color_native": True,           # eski anahtar (geriye uyum): saydam renk seçici açık mı
    "color_mode": "live",           # renk seçici: live (saydam + canlı kod) · stream (sürekli akış) · gnome · loupe (mercek)
    "color_fmt": "HEX",             # canlı kod göstergesinin biçimi (C ile döner: HEX/RGB/HSL)
    "keys": {},                     # klavye kısayolu değişiklikleri (shortcuts.py kimlikleri)
    "profile": DEFAULT_PROFILE,     # etkin profil
    "profiles": {},                 # ad -> {PROFILE_KEYS: değer}
    "recent": [],
}


class Settings(dict):
    """JSON tabanlı ayar sözlüğü; eksik alanlar DEFAULTS'tan tamamlanır."""

    def __init__(self):
        super().__init__(json.loads(json.dumps(DEFAULTS)))
        self.load()

    def load(self):
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    # None değerler (eski sürümden kalan eksik alanlar) varsayılana düşer
                    self[k] = DEFAULTS[k] if (v is None and k in DEFAULTS) else v
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001 — bozuk ayar dosyası varsayılana düşer
            pass

    def save(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(CONFIG_FILE)

    # --- kısayollar -------------------------------------------------------
    def snips_dir(self) -> Path:
        p = Path(os.path.expanduser(str(self["snips_dir"])))
        p.mkdir(parents=True, exist_ok=True)
        return p

    def videos_dir(self) -> Path:
        p = Path(os.path.expanduser(str(self["videos_dir"])))
        p.mkdir(parents=True, exist_ok=True)
        return p

    def add_recent(self, path: str):
        lst = [str(path)] + [p for p in self.get("recent", []) if p != str(path)]
        self["recent"] = lst[:12]
        self.save()

    # --- profiller --------------------------------------------------------
    def snapshot(self) -> dict:
        return {k: json.loads(json.dumps(self.get(k, DEFAULTS[k]))) for k in PROFILE_KEYS}

    def profile_names(self) -> list[str]:
        extra = [n for n in self.get("profiles", {}) if n and n != DEFAULT_PROFILE]
        return [DEFAULT_PROFILE] + sorted(extra)

    def apply_profile_values(self, name: str):
        if name == DEFAULT_PROFILE:
            for k in PROFILE_KEYS:
                self[k] = json.loads(json.dumps(DEFAULTS[k]))
        else:
            prof = self.get("profiles", {}).get(name, {})
            for k in PROFILE_KEYS:
                if k in prof:
                    self[k] = json.loads(json.dumps(prof[k]))
        self["profile"] = name

    def select_profile(self, name: str) -> bool:
        """Profili etkin yapar ve değerlerini uygular. Bilinmeyen ad → False."""
        name = (name or "").strip()
        if name != DEFAULT_PROFILE and name not in self.get("profiles", {}):
            return False
        self.apply_profile_values(name)
        self.save()
        return True

    def save_profile(self, name: str) -> str:
        """Geçerli ayarları profile kaydeder ve o profili etkin yapar."""
        name = (name or "").strip() or DEFAULT_PROFILE
        if name != DEFAULT_PROFILE:
            self.setdefault("profiles", {})[name] = self.snapshot()
        self["profile"] = name
        self.save()
        return name

    def update_active_profile(self):
        """Etkin profil varsayılan değilse, değişen ayarları profile geri yazar."""
        name = self.get("profile", DEFAULT_PROFILE)
        if name and name != DEFAULT_PROFILE:
            self.setdefault("profiles", {})[name] = self.snapshot()

    def delete_profile(self, name: str) -> bool:
        if name == DEFAULT_PROFILE or name not in self.get("profiles", {}):
            return False
        del self["profiles"][name]
        self.save()
        if self.get("profile") == name:
            self.select_profile(DEFAULT_PROFILE)
        return True


def timestamp_name(prefix: str, ext: str, when=None) -> str:
    """Windows'taki 'Screenshot 2024-01-01 123456.png' biçiminin Türkçesi."""
    import datetime as _dt

    when = when or _dt.datetime.now()
    return f"{prefix} {when:%Y-%m-%d %H-%M-%S}{ext}".strip()


def unique_path(directory: Path, name: str) -> Path:
    p = directory / name
    if not p.exists():
        return p
    stem, ext = p.stem, p.suffix
    for i in range(2, 1000):
        cand = directory / f"{stem} ({i}){ext}"
        if not cand.exists():
            return cand
    return p
