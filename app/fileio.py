"""Kaydetme / dışa aktarma / panoya kopyalama yardımcıları."""
from __future__ import annotations

import base64
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QFileDialog

from .annotate import Doc

FILTER_IMAGE = "Görüntü (*.png *.jpg *.jpeg *.bmp)"
FILTER_PNG = "PNG görüntüsü (*.png)"
FILTER_JPG = "JPEG görüntüsü (*.jpg *.jpeg)"
FILTER_BMP = "BMP görüntüsü (*.bmp)"
FILTER_HTML = "Web sayfası (*.html *.htm)"
SAVE_FILTERS = ";;".join([FILTER_IMAGE, FILTER_PNG, FILTER_JPG, FILTER_BMP, FILTER_HTML])

_EXT_PREFERENCE = [".png", ".jpg", ".jpeg", ".bmp", ".html", ".htm", ".gif", ".webm", ".mp4"]


def filter_extensions(filter_str: str | None) -> list[str]:
    """'JPEG görüntüsü (*.jpg *.jpeg)' → ['.jpg', '.jpeg']"""
    return [e.lower() for e in re.findall(r"\*(\.[A-Za-z0-9]+)", filter_str or "")]


def suffix_for_filter(filter_str: str | None) -> str:
    """Seçilen türe göre varsayılan uzantı (ör. JPEG → .jpg, Web sayfası → .html)."""
    exts = filter_extensions(filter_str)
    for pref in _EXT_PREFERENCE:
        if pref in exts:
            return pref
    return exts[0] if exts else ".png"


def normalize_save_path(path: str | Path, selected_filter: str | None = None) -> Path:
    """Dosya adının uzantısını seçilen türe uydurur.

    - Uzantı seçilen türle uyumluysa korunur (foo.png + PNG → foo.png).
    - Uyumsuzsa veya yoksa türün uzantısı yazılır (foo / foo.png + JPEG → foo.jpg).
    """
    p = Path(os.path.expanduser(str(path)))
    exts = filter_extensions(selected_filter)
    if exts and p.suffix.lower() in exts:
        return p
    target = suffix_for_filter(selected_filter)
    return p.with_suffix(target) if p.suffix else p.with_name(p.name + target)


def save_dialog_simple(parent, title: str, start_path: str | Path, filter_str: str) -> Path | None:
    """Tek türlü (ör. GIF) kaydetme penceresi: uzantı her zaman türe uydurulur."""
    dlg = QFileDialog(parent, title, str(start_path), filter_str)
    dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dlg.setFileMode(QFileDialog.FileMode.AnyFile)
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dlg.setDefaultSuffix(suffix_for_filter(filter_str).lstrip("."))
    if not dlg.exec():
        return None
    files = dlg.selectedFiles()
    if not files:
        return None
    return normalize_save_path(files[0], filter_str)


def save_dialog(parent, title: str, start_path: str | Path,
                selected_filter: str | None = None) -> tuple[Path | None, str]:
    """Kaydetme penceresi: tür değişince uzantı otomatik değişir; (yol, tür) döndürür."""
    dlg = QFileDialog(parent, title, str(start_path), SAVE_FILTERS)
    dlg.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dlg.setFileMode(QFileDialog.FileMode.AnyFile)
    dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    if selected_filter and selected_filter in SAVE_FILTERS.split(";;"):
        dlg.selectNameFilter(selected_filter)

    def sync(f: str):
        # Qt'nin kendi penceresinde: yeni ad yazılırken varsayılan uzantı türe göre eklenir
        dlg.setDefaultSuffix(suffix_for_filter(f).lstrip("."))

    sync(dlg.selectedNameFilter())
    dlg.filterSelected.connect(sync)
    if not dlg.exec():
        return None, ""
    files = dlg.selectedFiles()
    if not files:
        return None, ""
    flt = dlg.selectedNameFilter()
    return normalize_save_path(files[0], flt), flt


def _png_bytes(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def build_html(doc: Doc, url: str | None = None, add_url: bool = False) -> str:
    img = doc.render()
    b64 = base64.b64encode(_png_bytes(img)).decode("ascii")
    w, h = img.width(), img.height()
    foot = ""
    if add_url and url:
        foot = f'<p class="src"><a href="{html.escape(url)}">{html.escape(url)}</a></p>'
    return ("<!DOCTYPE html>\n<html lang=\"tr\">\n<head>\n<meta charset=\"utf-8\">\n"
            f"<title>Ekran alıntısı</title>\n</head>\n<body style=\"margin:16px;background:#fff\">\n"
            f"<img width=\"{w}\" height=\"{h}\" src=\"data:image/png;base64,{b64}\" alt=\"Ekran alıntısı\">\n"
            f"{foot}\n</body>\n</html>\n")


def save_snapshot(doc: Doc, path: str | Path, *, url: str | None = None,
                  html_add_url: bool = False) -> Path:
    """Doc'u uzantıya göre kaydeder (PNG/JPEG/BMP/HTML)."""
    path = Path(os.path.expanduser(str(path)))
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        path.write_text(build_html(doc, url=url, add_url=html_add_url), encoding="utf-8")
        return path
    if suffix in (".jpg", ".jpeg"):
        ok = doc.flattened(QColor("#ffffff")).save(str(path), "JPEG", 95)
    elif suffix == ".bmp":
        ok = doc.flattened(QColor("#ffffff")).save(str(path), "BMP")
    else:
        img = doc.render()
        if img.hasAlphaChannel():
            ok = img.save(str(path), "PNG")
        else:
            ok = img.convertToFormat(QImage.Format.Format_RGB32).save(str(path), "PNG")
    if not ok:
        raise OSError(f"dosya yazılamadı: {path}")
    return path


def copy_image(img: QImage):
    QApplication.clipboard().setImage(img)


def copy_text(text: str):
    QApplication.clipboard().setText(text)


def temp_png(doc: Doc, prefix: str = "ekran-alintisi-") -> Path:
    fd, tmp = tempfile.mkstemp(prefix=prefix, suffix=".png")
    os.close(fd)
    doc.flattened(QColor("#ffffff")).save(tmp, "PNG")
    return Path(tmp)


def open_external(path: str | Path):
    subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_url(url: str):
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show_in_folder(path: str | Path):
    p = Path(path)
    # GNOME Dosyalar'da dosyayı seçili göstermeye çalış; olmazsa klasörü aç
    if shutil.which("nautilus"):
        subprocess.Popen(["nautilus", "--select", str(p)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    else:
        open_external(p.parent)


def active_window_url() -> str | None:
    """Etkin pencerenin başlığı URL ise döndürür (HTML'de alt satır için, çaba harcamaz)."""
    return None
