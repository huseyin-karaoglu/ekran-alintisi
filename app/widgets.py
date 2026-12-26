"""Küçük yeniden kullanılabilir arayüz parçaları."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QColorDialog, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QMenu, QPushButton, QSizePolicy, QSlider,
                             QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from . import icons, theme

PALETTE = ["#000000", "#ffffff", "#e81123", "#ff8c00", "#fff100", "#16c60c",
           "#0078d4", "#886ce4", "#8e562e", "#767676", "#ffb900", "#00b7c3"]
PALETTE_LIGHT = ["#ffffff", "#c8c8c8", "#ff4d5a", "#ffa630", "#ffe94d", "#4ade4a",
                 "#3aa0ff", "#a78bfa", "#b07a4f", "#9e9e9e", "#ffd166", "#4dd0e1"]


def tool_button(icon_name: str, tip: str, *, checkable=False, size=22, text="",
                color=None, shortcut=None) -> QToolButton:
    """İkon düğmesi. color=None → etkin temanın ikon rengi; tema değişince retheme_tree günceller."""
    b = QToolButton()
    b.setIcon(icons.icon(icon_name, color, size))
    b._icon_name = icon_name
    b._icon_size = size
    b._icon_on_accent = False
    b._icon_fixed = color is not None
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip + (f"  ({shortcut})" if shortcut else ""))
    b.setCheckable(checkable)
    b.setAutoRaise(True)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAccessibleName(tip)
    return b


def push_button(text: str, icon_name: str | None = None, *, accent=False, flat=False,
                checkable=False, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if icon_name:
        b.setIcon(icons.icon(icon_name, theme.ACCENT_TEXT if accent else theme.ICON, 18))
        b._icon_name = icon_name
        b._icon_size = 18
        b._icon_on_accent = accent
        b._icon_fixed = False
        b.setIconSize(QSize(18, 18))
    if accent:
        b.setProperty("accent", True)
    if flat:
        b.setProperty("flat", True)
    b.setCheckable(checkable)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def retheme_tree(root) -> int:
    """root altındaki, ikonu temaya bağlı düğmelerin ikonlarını etkin temayla yeniler."""
    n = 0
    items = [root] if isinstance(root, (QToolButton, QPushButton)) else []
    items += root.findChildren(QToolButton) + root.findChildren(QPushButton)
    for b in items:
        name = getattr(b, "_icon_name", None)
        if not name or getattr(b, "_icon_fixed", False):
            continue
        color = theme.ACCENT_TEXT if getattr(b, "_icon_on_accent", False) else theme.ICON
        size = int(getattr(b, "_icon_size", 18) or 18)
        b.setIcon(icons.icon(name, color, size))
        n += 1
    return n


class FlowBar(QFrame):
    """Akış düzeni: sığmayan öğeleri alt satıra sarar (pencere daralınca kırpılmaz/üst üste binmez)."""

    def __init__(self, parent=None, spacing: int = 4, margins=(8, 6, 8, 6), frame: bool = True):
        super().__init__(parent)
        if frame:
            self.setProperty("bar", True)
        else:
            self.setFrameShape(QFrame.Shape.NoFrame)
            self.setStyleSheet("background: transparent;")
        self._items: list[QWidget] = []
        self._spacing = spacing
        self._margins = tuple(margins)
        self._h = 0

    def add(self, w: QWidget):
        self._items.append(w)
        w.setParent(self)
        w.show()
        self._relayout()
        return w

    def clear(self):
        for w in self._items:
            try:
                w.setParent(None)
                w.deleteLater()
            except Exception:  # noqa: BLE001
                pass
        self._items.clear()
        self._relayout()

    def add_stretch(self):
        return None

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._relayout()

    def _relayout(self):
        ml, mt, mr, mb = self._margins
        W = max(40, self.width() - ml - mr)
        x, y, rowh = ml, mt, 0
        for w in self._items:
            if w.isHidden():
                continue
            hint = w.sizeHint()
            if w.minimumWidth() == w.maximumWidth() and w.minimumHeight() == w.maximumHeight():
                ww, hh = w.width(), w.height()   # sabit boyutlu öğe (ör. küçük resim kartı)
            else:
                ww = min(max(hint.width(), w.minimumWidth()), W)
                if str(w.metaObject().className()) == "QFrame" and hint.width() <= 2:
                    ww = hint.width()
                hh = hint.height()
            if x > ml and x + ww > ml + W:
                x = ml
                y += rowh + self._spacing
                rowh = 0
            w.setGeometry(x, y, ww, hh)
            x += ww + self._spacing
            rowh = max(rowh, hh)
        total = y + rowh + mb
        if total != self._h:
            self._h = total
            self.setFixedHeight(total)


def vline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.VLine)
    f.setStyleSheet(f"color: {theme.BORDER}; max-width: 1px; min-width: 1px; background: {theme.BORDER};")
    f.setFixedHeight(22)
    return f


class ColorSwatch(QToolButton):
    colorChanged = pyqtSignal(str)

    def __init__(self, color: str, current: bool = False, parent=None):
        super().__init__(parent)
        self.color = color
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(color)
        self._current = current

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(3, 3, -3, -3)
        p.setBrush(QColor(self.color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, 4, 4)
        if self._current:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QColor(theme.ACCENT))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        p.end()

    def mouseReleaseEvent(self, ev):
        super().mouseReleaseEvent(ev)
        if ev.button() == Qt.MouseButton.LeftButton:
            self.colorChanged.emit(self.color)


class ColorGrid(QWidget):
    colorPicked = pyqtSignal(str)

    def __init__(self, current: str = "", parent=None):
        super().__init__(parent)
        lay = QGridLayout(self)
        lay.setContentsMargins(8, 8, 8, 4)
        lay.setSpacing(2)
        for i, c in enumerate(PALETTE):
            sw = ColorSwatch(c, current.lower() == c.lower())
            sw.colorChanged.connect(self.colorPicked)
            lay.addWidget(sw, i // 6, i % 6)

    def add_custom_button(self, current: str, on_pick):
        btn = QPushButton("Özel renk…")
        btn.setProperty("flat", True)
        btn.setIcon(icons.icon("eyedropper", theme.ICON, 16))
        btn.clicked.connect(lambda: self._pick_custom(current, on_pick))
        self.layout().addWidget(btn, 2, 0, 1, 6)

    def _pick_custom(self, current, on_pick):
        col = QColorDialog.getColor(QColor(current), self, "Özel renk")
        if col.isValid():
            on_pick(col.name())


class ColorSizeMenu(QMenu):
    """Renk ızgarası + boyut kaydırıcısı içeren araç seçenek menüsü."""

    colorChanged = pyqtSignal(str)
    sizeChanged = pyqtSignal(int)

    def __init__(self, current_color: str, current_size: int, *, size_range=(1, 60),
                 title="Renk", parent=None):
        super().__init__(parent)
        self._color = current_color
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 4, 6)
        lbl = QLabel(f"<span style='color:{theme.TEXT3}'>{title}</span>")
        lay.addWidget(lbl)
        grid = ColorGrid(current_color)
        grid.colorPicked.connect(self._on_color)
        lay.addWidget(grid)

        custom = QPushButton("Özel renk…")
        custom.setProperty("flat", True)
        custom.setIcon(icons.icon("eyedropper", theme.ICON, 16))
        custom.clicked.connect(self._custom)
        lay.addWidget(custom)

        row = QHBoxLayout()
        self.size_lbl = QLabel("Boyut")
        self.size_lbl.setStyleSheet(f"color:{theme.TEXT3}")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(*size_range)
        self.slider.setValue(int(current_size))
        self.slider.setFixedWidth(180)
        self.val = QLabel(str(current_size))
        self.val.setFixedWidth(26)
        self.slider.valueChanged.connect(self._on_size)
        row.addWidget(self.size_lbl)
        row.addWidget(self.slider)
        row.addWidget(self.val)
        lay.addLayout(row)

        act = QWidgetAction(self)
        act.setDefaultWidget(w)
        self.addAction(act)

    def _on_color(self, c: str):
        self._color = c
        self.colorChanged.emit(c)

    def _custom(self):
        col = QColorDialog.getColor(QColor(self._color), self, "Özel renk")
        if col.isValid():
            self._on_color(col.name())

    def _on_size(self, v: int):
        self.val.setText(str(v))
        self.sizeChanged.emit(v)


class ShapeEmojiMenu(QMenu):
    """Şekil ve emoji seçici + şekil rengi/kalınlığı."""

    shapePicked = pyqtSignal(str)
    emojiPicked = pyqtSignal(str)
    colorPicked = pyqtSignal(str)
    sizeChanged = pyqtSignal(int)

    def __init__(self, parent=None, current_color: str = "#e81123", current_size: int = 4,
                 fill: bool = False):
        super().__init__(parent)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.fill = fill
        lay.addWidget(QLabel("<b>Şekil rengi</b>"))
        grid = ColorGrid(current_color)
        grid.colorPicked.connect(self.colorPicked)
        lay.addWidget(grid)
        srow = QHBoxLayout()
        lbl = QLabel("Kalınlık")
        lbl.setStyleSheet(f"color:{theme.TEXT3}")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(1, 30)
        self.slider.setValue(int(current_size))
        self.slider.setFixedWidth(170)
        self.slider.valueChanged.connect(self.sizeChanged)
        srow.addWidget(lbl); srow.addWidget(self.slider)
        lay.addLayout(srow)
        lay.addWidget(QLabel("<b>Şekiller</b>"))
        sg = QGridLayout()
        sg.setSpacing(4)
        from .annotate import SHAPE_KINDS

        for i, (kind, label) in enumerate(SHAPE_KINDS):
            b = QToolButton()
            b.setText(label)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setIcon(_shape_preview(kind))
            b.setIconSize(QSize(20, 20))
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, k=kind: (self._pick_shape(k), self.close()))
            sg.addWidget(b, i // 3, i % 3)
        lay.addLayout(sg)
        lay.addWidget(QLabel("<b>Emoji</b>"))
        eg = QGridLayout()
        eg.setSpacing(2)
        from .annotate import EMOJIS

        for i, ch in enumerate(EMOJIS):
            b = QToolButton()
            b.setText(ch)
            f = b.font()
            f.setPixelSize(20)
            b.setFont(f)
            b.setFixedSize(34, 34)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, c=ch: (self.emojiPicked.emit(c), self.close()))
            eg.addWidget(b, i // 8, i % 8)
        lay.addLayout(eg)

        act = QWidgetAction(self)
        act.setDefaultWidget(w)
        self.addAction(act)

    def _pick_shape(self, kind: str):
        self.shapePicked.emit(kind)


def _shape_preview(kind: str) -> QIcon:
    from .annotate import shape_path

    pm = QPixmap(40, 40)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor(theme.TEXT))
    w = 2.2
    from PyQt6.QtGui import QPen

    p.setPen(QPen(QColor(theme.TEXT), w))
    p.drawPath(shape_path(kind, 6, 8, 34, 32))
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


class FramelessResizer(QObject):
    """Çerçevesiz pencereye 8 görünmez tutamaç ekler: kenar/köşeden fare ile en-boy boyutlandırma.

    Qt'nin yerel pencere çerçevesi olmadığı için (FramelessWindowHint) kullanıcı kenarlardan
    boyutlandıramaz; bu sınıf alt/üst/sol/sağ ve köşelere 6 px'lik saydam tutamaçlar koyar.

    ÖNEMLİ (GNOME Wayland): Sürüklenen tutamaç `QWindow.startSystemResize(edges)` ile
    pencere yöneticisine devredilir. Pencere yöneticisi boyutlandırmayı tutamacın ait olduğu
    kenara "yapıştırarak" yapar (sağ-alt köşeden içe çekince sağ-alt köşe hareket eder, sol-üst
    sabit kalır). Elle `setGeometry` ile boyutlandırmak Wayland'da çalışmaz: istemci pencere
    konumunu belirleyemez, birleştirici yeni boyutu eski sağ kenara yaslayıp pencereyi sol
    taraftan küçültür. Bu yüzden önce sistem boyutlandırması denenir; yalnız desteklenmeyen
    platformlarda (offscreen testleri vb.) elle geometri yedeği kullanılır.
    """

    _EDGES = {
        "l": Qt.Edge.LeftEdge,
        "r": Qt.Edge.RightEdge,
        "t": Qt.Edge.TopEdge,
        "b": Qt.Edge.BottomEdge,
        "tl": Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
        "tr": Qt.Edge.RightEdge | Qt.Edge.TopEdge,
        "bl": Qt.Edge.LeftEdge | Qt.Edge.BottomEdge,
        "br": Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
    }

    _SPECS = {
        "l": Qt.CursorShape.SizeHorCursor,
        "r": Qt.CursorShape.SizeHorCursor,
        "t": Qt.CursorShape.SizeVerCursor,
        "b": Qt.CursorShape.SizeVerCursor,
        "tl": Qt.CursorShape.SizeFDiagCursor,
        "br": Qt.CursorShape.SizeFDiagCursor,
        "tr": Qt.CursorShape.SizeBDiagCursor,
        "bl": Qt.CursorShape.SizeBDiagCursor,
    }

    def __init__(self, win: QWidget, margin: int = 6):
        super().__init__(win)
        self.win = win
        self.margin = margin
        self._grips: dict[str, QWidget] = {}
        self._active: dict | None = None
        for name, cursor in self._SPECS.items():
            g = QWidget(win)
            g.setCursor(cursor)
            g.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            g.setAutoFillBackground(False)
            g.setToolTip("")
            g.setProperty("grip", name)
            g.installEventFilter(self)
            self._grips[name] = g
        win.installEventFilter(self)
        self.relayout()

    def relayout(self):
        w, h, m = self.win.width(), self.win.height(), self.margin
        geo = {
            "l": (0, m, m, max(0, h - 2 * m)),
            "r": (w - m, m, m, max(0, h - 2 * m)),
            "t": (m, 0, max(0, w - 2 * m), m),
            "b": (m, h - m, max(0, w - 2 * m), m),
            "tl": (0, 0, m, m),
            "tr": (w - m, 0, m, m),
            "bl": (0, h - m, m, m),
            "br": (w - m, h - m, m, m),
        }
        for name, g in self._grips.items():
            x, y, gw, gh = geo[name]
            g.setGeometry(int(x), int(y), int(max(1, gw)), int(max(1, gh)))
            g.show()
            g.raise_()

    def eventFilter(self, obj, ev):  # noqa: C901
        et = ev.type()
        if obj is self.win and et == QEvent.Type.Resize:
            self.relayout()
            return False
        if obj in self._grips.values():
            if et == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                win = self.win
                if win.isMaximized() or win.isFullScreen():
                    return True
                name = str(obj.property("grip"))
                # Sistem (birleştirici) boyutlandırması: tutamağın köşesi sabit kalır (Wayland'da şart)
                if self._system_resize(name):
                    self._active = None
                    return True
                self._active = {"edges": name,
                                "start": ev.globalPosition().toPoint(),
                                "geo": QRect(win.geometry())}
                obj.grabMouse()
                return True
            if et == QEvent.Type.MouseMove and self._active is not None:
                self._resize_to(ev.globalPosition().toPoint())
                return True
            if et == QEvent.Type.MouseButtonRelease and self._active is not None:
                self._active = None
                try:
                    obj.releaseMouse()
                except Exception:  # noqa: BLE001
                    pass
                return True
        return super().eventFilter(obj, ev)

    def _system_resize(self, grip: str) -> bool:
        """Tutamacın kenarlarını pencere yöneticisine bildirir; platform desteklemiyorsa False."""
        edges = self._EDGES.get(grip)
        if edges is None:
            return False
        try:
            wh = self.win.windowHandle()
            if wh is None:
                return False
            ok = bool(wh.startSystemResize(edges))
            try:
                from .capture import log_event
                log_event(f"resizer.startSystemResize grip={grip} ok={ok} platform={self.win.windowHandle().platform().name()}")
            except Exception:  # noqa: BLE001
                pass
            return ok
        except Exception:  # noqa: BLE001
            return False

    def _resize_to(self, pos: QPoint):
        a = self._active
        if a is None:
            return
        edges = a["edges"]
        g: QRect = a["geo"]
        dx = pos.x() - a["start"].x()
        dy = pos.y() - a["start"].y()
        win = self.win
        mnw = max(320, win.minimumWidth())
        mnh = max(240, win.minimumHeight())
        left, top, right, bottom = g.left(), g.top(), g.right(), g.bottom()
        if "l" in edges:
            left = min(left + dx, right - mnw + 1)
        elif "r" in edges:
            right = max(right + dx, left + mnw - 1)
        if "t" in edges:
            top = min(top + dy, bottom - mnh + 1)
        elif "b" in edges:
            bottom = max(bottom + dy, top + mnh - 1)
        win.setGeometry(QRect(left, top, right - left + 1, bottom - top + 1))
