"""Saydam renk seçici katmanı: imlecin yanında anlık kod göstergesi.

`LiveColorOverlay` ekranı KAPLAMAYAN tamamen saydam bir katmandır: masaüstü canlı
görünür, imlecin yanında dolaşan küçük bir "hap" (geri sayım hapı gibi) imlecin
altındaki rengi HEX/RGB/HSL olarak ANLIK gösterir. Tıklama rengi panoya kopyalar,
Esc iptal eder, C biçim değiştirir; imleç gizlenir, yerine ince nişangâh çizilir.

Renk kaynağı iki türlü olabilir:
  * **Tek kare (varsayılan)**: uygulama açılışta bir kez sessiz kare alır (ekran
    donmaz, katman saydamdır), kodlar bu kareden anında örneklenir — devam eden
    CPU yükü yoktur.
  * **Akış (`stream`, isteğe bağlı)**: GNOME Screencast özel pipeline'ı ham RGB
    kareleri FIFO üzerinden akıtır (helpers/live_frames.py) — hareketli içerikte
    doğru renk, ama mutter sahne her değiştiğinde yakaladığı için shell CPU'sunu
    ~+%8 artırır; fps ayarı bunu düşürmez.
"""
from __future__ import annotations

import os
import time

import numpy as np
from PyQt6.QtCore import QPoint, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from . import theme
from .config import HELPERS, SYSTEM_PYTHON

FPS = 10          # akış kare hızı (düşük tutulur: CPU tasarrufu, anlık gösterim için yeterli)
SCALE = 4         # kare çözünürlüğü ekranın 1/4'ü (renk örnekleme için yeterli)


def available() -> bool:
    """Canlı akış için gerekli dosyalar var mı (sistem Python + gi + yardımcı)."""
    return os.path.exists(SYSTEM_PYTHON) and (HELPERS / "live_frames.py").exists()


def helper_cmd(stem: str, w: int, h: int, fps: int = FPS) -> list[str]:
    return [SYSTEM_PYTHON, str(HELPERS / "live_frames.py"), stem, str(w), str(h), str(fps)]


class FrameBuffer:
    """Bayt akışını sabit boyutlu RGB karelere böler; her zaman en yeni kareyi tutar."""

    def __init__(self, w: int, h: int):
        self.size = w * h * 3
        self.w, self.h = w, h
        self._buf = bytearray()
        self.n = 0

    def add(self, data: bytes) -> np.ndarray | None:
        self._buf += data
        latest = None
        while len(self._buf) >= self.size:
            latest = bytes(self._buf[:self.size])
            del self._buf[:self.size]
            self.n += 1
        if latest is not None:
            return np.frombuffer(latest, dtype=np.uint8).reshape(self.h, self.w, 3).copy()
        return None


class LiveColorOverlay(QWidget):
    """Saydam canlı renk seçici katmanı (geri sayım hapı tarzı kod göstergesi)."""

    picked = pyqtSignal(str)
    cancelled = pyqtSignal()
    fmt_changed = pyqtSignal(str)

    PILL_W, PILL_H = 322, 104

    def __init__(self, fw: int, fh: int, fmt: str = "HEX"):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setMouseTracking(True)
        # kare alınınca "hazır" olana dek hiçbir şey çizilmez (alınan kareye kendi
        # nişangâh/hapımız yazılmasın); imleç de o zamana dek normal kalır
        self.armed = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setWindowTitle("Ekran Alıntısı — renk seçici")
        self.frame: np.ndarray | None = None
        self.fw, self.fh = fw, fh
        scr = QGuiApplication.primaryScreen()
        self.scr_geom = scr.geometry() if scr else QRectF(0, 0, 1920, 1080).toRect()
        self.sx = fw / float(self.scr_geom.width())
        self.sy = fh / float(self.scr_geom.height())
        self.setGeometry(self.scr_geom)
        self.fmt = fmt
        self._pos = QPoint(self.scr_geom.center())

    # ------------------------------------------------------------------
    def arm(self, arr: np.ndarray | None = None):
        """Katmanı etkinleştir: kare hazırsa nişangâh + kod hapı çizilir, imleç gizlenir."""
        if arr is not None:
            self.frame = arr
        self.armed = True
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._last_up = 0.0
        self.update()

    def set_frame(self, arr: np.ndarray):
        self.frame = arr
        now = time.monotonic()
        if self.isVisible() and now - getattr(self, "_last_up", 0.0) >= 0.03:
            self._last_up = now
            self.update()

    def _color_at(self, x: int, y: int) -> QColor | None:
        if self.frame is None:
            return None
        ix = max(0, min(self.fw - 1, int(x * self.sx)))
        iy = max(0, min(self.fh - 1, int(y * self.sy)))
        r, g, b = (int(v) for v in self.frame[iy, ix])
        return QColor(r, g, b)

    @staticmethod
    def format_color(col: QColor, fmt: str) -> str:
        if fmt == "RGB":
            return f"rgb({col.red()}, {col.green()}, {col.blue()})"
        if fmt == "HSL":
            import colorsys
            h, l, s = colorsys.rgb_to_hls(col.red() / 255, col.green() / 255, col.blue() / 255)
            return f"hsl({int(round(h * 360))}, {int(round(s * 100))}%, {int(round(l * 100))}%)"
        return col.name().upper()

    # ------------------------------------------------------------------
    def _pick_current(self):
        if not self.armed:
            return
        col = self._color_at(self._pos.x(), self._pos.y())
        if col is not None:
            self.picked.emit(self.format_color(col, self.fmt))
        self.close()

    def mouseMoveEvent(self, ev):
        self._pos = ev.position().toPoint()
        self.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._pick_current()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
            return
        if k == Qt.Key.Key_C:
            self.fmt = {"HEX": "RGB", "RGB": "HSL", "HSL": "HEX"}.get(self.fmt, "HEX")
            self.fmt_changed.emit(self.fmt)
            self.update()
            return
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            dx = -step if k == Qt.Key.Key_Left else step if k == Qt.Key.Key_Right else 0
            dy = -step if k == Qt.Key.Key_Up else step if k == Qt.Key.Key_Down else 0
            self._pos = QPoint(max(0, min(self.width() - 1, self._pos.x() + dx)),
                               max(0, min(self.height() - 1, self._pos.y() + dy)))
            self.update()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._pick_current()

    # ------------------------------------------------------------------
    def paintEvent(self, _ev):
        if not self.armed:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pos = self._pos
        # nişangâh (imleç gizli: konumu buradan gösteriyoruz)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 170), 3.5))
        p.drawEllipse(QRectF(pos.x() - 9.5, pos.y() - 9.5, 19, 19))
        p.setPen(QPen(QColor(255, 255, 255, 235), 1.4))
        p.drawEllipse(QRectF(pos.x() - 9.5, pos.y() - 9.5, 19, 19))

        col = self._color_at(pos.x(), pos.y())
        # hap: geri sayım arayüzü tarzı yarı saydam kod göstergesi
        w, h = self.PILL_W, self.PILL_H
        x, y = pos.x() + 26, pos.y() + 30
        if x + w > self.width() - 8:
            x = pos.x() - w - 26
        if y + h > self.height() - 8:
            y = pos.y() - h - 30
        x, y = max(8, x), max(8, y)
        rect = QRectF(x, y, w, h)
        bg = QColor(theme.SURFACE)
        bg.setAlpha(236)
        p.setPen(QPen(QColor(theme.BORDER_STRONG), 1))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 16, 16)
        if col is None:
            p.setPen(QColor(theme.TEXT2))
            f = QFont()
            f.setPixelSize(13)
            p.setFont(f)
            p.drawText(rect.adjusted(16, 0, -16, 0),
                       Qt.AlignmentFlag.AlignCenter, "Hazırlanıyor…")
            p.end()
            return
        sw = QRectF(x + 14, y + 14, 52, 52)
        p.setBrush(col)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.drawRoundedRect(sw, 10, 10)
        f = QFont()
        f.setPixelSize(20)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x + 78, y + 12, w - 92, 26),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.format_color(col, self.fmt))
        f2 = QFont()
        f2.setPixelSize(12)
        p.setFont(f2)
        p.setPen(QColor(theme.TEXT2))
        p.drawText(QRectF(x + 78, y + 40, w - 92, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{col.red()}, {col.green()}, {col.blue()}")
        f3 = QFont()
        f3.setPixelSize(11)
        p.setFont(f3)
        p.setPen(QColor(theme.TEXT3))
        p.drawText(QRectF(x + 14, y + 72, w - 28, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Tıkla: kopyala · C: biçim (HEX/RGB/HSL) · Ok: 1px · Esc")
        p.end()
