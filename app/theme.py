"""Windows 11 (Fluent) teması — Koyu / Açık / Otomatik (sistem) paletleri + QSS.

Tema adı "dark" | "light" | "auto". "auto" sistemin renk şemasını izler
(Qt styleHints().colorScheme(), yoksa GNOME gsettings color-scheme).
set_theme() modül düzeyindeki renk adlarını (BG, SURFACE, …) günceller; widget'lar
bu adları çizim/kurulum anında okuduğu için yeni pencereler doğru renkleri alır,
açık pencereler için apply_theme() + retheme çağrılır.
"""
from __future__ import annotations

import subprocess

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

DARK = {
    "BG": "#202020", "SURFACE": "#2b2b2b", "SURFACE2": "#333333", "SURFACE3": "#3a3a3a",
    "BORDER": "#3d3d3d", "BORDER_STRONG": "#525252",
    "TEXT": "#ffffff", "TEXT2": "#c8c8c8", "TEXT3": "#9b9b9b",
    "ACCENT": "#60cdff", "ACCENT_PRESSED": "#4bb8e8", "ACCENT_TEXT": "#0a0a0a",
    "HOVER": "#3a3a3a", "PRESSED": "#474747", "DANGER": "#ff6b6b", "SELECTION": "#60cdff",
    "INPUT": "#2a2a2a", "DISABLED": "#6e6e6e", "DISABLED_BG": "#2a2a2a",
    "HANDLE": "#5a5a5a", "HANDLE_HOVER": "#6f6f6f", "SLIDER_BORDER": "#555555",
    "BADGE_BG": "#1e1e1e", "RECBAR_BG": "#1c1c1c",
    "ICON": "#eaeaea", "CANVAS_BG": "#1b1b1b", "CANVAS_FRAME": "#2e2e2e",
    "CHECKER_A": "#3a3a3a", "CHECKER_B": "#4a4a4a",
    "HERO_WIN": "#2b2b2b", "HERO_BAR": "#3d3d3d", "HERO_LINE": "#454545", "HERO_EDGE": "#5a5a5a",
    "HERO_RING_ALPHA": "26", "HERO_SEL_ALPHA": "34",
}

LIGHT = {
    "BG": "#f3f3f3", "SURFACE": "#ffffff", "SURFACE2": "#fbfbfb", "SURFACE3": "#ebebeb",
    "BORDER": "#e2e2e2", "BORDER_STRONG": "#c4c4c4",
    "TEXT": "#1b1b1b", "TEXT2": "#3b3b3b", "TEXT3": "#666666",
    "ACCENT": "#005fb8", "ACCENT_PRESSED": "#004f9c", "ACCENT_TEXT": "#ffffff",
    "HOVER": "#e9e9e9", "PRESSED": "#dcdcdc", "DANGER": "#c42b1c", "SELECTION": "#005fb8",
    "INPUT": "#ffffff", "DISABLED": "#a0a0a0", "DISABLED_BG": "#efefef",
    "HANDLE": "#b4b4b4", "HANDLE_HOVER": "#8f8f8f", "SLIDER_BORDER": "#9a9a9a",
    "BADGE_BG": "#ececec", "RECBAR_BG": "#ffffff",
    "ICON": "#2b2b2b", "CANVAS_BG": "#dcdcdc", "CANVAS_FRAME": "#c9c9c9",
    "CHECKER_A": "#e9e9e9", "CHECKER_B": "#f7f7f7",
    "HERO_WIN": "#ffffff", "HERO_BAR": "#ececec", "HERO_LINE": "#d0d0d0", "HERO_EDGE": "#b3b3b3",
    "HERO_RING_ALPHA": "30", "HERO_SEL_ALPHA": "40",
}

PALETTES = {"dark": DARK, "light": LIGHT}
THEME_LABELS = {"dark": "Koyu", "light": "Açık", "auto": "Otomatik (sistem)"}

mode = "dark"
active = "dark"

# Modül düzeyinde renk adları (theme.BG gibi erişilir)
globals().update(DARK)


def _tick_url(accent: str) -> str:
    """Onay kutusu tiki: parlak vurgu renginde koyu, koyu vurguda beyaz tik (okunabilirlik)."""
    from pathlib import Path
    a = accent.lstrip("#")
    r, g, b = (int(a[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    name = "check_dark.svg" if lum > 0.55 else "check_white.svg"
    return (Path(__file__).with_name("assets") / name).as_posix()


def _palette_qss(p: dict) -> str:
    tick = _tick_url(p["ACCENT"])
    return f"""
* {{ font-family: "Segoe UI", "Inter", "Ubuntu", "Cantarell", "Noto Sans", sans-serif;
     font-size: 13px; color: {p['TEXT']}; outline: none; }}
QWidget {{ background: transparent; }}
QMainWindow, QDialog, QMenu, QToolTip {{ background-color: {p['BG']}; }}
QWidget#root {{ background-color: {p['BG']}; }}

QToolTip {{ border: 1px solid {p['BORDER']}; padding: 4px 8px; border-radius: 4px; color: {p['TEXT']}; }}

/* ---------- düğmeler ---------- */
QPushButton {{
    background-color: {p['SURFACE2']}; border: 1px solid {p['BORDER']}; border-radius: 6px;
    padding: 6px 12px; min-height: 20px; color: {p['TEXT']};
}}
QPushButton:hover {{ background-color: {p['SURFACE3']}; border-color: {p['BORDER_STRONG']}; }}
QPushButton:pressed {{ background-color: {p['PRESSED']}; }}
QPushButton:disabled {{ color: {p['DISABLED']}; background-color: {p['DISABLED_BG']}; border-color: {p['BORDER']}; }}
QPushButton[accent="true"] {{ background-color: {p['ACCENT']}; color: {p['ACCENT_TEXT']}; border: 1px solid {p['ACCENT']}; font-weight: 600; }}
QPushButton[accent="true"]:hover {{ background-color: {p['ACCENT_PRESSED']}; }}
QPushButton[flat="true"] {{ background: transparent; border: 1px solid transparent; }}
QPushButton[flat="true"]:hover {{ background-color: {p['HOVER']}; }}
QPushButton[flat="true"]:checked {{ background-color: {p['SURFACE3']}; border-color: {p['BORDER_STRONG']}; }}
QPushButton[seg="true"] {{ background: transparent; border: none; border-radius: 6px; padding: 6px 14px; color: {p['TEXT2']}; }}
QPushButton[seg="true"]:hover {{ background-color: {p['HOVER']}; }}
QPushButton[seg="true"]:checked {{ background-color: {p['SURFACE3']}; color: {p['TEXT']}; font-weight: 600; }}

QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 4px; color: {p['TEXT']}; }}
QToolButton:hover {{ background-color: {p['HOVER']}; }}
QToolButton:pressed {{ background-color: {p['PRESSED']}; }}
QToolButton:checked {{ background-color: {p['SURFACE3']}; border-color: {p['BORDER_STRONG']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* ---------- açılır listeler ---------- */
QComboBox {{
    background-color: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 5px 24px 5px 10px; combobox-popup: 0; color: {p['TEXT']};
}}
QComboBox:hover {{ background-color: {p['HOVER']}; }}
QComboBox:on {{ background-color: {p['SURFACE3']}; }}
QComboBox QAbstractItemView {{
    background-color: {p['SURFACE']}; border: 1px solid {p['BORDER']}; border-radius: 8px;
    selection-background-color: {p['SURFACE3']}; selection-color: {p['TEXT']}; padding: 4px; outline: none;
}}
QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 2px 10px; border-radius: 4px; color: {p['TEXT']}; }}

QMenu {{ background-color: {p['SURFACE']}; border: 1px solid {p['BORDER']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 4px; color: {p['TEXT']}; }}
QMenu::item:selected {{ background-color: {p['SURFACE3']}; }}
QMenu::item:disabled {{ color: {p['TEXT3']}; }}
QMenu::separator {{ height: 1px; background: {p['BORDER']}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::indicator {{ width: 16px; height: 16px; margin-left: 8px; }}
QMenu::indicator:checked {{ image: url({tick}); }}
QMenu::indicator:unchecked {{ image: none; }}

/* ---------- girdiler ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{
    background-color: {p['INPUT']}; border: 1px solid {p['BORDER']}; border-radius: 6px; padding: 6px 8px;
    selection-background-color: {p['ACCENT']}; selection-color: {p['ACCENT_TEXT']}; color: {p['TEXT']};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{ border-color: {p['ACCENT']}; }}
QTextEdit, QPlainTextEdit {{ padding: 4px; }}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; color: {p['TEXT']}; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 4px; border: 1px solid {p['BORDER_STRONG']}; background: {p['INPUT']}; }}
QCheckBox::indicator:checked {{ background-color: {p['ACCENT']}; border-color: {p['ACCENT']}; image: url({tick}); }}
QRadioButton::indicator {{ width: 18px; height: 18px; border-radius: 9px; border: 1px solid {p['BORDER_STRONG']}; background: {p['INPUT']}; }}
QRadioButton::indicator:checked {{ background-color: {p['ACCENT']}; border: 4px solid {p['INPUT']}; outline: 1px solid {p['ACCENT']}; }}

QSlider::groove:horizontal {{ height: 4px; background: {p['BORDER_STRONG']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p['ACCENT']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; background: {p['TEXT']}; border: 1px solid {p['SLIDER_BORDER']}; }}
QSlider::groove:vertical {{ width: 4px; background: {p['BORDER_STRONG']}; border-radius: 2px; }}
QSlider::handle:vertical {{ width: 16px; height: 16px; margin: 0 -6px; border-radius: 8px; background: {p['TEXT']}; border: 1px solid {p['SLIDER_BORDER']}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {p['HANDLE']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p['HANDLE_HOVER']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {p['HANDLE']}; border-radius: 5px; min-width: 30px; }}

QListWidget {{ background: transparent; border: none; outline: none; color: {p['TEXT']}; }}
QListWidget::item {{ border-radius: 6px; padding: 4px; }}
QListWidget::item:hover {{ background: {p['HOVER']}; }}
QListWidget::item:selected {{ background: {p['SURFACE3']}; color: {p['TEXT']}; }}

QLabel[dim="true"] {{ color: {p['TEXT3']}; }}
QLabel[head="true"] {{ font-size: 20px; font-weight: 600; }}
QLabel[sub="true"] {{ font-size: 13px; color: {p['TEXT2']}; }}
QLabel[badge="true"] {{ background-color: {p['BADGE_BG']}; border: 1px solid {p['BORDER']}; border-radius: 6px; padding: 3px 8px; }}

QFrame[card="true"] {{ background-color: {p['SURFACE']}; border: 1px solid {p['BORDER']}; border-radius: 10px; }}
QFrame[bar="true"] {{ background-color: {p['SURFACE']}; border: 1px solid {p['BORDER']}; border-radius: 10px; }}
QFrame[hline="true"] {{ background: {p['BORDER']}; max-height: 1px; min-height: 1px; border: none; }}
QFrame[panel="true"] {{ background-color: {p['BG']}; border-left: 1px solid {p['BORDER']}; border-radius: 0; }}
QFrame[recbar="true"] {{ background-color: {p['RECBAR_BG']}; border: 1px solid {p['BORDER_STRONG']}; border-radius: 10px; }}
QFrame#editorHolder {{ background-color: {p['CANVAS_BG']}; border: 1px solid {p['CANVAS_FRAME']}; border-radius: 8px; }}
QFrame#videoStage {{ background-color: {p['CANVAS_BG']}; border: 1px solid {p['CANVAS_FRAME']}; border-radius: 8px; }}
QStatusBar {{ background: {p['SURFACE']}; border-top: 1px solid {p['BORDER']}; }}
QStatusBar::item {{ border: none; }}

QDialog QLabel[head="true"] {{ font-size: 16px; }}
"""


QSS = _palette_qss(DARK)


def system_scheme() -> str:
    """İşletim sisteminin koyu/açık tercihi ('dark' | 'light')."""
    app = QApplication.instance()
    if app is not None:
        try:
            hints = app.styleHints()
            cs = hints.colorScheme()
            if cs == cs.__class__.Dark:
                return "dark"
            if cs == cs.__class__.Light:
                return "light"
        except Exception:  # noqa: BLE001 — eski Qt sürümleri
            pass
    try:
        out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                             capture_output=True, text=True, timeout=2).stdout.lower()
        if "prefer-dark" in out:
            return "dark"
        if "prefer-light" in out or "default" in out:
            return "light"
    except Exception:  # noqa: BLE001
        pass
    return "dark"


def resolve(mode_name: str | None) -> str:
    m = (mode_name or "dark").strip().lower()
    if m not in ("dark", "light", "auto"):
        m = "dark"
    return ("dark" if system_scheme() == "dark" else "light") if m == "auto" else m


def set_theme(resolved: str) -> str:
    """'dark' | 'light' paletini modül düzeyine uygular; etkin tema adını döndürür."""
    global QSS, active
    resolved = "light" if resolved == "light" else "dark"
    p = PALETTES[resolved]
    globals().update(p)
    active = resolved
    QSS = _palette_qss(p)
    return active


def apply_theme(app: QApplication, mode_name: str = "dark") -> str:
    """Temayı çözer, uygular ve uygulamanın stil sayfasını/paletini tazeler."""
    global mode
    mode = (mode_name or "dark").strip().lower()
    res = set_theme(resolve(mode_name))
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(INPUT))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE2))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(SURFACE2))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(ACCENT_TEXT))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT3))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(DISABLED))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(DISABLED))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    return active
