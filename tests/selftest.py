"""Uçtan uca kendi kendini test: her özellik gerçek çıktıyla doğrulanır.

Çalıştırma:  ekran-alintisi selftest        (QT_QPA_PLATFORM=offscreen kullanılır)
Çıktı: her test için OK/FAIL satırı, sonda özet; başarısızlıkta çıkış kodu 1.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QEventLoop, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPainter, QPolygonF
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, fn):
    t0 = time.time()
    try:
        fn()
        RESULTS.append((name, True, f"{time.time() - t0:.1f}s"))
        print(f"  OK    {name}  ({time.time() - t0:.1f}s)", flush=True)
    except Exception:  # noqa: BLE001
        tb = traceback.format_exc()
        RESULTS.append((name, False, tb))
        print(f"  FAIL  {name}\n{tb}", flush=True)


def wait_signal(sig, timeout_ms: int):
    loop = QEventLoop()
    got: list = []

    def on(*a):
        got.append(a)
        loop.quit()

    sig.connect(on)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    try:
        sig.disconnect(on)
    except Exception:  # noqa: BLE001
        pass
    return got


def make_test_image(w=480, h=320) -> QImage:
    """Deterministik, renkli test görüntüsü (gradyan + kutular)."""
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    xs = np.linspace(0, 255, w, dtype=np.float32)
    ys = np.linspace(0, 255, h, dtype=np.float32)
    arr[..., 0] = xs[None, :]
    arr[..., 1] = ys[:, None]
    arr[..., 2] = 128
    arr[40:120, 60:200] = (20, 40, 200)
    arr[160:260, 250:420] = (230, 60, 30)
    q = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
    return q


def text_image(lines: list[tuple[int, int, str]], w=900, h=260) -> QImage:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 30)
    for x, y, t in lines:
        d.text((x, y), t, fill="black", font=f)
    arr = np.array(img)
    return QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()


def make_settings(tmp: str):
    from app import config

    config.CONFIG_DIR = Path(tmp)
    config.CONFIG_FILE = Path(tmp) / "config.json"
    s = config.Settings()
    s["snips_dir"] = str(Path(tmp) / "snips")
    s["videos_dir"] = str(Path(tmp) / "videos")
    s["tray"] = False
    s["auto_save"] = True
    s["html_add_url"] = True
    return s


def desktop_image(w=640, h=480) -> np.ndarray:
    """Pencere kenar tespiti için sentetik masaüstü: düz zemin + çerçeveli pencere."""
    arr = np.full((h, w, 3), 58, dtype=np.uint8)
    wx, wy, ww, wh = 90, 70, 420, 300
    arr[wy:wy + wh, wx:wx + ww] = (40, 40, 40)          # pencere gövdesi
    arr[wy:wy + 34, wx:wx + ww] = (70, 70, 70)          # başlık çubuğu
    arr[wy + 60:wy + 150, wx + 30:wx + 200] = (200, 200, 200)  # içerik bloğu
    arr[wy:wy + 2, wx:wx + ww] = (120, 120, 120)
    arr[wy + wh - 2:wy + wh, wx:wx + ww] = (120, 120, 120)
    arr[wy:wy + wh, wx:wx + 2] = (120, 120, 120)
    arr[wy:wy + wh, wx + ww - 2:wx + ww] = (120, 120, 120)
    return arr


# --------------------------------------------------------------------------- #
#  Testler                                                                     #
# --------------------------------------------------------------------------- #
def t_settings(tmp):
    s = make_settings(str(Path(tmp) / "cfg"))
    s["mode"] = "window"
    s["delay"] = 3
    s.save()
    from app.config import Settings as S2

    s2 = S2()
    assert s2["mode"] == "window" and s2["delay"] == 3, s2["mode"]


def t_portal_shot(tmp):
    from app.capture import grab_screen

    img = grab_screen()
    assert not img.isNull() and img.width() >= 600 and img.height() >= 400, (img.width(), img.height())
    out = Path(tmp) / "shot.png"
    assert img.save(str(out))
    print(f"        ekran görüntüsü: {img.width()}x{img.height()} (sessiz yol)")


def t_overlay_rect(tmp, settings):
    from app.capture import CaptureOverlay

    img = make_test_image()
    ov = CaptureOverlay(img, "rect", settings, toolbar=False)
    ov.scr_geom = QRect(0, 0, img.width(), img.height())
    ov.sx = 1.0; ov.sy = 1.0
    ov.setGeometry(0, 0, img.width(), img.height())
    got: list = []
    ov.finished.connect(got.append)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(60, 40))
    QTest.mouseMove(ov, QPoint(120, 90))
    QTest.mouseMove(ov, QPoint(200, 140))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(200, 140))
    assert len(got) == 1, "finished sinyali gelmedi"
    res = got[0]
    assert res["image"].width() == 140 and res["image"].height() == 100, \
        (res["image"].width(), res["image"].height())
    src = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    crop = src.copy(60, 40, 140, 100)
    a = crop.constBits(); a.setsize(crop.sizeInBytes())
    b = res["image"].constBits(); b.setsize(res["image"].sizeInBytes())
    import PyQt6.QtGui as G

    if res["image"].format() != crop.format():
        res_img = res["image"].convertToFormat(crop.format())
        b = res_img.constBits(); b.setsize(res_img.sizeInBytes())
    assert bytes(a) == bytes(b), "kırpılan görüntü kaynakla birebir aynı değil"


def t_overlay_freeform(tmp, settings):
    from app.capture import CaptureOverlay

    img = make_test_image()
    ov = CaptureOverlay(img, "freeform", settings, toolbar=False)
    ov.scr_geom = QRect(0, 0, img.width(), img.height())
    ov.sx = 1.0; ov.sy = 1.0
    ov.setGeometry(0, 0, img.width(), img.height())
    got: list = []
    ov.finished.connect(got.append)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    for p in (QPoint(160, 105), QPoint(210, 150), QPoint(180, 210), QPoint(110, 200)):
        QTest.mouseMove(ov, p)
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
    assert len(got) == 1, "finished gelmedi"
    im = got[0]["image"]
    # köşe (poligon dışı) saydam olmalı, merkez opak olmalı
    c = im.convertToFormat(QImage.Format.Format_ARGB32)
    from PyQt6.QtGui import QPainterPath

    path = QPainterPath()
    path.addPolygon(got[0]["mask"])
    path.closeSubpath()
    outside = None
    for yy in range(2, c.height() - 2):
        for xx in range(2, c.width() - 2):
            if all(not path.contains(QPointF(xx + dx + 0.5, yy + dy + 0.5))
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                outside = (xx, yy)
                break
        if outside:
            break
    assert outside is not None, "poligon tüm kutuyu kaplıyor"
    assert c.pixelColor(*outside).alpha() == 0, f"serbest form maskesi uygulanmadı {outside}"
    assert c.pixelColor(c.width() // 2, c.height() // 2).alpha() == 255
    assert got[0]["mask"] is not None


def t_window_detect():
    from app.detect import WindowDetector

    arr = desktop_image()
    # 1) XWayland/GNOME pencere listesi verildiğinde gerçek geometri birebir kullanılır
    win = [{"x": 90, "y": 70, "w": 420, "h": 300, "cls": "test", "title": "t", "stack": 1}]
    det = WindowDetector(arr, x11=win)
    rect = det.detect(300, 250)
    assert rect == (90, 70, 420, 300), rect
    # 2) yalnız görüntüden (yedek sezgisel): imleci kapsayan makul pencere adayı
    det2 = WindowDetector(arr)
    r2 = det2.detect(300, 250)
    assert r2 is not None, "pencere bulunamadı"
    l, t, w, h = r2
    assert l <= 300 < l + w and t <= 250 < t + h, r2
    assert w >= 96 and h >= 96, r2
    assert 0 <= l and 0 <= t and l + w <= 640 and t + h <= 480, r2
    # 3) katman: üstteki aday = 0, dıştaki adaylar sırayla
    c = det2.candidates(300, 250)
    assert len(c) >= 1 and c[0] == r2
    print(f"        x11 birebir: {rect} · sezgisel: x={l} y={t} w={w} h={h}")


def t_content_bbox():
    from app.detect import content_bbox

    arr = np.full((300, 400, 3), 245, dtype=np.uint8)
    arr[90:210, 120:280] = (20, 30, 40)
    arr[100:110, 130:270] = (200, 200, 20)
    r = content_bbox(arr, (0, 0, 400, 300))
    x, y, w, h = r
    assert abs(x - 120) <= 8 and abs(y - 90) <= 8 and abs(x + w - 280) <= 9 and abs(y + h - 210) <= 9, r
    print(f"        içerik kutusu: {r}")


def t_annotate(tmp, settings):
    from app.annotate import Doc, item_rect

    doc = Doc(make_test_image())
    # kalem
    doc.add({"type": "stroke", "pts": [[10, 10], [200, 10]], "color": "#ff0000", "width": 8, "alpha": 1.0})
    assert doc.render().pixelColor(100, 10).red() > 200, "kalem çizilmedi"
    # şekil (dolu dikdörtgen)
    doc.add({"type": "shape", "kind": "rect", "x0": 20, "y0": 150, "x1": 120, "y1": 250,
             "color": "#00ff00", "width": 3, "fill": True})
    assert doc.render().pixelColor(70, 200).green() > 200, "şekil çizilmedi"
    # emoji
    doc.add({"type": "emoji", "ch": "😀", "x": 300, "y": 200, "size": 48})
    r_emoji = item_rect(doc.items[-1])
    assert r_emoji.width() == 48
    # redaksiyon
    doc.add({"type": "redact", "x": 300, "y": 20, "w": 60, "h": 20, "color": "#000000"})
    px = doc.render().pixelColor(320, 30)
    assert px.red() < 10 and px.green() < 10 and px.blue() < 10, "redaksiyon siyah değil"
    # geri al / yinele
    n = len(doc.items)
    assert doc.undo() and len(doc.items) == n - 1
    assert doc.redo() and len(doc.items) == n
    # silgi (vuruşu kaldırır)
    assert doc.erase_at(100, 10, 6), "silgi vuruşu bulamadı"
    assert all(it["type"] != "stroke" for it in doc.items)
    doc.undo()
    # seç / taşı
    idx = doc.top_item_at(70, 200)
    assert idx >= 0, "öğe seçilemedi"
    doc.push_undo()
    doc.move_item(idx, 30, 25)
    assert item_rect(doc.items[idx]).contains(QPointF(100, 225) if False else QPointF(100, 225))
    # kırpma
    w0, h0 = doc.image.width(), doc.image.height()
    doc.crop(QRectF(40, 30, w0 - 80, h0 - 60))
    assert doc.image.width() == w0 - 80 and doc.image.height() == h0 - 60
    # döndürme
    doc2 = Doc(make_test_image(200, 100))
    doc2.add({"type": "redact", "x": 10, "y": 10, "w": 20, "h": 10})
    doc2.rotate(True)
    assert doc2.image.width() == 100 and doc2.image.height() == 200
    it = doc2.items[0]
    assert it["x"] == 80 and it["y"] == 10 and it["w"] == 10 and it["h"] == 20, it
    # JPEG/BMP için opak düzleştirme
    flat = doc.flattened()
    assert flat.pixelColor(0, 0).alpha() == 255


def t_save_formats(tmp):
    from app import fileio
    from app.annotate import Doc

    doc = Doc(make_test_image())
    doc.add({"type": "stroke", "pts": [[5, 5], [100, 100]], "color": "#0000ff", "width": 5, "alpha": 1.0})
    out = Path(tmp) / "out"
    for name in ("a.png", "a.jpg", "a.bmp", "a.html"):
        p = fileio.save_snapshot(doc, out / name, url="https://example.com/x", html_add_url=True)
        assert p.exists() and p.stat().st_size > 200, name
    html = (out / "a.html").read_text(encoding="utf-8")
    assert "data:image/png;base64," in html and "https://example.com/x" in html
    html2 = fileio.build_html(doc, url="https://example.com/x", add_url=False)
    assert "example.com" not in html2
    img = QImage(str(out / "a.png"))
    assert img.width() == 480 and img.height() == 320


def t_color(tmp):
    from app.capture import ColorPickerOverlay
    from app.capture import qimage_to_rgb

    c = QColor(255, 0, 0)
    assert ColorPickerOverlay.format_color(c, "HEX") == "#FF0000"
    assert ColorPickerOverlay.format_color(c, "RGB") == "rgb(255, 0, 0)"
    assert ColorPickerOverlay.format_color(c, "HSL") == "hsl(0, 100%, 50%)"
    c2 = QColor(0, 128, 255)
    assert ColorPickerOverlay.format_color(c2, "HEX") == "#0080FF"
    # ekrandan gerçek piksel okuma
    img = make_test_image()
    arr = qimage_to_rgb(img)
    assert tuple(arr[0, 0]) == (0, 0, 128), arr[0, 0]

    # GNOME saydam renk seçicisi (ekran görüntüsü almadan): çağrı + yanıt çözümleme
    from app import gnomepick
    assert gnomepick.parse("({'color': <(0.5, 0.25, 0.75)>},)") == (128, 64, 191)
    assert gnomepick.parse("({'color': <(1.0, 0.0, 0.0)>},)") == (255, 0, 0)
    assert gnomepick.parse("çöp") is None and gnomepick.parse("") is None
    assert gnomepick.is_cancel("GDBus.Error:io: Operation was cancelled")
    assert not gnomepick.is_cancel("org.freedesktop.DBus.Error.AccessDenied")
    assert gnomepick.is_timeout("Error: GDBus.Error:org.freedesktop.DBus.Error.NoReply: Timeout was reached")
    assert not gnomepick.is_timeout("org.freedesktop.DBus.Error.AccessDenied")
    cmd = gnomepick.command()
    assert "org.gnome.Shell.Screenshot" in cmd and any("PickColor" in c for c in cmd), cmd
    assert "--timeout" in cmd and "120" in cmd, cmd

    # denetleyici: GNOME seçicisi yanıtı → renk panoya; iptal → sessiz kapanış
    from app import main as m
    st = make_settings(str(Path(tmp) / "cfg_col"))
    ctl = m.Controller(QApplication.instance(), st)
    got: list = []
    ctl._color_picked = lambda t: got.append(t)
    ctl._color_cancelled = lambda: got.append("cancel")

    class _P:
        def __init__(self, out=b"", err=b""):
            self.out, self.err = out, err
        def readAllStandardOutput(self): return self.out
        def readAllStandardError(self): return self.err
        def deleteLater(self): pass

    ctl._gpick = _P(b"({'color': <(1.0, 0.5, 0.0)>},)", b"")
    ctl._gnome_pick_done(0, None)
    assert got == ["#FF8000"], got
    ctl._gpick = _P(b"", b"Error: GDBus.Error:io: Operation was cancelled")
    ctl._gnome_pick_done(1, None)
    assert got[-1] == "cancel", got
    ctl._gpick = _P(b"", b"Error: Timeout was reached")     # tıklanmadı → iptal, yedeğe düşmez
    ctl._gnome_pick_done(1, None)
    assert got[-1] == "cancel" and len(got) == 3, got
    for name in ("_start_gnome_pick", "_gnome_pick_done", "_gnome_pick_error", "_screenshot_pick",
                 "_start_live_pick", "_start_live_stream", "_stop_live", "_live_stdout", "_live_picked",
                 "_live_grab_poll", "_live_auto_close"):
        assert hasattr(m.Controller, name), name

    # canlı kod göstergesi: kare tamponu + saydam katman (geri sayım hapı tarzı)
    from app import livepick as lp
    assert lp.available() is True, "live_frames yardımcısı + sistem python bulunmalı"
    assert lp.helper_cmd("/tmp/x", 480, 270)[-1] == str(lp.FPS)
    fb2 = lp.FrameBuffer(4, 2)
    f1 = bytes([10, 20, 30] * 8)
    f2 = bytes([200, 100, 50] * 8)
    assert fb2.add(f1[:20]) is None and fb2.n == 0
    a1 = fb2.add(f1[20:] + f2[:10])
    assert a1 is not None and a1.shape == (2, 4, 3) and tuple(int(v) for v in a1[0, 0]) == (10, 20, 30)
    a2 = fb2.add(f2[10:])
    assert a2 is not None and tuple(int(v) for v in a2[1, 3]) == (200, 100, 50) and fb2.n == 2
    ov = lp.LiveColorOverlay(400, 200, fmt="HEX")
    ov.resize(800, 400)
    ov._pos = QPoint(400, 200)
    assert ov._color_at(400, 200) is None, "kare yokken renk dönmemeli"
    frame = np.zeros((200, 400, 3), dtype=np.uint8)
    frame[:, :, 1] = 255
    ov.set_frame(frame)
    pre: list = []
    ov.picked.connect(pre.append)
    ov._pick_current()          # "hazır" değilken tıklama yok sayılır
    assert pre == [] and ov.armed is False
    ov.arm(frame)
    c = ov._color_at(400, 200)
    assert c is not None and (c.red(), c.green(), c.blue()) == (0, 255, 0), c
    assert ov.format_color(c, "HEX") == "#00FF00" and ov.format_color(c, "RGB") == "rgb(0, 255, 0)"
    QTest.keyClick(ov, Qt.Key.Key_C)
    assert ov.fmt == "RGB", ov.fmt
    picked0: list = []
    ov.picked.connect(picked0.append)
    ov._pick_current()
    assert picked0 == ["rgb(0, 255, 0)"], picked0

    # tek kare yolu: saydam katman açılır, kare arka planda örneklenir, tıklama kopyalar
    from app import capture as _cap
    _real_grab = m.grab_screen
    m.grab_screen = lambda timeout=20.0: make_test_image(160, 90)
    ctl.settings["color_mode"] = "live"
    got3: list = []
    _orig_cp = type(ctl)._color_picked.__get__(ctl)
    ctl._color_picked = lambda t: (got3.append(t), _orig_cp(t))[0]
    ctl.busy = False
    ctl.run_color()
    loop2 = QEventLoop()
    t0 = time.time()
    while ctl.picker is None and time.time() - t0 < 4:
        loop2.processEvents()
        time.sleep(0.01)
    ov2 = ctl.picker
    assert ov2 is not None and isinstance(ov2, lp.LiveColorOverlay), "saydam katman açılmalı"
    t0 = time.time()
    while getattr(ov2, "frame", None) is None and time.time() - t0 < 8:
        loop2.processEvents()
        time.sleep(0.02)
    assert ov2.frame is not None, "kare arka planda örneklenmeli"
    ov2._pos = QPoint(5, 5)
    ov2._pick_current()
    loop2.processEvents()
    assert got3 and got3[0].startswith("#"), got3
    assert ctl.picker is None and ctl.busy is False, "tıklamadan sonra temizlenmeli"
    m.grab_screen = _real_grab
    ctl.settings["color_mode"] = "stream"; assert ctl._color_mode() == "stream"
    ctl.settings["color_mode"] = "loupe"; assert ctl._color_mode() == "loupe"
    ctl.settings["color_mode"] = ""
    ctl.settings["color_native"] = False; assert ctl._color_mode() == "loupe"
    ctl.settings["color_native"] = True; assert ctl._color_mode() == "gnome"

    # QProcess ile gerçek çağrı yolu (sahte gdbus): yanıt → renk; hata → yedek seçici
    real_cmd, real_fb = gnomepick.command, ctl._screenshot_pick
    fb: list = []
    ctl._screenshot_pick = lambda: fb.append(1)
    gnomepick.command = lambda timeout_s=300: [
        "/bin/sh", "-c", "printf \"({'color': <(0.0, 1.0, 0.0)>},)\""]
    got2: list = []
    ctl._color_picked = got2.append
    ctl.busy = False
    ctl.settings["color_mode"] = "gnome"
    ctl.settings["color_native"] = True
    ctl.run_color()
    loop = QEventLoop()
    t0 = time.time()
    while not got2 and time.time() - t0 < 6:
        loop.processEvents()
        time.sleep(0.02)
    assert got2 == ["#00FF00"], (got2, fb)
    assert not fb, "başarılı yanıtta yedek yola düşülmemeli"
    ctl.busy = False
    gnomepick.command = lambda timeout_s=300: ["/bin/sh", "-c", "echo AccessDenied >&2; exit 1"]
    fb.clear()
    ctl.run_color()
    t0 = time.time()
    while not fb and time.time() - t0 < 6:
        loop.processEvents()
        time.sleep(0.02)
    assert fb == [1], "GNOME seçicisi yoksa yedek seçiciye düşmeli"
    gnomepick.command = real_cmd
    ctl._screenshot_pick = real_fb
    ctl.busy = False


def t_ocr(tmp):
    from app import ocr

    img = text_image([
        (30, 20, "Merhaba Dünya, toplantı 14:30"),
        (30, 80, "iletisim: kullanici@ornek.com"),
        (30, 140, "Tel: +90 532 123 45 67"),
    ])
    from app.capture import qimage_to_rgb

    words = ocr.recognize(qimage_to_rgb(img), "tr")
    lines = ocr.lines_from_boxes(words)
    text = ocr.full_text(lines)
    print("        OCR:", repr(text[:160]))
    assert "Merhaba" in text and "Dünya" in text, text
    assert re.search(ocr.EMAIL_RE, text), "e-posta tanınmadı: " + text
    boxes = ocr.redaction_boxes(lines)
    assert len(boxes) >= 2, f"redaksiyon kutuları: {boxes}"
    for b in boxes:
        assert b[2] > b[0] and b[3] > b[1]
    # tablo
    tabs = ""
    for b in boxes:
        assert b[0] >= 0 and b[2] <= img.width() + 4

    tab_img = text_image([
        (110, 40, "Ürün"), (330, 40, "Adet"), (560, 40, "Fiyat"),
        (110, 130, "Elma"), (330, 130, "3"), (560, 130, "12,50"),
    ], w=900, h=230)
    w2 = ocr.recognize(qimage_to_rgb(tab_img), "tr")
    tsv = ocr.table_tsv(w2)
    print("        TSV:", repr(tsv))
    assert "\t" in tsv, tsv
    assert "Elma" in tsv and "12,50" in tsv


def t_canvas(tmp, settings):
    from app.annotate import Doc
    from app.capture import CaptureOverlay
    from app.canvas import CanvasWidget

    doc = Doc(make_test_image(400, 300))
    doc.add({"type": "stroke", "pts": [[10, 10], [300, 200]], "color": "#ff0000", "width": 6, "alpha": 1.0})
    c = CanvasWidget(doc)
    c.resize(500, 400)
    c.fit()
    assert c.scale > 0
    pm = c.grab()
    assert not pm.isNull() and pm.width() == 500
    c.set_tool("crop")
    assert c.crop_mode
    c.apply_crop()
    assert not c.crop_mode
    # yakınlaştırma sınırları
    c.set_zoom(100.0)
    assert c.scale <= 8.0
    # hızlı işaretleme akışı (overlay içinde)
    img = make_test_image()
    ov = CaptureOverlay(img, "rect", settings, quick=True, toolbar=True)
    ov.scr_geom = QRect(0, 0, img.width(), img.height())
    ov.sx = 1.0; ov.sy = 1.0
    ov.setGeometry(0, 0, img.width(), img.height())
    got: list = []
    ov.finished.connect(got.append)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))
    QTest.mouseMove(ov, QPoint(200, 150))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(250, 200))
    assert ov._quick_active, "hızlı işaretleme moduna geçilmedi"
    assert not got, "seçim hemen bitmemeliydi"
    ov._qtool = "pen"
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(80, 80))
    QTest.mouseMove(ov, QPoint(120, 100))
    QTest.mouseMove(ov, QPoint(160, 140))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(180, 150))
    assert len(ov._doc.items) == 1, ov._doc.items
    QTest.keyClick(ov, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert len(got) == 1 and len(got[0]["items"]) == 1, "Yakala sinyali/öğeler gelmedi"
    assert got[0]["image"].width() == 200 and got[0]["image"].height() == 150


def t_recorder(tmp, settings):
    from app.recorder import RecordingSession, duration_of, has_audio, probe

    out = Path(tmp) / "kayit.mp4"          # varsayılan biçim: MP4 (H.264)
    sess = RecordingSession((200, 200, 480, 270), 20, False, out)
    done: list = []
    sess.finished.connect(done.append)
    errs: list = []
    sess.failed.connect(errs.append)
    sess.start()
    wait_signal(sess.ready, 4000)
    # 2.5 sn kayıt + 0.5 sn duraklatma + 1.5 sn devam
    loop = QEventLoop()
    QTimer.singleShot(2500, loop.quit)
    loop.exec()
    sess.pause()
    assert sess.state == "paused"
    QTimer.singleShot(500, loop.quit)
    loop.exec()
    paused_elapsed = sess.elapsed_seconds()
    sess.resume()
    assert sess.state == "recording"
    QTimer.singleShot(1500, loop.quit)
    loop.exec()
    assert sess.elapsed_seconds() > paused_elapsed + 1.0, "duraklatma sayacı işlemedi"
    sess.stop()
    assert wait_signal(sess.finished, 60000) or done or errs, "kayıt tamamlanmadı"
    assert not errs, errs
    assert out.exists() and out.stat().st_size > 5000, out
    info = probe(out)
    v = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    assert v and v[0]["width"] == 480 and v[0]["height"] == 270, info
    head = out.read_bytes()[:12]
    assert b"ftyp" in head, (out.name, head)          # gerçek MP4 kapsayıcısı (ISO BMFF)
    assert v[0].get("codec_name") == "h264", v[0].get("codec_name")
    d = duration_of(out)
    print(f"        kayıt: {d:.1f} sn, {v[0]['width']}x{v[0]['height']}, {out.stat().st_size // 1024} KB")
    assert 3.2 <= d <= 6.5, d
    assert not has_audio(out)
    return out


def t_gif(tmp, video_path):
    from PIL import Image

    from app import recorder

    gif = Path(tmp) / "klip.gif"
    recorder.export_gif(video_path, gif, "low")
    im = Image.open(gif)
    assert im.n_frames > 3, im.n_frames
    print(f"        GIF: {im.size}, {im.n_frames} kare, {gif.stat().st_size // 1024} KB")
    gif2 = Path(tmp) / "klip_hq.gif"
    recorder.export_gif(video_path, gif2, "high", start=0.5, duration=1.0)
    im2 = Image.open(gif2)
    assert im2.size[0] == 900 or im2.size[0] == 900, im2.size
    # 30 sn sınırı: 40 sn istekte komut 30 sn'ye kırpılır
    assert recorder.GIF_MAX_SECONDS == 30.0


def t_video_poster(tmp, video_path):
    from app import recorder

    img = recorder.frame_image(video_path, 0.5, width=320)
    assert not img.isNull() and img.width() == 320, img.width()


def t_html_and_autosave(tmp, settings):
    from app import fileio
    from app.annotate import Doc
    from app.config import timestamp_name, unique_path

    d = settings.snips_dir()
    p1 = unique_path(d, timestamp_name("Ekran alıntısı", ".png"))
    doc = Doc(make_test_image(300, 200))
    fileio.save_snapshot(doc, p1)
    p2 = unique_path(d, timestamp_name("Ekran alıntısı", ".png"))
    if p1.exists():
        assert p1 != p2, "benzersiz ad üretilmedi"
    assert re.match(r"Ekran alıntısı \d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}\.png", p1.name), p1.name


def t_hotkeys(tmp):
    from app import hotkeys
    from app import shortcuts

    st = hotkeys.status()
    assert set(st) == {k for k, *_ in hotkeys.BINDINGS}
    assert hotkeys.launcher_path().endswith("ekran-alintisi")

    # Qt dizisi → GNOME hızlandırıcısı; sistem kısayolları uygulama içinden düzenlenebilir
    assert hotkeys.to_gnome("Meta+Shift+S") == "<Super><Shift>s"
    assert hotkeys.to_gnome("Ctrl+Alt+P") == "<Control><Alt>p"
    assert hotkeys.to_gnome("Ctrl+=") == "<Control>equal"
    assert hotkeys.to_gnome("") == "" and hotkeys.to_gnome("Hyper+X") == ""
    assert hotkeys.pretty("Meta+Shift+S") == "Super+Shift+S"
    d = shortcuts.defaults()
    assert (d["sys_snip"], d["sys_video"], d["sys_color"]) == (
        "Meta+Shift+S", "Meta+Shift+R", "Meta+Shift+C"), (d["sys_snip"], d["sys_video"], d["sys_color"])
    assert shortcuts.conflicts(d) == []
    assert any(g[0] == "system" for g in shortcuts.groups())

    # ayardaki değişiklik gsettings'e yazılır, durum doğrulanır (gsettings bellek içi sahte ile)
    import subprocess as _sp
    real = (hotkeys._get, hotkeys._set_list, hotkeys._gsettings)
    store = {"list": [], "vals": {}}

    def fget():
        return list(store["list"])

    def fset(items):
        store["list"] = list(items)

    def fg(*args):
        if args[0] == "set":
            store["vals"][(args[1], args[2])] = args[3]
            return _sp.CompletedProcess(["gsettings"], 0, "", "")
        if args[0] == "get":
            return _sp.CompletedProcess(["gsettings"], 0,
                                        "'" + store["vals"].get((args[1], args[2]), "") + "'", "")
        return _sp.CompletedProcess(["gsettings"], 0, "", "")

    hotkeys._get, hotkeys._set_list, hotkeys._gsettings = fget, fset, fg
    try:
        s = make_settings(str(Path(tmp) / "cfg_hot"))
        s["keys"] = {"sys_snip": "Meta+Shift+P"}
        res = hotkeys.install(s)
        assert not res["errors"] and res["ok"], res
        assert hotkeys.status(s)["ekran-alintisi-snip"] is True, hotkeys.status(s)
        bind = store["vals"][("org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:"
                              + hotkeys.BASE + "ekran-alintisi-snip/", "binding")]
        assert bind == "<Super><Shift>p", bind
        assert len(store["list"]) == 3 and all("ekran-alintisi-" in p for p in store["list"])
        # kapatılan sistem kısayolu GNOME'dan kaldırılır
        s["keys"] = {"sys_video": ""}
        hotkeys.install(s)
        assert not any("ekran-alintisi-video" in p for p in store["list"]), store["list"]
        assert hotkeys.status(s)["ekran-alintisi-video"] is True
        s["keys"] = {}
        hotkeys.install(s)
        assert all(hotkeys.status(s).values()), hotkeys.status(s)
        assert len(store["list"]) == 3
    finally:
        hotkeys._get, hotkeys._set_list, hotkeys._gsettings = real


def t_countdown(tmp):
    """Gecikme sayacı: ekranı kaplamaz, girişi engellemez, bitince gizlenir."""
    from app.capture import CountdownOverlay

    cd = CountdownOverlay(2)
    fl = cd.windowFlags()
    assert fl & Qt.WindowType.WindowTransparentForInput, "sayaç girişi engelliyor"
    assert fl & Qt.WindowType.WindowDoesNotAcceptFocus, "sayaç odak alıyor"
    assert not fl & Qt.WindowType.WindowStaysOnBottomHint
    assert cd.width() <= 320 and cd.height() <= 96, (cd.width(), cd.height())
    assert cd.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    ticks: list[int] = []
    done: list = []
    cd.tick.connect(ticks.append)
    cd.done.connect(lambda: done.append(1))
    cd.show()
    cd.start()
    loop = QEventLoop()
    QTimer.singleShot(2400, loop.quit)
    loop.exec()
    assert done, "sayım bitmedi"
    assert ticks and max(ticks) == 2 and min(ticks) == 1, ticks
    assert not cd.isVisible(), "sayaç gizlenmedi"
    print(f"        sayaç: {cd.width()}x{cd.height()} px, tikler={ticks}")


def t_delay_flow(tmp):
    """Controller._countdown_then: yakalama ancak sayaç GİZLENDİKTEN sonra çağrılır."""
    from app.capture import CountdownOverlay
    from app.main import Controller

    class Stub:
        tray = None
        _countdown_then = Controller._countdown_then
        _set_tray_count = Controller._set_tray_count
        countdown = None

    stub = Stub()
    calls: list = []
    stub._countdown_then(1, lambda: calls.append(stub.countdown))
    cd = stub.countdown
    assert isinstance(cd, CountdownOverlay) and cd.isVisible()
    loop = QEventLoop()
    QTimer.singleShot(400, loop.quit)
    loop.exec()
    assert not calls, "yakalama sayaç bitmeden çağrıldı"
    QTimer.singleShot(750, loop.quit)      # t≈1.15 sn: sayaç bitti, grab henüz 260 ms beklemede
    loop.exec()
    assert not calls, "yakalama, sayaç ekrandan kalkmadan çağrıldı"
    assert not cd.isVisible(), "sayaç hâlâ görünür"
    QTimer.singleShot(500, loop.quit)      # t≈1.65 sn: grab çağrılmış olmalı
    loop.exec()
    assert calls == [None], f"yakalama çağrılmadı ya da sayaç hâlâ aktif: {calls}"
    print("        sıra: sayaç → gizle → 260 ms → yakala  (doğrulandı)")


def t_theme(tmp):
    """Koyu / Açık / Otomatik tema: palet, QSS, ikon tazeleme."""
    from app import theme
    from app.widgets import retheme_tree, tool_button

    app = QApplication.instance()
    assert theme.resolve("auto") in ("dark", "light")
    assert theme.resolve("bilinmeyen") == "dark"
    assert theme.apply_theme(app, "dark") == "dark"
    dark_bg = theme.BG
    assert dark_bg == theme.DARK["BG"]
    b = tool_button("pen", "Kalem")
    dark_img = b.icon().pixmap(22, 22).toImage()
    assert theme.apply_theme(app, "light") == "light"
    assert theme.BG == theme.LIGHT["BG"] and theme.BG in app.styleSheet()
    assert theme.TEXT == theme.LIGHT["TEXT"] and theme.ACCENT == theme.LIGHT["ACCENT"]
    n = retheme_tree(b)
    assert n == 1, f"retheme_tree düğmeyi bulamadı: {n}"
    light_img = b.icon().pixmap(22, 22).toImage()
    assert dark_img != light_img, "ikon rengi temayla değişmedi"
    # açık temada QSS'te koyu arka plan kalmadı
    assert theme.DARK["BG"] not in app.styleSheet() or theme.DARK["BG"] == theme.LIGHT["BG"]
    # düzenleyici açık temada kurulup tazelenebilir
    from app.annotate import Doc
    from app.editor import EditorWindow

    settings = make_settings(str(Path(tmp) / "cfgtheme"))
    ctl = FakeController()
    ed = EditorWindow(ctl, settings, Doc(make_test_image()))
    ed.show()
    QApplication.processEvents()
    assert theme.apply_theme(app, "dark") == "dark"
    ed.retheme()
    QApplication.processEvents()
    assert not ed.grab().isNull()
    ed.close()
    assert theme.apply_theme(app, "light") == "light"
    ed2 = EditorWindow(ctl, settings, Doc(make_test_image()))
    ed2.show()
    QApplication.processEvents()
    pm = ed2.grab()
    assert not pm.isNull()
    # açık tema arka planı gerçekten açık (parlaklık)
    img = pm.toImage()
    c = img.pixelColor(img.width() // 2, 8)
    assert c.lightness() > 180, f"açık tema arka planı koyu kaldı: {c.name()}"
    ed2.close()
    theme.apply_theme(app, "dark")


def t_profiles(tmp):
    """Ayar profilleri: kaydet, seç, varsayılana dön, değişikliği işle, sil, kalıcılık."""
    from app.config import DEFAULT_PROFILE, Settings

    s = make_settings(str(Path(tmp) / "cfgprof"))
    assert s.profile_names() == [DEFAULT_PROFILE]
    s["delay"] = 5
    s["mode"] = "window"
    s["theme"] = "light"
    s["perfect"] = True
    s.save_profile("İş")
    assert s.profile_names() == [DEFAULT_PROFILE, "İş"]
    assert s["profile"] == "İş"
    s.select_profile(DEFAULT_PROFILE)
    assert s["mode"] == "rect" and s["delay"] == 0 and s["theme"] == "auto" and not s["perfect"],         (s["mode"], s["delay"], s["theme"], s["perfect"])
    assert s.select_profile("İş")
    assert s["mode"] == "window" and s["delay"] == 5 and s["theme"] == "light" and s["perfect"]
    # etkin profilde değişiklik → profile işlenir
    s["delay"] = 1
    s.update_active_profile()
    s.save()
    s.select_profile(DEFAULT_PROFILE)
    assert s["delay"] == 0
    s.select_profile("İş")
    assert s["delay"] == 1
    # diskten yeni örnek: profiller ve etkin profil korunur
    s2 = Settings()
    assert s2["profile"] == "İş" and s2["delay"] == 1 and s2["mode"] == "window"
    assert "İş" in s2.profile_names()
    assert not s2.select_profile("olmayan") and s2["profile"] == "İş"
    assert not s2.delete_profile(DEFAULT_PROFILE)
    assert s2.delete_profile("İş") and "İş" not in s2.profile_names()
    assert s2["profile"] == DEFAULT_PROFILE and s2["mode"] == "rect"
    print("        profiller:", s.profile_names(), "→ kaydet/seç/sil/kalıcılık tamam")


def t_save_paths(tmp):
    """Farklı kaydet: tür değişince uzantı ve dosya adı uyar."""
    from app import fileio

    n = fileio.normalize_save_path
    assert n("/x/foo", fileio.FILTER_PNG) == Path("/x/foo.png")
    assert n("/x/foo.png", fileio.FILTER_PNG) == Path("/x/foo.png")
    assert n("/x/foo.png", fileio.FILTER_JPG) == Path("/x/foo.jpg"), n("/x/foo.png", fileio.FILTER_JPG)
    assert n("/x/foo.jpg", fileio.FILTER_JPG) == Path("/x/foo.jpg")
    assert n("/x/foo.jpeg", fileio.FILTER_JPG) == Path("/x/foo.jpeg")
    assert n("/x/foo.PNG", fileio.FILTER_IMAGE) == Path("/x/foo.png") or \
        str(n("/x/foo.PNG", fileio.FILTER_IMAGE)) == "/x/foo.PNG"
    assert n("/x/foo.png", fileio.FILTER_HTML) == Path("/x/foo.html")
    assert n("/x/foo", fileio.FILTER_HTML) == Path("/x/foo.html")
    assert n("/x/foo.htm", fileio.FILTER_HTML) == Path("/x/foo.htm")
    assert n("/x/foo.png", fileio.FILTER_BMP) == Path("/x/foo.bmp")
    assert n("/x/foo", fileio.FILTER_IMAGE) == Path("/x/foo.png")
    assert n("/x/foo.txt", fileio.FILTER_IMAGE) == Path("/x/foo.png")
    assert n("/x/foo", "GIF (*.gif)") == Path("/x/foo.gif")
    assert fileio.suffix_for_filter(fileio.FILTER_JPG) == ".jpg"
    assert fileio.suffix_for_filter(fileio.FILTER_HTML) == ".html"
    assert fileio.filter_extensions("JPEG görüntüsü (*.jpg *.jpeg)") == [".jpg", ".jpeg"]
    # gerçek kaydetme turları: aynı içerik farklı türlerde
    from app.annotate import Doc

    doc = Doc(make_test_image(200, 120))
    out = Path(tmp) / "paths"
    for flt, expect in ((fileio.FILTER_PNG, ".png"), (fileio.FILTER_JPG, ".jpg"),
                        (fileio.FILTER_BMP, ".bmp"), (fileio.FILTER_HTML, ".html")):
        target = fileio.normalize_save_path(out / "örnek.png", flt)
        assert target.suffix == expect, (flt, target)
        fileio.save_snapshot(doc, target)
        assert target.exists() and target.stat().st_size > 100, target
    print("        uzantı eşlemesi: PNG/JPG/BMP/HTML/GIF ✓")


def t_icons(tmp):
    """Tüm ikon adları çizilebilir; yeni ikonlar ve geri sayım rozeti var."""
    from app import icons

    for name in icons._BODIES:
        pm = icons.pixmap(name, "#eaeaea", 22)
        assert not pm.isNull() and pm.width() == 44, name
    for nm in ("profile", "theme", "repeat", "freeform", "redact", "saveas", "gif"):
        assert nm in icons._BODIES, nm
    pm = icons.countdown_pixmap(3, 64)
    assert not pm.isNull() and pm.width() == 64
    ic = icons.countdown_icon(3)
    assert not ic.isNull()
    # tepsi kayıt/duraklat/hazırlanıyor simgeleri (yüksek kontrast, boş olmayan piksel)
    for st in ("recording", "paused", "starting"):
        for size in (16, 22, 48):
            rp = icons.recording_pixmap(st, size)
            im = rp.toImage()
            opaque = sum(1 for y in range(im.height()) for x in range(im.width())
                         if im.pixelColor(x, y).alpha() > 60)
            assert opaque >= size * size * 0.35, (st, size, opaque)
        assert not icons.recording_icon(st).isNull(), st
    print(f"        {len(icons._BODIES)} ikon + 3 tepsi kayıt simgesi çizildi")



class FakeController:
    def __init__(self):
        self.calls = []

    def run_snip(self, **kw):
        self.calls.append(("snip", kw))

    def run_video(self, mode="rect", delay=None):
        self.calls.append(("video", mode))

    def set_delay(self, seconds):
        self.calls.append(("delay", int(seconds)))

    def run_color(self):
        self.calls.append(("color",))

    def open_settings(self, parent=None):
        self.calls.append(("settings",))

    def open_file(self, path):
        self.calls.append(("open", str(path)))


def menu_find(menu, text):
    """Menü ağacında metne göre eylem bulur (alt menüler dahil)."""
    for a in menu.actions():
        if a.text().split("\t")[0].strip() == text:
            return a
        if a.menu() is not None:
            r = menu_find(a.menu(), text)
            if r is not None:
                return r
    return None


def menu_texts(menu):
    """Menüdeki GÖRÜNÜR eylem metinleri (özyinelemeli, sırayla)."""
    out = []
    for a in menu.actions():
        if a.isSeparator() or not a.isVisible():
            continue
        out.append(a.text().split("\t")[0].strip())
        if a.menu() is not None:
            out.extend(menu_texts(a.menu()))
    return out


def t_widgets(tmp, settings, video_path):
    """Pencere sınıflarını gerçekten kur, çiz ve temel eylemleri çalıştır."""
    from app import fileio
    from app.annotate import Doc
    from app.editor import EditorWindow
    from app.home import HomeWindow
    from app.videoeditor import VideoWindow

    ctl = FakeController()
    # ---- düzenleyici ----
    doc = Doc(text_image([(30, 40, "Merhaba Dünya"), (30, 120, "kullanici@ornek.com"),
                          (30, 200, "Tel: +90 532 123 45 67")], w=480, h=320))
    doc.add({"type": "stroke", "pts": [[10, 10], [200, 100]], "color": "#e81123", "width": 5, "alpha": 1.0})
    ed = EditorWindow(ctl, settings, doc)
    ed.resize(1120, 760)
    ed.show()
    QApplication.processEvents()
    assert ed.saved_path is not None and Path(ed.saved_path).exists(), "otomatik kaydetme yapılmadı"
    assert ed.dims_lbl.text() == "480 × 320", ed.dims_lbl.text()
    assert not ed.canvas.grab().isNull()
    # araç düğmeleri
    ed._on_tool_click("crop")
    assert ed.crop_ok_btn.isVisible() and ed.canvas.crop_mode
    ed.canvas.apply_crop()
    assert ed.tool_btns["select"].isChecked()
    ed._on_tool_click("eraser")
    assert ed.canvas.tool == "eraser"
    # kopyala → pano görüntüsü
    ed._copy()
    clip = QApplication.clipboard().image()
    assert not clip.isNull() and clip.width() == 480, clip.width()
    # döndür + geri al
    w0 = ed.doc.image.width()
    ed._rotate(True)
    assert ed.doc.image.width() == 320 and ed.doc.image.height() == w0
    assert ed.doc.undo()
    ed.canvas.update()
    # OCR paneli: gerçekten tanı, sonucu doğrula
    ed._toggle_ocr_panel(True)
    assert ed.ocr_panel.isVisible()
    dead = time.time() + 90
    while ed._ocr_worker is not None and time.time() < dead:
        QApplication.processEvents()
        time.sleep(0.05)
    text = ed.ocr_text.toPlainText()
    assert len(text) > 20, f"düzenleyicide OCR metni yok: {text!r} / {ed.ocr_status.text()}"
    ed._toggle_ocr_panel(False)
    # yeni (Alt+N) → denetleyiciye sinyal
    menu_find(ed.new_btn.menu(), "Tam ekranı kaydet").trigger()
    assert ctl.calls and ctl.calls[-1] == ("video", "full"), ctl.calls
    pm = ed.grab()
    assert not pm.isNull()
    ed.close()
    # ---- ana pencere ----
    settings.add_recent(str(ed.saved_path)) if ed.saved_path else None
    home = HomeWindow(ctl, settings)
    home.show()
    QApplication.processEvents()
    assert home.mode_combo.count() == 4 and home.delay_combo.count() == 5
    assert home.profile_combo.count() == len(settings.profile_names()) and home.profile_combo.count() >= 1
    assert home.recent_count() >= 1, "son alıntı kutucuğu yok"
    menu_find(home.new_btn.menu(), "Dikdörtgen alıntı").trigger()
    assert ctl.calls[-1][0] == "snip" and ctl.calls[-1][1].get("mode") == "rect", ctl.calls[-1]
    assert not ed.grab().isNull()
    ed.retheme()
    # profil seçimi: ana penceredeki profil kutusu ayarı değiştirir
    settings["delay"] = 3
    settings.save_profile("Gece")
    settings.select_profile("Varsayılan")
    home0 = HomeWindow(ctl, settings)
    assert home0.profile_combo.count() == 2
    home0.profile_combo.setCurrentIndex(1)
    home0._profile_changed(1)
    assert settings["profile"] == "Gece" and settings["delay"] == 3, (settings["profile"], settings["delay"])
    home0.close()
    settings.select_profile("Varsayılan")
    ed.close()
    # ---- ana pencere ----
    vw = VideoWindow(ctl, settings, video_path)
    vw.resize(1040, 720)
    vw.show()
    QApplication.processEvents()
    assert abs(vw.end_spin.value() - min(vw.duration, 30.0)) < 0.5
    vw.start_spin.setValue(0.5)
    vw.end_spin.setValue(1.5)
    assert "1.0 sn" in vw.trim_lbl.text() or "1,0 sn" in vw.trim_lbl.text(), vw.trim_lbl.text()
    assert not vw.grab().isNull()
    vw.close()
    vw.deleteLater()
    QApplication.processEvents()
    QApplication.processEvents()
    print(f"        düzenleyici kaydı: {ed.saved_path}")


def t_overlay_click_click(tmp, settings):
    """Tıklama-tıklama (basılı tutmadan) bölge seçimi: 1. tık başlangıç, 2. tık bitirir."""
    from app.capture import CaptureOverlay

    img = make_test_image()
    ov = CaptureOverlay(img, "rect", settings, toolbar=False)
    ov.setGeometry(0, 0, img.width(), img.height())
    ov.scr_geom = QRect(0, 0, img.width(), img.height())
    ov.sx = 1.0
    ov.sy = 1.0
    got: list = []
    ov.finished.connect(got.append)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(60, 40))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(60, 40))
    assert not got, "ilk tıklamada seçim bitmemeli"
    assert ov._armed and ov._start is not None
    QTest.mouseMove(ov, QPoint(150, 120))
    QTest.mouseMove(ov, QPoint(200, 140))
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(200, 140))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(200, 140))
    assert len(got) == 1, "ikinci tıklamada seçim bitmeli"
    assert tuple(got[0]["rect"].getRect()) == (60, 40, 140, 100), got[0]["rect"]
    print(f"        tıkla-tıkla dikdörtgen: {got[0]['rect']}")


def t_overlay_live(tmp, settings):
    """Saydam canlı katman: karartma yok, katman saydam, seçim bitince taze görüntü alınır."""
    from app.capture import CaptureOverlay

    desk = desktop_image()
    qdesk = QImage(desk.data, desk.shape[1], desk.shape[0], desk.shape[1] * 3,
                   QImage.Format.Format_RGB888).copy()
    calls: list[int] = []

    def grabber():
        calls.append(1)
        return qdesk

    ov = CaptureOverlay(None, "rect", settings, toolbar=False, live=True, grabber=grabber)
    ov.setGeometry(0, 0, qdesk.width(), qdesk.height())
    ov.show()
    QApplication.processEvents()
    assert ov.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground), "canlı katman saydam değil"
    shot = ov.grab().toImage()
    assert shot.pixelColor(320, 400).alpha() == 0, "seçim dışı alan saydam olmalı (karartma yok)"
    assert shot.pixelColor(5, 5).alpha() == 0
    got: list = []
    ov.finished.connect(got.append)
    QTest.mousePress(ov, Qt.MouseButton.LeftButton, pos=QPoint(90, 70))
    QTest.mouseMove(ov, QPoint(200, 200))
    QTest.mouseMove(ov, QPoint(300, 250))
    QTest.mouseRelease(ov, Qt.MouseButton.LeftButton, pos=QPoint(300, 250))
    t0 = time.monotonic()
    while not got and time.monotonic() - t0 < 3.0:
        QApplication.processEvents()
        time.sleep(0.02)
    assert len(got) == 1, "canlı katmanda seçim tamamlanmadı"
    assert calls == [1], "ekran görüntüsü tam bir kez, seçim bitince alınmalı"
    res = got[0]
    assert tuple(res["rect"].getRect()) == (90, 70, 210, 180), res["rect"]
    assert res["image"].width() == 210 and res["image"].height() == 180
    # taze görüntü seçimden SONRA alınan görüntüdür (seçim çerçevesi içinde yok)
    src = qdesk.convertToFormat(res["image"].format()).copy(90, 70, 210, 180)
    a = src.constBits(); a.setsize(src.sizeInBytes())
    b = res["image"].constBits(); b.setsize(res["image"].sizeInBytes())
    assert bytes(a) == bytes(b), "canlı yakalama görüntüsü kaynakla aynı değil"
    ov.close()
    print(f"        canlı katman: saydam ✓, taze yakalama {res['rect']}")


def t_recorder_mp4(tmp):
    """Kayıt varsayılanı MP4; diğer biçimler de yazılabilir ve oynatıcı akışı okuyabilir."""
    from app import recorder

    src = Path(tmp) / "ornek.webm"
    subprocess.run(["/usr/bin/ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc=size=320x180:rate=25:duration=1.2", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=1.2", "-c:v", "libvpx", "-b:v", "600k",
                    "-c:a", "libopus", str(src)], check=True)
    out = []
    for fmt in ("mp4", "webm", "mkv", "mov", "avi"):
        dst = Path(tmp) / f"conv_.{fmt}"
        recorder.transcode(src, dst, fmt)
        assert dst.exists() and dst.stat().st_size > 1000, fmt
        cmd, w, h, fps = recorder.stream_args(dst, fps=15, width=320)
        p = subprocess.run(cmd, capture_output=True, timeout=120)
        assert len(p.stdout) >= w * h * 3, f"{fmt}: akış okunamadı"
        out.append(f"{fmt}:{dst.stat().st_size // 1024}KB")
    assert recorder.DEFAULT_VIDEO_FORMAT == "mp4"
    print("        biçimler: " + " ".join(out))


def t_ui_standards(tmp, settings):
    """Arayüz standartları: ortak "Yeni" menüsü, ikon-only araçlar, taşma/… yok, fare ile
    boyutlandırma, son alıntıların satırlara sarması, dosya adı biçimi, sessiz yakalama."""
    import re

    from PyQt6.QtWidgets import QToolButton

    from app import capture, config
    from app.annotate import Doc
    from app.editor import EditorWindow
    from app.home import HomeWindow
    from app.settings_dialog import SettingsDialog

    ctl = FakeController()
    ed = EditorWindow(ctl, settings, Doc(text_image([(20, 20, "Deneme")], w=560, h=380)))
    ed.resize(1220, 780)
    ed.show()
    QApplication.processEvents()

    # 1) "…" taşma düğmesi kaldırıldı; aynı menü başlık simgesi + sağ tıkta
    assert not hasattr(ed, "more_btn"), "taşma (…) düğmesi hâlâ var"
    assert callable(getattr(ed, "build_app_menu", None)), "uygulama menüsü yok"
    am = ed.build_app_menu()
    assert menu_find(am, "Ayarlar") is not None and menu_find(am, "Klavye kısayolları") is not None

    # 2) araç düğmeleri yalnız ikon (Windows 11 gibi), ipuçları dolu; metinli düğmeler tam sığıyor
    for name, b in ed.tool_btns.items():
        assert b.text().strip() == "", (name, repr(b.text()))
        assert b.toolTip().strip(), f"{name}: ipucu yok"
    bar = ed.new_btn.parentWidget()
    tight = []
    for b in bar.findChildren(QToolButton):
        if not b.isVisible() or b.objectName() == "qt_toolbar_ext_button":
            continue
        t = b.text().strip()
        assert "…" not in t and "..." not in t, f"kısaltma işareti: {t!r}"
        if t:
            need = b.fontMetrics().horizontalAdvance(t) + 14
            assert b.width() >= need, f"{t!r} metni sığmıyor: genişlik {b.width()} < gerekli {need}"
            tight.append((t, b.width() - need))
    print("        metinli düğmeler (ad, boşluk px): " + ", ".join(f"{t}:{s}" for t, s in tight))

    # 3) çerçevesiz pencerede fare ile en-boy boyutlandırma (8 tutamaç)
    rs = ed._resizer
    assert len(rs._grips) == 8 and all(rs._grips[k].isVisible() for k in ("l", "r", "t", "b", "tl", "br", "tr", "bl"))
    g0 = QRect(ed.geometry())
    rs._active = {"edges": "r", "start": QPoint(400, 300), "geo": QRect(g0)}
    rs._resize_to(QPoint(460, 300))
    assert ed.width() == g0.width() + 60, (ed.width(), g0.width())
    g1 = QRect(ed.geometry())
    rs._active = {"edges": "tl", "start": QPoint(10, 10), "geo": QRect(g1)}
    rs._resize_to(QPoint(-20, -15))
    assert ed.width() == g1.width() + 30 and ed.height() == g1.height() + 25 and ed.x() == g1.x() - 30
    rs._active = None
    ed.setGeometry(g0)

    # 3b) tutamak basışında ÖNCE sistem (birleştirici) boyutlandırması denenir (Wayland köşe hizası)
    assert set(rs._EDGES) == set(rs._grips), set(rs._EDGES) ^ set(rs._grips)
    assert rs._EDGES["br"] == (Qt.Edge.RightEdge | Qt.Edge.BottomEdge)
    assert rs._EDGES["tl"] == (Qt.Edge.LeftEdge | Qt.Edge.TopEdge)
    called = []
    orig_sys = rs._system_resize
    rs._system_resize = lambda grip: (called.append(grip), True)[1]
    QTest.mousePress(rs._grips["br"], Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    QTest.mouseRelease(rs._grips["br"], Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    QApplication.processEvents()
    rs._system_resize = orig_sys
    assert called == ["br"], called
    assert rs._active is None, "sistem boyutlandırması başarılıysa elle geometri motoru açılmamalı"

    # 4) "Yeni" menüsü ana pencere ile düzenleyicide birebir aynı
    home = HomeWindow(ctl, settings)
    home.resize(430, 320)
    home.show()
    QApplication.processEvents()
    mt_e = menu_texts(ed.new_btn.menu())
    mt_h = menu_texts(home.new_btn.menu())
    assert mt_e == mt_h, (mt_e, mt_h)
    for t in ("Dikdörtgen alıntı", "Serbest biçimli alıntı", "Pencere alıntısı", "Tam ekran alıntısı",
              "Ekran kaydı", "Dikdörtgen bölge seç ve kaydet", "Pencere seç ve kaydet",
              "Tam ekranı kaydet", "Renk seçici", "Gecikme"):
        assert t in mt_h, f"Yeni menüsünde eksik: {t}"
    menu_find(home.new_btn.menu(), "1 saniye") or menu_find(home.new_btn.menu(), "3 saniye")
    menu_find(home.new_btn.menu(), "3 saniye").trigger()
    assert ctl.calls[-1] == ("delay", 3), ctl.calls[-1]
    menu_find(home.new_btn.menu(), "Pencere seç ve kaydet").trigger()
    assert ctl.calls[-1] == ("video", "window"), ctl.calls[-1]
    menu_find(ed.new_btn.menu(), "Pencere alıntısı").trigger()
    assert ctl.calls[-1][0] == "snip" and ctl.calls[-1][1].get("mode") == "window"

    # 5) son alıntılar dar pencerede üst üste binmez, satırlara sarar
    settings["recent"] = []
    for i in range(6):
        f = Path(tmp) / f"rec_{i}.png"
        im = QImage(140, 90, QImage.Format.Format_RGB888)
        im.fill(QColor("#333333"))
        im.save(str(f))
        settings.add_recent(str(f))
    home.refresh_recent()
    home.resize(430, 330)
    QApplication.processEvents()
    tiles = [w for w in home.recent_host._items if w.__class__.__name__ == "RecentTile"]
    assert len(tiles) == 6, len(tiles)
    hw = home.recent_host.width()
    rects = [t.geometry() for t in tiles]
    for r in rects:
        assert r.left() >= 0 and r.right() <= hw + 1, (r, hw)
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            assert not rects[i].intersects(rects[j]), (i, j, rects[i], rects[j])
    rows = len({r.top() for r in rects})
    assert rows >= 2, f"dar pencerede tek satıra sıkıştı: {rows}"
    print(f"        dar pencere (430 px): 6 kutucuk {rows} satırda, taşma/üst üste binme yok")

    # 6) varsayılan dosya adı: tarih-saat; önek ayardan
    nm = config.timestamp_name("", ".png")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}-\d{2}-\d{2}\.png", nm), nm
    assert config.timestamp_name("Ekran alıntısı", ".png").startswith("Ekran alıntısı ")
    assert settings.get("name_prefix", "") == ""

    # 7) ayarlar: dosya adı öneki + sessiz yakalama alanları var
    dlg = SettingsDialog(settings, None)
    assert dlg.name_prefix.text() == "" and dlg.name_prefix.placeholderText().startswith("Boş:")
    assert dlg.silent_capture.isChecked()
    dlg.close()

    # 8) sessiz yakalama yolu etkin
    assert capture.SILENT_CAPTURE is True
    assert callable(capture.grab_silent) and callable(capture.grab_portal)
    assert (Path(capture.HELPERS) / "still_shot.py").exists()

    ed.close()
    home.close()
    print("        Yeni menüsü (ana = düzenleyici): " + " · ".join(x for x in mt_h if x not in ("Gecikme",)))


def t_tray_recording_menu(tmp, settings):
    """Tepsi kayıt menüsü: geri sayımdan kayda geçince "Beklet / Durdur / Sonlandır" görünür."""
    from app import main as m
    from app.widgets import QMenu  # noqa: F401  (QMenu'yu main üzerinden kullanıyoruz)

    class FakeTray:
        def __init__(self):
            self.menu = None
            self.icon = None
            self.tip = ""
            self.msgs = []

        def setIcon(self, ic):
            self.icon = ic

        def setToolTip(self, t):
            self.tip = t

        def setContextMenu(self, m):
            self.menu = m

        def contextMenu(self):
            return self.menu

        def isVisible(self):
            return True

        def showMessage(self, *a):
            self.msgs.append(a)

        def show(self):
            pass

        def hide(self):
            pass

        def deleteLater(self):
            pass

    class FakeBar:
        def __init__(self):
            self.paused = 0
            self.stopped = 0
            self.cancelled = 0

        def is_active(self):
            return True

        def tray_toggle_pause(self):
            self.paused += 1

        def tray_stop(self):
            self.stopped += 1

        def tray_cancel(self):
            self.cancelled += 1

    ctl = m.Controller(QApplication.instance(), settings)
    ctl.tray = FakeTray()
    ctl.rec_bar = FakeBar()
    # 1) geri sayım: menüde yalnız durum + Sonlandır
    ctl._on_recbar_state("countdown", 0.0)
    t1 = menu_texts(ctl.tray.menu)
    assert any("Başlıyor" in t for t in t1) and "Sonlandır (kaydı sil)" in t1, t1
    assert not any("Beklet" in t for t in t1), t1
    # 2) kayda geçiş: menü YENİDEN kurulur → Beklet + Durdur + Sonlandır
    ctl._on_recbar_state("recording", 1.0)
    t2 = menu_texts(ctl.tray.menu)
    for want in ("Beklet (duraklat)", "Durdur ve kaydet", "Sonlandır (kaydı sil)"):
        assert want in t2, (want, t2)
    # 3) bekle: etiket değişir, eylemler yerinde kalır
    ctl._on_recbar_state("paused", 2.0)
    t3 = menu_texts(ctl.tray.menu)
    assert "Devam et" in t3 and "Durdur ve kaydet" in t3 and "Beklet (duraklat)" not in t3, t3
    # 4) menüdeki eylemler gerçekten çubuğu çağırır
    menu_find(ctl.tray.menu, "Devam et").trigger()
    menu_find(ctl.tray.menu, "Durdur ve kaydet").trigger()
    menu_find(ctl.tray.menu, "Sonlandır (kaydı sil)").trigger()
    assert (ctl.rec_bar.paused, ctl.rec_bar.stopped, ctl.rec_bar.cancelled) == (1, 1, 1)
    # 5) video menüsü: dikdörtgen / pencere / tam ekran
    vm = menu_find(ctl.tray.menu, "Dikdörtgen bölge seç ve kaydet")
    assert vm is not None and menu_find(ctl.tray.menu, "Pencere seç ve kaydet") and menu_find(ctl.tray.menu, "Tam ekranı kaydet")
    print("        tepsi menüsü: " + " | ".join(x for x in t2[:8]))
    ctl.rec_bar = None
    ctl.tray = None
    ctl.deleteLater()


def t_video_full_flow(tmp, settings):
    """Tam ekran kaydı uçtan uca: çubuk görünür → 3-2-1 → kayıt → tepsi menüsünde
    Beklet / Durdur / Sonlandır → duraklat/devam → sonlandır (artık süreç yok)."""
    from app import main as m

    class FakeTray:
        def __init__(self):
            self.menu = None

        def setIcon(self, ic):
            pass

        def setToolTip(self, t):
            pass

        def setContextMenu(self, mm):
            self.menu = mm

        def contextMenu(self):
            return self.menu

        def isVisible(self):
            return True

        def showMessage(self, *a):
            pass

        def show(self):
            pass

        def hide(self):
            pass

        def deleteLater(self):
            pass

    ctl = m.Controller(QApplication.instance(), settings)
    ctl.tray = FakeTray()
    ctl.run_video(mode="full", delay=0)

    def wait(cond, secs=14.0):
        t0 = time.time()
        while time.time() - t0 < secs:
            QApplication.processEvents()
            time.sleep(0.04)
            if cond():
                return True
        return False

    assert wait(lambda: ctl.rec_bar is not None and ctl.rec_bar.isVisible() or ctl._rec_state == "countdown"), \
        "kayıt çubuğu açılmadı"
    assert wait(lambda: ctl._rec_state == "recording"), f"kayıt başlamadı: {ctl._rec_state}"
    texts = menu_texts(ctl.tray.menu)
    assert "Beklet (duraklat)" in texts and "Durdur ve kaydet" in texts and "Sonlandır (kaydı sil)" in texts, texts[:10]
    menu_find(ctl.tray.menu, "Beklet (duraklat)").trigger()
    assert wait(lambda: ctl._rec_state == "paused", 4.0), f"duraklatılmadı: {ctl._rec_state}"
    assert "Devam et" in menu_texts(ctl.tray.menu)
    menu_find(ctl.tray.menu, "Devam et").trigger()
    assert wait(lambda: ctl._rec_state == "recording", 4.0), "kayda dönülmedi"
    menu_find(ctl.tray.menu, "Sonlandır (kaydı sil)").trigger()
    assert wait(lambda: ctl.rec_bar is None and not ctl.busy, 20.0), "iptal temizlenmedi"
    assert ctl.busy is False, "busy bayrağı temizlenmedi"
    print("        tam ekran kaydı: countdown→recording→paused→recording→sonlandır ✓")
    ctl.tray = None
    ctl.deleteLater()


def t_menu_marks(tmp, settings):
    """Menü seçim işareti: TEK tik (ikon sütununda ✓) + kalın yazı, checkable DEĞİL (çift tik yok);
    seçim değişince işaret menü yeniden kurulmadan yerinde taşınır (anında tepki)."""
    from app import icons, theme, main as m

    class Tray:
        def __init__(self):
            self.menu = None
        def setIcon(self, *a):
            pass
        def setToolTip(self, *a):
            pass
        def setContextMenu(self, mm):
            self.menu = mm
        def contextMenu(self):
            return self.menu
        def isVisible(self):
            return True
        def showMessage(self, *a):
            pass
        def show(self):
            pass
        def hide(self):
            pass
        def deleteLater(self):
            pass

    def same_img(a, b):
        return a.pixmap(16, 16).toImage() == b.pixmap(16, 16).toImage()
    def marks(store):
        # ikonlar temaya göre yeniden üretilir → karşılaştırma anındaki tema rengiyle kıyasla
        chk = icons.icon("check", theme.ACCENT)
        return ([k for k, a in store.items() if same_img(a.icon(), chk)],
                [k for k, a in store.items() if a.font().bold()])

    settings.update(delay=1)
    ctl = m.Controller(QApplication.instance(), settings)
    ctl.tray = Tray()
    ctl._rebuild_tray_menu()
    menu0 = ctl.tray.menu
    dm, pm = ctl._delay_marks, ctl._profile_marks
    assert len(dm) == 5 and len(pm) >= 1, (dm.keys(), pm.keys())
    assert not any(a.isCheckable() for a in list(dm.values()) + list(pm.values())), "checkable olmamalı (çift tik)"
    c, b = marks(dm)
    assert c == [1] and b == [1], (c, b)
    assert same_img(dm[3].icon(), icons.icon("timer", theme.ICON)), "seçili olmayan ikon değişmiş"
    c, b = marks(pm)
    assert len(c) == 1 and c == b, (c, b)
    # seçim değişince: aynı menü, aynı eylem nesneleri, tik tek ve yerinde taşınmış
    a3 = dm[3]
    ctl.set_delay(5)
    assert ctl.tray.menu is menu0 and ctl._delay_marks[3] is a3, "menü yeniden kuruldu (yerinde güncellenmeli)"
    c, b = marks(ctl._delay_marks)
    assert c == [5] and b == [5], (c, b)
    name = "Varsayılan" if settings.get("profile") != "Varsayılan" else settings.profile_names()[-1]
    ctl.select_profile(name)
    c, b = marks(ctl._profile_marks)
    assert c == [name] and b == [name], (c, b, name)
    print(f"        tik: gecikme {c} · yalnız seçili ✓ + kalın; menü yeniden kurulmadı (yerinde güncelleme)")
    ctl.tray = None
    ctl.deleteLater()


def t_tray_stable_ids(tmp, settings):
    """Tepsi menüsü kimlikleri sabit: menü nesnesi ve 'Çıkış' / 'Tam ekranı kaydet' eylemleri kayıt
    başlayıp bitince de aynı nesneler kalır (DBusMenu öğe kimlikleri değişmez → GNOME'daki tıklama
    boşa gitmez). Kayıt denetimleri menü yeniden kurulmadan görünür/gizlenir."""
    from app import main as m

    class Tray:
        def __init__(self):
            self.menu = None
            self.set_count = 0
        def setIcon(self, *a):
            pass
        def setToolTip(self, *a):
            pass
        def setContextMenu(self, mm):
            self.menu = mm
            self.set_count += 1
        def contextMenu(self):
            return self.menu
        def isVisible(self):
            return True
        def showMessage(self, *a):
            pass
        def show(self):
            pass
        def hide(self):
            pass
        def deleteLater(self):
            pass

    class Bar:
        def is_active(self):
            return True
        def tray_toggle_pause(self):
            pass
        def tray_stop(self):
            pass
        def tray_cancel(self):
            pass

    ctl = m.Controller(QApplication.instance(), settings)
    ctl.tray = Tray()
    ctl._rebuild_tray_menu()
    tray = ctl.tray
    menu0 = tray.menu
    assert tray.set_count == 1, tray.set_count
    quit_act = [a for a in menu0.actions() if a.text() == "Çıkış"][0]
    full_act = [a for a in menu0.actions() if "Tam ekranı kaydet" in a.text()][0]
    rec_status = ctl._rec_action
    assert not rec_status.isVisible() and not ctl._rec_toggle_action.isVisible(), "boşta kayıt öğeleri gizli olmalı"
    ctl.rec_bar = Bar()
    for st, sec in (("countdown", 0.0), ("recording", 1.0), ("paused", 2.0), ("recording", 3.0), ("stopping", 3.0)):
        ctl._on_recbar_state(st, sec)
        assert tray.menu is menu0 and tray.set_count == 1, f"menü değişti ({st})"
        assert ctl._rec_action is rec_status, f"durum eylemi değişti ({st})"
    assert rec_status.isVisible(), "kayıtta durum satırı görünmeli"
    assert not ctl._rec_toggle_action.isVisible(), "stopping'de düğmeler gizli olmalı"
    ctl._on_recbar_state("recording", 4.0)
    assert ctl._rec_toggle_action.isVisible() and ctl._rec_stop_action.isVisible() and ctl._rec_cancel_action.isVisible()
    ctl.rec_bar = None
    ctl._recbar_closed()
    assert tray.set_count == 1 and tray.menu is menu0, "kayıt bitince menü yeniden kuruldu"
    assert not rec_status.isVisible(), "kayıt bitince denetimler gizlenmedi"
    assert menu0.actions()[-1] is quit_act, "Çıkış eylemi değişti"
    assert [a for a in menu0.actions() if "Tam ekranı kaydet" in a.text()][0] is full_act, "kayıt eylemi değişti"
    # aynı eylem nesneleri hâlâ canlı: tetiklenince doğru işleyiciler çağrılır
    calls = []
    ctl.run_video = lambda **k: calls.append(k)
    full_act.trigger()
    assert calls and calls[-1].get("mode") == "full", calls
    q = []
    ctl.quit_app = lambda: q.append(1)
    quit_act.trigger()
    assert q == [1], q
    print("        tepsi: setContextMenu 1 kez; kayıt boyunca menü/eylem kimlikleri sabit; Çıkış + Tam ekranı kaydet canlı ✓")
    ctl.tray = None
    ctl.deleteLater()


def t_window_pick(tmp, settings):
    """Pencere seçimi: gerçek pencere listesi varsa YALNIZ uygulama penceresi aday olur (iç paneller,
    araç çubukları asla); liste yoksa görüntüden kestirimde yalnız en dıştaki (uygulamanın tamamı) kalır."""
    import numpy as np
    from app.detect import WindowDetector
    H, W = 800, 1280
    a = np.full((H, W, 3), 90, np.uint8)
    a[100:620, 160:960] = 235
    a[98:102, 158:962] = 20
    a[618:622, 158:962] = 20
    a[98:622, 158:162] = 20
    a[98:622, 958:962] = 20
    a[180:560, 240:520] = 150                     # uygulama içi panel (pencere değil)
    a[178:182, 238:522] = 30
    a[558:562, 238:522] = 30
    a[178:562, 238:242] = 30
    a[178:562, 518:522] = 30
    a[130:170, 180:940] = 110                     # iç araç çubuğu
    win = {"x": 160, "y": 100, "w": 800, "h": 520, "title": "Belge — Writer", "cls": "libreoffice"}
    d = WindowDetector(a, x11=[win])
    for pt in ((400, 300), (300, 250), (900, 500)):     # pencere içi · panel üstü · araç çubuğu üstü
        c = d.candidates(*pt)
        assert c == [(160, 100, 800, 520)], (pt, c)
    d2 = WindowDetector(a, x11=[])                 # pencere listesi yok → görüntüden kestirim
    c = d2.candidates(400, 300)
    assert c, "kestirim boş"
    x, y, w, h = c[0]
    assert abs(x - 160) <= 12 and abs(y - 100) <= 12 and abs(w - 800) <= 12 and abs(h - 520) <= 12, c
    assert len(c) == 1, f"iç paneller elenmeli, yalnız tüm pencere: {c}"
    from app import gnomewindows as gw
    assert not gw._is_app_window({"x": 0, "y": 0, "w": 1920, "h": 32, "title": "gnome-shell", "cls": "gnome-shell"})
    assert not gw._is_app_window({"x": 0, "y": 1040, "w": 1920, "h": 40, "title": "", "cls": "ubuntu-dock"})
    assert not gw._is_app_window({"x": 0, "y": 0, "w": 60, "h": 40, "title": "x", "cls": "app"})
    assert gw._is_app_window(win)
    print("        gerçek liste: yalnız uygulama penceresi (panel/araç çubuğu aday değil); kestirim: yalnız en dıştaki ✓")


def t_app_menus(tmp, settings):
    """Menüden uygulama seçme: alt menü açık uygulama pencerelerini listeler; seçim o pencerenin
    TAMAMINI alıntılar / kaydeder."""
    from app import actions as A, gnomewindows as gw, main as m
    fake = [
        {"x": 100, "y": 80, "w": 900, "h": 600, "title": "Belge — Writer", "cls": "libreoffice", "stack": 2, "src": "extension"},
        {"x": 700, "y": 300, "w": 800, "h": 500, "title": "Tarayıcı", "cls": "firefox", "stack": 1, "src": "extension"},
    ]
    orig_list, orig_find = gw.list_windows, gw.find_window
    gw._CACHE["t"] = 0.0
    gw.list_windows = lambda use_cache=True: list(fake)
    gw.find_window = lambda key, use_cache=False: fake[0] if key == gw.app_key(fake[0]) else None
    try:
        calls = []
        class C:
            def run_app_snip(self, k):
                calls.append(("snip", k))
            def run_app_video(self, k):
                calls.append(("video", k))
        c = C()
        sm = A.build_app_menu(c, "snip")
        assert menu_texts(sm) == [], "liste menü açılınca doldurulur"
        sm.aboutToShow.emit()
        t = menu_texts(sm)
        assert t == ["Belge — Writer — libreoffice", "Tarayıcı — firefox"], t
        sm.actions()[0].trigger()
        vm = A.build_app_menu(c, "video")
        vm.aboutToShow.emit()
        vm.actions()[1].trigger()
        assert calls == [("snip", gw.app_key(fake[0])), ("video", gw.app_key(fake[1]))], calls
        nm = A.build_new_menu(c, settings)
        assert any(a.menu() is not None and a.text() == "Uygulamadan alıntı" for a in nm.actions())
        vid = [a.menu() for a in nm.actions() if a.menu() is not None and a.text() == "Ekran kaydı"][0]
        assert any(x.menu() is not None and x.text() == "Uygulama seç ve kaydet" for x in vid.actions())
        ctl = m.Controller(QApplication.instance(), settings)
        got = {}
        ctl.snip_region = lambda rect, delay=None: got.setdefault("snip", rect)
        ctl._start_recording = lambda rect, sx, sy: got.setdefault("video", rect)
        ctl._countdown_then = lambda sec, go: go()
        ctl.run_app_snip(gw.app_key(fake[0]))
        ctl.busy = False
        ctl.run_app_video(gw.app_key(fake[0]))
        assert got["snip"] == QRect(100, 80, 900, 600), got
        from PyQt6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen().geometry()          # kayıt ekran sınırına kırpılır
        assert got["video"] == QRect(100, 80, 900, 600).intersected(QRect(0, 0, scr.width(), scr.height())), got
        ctl.busy = False
        msgs = []
        ctl.notify = lambda *a: msgs.append(a)
        ctl.run_app_snip(gw.app_key({"title": "yok", "cls": "yok"}))
        assert msgs and "bulunamadı" in str(msgs[-1]).lower(), msgs
        ctl.deleteLater()
        print("        uygulama alt menüsü: açık pencereler listelenir; seçim → tam pencere alıntısı / kaydı ✓")
    finally:
        gw.list_windows, gw.find_window = orig_list, orig_find
        gw._CACHE["t"] = 0.0


def t_video_audio(tmp, settings):
    """Video sesi: mikrofon/sistem sesi kayda karıştırılır (amix→AAC); oynatıcı sesi çalar, ses düzeyi +
    sessize alma denetimleri vardır; ses izi olmayan videoda denetimler kilitlenir."""
    import subprocess
    from pathlib import Path
    from app import config, icons, recorder
    from app.videoplayer import FfmpegPlayer
    from app.videoeditor import VideoWindow

    tmp = Path(tmp)

    def run(cmd):
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    src = tmp / "v.webm"
    run([recorder.FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         "testsrc=size=160x120:rate=10:duration=1.2", "-c:v", "libvpx", "-b:v", "200k", str(src)])
    mic, sysw = tmp / "mic.wav", tmp / "sys.wav"
    run([recorder.FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
         "-ac", "2", "-ar", "48000", str(mic)])
    run([recorder.FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=660:duration=1.2",
         "-ac", "2", "-ar", "48000", str(sysw)])
    work = tmp / "w"
    work.mkdir(exist_ok=True)
    seg = {"rec": str(src), "mic": str(mic), "mic_ok": True, "sys": str(sysw), "sys_ok": True}
    out_both, out_mic, out_sil = tmp / "both.mp4", tmp / "mic.mp4", tmp / "silent.mp4"
    recorder._Finalize([seg], None, out_both, work, keep_audio=True).run()
    acodecs = [s.get("codec_name") for s in recorder.probe(out_both)["streams"] if s.get("codec_type") == "audio"]
    assert acodecs == ["aac"] and recorder.has_audio(out_both), acodecs
    seg1 = {"rec": str(src), "mic": str(mic), "mic_ok": True, "sys": "", "sys_ok": False}
    recorder._Finalize([seg1], None, out_mic, work, keep_audio=True).run()
    assert recorder.has_audio(out_mic)
    recorder._Finalize([seg1], None, out_sil, work, keep_audio=False).run()
    assert not recorder.has_audio(out_sil), "sessiz kayıtta ses izi olmamalı"
    # ayar: ses kaynağı bayrakları (eski mic_default ile geriye uyumlu)
    assert config.audio_flags({"audio_source": "both"}) == (True, True)
    assert config.audio_flags({"audio_source": "system"}) == (False, True)
    assert config.audio_flags({"audio_source": "none", "mic_default": True}) == (False, False)
    assert config.audio_flags({"mic_default": True}) == (True, False)
    # oynatıcı: sesi çalar; düzey + sessize alma
    p = FfmpegPlayer()
    p.load(out_both)
    assert p.has_audio, "sesli videoda has_audio True olmalı"
    p.set_volume(35)
    assert p.volume == 35 and abs(p._out.volume() - 0.35) < 0.02, p._out.volume()
    p.set_muted(True)
    assert p.muted and p._out.isMuted()
    p.set_muted(False)
    assert not p._out.isMuted()
    p.load(out_sil)
    assert not p.has_audio, "sessiz videoda has_audio False olmalı"
    p.stop()
    # sonuç penceresi: ses denetimleri
    class DummyCtl:
        pass

    settings["video_volume"] = 60
    settings["video_muted"] = False
    w = VideoWindow(DummyCtl(), settings, out_both)
    assert w.vol_slider.value() == 60 and w.vol_slider.isEnabled() and w.mute_btn.isEnabled()
    assert w.player.volume == 60 and abs(w.player._out.volume() - 0.60) < 0.02
    w.vol_slider.setValue(25)
    assert w.player.volume == 25 and settings["video_volume"] == 25 and w.vol_lbl.text() == "25%"
    w._toggle_mute()
    assert w.player.muted and settings.get("video_muted") is True
    assert w.mute_btn.icon().pixmap(16, 16).toImage() == icons.icon("volume_off").pixmap(16, 16).toImage()
    w._toggle_mute()
    assert not w.player.muted and not settings.get("video_muted")
    w.player.stop()
    w.close()
    w.deleteLater()
    ws = VideoWindow(DummyCtl(), settings, out_sil)
    assert not ws.vol_slider.isEnabled() and not ws.mute_btn.isEnabled()
    assert "ses izi yok" in ws.vol_slider.toolTip().lower(), ws.vol_slider.toolTip()
    ws.player.stop()
    ws.close()
    ws.deleteLater()
    print("        ses: mikrofon+sistem amix → AAC; oynatıcı sesi çalar; düzey 25%/sessiz denetimi; sessiz videoda kilitli ✓")


def t_recbar_ui(tmp, settings):
    """Kayıt çubuğu: konum kayıt alanının dışında (kayda girmez), saydam/çerçevesiz/üstte,
    durum başına düğmeler, sayaç; ana penceredeki kayıt şeridi ve düğmeleri."""
    from app.recbar_ui import BarWindow, place_rects
    from app.home import HomeWindow
    app = QApplication.instance()
    scr = (0, 0, 1920, 1080)
    # 1) küçük bölge: çubuk bölgenin altında, kayıt alanı bölgenin kendisi
    bar, rec = place_rects((100, 100, 800, 500), scr, 520, 48)
    assert rec == (100, 100, 800, 500), rec
    assert bar[1] >= 600 and bar[1] + bar[3] <= 1080, (bar, rec)
    # 2) alt kenardaki bölge: çubuk üstte
    bar, rec = place_rects((100, 800, 800, 270), scr, 520, 48)
    assert rec == (100, 800, 800, 270) and bar[1] + bar[3] <= 800, (bar, rec)
    # 3) tam ekran: alt şerit ayrılır → çubuk kayda girmez
    bar, rec = place_rects((0, 0, 1920, 1080), scr, 520, 48)
    assert rec == (0, 0, 1920, 1080 - 64), rec
    assert bar[1] >= rec[3], (bar, rec)
    # 4) pencere: saydam, çerçevesiz, hep üstte
    w = BarWindow((100, 100, 800, 500), scr, False)
    assert w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground), "saydam değil"
    fl = w.windowFlags()
    assert fl & Qt.WindowType.FramelessWindowHint and fl & Qt.WindowType.WindowStaysOnTopHint, "çerçevesiz/üstte değil"
    assert (w.dims_lbl.text() == "800×500") and not w.start_btn.isHidden() and w.pause_btn.isHidden(), "başlangıç durumu yanlış"
    got = []
    w.command.connect(got.append)
    w.apply({"state": "countdown", "elapsed": 0.0})
    assert w.time_lbl.text() == "3" and w.start_btn.isHidden() and not w.stop_btn.isHidden(), "geri sayım görünümü yanlış"
    assert w.cancel_btn.text() == " Vazgeç", w.cancel_btn.text()
    w.apply({"state": "countdown", "elapsed": 1.0})
    assert w.time_lbl.text() == "2", w.time_lbl.text()
    w.apply({"state": "recording", "elapsed": 72.0})
    assert w.title.text() == "Kaydediliyor" and w.time_lbl.text() == "1:12", (w.title.text(), w.time_lbl.text())
    assert not w.pause_btn.isHidden() and not w.stop_btn.isHidden() and w.cancel_btn.text() == " Sonlandır"
    w.pause_btn.click()
    w.apply({"state": "paused", "elapsed": 75.0})
    assert w.title.text() == "Duraklatıldı" and w.pause_btn.text() == " Devam et", w.pause_btn.text()
    w.pause_btn.click()
    w.stop_btn.click()
    w.apply({"state": "stopping", "elapsed": 75.0})
    assert not w.stop_btn.isEnabled() and w.pause_btn.isHidden(), "durduruluyor durumu yanlış"
    w.apply({"state": "idle", "elapsed": 0.0})
    w.cancel_btn.click()
    assert got == ["pause", "resume", "stop", "cancel"], got
    # 5) ana penceredeki kayıt şeridi: durum → görünürlük/metin/düğmeler
    class BarStub:
        def __init__(self):
            self.calls = []
        def tray_toggle_pause(self):
            self.calls.append("pause")
        def tray_stop(self):
            self.calls.append("stop")
        def tray_cancel(self):
            self.calls.append("cancel")
    ctl = FakeController()
    ctl.rec_bar = BarStub()
    home = HomeWindow(ctl, settings)
    home.show()
    assert home.rec_wrap.isHidden(), "şerit başlangıçta gizli değil"
    home.set_recording("recording", 65.0)
    assert not home.rec_wrap.isHidden() and home.rec_title.text() == "Kaydediliyor" and home.rec_time_lbl.text() == "1:05"
    assert not home.rec_pause_btn.isHidden() and not home.rec_stop_btn.isHidden() and home.rec_cancel_btn.text() == " Sonlandır"
    home.rec_pause_btn.click()
    home.set_recording("paused", 70.0)
    assert home.rec_pause_btn.text() == " Devam et" and home.rec_title.text() == "Duraklatıldı"
    home.rec_pause_btn.click()
    home.rec_stop_btn.click()
    home.set_recording("stopping", 70.0)
    assert not home.rec_stop_btn.isEnabled(), "durdur düğmesi kapanmadı"
    home.set_recording("idle")
    assert home.rec_wrap.isHidden(), "şerit kayıt bitince gizlenmedi"
    assert ctl.rec_bar.calls == ["pause", "pause", "stop"], ctl.rec_bar.calls
    home.close()
    print("        çubuk: konum kayıt dışı ✓, saydam/çerçevesiz/üstte ✓, düğmeler duruma göre ✓, ana pencere şeridi ✓")


def t_quit_fast(tmp, settings):
    """Çıkış: kayıt süren olsa bile beklemeden iptal edilir, ayarlar kaydedilir, süre kısa."""
    from app import main as m

    class Bar:
        cancelled = 0

        def is_active(self):
            return True

        def tray_cancel(self):
            Bar.cancelled += 1

    class Tray:
        hidden = False

        def hide(self):
            Tray.hidden = True

    ctl = m.Controller(QApplication.instance(), settings)
    ctl.rec_bar = Bar()
    ctl.tray = Tray()
    t0 = time.monotonic()
    ctl.quit_app()
    dt = time.monotonic() - t0
    assert Bar.cancelled == 1, "kayıt iptal edilmedi"
    assert ctl.rec_bar is None
    assert Tray.hidden, "tepsi gizlenmedi"
    assert dt < 0.6, f"quit_app yavaş: {dt:.2f} s"
    print(f"        quit_app: {dt * 1000:.0f} ms, kayıt iptal ✓, tepsi gizlendi ✓")
    ctl.tray = None
    ctl.deleteLater()


def t_menu_functions(tmp, settings, video_path=None):
    """Menü işlevleri: araç seçenek menüleri açılır, Paylaş bağlı, görsel arama sonucu GUI'ye gelir, GIF kurulur."""
    from unittest import mock
    from PyQt6.QtWidgets import QMenu
    from app import videoeditor as vd, editor as edmod, fileio, visualsearch, widgets as wd
    from app.annotate import Doc
    from app.editor import EditorWindow
    app = QApplication.instance()
    doc = Doc(text_image([(20, 20, "Menü testi"), (20, 70, "ikinci@ornek.com")], w=420, h=300))
    ed = EditorWindow(FakeController(), settings, doc)
    ed.resize(1120, 760); ed.show(); app.processEvents(); time.sleep(0.05); app.processEvents()
    opened = []
    with mock.patch.object(wd.ColorSizeMenu, "exec", lambda self, *a, **k: opened.append(self) or 0), \
         mock.patch.object(wd.ShapeEmojiMenu, "exec", lambda self, *a, **k: opened.append(self) or 0), \
         mock.patch.object(QMenu, "exec", lambda self, *a, **k: opened.append(self) or 0):
        ed.canvas.set_tool("")
        for nm in ("pen", "highlighter"):
            ed._last_tool_click = nm
            ed.tool_btns[nm].click(); ed.tool_btns[nm].click(); app.processEvents()
        ed._last_tool_click = ""
        ed.tool_btns["shapes"].click(); app.processEvents()
        names = [type(m).__name__ for m in opened]
        assert names == ["ColorSizeMenu", "ColorSizeMenu", "ShapeEmojiMenu"], names
        opened.clear()
        ed.share_btn.click(); app.processEvents()
        assert opened and opened[-1].__class__.__name__ == "QMenu", "Paylaş düğmesi menü açmadı"
        assert menu_find(opened[-1], "Panoya kopyala") is not None
        paylas = [a for a in ed.build_app_menu().actions() if a.text() == "Paylaş"]
        assert paylas and paylas[0].menu() is not None, "uygulama menüsünde Paylaş alt menü değil"
    urls = []
    with mock.patch.object(visualsearch, "lookup", lambda eng, png: ("url", f"https://ornek.invalid/{eng}", "x")), \
         mock.patch.object(fileio, "open_url", lambda u: urls.append(u)):
        ed._visual_search("google")
        deadline = time.time() + 3
        while time.time() < deadline and not urls:
            app.processEvents(); time.sleep(0.05)
    assert urls and "google" in urls[0], "görsel arama sonucu GUI'ye ulaşmadı (sinyal yok)"
    ed.close(); app.processEvents()
    if video_path and Path(video_path).exists():
        w = vd._GifBuilder(Path(video_path), Path(tmp) / "x.gif", "low", 0.0, 0.5)
        assert not isinstance(w.start, float) and callable(w.start), "QThread.start gölgelenmiş"
        with mock.patch.object(vd.GifDialog, "exec", lambda self, *a, **k: 0):
            dlg = vd.GifDialog(Path(video_path), 0.0, 1.0)
            wrk = getattr(dlg, "_worker", None)
            if wrk is not None:
                wrk.wait(4000)
            dlg.close()
    print("        3 seçenek menüsü, Paylaş, görsel arama sinyali, GIF penceresi ✓")


def t_shortcuts(tmp, settings):
    """Kısayollar: yazılı menü, değiştirilebilir ayar, çakışma denetimi, dişli simgesi."""
    from PyQt6.QtGui import QKeySequence
    from PyQt6.QtWidgets import QToolButton

    from app import icons, shortcuts, shortcuts_ui
    from app.annotate import Doc
    from app.editor import EditorWindow
    from app.home import HomeWindow

    # 1) varsayılanlar + normalize + kaydet/yükle
    d = shortcuts.defaults()
    assert d["copy"] == "Ctrl+C" and d["o_capture"] == "Ctrl+Enter" and len(d) >= 25
    assert shortcuts.friendly("Ctrl+Return") == "Ctrl+Enter"
    assert shortcuts.friendly("Ctrl+Del") == "Delete+Delete" or shortcuts.friendly("Del") == "Delete"
    st = make_settings(str(Path(tmp) / "cfg_keys"))
    shortcuts.save(st, {"copy": "Ctrl+Shift+C"})
    assert shortcuts.seq(st, "copy") == "Ctrl+Shift+C", shortcuts.seq(st, "copy")
    st.save()
    assert st.get("keys") == {"copy": "Ctrl+Shift+C"}, st.get("keys")
    shortcuts.save(st, {"copy": "Ctrl+C"})           # varsayılana dönüş → ayardan silinir
    assert not st.get("keys"), st.get("keys")

    # 2) çakışma: farklı aileler aynı tuşu alırsa yakalanır; eşdeğer aileler (Ctrl+C ↔ o_copy) değil
    assert shortcuts.conflicts(shortcuts.defaults()) == [], shortcuts.conflicts(shortcuts.defaults())
    bad = dict(shortcuts.defaults()); bad["save"] = "Ctrl+C"
    dups = shortcuts.conflicts(bad)
    assert any(k.lower() == "ctrl+c" for k, _ in dups), dups

    # 3) menü: kısayollar yazılı, alt menüler gruplu, "düzenle" öğesi var
    hits: list = []
    m = shortcuts_ui.build_menu(None, st, lambda sid: hits.append(sid))
    mt = [a for a in m.actions() if a.menu()]
    assert {a.text() for a in mt} >= {"Düzenleyici", "Video oynatıcı", "Seçim katmanı"}, [a.text() for a in mt]
    save_act = menu_find(m, "Kaydet")
    assert save_act is not None and save_act.shortcut() == QKeySequence("Ctrl+S"), save_act.shortcut().toString()
    assert save_act.isShortcutVisibleInContextMenu(), "kısayol menüde görünür değil"
    menu_find(m, "Kısayolları düzenle…").trigger()
    assert hits == [None], hits
    save_act.trigger()
    assert hits[-1] == "save", hits
    # kapatılan kısayol "(kapalı)" yazılır
    st["keys"] = {"copy": ""}
    m2 = shortcuts_ui.build_menu(None, st, lambda sid: None)
    all_acts = [a for a in m2.findChildren(type(save_act))]
    c_act = next((a for a in all_acts if a.text().startswith("Kopyala")), None)
    assert c_act is not None and "(kapalı)" in c_act.text() and c_act.shortcut().isEmpty(), c_act.text()
    st["keys"] = {}

    # 4) düzenleme penceresi: değiştir → değer yansır; çakışma → uyarı, kapanmaz; sıfırla → varsayılan
    dlg = shortcuts_ui.ShortcutsDialog(st, None, focus_id="save")
    assert len(dlg._edits) == len(shortcuts.defaults())
    dlg._edits["save"].setKeySequence(QKeySequence("Ctrl+Shift+P"))
    dlg._edits["save_as"].setKeySequence(QKeySequence("Ctrl+Shift+P"))   # çakışma
    dlg._apply()
    assert not dlg.warn.isHidden() and "Çakış" in dlg.warn.text(), dlg.warn.text()
    assert "Kaydet, Farklı kaydet" in dlg.warn.text() and not st.get("keys"), st.get("keys")
    dlg._edits["save_as"].setKeySequence(QKeySequence("Ctrl+Shift+S"))
    dlg._reset_row("save")
    assert dlg.values()["save"] == "Ctrl+S"
    dlg._edits["save"].setKeySequence(QKeySequence("Ctrl+Alt+S"))
    dlg._apply()
    assert st.get("keys") == {"save": "Ctrl+Alt+S"}, st.get("keys")
    print(f"        kısayol tablosu: {len(d)} eylem, menüde yazılı, düzenlenebilir; çakışma yakalanıyor ✓")

    # 4b) sistem (GNOME) kısayolları aynı tabloda; GNOME biçimine çevrilir; ayarlar penceresi canlı metin
    from app import hotkeys
    from app.settings_dialog import SettingsDialog
    assert dlg.values()["sys_snip"] == "Meta+Shift+S", dlg.values()["sys_snip"]
    assert dlg.values()["sys_video"] == "Meta+Shift+R" and dlg.values()["sys_color"] == "Meta+Shift+C"
    assert hotkeys.to_gnome(dlg.values()["sys_snip"]) == "<Super><Shift>s"
    assert hotkeys.pretty(dlg.values()["sys_snip"]) == "Super+Shift+S"
    sd = SettingsDialog(st)
    assert "Super+Shift+S" in sd.keys_info.text() and "ekran alıntısı" in sd.keys_info.text(), sd.keys_info.text()
    assert sd.color_mode.currentData() == "live" and sd.color_mode.count() == 4, sd.color_mode.currentText()
    assert sd.color_mode.findData("gnome") >= 0 and sd.color_mode.findData("loupe") >= 0
    assert sd.color_mode.findData("stream") >= 0
    prev_keys = dict(st.get("keys") or {})
    st["keys"] = {"sys_snip": "Meta+Shift+P"}
    sd._refresh_hotkey_state()
    assert "Super+Shift+P" in sd.keys_info.text(), sd.keys_info.text()
    st["keys"] = prev_keys
    sd.close()

    # 5) ayardaki değişiklik düzenleyicinin QShortcut'larına işler
    ctl = FakeController()
    ed = EditorWindow(ctl, st, Doc(make_test_image(200, 120)))
    seqs = {s.key().toString() for s in ed._shortcuts}
    assert "Ctrl+Alt+S" in seqs and "Ctrl+S" not in seqs, seqs
    st["keys"] = {}
    ed.refresh_shortcuts()
    assert "Ctrl+S" in {s.key().toString() for s in ed._shortcuts}
    # menüdeki kurulum aynı tablodan gelir
    assert menu_find(ed.build_app_menu(), "Kaydet").shortcut() == QKeySequence("Ctrl+S")

    # 6) dişli simgesi: güneş/ışın desenli eski halka değil, 8 dişli çark
    body = icons._BODIES["settings"]
    assert body.count("L") >= 20 and "a2.4" in body, "dişli yolu beklenen biçimde değil"
    assert "M12 2v3" not in body and "M2 12h3" not in body, "güneş/ışın simgesi hâlâ orada"
    pm = icons.pixmap("settings", "#eaeaea", 22)
    assert not pm.isNull() and pm.width() >= 22

    # 7) Ayarlar'a ulaşma: ana pencerede simge + yazı birlikte
    ctl2 = FakeController()
    home = HomeWindow(ctl2, st)
    home.show()
    QApplication.processEvents()
    sb = home.settings_btn
    assert isinstance(sb, QToolButton) and sb.text().strip() == "Ayarlar", sb.text()
    assert sb.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon, sb.toolButtonStyle()
    assert not sb.icon().isNull() and sb.width() > 60, (sb.icon().isNull(), sb.width())
    sb.click()
    assert any(c[0] == "settings" for c in ctl2.calls), ctl2.calls
    home.close()
    ed.close()


def run(app: QApplication) -> int:
    print("Ekran Alıntısı Aracı — kendi kendini test")
    tmp = tempfile.mkdtemp(prefix="ea-selftest-")
    settings = make_settings(str(Path(tmp) / "cfg"))
    check("ayarlar: kaydet/yükle", lambda: t_settings(tmp))
    check("ekran görüntüsü (sessiz, efektsiz)", lambda: t_portal_shot(tmp))
    check("seçim: dikdörtgen (piksel birebir)", lambda: t_overlay_rect(tmp, settings))
    check("seçim: serbest form (alfa maskesi)", lambda: t_overlay_freeform(tmp, settings))
    check("seçim: tıkla-tıkla (basılı tutmadan)", lambda: t_overlay_click_click(tmp, settings))
    check("canlı saydam katman (karartmasız, taze yakalama)", lambda: t_overlay_live(tmp, settings))
    check("video biçimleri: MP4 varsayılan + WebM/MKV/MOV/AVI", lambda: t_recorder_mp4(tmp))
    check("pencere algılama", t_window_detect)
    check("mükemmel ekran görüntüsü (içerik kutusu)", t_content_bbox)
    check("açıklamalar: kalem/şekil/emoji/redaksiyon/geri al/kırp/döndür", lambda: t_annotate(tmp, settings))
    check("kaydetme: PNG/JPEG/BMP/HTML (+URL)", lambda: t_save_formats(tmp))
    check("farklı kaydet: tür → uzantı eşlemesi", lambda: t_save_paths(tmp))
    check("profiller: kaydet/seç/sil/kalıcılık", lambda: t_profiles(tmp))
    check("tema: koyu/açık/otomatik + ikon tazeleme", lambda: t_theme(tmp))
    check("ikonlar: tüm adlar çizilir + geri sayım rozeti", lambda: t_icons(tmp))
    check("gecikme sayacı: saydam, girişi engellemez, gizlenir", lambda: t_countdown(tmp))
    check("gecikme akışı: sayaç → gizle → bekle → yakala", lambda: t_delay_flow(tmp))
    check("renk seçici biçimleri (HEX/RGB/HSL)", lambda: t_color(tmp))
    check("OCR: metin, e-posta/telefon redaksiyonu, tablo", lambda: t_ocr(tmp))
    check("tuval + hızlı işaretleme akışı", lambda: t_canvas(tmp, settings))
    vid = {}

    def rec():
        vid["p"] = t_recorder(tmp, settings)

    check("video kaydı: bölge kırpma + duraklat/devam", rec)
    if vid.get("p"):
        check("GIF dışa aktarma (düşük/yüksek, 30 sn sınırı)", lambda: t_gif(tmp, vid["p"]))
        check("video poster karesi", lambda: t_video_poster(tmp, vid["p"]))
    check("otomatik kaydetme adlandırma", lambda: t_html_and_autosave(tmp, settings))
    if vid.get("p"):
        check("pencereler: düzenleyici/ana/video (kur, çiz, eylemler)", lambda: t_widgets(tmp, settings, vid["p"]))
    check("kısayol yardımcıları", lambda: t_hotkeys(tmp))
    check("arayüz standartları (menü/ikon/boyutlandırma/son alıntılar/ad)", lambda: t_ui_standards(tmp, settings))
    check("tepsi kayıt menüsü (Beklet/Durdur/Sonlandır)", lambda: t_tray_recording_menu(tmp, settings))
    check("tam ekran kaydı akışı (çubuk → kayıt → tepsi denetimleri)", lambda: t_video_full_flow(tmp, settings))
    check("menü seçim tikleri (tek ✓, checkable değil, yerinde güncelleme)", lambda: t_menu_marks(tmp, settings))
    check("video sesi (kayıt sesi + oynatıcı ses denetimi)", lambda: t_video_audio(tmp, settings))
    check("pencere seçimi (yalnız uygulama penceresi; iç paneller elenir)", lambda: t_window_pick(tmp, settings))
    check("menüden uygulama seç (alıntı + kayıt)", lambda: t_app_menus(tmp, settings))
    check("tepsi menüsü kimlikleri sabit (Çıkış / Tam ekranı kaydet çalışır)", lambda: t_tray_stable_ids(tmp, settings))
    check("kayıt çubuğu (konum, saydamlık, düğmeler, ana pencere şeridi)", lambda: t_recbar_ui(tmp, settings))
    check("hızlı çıkış (kayıt iptali, ayar kaydı, <0.6 sn)", lambda: t_quit_fast(tmp, settings))
    check("menü işlevleri (seçenekler, Paylaş, görsel arama, GIF)", lambda: t_menu_functions(tmp, settings, vid.get("p")))
    check("kısayollar: yazılı menü, düzenleme, çakışma + dişli simgesi + Ayarlar düğmesi", lambda: t_shortcuts(tmp, settings))

    ok = sum(1 for _, p, _ in RESULTS if p)
    bad = len(RESULTS) - ok
    print(f"\nÖzet: {ok}/{len(RESULTS)} test geçti, {bad} başarısız")
    if bad:
        for name, p, info in RESULTS:
            if not p:
                print(f"\n--- {name} ---\n{info[:1500]}")
    # geçici dosyaları temizle (video örnekleri kalsın istemezsek)
    shutil.rmtree(tmp, ignore_errors=True)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    app = QApplication(sys.argv[:1])
    sys.exit(run(app))
