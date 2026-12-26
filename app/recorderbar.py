"""Kayıt denetim çubuğu: saydam pencere (ayrı XWayland süreci) + kayıt oturumu yönetimi.

Denetim penceresi `app.recbar_ui` modülü ayrı bir süreçte (QT_QPA_PLATFORM=xcb) çalışır;
böylece GNOME Wayland'da konumu istemcinin belirleyemediği sınırı aşarız ve çubuğu
kaydedilen alanın DIŞINA koyabiliriz. Kayıt sırasında çubuk ekranda görünür kalır
(Duraklat / Durdur / Sonlandır + sayaç) ama videoya girmez.

xcb kullanılamıyorsa (ör. testlerde offscreen) aynı pencere süreç içinde gösterilir.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication

from .config import ROOT, audio_flags
from .recorder import RecordingSession

def _xcb_cursor_dir() -> Path | None:
    """Sistemde `libxcb-cursor0` yoksa kullanıcı alanına açılmış kopyayı arar.

    Yerleşik kurulumda kitaplık zaten `ldconfig` yolundadır; bu yalnız kolaylık:
    `~/.local/opt/xcb-cursor/usr/lib/<mimari>/libxcb-cursor.so.0` (paket bu dizine
    açıldıysa) `LD_LIBRARY_PATH`'e eklenir. Bulunamazsa sistem yolu kullanılır.
    """
    base = Path.home() / ".local" / "opt" / "xcb-cursor" / "usr" / "lib"
    for d in (base / "x86_64-linux-gnu", base / "aarch64-linux-gnu", base):
        if (d / "libxcb-cursor.so.0").exists():
            return d
    return None


def _screen_rect() -> tuple[int, int, int, int]:
    g = QGuiApplication.primaryScreen().geometry()
    return (g.x(), g.y(), g.width(), g.height())


def _use_external_ui() -> bool:
    plat = os.environ.get("QT_QPA_PLATFORM", "")
    return "offscreen" not in plat and bool(os.environ.get("DISPLAY") or _xcb_cursor_dir())


class RecorderBar(QObject):
    """Kayıt denetim çubuğu + kayıt oturumu: Başlat / Duraklat / Durdur / Sonlandır."""

    closed = pyqtSignal()
    stateChanged = pyqtSignal(str, float)   # idle|countdown|recording|paused|stopping, geçen saniye

    def __init__(self, region_img: tuple[int, int, int, int], region_widget: tuple[int, int, int, int],
                 settings, out_path: Path, parent=None):
        super().__init__(parent)
        self.region_img = region_img
        self.region_widget = region_widget
        self.settings = settings
        self.out_path = Path(out_path)
        self.session: RecordingSession | None = None
        self.record_area: tuple[int, int, int, int] | None = None
        self.bar_rect: tuple[int, int, int, int] | None = None
        self._countdown = 0
        self._elapsed = 0.0
        self._state = "idle"
        self._mic_on, self._sys_on = audio_flags(settings)   # (mikrofon, sistem sesi)
        self._mic_available = True
        self._closing = False
        self._ui_ready = False
        self._buf = b""
        self._proc: QProcess | None = None
        self._win = None
        self._cd_timer = QTimer(self)
        self._cd_timer.setInterval(1000)
        self._cd_timer.timeout.connect(self._cd_tick)
        if _use_external_ui():
            self._launch_ui()
        else:
            self._make_inprocess_ui()

    # ------------------------------------------------------------------ UI süreci
    def _launch_ui(self):
        scr = _screen_rect()
        env = QProcessEnvironment.systemEnvironment()
        env.remove("PYTHONHOME")
        env.remove("QT_QPA_PLATFORMTHEME")
        env.insert("PYTHONPATH", str(ROOT))
        env.insert("QT_QPA_PLATFORM", "xcb")
        if env.value("DISPLAY") == "":
            env.insert("DISPLAY", ":0")
        xlib = _xcb_cursor_dir()
        if xlib is not None:
            ld = env.value("LD_LIBRARY_PATH") or ""
            env.insert("LD_LIBRARY_PATH", f"{xlib}:{ld}" if ld else str(xlib))
        proc = QProcess(self)
        proc.setProcessEnvironment(env)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        proc.setStandardErrorFile(QProcess.nullDevice())
        proc.readyReadStandardOutput.connect(self._on_ui_out)
        proc.errorOccurred.connect(self._on_ui_error)
        proc.finished.connect(self._on_ui_finished)
        proc.start(sys.executable, ["-m", "app.recbar_ui",
                                    "--region", ",".join(str(int(v)) for v in self.region_img),
                                    "--screen", ",".join(str(int(v)) for v in scr),
                                    "--mic", "1" if self._mic_on else "0"])
        self._proc = proc
        # Süreç kısa sürede READY demezse (xcb sorunu) süreç içi pencereye düş
        QTimer.singleShot(2500, self._check_ui_alive)

    def _check_ui_alive(self):
        if self._closing or self._win is not None:
            return
        if not self._ui_ready:
            self._destroy_ui_proc()
            self._make_inprocess_ui()

    def _on_ui_error(self, err):
        if err == QProcess.ProcessError.FailedToStart and not self._closing and self._win is None:
            self._make_inprocess_ui()

    def _on_ui_finished(self, *_):
        if self._win is None and not self._closing and not self._ui_ready:
            self._make_inprocess_ui()

    def _destroy_ui_proc(self):
        p, self._proc = self._proc, None
        if p is None:
            return
        try:
            p.kill()
            p.waitForFinished(400)
            p.deleteLater()
        except Exception:  # noqa: BLE001
            pass

    def _make_inprocess_ui(self):
        from .recbar_ui import BarWindow

        self._destroy_ui_proc()
        win = BarWindow(self.region_img, _screen_rect(), self._mic_on, in_process=True)
        self._win = win
        win.command.connect(self._on_ui_cmd)
        self.bar_rect = tuple(win.bar_rect)
        self.record_area = tuple(win.record_rect)
        win.apply({"state": self._state, "elapsed": self._elapsed})
        win.show()
        win.raise_()

    def _on_ui_out(self):
        if not self._proc:
            return
        self._buf += bytes(self._proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001
                continue
            if msg.get("event") == "geometry":
                self.bar_rect = tuple(msg.get("bar") or ())
                self.record_area = tuple(msg.get("record") or ())
            elif msg.get("event") == "ready":
                self._ui_ready = True
            elif "cmd" in msg:
                self._on_ui_cmd(str(msg["cmd"]))

    def _on_ui_cmd(self, cmd: str):
        if cmd.startswith("mic:"):
            self._mic_on = cmd.endswith("1")
            return
        if cmd == "start":
            self._start()
        elif cmd == "pause":
            if self.session and self.session.state == "recording":
                self._toggle_pause()
        elif cmd == "resume":
            if self.session and self.session.state == "paused":
                self._toggle_pause()
        elif cmd == "stop":
            self._stop()
        elif cmd == "cancel":
            self._cancel()

    def _send_ui(self, state: str | None = None, elapsed: float | None = None):
        msg = {"state": state or self._state, "elapsed": self._elapsed if elapsed is None else elapsed}
        if self._win is not None:
            try:
                self._win.apply(msg)
            except Exception:  # noqa: BLE001
                pass
        elif self._proc is not None and self._ui_ready:
            try:
                self._proc.write((json.dumps(msg) + "\n").encode("utf-8"))
            except Exception:  # noqa: BLE001
                pass

    def _close_ui(self):
        if self._win is not None:
            try:
                self._win.close()
            except Exception:  # noqa: BLE001
                pass
            self._win = None
        p, self._proc = self._proc, None
        if p is not None:
            try:
                if p.state() != QProcess.ProcessState.NotRunning:
                    p.write(b'{"close": true}\n')
                    if not p.waitForFinished(400):
                        p.kill()
                        p.waitForFinished(300)
                p.deleteLater()
            except Exception:  # noqa: BLE001
                pass

    # -- dışa dönük durum ------------------------------------------------------
    def isVisible(self) -> bool:
        if self._closing:
            return False
        if self._win is not None:
            return bool(self._win.isVisible())
        return bool(self._proc is not None and self._ui_ready
                    and self._proc.state() == QProcess.ProcessState.Running)

    def show(self):
        """Çubuk UI süreci başlar başlamaz kendini gösterir; süreç içi ise burada gösterilir."""
        if self._win is not None:
            self._win.show()
            self._win.raise_()

    def is_active(self) -> bool:
        return self.session is not None or self._cd_timer.isActive()

    # -- akış ------------------------------------------------------------------
    def _set_controls(self, state: str):
        self._state = state
        self._send_ui(state, self._elapsed)
        sec = self.session.elapsed_seconds() if self.session is not None else self._elapsed
        self.stateChanged.emit(state, sec)

    def _start(self):
        if self.session is not None or self._cd_timer.isActive() or self._closing:
            return
        self._countdown = 3
        self._elapsed = 0.0
        self._cd_timer.start()
        self._state = "countdown"
        self._send_ui("countdown", 0.0)          # 3
        self.stateChanged.emit("countdown", 0.0)

    def _cd_tick(self):
        self._countdown -= 1
        if self._countdown > 0:
            self._state = "countdown"
            self._send_ui("countdown", float(3 - self._countdown))   # 2, 1
            self.stateChanged.emit("countdown", 0.0)
            return
        self._cd_timer.stop()
        self._begin_now()

    def _begin_now(self):
        if self._closing:
            return
        if self.record_area is None:
            from .recbar_ui import place_rects
            self.bar_rect, self.record_area = place_rects(self.region_img, _screen_rect(), 560, 50)
        self.session = RecordingSession(self.region_img, int(self.settings.get("video_fps", 30)),
                                        self._mic_on and self._mic_available, self.out_path, self,
                                        record_area=self.record_area, use_system=self._sys_on)
        self.session.elapsed.connect(self._on_elapsed)
        self.session.stateChanged.connect(self._on_state)
        self.session.micFailed.connect(self._on_mic_failed)
        self.session.finished.connect(self._on_finished)
        self.session.failed.connect(self._on_failed)
        self.session.start()
        self._set_controls("recording")

    def _on_mic_failed(self, msg: str):
        self._mic_available = False
        self._send_ui()

    def _on_state(self, state: str):
        if state in ("recording", "paused"):
            self._set_controls(state)

    def _on_elapsed(self, sec: float):
        self._elapsed = float(sec)
        st = self.session.state if self.session else "idle"
        if st in ("recording", "paused"):
            self._send_ui(st, sec)
            self.stateChanged.emit(st, float(sec))

    # -- kayıt denetimleri (ekran çubuğu + tepsi menüsü) -------------------------
    def tray_toggle_pause(self):
        self._toggle_pause()

    def tray_stop(self):
        self._stop()

    def tray_cancel(self):
        self._cancel()

    def _toggle_pause(self):
        if not self.session:
            return
        if self.session.state == "recording":
            self.session.pause()
        elif self.session.state == "paused":
            self.session.resume()

    def _stop(self):
        if self._cd_timer.isActive():
            self._cd_timer.stop()
            self._countdown = 0
            self._set_controls("idle")
            return
        if self.session:
            if self.session.state == "paused":
                self.session.resume()
            self._set_controls("stopping")
            self.session.stop()

    def _cancel(self):
        """Kaydı sonlandır: hiçbir dosya oluşturma; oturumu ayır, süreçleri kes."""
        if self._cd_timer.isActive():
            self._cd_timer.stop()
            self._countdown = 0
        sess = self.session
        self.session = None
        if sess is not None:
            try:
                fin = getattr(sess, "_final", None)
                if fin is not None and fin.isRunning():
                    fin.wait(6000)
                sess.abort()
            except Exception:  # noqa: BLE001
                pass
            try:
                sess.setParent(None)
                sess.deleteLater()
            except Exception:  # noqa: BLE001
                pass
        self._finish_ui()

    def _on_finished(self, path: str):
        session = self.session
        self.session = None
        if session:
            session.cleanup_work()
        self._finish_ui()
        controller = getattr(self, "on_finished", None)
        if controller:
            controller(path)

    def _on_failed(self, msg: str):
        from PyQt6.QtWidgets import QMessageBox

        self._finish_ui()
        QMessageBox.warning(None, "Kayıt başarısız", msg)

    def _finish_ui(self):
        if self._closing:
            return
        self._closing = True
        self._close_ui()
        self.closed.emit()

    def close(self):
        """Dışarıdan kapatma (uygulama çıkışı vb.): kaydı iptal et, çubuğu kapat."""
        self._cancel()
