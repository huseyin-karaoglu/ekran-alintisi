"""Düzenleyici tuvali: yakınlaştırma, araçlar, kırpma tutamaçları, OCR vurgusu."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (QColor, QCursor, QImage, QPainter, QPen, QPixmap)
from PyQt6.QtWidgets import QWidget

from . import theme
from .annotate import Doc, item_rect, paint_item

HANDLES = ["tl", "t", "tr", "r", "br", "b", "bl", "l"]


class CanvasWidget(QWidget):
    docChanged = pyqtSignal()
    zoomChanged = pyqtSignal(float)
    cursorMoved = pyqtSignal(float, float)
    cropFinished = pyqtSignal(bool)

    def __init__(self, doc: Doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 240)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self.fit_mode = True
        self.tool = "pen"
        self.pen = {"color": "#e81123", "size": 4}
        self.hl = {"color": "#fff100", "size": 18}
        self.shape = {"kind": "rect", "color": "#e81123", "size": 4, "fill": False}
        self.emoji = {"ch": None, "size": 44}
        self.eraser_size = 14

        self._stroke: dict | None = None
        self._shape: tuple | None = None
        self._selected = -1
        self._moving: tuple[int, float, float] | None = None
        self._pan: tuple[float, float] | None = None
        self._space = False

        self.crop_mode = False
        self._crop: QRectF | None = None
        self._crop_handle: str | None = None
        self._crop_drag: tuple[float, float, QRectF] | None = None

        self.ocr_boxes: list[tuple[float, float, float, float]] = []
        self.ocr_highlight: tuple[float, float, float, float] | None = None
        self._checker: QPixmap | None = None

    # ---------------- dönüşümler ----------------
    def _to_img(self, pos: QPointF) -> tuple[float, float]:
        return ((pos.x() - self.ox) / self.scale, (pos.y() - self.oy) / self.scale)

    def _to_widget(self, x: float, y: float) -> QPointF:
        return QPointF(self.ox + x * self.scale, self.oy + y * self.scale)

    def image_rect_widget(self) -> QRectF:
        return QRectF(self.ox, self.oy, self.doc.image.width() * self.scale,
                      self.doc.image.height() * self.scale)

    # ---------------- yakınlaştırma ----------------
    def fit(self):
        w, h = max(1, self.doc.image.width()), max(1, self.doc.image.height())
        m = 26
        aw, ah = max(10, self.width() - 2 * m), max(10, self.height() - 2 * m)
        s = min(aw / w, ah / h, 1.0)
        self.scale = max(0.05, s)
        self.ox = (self.width() - w * self.scale) / 2
        self.oy = (self.height() - h * self.scale) / 2
        self.fit_mode = True
        self.zoomChanged.emit(self.scale)
        self.update()

    def set_zoom(self, scale: float, anchor: QPointF | None = None):
        scale = max(0.05, min(8.0, scale))
        if anchor is not None:
            ix, iy = self._to_img(anchor)
            self.scale = scale
            self.ox = anchor.x() - ix * scale
            self.oy = anchor.y() - iy * scale
        else:
            cx, cy = self.width() / 2, self.height() / 2
            ix, iy = self._to_img(QPointF(cx, cy))
            self.scale = scale
            self.ox = cx - ix * scale
            self.oy = cy - iy * scale
        self.fit_mode = False
        self.zoomChanged.emit(self.scale)
        self.update()

    def zoom_step(self, factor: float):
        self.set_zoom(self.scale * factor, QPointF(self.width() / 2, self.height() / 2))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.fit_mode:
            self.fit()
        else:
            self.update()

    # ---------------- araçlar ----------------
    def set_tool(self, tool: str):
        self.tool = tool
        self._selected = -1
        if tool == "crop":
            self.crop_mode = True
            self._crop = QRectF(0, 0, self.doc.image.width(), self.doc.image.height())
        else:
            if self.crop_mode:
                self.crop_mode = False
                self._crop = None
                self.cropFinished.emit(False)
        cur = Qt.CursorShape.ArrowCursor if tool in ("select",) else Qt.CursorShape.CrossCursor
        if tool == "crop":
            cur = Qt.CursorShape.CrossCursor
        self.setCursor(cur)
        self.update()

    def apply_crop(self):
        if self._crop is None:
            return
        self.doc.crop(self._crop)
        self.crop_mode = False
        self._crop = None
        self.tool = "select"
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.fit()
        self.cropFinished.emit(True)
        self.docChanged.emit()

    def cancel_crop(self):
        self.crop_mode = False
        self._crop = None
        self.tool = "select"
        self.cropFinished.emit(False)
        self.update()

    def _crop_handle_at(self, pos: QPointF) -> str | None:
        if self._crop is None:
            return None
        r = QRectF(self._to_widget(self._crop.x(), self._crop.y()),
                   self._to_widget(self._crop.x() + self._crop.width(), self._crop.y() + self._crop.height()))
        pts = {"tl": r.topLeft(), "t": QPointF(r.center().x(), r.top()), "tr": r.topRight(),
               "r": QPointF(r.right(), r.center().y()), "br": r.bottomRight(),
               "b": QPointF(r.center().x(), r.bottom()), "bl": r.bottomLeft(),
               "l": QPointF(r.left(), r.center().y())}
        for name, pt in pts.items():
            if abs(pos.x() - pt.x()) <= 9 and abs(pos.y() - pt.y()) <= 9:
                return name
        return None

    # ---------------- boyama ----------------
    def _paint_checker(self, p: QPainter, rect: QRectF):
        if self._checker is None or getattr(self, "_checker_mode", None) != theme.active:
            pm = QPixmap(16, 16)
            pm.fill(QColor(theme.CHECKER_A))
            cp = QPainter(pm)
            cp.fillRect(0, 0, 8, 8, QColor(theme.CHECKER_B))
            cp.fillRect(8, 8, 8, 8, QColor(theme.CHECKER_B))
            cp.end()
            self._checker = pm
            self._checker_mode = theme.active
        p.save()
        p.setClipRect(rect)
        p.drawTiledPixmap(rect, self._checker)
        p.restore()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.CANVAS_BG))
        img = self.doc.image
        target = self.image_rect_widget()
        if img.hasAlphaChannel():
            self._paint_checker(p, target)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.scale < 1.5)
        p.drawImage(target, img)

        p.save()
        p.translate(self.ox, self.oy)
        p.scale(self.scale, self.scale)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.doc.render_items(p, self._selected)
        if self._stroke:
            paint_item(p, self._stroke)
        if self._shape:
            paint_item(p, {"type": "shape", "kind": self.shape["kind"], "x0": self._shape[0],
                           "y0": self._shape[1], "x1": self._shape[2], "y1": self._shape[3],
                           "color": self.shape["color"], "width": self.shape["size"],
                           "fill": self.shape["fill"]})
        p.restore()

        # OCR kutuları
        for i, b in enumerate(self.ocr_boxes):
            r = QRectF(self._to_widget(b[0], b[1]), self._to_widget(b[2], b[3]))
            active = self.ocr_highlight is not None and tuple(b) == tuple(self.ocr_highlight)
            p.setPen(QPen(QColor(theme.ACCENT if active else "#ffffff"), 2 if active else 1))
            p.setBrush(QColor(96, 205, 255, 46) if not active else QColor(96, 205, 255, 80))
            p.drawRect(r)

        # kırpma katmanı
        if self.crop_mode and self._crop is not None:
            r = QRectF(self._to_widget(self._crop.x(), self._crop.y()),
                       self._to_widget(self._crop.x() + self._crop.width(), self._crop.y() + self._crop.height()))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 110))
            rw = self.image_rect_widget()
            p.fillRect(QRectF(rw.left(), rw.top(), rw.width(), r.top() - rw.top()), QColor(0, 0, 0, 110))
            p.fillRect(QRectF(rw.left(), r.bottom(), rw.width(), rw.bottom() - r.bottom()), QColor(0, 0, 0, 110))
            p.fillRect(QRectF(rw.left(), r.top(), r.left() - rw.left(), r.height()), QColor(0, 0, 0, 110))
            p.fillRect(QRectF(r.right(), r.top(), rw.right() - r.right(), r.height()), QColor(0, 0, 0, 110))
            p.setPen(QPen(QColor("#ffffff"), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(QColor("#ffffff"), 3))
            for pt in (r.topLeft(), QPointF(r.center().x(), r.top()), r.topRight(),
                       QPointF(r.right(), r.center().y()), r.bottomRight(),
                       QPointF(r.center().x(), r.bottom()), r.bottomLeft(),
                       QPointF(r.left(), r.center().y())):
                p.drawLine(QPointF(pt.x() - 6, pt.y()), QPointF(pt.x() + 6, pt.y()))
                p.drawLine(QPointF(pt.x(), pt.y() - 6), QPointF(pt.x(), pt.y() + 6))
            # boyut etiketi
            txt = f"{int(self._crop.width())} × {int(self._crop.height())}"
            p.setPen(QColor("#ffffff"))
            p.drawText(QPointF(r.left() + 4, max(14, r.top() - 8)), txt)
        p.end()

    # ---------------- fare ----------------
    def mousePressEvent(self, ev):
        pos = ev.position()
        self.setFocus()
        if ev.button() == Qt.MouseButton.MiddleButton or (self._space and ev.button() == Qt.MouseButton.LeftButton):
            self._pan = (pos.x(), pos.y())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        x, y = self._to_img(pos)
        if self.crop_mode and self._crop is not None:
            h = self._crop_handle_at(pos)
            if h:
                self._crop_handle = h
            elif self._crop.contains(QPointF(x, y)):
                self._crop_drag = (x, y, QRectF(self._crop))
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        if self.tool in ("pen", "highlighter"):
            hl = self.tool == "highlighter"
            self._stroke = {"type": "stroke", "pts": [[x, y]],
                            "color": self.hl["color"] if hl else self.pen["color"],
                            "width": self.hl["size"] if hl else self.pen["size"],
                            "alpha": 1.0, "hl": hl}
        elif self.tool == "eraser":
            if self.doc.erase_at(x, y, self.eraser_size):
                self.update()
                self.docChanged.emit()
        elif self.tool == "shapes":
            if self.emoji["ch"]:
                s = self.emoji["size"]
                self.doc.add({"type": "emoji", "ch": self.emoji["ch"], "x": x - s / 2,
                              "y": y - s / 2, "size": s})
                self.docChanged.emit()
                self.update()
            else:
                self._shape = (x, y, x, y)
        elif self.tool == "select":
            idx = self.doc.top_item_at(x, y)
            self._selected = idx
            if idx >= 0:
                self.doc.push_undo()
                self._moving = (idx, x, y)
            self.update()

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        x, y = self._to_img(pos)
        self.cursorMoved.emit(x, y)
        if self._pan is not None:
            dx, dy = pos.x() - self._pan[0], pos.y() - self._pan[1]
            self.ox += dx; self.oy += dy
            self._pan = (pos.x(), pos.y())
            self.fit_mode = False
            self.update()
            return
        if self.crop_mode and self._crop is not None:
            if self._crop_handle:
                h = self._crop_handle
                r = QRectF(self._crop)
                if "l" in h:
                    r.setLeft(min(x, r.right() - 2))
                if "r" in h:
                    r.setRight(max(x, r.left() + 2))
                if "t" in h:
                    r.setTop(min(y, r.bottom() - 2))
                if "b" in h:
                    r.setBottom(max(y, r.top() + 2))
                self._crop = r.intersected(QRectF(0, 0, self.doc.image.width(), self.doc.image.height()))
            elif self._crop_drag:
                sx, sy, orig = self._crop_drag
                r = QRectF(orig)
                r.translate(x - sx, y - sy)
                if r.left() < 0:
                    r.moveLeft(0)
                if r.top() < 0:
                    r.moveTop(0)
                if r.right() > self.doc.image.width():
                    r.moveRight(self.doc.image.width())
                if r.bottom() > self.doc.image.height():
                    r.moveBottom(self.doc.image.height())
                self._crop = r
            self.update()
            return
        if self._stroke is not None:
            last = self._stroke["pts"][-1]
            if (x - last[0]) ** 2 + (y - last[1]) ** 2 >= 1.0:
                self._stroke["pts"].append([x, y])
            self.update()
        elif self._shape is not None:
            self._shape = (self._shape[0], self._shape[1], x, y)
            self.update()
        elif self._moving is not None:
            idx, lx, ly = self._moving
            self.doc.move_item(idx, x - lx, y - ly)
            self._moving = (idx, x, y)
            self.update()
        elif self.tool == "eraser" and ev.buttons() & Qt.MouseButton.LeftButton:
            if self.doc.erase_at(x, y, self.eraser_size):
                self.update()
                self.docChanged.emit()

    def mouseReleaseEvent(self, ev):
        if self._pan is not None and ev.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton):
            self._pan = None
            self.setCursor(Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor)
            return
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        if self.crop_mode:
            self._crop_handle = None
            self._crop_drag = None
            return
        if self._stroke is not None:
            if len(self._stroke["pts"]) == 1:
                x, y = self._stroke["pts"][0]
                self._stroke["pts"].append([x + 0.5, y + 0.5])
            self.doc.add(self._stroke)
            self._stroke = None
            self.docChanged.emit()
            self.update()
        elif self._shape is not None:
            x0, y0, x1, y1 = self._shape
            self._shape = None
            if abs(x1 - x0) > 2 or abs(y1 - y0) > 2:
                self.doc.add({"type": "shape", "kind": self.shape["kind"], "x0": x0, "y0": y0,
                              "x1": x1, "y1": y1, "color": self.shape["color"],
                              "width": self.shape["size"], "fill": self.shape["fill"]})
                self.docChanged.emit()
            self.update()
        elif self._moving is not None:
            self._moving = None
            self.docChanged.emit()

    def wheelEvent(self, ev):
        mods = ev.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier or mods & Qt.KeyboardModifier.MetaModifier:
            delta = ev.angleDelta().y()
            factor = 1.15 if delta > 0 else 1 / 1.15
            self.set_zoom(self.scale * factor, ev.position())
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            self.ox += ev.angleDelta().y() * 0.6
            self.fit_mode = False
            self.update()
        else:
            self.oy += ev.angleDelta().y() * 0.6
            self.fit_mode = False
            self.update()
        ev.accept()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space:
            self._space = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.crop_mode:
            self.apply_crop()
        elif ev.key() == Qt.Key.Key_Escape and self.crop_mode:
            self.cancel_crop()
        else:
            super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key.Key_Space:
            self._space = False
            self.setCursor(Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor)


