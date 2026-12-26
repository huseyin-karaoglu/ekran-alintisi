"""Ekran kaydı: GNOME Shell Screencast + mikrofon (ffmpeg) + bölge kırpma + GIF."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QImage

from .config import CACHE_DIR, HELPERS, SYSTEM_PYTHON

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
GIF_MAX_SECONDS = 30.0
# Kayıt / dışa aktarma biçimleri: varsayılan MP4, diğerleri "Farklı kaydet" ile
VIDEO_FORMATS = {
    "mp4": {"label": "MP4 · H.264 + AAC (varsayılan)", "ext": ".mp4",
            "v": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"],
            "a": ["-c:a", "aac", "-b:a", "192k"], "tail": ["-movflags", "+faststart"]},
    "webm": {"label": "WebM · VP8 + Opus", "ext": ".webm",
             "v": ["-c:v", "libvpx", "-b:v", "3M", "-deadline", "good", "-cpu-used", "4", "-pix_fmt", "yuv420p"],
             "a": ["-c:a", "libopus", "-b:a", "160k"], "tail": []},
    "mkv": {"label": "MKV · H.264 + AAC", "ext": ".mkv",
            "v": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"],
            "a": ["-c:a", "aac", "-b:a", "192k"], "tail": []},
    "mov": {"label": "MOV · H.264 + AAC", "ext": ".mov",
            "v": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"],
            "a": ["-c:a", "aac", "-b:a", "192k"], "tail": ["-movflags", "+faststart"]},
    "avi": {"label": "AVI · MPEG-4 + MP3", "ext": ".avi",
            "v": ["-c:v", "mpeg4", "-qscale:v", "4"], "a": ["-c:a", "libmp3lame", "-b:a", "192k"], "tail": []},
}
DEFAULT_VIDEO_FORMAT = "mp4"
GIF_QUALITY = {
    "low": {"fps": 10, "width": 480, "colors": 128, "label": "Düşük kalite (küçük dosya)"},
    "high": {"fps": 15, "width": 900, "colors": 256, "label": "Yüksek kalite (daha ayrıntılı)"},
}


class RecorderError(RuntimeError):
    pass


def _run(cmd: list[str], timeout: float = 300.0) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RecorderError(f"{Path(cmd[0]).name} hatası: {proc.stderr.strip()[-400:]}")
    return proc


def probe(path: str | Path) -> dict:
    """ffprobe ile süre/boyut/codec bilgisi (sözlük)."""
    try:
        out = _run([FFPROBE, "-v", "error", "-show_entries",
                    "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
                    "-of", "json", str(path)], timeout=30).stdout
    except Exception:  # noqa: BLE001
        return {}
    import json

    try:
        return json.loads(out)
    except Exception:  # noqa: BLE001
        return {}


def duration_of(path: str | Path) -> float:
    info = probe(path)
    try:
        return float(info.get("format", {}).get("duration", 0) or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def has_audio(path: str | Path) -> bool:
    info = probe(path)
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def frame_image(path: str | Path, t: float = 0.0, width: int | None = None) -> QImage:
    """Videodan tek kare PNG olarak (oynatıcı yedeği / poster)."""
    tmp = CACHE_DIR / "frame-poster.png"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    vf = []
    if t:
        pass
    cmd = [FFMPEG, "-y", "-loglevel", "error"]
    if t:
        cmd += ["-ss", f"{t:.3f}"]
    cmd += ["-i", str(path)]
    if width:
        cmd += ["-vf", f"scale={int(width)}:-2"]
    cmd += ["-frames:v", "1", str(tmp)]
    _run(cmd, timeout=60)
    return QImage(str(tmp))


def transcode(src: str | Path, dst: str | Path, fmt: str = "mp4", timeout: float = 900.0) -> Path:
    """Videoyu başka bir kapsayıcı/kodlayıcıya dönüştürür (mp4, webm, mkv, mov, avi)."""
    fmt = (fmt or DEFAULT_VIDEO_FORMAT).lower().lstrip(".")
    spec = VIDEO_FORMATS.get(fmt)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if spec is None:
        raise RecorderError(f"desteklenmeyen video biçimi: {fmt}")
    args = [FFMPEG, "-y", "-loglevel", "error", "-i", str(src)]
    args += spec["v"]
    args += spec["a"] if has_audio(src) else ["-an"]
    args += spec["tail"] + [str(dst)]
    _run(args, timeout=timeout)
    if not dst.exists() or dst.stat().st_size < 1000:
        raise RecorderError(f"{fmt.upper()} dönüştürme başarısız")
    return dst


def stream_args(path: str | Path, fps: int = 30, width: int = 960, start: float = 0.0) -> tuple[list[str], int, int, int]:
    """Önizleme oynatıcısı için ffmpeg ham kare akışı: (komut, w, h, fps)."""
    info = probe(path)
    w0 = h0 = 0
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            w0, h0 = int(s.get("width") or 0), int(s.get("height") or 0)
            break
    if w0 <= 0 or h0 <= 0:
        raise RecorderError("video akışı okunamadı")
    w = int(width) // 2 * 2
    h = max(2, int(round(h0 * w / float(w0))) // 2 * 2)
    fps = max(1, int(fps))
    cmd = [FFMPEG, "-loglevel", "error"]
    if start and start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(path), "-an", "-vf", f"fps={fps},scale={w}:{h}:flags=bilinear",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    return cmd, w, h, fps


def export_gif(src: str | Path, dst: str | Path, quality: str = "high", start: float = 0.0,
               duration: float | None = None) -> Path:
    """Video klibini animasyonlu GIF'e çevirir (en fazla 30 sn)."""
    q = GIF_QUALITY.get(quality, GIF_QUALITY["high"])
    dur = GIF_MAX_SECONDS if duration is None else min(duration, GIF_MAX_SECONDS)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = (f"fps={q['fps']},scale={q['width']}:-2:flags=lanczos,split[a][b];"
          f"[a]palettegen=max_colors={q['colors']}:stats_mode=diff[p];"
          f"[b][p]paletteuse=dither=bayer:bayer_scale=4")
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{dur:.3f}",
           "-i", str(src), "-vf", vf, "-loop", "0", str(dst)]
    _run(cmd, timeout=600)
    if not dst.exists() or dst.stat().st_size == 0:
        raise RecorderError("GIF oluşturulamadı")
    return dst


class _Finalize(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, segments: list[dict], region: tuple[int, int, int, int] | None,
                 out_path: Path, work: Path, keep_audio: bool,
                 record_area: tuple[int, int, int, int] | None = None):
        super().__init__()
        self.segments = segments
        self.region = region
        self.out_path = out_path
        self.work = work
        self.keep_audio = keep_audio
        # Kayıt alanı (ScreencastArea) ile hedef bölge farklı olabilir; kırpma alanı göreli hesaplanır
        self.crop: tuple[int, int, int, int] | None = None
        if region and record_area:
            ax, ay, aw, ah = record_area
            rx, ry, rw, rh = region
            cx, cy = max(0, rx - ax), max(0, ry - ay)
            cw, ch = min(rw, aw - cx), min(rh, ah - cy)
            if cw > 1 and ch > 1 and (cw, ch) != (aw, ah):
                self.crop = (cx, cy, cw, ch)
        elif region:
            self.crop = tuple(region)

    def run(self):  # noqa: C901
        try:
            x, y, w, h = self.crop if self.crop else (None, None, None, None)
            vfiles: list[Path] = []
            afiles: list[Path] = []
            for i, seg in enumerate(self.segments):
                rec = Path(seg["rec"])
                if not rec.exists() or rec.stat().st_size < 1000:
                    raise RecorderError("Kayıt dosyası boş")
                if not w:
                    # Alan zaten ScreencastArea ile tam kaydedildi → kırpma/yeniden kodlama yok (çok hızlı)
                    vfiles.append(rec)
                else:
                    vout = self.work / f"v{i}.webm"
                    vf = [f"crop={w}:{h}:{x}:{y}", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
                    _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(rec), "-an",
                          "-vf", ",".join(vf), "-c:v", "libvpx", "-b:v", "0", "-crf", "10",
                          "-deadline", "good", "-cpu-used", "3", "-auto-alt-ref", "0",
                          "-pix_fmt", "yuv420p", str(vout)])
                    vfiles.append(vout)
                dur = duration_of(rec)
                aout = self.work / f"a{i}.ogg"
                if self.keep_audio:
                    # ses kaynakları: mikrofon + sistem sesi (monitör); ikisi de varsa karıştırılır
                    streams: list[str] = []
                    for key, ok in (("mic", "mic_ok"), ("sys", "sys_ok")):
                        wp = Path(seg.get(key, "") or "")
                        if seg.get(ok) and str(wp) and wp.exists() and wp.stat().st_size > 4000:
                            streams.append(str(wp))
                    dur_s = f"{max(0.2, dur):.3f}"
                    if len(streams) >= 2:
                        _run([FFMPEG, "-y", "-loglevel", "error", "-i", streams[0], "-i", streams[1],
                              "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=longest:normalize=0,apad[a]",
                              "-map", "[a]", "-t", dur_s, "-ac", "2", "-ar", "48000",
                              "-c:a", "libopus", "-b:a", "128k", str(aout)])
                    elif len(streams) == 1:
                        _run([FFMPEG, "-y", "-loglevel", "error", "-i", streams[0],
                              "-af", "apad", "-t", dur_s, "-ac", "2", "-ar", "48000",
                              "-c:a", "libopus", "-b:a", "128k", str(aout)])
                    else:
                        _run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                              "anullsrc=r=48000:cl=stereo", "-t", dur_s,
                              "-c:a", "libopus", "-b:a", "128k", str(aout)])
                    afiles.append(aout)

            def concat(files: list[Path], out: Path, extra: list[str]):
                if len(files) == 1:
                    shutil.copyfile(files[0], out)
                    return
                lst = self.work / (out.stem + ".txt")
                lst.write_text("".join(f"file '{f}'\n" for f in files), encoding="utf-8")
                _run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                      "-i", str(lst)] + extra + [str(out)])

            vall = self.work / "video.webm"
            concat(vfiles, vall, ["-c", "copy"])
            combined = self.work / "combined.webm"
            if afiles:
                aall = self.work / "audio.ogg"
                concat(afiles, aall, ["-c", "copy"])
                _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(vall), "-i", str(aall),
                      "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-shortest", str(combined)])
            else:
                shutil.copyfile(vall, combined)
            fmt = (self.out_path.suffix.lower().lstrip(".") or DEFAULT_VIDEO_FORMAT)
            if fmt == "webm":                       # zaten webm (vp8/opus) — yeniden kodlamaya gerek yok
                shutil.copyfile(combined, self.out_path)
            else:                                   # varsayılan: MP4 (H.264 + AAC) vb.
                transcode(combined, self.out_path, fmt)
            if not self.out_path.exists() or self.out_path.stat().st_size < 2000:
                raise RecorderError("Kayıt dışa aktarılamadı")
            self.done.emit(str(self.out_path))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class RecordingSession(QObject):
    """Tek bir ekran kaydı oturumu; duraklatma segmentlere bölünerek yapılır."""

    ready = pyqtSignal()          # ilk segment kayda başladı
    stateChanged = pyqtSignal(str)  # recording | paused | stopped
    elapsed = pyqtSignal(float)
    micFailed = pyqtSignal(str)
    finished = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, region: tuple[int, int, int, int] | None, fps: int, use_mic: bool,
                 out_path: Path, parent=None, record_area: tuple[int, int, int, int] | None = None,
                 use_system: bool = False):
        super().__init__(parent)
        self.region = region
        self.record_area = record_area      # yakalanacak ekran dikdörtgeni (yoksa tüm ekran)
        self.fps = int(fps)
        self.use_mic = use_mic
        self.use_system = use_system        # hoparlör çıkışı (pulse @DEFAULT_MONITOR@)
        self.out_path = Path(out_path)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.work = CACHE_DIR / "kayit" / stamp
        self.work.mkdir(parents=True, exist_ok=True)
        self.segments: list[dict] = []
        self._helper: QProcess | None = None
        self._mic: QProcess | None = None
        self._sys: QProcess | None = None
        self._seg_start = 0.0
        self._accum = 0.0
        self._state = "idle"
        self._buf = ""
        self._final: _Finalize | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._tick)
        self._pending_mic = use_mic
        self._pending_sys = use_system

    # -- genel ---------------------------------------------------------------
    @property
    def state(self) -> str:
        return self._state

    def _set_state(self, s: str):
        self._state = s
        self.stateChanged.emit(s)

    def start(self):
        self._start_segment()

    def elapsed_seconds(self) -> float:
        if self._state == "recording":
            return self._accum + (time.monotonic() - self._seg_start)
        return self._accum

    def _tick(self):
        self.elapsed.emit(self.elapsed_seconds())

    # -- segment --------------------------------------------------------------
    def _start_segment(self):
        i = len(self.segments)
        rec = self.work / f"seg{i}.webm"
        mic_wav = self.work / f"mic{i}.wav"
        sys_wav = self.work / f"sys{i}.wav"
        seg = {"rec": str(rec), "mic": str(mic_wav), "mic_ok": False,
               "sys": str(sys_wav), "sys_ok": False}
        self.segments.append(seg)
        self._helper = QProcess(self)
        self._helper.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._helper.readyReadStandardOutput.connect(self._on_helper_out)
        if self.record_area is None:
            g = QGuiApplication.primaryScreen().geometry()
            self.record_area = (g.x(), g.y(), g.width(), g.height())
        area_arg = ",".join(str(int(v)) for v in self.record_area)
        self._helper.start(SYSTEM_PYTHON, [str(HELPERS / "screencast.py"), str(rec), str(self.fps), area_arg])
        self._wait_ready = True
        self._seg_start = time.monotonic()
        if self._pending_mic:
            self._mic = self._start_audio("default", mic_wav)
            QTimer.singleShot(1200, lambda s=seg, p=self._mic: self._check_audio(s, "mic_ok", p, True))
        if self._pending_sys:
            self._sys = self._start_audio("@DEFAULT_MONITOR@", sys_wav)
            QTimer.singleShot(1200, lambda s=seg, p=self._sys: self._check_audio(s, "sys_ok", p, False))
        self._set_state("recording")
        self._timer.start()
        QTimer.singleShot(600, self.ready.emit)

    def _start_audio(self, device: str, wav: Path) -> QProcess:
        """Pulse/PipeWire aygıtından (mikrofon: `default`, hoparlör çıkışı: `@DEFAULT_MONITOR@`) WAV kaydeder."""
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.start(FFMPEG, ["-hide_banner", "-loglevel", "error", "-f", "pulse", "-i", device,
                         "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-y", str(wav)])
        return p

    def _check_audio(self, seg: dict, key: str, proc: QProcess, is_mic: bool):
        if proc is None:
            return
        if proc.state() == QProcess.ProcessState.NotRunning:
            seg[key] = False
            if is_mic:
                self.micFailed.emit("Mikrofon açılamadı; kayıt sessiz devam ediyor.")
            elif not self.use_mic:          # sistem sesi tek kaynaksa bilgilendir
                self.micFailed.emit("Sistem sesi yakalanamadı; kayıt sessiz devam ediyor.")
        else:
            seg[key] = True

    def _on_helper_out(self):
        if not self._helper:
            return
        data = bytes(self._helper.readAllStandardOutput()).decode("utf-8", "replace")
        self._buf += data
        if "READY" in self._buf:
            self._buf = ""
        if "ERR" in self._buf.lower() and "ready" not in self._buf.lower():
            pass

    def _stop_segment(self):
        if self._state != "recording":
            return
        self._accum += time.monotonic() - self._seg_start
        if self._helper:
            try:
                self._helper.write(b"STOP\n")
                self._helper.waitForFinished(6000)
            except Exception:  # noqa: BLE001
                pass
            if self._helper.state() != QProcess.ProcessState.NotRunning:
                self._helper.kill()
                self._helper.waitForFinished(1000)
            self._helper = None
        for attr in ("_mic", "_sys"):
            proc = getattr(self, attr)
            if proc is None:
                continue
            try:
                proc.write(b"q\n")
                if not proc.waitForFinished(3000):
                    proc.terminate()
                    proc.waitForFinished(1500)
            except Exception:  # noqa: BLE001
                pass
            setattr(self, attr, None)

    # -- kullanıcı denetimleri ---------------------------------------------------
    def pause(self):
        if self._state != "recording":
            return
        self._stop_segment()
        self._timer.stop()
        self._set_state("paused")
        self.elapsed.emit(self._accum)

    def resume(self):
        if self._state != "paused":
            return
        self._start_segment()
        self._set_state("recording")

    def stop(self):
        if self._state == "stopped":
            return
        self._stop_segment()
        self._timer.stop()
        self._set_state("stopped")
        self.elapsed.emit(self._accum)
        self._final = _Finalize(list(self.segments), self.region, self.out_path, self.work,
                                keep_audio=(self.use_mic or self.use_system), record_area=self.record_area)
        self._final.done.connect(self._on_done)
        self._final.failed.connect(self._on_fail)
        self._final.start()

    def abort(self):
        """Kaydı iptal et: dönüştürme/sonlandırma yapmadan süreçleri kes, çalışma klasörünü sil.

        Not: `stop()` sonlandırma işini ayrı bir QThread'de yapar; pencere/oturum o thread
        bitmeden yok edilirse Qt çökebilir. İptalde bu yüzden hiç finalize başlatılmaz."""
        self._timer.stop()
        for p in (self._helper, self._mic, self._sys):
            if p is None:
                continue
            try:
                if p.state() != QProcess.ProcessState.NotRunning:
                    p.kill()
                    p.waitForFinished(1500)
            except Exception:  # noqa: BLE001
                pass
        self._helper = None
        self._mic = None
        if self._state != "stopped":
            self._set_state("stopped")
        self.cleanup_work()

    def _on_done(self, path: str):
        self.finished.emit(path)

    def _on_fail(self, msg: str):
        self.failed.emit(msg)

    def cleanup_work(self):
        try:
            shutil.rmtree(self.work, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass
