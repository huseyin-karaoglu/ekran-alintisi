"""Görselden arama: Google Lens, Yandex, Bing, DuckDuckGo.

- Google Lens ve Yandex görüntüyü doğrudan yükleyip sonuç sayfasının adresini döndürür.
- Bing görsel yükleme uç noktası sık değiştiği için yükleme denenir; sonuç adresi çıkmazsa
  görüntü panoya kopyalanır ve Bing Görseller açılır (arama kutusuna Ctrl+V yapıştırılır).
- DuckDuckGo'nun görselden arama uç noktası yoktur: görüntü panoya kopyalanır, DuckDuckGo açılır.
"""
from __future__ import annotations

import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0.0.0 Safari/537.36")

ENGINES: list[tuple[str, str, str]] = [
    ("google", "Google Lens", "lens"),
    ("yandex", "Yandex Görseller", "lens"),
    ("bing", "Bing Görseller", "lens"),
    ("duckduckgo", "DuckDuckGo", "lens"),
]

HOME = {
    "google": "https://lens.google.com/",
    "yandex": "https://yandex.ru/images/",
    "bing": "https://www.bing.com/images",
    "duckduckgo": "https://duckduckgo.com/",
}

PASTE_HINT = {
    "bing": "Bing açıldı — görüntü panoda; arama kutusuna Ctrl+V ile yapıştırın.",
    "duckduckgo": "DuckDuckGo açıldı — görüntü panoda (DuckDuckGo görseli doğrudan aramaz).",
    "google": "Google Lens açıldı — görüntü panoda; Ctrl+V ile de yükleyebilirsiniz.",
    "yandex": "Yandex açıldı — görüntü panoda; Ctrl+V ile de yükleyebilirsiniz.",
}


class VisualSearchError(RuntimeError):
    pass


def _multipart(fields: dict[str, str], files: dict[str, tuple[str, str, bytes]], boundary: str) -> bytes:
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k, (filename, ctype, payload) in files.items():
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; '
                  f'filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'.encode())
        out.write(payload)
        out.write(b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue()


def _post(url: str, fields: dict[str, str], files: dict[str, tuple[str, str, bytes]],
          referer: str | None = None, timeout: float = 25.0) -> tuple[int, str, bytes]:
    boundary = "----EkranAlintisi" + uuid.uuid4().hex[:16]
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": UA,
        "Accept": "text/html,application/json,*/*",
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, data=_multipart(fields, files, boundary), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.geturl(), r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.geturl(), exc.read()


def google_lens(png: bytes, timeout: float = 25.0) -> str:
    """Google Lens'e yükler; sonuç sayfasının adresini döndürür."""
    st, url, _body = _post(f"https://lens.google.com/v3/upload?st={int(time.time() * 1000)}",
                           {}, {"encoded_image": ("ekran-alintisi.png", "image/png", png)},
                           timeout=timeout)
    if st != 200 or "google." not in url or "vsrid" not in url and "search" not in url:
        raise VisualSearchError(f"Google Lens yüklenemedi (HTTP {st})")
    return url


def yandex(png: bytes, timeout: float = 25.0) -> str:
    """Yandex Görseller'e yükler; cbir_id ile sonuç adresini döndürür."""
    meta = json.dumps({"blocks": [{"block": "b-page_type_search-by-image__link"}]})
    q = urllib.parse.quote(meta)
    st, _url, body = _post(
        f"https://yandex.ru/images/search?rpt=imageview&format=json&request={q}",
        {"rpt": "imageview", "format": "json", "request": meta},
        {"upfile": ("blob", "image/png", png)},
        referer="https://yandex.ru/images/", timeout=timeout)
    if st != 200:
        raise VisualSearchError(f"Yandex yüklenemedi (HTTP {st})")
    try:
        data = json.loads(body.decode("utf-8", "replace"))
        cbir = data["blocks"][0]["params"]["cbirId"]
    except Exception as exc:  # noqa: BLE001
        raise VisualSearchError(f"Yandex yanıtı anlaşılamadı: {exc}") from exc
    return "https://yandex.ru/images/search?rpt=imageview&cbir_id=" + urllib.parse.quote(str(cbir), safe="")


def bing(png: bytes, timeout: float = 25.0) -> str | None:
    """Bing görsel yükleme (desteklenirse sonuç adresi; değilse None → pano+yapıştır)."""
    try:
        st, url, body = _post(
            "https://www.bing.com/images/search?view=detailv2&iss=sbiupload&FORM=SBIIDP&sbisrc=ImgDropper&idpbck=1",
            {"imgurl": "", "cbir": "sbi", "imageBin": ""},
            {"imgurl": ("blob", "image/png", png)},
            referer="https://www.bing.com/images/", timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    if st != 200:
        return None
    text = body.decode("utf-8", "replace")
    m = re.search(r'"insightsToken":"([^"]{20,})"', text) or re.search(r"insightsToken=([A-Za-z0-9_%\-+=]{20,})", text)
    if m:
        return ("https://www.bing.com/images/search?view=detailv2&iss=sbi&FORM=SBIIDP&sbisrc=UrlPaste&q=imgurl:"
                "&insightsToken=" + urllib.parse.quote(m.group(1), safe=""))
    return None


def lookup(engine: str, png: bytes) -> tuple[str, str, str]:
    """(kip, adres, açıklama) döndürür. kip: 'url' → adresi aç; 'paste' → panoya kopyala + adresi aç."""
    engine = (engine or "google").lower()
    if engine == "google":
        try:
            return "url", google_lens(png), "Google Lens sonuçları tarayıcıda açıldı"
        except Exception:  # noqa: BLE001
            return "paste", HOME["google"], PASTE_HINT["google"]
    if engine == "yandex":
        try:
            return "url", yandex(png), "Yandex Görseller sonuçları tarayıcıda açıldı"
        except Exception:  # noqa: BLE001
            return "paste", HOME["yandex"], PASTE_HINT["yandex"]
    if engine == "bing":
        url = bing(png)
        if url:
            return "url", url, "Bing görsel arama tarayıcıda açıldı"
        return "paste", HOME["bing"], PASTE_HINT["bing"]
    if engine == "duckduckgo":
        return "paste", HOME["duckduckgo"], PASTE_HINT["duckduckgo"]
    raise VisualSearchError(f"bilinmeyen arama motoru: {engine}")
