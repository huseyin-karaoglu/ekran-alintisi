"""ffmpeg tabanlı video önizleme/oynatma.

QtMultimedia/GStreamer eklentilerine bağımlı değildir: ffmpeg ham RGB kare akışı üretir,
QThread gerçek zamanlı tempoyla okur, QWidget kareyi çizer. VP8/VP9/H.264/HEVC/AV1 ve
mp4/webm/mkv/mov/avi kapsayıcılarının tamamı oynatılır; titreme/kara ekran olmaz.
"""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QRectF, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QWidget

from . import recorder

try:                                     # ses: QtMultimedia (ffmpeg arka ucu, PipeWire/Pulse çıkışı)
    from PyQt6.QtCore import QUrl
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
except Exception:  # noqa: BLE001
    QUrl = None
    QAudioOutput = QMediaPlayer = None


class FrameStream(QThread):
    """ffmpeg çıktısını kare kare okur; gerçek zamanlı tempoyla yayar."""

    frame = pyqtSignal(object, float)     # QImage, saniye
    failed = pyqtSignal(str)
    ended = pyqtSignal()

    def __init__(self, path: str | Path, start: float, fps: int, width: int = 960, parent=None):
        super().__init__(parent)
        self.path = str(path)
        self.start_time = max(0.0, float(start))
        self.fps = int(fps)
        self.width = int(width)
        self._stop = False
        self._pause = threading.Event()      # set → duraklat
        self._pause_from = 0.0
        self._paused_total = 0.0
        self._proc: subprocess.Popen | None = None

    def pause(self):
        if not self._pause.is_set():
            self._pause_from = time.monotonic()
            self._pause.set()

    def resume(self):
        if self._pause.is_set():
            self._paused_total += time.monotonic() - self._pause_from
            self._pause.clear()

    def stop(self):
        self._stop = True
        self._pause.clear()
        p = self._proc
        if p is not None:
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    def _read_exact(stream, n: int) -> bytes:
        """Dosyasız boru okuması 32 KB'da kesilebilir; tam kareyi toplar."""
        chunks: list[bytes] = []
        got = 0
        while got < n and not stream.closed:
            b = stream.read(n - got)
            if not b:
                break
            chunks.append(b)
            got += len(b)
        return b"".join(chunks)

    def run(self):  # noqa: C901
        try:
            cmd, w, h, fps = recorder.stream_args(self.path, fps=self.fps, width=self.width, start=self.start_time)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            self.ended.emit()
            return
        size = w * h * 3
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            self.ended.emit()
            return
        self._proc = proc
        t0 = time.monotonic()
        n = 0
        try:
            while not self._stop:
                if self._pause.is_set():
                    time.sleep(0.02)
                    continue
                buf = self._read_exact(proc.stdout, size)
                if len(buf) < size:
                    break
                img = QImage(buf, w, h, w * 3, QImage.Format.Format_RGB888).copy()
                self.frame.emit(img, self.start_time + n / float(fps))
                n += 1
                # gerçek zamanlı tempo (duraklamalar sayılmaz)
                while not self._stop and not self._pause.is_set():
                    target = t0 + self._paused_total + n / float(fps)
                    d = target - time.monotonic()
                    if d <= 0:
                        break
                    time.sleep(min(0.02, d))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
        finally:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
            try:
                proc.stdout.close() if proc.stdout else None
                proc.wait(timeout=1)
            except Exception:  # noqa: BLE001
                pass
            self._proc = None
            self.ended.emit()


class VideoPreview(QWidget):
    """Kareyi ölçekleyip ortalar; kare yoksa koyu zemin gösterir."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(240)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._img: QImage | None = None
        self._msg = "Video yükleniyor…"

    def set_frame(self, img: QImage):
        self._img = img
        self._msg = ""
        self.update()

    def set_message(self, msg: str):
        self._msg = msg
        self.update()

    def has_frame(self) -> bool:
        return self._img is not None and not self._img.isNull()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d0d0d"))
        if self._img is not None and not self._img.isNull():
            iw, ih = self._img.width(), self._img.height()
            scale = min(self.width() / float(max(1, iw)), self.height() / float(max(1, ih)))
            w, h = iw * scale, ih * scale
            target = QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawImage(target, self._img)
        elif self._msg:
            p.setPen(QColor("#9a9a9a"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._msg)
        p.end()


class FfmpegPlayer(QObject):
    """VideoWindow'un kullandığı oynatıcı: oynat / duraklat / konum değiştir."""

    frameReady = pyqtSignal(object, float)   # QImage, saniye
    positionChanged = pyqtSignal(float)
    stateChanged = pyqtSignal(bool)          # True → oynuyor
    audioAvailable = pyqtSignal(bool)        # yüklenen dosyada ses izi var mı
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Path | None = None
        self.duration = 0.0
        self.fps = 30
        self.width = 960
        self._stream: FrameStream | None = None
        self._pos = 0.0
        self._playing = False
        # --- ses ---
        self.volume = 80                 # 0-100
        self.muted = False
        self.has_audio = False           # yüklenen dosyada ses izi var mı
        self._mp = None
        self._out = None
        self._want_pos: float | None = None
        if QMediaPlayer is not None:
            try:
                self._mp = QMediaPlayer(self)
                self._out = QAudioOutput(self)
                self._mp.setAudioOutput(self._out)
                self._mp.mediaStatusChanged.connect(self._on_media_status)
                self._mp.errorOccurred.connect(self._on_audio_error)
                self._apply_volume()
            except Exception:  # noqa: BLE001
                self._mp = None
                self._out = None

    # -- ses denetimi ---------------------------------------------------------
    def _apply_volume(self):
        if self._out is not None:
            try:
                self._out.setVolume(max(0.0, min(1.0, self.volume / 100.0)))
                self._out.setMuted(bool(self.muted))
            except Exception:  # noqa: BLE001
                pass

    def set_volume(self, v: int):
        """Ses düzeyi 0-100."""
        self.volume = max(0, min(100, int(v)))
        self._apply_volume()

    def set_muted(self, on: bool):
        self.muted = bool(on)
        self._apply_volume()

    def _audio_play(self, pos: float):
        if not self.has_audio or self._mp is None:
            return
        self._want_pos = max(0.0, float(pos))
        try:
            self._mp.play()
            self._apply_pending_pos()
        except Exception:  # noqa: BLE001
            self.has_audio = False

    def _apply_pending_pos(self):
        if self._mp is None or self._want_pos is None:
            return
        st = self._mp.mediaStatus()
        if st in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia,
                  QMediaPlayer.MediaStatus.BufferingMedia, QMediaPlayer.MediaStatus.StalledMedia,
                  QMediaPlayer.MediaStatus.EndOfMedia):
            try:
                self._mp.setPosition(int(self._want_pos * 1000))
            except Exception:  # noqa: BLE001
                pass
            self._want_pos = None

    def _on_media_status(self, st):
        if QMediaPlayer is not None and st == QMediaPlayer.MediaStatus.InvalidMedia:
            self.has_audio = False
            return
        self._apply_pending_pos()

    def _on_audio_error(self, *_args):
        # ses aygıtı/çözücü hatası videoyu durdurmaz; sessiz devam eder
        if QMediaPlayer is not None and self._mp is not None:
            try:
                if self._mp.error() != QMediaPlayer.Error.NoError:
                    self.has_audio = False
            except Exception:  # noqa: BLE001
                pass

    # -- yükleme -------------------------------------------------------------
    def load(self, path: str | Path):
        self.stop()
        self.path = Path(path)
        self.duration = recorder.duration_of(self.path)
        self.fps = max(10, min(60, int(self._probe_fps() or 30)))
        self._pos = 0.0
        self.has_audio = bool(recorder.has_audio(self.path)) and self._mp is not None
        if self._mp is not None:
            try:
                self._want_pos = None
                self._mp.stop()
                self._mp.setSource(QUrl.fromLocalFile(str(self.path)))   # ses izi varsa oynatılır
            except Exception:  # noqa: BLE001
                self.has_audio = False
        self.audioAvailable.emit(self.has_audio)
        self.frameReady.emit(recorder.frame_image(self.path, 0.0, width=self.width), 0.0)
        self.positionChanged.emit(0.0)

    def _probe_fps(self) -> float:
        info = recorder.probe(self.path)
        for s in info.get("streams", []):
            if s.get("codec_type") == "video" and s.get("r_frame_rate"):
                try:
                    a, b = str(s["r_frame_rate"]).split("/")
                    if float(b):
                        return float(a) / float(b)
                except Exception:  # noqa: BLE001
                    continue
        return 0.0

    # -- durum ---------------------------------------------------------------
    def is_playing(self) -> bool:
        return self._playing

    def position(self) -> float:
        return self._pos

    def _set_playing(self, on: bool):
        if self._playing != on:
            self._playing = on
            self.stateChanged.emit(on)

    # -- denetim -------------------------------------------------------------
    def play(self):
        if self.path is None:
            return
        if self._stream is not None and self._stream.isRunning():
            self._stream.resume()
            if self._mp is not None and self.has_audio:
                try:
                    self._mp.play()
                except Exception:  # noqa: BLE001
                    pass
            self._set_playing(True)
            return
        start = self._pos if self._pos < self.duration - 0.05 else 0.0
        self._start_stream(start)
        self._audio_play(start)
        self._set_playing(True)

    def pause(self):
        if self._stream is not None:
            self._stream.pause()
        if self._mp is not None and self.has_audio:
            try:
                self._mp.pause()
            except Exception:  # noqa: BLE001
                pass
        self._set_playing(False)

    def toggle(self):
        if self._playing:
            self.pause()
        else:
            self.play()

    def seek(self, t: float):
        t = max(0.0, min(float(t), max(0.0, self.duration)))
        self._pos = t
        was = self._playing
        self._stop_stream()
        self._set_playing(False)
        if self._mp is not None and self.has_audio:      # sesi de yeni konuma taşı
            try:
                self._mp.pause()
                self._mp.setPosition(int(t * 1000))
            except Exception:  # noqa: BLE001
                pass
            self._want_pos = None
        try:
            self.frameReady.emit(recorder.frame_image(self.path, t, width=self.width), t)
        except Exception:  # noqa: BLE001
            pass
        self.positionChanged.emit(t)
        if was:
            self.play()

    def _start_stream(self, start: float):
        self._stop_stream()
        st = FrameStream(self.path, start, self.fps, self.width, self)
        st.frame.connect(self._on_frame)
        st.failed.connect(self.failed.emit)
        st.ended.connect(self._on_ended)
        self._stream = st
        st.start()

    def _stop_stream(self):
        st = self._stream
        self._stream = None
        if st is not None:
            try:
                st.stop()
                st.wait(700)
            except Exception:  # noqa: BLE001
                pass
            st.deleteLater()

    def _on_frame(self, img, t: float):
        self._pos = float(t)
        self.frameReady.emit(img, float(t))
        self.positionChanged.emit(float(t))

    def _on_ended(self):
        if self._playing:
            self._pos = self.duration
            self.positionChanged.emit(self.duration)
        self._set_playing(False)

    def stop(self):
        self._stop_stream()
        if self._mp is not None:
            try:
                self._mp.stop()
            except Exception:  # noqa: BLE001
                pass
        self._want_pos = None
        self._set_playing(False)
