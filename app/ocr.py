"""Metin eylemleri: cihaz üstü OCR (EasyOCR), satır birleştirme, tablo, redaksiyon."""
from __future__ import annotations

import re
import threading

import numpy as np
from PyQt6.QtCore import QThread, pyqtSignal

from .config import CACHE_DIR

_READERS: dict[tuple[str, ...], object] = {}
_LOCK = threading.Lock()

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\w])(\+?\d[\d\s().\-]{7,18}\d)(?![\w])")


class OcrError(RuntimeError):
    pass


def _lanes(lang: str) -> list[str]:
    """Ayarlardaki dil kodu -> EasyOCR dil listesi (tr modeli Latin/İngilizceyi kapsar)."""
    parts = [p.strip().lower() for p in re.split(r"[+,; ]+", lang or "tr") if p.strip()]
    if not parts:
        parts = ["tr"]
    return parts


def get_reader(lang: str):
    key = tuple(_lanes(lang))
    with _LOCK:
        if key in _READERS:
            return _READERS[key]
        import easyocr  # tembel içe aktarma: açılış süresini kısaltır

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        reader = easyocr.Reader(list(key), gpu=False, verbose=False,
                                model_storage_directory=str(CACHE_DIR / "easyocr"),
                                user_network_directory=str(CACHE_DIR / "easyocr" / "user_network"))
        _READERS[key] = reader
        return reader


def warmup(lang: str = "tr") -> bool:
    try:
        get_reader(lang)
        return True
    except Exception:  # noqa: BLE001
        return False


def recognize(rgb: np.ndarray, lang: str = "tr") -> list[dict]:
    """RGB dizisinden kelime kutuları: [{'box':(x0,y0,x1,y1),'text':..,'conf':..}]"""
    if rgb.ndim != 3:
        raise OcrError("OCR için RGB görüntü gerekli")
    reader = get_reader(lang)
    # çok küçük görüntülerde easyocr kırılır: 2x büyüt
    arr = rgb
    scale = 1.0
    if min(rgb.shape[:2]) < 40:
        raise OcrError("Görüntü OCR için çok küçük")
    out = []
    for box, text, conf in reader.readtext(arr, detail=1, paragraph=False):
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        if not text.strip():
            continue
        out.append({"box": (min(xs) * scale, min(ys) * scale, max(xs) * scale, max(ys) * scale),
                    "text": text.strip(), "conf": float(conf)})
    out.sort(key=lambda w: (round((w["box"][1] + w["box"][3]) / 2 / 8), w["box"][0]))
    return out


def lines_from_boxes(words: list[dict]) -> list[dict]:
    """Kelimeleri satırlara gruplar; her kelimenin satır içi karakter aralığını hesaplar."""
    if not words:
        return []
    med_h = float(np.median([w["box"][3] - w["box"][1] for w in words])) or 12.0
    ws = sorted(words, key=lambda w: ((w["box"][1] + w["box"][3]) / 2, w["box"][0]))
    groups: list[list[dict]] = []
    centers: list[float] = []
    for w in ws:
        yc = (w["box"][1] + w["box"][3]) / 2
        placed = False
        for gi, gy in enumerate(centers):
            if abs(yc - gy) <= med_h * 0.60:
                groups[gi].append(w)
                centers[gi] = (gy * (len(groups[gi]) - 1) + yc) / len(groups[gi])
                placed = True
                break
        if not placed:
            groups.append([w])
            centers.append(yc)
    lines = []
    order = sorted(range(len(groups)), key=lambda i: centers[i])
    for gi in order:
        g = sorted(groups[gi], key=lambda w: w["box"][0])
        text = ""
        parts = []
        for k, w in enumerate(g):
            if k:
                text += " "
            start = len(text)
            text += w["text"]
            parts.append({"text": w["text"], "box": w["box"], "start": start, "end": len(text)})
        lines.append({
            "text": text,
            "box": (min(w["box"][0] for w in g), min(w["box"][1] for w in g),
                    max(w["box"][2] for w in g), max(w["box"][3] for w in g)),
            "words": parts,
        })
    return lines


def full_text(lines: list[dict]) -> str:
    return "\n".join(l["text"] for l in lines)


def table_tsv(words: list[dict], lines: list[dict] | None = None) -> str:
    """Kelimeleri satır/sütun ızgarasına yerleştirip TSV üretir (Excel/Word'e yapıştırma)."""
    lines = lines if lines is not None else lines_from_boxes(words)
    if not lines:
        return ""
    rows = []
    for l in lines:
        # satır içindeki sözcükleri x boşluklarına göre hücrelere ayır
        cells: list[str] = []
        cur = ""
        prev_x1 = None
        med_h = np.median([w["box"][3] - w["box"][1] for w in l["words"]]) or 12.0
        for w in l["words"]:
            gap = w["box"][0] - prev_x1 if prev_x1 is not None else 0
            if prev_x1 is not None and gap > med_h * 0.9:
                cells.append(cur.strip())
                cur = ""
            cur = (cur + " " + w["text"]).strip()
            prev_x1 = w["box"][2]
        if cur:
            cells.append(cur.strip())
        rows.append(cells)
    ncol = max(len(r) for r in rows)
    out = []
    for r in rows:
        out.append("\t".join((r + [""] * ncol)[:ncol]))
    return "\n".join(out)


def _valid_phone(s: str) -> bool:
    digits = re.sub(r"\D", "", s)
    return 10 <= len(digits) <= 15


def redaction_boxes(lines: list[dict]) -> list[tuple[int, int, int, int]]:
    """E-posta ve telefon numaralarını içeren kelime kutularını birleştirip döndürür."""
    boxes: list[tuple[int, int, int, int]] = []
    for l in lines:
        spans: list[tuple[int, int]] = []
        for m in EMAIL_RE.finditer(l["text"]):
            spans.append(m.span())
        for m in PHONE_RE.finditer(l["text"]):
            if _valid_phone(m.group(1)):
                spans.append(m.span())
        for s0, s1 in spans:
            hit = [w for w in l["words"] if w["start"] < s1 and w["end"] > s0]
            if not hit:
                continue
            b = (min(h["box"][0] for h in hit), min(h["box"][1] for h in hit),
                 max(h["box"][2] for h in hit), max(h["box"][3] for h in hit))
            # hafif iç boşluk payı
            boxes.append((int(b[0]) - 2, int(b[1]) - 2, int(b[2]) + 2, int(b[3]) + 2))
    # çakışanları birleştir
    merged: list[tuple[int, int, int, int]] = []
    for b in boxes:
        if merged and not (b[0] > merged[-1][2] or b[2] < merged[-1][0] or b[1] > merged[-1][3] or b[3] < merged[-1][1]):
            m = merged[-1]
            merged[-1] = (min(m[0], b[0]), min(m[1], b[1]), max(m[2], b[2]), max(m[3], b[3]))
        else:
            merged.append(b)
    return merged


class OcrWorker(QThread):
    """Arka planda OCR çalıştırır."""

    done = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, rgb: np.ndarray, lang: str, parent=None):
        super().__init__(parent)
        self.rgb = rgb
        self.lang = lang

    def run(self):
        try:
            words = recognize(self.rgb, self.lang)
            lines = lines_from_boxes(words)
            self.done.emit({
                "words": words, "lines": lines, "text": full_text(lines),
                "table": table_tsv(words, lines), "redactions": redaction_boxes(lines),
                "lang": self.lang,
            })
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
