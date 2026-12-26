#!/usr/bin/env bash
# Ekran Alıntısı Aracı kurulumu: sanal ortam, ikon, başlatıcı, masaüstü dosyası, GNOME eklentisi,
# (isteğe bağlı) GNOME kısayolları.
# Kullanım:  ./install.sh [--hotkeys]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
UUID="ea-windowlist@ekranalintisi.dev"
PY="$ROOT/.venv/bin/python"

echo "[1/6] Python sanal ortamı (.venv)…"
if [ ! -x "$PY" ]; then
  python3 -m venv "$ROOT/.venv"
fi
if ! env -u PYTHONPATH "$PY" -c "import PyQt6, numpy" >/dev/null 2>&1; then
  echo "  -> bağımlılıklar kuruluyor (requirements.txt)…"
  env -u PYTHONPATH "$PY" -m pip install --upgrade pip >/dev/null 2>&1 || true
  env -u PYTHONPATH "$PY" -m pip install -r "$ROOT/requirements.txt"
fi

echo "[2/6] Uygulama simgesi üretiliyor…"
mkdir -p "$ROOT/assets"
env -u PYTHONPATH QT_QPA_PLATFORM=offscreen "$PY" - <<PY
import sys
sys.path.insert(0, "$ROOT")
from PyQt6.QtGui import QGuiApplication
from app import icons
app = QGuiApplication([])
icons.render_app_icon("$ROOT/assets/ekran-alintisi.png")
print("  -> $ROOT/assets/ekran-alintisi.png")
PY

echo "[3/6] Başlatıcı bağlantısı: ~/.local/bin/ekran-alintisi"
mkdir -p "$HOME/.local/bin"
ln -sf "$ROOT/bin/ekran-alintisi" "$HOME/.local/bin/ekran-alintisi"

echo "[4/6] Masaüstü dosyası: ~/.local/share/applications/ekran-alintisi.desktop"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/ekran-alintisi.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Ekran Alıntısı
Name[en]=Snipping Tool
GenericName=Ekran Alıntısı ve Taslak
Comment=Ekran alıntısı yakala, işaretle, kaydet; ekran kaydı al ve GIF'e çevir
Exec=$ROOT/bin/ekran-alintisi %u
Icon=$ROOT/assets/ekran-alintisi.png
Terminal=false
Categories=Utility;Graphics;
StartupNotify=true
StartupWMClass=ekran-alintisi
Actions=snip;video;color;

[Desktop Action snip]
Name=Ekran alıntısı yakala
Exec=$ROOT/bin/ekran-alintisi snip

[Desktop Action video]
Name=Ekran kaydı başlat
Exec=$ROOT/bin/ekran-alintisi video

[Desktop Action color]
Name=Renk seçici
Exec=$ROOT/bin/ekran-alintisi color
EOF
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true

echo "[5/6] GNOME pencere listesi eklentisi: $UUID"
EXT_SRC="$ROOT/extension/$UUID"
EXT_DST="$HOME/.local/share/gnome-shell/extensions/$UUID"
if [ -d "$EXT_SRC" ]; then
  mkdir -p "$HOME/.local/share/gnome-shell/extensions"
  rm -rf "$EXT_DST"
  cp -r "$EXT_SRC" "$EXT_DST"
  gnome-extensions enable "$UUID" >/dev/null 2>&1 || true
  echo "  -> kuruldu. GNOME eklentileri oturum açılışında yüklenir: bir kez çıkış/giriş yapın."
fi

if [ "${1:-}" = "--hotkeys" ]; then
  echo "[6/6] GNOME kısayolları kuruluyor (Super+Shift+S / R / C)…"
  "$ROOT/bin/ekran-alintisi" hotkeys install
else
  echo "[6/6] GNOME kısayolları atlandı. Kurmak için: $ROOT/bin/ekran-alintisi hotkeys install"
fi

echo "Kurulum tamam. Başlatmak için: ekran-alintisi"
