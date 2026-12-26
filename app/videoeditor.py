"""Video sonuç penceresi: oynatma, kırpma, GIF dışa aktarma, harici düzenleyici."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QImage, QKeySequence, QMovie, QShortcut
from PyQt6.QtWidgets import (QDialog, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout,
                             QLabel, QMainWindow, QMessageBox, QPushButton, QSlider,
                             QVBoxLayout, QWidget)

from . import fileio, icons, recorder, shortcuts, theme
from .editor import TitleBar
from .videoplayer import FfmpegPlayer, VideoPreview
from .widgets import FramelessResizer, push_button, retheme_tree, tool_button, vline

EDITORS = ["kdenlive", "shotcut", "pitivi", "olive-editor"]


class _GifBuilder(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, src: Path, dst: Path, quality: str, start: float, dur: float, parent=None):
        super().__init__(parent)
        # DİKKAT: QThread.start() metodunu gölgelememek için adlar t0/dur_s
        self.src, self.dst, self.quality, self.t0, self.dur_s = src, dst, quality, start, dur

    def run(self):
        try:
            recorder.export_gif(self.src, self.dst, self.quality, self.t0, self.dur_s)
            self.done.emit(str(self.dst))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class GifDialog(QDialog):
    """GIF önizleme + kalite seçimi (düşük / yüksek), en fazla 30 sn."""

    def __init__(self, video: Path, start: float, end: float, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GIF olarak kaydet")
        self.resize(680, 520)
        self.video = Path(video)
        self.start = max(0.0, start)
        self.dur = max(0.1, min(end - start, recorder.GIF_MAX_SECONDS))
        self.quality = "high"
        self.tmp_dir = Path(recorder.CACHE_DIR) / "gif"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.gif_path: Path | None = None
        self._worker: _GifBuilder | None = None
        self._seq = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        head = QLabel("GIF olarak kaydet")
        head.setProperty("head", True)
        lay.addWidget(head)
        note = QLabel(f"Aralık: {self.start:.1f} – {self.start + self.dur:.1f} sn "
                      f"(GIF'ler en fazla {int(recorder.GIF_MAX_SECONDS)} sn olabilir)")
        note.setProperty("dim", True)
        lay.addWidget(note)

        qrow = QHBoxLayout()
        self.rb_low = QPushButton(" Düşük kalite\nküçük dosya")
        self.rb_low.setCheckable(True)
        self.rb_high = QPushButton(" Yüksek kalite\ndaha ayrıntılı")
        self.rb_high.setCheckable(True)
        self.rb_high.setChecked(True)
        for b in (self.rb_low, self.rb_high):
            b.setMinimumHeight(52)
            b.clicked.connect(lambda _=False, q=b: self._set_quality("low" if q is self.rb_low else "high"))
            qrow.addWidget(b)
        lay.addLayout(qrow)

        self.preview = QLabel("GIF hazırlanıyor…")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(260)
        self.preview.setProperty("badge", True)
        lay.addWidget(self.preview, 1)
        self.status = QLabel("")
        self.status.setProperty("dim", True)
        lay.addWidget(self.status)

        brow = QHBoxLayout()
        brow.addStretch(1)
        self.btn_copy = push_button(" Kopyala", "copy")
        self.btn_copy.clicked.connect(self._copy)
        self.btn_save = push_button(" Kaydet", "save", accent=True)
        self.btn_save.clicked.connect(self._save)
        cancel = push_button("Kapat")
        cancel.clicked.connect(self.reject)
        brow.addWidget(self.btn_copy)
        brow.addWidget(self.btn_save)
        brow.addWidget(cancel)
        lay.addLayout(brow)
        self._build()

    def _set_quality(self, q: str):
        if self.quality == q:
            return
        self.quality = q
        self.rb_low.setChecked(q == "low")
        self.rb_high.setChecked(q == "high")
        self._build()

    def _build(self):
        if self._worker and self._worker.isRunning():
            return
        self._seq += 1
        self.gif_path = self.tmp_dir / f"onizleme-{self._seq}-{self.quality}.gif"
        self.preview.setMovie(None)
        self.preview.setText("GIF hazırlanıyor…")
        w = _GifBuilder(self.video, self.gif_path, self.quality, self.start, self.dur, self)
        w.done.connect(self._built)
        w.failed.connect(self._failed)
        self._worker = w
        w.start()

    def _built(self, path: str):
        movie = QMovie(path)
        movie.setCacheMode(QMovie.CacheMode.CacheAll)
        movie.setScaledSize(movie.currentPixmap().size().boundedTo(QSize(560, 320)) if not movie.currentPixmap().isNull()
                            else QSize(480, 270))
        self.preview.setMovie(movie)
        movie.start()
        self.status.setText(f"Hazır: {recorder.GIF_QUALITY[self.quality]['label']} · "
                            f"{Path(path).stat().st_size / 1024:.0f} KB")

    def _failed(self, msg: str):
        self.preview.setText("GIF oluşturulamadı")
        self.status.setText(msg)

    def _copy(self):
        if not self.gif_path or not self.gif_path.exists():
            return
        from PyQt6.QtCore import QMimeData
        from PyQt6.QtGui import QGuiApplication

        data = QMimeData()
        data.setData("image/gif", self.gif_path.read_bytes())
        data.setImageData(self._first_frame())
        QGuiApplication.clipboard().setMimeData(data)
        self.status.setText("GIF panoya kopyalandı")

    def _first_frame(self) -> QImage:
        try:
            return recorder.frame_image(self.video, self.start)
        except Exception:  # noqa: BLE001
            return QImage()

    def _save(self):
        if not self.gif_path or not self.gif_path.exists():
            return
        default = self.video.with_suffix(".gif")
        path = fileio.save_dialog_simple(self, "GIF olarak kaydet", default, "GIF (*.gif)")
        if path is None:
            return
        shutil.copyfile(self.gif_path, path)
        self.status.setText(f"Kaydedildi: {path}")
        QMessageBox.information(self, "GIF kaydedildi", f"GIF kaydedildi:\n{path}")


class _Transcode(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, src: Path, dst: Path, fmt: str, parent=None):
        super().__init__(parent)
        self.src, self.dst, self.fmt = src, dst, fmt

    def run(self):
        try:
            recorder.transcode(self.src, self.dst, self.fmt)
            self.done.emit(str(self.dst))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class VideoWindow(QMainWindow):
    """Video sonuç penceresi: ffmpeg oynatıcı, kırpma, farklı biçimlerde kaydetme, GIF."""

    closed = pyqtSignal(object)

    def __init__(self, controller, settings, video_path: str | Path):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.controller = controller
        self.settings = settings
        self.path = Path(video_path)
        self.duration = recorder.duration_of(self.path) or 0.1
        self._workers: list[QThread] = []
        self.setWindowTitle(self.path.name)
        self.resize(1040, 720)
        self.setMinimumSize(560, 420)
        self._resizer = FramelessResizer(self)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.titlebar = TitleBar(self)
        self.titlebar.title.setText(self.path.name)
        v.addWidget(self.titlebar)

        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(12, 6, 12, 0)
        bar = QFrame()
        bar.setProperty("bar", True)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        self.gif_btn = push_button(" GIF oluştur", "gif", accent=True)
        self.gif_btn.clicked.connect(self._open_gif)
        self.saveas_btn = push_button(" Farklı kaydet", "saveas", flat=True,
                                      tip="MP4 (varsayılan) · WebM · MKV · MOV · AVI · GIF")
        self._fmt_menu = self._build_format_menu()
        self.saveas_btn.setMenu(self._fmt_menu)
        edit_btn = push_button(" Düzenle", "external", flat=True,
                               tip="Harici video düzenleyicide aç (Clipchamp karşılığı)")
        edit_btn.clicked.connect(self._edit_external)
        folder_btn = tool_button("folder", "Klasörde göster")
        folder_btn.clicked.connect(lambda: fileio.show_in_folder(self.path))
        share_btn = tool_button("share", "Paylaş")
        share_btn.clicked.connect(self._share_menu)
        lay.addWidget(self.gif_btn)
        lay.addWidget(self.saveas_btn)
        lay.addWidget(vline())
        lay.addWidget(edit_btn)
        lay.addWidget(folder_btn)
        lay.addWidget(share_btn)
        lay.addStretch(1)
        self.dur_lbl = QLabel(self._fmt(self.duration))
        self.dur_lbl.setProperty("dim", True)
        lay.addWidget(self.dur_lbl)
        wl.addWidget(bar)
        v.addWidget(wrap)

        body = QFrame()
        body.setObjectName("videoStage")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(1, 1, 1, 1)
        self.preview = VideoPreview(self)
        bl.addWidget(self.preview)
        self.player = FfmpegPlayer(self)
        self.player.frameReady.connect(self._on_frame)
        self.player.positionChanged.connect(self._on_pos)
        self.player.stateChanged.connect(self._on_state)
        self.player.failed.connect(self._on_player_error)
        holder = QWidget()
        hb = QHBoxLayout(holder)
        hb.setContentsMargins(12, 10, 12, 0)
        hb.addWidget(body)
        v.addWidget(holder, 1)

        # ---- denetimler ----
        cwrap = QWidget()
        cl = QHBoxLayout(cwrap)
        cl.setContentsMargins(14, 8, 14, 4)
        cl.setSpacing(8)
        self.play_btn = tool_button("play", "Oynat / duraklat (Boşluk)", size=24)
        self.play_btn.clicked.connect(self._toggle_play)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, int(max(0.1, self.duration) * 1000))
        self.slider.sliderMoved.connect(self._on_slider_moved)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self.time_lbl = QLabel(f"0:00 / {self._fmt(self.duration)}")
        self.time_lbl.setProperty("dim", True)
        self.time_lbl.setMinimumWidth(110)
        cl.addWidget(self.play_btn)
        cl.addWidget(self.slider, 1)
        cl.addWidget(self.time_lbl)
        cl.addWidget(vline())
        # --- ses denetimleri: sessize al + düzey kaydırıcısı (yüzde) ---
        self.mute_btn = tool_button("volume", "Sesi aç/kapat (M)", size=22)
        self.mute_btn.clicked.connect(self._toggle_mute)
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setFixedWidth(110)
        self.vol_slider.setToolTip("Ses düzeyi")
        v0 = int(self.settings.get("video_volume", 80) or 0)
        self.vol_slider.setValue(max(0, min(100, v0)))
        self.vol_slider.valueChanged.connect(self._on_volume)
        self.vol_slider.sliderReleased.connect(lambda: self.settings.save())
        self.vol_lbl = QLabel(f"{self.vol_slider.value()}%")
        self.vol_lbl.setProperty("dim", True)
        self.vol_lbl.setMinimumWidth(56)
        cl.addWidget(self.mute_btn)
        cl.addWidget(self.vol_slider)
        cl.addWidget(self.vol_lbl)
        v.addWidget(cwrap)

        trow = QWidget()
        tl = QHBoxLayout(trow)
        tl.setContentsMargins(14, 0, 14, 10)
        tl.setSpacing(8)
        tl.addWidget(QLabel("Kırpma aralığı (GIF / dönüştürme):"))
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setSuffix(" sn")
        self.start_spin.setDecimals(1)
        self.start_spin.setRange(0.0, max(0.0, self.duration))
        self.end_spin = QDoubleSpinBox()
        self.end_spin.setSuffix(" sn")
        self.end_spin.setDecimals(1)
        self.end_spin.setRange(0.1, max(0.1, self.duration))
        self.end_spin.setValue(min(max(0.1, self.duration), 30.0))
        self.start_spin.valueChanged.connect(self._trim_changed)
        self.end_spin.valueChanged.connect(self._trim_changed)
        self.trim_lbl = QLabel("")
        self.trim_lbl.setProperty("dim", True)
        tl.addWidget(self.start_spin)
        tl.addWidget(QLabel("–"))
        tl.addWidget(self.end_spin)
        tl.addWidget(self.trim_lbl)
        tl.addStretch(1)
        v.addWidget(trow)
        self._trim_changed()

        self._shortcuts: list[QShortcut] = []
        self._install_shortcuts()

        # ilk kare + otomatik oynatma (Windows Alıntı Aracı gibi)
        self.player.load(self.path)
        self._apply_audio_ui()
        self._format_status()
        QTimer.singleShot(350, self._autoplay)
        self.retheme()          # tema stilleri + en küçük genişliği yerleşime göre ayarla

    def _install_shortcuts(self):
        """Oynatıcı kısayollarını ayardaki (değiştirilebilir) tuş dizileriyle kurar."""
        for s in getattr(self, "_shortcuts", []):
            try:
                s.setEnabled(False)
                s.deleteLater()
            except RuntimeError:
                pass
        self._shortcuts = []
        fns = {
            "v_play": self._toggle_play, "v_close": self.close,
            "v_mute": self._toggle_mute, "v_gif": self._open_gif,
            "v_save_as": self._save_as_dialog,
            "v_left": lambda: self._nudge(-2.0), "v_right": lambda: self._nudge(2.0),
        }
        for sid, fn in fns.items():
            seq = shortcuts.seq(self.settings, sid)
            if not seq:
                continue
            s = QShortcut(QKeySequence(seq), self)
            s.activated.connect(fn)
            self._shortcuts.append(s)

    def refresh_shortcuts(self):
        self._install_shortcuts()

    # -- biçim menüsü ---------------------------------------------------------
    def _build_format_menu(self):
        from PyQt6.QtWidgets import QMenu

        m = QMenu(self)
        for code, spec in recorder.VIDEO_FORMATS.items():
            m.addAction(icons.icon("mp4" if code == "mp4" else "video"),
                        f"{spec['label']}  ({spec['ext']})",
                        lambda _=False, c=code: self._save_as_format(c))
        m.addSeparator()
        m.addAction(icons.icon("gif"), "GIF olarak kaydet…", self._open_gif)
        return m

    def _format_status(self):
        info = recorder.probe(self.path)
        vcodec = next((s.get("codec_name") for s in info.get("streams", [])
                       if s.get("codec_type") == "video"), "")
        acodec = next((s.get("codec_name") for s in info.get("streams", [])
                       if s.get("codec_type") == "audio"), "")
        self._status_seq = getattr(self, "_status_seq", 0) + 1
        self.dur_lbl.setText(f"{self.path.suffix.lstrip('.').upper()} · {vcodec}"
                             f"{' + ' + acodec if acodec else ' · sessiz'} · {self._fmt(self.duration)}")

    # -- oynatma ------------------------------------------------------------
    @staticmethod
    def _fmt(sec: float) -> str:
        sec = max(0.0, sec)
        return f"{int(sec // 60)}:{int(sec % 60):02d}"

    def _autoplay(self):
        from .capture import log_event
        log_event(f"video.autoplay visible={self.isVisible()} playing={self.player.is_playing()}")
        try:
            if self.isVisible() and not self.player.is_playing():
                self.player.play()
        except Exception:  # noqa: BLE001
            pass

    def _toggle_play(self):
        self.player.toggle()

    # -- ses ------------------------------------------------------------------
    def _apply_audio_ui(self):
        """Ses düzeyi/sessiz durumunu oynatıcıya uygular; dosyada ses izi yoksa denetimleri kilitler."""
        self.player.set_volume(self.vol_slider.value())
        self.player.set_muted(bool(self.settings.get("video_muted", False)))
        self._update_vol_icon()
        has = bool(self.player.has_audio)
        self.mute_btn.setEnabled(has)
        self.vol_slider.setEnabled(has)
        if has:
            self.mute_btn.setToolTip("Sesi aç/kapat (M)")
            self.vol_slider.setToolTip("Ses düzeyi")
            self.vol_lbl.setText(f"{self.player.volume}%")
        else:
            tip = ("Bu videoda ses izi yok — yeni kayıtlar için Ayarlar → Video sesi "
                   "(Mikrofon / Sistem sesi)")
            self.mute_btn.setToolTip(tip)
            self.vol_slider.setToolTip(tip)
            self.vol_lbl.setText("ses yok")

    def _on_volume(self, v: int):
        self.player.set_volume(int(v))
        self.vol_lbl.setText(f"{int(v)}%")
        self.settings["video_volume"] = int(v)
        if v > 0 and self.player.muted:
            self.player.set_muted(False)
            self.settings["video_muted"] = False
        self._update_vol_icon()

    def _toggle_mute(self):
        if not self.player.has_audio:
            self.set_status("Bu videoda ses izi yok")
            return
        m = not self.player.muted
        self.player.set_muted(m)
        self.settings["video_muted"] = m
        self.settings.save()
        self._update_vol_icon()
        self.set_status("Ses kapatıldı (M ile açılır)" if m else "Ses açık", timeout=1500)

    def _update_vol_icon(self):
        v = self.player.volume
        name = "volume_off" if (self.player.muted or v == 0) else ("volume_low" if v < 50 else "volume")
        self.mute_btn.setIcon(icons.icon(name))

    def _nudge(self, delta: float):
        self.player.seek(self.player.position() + delta)

    def _on_frame(self, img, t: float):
        from .capture import log_event
        self._dbg_n = getattr(self, "_dbg_n", 0) + 1
        if self._dbg_n == 1 or self._dbg_n % 20 == 0:
            log_event(f"video.frame n={self._dbg_n} t={t:.2f} img={img.width()}x{img.height()}")
        self.preview.set_frame(img)

    def _on_pos(self, t: float):
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(int(t * 1000))
            self.slider.blockSignals(False)
        self.time_lbl.setText(f"{self._fmt(t)} / {self._fmt(self.duration)}")

    def _on_state(self, playing: bool):
        from .capture import log_event
        log_event(f"video.state playing={playing} pos={self.player.position():.2f} dur={self.duration:.2f}")
        self.play_btn.setIcon(icons.icon("pause" if playing else "play"))

    def _on_slider_moved(self, ms: int):
        self.time_lbl.setText(f"{self._fmt(ms / 1000)} / {self._fmt(self.duration)}")

    def _on_slider_released(self):
        self.player.seek(self.slider.value() / 1000.0)

    def _on_player_error(self, msg: str):
        from .capture import log_event
        log_event(f"video.error {msg}")
        self.set_status(f"Oynatma hatası: {msg[:80]}")

    def set_status(self, msg: str, timeout: int = 6000):
        """Durum/medya bilgisi metni; `timeout` sonra otomatik olarak biçim bilgisine döner."""
        self._status_seq = getattr(self, "_status_seq", 0) + 1
        seq = self._status_seq
        self.dur_lbl.setText(msg)
        if timeout:
            QTimer.singleShot(timeout, lambda s=seq: self._restore_status(s))

    def _restore_status(self, seq: int):
        if getattr(self, "_status_seq", 0) == seq:
            self._format_status()

    def _trim_changed(self, *_):
        s, e = self.start_spin.value(), self.end_spin.value()
        if e <= s:
            self.end_spin.blockSignals(True)
            self.end_spin.setValue(min(self.duration, s + 0.5))
            self.end_spin.blockSignals(False)
            e = self.end_spin.value()
        span = e - s
        extra = " · GIF en fazla 30 sn" if span > recorder.GIF_MAX_SECONDS else ""
        self.trim_lbl.setText(f"= {span:.1f} sn{extra}")

    # -- işlemler -----------------------------------------------------------
    def _open_gif(self):
        self.player.pause()
        dlg = GifDialog(self.path, self.start_spin.value(), self.end_spin.value(), self)
        dlg.exec()

    def _save_as_dialog(self):
        formats = {(spec["ext"].lstrip(".")): spec for spec in recorder.VIDEO_FORMATS.values()}
        filters = [f"{spec['label']} (*{spec['ext']})" for spec in formats.values()] + ["GIF (*.gif)"]
        default = self.path.with_suffix(".mp4")
        path = fileio.save_dialog(self, "Farklı kaydet", default, ";;".join(filters))
        if path is None:
            return
        fmt = path.suffix.lower().lstrip(".")
        if fmt == "gif":
            GifDialog(self.path, self.start_spin.value(), self.end_spin.value(), self).exec()
            return
        if fmt not in recorder.VIDEO_FORMATS:
            fmt = "mp4"
            path = path.with_suffix(".mp4")
        self._start_transcode(path, fmt)

    def _save_as_format(self, fmt: str):
        if fmt == "gif":
            self._open_gif()
            return
        spec = recorder.VIDEO_FORMATS[fmt]
        default = self.path.with_suffix(spec["ext"])
        path = fileio.save_dialog_simple(self, "Farklı kaydet", default, f"{spec['label']} (*{spec['ext']})")
        if path is None:
            return
        self._start_transcode(path, fmt)

    def _start_transcode(self, dst: Path, fmt: str):
        self.player.pause()
        self.set_status(f"{fmt.upper()} hazırlanıyor…")
        w = _Transcode(self.path, dst, fmt, self)
        w.done.connect(lambda p: self.set_status(f"Kaydedildi: {Path(p).name}"))
        w.failed.connect(lambda m: self.set_status(f"Dönüştürme başarısız: {m[:80]}"))
        self._workers.append(w)
        w.start()

    def _editor_cmd(self) -> str | None:
        for e in EDITORS:
            p = shutil.which(e)
            if p:
                return p
        return None

    def _edit_external(self):
        cmd = self._editor_cmd()
        if cmd:
            subprocess.Popen([cmd, str(self.path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.set_status(f"{Path(cmd).name} ile açıldı")
        else:
            fileio.open_external(self.path)
            self.set_status("Harici oynatıcıda açıldı")

    def _share_menu(self):
        from PyQt6.QtWidgets import QMenu

        m = QMenu(self)
        m.addAction(icons.icon("copy"), "Dosya yolunu kopyala",
                    lambda: (fileio.copy_text(str(self.path)), self.set_status("Yol kopyalandı")))
        m.addAction(icons.icon("folder"), "Klasörde göster", lambda: fileio.show_in_folder(self.path))

        def email():
            if shutil.which("xdg-email"):
                subprocess.Popen(["xdg-email", "--attach", str(self.path)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.set_status("E-posta eki ile hazırlandı")

        m.addAction(icons.icon("share"), "E-posta ile gönder", email)
        m.addAction("Telegram'da paylaş", lambda: fileio.open_url("https://web.telegram.org/k/"))
        m.exec(self.mapToGlobal(self.rect().center()))

    def retheme(self):
        retheme_tree(self)
        self._fmt_menu = self._build_format_menu()
        self.saveas_btn.setMenu(self._fmt_menu)
        # Yerleşim yazıları kesmeyecek kadar genişlik ister (düğmeler, başlık)
        self.setMinimumSize(max(560, self.minimumSizeHint().width()), 420)
        self.update()

    def closeEvent(self, ev):
        try:
            self.player.stop()
        except Exception:  # noqa: BLE001
            pass
        for w in list(self._workers):
            try:
                if w.isRunning():
                    w.wait(2000)
            except Exception:  # noqa: BLE001
                pass
        self._workers.clear()
        self.closed.emit(self)
        super().closeEvent(ev)
