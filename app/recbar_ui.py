#!/usr/bin/env python3
"""Kayıt denetim çubuğu penceresi — ayrı süreç (QT_QPA_PLATFORM=xcb / XWayland).

Neden ayrı süreç? GNOME Wayland'da bir pencerenin ekrandaki konumunu istemci
belirleyemez. Kayıt çubuğunu kaydedilen alanın DIŞINA yerleştirebilmek için
XWayland (xcb) platformunda konumu bizim belirlediğimiz saydam bir pencere gerekir.

Protokol (satır tabanlı JSON):
  stdin  ← {"state": "idle|countdown|recording|paused|stopping", "elapsed": 12.3}
           {"close": true}
  stdout → {"event": "geometry", "bar": [x,y,w,h], "record": [x,y,w,h]}
           {"event": "ready"}
           {"cmd": "start|pause|resume|stop|cancel"}

Tek başına da test edilebilir:  python -m app.recbar_ui --region x,y,w,h --screen x,y,w,h --mic 1
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PyQt6.QtCore import QObject, QPoint, Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import icons

GAP = 10
EDGE = 6
BAND = 16          # bant içi dikey pay

QSS = """
#pill { background-color: rgba(26, 26, 30, 245); border: 1px solid rgba(255, 255, 255, 40);
        border-radius: 16px; }
#dot { font-size: 15px; }
#title { color: #f3f3f3; font-size: 14px; font-weight: 700; }
#time { color: #ffffff; font-family: "DejaVu Sans Mono", "Ubuntu Mono", "Liberation Mono", monospace;
        font-size: 17px; font-weight: 700; }
#dims { color: #9d9d9d; font-size: 12px; }
#hint { color: #9d9d9d; font-size: 12px; }
QPushButton { color: #f2f2f2; background: rgba(255, 255, 255, 24); border: 1px solid rgba(255, 255, 255, 46);
              border-radius: 12px; padding: 5px 12px; font-size: 13px; font-weight: 600; }
QPushButton:hover { background: rgba(255, 255, 255, 44); }
QPushButton:pressed { background: rgba(255, 255, 255, 64); }
QPushButton:disabled { color: #7a7a7a; background: rgba(255, 255, 255, 10); border-color: rgba(255, 255, 255, 20); }
QPushButton#startbtn { background: #60cdff; color: #06121a; border: 1px solid #60cdff; padding: 6px 16px; }
QPushButton#startbtn:hover { background: #7ad6ff; }
QPushButton#pausebtn { background: rgba(255, 185, 0, 52); border: 1px solid rgba(255, 185, 0, 150); color: #ffd15c; }
QPushButton#pausebtn:hover { background: rgba(255, 185, 0, 92); }
QPushButton#stopbtn { background: #e81123; border: 1px solid #e81123; color: #ffffff; }
QPushButton#stopbtn:hover { background: #ff3542; }
QPushButton#cancelbtn { background: transparent; border: 1px solid rgba(255, 255, 255, 34); color: #d9d9d9; }
QPushButton#cancelbtn:hover { background: rgba(232, 17, 35, 60); border-color: #e81123; color: #ffffff; }
"""


def place_rects(region: tuple[int, int, int, int], screen: tuple[int, int, int, int],
                bw: int, bh: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """(çubuk dikdörtgeni, kayıt alanı) hesaplar.

    Çubuk kaydedilen bölgenin dışına sığıyorsa oraya konur (kayda girmez). Sığmıyorsa
    (ör. tam ekran) bölgenin altından ince bir bant ayrılır: kayıt alanı o kadar kısalır,
    çubuk bu boş bantta durur; böylece çubuk videoya girmez."""
    x, y, w, h = region
    sx, sy, sw, sh = screen
    lo, hi = sx + EDGE, sy + EDGE
    hi_x, hi_y = sx + sw - EDGE, sy + sh - EDGE

    def clamp_x(cx: int) -> int:
        return max(lo, min(cx, hi_x - bw))

    cands = [
        (clamp_x(x + (w - bw) // 2), y + h + GAP),          # alt
        (clamp_x(x + (w - bw) // 2), y - bh - GAP),         # üst
        (x + w + GAP, max(lo, min(y + (h - bh) // 2, hi_y - bh))),   # sağ
        (x - bw - GAP, max(lo, min(y + (h - bh) // 2, hi_y - bh))),  # sol
    ]
    for bx, by in cands:
        if bx >= lo and by >= lo and bx + bw <= hi_x and by + bh <= hi_y:
            return (bx, by, bw, bh), (x, y, w, h)
    band = bh + BAND
    if h - band >= 120:
        rec = (x, y, w, h - band)
        bx = clamp_x(x + (w - bw) // 2)
        by = y + h - band + (band - bh) // 2
        return (bx, by, bw, bh), rec
    return (clamp_x(x + (w - bw) // 2), y + h - bh - 6, bw, bh), (x, y, w, h)


class BarWindow(QWidget):
    """Saydam, her zaman üstte kayıt denetim çubuğu (Başlat / Duraklat / Durdur / Sonlandır)."""

    command = pyqtSignal(str)

    def __init__(self, region: tuple[int, int, int, int], screen: tuple[int, int, int, int],
                 mic_on: bool = False, in_process: bool = False):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("Ekran kaydı denetimi")
        self.region = tuple(region)
        self.screen = tuple(screen)
        self.in_process = in_process
        self.state = "idle"
        self._drag: QPoint | None = None
        self._mic_on = bool(mic_on)
        self.setStyleSheet(QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        pill = QFrame()
        pill.setObjectName("pill")
        outer.addWidget(pill)
        lay = QHBoxLayout(pill)
        lay.setContentsMargins(14, 8, 12, 8)
        lay.setSpacing(8)

        self.dot = QLabel("●")
        self.dot.setObjectName("dot")
        self.dot.setStyleSheet("color: #8a8a8a;")
        self.title = QLabel("Ekran kaydı")
        self.title.setObjectName("title")
        self.time_lbl = QLabel("0:00")
        self.time_lbl.setObjectName("time")
        self.time_lbl.setMinimumWidth(54)
        self.time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dims_lbl = QLabel(f"{region[2]}×{region[3]}")
        self.dims_lbl.setObjectName("dims")
        lay.addWidget(self.dot)
        lay.addWidget(self.title)
        lay.addWidget(self.time_lbl)
        lay.addWidget(self.dims_lbl)
        lay.addSpacing(4)
        self.hint_lbl = QLabel("")
        self.hint_lbl.setObjectName("hint")
        lay.addWidget(self.hint_lbl)

        self.mic_btn = QPushButton(" Mikrofon")
        self.mic_btn.setIcon(icons.icon("mic" if mic_on else "micoff"))
        self.mic_btn.setCheckable(True)
        self.mic_btn.setChecked(mic_on)
        self.mic_btn.setToolTip("Mikrofonu kayda ekle / çıkar")
        self.mic_btn.clicked.connect(self._mic_clicked)

        self.start_btn = QPushButton(" Başlat")
        self.start_btn.setObjectName("startbtn")
        self.start_btn.setIcon(icons.icon("play"))
        self.start_btn.setToolTip("Kaydı başlat (3-2-1 geri sayım)")
        self.start_btn.clicked.connect(lambda: self.command.emit("start"))

        self.pause_btn = QPushButton(" Duraklat")
        self.pause_btn.setObjectName("pausebtn")
        self.pause_btn.setIcon(icons.icon("pause"))
        self.pause_btn.setToolTip("Kaydı duraklat / devam et (kısayol: Ctrl+P)")
        self.pause_btn.clicked.connect(self._pause_clicked)

        self.stop_btn = QPushButton(" Durdur")
        self.stop_btn.setObjectName("stopbtn")
        self.stop_btn.setIcon(icons.icon("stop"))
        self.stop_btn.setToolTip("Kaydı durdur ve dosyayı kaydet (kısayol: Ctrl+Space)")
        self.stop_btn.clicked.connect(lambda: self.command.emit("stop"))

        self.cancel_btn = QPushButton(" Sonlandır")
        self.cancel_btn.setObjectName("cancelbtn")
        self.cancel_btn.setIcon(icons.icon("close"))
        self.cancel_btn.setToolTip("Kaydı iptal et — dosya oluşturulmaz (Esc)")
        self.cancel_btn.clicked.connect(lambda: self.command.emit("cancel"))

        for b in (self.mic_btn, self.start_btn, self.pause_btn, self.stop_btn, self.cancel_btn):
            lay.addWidget(b)

        self._apply_state("idle", 0.0)
        self.adjustSize()
        bw, bh = self.sizeHint().width(), self.sizeHint().height()
        self.bar_rect, self.record_rect = place_rects(self.region, self.screen, bw, bh)
        if tuple(self.record_rect) != tuple(self.region):
            # Tam ekran/çok büyük alan: çubuğa alt şerit ayrıldı → kayda girecek gerçek boyutu göster
            self.dims_lbl.setText(f"{self.record_rect[2]}×{self.record_rect[3]}")
            self.dims_lbl.setToolTip("Denetim çubuğu kayda girmesin diye alt şerit ayrıldı")
        self.resize(bw, bh)
        self.move(self.bar_rect[0], self.bar_rect[1])

    # -- durum ---------------------------------------------------------------
    def _mic_clicked(self):
        self._mic_on = self.mic_btn.isChecked()
        self.mic_btn.setIcon(icons.icon("mic" if self._mic_on else "micoff"))
        self.command.emit("mic:" + ("1" if self._mic_on else "0"))

    def _pause_clicked(self):
        self.command.emit("resume" if self.state == "paused" else "pause")

    def apply(self, msg: dict):
        """Ana süreçten gelen durum mesajı."""
        if msg.get("close"):
            self.close()
            return
        if "mic" in msg and self.state in ("idle", "countdown"):
            self._mic_on = bool(msg["mic"])
            self.mic_btn.setChecked(self._mic_on)
            self.mic_btn.setIcon(icons.icon("mic" if self._mic_on else "micoff"))
        self._apply_state(msg.get("state", self.state), float(msg.get("elapsed", 0.0)))

    def _apply_state(self, state: str, elapsed: float):
        self.state = state
        col = {"idle": "#8a8a8a", "countdown": "#ffb900", "recording": "#e81123",
               "paused": "#ffb900", "stopping": "#ffb900"}.get(state, "#8a8a8a")
        self.dot.setStyleSheet(f"color: {col};")
        t = int(elapsed)
        if state == "countdown":
            self.title.setText("Başlıyor…")
            self.time_lbl.setText(f"{max(1, 3 - t)}")
        else:
            self.title.setText({"idle": "Ekran kaydı", "recording": "Kaydediliyor",
                                "paused": "Duraklatıldı", "stopping": "Dosya hazırlanıyor…"}.get(state, "Kayıt"))
            self.time_lbl.setText(f"{t // 60}:{t % 60:02d}")
        self.hint_lbl.setText({"idle": "hazır", "paused": "kayıt duraklatıldı"}.get(state, ""))
        self.start_btn.setVisible(state == "idle")
        self.mic_btn.setVisible(state in ("idle", "countdown"))
        self.mic_btn.setEnabled(state in ("idle", "countdown"))
        self.pause_btn.setVisible(state in ("recording", "paused"))
        self.pause_btn.setEnabled(state in ("recording", "paused"))
        if state == "paused":
            self.pause_btn.setText(" Devam et")
            self.pause_btn.setIcon(icons.icon("play"))
        else:
            self.pause_btn.setText(" Duraklat")
            self.pause_btn.setIcon(icons.icon("pause"))
        self.stop_btn.setVisible(state in ("countdown", "recording", "paused", "stopping"))
        self.stop_btn.setEnabled(state in ("countdown", "recording", "paused"))
        self.cancel_btn.setText(" Vazgeç" if state in ("idle", "countdown") else " Sonlandır")
        self.cancel_btn.setToolTip("Kaydı iptal et — dosya oluşturulmaz (Esc)")
        self.adjustSize()

    # -- fare: çubuk sürüklenebilir -------------------------------------------
    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._drag is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._drag = None
        super().mouseReleaseEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.command.emit("stop" if self.state in ("recording", "paused") else "cancel")
        elif ev.key() == Qt.Key.Key_Space and self.state in ("recording", "paused"):
            self._pause_clicked()
        elif ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.state == "idle":
            self.command.emit("start")
        else:
            super().keyPressEvent(ev)


class _Bridge(QObject):
    msg = pyqtSignal(dict)


class _StdinReader(QThread):
    line = pyqtSignal(str)

    def run(self):
        try:
            for raw in sys.stdin:
                raw = raw.strip()
                if raw:
                    self.line.emit(raw)
        except Exception:  # noqa: BLE001
            pass


def _parse_rect(text: str) -> tuple[int, int, int, int]:
    x, y, w, h = (int(float(v)) for v in text.split(","))
    return (x, y, w, h)


def main(argv: list[str]) -> int:
    app = QApplication(sys.argv[:1])
    region = _parse_rect(argv[argv.index("--region") + 1])
    screen = _parse_rect(argv[argv.index("--screen") + 1])
    mic = argv[argv.index("--mic") + 1] == "1" if "--mic" in argv else False
    w = BarWindow(region, screen, mic)
    bridge = _Bridge()
    bridge.msg.connect(w.apply)

    def on_cmd(c: str):
        if c.startswith("mic:"):
            w.apply({"mic": c.endswith("1")})
            return
        print(json.dumps({"cmd": c}), flush=True)

    w.command.connect(on_cmd)
    w.show()
    w.raise_()
    geo = {"event": "geometry", "bar": list(w.bar_rect), "record": list(w.record_rect),
           "transparent": True}
    print(json.dumps(geo), flush=True)
    print(json.dumps({"event": "ready"}), flush=True)

    rd = _StdinReader()
    rd.line.connect(lambda raw: bridge.msg.emit(json.loads(raw)))
    rd.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
