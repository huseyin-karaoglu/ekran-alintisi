"""Açıklama modeli: kalem, vurgulayıcı, şekiller, emoji, redaksiyon + geri al/yinele."""
from __future__ import annotations

import copy
import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QFont, QImage, QPainter, QPainterPath, QPen,
                         QPolygonF, QTransform)

SHAPE_KINDS = [
    ("rect", "Dikdörtgen"), ("ellipse", "Elips"), ("line", "Çizgi"), ("arrow", "Ok"),
    ("triangle", "Üçgen"), ("diamond", "Eşkenar dörtgen"), ("star", "Yıldız"),
    ("heart", "Kalp"), ("bubble", "Konuşma balonu"),
]
EMOJIS = ["😀", "😂", "😍", "😎", "🤔", "😉", "👍", "👎", "👏", "🙏", "❤️", "🔥",
          "⭐", "✅", "❌", "⚠️", "💡", "📌", "🎉", "🚀", "👀", "💯", "😱", "🤯"]


def _norm(x0, y0, x1, y1) -> QRectF:
    return QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1)))


def shape_path(kind: str, x0: float, y0: float, x1: float, y1: float) -> QPainterPath:
    r = _norm(x0, y0, x1, y1)
    path = QPainterPath()
    if kind == "rect":
        path.addRect(r)
    elif kind == "ellipse":
        path.addEllipse(r)
    elif kind in ("line", "arrow"):
        path.moveTo(x0, y0)
        path.lineTo(x1, y1)
    elif kind == "triangle":
        path.moveTo((r.left() + r.right()) / 2, r.top())
        path.lineTo(r.right(), r.bottom())
        path.lineTo(r.left(), r.bottom())
        path.closeSubpath()
    elif kind == "diamond":
        cx, cy = r.center().x(), r.center().y()
        path.moveTo(cx, r.top())
        path.lineTo(r.right(), cy)
        path.lineTo(cx, r.bottom())
        path.lineTo(r.left(), cy)
        path.closeSubpath()
    elif kind == "star":
        cx, cy = r.center().x(), r.center().y()
        rx, ry = r.width() / 2, r.height() / 2
        pts = []
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            k = 1.0 if i % 2 == 0 else 0.42
            pts.append(QPointF(cx + math.cos(ang) * rx * k, cy + math.sin(ang) * ry * k))
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
    elif kind == "heart":
        cx, cy = r.center().x(), r.center().y()
        w, h = max(r.width(), 4), max(r.height(), 4)
        path.moveTo(cx, r.bottom())
        path.cubicTo(r.left() - w * 0.1, cy + h * 0.05, r.left() + w * 0.12, r.top() - h * 0.12, cx, cy - h * 0.18)
        path.cubicTo(r.right() - w * 0.12, r.top() - h * 0.12, r.right() + w * 0.1, cy + h * 0.05, cx, r.bottom())
        path.closeSubpath()
    elif kind == "bubble":
        body = QRectF(r.left(), r.top(), r.width(), r.height() * 0.78)
        path.addRoundedRect(body, min(14, body.height() / 3), min(14, body.height() / 3))
        tail = QPainterPath()
        tail.moveTo(r.left() + r.width() * 0.22, body.bottom() - 1)
        tail.lineTo(r.left() + r.width() * 0.18, r.bottom())
        tail.lineTo(r.left() + r.width() * 0.42, body.bottom() - 1)
        tail.closeSubpath()
        path = path.united(tail)
    else:
        path.addRect(r)
    return path


def _arrow_head(p: QPainter, x0, y0, x1, y1, color: QColor, width: float):
    ang = math.atan2(y1 - y0, x1 - x0)
    size = max(10.0, width * 3.4)
    for side in (+1, -1):
        a = ang + math.pi + side * math.radians(26)
        p.drawLine(QPointF(x1, y1), QPointF(x1 + math.cos(a) * size, y1 + math.sin(a) * size))


def paint_item(p: QPainter, it: dict, selected: bool = False):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    t = it["type"]
    if t == "stroke":
        col = QColor(it["color"])
        col.setAlphaF(float(it.get("alpha", 1.0)))
        pen = QPen(col, float(it["width"]), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        pts = it["pts"]
        if len(pts) == 1:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(pts[0][0], pts[0][1]), it["width"] / 2, it["width"] / 2)
        else:
            path = QPainterPath(QPointF(*pts[0]))
            for x, y in pts[1:]:
                path.lineTo(x, y)
            if it.get("hl"):
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
    elif t == "shape":
        col = QColor(it["color"])
        pen = QPen(col, float(it["width"]), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(col if it.get("fill") and it["kind"] not in ("line", "arrow") else Qt.BrushStyle.NoBrush)
        path = shape_path(it["kind"], it["x0"], it["y0"], it["x1"], it["y1"])
        p.drawPath(path)
        if it["kind"] == "arrow":
            _arrow_head(p, it["x0"], it["y0"], it["x1"], it["y1"], col, float(it["width"]))
    elif t == "emoji":
        f = QFont()
        f.setFamilies(["Noto Color Emoji", "Segoe UI Emoji", "Apple Color Emoji", "DejaVu Sans"])
        f.setPixelSize(int(it.get("size", 44) * 0.9))
        p.setFont(f)
        p.setPen(QColor("#000000"))
        p.drawText(QRectF(it["x"], it["y"], it["size"], it["size"]),
                   Qt.AlignmentFlag.AlignCenter, it["ch"])
    elif t == "redact":
        p.fillRect(QRectF(it["x"], it["y"], it["w"], it["h"]), QColor(it.get("color", "#000000")))
    if selected:
        br = item_rect(it).adjusted(-3, -3, 3, 3)
        pen = QPen(QColor("#60cdff"), 1.4, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(br)
    p.restore()


def item_rect(it: dict) -> QRectF:
    t = it["type"]
    if t == "stroke":
        xs = [q[0] for q in it["pts"]]
        ys = [q[1] for q in it["pts"]]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-it["width"], -it["width"], it["width"], it["width"])
    if t == "shape":
        return _norm(it["x0"], it["y0"], it["x1"], it["y1"]).adjusted(-it["width"], -it["width"], it["width"], it["width"])
    if t == "emoji":
        return QRectF(it["x"], it["y"], it["size"], it["size"])
    if t == "redact":
        return QRectF(it["x"], it["y"], it["w"], it["h"])
    return QRectF()


def _seg_dist(px, py, x0, y0, x1, y1) -> float:
    dx, dy = x1 - x0, y1 - y0
    if dx == 0 and dy == 0:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def item_hit(it: dict, x: float, y: float, tol: float = 6.0) -> bool:
    t = it["type"]
    if t == "stroke":
        pts = it["pts"]
        if len(pts) == 1:
            return math.hypot(x - pts[0][0], y - pts[0][1]) <= it["width"] / 2 + tol
        lim = it["width"] / 2 + tol
        return any(_seg_dist(x, y, a[0], a[1], b[0], b[1]) <= lim for a, b in zip(pts, pts[1:]))
    if t == "shape":
        r = item_rect(it)
        if it["kind"] in ("line", "arrow"):
            return _seg_dist(x, y, it["x0"], it["y0"], it["x1"], it["y1"]) <= it["width"] / 2 + tol
        path = shape_path(it["kind"], it["x0"], it["y0"], it["x1"], it["y1"])
        if path.contains(QPointF(x, y)):
            return True
        return r.contains(QPointF(x, y))
    if t in ("emoji", "redact"):
        return item_rect(it).contains(QPointF(x, y))
    return False


class Doc:
    """Görüntü + açıklama öğeleri; her değişiklik geri alınabilir."""

    def __init__(self, image: QImage):
        img = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.image = img
        self.items: list[dict] = []
        self._undo: list[tuple[list, QImage]] = []
        self._redo: list[tuple[list, QImage]] = []

    # -- geçmiş ---------------------------------------------------------
    def push_undo(self):
        self._undo.append((copy.deepcopy(self.items), self.image.copy()))
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append((copy.deepcopy(self.items), self.image.copy()))
        self.items, self.image = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append((copy.deepcopy(self.items), self.image.copy()))
        self.items, self.image = self._redo.pop()
        return True

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)

    # -- çizim ------------------------------------------------------------
    def render_items(self, p: QPainter, selected: int = -1):
        for i, it in enumerate(self.items):
            paint_item(p, it, selected=(i == selected))

    def render(self, background: QColor | None = None) -> QImage:
        out = self.image.copy()
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if background is not None:
            p.fillRect(out.rect(), background)
        self.render_items(p)
        p.end()
        return out

    def flattened(self, background: QColor | None = None) -> QImage:
        """Dışa aktarma için opak kopya (JPEG/BMP uyumlu)."""
        out = QImage(self.image.size(), QImage.Format.Format_ARGB32)
        out.fill(background or QColor("#ffffff"))
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.drawImage(0, 0, self.image)
        self.render_items(p)
        p.end()
        return out

    # -- düzenleme ----------------------------------------------------------
    def add(self, item: dict, push: bool = True):
        if push:
            self.push_undo()
        self.items.append(item)

    def top_item_at(self, x, y, tol=6.0) -> int:
        for i in range(len(self.items) - 1, -1, -1):
            if item_hit(self.items[i], x, y, tol):
                return i
        return -1

    def erase_at(self, x, y, radius: float) -> bool:
        hit = [i for i, it in enumerate(self.items) if item_hit(it, x, y, radius)]
        if not hit:
            return False
        self.push_undo()
        self.items = [it for i, it in enumerate(self.items) if i not in hit]
        return True

    def move_item(self, idx: int, dx: float, dy: float):
        it = self.items[idx]
        t = it["type"]
        if t == "stroke":
            it["pts"] = [[px + dx, py + dy] for px, py in it["pts"]]
        elif t == "shape":
            it["x0"] += dx; it["y0"] += dy; it["x1"] += dx; it["y1"] += dy
        elif t == "emoji":
            it["x"] += dx; it["y"] += dy
        elif t == "redact":
            it["x"] += dx; it["y"] += dy

    def crop(self, rect: QRectF):
        r = rect.toRect().intersected(self.image.rect())
        if r.width() < 2 or r.height() < 2 or r == self.image.rect():
            return
        self.push_undo()
        self.image = self.image.copy(r)
        dx, dy = r.x(), r.y()
        new = []
        bounds = QRectF(0, 0, r.width(), r.height())
        for it in self.items:
            t = it["type"]
            if t == "stroke":
                it["pts"] = [[px - dx, py - dy] for px, py in it["pts"] if bounds.contains(QPointF(px - dx, py - dy))]
                if it["pts"]:
                    new.append(it)
            elif t in ("shape", "emoji", "redact"):
                self.move_item_by(it, -dx, -dy)
                if item_rect(it).intersects(bounds):
                    new.append(it)
        self.items = new

    def move_item_by(self, it: dict, dx: float, dy: float):
        t = it["type"]
        if t == "shape":
            it["x0"] += dx; it["y0"] += dy; it["x1"] += dx; it["y1"] += dy
        elif t in ("emoji", "redact"):
            it["x"] += dx; it["y"] += dy

    def rotate(self, cw: bool = True):
        self.push_undo()
        w, h = self.image.width(), self.image.height()
        tr = self.image.transformed(QTransform().rotate(90 if cw else -90),
                                    Qt.TransformationMode.SmoothTransformation)
        self.image = tr.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

        def tf(x, y):
            return (h - y, x) if cw else (y, w - x)

        for it in self.items:
            t = it["type"]
            if t == "stroke":
                it["pts"] = [list(tf(px, py)) for px, py in it["pts"]]
            elif t == "shape":
                (it["x0"], it["y0"]) = tf(it["x0"], it["y0"])
                (it["x1"], it["y1"]) = tf(it["x1"], it["y1"])
            elif t == "emoji":
                cx, cy = tf(it["x"] + it["size"] / 2, it["y"] + it["size"] / 2)
                it["x"], it["y"] = cx - it["size"] / 2, cy - it["size"] / 2
            elif t == "redact":
                x, y = it["x"], it["y"]
                ww, hh = it["w"], it["h"]
                if cw:
                    nx, ny = h - (y + hh), x
                    it["w"], it["h"] = hh, ww
                else:
                    nx, ny = y, w - (x + ww)
                    it["w"], it["h"] = hh, ww
                it["x"], it["y"] = nx, ny
