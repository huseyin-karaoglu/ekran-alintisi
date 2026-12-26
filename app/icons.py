"""Fluent tarzı çizgi ikonlar (SVG) ve uygulama simgesi."""
from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QByteArray, QPointF, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from . import theme

# 24x24 viewBox, yalnızca çizgi (stroke) tabanlı ikonlar; {c} renkle değişir.
_BODIES = {
    "new": "M12 5v14M5 12h14",
    "rect": "M4 6h16v12H4z",
    "freeform": "M12 4c4.4 0 8 2.6 8 6s-3.6 6.2-8 6.2-8-2.6-8-6S7.6 4 12 4zM7.2 15.9c-.9 1.8-.2 4 1.9 4.1 1.5.1 2.5-1.2 1.8-2.6",
    "window": "M3 5h18v14H3zM3 9h18",
    "full": "M4 9V4h5M20 15v5h-5M15 4h5v5M9 20H4v-5",
    "video": "M3 6h12v12H3zM15 10l6-3.2v10.4L15 14z",
    "timer": "M12 21a8 8 0 100-16 8 8 0 000 16zM12 9v4l2.5 2M9 2h6",
    "perfect": "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z",
    "eyedropper": "M17.5 3.5a2.1 2.1 0 013 3L17 10l-3-3zM14.5 7.5l-9 9L5 20l3.5-.5 9-9",
    "pen": "M4 20l4.2-.9L19 8.3l-3.3-3.3L5 15.8zM14.5 6.2l3.3 3.3",
    "highlighter": "M4 20h7M8.5 16.5l8.3-11.2 3 2.2-8.3 11.2zM6.5 18.5l2-2",
    "eraser": "M8 20h12M4.5 15.5l7.5-8 4.5 4.2-6.5 6.8H6.3zM8.8 12.2l4.4 4.2",
    "shapes": "M4 4h8v8H4zM15.5 15.5m-4.5 0a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0-9 0",
    "emoji": "M12 21a9 9 0 100-18 9 9 0 000 18zM8.5 14.2c1.8 2.2 5.2 2.2 7 0M9 9.5h.01M15 9.5h.01",
    "crop": "M7 3v14h14M3 7h14v14",
    "text": "M5 6h14M12 6v13M9 19h6",
    "undo": "M9 14L4 9l5-5M4 9h10a6 6 0 010 12H8",
    "redo": "M15 14l5-5-5-5M20 9H10a6 6 0 000 12h6",
    "copy": "M9 9h10v10H9zM5 15V5h10",
    "save": "M5 5h11l3 3v11H5zM8 5v5h8V5M8 19v-6h8v6",
    "saveas": "M4 5h12l3 3v5M8 5v5h7V5M4 19V5M8 19H4M14 20l5.2-5.2 1.9 1.9L16 21.9h-2z",
    "share": "M12 15V4M8 8l4-4 4 4M5 14v5h14v-5",
    "search": "M11 17a6 6 0 100-12 6 6 0 000 12zM20 20l-4.4-4.4M8.5 11h5M11 8.5v5",
    "settings": "M18.6 10.0L21.1 10.2L21.1 13.8L18.6 14.0L18.1 15.2L19.7 17.2L17.2 19.7L15.2 18.1L14.0 18.6L13.8 21.1H10.2L10.0 18.6L8.8 18.1L6.8 19.7L4.3 17.2L5.9 15.2L5.4 14.0L2.9 13.8V10.2L5.4 10.0L5.9 8.8L4.3 6.8L6.8 4.3L8.8 5.9L10.0 5.4L10.2 2.9H13.8L14.0 5.4L15.2 5.9L17.2 4.3L19.7 6.8L18.1 8.8Z M12 14.4a2.4 2.4 0 100-4.8 2.4 2.4 0 000 4.8z",
    "more": "M5.5 12h.01M12 12h.01M18.5 12h.01",
    "close": "M6 6l12 12M18 6L6 18",
    "min": "M6 12h12",
    "max": "M6 6h12v12H6z",
    "play": "M8 5l11 7-11 7z",
    "pause": "M8 5v14M16 5v14",
    "stop": "M7 7h10v10H7z",
    "mic": "M12 4a3 3 0 013 3v4a3 3 0 01-6 0V7a3 3 0 013-3zM6 11a6 6 0 0012 0M12 17v3M9 20h6",
    "micoff": "M12 4a3 3 0 013 3v4a3 3 0 01-6 0V7a3 3 0 013-3zM6 11a6 6 0 0012 0M12 17v3M9 20h6M4 4l16 16",
    "volume": "M4 9h3l4-3v12l-4-3H4zM15.5 9.3a3.8 3.8 0 010 5.4M18 7a7.4 7.4 0 010 10",
    "volume_low": "M4 9h3l4-3v12l-4-3H4zM15.5 9.3a3.8 3.8 0 010 5.4",
    "volume_off": "M4 9h3l4-3v12l-4-3H4zM15 9.5l5.5 5.5M20.5 9.5L15 15",
    "rotate": "M20 12a8 8 0 11-2.4-5.7M20 4v4.2h-4.2",
    "rotate_l": "M4 12a8 8 0 102.4-5.7M4 4v4.2h4.2",
    "zoomin": "M11 17a6 6 0 100-12 6 6 0 000 12zM20 20l-4.4-4.4M8.5 11h5M11 8.5v5",
    "zoomout": "M11 17a6 6 0 100-12 6 6 0 000 12zM20 20l-4.4-4.4M8.5 11h5",
    "external": "M14 4h6v6M20 4l-9 9M10 6H5v13h13v-5",
    "print": "M7 8V4h10v4M7 16H5V9h14v7h-2M7 13h10v7H7z",
    "folder": "M4 7h6l2 2h8v10H4z",
    "table": "M4 6h16v12H4zM4 10h16M4 14h16M10 6v12",
    "redact": "M4 7h16v4H4zM8 15h12M8 19h7",
    "select": "M6 4l12 7-5 1.2 3 6-1.9.9-3-6L8 15z",
    "check": "M5 12.5l4.5 4.5L19 7.5",
    "scan": "M4 8V5h3M20 8V5h-3M4 16v3h3M20 16v3h-3M8 9h8M8 12h8M8 15h5",
    "gif": "M3 6h18v12H3zM7.5 6v12M16.5 6v12M3 10h4.5M3 14h4.5M16.5 10H21M16.5 14H21",
    "trim": "M6 4v16M18 4v16M6 8h4M14 8h4M6 16h4M14 16h4",
    "profile": "M12 12a4 4 0 100-8 4 4 0 000 8zM4.5 20a7.5 7.5 0 0115 0",
    "theme": "M12 21a9 9 0 100-18 9 9 0 000 18zM12 3v18",
    "repeat": "M17 2l4 4-4 4M3 11V9a3 3 0 013-3h15M7 22l-4-4 4-4M21 13v2a3 3 0 01-3 3H3",
    "lens": "M4 8V5h4M20 8V5h-4M4 16v3h4M20 16v3h-4M11 16a5 5 0 100-10 5 5 0 000 10zM17 19l-2.6-2.6",
    "click": "M9 4v5h5M4 9l5 0M6.5 6.5L15 15l-4 .9 2 4.4-1.5.7-2-4.4L6.5 19z",
    "mp4": "M4 6h16v12H4zM9 10l4 2-4 2zM15.5 10.5v3M18 10.5v3",
    "gif2": "M4 6h16v12H4zM8 10.5h2.2v3H8zM13 10.5v3M15.5 10.5h2.5M15.5 12h2",
    "sliders": "M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1M15 5v4M9 10v4M17 15v4",
}

_SVG_TMPL = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
    'stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round">{b}</svg>'
)

_APP_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
<defs>
<linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="#2b88ff"/><stop offset="1" stop-color="#60cdff"/>
</linearGradient>
</defs>
<rect x="8" y="8" width="240" height="240" rx="52" fill="url(#g)"/>
<rect x="52" y="62" width="152" height="132" rx="14" fill="#ffffff" fill-opacity="0.16" stroke="#ffffff" stroke-width="10"/>
<path d="M100 118 h56 M128 90 v56" stroke="#ffffff" stroke-width="10" stroke-linecap="round"/>
<path d="M176 176 l44 44" stroke="#ffffff" stroke-width="14" stroke-linecap="round"/>
<circle cx="164" cy="166" r="26" fill="none" stroke="#ffffff" stroke-width="12"/>
<path d="M60 62v-18h18M196 62v-18h-18M60 194v18h18" stroke="#ffffff" stroke-width="0" fill="none"/>
</svg>"""


@lru_cache(maxsize=512)
def pixmap(name: str, color: str | None = None, size: int = 22, width: float = 1.9,
           dpr: float = 2.0) -> QPixmap:
    body = _BODIES.get(name, _BODIES["more"])
    svg = _SVG_TMPL.format(c=color or theme.ICON, w=width, b=f'<path d="{body}"/>')
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(p, QRectF(0, 0, size * dpr, size * dpr))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str | None = None, size: int = 22, width: float = 1.9) -> QIcon:
    """color=None → etkin temanın ikon rengi (theme.ICON)."""
    ic = QIcon()
    ic.addPixmap(pixmap(name, color or theme.ICON, size, width))
    return ic


def countdown_pixmap(n: int, size: int = 64) -> QPixmap:
    """Tepsi simgesi + kalan saniye rozeti (geri sayım)."""
    pm = app_pixmap(size).copy()
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        d = max(14, int(size * 0.56))
        x, y = size - d, size - d
        p.setPen(QPen(QColor("#202020"), max(2, size // 20)))
        p.setBrush(QColor("#e81123"))
        p.drawEllipse(x, y, d, d)
        f = p.font()
        f.setPixelSize(max(9, int(d * 0.7)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRect(x, y, d, d), Qt.AlignmentFlag.AlignCenter, str(n))
    finally:
        p.end()
    return pm


def countdown_icon(n: int) -> QIcon:
    ic = QIcon()
    for s in (16, 22, 24, 32, 48, 64):
        ic.addPixmap(countdown_pixmap(max(1, int(n)), s))
    return ic


def recording_pixmap(state: str, size: int = 48) -> QPixmap:
    """Tepsi simgesi: koyu yuvarlak zemin üzerinde yüksek kontrastlı kayıt/duraklat işareti.

    recording → parlak kırmızı dolu daire (beyaz halka), paused → amber iki kalın çubuk,
    starting → amber halka. 16–24 px'te bile açık/koyu panelde net ayrılır.
    """
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        m = max(0.5, size * 0.04)
        p.setPen(QPen(QColor(255, 255, 255, 230), max(1.0, size / 18)))
        p.setBrush(QColor("#121212"))
        p.drawRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), size * 0.24, size * 0.24)
        red = QColor("#ff2d2d")
        amber = QColor("#ffc02e")
        if state == "paused":
            bw = max(2.0, size * 0.15)
            bh = size * 0.44
            y = (size - bh) / 2.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(amber)
            p.drawRoundedRect(QRectF(size * 0.30, y, bw, bh), bw * 0.35, bw * 0.35)
            p.drawRoundedRect(QRectF(size * 0.55, y, bw, bh), bw * 0.35, bw * 0.35)
        elif state == "starting":
            r = size * 0.26
            c = size / 2.0
            p.setPen(QPen(amber, max(2.0, size * 0.11)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(c, c), r, r)
        else:                                   # recording
            r = size * 0.26
            c = size / 2.0
            p.setPen(QPen(QColor("#ffffff"), max(1.5, size * 0.07)))
            p.setBrush(red)
            p.drawEllipse(QPointF(c, c), r, r)
    finally:
        p.end()
    return pm


def recording_icon(state: str) -> QIcon:
    ic = QIcon()
    for s in (16, 22, 24, 32, 48, 64):
        ic.addPixmap(recording_pixmap(state, s))
    return ic


def render_app_icon(png_path: str, sizes=(256, 128, 64, 48, 32, 16)):
    renderer = QSvgRenderer(QByteArray(_APP_SVG.encode("utf-8")))
    for s in sizes:
        img = QImage(s, s, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(p, QRectF(0, 0, s, s))
        p.end()
        if s == sizes[0]:
            img.save(png_path)
    return png_path


def app_icon() -> QIcon:
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(app_pixmap(s))
    return ic


@lru_cache(maxsize=32)
def app_pixmap(size: int) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(_APP_SVG.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return pm
