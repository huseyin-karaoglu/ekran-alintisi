"""Ekran yakalama: portal görüntüsü, seçim katmanı, hızlı işaretleme, renk seçici, geri sayım."""
from __future__ import annotations

import colorsys
import copy
import os
import subprocess
import tempfile
import time

import numpy as np
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QCursor, QFont, QGuiApplication, QImage, QPainter,
                         QPainterPath, QPen, QPolygonF)
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel,
                             QToolButton, QWidget)

from . import icons, shortcuts, theme
from .annotate import Doc, paint_item
from .config import CACHE_DIR, HELPERS, SYSTEM_PYTHON
from .detect import WindowDetector, content_bbox
from .widgets import ColorSizeMenu, ShapeEmojiMenu, tool_button, vline


class CaptureError(RuntimeError):
    pass


def log_event(msg: str):
    """Uygulama olay günlüğü (~/.cache/ekran-alintisi/app.log) — sorun ayıklamak için."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(CACHE_DIR / "app.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


# --------------------------------------------------------------------------- #
#  Görüntü <-> numpy                                                           #
# --------------------------------------------------------------------------- #
SILENT_CAPTURE = True        # True: Screencast ile sessiz/efektsiz yakalama; False: portal


def _grab_helper(script: str, ext: str, timeout: float, extra: list[str] | None = None) -> QImage:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="shot-", suffix=ext, dir=str(CACHE_DIR))
    os.close(fd)
    try:
        cmd = [SYSTEM_PYTHON, str(HELPERS / script), tmp] + (extra or [])
        if script.startswith("portal"):
            cmd += ["--timeout", str(timeout)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, timeout=timeout + 10)
        if proc.returncode != 0:
            raise CaptureError((proc.stderr or "ekran görüntüsü alınamadı").strip())
        img = QImage(tmp)
        if img.isNull():
            raise CaptureError("geçersiz görüntü döndürüldü")
        return img
    except subprocess.TimeoutExpired as exc:
        raise CaptureError("ekran görüntüsü zaman aşımı") from exc
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def grab_silent(timeout: float = 12.0) -> QImage:
    """Deklanşör sesi/parlaması olmadan yakalama (GNOME Shell Screencast + ffmpeg kare)."""
    return _grab_helper("still_shot.py", ".png", timeout)


def grab_portal(timeout: float = 20.0) -> QImage:
    """xdg-desktop-portal üzerinden tam ekran görüntüsü (GNOME'da ses+parlama yapar)."""
    return _grab_helper("portal_shot.py", ".png", timeout)


def grab_screen(timeout: float = 20.0) -> QImage:
    """Tam ekran görüntüsü: sessiz yol (varsayılan) → başarısızsa portal yedeği."""
    if SILENT_CAPTURE:
        try:
            return grab_silent(timeout=min(timeout, 12.0))
        except CaptureError as exc:
            log_event(f"grab.silent_failed {exc}")
    return grab_portal(timeout)


def qimage_to_rgb(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    buf = img.constBits()
    buf.setsize(bpl * h)
    arr = np.frombuffer(bytes(buf), dtype=np.uint8).reshape(h, bpl)[:, : w * 3]
    return arr.reshape(h, w, 3).copy()


# --------------------------------------------------------------------------- #
#  Geri sayım katmanı                                                         #
# --------------------------------------------------------------------------- #
class CountdownOverlay(QWidget):
    """Gecikmeli yakalama sayacı: ekranı KAPLAMAYAN, saydam, girişi engellemeyen küçük bildirim.

    - Tam ekran karartma yoktur; pencere yaklaşık 236×64 px, yarı saydam bir "hap"tır.
    - WindowTransparentForInput + WindowDoesNotAcceptFocus: kullanıcı geri sayım sırasında
      menü açabilir, tıklayabilir; pencere odağı çalmez.
    - Yakalama, sayaç gizlendikten ~0.26 sn SONRA yapılır (bkz. main._countdown_then), böylece
      ekran görüntüsüne sayaç girmez.
    - tick(n) sinyali kalan saniyeyi yayar (tepsi simgesi rozeti/tooltip için).
    """

    done = pyqtSignal()
    tick = pyqtSignal(int)

    PILL_W, PILL_H = 236, 64

    def __init__(self, seconds: int, text: str = "Ekran alıntısı için hazırlanıyor…"):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                 | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Ekran Alıntısı — geri sayım")
        self.seconds = max(1, int(seconds))
        self.left = float(self.seconds)
        self.text = text
        self._last_n = None
        self.setFixedSize(self.PILL_W, self.PILL_H)
        scr = QGuiApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else QRect(0, 0, 1920, 1080)
        self.move(geo.center().x() - self.PILL_W // 2, geo.top() + 20)
        self.t0 = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------
    def start(self):
        self.t0 = time.monotonic()
        self._tick()
        self.timer.start()

    def remaining(self) -> int:
        return max(0, int(self.seconds - (time.monotonic() - self.t0)) + 1)

    def _tick(self):
        el = time.monotonic() - self.t0
        self.left = max(0.0, self.seconds - el)
        n = max(1, min(self.seconds, int(self.left) + 1)) if self.left > 0 else 0
        if n != self._last_n and n > 0:
            self._last_n = n
            self.tick.emit(n)
        if el >= self.seconds:
            self.timer.stop()
            self.done.emit()
            self.hide()
            return
        self.update()

    # ------------------------------------------------------------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        bg = QColor(theme.SURFACE)
        bg.setAlpha(232)
        bd = QColor(theme.BORDER_STRONG)
        bd.setAlpha(200)
        p.setPen(QPen(bd, 1))
        p.setBrush(bg)
        p.drawRoundedRect(r, 18, 18)

        # dairesel ilerleme + kalan saniye
        d = 46.0
        cx, cy = 14.0 + d / 2, self.height() / 2.0
        ring = QRectF(cx - d / 2, cy - d / 2, d, d)
        p.setPen(QPen(QColor(theme.BORDER), 4.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(ring)
        frac = self.left / float(self.seconds)
        p.setPen(QPen(QColor(theme.ACCENT), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(ring, 90 * 16, int(-360 * 16 * frac))
        f = QFont()
        f.setPixelSize(20)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(ring, Qt.AlignmentFlag.AlignCenter, str(max(1, self._last_n or 1)))

        # metin
        f2 = QFont()
        f2.setPixelSize(13)
        f2.setBold(True)
        p.setFont(f2)
        p.setPen(QColor(theme.TEXT))
        tx = cx + d / 2 + 12
        p.drawText(QRectF(tx, 12, self.width() - tx - 12, 20),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Ekran alıntısı")
        f3 = QFont()
        f3.setPixelSize(11)
        p.setFont(f3)
        p.setPen(QColor(theme.TEXT2))
        p.drawText(QRectF(tx, 32, self.width() - tx - 12, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)
        p.end()


# --------------------------------------------------------------------------- #
#  Mercek (büyüteç) çizimi                                                     #
# --------------------------------------------------------------------------- #
def _draw_lens(p: QPainter, img: QImage, arr: np.ndarray | None, sx: float, sy: float,
               cx: float, cy: float, widget_rect: QRect, *, zoom: int = 8, radius: int = 60,
               caption: str = ""):
    R = radius
    lx = cx + R + 28
    ly = cy + R + 28
    if lx + R + 8 > widget_rect.width():
        lx = cx - R - 28
    if ly + R + 34 > widget_rect.height():
        ly = cy - R - 34
    lx = max(R + 4, min(widget_rect.width() - R - 4, lx))
    ly = max(R + 4, min(widget_rect.height() - R - 34, ly))

    p.save()
    circle = QPainterPath()
    circle.addEllipse(QPointF(lx, ly), R, R)
    p.setClipPath(circle)
    p.fillRect(QRectF(lx - R, ly - R, 2 * R, 2 * R), QColor("#111111"))
    # kaynak pencere: 2R/zoom kaynak pikseli
    half_w = R * sx / zoom
    half_h = R * sy / zoom
    ix, iy = cx * sx, cy * sy
    src = QRectF(ix - half_w, iy - half_h, half_w * 2, half_h * 2)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    p.drawImage(QRectF(lx - R, ly - R, 2 * R, 2 * R), img, src)
    # piksel ızgarası
    step = zoom / max(sx, 0.01)
    if step >= 5:
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        k = -int(R / step)
        while k * step < R:
            off = k * step + (step / 2 if sx < 1 else 0)
            p.drawLine(QPointF(lx + off, ly - R), QPointF(lx + off, ly + R))
            k += 1
        k = -int(R / step)
        while k * step < R:
            off = k * step
            p.drawLine(QPointF(lx - R, ly + off), QPointF(lx + R, ly + off))
            k += 1
    p.restore()
    # merkez piksel vurgusu
    cell = step if step >= 5 else zoom
    p.setPen(QPen(QColor(theme.ACCENT), 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(lx - cell / 2, ly - cell / 2, cell, cell))
    p.setPen(QPen(QColor("#ffffff"), 2))
    p.drawEllipse(QPointF(lx, ly), R, R)
    p.setPen(QPen(QColor(0, 0, 0, 120), 1))
    p.drawEllipse(QPointF(lx, ly), R + 1.5, R + 1.5)
    if caption:
        f = QFont()
        f.setPixelSize(12)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(caption) + 16
        box = QRectF(lx - tw / 2, ly + R + 6, tw, fm.height() + 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(32, 32, 32, 230))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor("#ffffff"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, caption)


def _badge(p: QPainter, x: float, y: float, text: str, widget_rect: QRect):
    f = QFont()
    f.setPixelSize(12)
    p.setFont(f)
    fm = p.fontMetrics()
    w, h = fm.horizontalAdvance(text) + 16, fm.height() + 8
    bx = max(4, min(widget_rect.width() - w - 4, x))
    by = y - h - 8
    if by < 4:
        by = y + 12
    box = QRectF(bx, by, w, h)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(32, 32, 32, 235))
    p.drawRoundedRect(box, 6, 6)
    p.setPen(QColor("#ffffff"))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


# --------------------------------------------------------------------------- #
#  Seçim katmanı araç çubuğu                                                   #
# --------------------------------------------------------------------------- #
class OverlayToolbar(QFrame):
    modeChanged = pyqtSignal(str)
    quickToggled = pyqtSignal(bool)
    toolChanged = pyqtSignal(str)
    captureRequested = pyqtSignal()
    saveRequested = pyqtSignal()
    copyRequested = pyqtSignal()
    undoRequested = pyqtSignal()
    redoRequested = pyqtSignal()

    def __init__(self, mode: str, quick: bool, parent=None, settings=None):
        super().__init__(parent)
        self.settings = settings
        self.setProperty("bar", True)
        self.setStyleSheet(f"QFrame[bar='true'] {{ background-color: {theme.SURFACE}; "
                           f"border: 1px solid {theme.BORDER_STRONG}; border-radius: 10px; }}")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(4)
        self.top = QHBoxLayout()
        self.top.setSpacing(2)
        outer.addLayout(self.top)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_btns: dict[str, QToolButton] = {}
        for m, ic in (("rect", "rect"), ("freeform", "freeform"), ("window", "window"), ("full", "full")):
            b = tool_button(ic, {
                "rect": "Dikdörtgen", "freeform": "Serbest biçimli",
                "window": "Pencere", "full": "Tam ekran"}[m], checkable=True)
            b.clicked.connect(lambda _=False, mm=m: self.modeChanged.emit(mm))
            self.mode_group.addButton(b)
            self.mode_btns[m] = b
            self.top.addWidget(b)
        if mode in self.mode_btns:
            self.mode_btns[mode].setChecked(True)

        self.top.addWidget(vline())
        self.quick_btn = tool_button("highlighter", "Hızlı işaretle", checkable=True, text=" Hızlı işaretle",
                                     shortcut=self._sc("o_quick"))
        self.quick_btn.setChecked(quick)
        self.quick_btn.clicked.connect(lambda c: self.quickToggled.emit(c))
        self.top.addWidget(self.quick_btn)
        self.top.addWidget(vline())
        hint = QLabel("Seçmek için sürükleyin · Esc iptal")
        hint.setStyleSheet(f"color:{theme.TEXT3}; padding: 0 8px;")
        self.top.addWidget(hint)

        # --- hızlı işaretleme satırı ---
        self.quick_row_widget = QWidget(self)
        self.qrow = QHBoxLayout(self.quick_row_widget)
        self.qrow.setContentsMargins(0, 4, 0, 0)
        self.qrow.setSpacing(2)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_btns: dict[str, QToolButton] = {}
        for t, ic, tip in (("pen", "pen", "Kalem"), ("highlighter", "highlighter", "Vurgulayıcı"),
                           ("shapes", "shapes", "Şekiller ve emoji"), ("eraser", "eraser", "Silgi"),
                           ("select", "select", "Seç / taşı")):
            b = tool_button(ic, tip, checkable=True)
            b.clicked.connect(lambda _=False, tt=t: self.toolChanged.emit(tt))
            self.tool_group.addButton(b)
            self.tool_btns[t] = b
            self.qrow.addWidget(b)
        self.tool_btns["pen"].setChecked(True)
        self.qrow.addWidget(vline())
        self.undo_btn = tool_button("undo", "Geri al", shortcut=self._sc("o_undo"))
        self.redo_btn = tool_button("redo", "Yinele", shortcut=self._sc("o_redo"))
        self.undo_btn.clicked.connect(self.undoRequested)
        self.redo_btn.clicked.connect(self.redoRequested)
        self.qrow.addWidget(self.undo_btn)
        self.qrow.addWidget(self.redo_btn)
        self.qrow.addWidget(vline())
        self.cap_btn = tool_button("check", "Yakala", text=" Yakala", shortcut=self._sc("o_capture"))
        self.save_btn = tool_button("save", "Kaydet", text=" Kaydet", shortcut=self._sc("o_save"))
        self.copy_btn = tool_button("copy", "Kopyala", text=" Kopyala", shortcut=self._sc("o_copy"))
        self.cap_btn.clicked.connect(self.captureRequested)
        self.save_btn.clicked.connect(self.saveRequested)
        self.copy_btn.clicked.connect(self.copyRequested)
        for b in (self.cap_btn, self.save_btn, self.copy_btn):
            self.qrow.addWidget(b)
        self._add_bottom(self.quick_row_widget)

        self._quick = quick
        self._quick_active = False
        self.quick_row_widget.setVisible(False)
        self.adjustSize()

    def _sc(self, sid: str) -> str:
        """Kısayol ipucu metni (ayardaki güncel tuş dizisi; kapalıysa boş)."""
        return shortcuts.seq(self.settings, sid) or ""

    def _add_bottom(self, w):
        lay = self.layout()
        if hasattr(lay, "addWidget"):
            lay.addWidget(w)
        else:
            outer = lay
            outer.addWidget(w)

    def enable_quick_tools(self):
        """Seçim tamamlanınca çağrılır: mod satırı gizlenir, araç satırı görünür."""
        self._quick_active = True
        for b in self.mode_btns.values():
            b.setVisible(False)
        self.quick_btn.setVisible(False)
        for i in range(self.top.count()):
            it = self.top.itemAt(i)
            if it.widget():
                it.widget().setVisible(False)
        self.quick_row_widget.setVisible(True)
        self.adjustSize()

    def set_mode(self, mode: str):
        if mode in self.mode_btns:
            self.mode_btns[mode].setChecked(True)


# --------------------------------------------------------------------------- #
#  Seçim katmanı                                                               #
# --------------------------------------------------------------------------- #
class CaptureOverlay(QWidget):
    """Ekranı dondurup seçim yaptıran tam ekran katman (Win+Shift+S karşılığı)."""

    finished = pyqtSignal(dict)
    cancelled = pyqtSignal()

    def __init__(self, image: QImage, mode: str, settings, *, perfect: bool = False,
                 quick: bool = False, toolbar: bool = True, live: bool = False, grabber=None,
                 x11_windows: list | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.live = bool(live)
        self._grabber = grabber or grab_screen
        self._x11 = x11_windows
        self.snapshot_ok = (not self.live) or (image is not None and image.width() > 16)
        if self.live and not self.snapshot_ok:
            image = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(Qt.GlobalColor.transparent)
        if self.live:
            # saydam katman: masaüstü canlı görünür; yalnız seçim çerçevesi ve araç çubuğu çizilir
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.img = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.arr = None
        self.settings = settings
        self.mode = mode if mode in ("rect", "freeform", "window", "full") else "rect"
        self.perfect = perfect
        self.quick = quick
        scr = QGuiApplication.primaryScreen()
        self.scr_geom = scr.geometry()
        self.sx = self.img.width() / float(self.scr_geom.width())
        self.sy = self.img.height() / float(self.scr_geom.height())
        self.setGeometry(self.scr_geom)
        self._pressed = False
        self._moved = False
        self._armed = False
        self._win_level = 0

        self._drag = None
        self._start = None
        self._cur = None
        self._poly: list[tuple[float, float]] = []
        self._hover_rect: tuple[int, int, int, int] | None = None
        self._detector: WindowDetector | None = None
        self._last_detect = 0.0
        self._mouse_img = (0, 0)

        # hızlı işaretleme durumu
        self._quick_active = False
        self._crop_rect: QRect | None = None
        self._crop_img: QImage | None = None
        self._mask_poly: QPolygonF | None = None
        self._doc: Doc | None = None
        self._sel_path: QPainterPath | None = None
        self._qtool = "pen"
        self._qstroke: dict | None = None
        self._qshape_drag: tuple | None = None
        self._qshape = "rect"
        self._qshape_fill = False
        self._qemoji: str | None = None
        self._moving: tuple[int, float, float] | None = None
        self.pen_color = settings.get("pen_color", "#e81123")
        self.pen_size = int(settings.get("pen_size", 4))
        self.hl_color = settings.get("hl_color", "#fff100")
        self.hl_size = int(settings.get("hl_size", 18))
        self.emoji_size = int(settings.get("emoji_size", 44))

        self.toolbar: OverlayToolbar | None = None
        if toolbar:
            self.toolbar = OverlayToolbar(self.mode, quick, self, settings=settings)
            self.toolbar.modeChanged.connect(self._on_mode)
            self.toolbar.quickToggled.connect(self._on_quick_toggle)
            self.toolbar.toolChanged.connect(self._on_tool)
            self.toolbar.captureRequested.connect(self._quick_capture)
            self.toolbar.saveRequested.connect(lambda: self._quick_finish("save"))
            self.toolbar.copyRequested.connect(lambda: self._quick_finish("copy"))
            self.toolbar.undoRequested.connect(self._undo)
            self.toolbar.redoRequested.connect(self._redo)
            self.toolbar.show()
            self.toolbar.raise_()

    # -- pencere olayları ---------------------------------------------------
    def closeEvent(self, ev):
        log_event(f"overlay.close aktif={self.isActiveWindow()}")
        super().closeEvent(ev)

    def changeEvent(self, ev):
        from PyQt6.QtCore import QEvent
        if ev.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            log_event("overlay.deactivate")
        super().changeEvent(ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place_toolbar()

    def _place_toolbar(self):
        if not self.toolbar:
            return
        self.toolbar.adjustSize()
        w = self.toolbar.width()
        self.toolbar.move(max(0, (self.width() - w) // 2), 22)
        self.toolbar.show()
        self.toolbar.raise_()

    def _on_mode(self, m: str):
        self.mode = m
        self._win_level = 0
        self._hover_rect = None
        if m == "window":
            self._ensure_snapshot()
        if m == "full" and not self._quick_active:
            self._finish_full()

    def _on_quick_toggle(self, on: bool):
        self.quick = on

    def _on_tool(self, t: str):
        self._qtool = t

    # -- koordinat dönüşümleri ---------------------------------------------
    def _to_img(self, pos: QPointF) -> tuple[float, float]:
        return (pos.x() * self.sx, pos.y() * self.sy)

    def _to_widget(self, x: float, y: float) -> QPointF:
        return QPointF(x / self.sx, y / self.sy)

    def _rect_to_widget(self, r) -> QRectF:
        x, y, w, h = r
        return QRectF(x / self.sx, y / self.sy, w / self.sx, h / self.sy)

    def _arr(self) -> np.ndarray:
        if self.arr is None:
            self.arr = qimage_to_rgb(self.img)
        return self.arr

    # -- boyama ---------------------------------------------------------------
    def _sel_widget_path(self) -> QPainterPath | None:
        if self._quick_active:
            return self._sel_path
        if self.mode == "window" and self._hover_rect:
            path = QPainterPath()
            path.addRect(self._rect_to_widget(self._hover_rect))
            return path
        if self._drag == "rect" and self._start and self._cur:
            path = QPainterPath()
            path.addRect(QRectF(self._start, self._cur).normalized())
            return path
        if self._drag == "freeform" and len(self._poly) >= 2:
            path = QPainterPath()
            poly = QPolygonF([self._to_widget(x, y) for x, y in self._poly])
            path.addPolygon(poly)
            path.closeSubpath()
            return path
        return None

    def _paints_snapshot(self) -> bool:
        """canlı katmanda yalnız pencere modu (algılama için) anlık görüntüyü boyar."""
        return (not self.live) or self.snapshot_ok

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        has_img = self._paints_snapshot()
        if has_img:
            p.drawImage(self.rect(), self.img)
        # karartma yok: ekran olduğu gibi (canlı katmanda tamamen saydam) görünür
        sel = self._sel_widget_path()
        if self._quick_active and self._doc is not None and self._crop_rect is not None:
            p.save()
            p.translate(self._crop_rect.x() / self.sx, self._crop_rect.y() / self.sy)
            p.scale(1.0 / self.sx, 1.0 / self.sy)
            self._doc.render_items(p)
            if self._qstroke:
                paint_item(p, self._qstroke)
            if self._qshape_drag:
                paint_item(p, self._qshape_item())
            p.restore()
        if sel is not None:
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(sel)
            # köşe tutamaçları (seçim sınırı belirgin olsun)
            r = sel.boundingRect()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            for pt in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                p.drawEllipse(pt, 4, 4)

        # --- broşür / ipuçları ---
        if not self._quick_active:
            if self.mode in ("rect", "freeform"):
                txt = f"Dikdörtgen  ·  {int(self.sx)}x{int(self.sy)}" if self.mode == "rect" else "Serbest biçimli"
                if self._drag == "rect" and self._start and self._cur:
                    w = abs(self._cur.x() - self._start.x()) * self.sx
                    h = abs(self._cur.y() - self._start.y()) * self.sy
                    _badge(p, min(self._start.x(), self._cur.x()) , min(self._start.y(), self._cur.y()) - 2,
                           f"{int(w)} × {int(h)}", self.rect())
            if self.mode == "window" and self._hover_rect:
                _badge(p, self._hover_rect[0] / self.sx, self._hover_rect[1] / self.sy,
                       f"Pencere  {self._hover_rect[2]} × {self._hover_rect[3]}", self.rect())
            # büyüteç / artı işaretçi
            cur = self.mapFromGlobal(QCursor.pos())
            if self.rect().contains(cur):
                if has_img:
                    ix, iy = self._to_img(QPointF(cur))
                    iy_ = int(min(self.img.height() - 1, max(0, iy)))
                    ix_ = int(min(self.img.width() - 1, max(0, ix)))
                    cap = f"{ix_}, {iy_}"
                    if self._drag == "rect" and self._start and self._cur:
                        w = abs(self._cur.x() - self._start.x()) * self.sx
                        h = abs(self._cur.y() - self._start.y()) * self.sy
                        cap = f"{int(w)} × {int(h)}"
                    _draw_lens(p, self.img, None, self.sx, self.sy, cur.x(), cur.y(), self.rect(), caption=cap)
                p.setPen(QPen(QColor(255, 255, 255, 150), 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(0, cur.y()), QPointF(self.width(), cur.y()))
                p.drawLine(QPointF(cur.x(), 0), QPointF(cur.x(), self.height()))
        p.end()

    # -- fare / klavye ----------------------------------------------------------
    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.RightButton:
            if self._quick_active:
                self._quick_active = False
                self._doc = None
                self._sel_path = None
                if self.toolbar:
                    self.toolbar.quick_row_widget.setVisible(False)
                    for b in self.toolbar.mode_btns.values():
                        b.setVisible(True)
                    self.toolbar.quick_btn.setVisible(True)
                    for i in range(self.toolbar.top.count()):
                        it = self.toolbar.top.itemAt(i)
                        if it.widget():
                            it.widget().setVisible(True)
                    self.toolbar.adjustSize()
                    self._place_toolbar()
                self._drag = None
                self._poly.clear()
                self.update()
            elif self._armed or self._drag == "rect":
                self._disarm()          # önce seçimi bırak, sonra Esc ile katmanı kapat
            else:
                self.cancel()
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if self._quick_active:
            self._quick_press(ev.position())
            return
        pos = ev.position()
        if self.mode == "window":
            if self._hover_rect:
                self._finish_window(self._hover_rect)
                return
            self._begin_rect(pos)       # pencere bulunamadı: tıklama-tıklama elle seçim
            return
        if self.mode == "full":
            self._finish_full()
            return
        if self.mode == "rect":
            if self._armed:
                # 2. tıklama: seçimi bitir (basılı tutmaya gerek yok)
                self._cur = pos
                r = QRectF(self._start, self._cur).normalized()
                self._disarm()
                self._finish_rect_widget(r)
                return
            self._begin_rect(pos)
            return
        # serbest form: sürükleyerek çiz
        self._drag = "freeform"
        self._poly = [self._to_img(pos)]
        self.update()

    def _begin_rect(self, pos):
        self._drag = "rect"
        self._start = pos
        self._cur = pos
        self._pressed = True
        self._moved = False
        self._armed = False
        self.update()

    def _disarm(self):
        self._drag = None
        self._armed = False
        self._pressed = False
        self._moved = False
        self._start = None
        self._cur = None
        self.update()

    def mouseMoveEvent(self, ev):
        if self._quick_active:
            self._quick_move(ev.position())
            return
        pos = ev.position()
        if self.mode == "window":
            now = time.monotonic()
            if now - self._last_detect > 0.04 or self._hover_rect is None:
                self._last_detect = now
                self._ensure_snapshot()
                if self._detector is None and self.snapshot_ok:
                    self._detector = WindowDetector(self._arr(), x11=self._x11)
                if self._detector is not None:
                    ix, iy = self._to_img(pos)
                    self._hover_rect = self._detector.detect(int(ix), int(iy), self._win_level)
                    if self._hover_rect is None and self._win_level:
                        self._win_level = 0
                        self._hover_rect = self._detector.detect(int(ix), int(iy), 0)
            self.update()
            return
        if self._drag == "rect":
            if self._pressed:
                if abs(pos.x() - self._start.x()) + abs(pos.y() - self._start.y()) > 8:
                    self._moved = True
                self._cur = pos
            elif self._armed:
                self._cur = pos
        elif self._drag == "freeform":
            x, y = self._to_img(pos)
            last = self._poly[-1]
            if (x - last[0]) ** 2 + (y - last[1]) ** 2 >= 4:
                self._poly.append((x, y))
        self.update()

    def mouseReleaseEvent(self, ev):
        if self._quick_active:
            self._quick_release(ev.position())
            return
        if ev.button() != Qt.MouseButton.LeftButton or not self._drag:
            return
        if self._drag == "rect" and self._pressed:
            self._pressed = False
            self._cur = ev.position()
            if self._moved:
                r = QRectF(self._start, self._cur).normalized()
                self._drag = None
                self._armed = False
                self._moved = False
                self._finish_rect_widget(r)
            else:
                # basit tıklama: başlangıç noktası sabitlendi; imleç takip eder, 2. tıklama bitirir
                self._armed = True
                self._drag = "rect"
                self.update()
        elif self._drag == "freeform":
            self._drag = None
            self._finish_freeform()

    def wheelEvent(self, ev):
        if self.mode == "window" and self._detector is not None:
            step = 1 if ev.angleDelta().y() < 0 else -1
            n = len(self._detector.candidates(*[int(v) for v in self._to_img(QPointF(self.mapFromGlobal(QCursor.pos())))]))
            if n > 0:
                self._win_level = (self._win_level + step) % n
                self._last_detect = 0.0
                self.update()
                return
        super().wheelEvent(ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        mods = ev.modifiers()
        st = getattr(self, "settings", None)
        if k == Qt.Key.Key_Escape:
            self.cancel()
            return
        if (self.toolbar and not self._quick_active
                and shortcuts.matches(ev, shortcuts.seq(st, "o_quick"))):
            self.toolbar.quick_btn.toggle()
            return
        if self._quick_active:
            if shortcuts.matches(ev, shortcuts.seq(st, "o_capture")):
                self._quick_capture()
            elif shortcuts.matches(ev, shortcuts.seq(st, "o_copy")):
                self._quick_finish("copy")
            elif shortcuts.matches(ev, shortcuts.seq(st, "o_save")):
                self._quick_finish("save")
            elif shortcuts.matches(ev, shortcuts.seq(st, "o_undo")):
                self._undo()
            elif shortcuts.matches(ev, shortcuts.seq(st, "o_redo")):
                self._redo()
            if mods & Qt.KeyboardModifier.ControlModifier:
                return
        if self.toolbar and not self._quick_active and shortcuts.matches(ev, shortcuts.seq(st, "o_mode")):
            order = ["rect", "freeform", "window"]
            nxt = order[(order.index(self.mode) + 1) % len(order)] if self.mode in order else "rect"
            self.toolbar.set_mode(nxt)
            self._on_mode(nxt)
            return
        if self.mode == "window" and k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and self._detector is not None:
            cur = QPointF(self.mapFromGlobal(QCursor.pos()))
            ix, iy = self._to_img(cur)
            n = len(self._detector.candidates(int(ix), int(iy)))
            if n:
                step = -1 if (k == Qt.Key.Key_Backtab or (mods & Qt.KeyboardModifier.ShiftModifier)) else 1
                self._win_level = (self._win_level + step) % n
                self._hover_rect = self._detector.detect(int(ix), int(iy), self._win_level)
                self.update()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.mode == "window" and self._hover_rect:
            self._finish_window(self._hover_rect)

    # -- bitirme ---------------------------------------------------------------
    def cancel(self):
        log_event(f"overlay.cancel mode={self.mode} quick={self._quick_active}")
        self.cancelled.emit()
        self.close()

    # -- canlı (saydam) katman: seçim bitince katman gizlenir, ekran TAZE yakalanır --------
    def _ensure_snapshot(self):
        """Pencere algılama için (canlı katmanda) sessiz bir anlık görüntü al."""
        if self.snapshot_ok or not self.live:
            return
        try:
            img = self._grabber()
        except Exception as exc:  # noqa: BLE001
            log_event(f"overlay.snapshot_failed {exc}")
            return
        self.img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.arr = None
        self.snapshot_ok = True
        self.sx = self.img.width() / float(max(1, self.width()))
        self.sy = self.img.height() / float(max(1, self.height()))
        self._detector = None
        self.update()

    def _live_capture(self, kind: str, widget_rect: QRectF | None = None, pts: list | None = None):
        log_event(f"overlay.live_request kind={kind}")
        self.hide()
        QTimer.singleShot(140, lambda: self._do_live_grab(kind, widget_rect, pts))

    def _do_live_grab(self, kind: str, widget_rect: QRectF | None, pts: list | None):
        try:
            img = self._grabber()
        except Exception as exc:  # noqa: BLE001
            log_event(f"overlay.grab_failed {exc}")
            self.cancelled.emit()
            self.close()
            return
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.img = img
        self.arr = None
        self.snapshot_ok = True
        self.sx = img.width() / float(max(1, self.width()))
        self.sy = img.height() / float(max(1, self.height()))
        poly = None
        if kind == "full":
            rect = QRect(0, 0, img.width(), img.height())
        elif kind == "freeform":
            pts = pts or []
            if len(pts) < 3:
                self.cancelled.emit()
                self.close()
                return
            ip = [(px * self.sx, py * self.sy) for px, py in pts]
            xs = [p[0] for p in ip]; ys = [p[1] for p in ip]
            x0 = int(max(0, min(xs))); y0 = int(max(0, min(ys)))
            x1 = int(min(img.width(), max(xs) + 1)); y1 = int(min(img.height(), max(ys) + 1))
            rect = QRect(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
            poly = QPolygonF([QPointF(px - x0, py - y0) for px, py in ip])
        else:
            r = widget_rect or QRectF(0, 0, self.width(), self.height())
            x = int(r.x() * self.sx); y = int(r.y() * self.sy)
            w = int(r.width() * self.sx); h = int(r.height() * self.sy)
            x = max(0, min(x, img.width() - 2)); y = max(0, min(y, img.height() - 2))
            w = max(2, min(w, img.width() - x)); h = max(2, min(h, img.height() - y))
            if self.perfect and kind == "rect":
                x, y, w, h = content_bbox(qimage_to_rgb(img), (x, y, w, h))
            rect = QRect(x, y, w, h)
        self._drag = None
        self._start = None
        self._cur = None
        self._armed = False
        self._poly = []
        log_event(f"overlay.live_grab kind={kind} rect={rect.x()},{rect.y()},{rect.width()}x{rect.height()}")
        if self.quick:
            self.show()
            self.raise_()
            self._enter_quick(rect, poly)
        else:
            self._emit_result(rect, poly, [])

    def _finish_rect_widget(self, r: QRectF):
        """Ekran koordinatındaki (widget) seçimi bitirir."""
        if r.width() < 3 or r.height() < 3:
            self.update()
            return
        if self.live:
            self._live_capture("rect", widget_rect=r)
            return
        img_r = (int(r.x() * self.sx), int(r.y() * self.sy),
                 int(r.width() * self.sx), int(r.height() * self.sy))
        if self.perfect:
            img_r = content_bbox(self._arr(), img_r)
        self._finish_rect(img_r)

    def _finish_window(self, hover_rect):
        if self.live:
            self._live_capture("rect", widget_rect=self._rect_to_widget(hover_rect))
        else:
            self._finish_rect(hover_rect)

    def _finish_full(self):
        if self.live:
            self._live_capture("full")
            return
        self.img = self.img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        rect = QRect(0, 0, self.img.width(), self.img.height())
        if self.quick:
            self._enter_quick(rect, None)
            return
        self._emit_result(rect, None, [])

    def _finish_rect(self, img_r: tuple[int, int, int, int]):
        x, y, w, h = img_r
        w = min(w, self.img.width() - x)
        h = min(h, self.img.height() - y)
        if w < 2 or h < 2:
            return
        rect = QRect(x, y, w, h)
        if self.quick:
            self._enter_quick(rect, None)
        else:
            self._emit_result(rect, None, [])

    def _finish_freeform(self):
        pts = self._poly
        self._poly = []
        if len(pts) < 3:
            self.update()
            return
        if self.live:
            self._live_capture("freeform", pts=pts)
            return
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        x0 = int(max(0, min(xs))); y0 = int(max(0, min(ys)))
        x1 = int(min(self.img.width(), max(xs) + 1)); y1 = int(min(self.img.height(), max(ys) + 1))
        rect = QRect(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
        poly = QPolygonF([QPointF(px - x0, py - y0) for px, py in pts])
        if self.quick:
            self._enter_quick(rect, poly)
        else:
            self._emit_result(rect, poly, [])

    def _emit_result(self, rect: QRect, poly: QPolygonF | None, items: list[dict]):
        log_event(f"overlay.finish rect={rect.x()},{rect.y()},{rect.width()}x{rect.height()} items={len(items)}")
        img = self._make_crop(rect, poly)
        self.finished.emit({
            "image": img, "rect": QRect(rect), "mask": poly,
            "items": copy.deepcopy(items), "source": self.img,
        })
        self.close()

    def _make_crop(self, rect: QRect, poly: QPolygonF | None) -> QImage:
        crop = self.img.copy(rect).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        if poly is not None:
            mask = QImage(crop.size(), QImage.Format.Format_ARGB32_Premultiplied)
            mask.fill(Qt.GlobalColor.transparent)
            mp = QPainter(mask)
            mp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            mp.setPen(Qt.PenStyle.NoPen)
            mp.setBrush(QColor("#ffffff"))
            mp.drawPolygon(poly)
            mp.end()
            c = QPainter(crop)
            c.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            c.drawImage(0, 0, mask)
            c.end()
        return crop

    # -- hızlı işaretleme --------------------------------------------------------
    def _enter_quick(self, rect: QRect, poly: QPolygonF | None):
        self._quick_active = True
        self.quick = True
        self._crop_rect = rect
        self._mask_poly = poly
        self._doc = Doc(self._make_crop(rect, poly))
        path = QPainterPath()
        if poly is not None:
            path.addPolygon(QPolygonF([self._to_widget(rect.x() + p.x(), rect.y() + p.y()) for p in poly]))
            path.closeSubpath()
        else:
            path.addRect(self._rect_to_widget((rect.x(), rect.y(), rect.width(), rect.height())))
        self._sel_path = path
        if self.toolbar:
            self.toolbar.enable_quick_tools()
            self._place_toolbar()
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def _img_to_crop(self, pos: QPointF) -> tuple[float, float]:
        ix, iy = self._to_img(pos)
        return ix - self._crop_rect.x(), iy - self._crop_rect.y()

    def _quick_press(self, pos: QPointF):
        x, y = self._img_to_crop(pos)
        if not (0 <= x <= self._crop_rect.width() and 0 <= y <= self._crop_rect.height()):
            return
        if self._qtool in ("pen", "highlighter"):
            hl = self._qtool == "highlighter"
            self._qstroke = {
                "type": "stroke", "pts": [[x, y]],
                "color": self.hl_color if hl else self.pen_color,
                "width": self.hl_size if hl else self.pen_size,
                "alpha": 1.0, "hl": hl,
            }
        elif self._qtool == "eraser":
            if self._doc.erase_at(x, y, 14):
                self.update()
        elif self._qtool == "shapes":
            if self._qemoji:
                self._doc.add({"type": "emoji", "ch": self._qemoji,
                               "x": x - self.emoji_size / 2, "y": y - self.emoji_size / 2,
                               "size": self.emoji_size})
                self.update()
            else:
                self._qshape_drag = (x, y, x, y)
        elif self._qtool == "select":
            idx = self._doc.top_item_at(x, y)
            if idx >= 0:
                self._doc.push_undo()
                self._moving = (idx, x, y)

    def _quick_move(self, pos: QPointF):
        x, y = self._img_to_crop(pos)
        if self._qstroke is not None:
            last = self._qstroke["pts"][-1]
            if (x - last[0]) ** 2 + (y - last[1]) ** 2 >= 2:
                self._qstroke["pts"].append([x, y])
            self.update()
        elif self._qshape_drag is not None:
            self._qshape_drag = (self._qshape_drag[0], self._qshape_drag[1], x, y)
            self.update()
        elif self._qtool == "eraser" and self._doc.erase_at(x, y, 14):
            self.update()
        elif self._moving is not None:
            idx, lx, ly = self._moving
            self._doc.move_item(idx, x - lx, y - ly)
            self._moving = (idx, x, y)
            self.update()

    def _quick_release(self, pos: QPointF):
        if self._qstroke is not None:
            if len(self._qstroke["pts"]) == 1:
                x, y = self._qstroke["pts"][0]
                self._qstroke["pts"].append([x + 0.5, y + 0.5])
            self._doc.add(self._qstroke)
            self._qstroke = None
            self.update()
        elif self._qshape_drag is not None:
            x0, y0, x1, y1 = self._qshape_drag
            self._qshape_drag = None
            if abs(x1 - x0) > 3 or abs(y1 - y0) > 3:
                self._doc.add({"type": "shape", "kind": self._qshape, "x0": x0, "y0": y0,
                               "x1": x1, "y1": y1, "color": self.pen_color, "width": self.pen_size,
                               "fill": self._qshape_fill})
            self.update()
        elif self._moving is not None:
            self._moving = None

    def _qshape_item(self) -> dict:
        x0, y0, x1, y1 = self._qshape_drag
        return {"type": "shape", "kind": self._qshape, "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                "color": self.pen_color, "width": self.pen_size, "fill": self._qshape_fill}

    def _undo(self):
        if self._doc and self._doc.undo():
            self.update()

    def _redo(self):
        if self._doc and self._doc.redo():
            self.update()

    def _quick_capture(self):
        if not self._quick_active:
            return
        self._emit_result(self._crop_rect, self._mask_poly, self._doc.items)

    def _quick_finish(self, action: str):
        """Kaydet / Kopyala: yakalanan görüntüyü açıklamalarla düzleştirip işler."""
        if not self._quick_active:
            return
        flat = self._doc.render()
        self.finished.emit({
            "image": flat, "rect": QRect(self._crop_rect), "mask": self._mask_poly,
            "items": copy.deepcopy(self._doc.items), "source": self.img,
            "action": action, "flattened": flat,
        })
        self.close()


# --------------------------------------------------------------------------- #
#  Renk seçici katmanı                                                         #
# --------------------------------------------------------------------------- #
class ColorPickerOverlay(QWidget):
    picked = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, image: QImage, fmt: str = "HEX"):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.img = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        scr = QGuiApplication.primaryScreen()
        self.scr_geom = scr.geometry()
        self.sx = self.img.width() / float(self.scr_geom.width())
        self.sy = self.img.height() / float(self.scr_geom.height())
        self.setGeometry(self.scr_geom)
        self.arr = None
        self.fmt = fmt
        self._pos = QPoint(-1, -1)
        self._img_pos = (0, 0)

    def _arr(self):
        if self.arr is None:
            self.arr = qimage_to_rgb(self.img)
        return self.arr

    def _color_at(self, ix: int, iy: int) -> QColor:
        a = self._arr()
        ix = max(0, min(a.shape[1] - 1, ix)); iy = max(0, min(a.shape[0] - 1, iy))
        r, g, b = (int(v) for v in a[iy, ix])
        return QColor(r, g, b)

    @staticmethod
    def format_color(col: QColor, fmt: str) -> str:
        if fmt == "RGB":
            return f"rgb({col.red()}, {col.green()}, {col.blue()})"
        if fmt == "HSL":
            h, l, s = colorsys.rgb_to_hls(col.red() / 255, col.green() / 255, col.blue() / 255)
            return f"hsl({int(round(h * 360))}, {int(round(s * 100))}%, {int(round(l * 100))}%)"
        return col.name().upper()

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        self._pos = pos.toPoint()
        self._img_pos = (int(pos.x() * self.sx), int(pos.y() * self.sy))
        self.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            col = self._color_at(*self._img_pos)
            self.picked.emit(self.format_color(col, self.fmt))
            self.close()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
            return
        if k == Qt.Key.Key_C:
            self.fmt = {"HEX": "RGB", "RGB": "HSL", "HSL": "HEX"}[self.fmt]
            self.update()
            return
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            dx = -step if k == Qt.Key.Key_Left else step if k == Qt.Key.Key_Right else 0
            dy = -step if k == Qt.Key.Key_Up else step if k == Qt.Key.Key_Down else 0
            self._img_pos = (max(0, min(self.img.width() - 1, self._img_pos[0] + dx)),
                             max(0, min(self.img.height() - 1, self._img_pos[1] + dy)))
            self._pos = QPoint(int(self._img_pos[0] / self.sx), int(self._img_pos[1] / self.sy))
            self.update()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            col = self._color_at(*self._img_pos)
            self.picked.emit(self.format_color(col, self.fmt))
            self.close()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.drawImage(self.rect(), self.img)
        pos = self._pos if self._pos.x() >= 0 else self.mapFromGlobal(QCursor.pos())
        col = self._color_at(*self._img_pos)
        text = self.format_color(col, self.fmt)
        _draw_lens(p, self.img, None, self.sx, self.sy, pos.x(), pos.y(), self.rect(), zoom=9, radius=70,
                   caption=text)
        # bilgi kutusu
        box = QRectF(24, 24, 330, 112)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(32, 32, 32, 235))
        p.drawRoundedRect(box, 10, 10)
        p.setBrush(col)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.drawRoundedRect(QRectF(box.x() + 16, box.y() + 16, 56, 56), 8, 8)
        f = QFont(); f.setPixelSize(18); f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(box.x() + 86, box.y() + 14, 230, 26), Qt.AlignmentFlag.AlignLeft, text)
        f2 = QFont(); f2.setPixelSize(12)
        p.setFont(f2)
        p.setPen(QColor(theme.TEXT3))
        p.drawText(QRectF(box.x() + 86, box.y() + 42, 230, 20), Qt.AlignmentFlag.AlignLeft,
                   f"{self._img_pos[0]}, {self._img_pos[1]}  ·  {col.red()}, {col.green()}, {col.blue()}")
        p.drawText(QRectF(box.x() + 16, box.y() + 78, 300, 20), Qt.AlignmentFlag.AlignLeft,
                   "Tıkla: kopyala · C: biçim (HEX/RGB/HSL) · Ok: 1px · Esc")
        p.end()
