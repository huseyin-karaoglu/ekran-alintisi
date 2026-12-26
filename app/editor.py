"""Düzenleyici pencere: araç çubuğu, tuval, metin eylemleri paneli, kaydetme/paylaşma."""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.parse import quote

from PyQt6.QtCore import QPoint, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QAction, QColor, QDesktopServices, QFont, QIcon, QImage,
                         QKeySequence, QPainter, QShortcut)
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QFrame, QHBoxLayout,
                             QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow,
                             QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSizeGrip,
                             QSlider, QToolButton, QVBoxLayout, QWidget)

from . import actions, fileio, icons, shortcuts, shortcuts_ui, theme, visualsearch
from .annotate import Doc, SHAPE_KINDS
from .canvas import CanvasWidget
from .capture import qimage_to_rgb
from .config import MODE_LABELS, MODE_ORDER, timestamp_name, unique_path
from .ocr import OcrWorker
from .widgets import (ColorSizeMenu, FramelessResizer, ShapeEmojiMenu, push_button,
                      retheme_tree, tool_button, vline)


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setFixedHeight(38)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 6, 0)
        lay.setSpacing(6)
        ic = QToolButton()
        ic.setIcon(icons.app_icon())
        ic.setIconSize(QSize(18, 18))
        ic.setAutoRaise(True)
        ic.setStyleSheet("QToolButton { border: none; background: transparent; }")
        ic.setToolTip("Uygulama menüsü")
        ic.clicked.connect(self._icon_menu)
        ic.setVisible(hasattr(window, "build_app_menu"))
        self.icon_btn = ic
        lay.addWidget(ic)
        self.title = QLabel("Ekran alıntısı")
        self.title.setStyleSheet("font-weight: 600;")
        lay.addWidget(self.title)
        lay.addStretch(1)
        self.btn_min = tool_button("min", "Simge durumuna küçült", size=16)
        self.btn_max = tool_button("max", "Ekranı kapla", size=14)
        self.btn_close = tool_button("close", "Kapat", size=16)
        for b in (self.btn_min, self.btn_max, self.btn_close):
            lay.addWidget(b)
        self.btn_min.clicked.connect(window.showMinimized)
        self.btn_max.clicked.connect(self._toggle_max)
        self.btn_close.clicked.connect(window.close)

    def _icon_menu(self):
        """Başlık çubuğundaki uygulama simgesine tıklayınca pencere menüsü açılır."""
        fn = getattr(self.window, "build_app_menu", None)
        if fn is None:
            return
        m = fn()
        if m is None:
            return
        m.exec(self.icon_btn.mapToGlobal(self.icon_btn.rect().bottomLeft()))

    def _toggle_max(self):
        if self.window.isMaximized():
            self.window.showNormal()
        else:
            self.window.showMaximized()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            wh = self.window.windowHandle()
            if wh:
                wh.startSystemMove()
            ev.accept()

    def mouseDoubleClickEvent(self, ev):
        self._toggle_max()


# Çalışan OCR iş parçacıkları: bitene kadar güçlü referans (Qt aksi hâlde "Destroyed while running" der)
_LIVE_WORKERS: set = set()


class EditorWindow(QMainWindow):
    closed = pyqtSignal(object)
    visualDone = pyqtSignal(str, str, str)      # görsel arama sonucu (iş parçacığından GUI'ye)

    def __init__(self, controller, settings, doc: Doc, *, saved_path: str | None = None,
                 title: str = "Ekran alıntısı"):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.controller = controller
        self.settings = settings
        self.doc = doc
        self.saved_path: Path | None = Path(saved_path) if saved_path else None
        self.setWindowTitle(title)
        self.resize(1220, 780)
        self.setMinimumSize(760, 480)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.canvas = CanvasWidget(doc)
        self.canvas.pen = {"color": settings["pen_color"], "size": int(settings["pen_size"])}
        self.canvas.hl = {"color": settings["hl_color"], "size": int(settings["hl_size"])}
        self.canvas.shape = {"kind": "rect", "color": settings["shape_color"],
                             "size": int(settings["shape_size"]), "fill": bool(settings["shape_fill"])}
        self.canvas.emoji["size"] = int(settings["emoji_size"])
        self.canvas.docChanged.connect(self._on_doc_changed)
        self.canvas.zoomChanged.connect(self._on_zoom)
        self.canvas.cropFinished.connect(self._on_crop_finished)

        self.titlebar = TitleBar(self)
        self.titlebar.title.setText(title)
        v.addWidget(self.titlebar)
        v.addWidget(self._build_toolbar())

        body = QHBoxLayout()
        body.setContentsMargins(12, 10, 12, 0)
        body.setSpacing(10)
        holder = QFrame()
        holder.setObjectName("editorHolder")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(1, 1, 1, 1)
        hl.addWidget(self.canvas)
        body.addWidget(holder, 1)
        body.addWidget(self._build_ocr_panel())
        v.addLayout(body, 1)
        v.addWidget(self._build_status())

        self._ocr_worker: OcrWorker | None = None
        self._ocr_result: dict | None = None
        self._last_tool_click = ""
        self._install_shortcuts()
        self.visualDone.connect(self._visual_search_done)
        # Araç çubuğu sıkışırsa yazılar kesilmesin: en küçük genişlik yerleşimin gerektirdiği kadar
        self.setMinimumSize(max(760, self.minimumSizeHint().width()), 480)
        self._resizer = FramelessResizer(self)      # kenar/köşe fare tutamaçları
        self.titlebar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.titlebar.customContextMenuRequested.connect(
            lambda pos: self.app_menu.exec(self.titlebar.mapToGlobal(pos)))
        QTimer.singleShot(0, self.canvas.fit)
        self._on_doc_changed()
        if saved_path is None:
            self._autosave()
        else:
            self._update_saved_label()

    # ------------------------------------------------------------------ araç çubuğu
    def _build_toolbar(self) -> QWidget:
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(12, 6, 12, 0)
        bar = QFrame()
        bar.setProperty("bar", True)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(3)

        self.new_btn = push_button(" Yeni", "new", accent=True)
        self.new_btn.setIconSize(QSize(16, 16))
        actions.apply_new_button(self.new_btn, self.controller, self.settings)
        self.new_btn.setToolTip("Yeni yakalama: alıntı türünü seçin")
        lay.addWidget(self.new_btn)
        lay.addWidget(vline())

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_btns: dict[str, QToolButton] = {}
        for name, ic, tip, lbl in (("pen", "pen", "Kalem", ""),
                                   ("highlighter", "highlighter", "Vurgulayıcı", ""),
                                   ("eraser", "eraser", "Silgi", ""),
                                   ("shapes", "shapes", "Şekiller ve emoji", ""),
                                   ("select", "select", "Seç ve taşı", ""),
                                   ("crop", "crop", "Kırp", "")):
            b = tool_button(ic, tip, checkable=True, text=lbl, size=24)
            b.clicked.connect(lambda _=False, n=name: self._on_tool_click(n))
            self.tool_group.addButton(b)
            self.tool_btns[name] = b
            lay.addWidget(b)
        self.tool_btns["pen"].setChecked(True)
        lay.addWidget(vline())

        self.ocr_btn = tool_button("scan", "Metin eylemleri (OCR)", checkable=True, text="", size=24)
        self.ocr_btn.clicked.connect(self._toggle_ocr_panel)
        lay.addWidget(self.ocr_btn)
        sc_tip = lambda sid: shortcuts.seq(self.settings, sid)
        self.undo_btn = tool_button("undo", "Geri al", shortcut=sc_tip("undo") or None)
        self.redo_btn = tool_button("redo", "Yinele", shortcut=sc_tip("redo") or None)
        self.undo_btn.clicked.connect(self._undo)
        self.redo_btn.clicked.connect(self._redo)
        lay.addWidget(self.undo_btn)
        lay.addWidget(self.redo_btn)
        self._tip_buttons = {self.undo_btn: "undo", self.redo_btn: "redo"}
        lay.addStretch(1)

        self.share_btn = tool_button("share", "Paylaş")
        self.share_btn.clicked.connect(self._share_menu)
        self.crop_ok_btn = push_button(" Kırpmayı uygula", "check", accent=True)
        self.crop_ok_btn.setVisible(False)
        self.crop_ok_btn.clicked.connect(self.canvas.apply_crop)
        self.crop_cancel_btn = tool_button("close", "Kırpmayı iptal et", shortcut=sc_tip("escape") or None)
        self.crop_cancel_btn.setVisible(False)
        self.crop_cancel_btn.clicked.connect(self.canvas.cancel_crop)
        lay.addWidget(self.crop_cancel_btn)
        lay.addWidget(self.crop_ok_btn)

        self.lens_btn = tool_button("lens", "Görselden ara (Google Lens · Yandex · Bing · DuckDuckGo)",
                                    text=" Görsel ara")
        self.lens_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.lens_btn.setMenu(self._build_visual_menu())
        lay.addWidget(self.lens_btn)
        self.copy_btn = push_button(" Kopyala", "copy", flat=True, tip="Panoya kopyala  (Ctrl+C)")
        self.copy_btn.clicked.connect(self._copy)
        self.saveas_btn = tool_button("saveas", "Farklı kaydet", text=" Farklı kaydet",
                                      shortcut=sc_tip("save_as") or None)
        self.saveas_btn.clicked.connect(self._save_as)
        self.save_btn = push_button(" Kaydet", "save", accent=True, tip="Kaydet  (Ctrl+S)")
        self.save_btn.clicked.connect(self._save)
        lay.addWidget(self.copy_btn)
        lay.addWidget(self.saveas_btn)
        lay.addWidget(self.save_btn)
        # "Diğer seçenekler" taşma düğmesi kaldırıldı: aynı menü başlık çubuğundaki uygulama
        # simgesine tıklayınca ve araç çubuğu/başlık çubuğu sağ tık menüsünde açılır.
        self.app_menu = self._build_more_menu()
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(
            lambda pos: self.app_menu.exec(bar.mapToGlobal(pos)))
        wrap.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        wrap.customContextMenuRequested.connect(
            lambda pos: self.app_menu.exec(wrap.mapToGlobal(pos)))
        wl.addWidget(bar)
        return wrap

    def build_app_menu(self):
        """Başlık çubuğu simgesi / sağ tık için menü (her açılışta taze)."""
        self.app_menu = self._build_more_menu()
        return self.app_menu

    def _build_more_menu(self):
        m = QMenu(self)
        m.addMenu(self._build_share_menu())
        m.addSeparator()
        m.addAction(icons.icon("rotate"), "Sağa döndür", lambda: self._rotate(True))
        m.addAction(icons.icon("rotate_l"), "Sola döndür", lambda: self._rotate(False))
        m.addSeparator()
        m.addAction(icons.icon("table"), "HTML olarak kaydet (kaynak URL ile)…", self._save_html_prompt)
        m.addAction(icons.icon("print"), "Yazdır…", self._print)
        m.addAction(icons.icon("external"), "Harici düzenleyicide aç", self._open_external)
        m.addAction(icons.icon("folder"), "Kaydedildiği klasörü aç", self._open_folder)
        m.addSeparator()
        m.addAction(icons.icon("settings"), "Ayarlar", lambda: self.controller.open_settings(self))
        m.addMenu(shortcuts_ui.build_menu(m, self.settings, self._edit_shortcuts))
        return m

    # ------------------------------------------------------------------ OCR paneli
    def _build_ocr_panel(self) -> QWidget:
        self.ocr_panel = QFrame()
        self.ocr_panel.setProperty("panel", True)
        self.ocr_panel.setFixedWidth(330)
        self.ocr_panel.setVisible(False)
        lay = QVBoxLayout(self.ocr_panel)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("Metin eylemleri")
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        head.addWidget(title)
        head.addStretch(1)
        close = tool_button("close", "Paneli kapat", size=16)
        close.clicked.connect(lambda: self.ocr_btn.setChecked(False) or self._toggle_ocr_panel(False))
        head.addWidget(close)
        lay.addLayout(head)
        self.ocr_status = QLabel("OCR cihazınızda çalışır.")
        self.ocr_status.setProperty("dim", True)
        self.ocr_status.setWordWrap(True)
        lay.addWidget(self.ocr_status)
        self.ocr_text = QPlainTextEdit()
        self.ocr_text.setReadOnly(True)
        self.ocr_text.setPlaceholderText("Tanınan metin burada görünür.")
        self.ocr_text.setMinimumHeight(140)
        lay.addWidget(self.ocr_text, 1)
        self.btn_copy_all = push_button(" Tüm metni kopyala", "copy", flat=True)
        self.btn_copy_all.clicked.connect(self._ocr_copy_all)
        lay.addWidget(self.btn_copy_all)
        row = QHBoxLayout()
        self.btn_copy_table = push_button(" Tablo olarak kopyala", "table", flat=True)
        self.btn_copy_table.clicked.connect(self._ocr_copy_table)
        self.btn_redact = push_button(" Hızlı redaksiyon", "redact", flat=True)
        self.btn_redact.clicked.connect(self._ocr_redact)
        row.addWidget(self.btn_copy_table)
        row.addWidget(self.btn_redact)
        lay.addLayout(row)
        lbl = QLabel("Satırlar (vurgulamak için tıklayın)")
        lbl.setProperty("dim", True)
        lay.addWidget(lbl)
        self.ocr_lines = QListWidget()
        self.ocr_lines.itemClicked.connect(self._ocr_line_clicked)
        lay.addWidget(self.ocr_lines, 1)
        return self.ocr_panel

    # ------------------------------------------------------------------ durum çubuğu
    def _build_status(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(36)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(14, 0, 4, 0)
        lay.setSpacing(8)
        self.dims_lbl = QLabel("")
        self.dims_lbl.setProperty("dim", True)
        lay.addWidget(self.dims_lbl)
        self.status_lbl = QLabel("")
        self.status_lbl.setProperty("dim", True)
        self.status_lbl.setMinimumWidth(0)
        self._status_full = ""
        lay.addWidget(self.status_lbl, 1)
        lay.addStretch(1)
        zout = tool_button("zoomout", "Uzaklaştır", size=18)
        zin = tool_button("zoomin", "Yakınlaştır", size=18)
        self.zoom_lbl = QLabel("100%")
        self.zoom_lbl.setFixedWidth(46)
        self.zoom_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(10, 400)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setFixedWidth(130)
        self.zoom_slider.valueChanged.connect(lambda v: self.canvas.set_zoom(v / 100.0))
        zout.clicked.connect(lambda: self.canvas.zoom_step(1 / 1.25))
        zin.clicked.connect(lambda: self.canvas.zoom_step(1.25))
        fit_btn = push_button("Sığdır", flat=True, tip="Pencereye sığdır  (Ctrl+0)")
        fit_btn.clicked.connect(self.canvas.fit)
        for x in (zout, self.zoom_slider, zin, self.zoom_lbl, fit_btn):
            lay.addWidget(x)
        lay.addWidget(QSizeGrip(w))
        return w

    # ------------------------------------------------------------------ kısayollar
    def _install_shortcuts(self):
        """Kısayolları ayardaki (değiştirilebilir) tuş dizileriyle kurar; boş dizi = kapalı."""
        for s in getattr(self, "_shortcuts", []):
            try:
                s.setEnabled(False)
                s.deleteLater()
            except RuntimeError:
                pass
        self._shortcuts: list[QShortcut] = []

        def sc(sid, fn):
            seq = shortcuts.seq(self.settings, sid)
            if not seq:
                return
            s = QShortcut(QKeySequence(seq), self)
            s.setContext(Qt.ShortcutContext.WindowShortcut)
            s.activated.connect(fn)
            self._shortcuts.append(s)

        sc("copy", self._copy)
        sc("save", self._save)
        sc("save_as", self._save_as)
        sc("undo", self._undo)
        sc("redo", self._redo)
        sc("redo_alt", self._redo)
        sc("new_snip", lambda: self.controller.run_snip(mode=self.settings["mode"]))
        sc("fit", self.canvas.fit)
        sc("zoom_100", lambda: self.canvas.set_zoom(1.0))
        sc("zoom_in", lambda: self.canvas.zoom_step(1.25))
        sc("zoom_out", lambda: self.canvas.zoom_step(1 / 1.25))
        sc("delete", self._delete_selected)
        sc("escape", self._on_escape)
        sc("shortcuts_help", self._show_shortcuts)
        self._update_shortcut_tips()

    def _update_shortcut_tips(self):
        """Düğme ipuçlarındaki kısayol metinlerini güncel tuş dizileriyle tazeler."""
        for w, sid in getattr(self, "_tip_buttons", {}).items():
            base = w.accessibleName()
            seq = shortcuts.seq(self.settings, sid)
            w.setToolTip(f"{base}  ({seq})" if seq else base)

    def refresh_shortcuts(self):
        """Ayarlardan sonra kısayolları yeniden kurar (menü + QShortcut + ipuçları)."""
        self._install_shortcuts()
        self._update_shortcut_tips()
        self.app_menu = self._build_more_menu()

    def _edit_shortcuts(self, focus_id: str | None = None):
        from . import shortcuts_ui
        shortcuts_ui.open_dialog(self.settings, self, focus_id=focus_id,
                                 on_changed=self.refresh_shortcuts)

    # ------------------------------------------------------------------ araçlar
    def _on_tool_click(self, name: str):
        again = self._last_tool_click == name and self.canvas.tool == name
        self._last_tool_click = name
        self.tool_btns[name].setChecked(True)
        self.canvas.set_tool(name)
        if name == "crop":
            self.crop_ok_btn.setVisible(True)
            self.crop_cancel_btn.setVisible(True)
            self.status_lbl.setText("Kırpma: tutamaçları sürükleyin · Enter uygula · Esc iptal")
        else:
            self.crop_ok_btn.setVisible(False)
            self.crop_cancel_btn.setVisible(False)
        btn = self.tool_btns[name]
        pos = btn.mapToGlobal(QPoint(0, btn.height() + 6))
        if name == "pen" and again:
            m = ColorSizeMenu(self.canvas.pen["color"], self.canvas.pen["size"], size_range=(1, 40), title="Kalem rengi", parent=self)
            m.colorChanged.connect(lambda c: (self.canvas.pen.update(color=c), self.settings.update(pen_color=c, pen_size=self.canvas.pen["size"]), self.settings.save()))
            m.sizeChanged.connect(lambda s: (self.canvas.pen.update(size=s), self.settings.update(pen_size=s), self.settings.save()))
            m.exec(pos)
        elif name == "highlighter" and again:
            m = ColorSizeMenu(self.canvas.hl["color"], self.canvas.hl["size"], size_range=(6, 60), title="Vurgulayıcı rengi", parent=self)
            m.colorChanged.connect(lambda c: (self.canvas.hl.update(color=c), self.settings.update(hl_color=c), self.settings.save()))
            m.sizeChanged.connect(lambda s: (self.canvas.hl.update(size=s), self.settings.update(hl_size=s), self.settings.save()))
            m.exec(pos)
        elif name == "shapes":
            m = ShapeEmojiMenu(self, self.canvas.shape["color"], self.canvas.shape["size"], self.canvas.shape["fill"])
            m.colorPicked.connect(lambda c: (self.canvas.shape.update(color=c), self.settings.update(shape_color=c), self.settings.save()))
            m.sizeChanged.connect(lambda s: (self.canvas.shape.update(size=s), self.settings.update(shape_size=s), self.settings.save()))
            m.shapePicked.connect(self._pick_shape)
            m.emojiPicked.connect(self._pick_emoji)
            m.exec(pos)

    def _pick_shape(self, kind: str):
        self.canvas.shape["kind"] = kind
        self.canvas.emoji["ch"] = None
        self.canvas.set_tool("shapes")
        self.status_lbl.setText(f"Şekil: {dict(SHAPE_KINDS).get(kind, kind)} — sürükleyerek çizin")

    def _pick_emoji(self, ch: str):
        self.canvas.emoji["ch"] = ch
        self.canvas.set_tool("shapes")
        self.status_lbl.setText(f"Emoji: {ch} — yerleştirmek için tıklayın")

    def _on_doc_changed(self):
        self._update_undo_buttons()
        self.dims_lbl.setText(f"{self.doc.image.width()} × {self.doc.image.height()}")

    def _on_zoom(self, scale: float):
        pct = int(round(scale * 100))
        self.zoom_lbl.setText(f"{pct}%")
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(max(10, min(400, pct)))
        self.zoom_slider.blockSignals(False)

    def _on_crop_finished(self, applied: bool):
        self.crop_ok_btn.setVisible(False)
        self.crop_cancel_btn.setVisible(False)
        if applied:
            self.tool_btns["select"].setChecked(True)
            self._last_tool_click = "select"
            self.status_lbl.setText("Kırpıldı")
            self._on_doc_changed()
            if self.settings["auto_save"] and self.saved_path:
                try:
                    fileio.save_snapshot(self.doc, self.saved_path)
                except OSError:
                    pass

    def _update_undo_buttons(self):
        self.undo_btn.setEnabled(self.doc.can_undo)
        self.redo_btn.setEnabled(self.doc.can_redo)

    def _undo(self):
        if self._focused_text_widget():
            self._focused_text_widget().undo()
            return
        if self.doc.undo():
            self.canvas.update()
            self._update_undo_buttons()
            self._on_doc_changed()

    def _redo(self):
        if self._focused_text_widget():
            self._focused_text_widget().redo()
            return
        if self.doc.redo():
            self.canvas.update()
            self._update_undo_buttons()
            self._on_doc_changed()

    def _focused_text_widget(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QPlainTextEdit) and fw is self.ocr_text:
            return fw
        return None

    def _delete_selected(self):
        idx = self.canvas._selected
        if 0 <= idx < len(self.doc.items):
            self.doc.push_undo()
            del self.doc.items[idx]
            self.canvas._selected = -1
            self.canvas.update()
            self._on_doc_changed()

    def _on_escape(self):
        if self.canvas.crop_mode:
            self.canvas.cancel_crop()
            return
        if self.ocr_panel.isVisible():
            if self.canvas.ocr_highlight:
                self.canvas.ocr_highlight = None
                self.canvas.update()
        self.canvas._selected = -1
        self.canvas.update()

    # ------------------------------------------------------------------ kopyala / kaydet
    def _copy(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, QPlainTextEdit) and fw is self.ocr_text and fw.textCursor().hasSelection():
            fw.copy()
            self.set_status("Seçili metin panoya kopyalandı")
            return
        fileio.copy_image(self.doc.render())
        self.set_status("Ekran alıntısı panoya kopyalandı")

    def _autosave(self):
        if self.saved_path or not self.settings["auto_save"]:
            return
        try:
            path = unique_path(self.settings.snips_dir(), timestamp_name(str(self.settings.get("name_prefix", "") or "").strip(), ".png"))
            fileio.save_snapshot(self.doc, path, html_add_url=self.settings["html_add_url"],
                                 url=fileio.active_window_url())
            self.saved_path = path
            self.settings.add_recent(str(path))
            self._update_saved_label()
        except Exception as exc:  # noqa: BLE001
            self.set_status(f"Otomatik kaydetme başarısız: {exc}")

    def _update_saved_label(self):
        if self.saved_path:
            self.titlebar.title.setText(self.saved_path.name)
            self.setWindowTitle(self.saved_path.name)
            self.status_lbl.setText(f"Kaydedildi: {self.saved_path}")

    def set_status(self, msg: str, timeout: int = 6000):
        self._status_full = msg
        self._paint_status()
        if timeout:
            QTimer.singleShot(timeout, self._restore_status)

    def _paint_status(self):
        """Durum metnini pencere genişliğine sığdırır (ortadan kısaltır; tam metin ipucunda)."""
        txt = self._status_full
        w = max(120, self.status_lbl.width() - 4)
        shown = self.status_lbl.fontMetrics().elidedText(txt, Qt.TextElideMode.ElideMiddle, w)
        if shown != self.status_lbl.text():
            self.status_lbl.setText(shown)
        self.status_lbl.setToolTip(txt)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "_status_full"):
            self._paint_status()

    def _restore_status(self):
        if self.saved_path and Path(self.saved_path).exists():
            self.set_status(f"Kaydedildi: {self.saved_path}", timeout=0)
        else:
            self.set_status("", timeout=0)

    def _save(self):
        if self.saved_path is None:
            return self._save_as()
        try:
            fileio.save_snapshot(self.doc, self.saved_path, html_add_url=self.settings["html_add_url"])
            self.settings.add_recent(str(self.saved_path))
            self.set_status(f"Kaydedildi: {self.saved_path}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Kaydedilemedi", str(exc))

    def _save_as(self):
        d = self.saved_path.parent if self.saved_path else self.settings.snips_dir()
        name = self.saved_path.name if self.saved_path else timestamp_name(str(self.settings.get("name_prefix", "") or "").strip(), ".png")
        path, flt = fileio.save_dialog(self, "Ekran alıntısı olarak kaydet", d / name,
                                       self.settings.get("save_filter") or None)
        if path is None:
            return
        if flt:
            self.settings["save_filter"] = flt
        try:
            url = None
            if path.suffix.lower() in (".html", ".htm") or self.settings["html_add_url"]:
                url = fileio.active_window_url()
            fileio.save_snapshot(self.doc, path, url=url, html_add_url=self.settings["html_add_url"])
            self.saved_path = Path(path)
            self.settings.add_recent(path)
            self.settings["save_filter"] = flt or self.settings.get("save_filter", "")
            self.settings.save()
            self._update_saved_label()
            self.set_status(f"Kaydedildi: {path}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Kaydedilemedi", str(exc))

    def _save_html_prompt(self):
        url, ok = QInputDialog.getText(self, "HTML olarak kaydet",
                                       "Kaynak URL (isteğe bağlı):", text="")
        if not ok:
            return
        path, flt = fileio.save_dialog(self, "HTML olarak kaydet",
                                       (self.saved_path.parent if self.saved_path
                                        else self.settings.snips_dir()) /
                                       timestamp_name(str(self.settings.get("name_prefix", "") or "").strip(), ".html"),
                                       fileio.FILTER_HTML)
        if path is None:
            return
        if flt:
            self.settings["save_filter"] = flt
            self.settings.save()
        try:
            fileio.save_snapshot(self.doc, path, url=url.strip() or None, html_add_url=bool(url.strip()))
            self.set_status(f"HTML kaydedildi: {path}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Kaydedilemedi", str(exc))

    # ------------------------------------------------------------------ paylaş
    def _share_menu(self):
        m = self._build_share_menu()
        m.exec(self.share_btn.mapToGlobal(QPoint(0, self.share_btn.height() + 6)))

    def _build_share_menu(self) -> QMenu:
        m = QMenu(self)
        m.setTitle("Paylaş")
        m.setIcon(icons.icon("share"))
        info = m.addAction("Görüntü panoya kopyalanır; hedefte yapıştırın")
        info.setEnabled(False)
        m.addSeparator()
        m.addAction(icons.icon("copy"), "Panoya kopyala", self._copy)

        def send_email():
            tmp = fileio.temp_png(self.doc)
            self._copy()
            url = QUrl("mailto:")
            if shutil.which("xdg-email"):
                subprocess.Popen(["xdg-email", "--attach", str(tmp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                QDesktopServices.openUrl(url)
            self.set_status("E-posta oluşturuldu; görüntü panoda")

        m.addAction(icons.icon("share"), "E-posta ile gönder", send_email)
        m.addAction("Telegram'da paylaş", lambda: self._share_to("https://web.telegram.org/k/"))
        m.addAction("WhatsApp'ta paylaş", lambda: self._share_to("https://web.whatsapp.com/"))
        m.addAction("X'te paylaş", lambda: self._share_to("https://x.com/compose/post"))
        return m

    def _share_to(self, url: str):
        self._copy()
        fileio.open_url(url)
        self.set_status("Görüntü panoda; hedefte Ctrl+V ile yapıştırın")

    # ------------------------------------------------------------------ görsel arama
    def _build_visual_menu(self):
        m = QMenu(self)
        for code, label, ic in visualsearch.ENGINES:
            m.addAction(icons.icon(ic), label, lambda _=False, c=code: self._visual_search(c))
        self._visual_menu = m
        return m

    def _visual_search(self, engine: str = "google"):
        names = {c: lbl for c, lbl, _ in visualsearch.ENGINES}
        self.set_status(f"{names.get(engine, engine)} görsel arama başlatılıyor…")

        def work():
            try:
                png = fileio.temp_png(self.doc).read_bytes()
                mode, url, note = visualsearch.lookup(engine, png)
            except Exception as exc:  # noqa: BLE001
                mode, url, note = "error", "", f"Görsel arama başlatılamadı: {exc}"
            self.visualDone.emit(mode, url, note)      # Qt sinyali: kuyruklanıp GUI iş parçacığında çalışır

        threading.Thread(target=work, daemon=True).start()

    def _visual_search_done(self, mode: str, url: str, note: str):
        if mode == "error":
            self.set_status(note)
            return
        if mode == "paste":
            fileio.copy_image(self.doc.render())
        fileio.open_url(url)
        self.set_status(note)

    # ------------------------------------------------------------------ diğer
    def _rotate(self, cw: bool):
        self.doc.rotate(cw)
        self.canvas.fit()
        self.canvas.update()
        self._on_doc_changed()
        self.set_status("Döndürüldü")

    def _print(self):
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        dlg = QPrintDialog(printer, self)
        if dlg.exec() != QPrintDialog.DialogCode.Accepted:
            return
        img = self.doc.flattened(QColor("#ffffff"))
        p = QPainter(printer)
        page = p.viewport()
        s = min(page.width() / img.width(), page.height() / img.height())
        p.drawImage(int((page.width() - img.width() * s) / 2), int((page.height() - img.height() * s) / 2),
                    img.scaled(int(img.width() * s), int(img.height() * s), Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation))
        p.end()
        self.set_status("Yazdırma gönderildi")

    def _open_external(self):
        tmp = fileio.temp_png(self.doc)
        fileio.open_external(tmp)
        self.set_status("Harici düzenleyicide açıldı")

    def _open_folder(self):
        if self.saved_path:
            fileio.show_in_folder(self.saved_path)
        else:
            fileio.open_external(self.settings.snips_dir())

    def _show_shortcuts(self):
        """F1 / menü: kısayolları yazılı gösteren ve düzenlenebilir pencereyi açar."""
        shortcuts_ui.open_dialog(self.settings, self, focus_id=None,
                                 on_changed=self.refresh_shortcuts)

    # ------------------------------------------------------------------ OCR işlemleri
    def _toggle_ocr_panel(self, checked=None):
        on = self.ocr_btn.isChecked() if checked is None else bool(checked)
        self.ocr_btn.setChecked(on)
        self.ocr_panel.setVisible(on)
        if on and self._ocr_result is None and self._ocr_worker is None:
            self._start_ocr()

    def _start_ocr(self):
        self.ocr_status.setText("Metin tanınıyor… (cihaz üstü OCR)")
        self.ocr_text.setPlainText("")
        self.ocr_lines.clear()
        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            return
        rgb = qimage_to_rgb(self.doc.render())
        worker = OcrWorker(rgb, self.settings.get("ocr_lang", "tr"))
        _LIVE_WORKERS.add(worker)
        worker.done.connect(self._ocr_done)
        worker.failed.connect(self._ocr_failed)

        def done():
            _LIVE_WORKERS.discard(worker)
            if self._ocr_worker is worker:
                self._ocr_worker = None

        worker.finished.connect(done)
        self._ocr_worker = worker
        worker.start()

    def _ocr_done(self, res: dict):
        self._ocr_result = res
        lines = res["lines"]
        if not lines:
            self.ocr_status.setText("Metin bulunamadı.")
        else:
            self.ocr_status.setText(f"{len(lines)} satır, {len(res['words'])} kelime tanındı (dil: {res['lang']}).")
        self.ocr_text.setPlainText(res["text"])
        self.ocr_lines.clear()
        for l in lines:
            it = QListWidgetItem(l["text"])
            it.setData(Qt.ItemDataRole.UserRole, l["box"])
            self.ocr_lines.addItem(it)
        self.canvas.ocr_boxes = [tuple(l["box"]) for l in lines]
        self.canvas.update()

    def _ocr_failed(self, msg: str):
        self.ocr_status.setText(f"OCR hatası: {msg}")

    def _ocr_copy_all(self):
        if not self._ocr_result or not self._ocr_result["text"]:
            self.set_status("Kopyalanacak metin yok")
            return
        fileio.copy_text(self._ocr_result["text"])
        self.set_status("Tüm metin panoya kopyalandı")

    def _ocr_copy_table(self):
        if not self._ocr_result or not self._ocr_result["table"]:
            self.set_status("Kopyalanacak tablo yok")
            return
        fileio.copy_text(self._ocr_result["table"])
        self.set_status("Tablo panoya kopyalandı (TSV — Excel/Word'e yapıştırın)")

    def _ocr_redact(self):
        if not self._ocr_result or not self._ocr_result["redactions"]:
            self.set_status("Gizlenecek e-posta veya telefon bulunamadı")
            return
        self.doc.push_undo()
        for (x0, y0, x1, y1) in self._ocr_result["redactions"]:
            self.doc.items.append({"type": "redact", "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                                   "color": "#000000"})
        self.canvas.update()
        self._on_doc_changed()
        n = len(self._ocr_result["redactions"])
        self.set_status(f"{n} e-posta/telefon kutusu gizlendi (geri alınabilir)")

    def _ocr_line_clicked(self, item: QListWidgetItem):
        box = item.data(Qt.ItemDataRole.UserRole)
        self.canvas.ocr_highlight = tuple(box) if box else None
        self.canvas.update()

    # ------------------------------------------------------------------ pencere
    def retheme(self):
        """Tema değişince ikonları ve çizilen yüzeyleri tazeler."""
        retheme_tree(self)
        self.app_menu = self._build_more_menu()
        self.canvas._checker = None
        self.canvas.update()
        self.update()

    def closeEvent(self, ev):
        # Çalışan OCR iş parçacığı _LIVE_WORKERS içinde tutulur; pencere kapansa da
        # kendiliğinden bitene kadar yok edilmez (Qt aksi hâlde süreci iptal eder).
        self._ocr_worker = None
        self.closed.emit(self)
        super().closeEvent(ev)
