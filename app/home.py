"""Ana pencere: mod seçimi, gecikme, mükemmel ekran görüntüsü, son alıntılar."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, QSize, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QShortcut, QKeySequence
from PyQt6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QListWidget, QListWidgetItem, QMenu, QMainWindow,
                             QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from . import actions, icons, theme
from .config import DEFAULT_PROFILE, DELAY_VALUES, MODE_LABELS, MODE_ORDER, VERSION
from .editor import TitleBar
from .widgets import FlowBar, FramelessResizer, push_button, tool_button, vline


class HeroArt(QWidget):
    """Win11'deki tanıtım görselinin sade karşılığı: pencere çerçevesi + seçim + makas."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 190)
        self.setMaximumHeight(230)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        # arka plan halkası
        grad = QColor(theme.ACCENT)
        grad.setAlpha(int(theme.HERO_RING_ALPHA))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawEllipse(int(cx - 96), int(cy - 96), 192, 192)
        # pencere
        r = QRectF(cx - 110, cy - 74, 220, 148)
        p.setPen(QPen(QColor(theme.HERO_EDGE), 1.4))
        p.setBrush(QColor(theme.HERO_WIN))
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QPen(QColor(theme.HERO_BAR), 1.2))
        p.drawLine(int(r.left()), int(r.top() + 22), int(r.right()), int(r.top() + 22))
        for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c))
            p.drawEllipse(int(r.left() + 12 + i * 14), int(r.top() + 7), 8, 8)
        # içerik çizgileri
        p.setPen(QPen(QColor(theme.HERO_LINE), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i in range(4):
            y = r.top() + 42 + i * 20
            p.drawLine(int(r.left() + 18), int(y), int(r.left() + (150 if i % 2 else 185)), int(y))
        # seçim dikdörtgeni
        sel = QRectF(cx - 42, cy - 6, 118, 70)
        p.setPen(QPen(QColor(theme.ACCENT), 2.2))
        sel_bg = QColor(theme.ACCENT)
        sel_bg.setAlpha(int(theme.HERO_SEL_ALPHA))
        p.setBrush(sel_bg)
        p.drawRect(sel)
        # köşe tutamaçları
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        for pt in (sel.topLeft(), sel.topRight(), sel.bottomLeft(), sel.bottomRight()):
            p.drawEllipse(pt, 4, 4)
        # makas simgesi
        p.setPen(QPen(QColor("#ffffff"), 3.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(int(cx + 52), int(cy + 34), int(cx + 92), int(cy + 74))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(int(cx + 36), int(cy + 24), 22, 22)
        p.drawEllipse(int(cx + 78), int(cy + 60), 22, 22)
        p.end()


class RecentTile(QToolButton):
    def __init__(self, path: Path, parent=None):
        super().__init__(parent)
        self.path = path
        self.setFixedSize(132, 96)
        self.setToolTip(path.name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(f"QToolButton {{ border: 1px solid {theme.BORDER}; border-radius: 8px; background: {theme.SURFACE}; }}"
                           f"QToolButton:hover {{ border-color: {theme.ACCENT}; }}")
        pm = QPixmap(str(path)) if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp") else QPixmap()
        self._thumb = None
        if not pm.isNull():
            self._thumb = pm.scaled(126, 76, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
        self.name = path.name

    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._thumb is not None:
            x = (self.width() - self._thumb.width()) // 2
            p.drawPixmap(x, 6, self._thumb)
        else:
            p.setPen(QColor(theme.TEXT3))
            p.drawText(self.rect().adjusted(0, 0, 0, -18), Qt.AlignmentFlag.AlignCenter, "🖼")
        p.setPen(QColor(theme.TEXT2))
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        fm = p.fontMetrics()
        el = fm.elidedText(self.name, Qt.TextElideMode.ElideMiddle, self.width() - 12)
        p.drawText(self.rect().adjusted(6, 0, -6, -2), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, el)
        p.end()


class HomeWindow(QMainWindow):
    closed = pyqtSignal(object)

    def __init__(self, controller, settings):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.controller = controller
        self.settings = settings
        self.setWindowTitle("Ekran Alıntısı")
        self.resize(1000, 620)
        self.setMinimumSize(420, 300)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.titlebar = TitleBar(self)
        self.titlebar.title.setText("Ekran Alıntısı")
        v.addWidget(self.titlebar)

        # ---- araç çubuğu ----
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(12, 6, 12, 0)
        bar = FlowBar()
        lay = bar

        self.new_btn = push_button(" Yeni", "new", accent=True)
        self.new_btn.setIconSize(QSize(16, 16))
        actions.apply_new_button(self.new_btn, self.controller, self.settings)
        self.new_btn.setToolTip("Yeni yakalama: alıntı türünü seçin")
        lay.add(self.new_btn)
        lay.add(vline())

        self.mode_combo = QComboBox()
        self.mode_combo.setFixedWidth(152)
        self.mode_combo.setToolTip("Ekran alıntısı modu (Alt+M)")
        for m in MODE_ORDER:
            if m != "video":
                self.mode_combo.addItem(icons.icon(m, theme.ICON, 18), MODE_LABELS[m], m)
        lay.add(self.mode_combo)

        self.delay_combo = QComboBox()
        self.delay_combo.setFixedWidth(162)
        self.delay_combo.setToolTip("Gecikme (Alt+D)")
        for d in DELAY_VALUES:
            self.delay_combo.addItem(icons.icon("timer", theme.ICON, 18),
                                     "Gecikme yok" if d == 0 else f"Gecikme: {d} sn", d)
        lay.add(self.delay_combo)

        lay.add(vline())
        self.profile_combo = QComboBox()
        self.profile_combo.setToolTip("Ayar profili — kayıtlı ayarlarla yakala")
        self.profile_combo.setFixedWidth(148)
        self.profile_combo.activated.connect(self._profile_changed)
        lay.add(self.profile_combo)

        lay.add(vline())
        self.perfect_btn = push_button(" Mükemmel ekran görüntüsü", "perfect", flat=True, checkable=True,
                                       tip="Seçimi ekrandaki içeriğe sıkıca oturtur")
        self.perfect_btn.clicked.connect(self._perfect_toggled)
        lay.add(self.perfect_btn)
        self.color_btn = push_button(" Renk seçici", "eyedropper", flat=True,
                                     tip="Ekrandan renk seç ve panoya kopyala")
        self.color_btn.clicked.connect(self.controller.run_color)
        lay.add(self.color_btn)
        wl.addWidget(bar)
        v.addWidget(wrap)

        # ---- kayıt durumu şeridi (kayıt sürerken ana pencerede de denetimler görünür) ----
        self.rec_wrap = QWidget()
        rwl = QHBoxLayout(self.rec_wrap)
        rwl.setContentsMargins(12, 6, 12, 0)
        self.rec_bar = QFrame()
        self.rec_bar.setObjectName("recBanner")
        self.rec_bar.setStyleSheet(
            "#recBanner { background: rgba(232, 17, 35, 34); border: 1px solid rgba(232, 17, 35, 120);"
            " border-radius: 10px; }"
            " #recBanner QLabel#recTitle { color: #ff6b6b; font-weight: 700; }"
            " #recBanner QLabel#recTime { font-family: 'DejaVu Sans Mono', 'Ubuntu Mono', monospace;"
            " font-weight: 700; }"
            " #recBanner QPushButton { background: transparent; border: 1px solid rgba(255, 255, 255, 40);"
            " border-radius: 8px; padding: 4px 10px; }"
            " #recBanner QPushButton:hover { background: rgba(255, 255, 255, 30); }")
        rl = QHBoxLayout(self.rec_bar)
        rl.setContentsMargins(12, 6, 10, 6)
        rl.setSpacing(8)
        self.rec_dot = QLabel("●")
        self.rec_dot.setStyleSheet("color: #e81123; font-size: 14px;")
        self.rec_title = QLabel("Ekran kaydı")
        self.rec_title.setObjectName("recTitle")
        self.rec_time_lbl = QLabel("0:00")
        self.rec_time_lbl.setObjectName("recTime")
        self.rec_time_lbl.setMinimumWidth(48)
        self.rec_pause_btn = push_button(" Duraklat", "pause", flat=True)
        self.rec_pause_btn.setToolTip("Kaydı duraklat / devam et")
        self.rec_pause_btn.clicked.connect(lambda: self._rec_click("pause"))
        self.rec_stop_btn = push_button(" Durdur", "stop", flat=True)
        self.rec_stop_btn.setToolTip("Kaydı durdur ve dosyayı kaydet")
        self.rec_stop_btn.clicked.connect(lambda: self._rec_click("stop"))
        self.rec_cancel_btn = push_button(" Sonlandır", "close", flat=True)
        self.rec_cancel_btn.setToolTip("Kaydı iptal et — dosya oluşturulmaz")
        self.rec_cancel_btn.clicked.connect(lambda: self._rec_click("cancel"))
        rl.addWidget(self.rec_dot)
        rl.addWidget(self.rec_title)
        rl.addWidget(self.rec_time_lbl)
        rl.addStretch(1)
        rl.addWidget(self.rec_pause_btn)
        rl.addWidget(self.rec_stop_btn)
        rl.addWidget(self.rec_cancel_btn)
        rwl.addWidget(self.rec_bar)
        self.rec_wrap.setVisible(False)
        v.addWidget(self.rec_wrap)

        # ---- içerik ----
        body = QVBoxLayout()
        body.setContentsMargins(24, 4, 24, 8)
        body.setSpacing(6)
        self.art = HeroArt()
        body.addWidget(self.art, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel("Ekran alıntısı veya ekran kaydı yakalayın")
        title.setProperty("head", True)
        title.setWordWrap(True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(title)
        self.sub = QLabel("Yakalamak için Yeni'yi seçin ya da Super + Shift + S tuşlarına basın.")
        self.sub.setProperty("sub", True)
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub.setWordWrap(True)
        body.addWidget(self.sub)
        body.addSpacing(6)
        rl = QLabel("Son ekran alıntıları")
        rl.setProperty("dim", True)
        body.addWidget(rl, 0, Qt.AlignmentFlag.AlignLeft)
        self.recent_host = FlowBar(spacing=8, margins=(0, 0, 0, 0), frame=False)
        self.recent_host.setMinimumHeight(96)
        self.recent_row = self.recent_host      # eski ad uyumluluğu
        # Kaydırma alanı: pencere kısalınca küçük resimler kırpılmaz, dikey kaydırma çıkar
        self.recent_scroll = QScrollArea()
        self.recent_scroll.setWidgetResizable(True)
        self.recent_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.recent_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                                         "QScrollArea > QWidget > QWidget { background: transparent; }")
        self.recent_scroll.setWidget(self.recent_host)
        body.addWidget(self.recent_scroll, 1)
        body.addStretch(0)
        v.addLayout(body, 1)

        # ---- durum ----
        status = QWidget()
        status.setFixedHeight(34)
        sl = QHBoxLayout(status)
        sl.setContentsMargins(14, 0, 14, 0)
        self.hint_full = f"Ekran Alıntısı Aracı · Linux (GNOME Wayland) · v{VERSION}"
        hint = QLabel(self.hint_full)
        hint.setProperty("dim", True)
        self.hint_lbl = hint
        sl.addWidget(hint)
        sl.addStretch(1)
        self.state_lbl = QLabel("")
        self.state_lbl.setProperty("dim", True)
        sl.addWidget(self.state_lbl)
        self.settings_btn = tool_button("settings", "Ayarlar'ı aç", size=18, text=" Ayarlar")
        self.settings_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.settings_btn.clicked.connect(lambda: self.controller.open_settings(self))
        sl.addWidget(self.settings_btn)
        v.addWidget(status)

        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.delay_combo.currentIndexChanged.connect(self._delay_changed)
        self._load_settings()
        self.refresh_recent()
        self._resizer = FramelessResizer(self)

    # ------------------------------------------------------------------
    def _load_settings(self):
        self.mode_combo.blockSignals(True)
        self.delay_combo.blockSignals(True)
        mode = self.settings.get("mode", "rect")
        if mode == "video":
            mode = "rect"
        i = self.mode_combo.findData(mode)
        if i >= 0:
            self.mode_combo.setCurrentIndex(i)
        j = self.delay_combo.findData(int(self.settings.get("delay", 0)))
        if j >= 0:
            self.delay_combo.setCurrentIndex(j)
        self.perfect_btn.setChecked(bool(self.settings.get("perfect")))
        self.mode_combo.blockSignals(False)
        self.delay_combo.blockSignals(False)
        self._load_profiles()
        self._update_state_label()

    # ---- profiller ------------------------------------------------------
    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "art"):
            self.art.setVisible(self.height() >= 420 and self.width() >= 520)
        if hasattr(self, "sub"):
            self.sub.setVisible(self.width() >= 480)
        if hasattr(self, "recent_scroll"):
            self.recent_scroll.setVisible(self.height() >= 300)
        if hasattr(self, "hint_lbl"):
            w = self.width()
            self.hint_lbl.setText(self.hint_full if w >= 640 else
                                  (f"GNOME Wayland · v{VERSION}" if w >= 470 else f"v{VERSION}"))

    def _load_profiles(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        cur = self.settings.get("profile", DEFAULT_PROFILE)
        for name in self.settings.profile_names():
            self.profile_combo.addItem(icons.icon("profile" if name != DEFAULT_PROFILE else "check",
                                                  theme.ICON, 16), name, name)
        i = self.profile_combo.findData(cur)
        self.profile_combo.setCurrentIndex(max(0, i))
        self.profile_combo.blockSignals(False)

    def _profile_changed(self, _i):
        name = self.profile_combo.currentData()
        if not name:
            return
        if self.settings.select_profile(name):
            self._load_settings()
            if hasattr(self.controller, "notify"):
                self.controller.notify(f"Profil: {name}")
        else:
            self._load_profiles()

    def _update_state_label(self):
        self.state_lbl.setText(f"Mod: {MODE_LABELS.get(self.settings['mode'], '')} · "
                               f"Gecikme: {self.settings['delay']} sn")

    def _commit(self):
        """Ayarı kaydeder; etkin profil varsayılan değilse değişikliği profile işler."""
        self.settings.update_active_profile()
        self.settings.save()
        self._update_state_label()

    def _mode_changed(self, _i):
        self.settings["mode"] = self.mode_combo.currentData()
        self._commit()

    def _delay_changed(self, _i):
        self.settings["delay"] = int(self.delay_combo.currentData() or 0)
        self._commit()

    def _perfect_toggled(self):
        self.settings["perfect"] = self.perfect_btn.isChecked()
        self._commit()

    # ---- kayıt şeridi ----
    def _rec_click(self, action: str):
        rb = getattr(self.controller, "rec_bar", None)
        if rb is None:
            return
        if action == "pause":
            rb.tray_toggle_pause()
        elif action == "stop":
            rb.tray_stop()
        elif action == "cancel":
            rb.tray_cancel()

    def set_recording(self, state: str, seconds: float = 0.0):
        """Kayıt durumunu ana penceredeki şeride yansıtır ('' / idle → şerit gizli)."""
        active = state in ("countdown", "recording", "paused", "stopping")
        self.rec_wrap.setVisible(active)
        if not active:
            return
        t = int(seconds)
        self.rec_title.setText({"countdown": "Başlıyor…", "recording": "Kaydediliyor",
                                "paused": "Duraklatıldı", "stopping": "Dosya hazırlanıyor…"}.get(state, "Kayıt"))
        self.rec_time_lbl.setText(f"{t // 60}:{t % 60:02d}")
        col = {"countdown": "#ffb900", "paused": "#ffb900", "stopping": "#ffb900"}.get(state, "#e81123")
        self.rec_dot.setStyleSheet(f"color: {col}; font-size: 14px;")
        self.rec_pause_btn.setVisible(state in ("recording", "paused"))
        self.rec_pause_btn.setEnabled(state in ("recording", "paused"))
        self.rec_pause_btn.setText(" Devam et" if state == "paused" else " Duraklat")
        self.rec_pause_btn._icon_name = "play" if state == "paused" else "pause"
        self.rec_pause_btn.setIcon(icons.icon(self.rec_pause_btn._icon_name, theme.ICON, 18))
        self.rec_stop_btn.setEnabled(state != "stopping")
        self.rec_cancel_btn.setText(" Vazgeç" if state == "countdown" else " Sonlandır")

    def _new(self):
        """Yeni düğmesi: tıklama menüyü açar (aynı davranış düzenleyicide de var)."""
        self.new_btn.showMenu()

    def refresh_recent(self):
        self.recent_host.clear()
        shown = 0
        for p in self.settings.get("recent", []):
            path = Path(p)
            if path.exists() and shown < 6:
                tile = RecentTile(path)
                tile.clicked.connect(lambda _=False, pp=path: self.controller.open_file(pp))
                self.recent_host.add(tile)
                shown += 1
        if shown == 0:
            lbl = QLabel("Henüz ekran alıntısı yok — Yeni ile başlayın.")
            lbl.setProperty("dim", True)
            self.recent_host.add(lbl)
        self.recent_host._relayout()

    def recent_count(self) -> int:
        return sum(1 for w in self.recent_host._items if isinstance(w, RecentTile))

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)

    def closeEvent(self, ev):
        self.closed.emit(self)
        super().closeEvent(ev)
