"""Kısayol menüsü ve düzenleme penceresi (uygulama menüsündeki "Klavye kısayolları")."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel,
                             QMenu, QMessageBox, QPushButton, QScrollArea, QVBoxLayout,
                             QWidget)

from . import shortcuts, theme
from .widgets import push_button, tool_button


def _pretty(seq_text: str) -> str:
    """QKeySequence'in gösterim biçimi (Ctrl+Shift+S, Esc, Space...)."""
    return shortcuts.friendly(seq_text) or seq_text


def build_menu(parent, settings, on_edit) -> QMenu:
    """Kısayolları yazılı gösteren alt menü. Öğeye tıklamak o kısayolu düzenletir."""
    m = QMenu("Klavye kısayolları", parent)
    cur = shortcuts.current(settings)
    for _gid, gname, items in shortcuts.groups():
        sub = m.addMenu(gname)
        for sid, label, _default in items:
            s = cur.get(sid, "")
            act = sub.addAction(label)
            if s:
                act.setShortcut(QKeySequence(s))
                act.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            else:
                act.setText(f"{label}    (kapalı)")
            act.setShortcutVisibleInContextMenu(True)
            act.triggered.connect(lambda _=False, x=sid: on_edit(x))
        sub.setToolTipsVisible(True)
    m.addSeparator()
    m.addAction("Kısayolları düzenle…", lambda: on_edit(None))
    return m


class ShortcutsDialog(QDialog):
    """Kısayolları listeler; her biri QKeySequenceEdit ile değiştirilebilir."""

    def __init__(self, settings, parent=None, focus_id: str | None = None, on_changed=None):
        super().__init__(parent)
        self.settings = settings
        self._on_changed = on_changed
        self._edits: dict[str, QKeySequenceEdit] = {}
        self._defaults = shortcuts.defaults()
        self.setWindowTitle("Klavye kısayolları")
        self.setMinimumSize(560, 620)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        head = QLabel("Klavye kısayolları")
        head.setProperty("head", True)
        v.addWidget(head)
        info = QLabel("Bir kısayolu değiştirmek için alanına tıklayıp yeni tuş birleşimine basın. "
                      "Silmek için alanı seçip Backspace'e basın (kısayol kapanır).")
        info.setProperty("dim", True)
        info.setWordWrap(True)
        v.addWidget(info)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 8, 0)
        hv.setSpacing(4)
        cur = shortcuts.current(settings)
        for _gid, gname, items in shortcuts.groups():
            gl = QLabel(gname)
            gl.setStyleSheet(f"font-weight: 600; color: {theme.TEXT2}; padding-top: 10px;")
            hv.addWidget(gl)
            for sid, label, _default in items:
                row = QHBoxLayout()
                row.setSpacing(8)
                lbl = QLabel(label)
                lbl.setMinimumWidth(230)
                ed = QKeySequenceEdit()
                ed.setMaximumSequenceLength(1)
                try:
                    ed.setClearButtonEnabled(True)
                except AttributeError:
                    pass
                ed.setFixedWidth(190)
                ed.setKeySequence(QKeySequence(cur.get(sid, "") or ""))
                ed.setToolTip(f"{label} — yeni tuş birleşimine basın; boş bırakmak kısayolu kapatır")
                rb = tool_button("rotate_l", "Bu satırı varsayılana döndür", size=16)
                rb.clicked.connect(lambda _=False, x=sid: self._reset_row(x))
                row.addWidget(lbl)
                row.addStretch(1)
                row.addWidget(ed)
                row.addWidget(rb)
                hv.addLayout(row)
                self._edits[sid] = ed
        hv.addStretch(1)
        scroll.setWidget(holder)
        v.addWidget(scroll, 1)

        self.warn = QLabel("")
        self.warn.setStyleSheet(f"color: {theme.DANGER};")
        self.warn.setWordWrap(True)
        self.warn.setVisible(False)
        v.addWidget(self.warn)

        brow = QHBoxLayout()
        reset_all = push_button(" Varsayılanlara dön", "rotate_l", flat=True)
        reset_all.clicked.connect(self._reset_all)
        brow.addWidget(reset_all)
        brow.addStretch(1)
        cancel = QPushButton("İptal")
        cancel.clicked.connect(self.reject)
        ok = push_button(" Kaydet", "check", accent=True)
        ok.clicked.connect(self._apply)
        brow.addWidget(cancel)
        brow.addWidget(ok)
        v.addLayout(brow)

        if focus_id and focus_id in self._edits:
            self._edits[focus_id].setFocus()
        self.adjustSize()

    def _reset_row(self, sid: str):
        self._edits[sid].setKeySequence(QKeySequence(self._defaults.get(sid, "")))

    def _reset_all(self):
        for sid, ed in self._edits.items():
            ed.setKeySequence(QKeySequence(self._defaults.get(sid, "")))

    def values(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for sid, ed in self._edits.items():
            ks = ed.keySequence()
            s = ks.toString(QKeySequence.SequenceFormat.PortableText) if not ks.isEmpty() else ""
            out[sid] = shortcuts.friendly(s)
        return out

    def _apply(self):
        vals = self.values()
        dups = shortcuts.conflicts(vals)
        if dups:
            lines = []
            for k, names in dups[:4]:
                lines.append(f"• {_pretty(k)} → " + ", ".join(names))
            self.warn.setText("Çakışan kısayollar var — kaydetmeden önce birini değiştirin:\n" + "\n".join(lines))
            self.warn.setVisible(True)
            return
        sys_before = {sid: shortcuts.seq(self.settings, sid) for sid in vals if sid.startswith("sys_")}
        shortcuts.save(self.settings, vals)
        self.settings.save()
        if any(shortcuts.seq(self.settings, sid) != s for sid, s in sys_before.items()):
            try:                              # sistem kısayolları değişti → GNOME'a uygula
                from . import hotkeys
                hotkeys.apply(self.settings)
            except Exception:  # noqa: BLE001
                pass
        if self._on_changed is not None:
            try:
                self._on_changed()
            except Exception:  # noqa: BLE001
                pass
        self.accept()


def open_dialog(settings, parent=None, focus_id=None, on_changed=None):
    dlg = ShortcutsDialog(settings, parent, focus_id=focus_id, on_changed=on_changed)
    return dlg.exec()
