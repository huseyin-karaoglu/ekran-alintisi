"""Görüntüden içerik/pencere sınırı kestirimi (Wayland'de pencere listesi API'si yok).

- content_bbox: seçim içindeki boş kenar boşluklarını kırpar ("Mükemmel ekran görüntüsü").
- WindowDetector: 1/4 ölçekte bulanıklaştırılmış görüntüde *işaret tutarlı* basamak kenarlarını
  arar (gürültülü duvar kağıdına dayanıklı), ekran kenarlarını sanal çizgi sayar (tam
  ekran/yarı ekran pencereler) ve imleci içeren adayları en içtekiden dıştakine sıralar.
"""
from __future__ import annotations

import numpy as np


def _gray(arr: np.ndarray) -> np.ndarray:
    a = arr.astype(np.float32)
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def content_bbox(arr: np.ndarray, rect: tuple[int, int, int, int], pad: int = 6,
                 edge_thr: float = 16.0) -> tuple[int, int, int, int]:
    """rect=(x,y,w,h) içindeki içeriği saran en küçük kutuya daraltır."""
    x, y, w, h = rect
    H, W = arr.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return rect
    sub = arr[y0:y1, x0:x1]
    g = _gray(sub)
    gx = np.zeros_like(g)
    gy = np.zeros_like(g)
    gx[:, 1:] = np.abs(np.diff(g, axis=1)) > edge_thr
    gy[1:, :] = np.abs(np.diff(g, axis=0)) > edge_thr
    edge = (gx > 0) | (gy > 0)
    rows = np.where(edge.sum(axis=1) > max(3, sub.shape[1] * 0.004))[0]
    if rows.size == 0:
        return rect
    cols = np.where(edge.sum(axis=0) > max(3, sub.shape[0] * 0.004))[0]
    if cols.size == 0:
        return rect
    t, b = int(rows[0]), int(rows[-1]) + 1
    l, r = int(cols[0]), int(cols[-1]) + 1
    nw, nh = r - l + 2 * pad, b - t + 2 * pad
    if nw * nh < 0.05 * w * h or nw < 8 or nh < 8:
        return rect
    nx0 = max(x, x0 + l - pad)
    ny0 = max(y, y0 + t - pad)
    nx1 = min(x + w, x0 + r + pad)
    ny1 = min(y + h, y0 + b + pad)
    return (nx0, ny0, max(1, nx1 - nx0), max(1, ny1 - ny0))


def _blur3(x: np.ndarray) -> np.ndarray:
    k = np.array([1.0, 2.0, 1.0], dtype=np.float32) / 4.0

    def conv(v: np.ndarray, axis: int) -> np.ndarray:
        pad = [(0, 0)] * v.ndim
        pad[axis] = (1, 1)
        p = np.pad(v, pad, mode="edge")
        if axis == 0:
            return (p[:-2] + 2 * p[1:-1] + p[2:]) / 4.0
        return (p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]) / 4.0

    return conv(conv(x, 0), 1)


class WindowDetector:
    """Basamak kenarlarından pencere adaylarını çıkarır (en içteki aday önce)."""

    SCALE = 4

    def __init__(self, arr: np.ndarray, thr: float = 5.0, cov: float = 0.5, min_side: int = 96,
                 x11: list[dict] | None = None):
        arr = np.asarray(arr)
        self.x11 = x11 or []
        H, W = arr.shape[:2]
        self.H, self.W = H, W
        S = self.SCALE
        hh, ww = H // S, W // S
        small = arr[:hh * S, :ww * S].astype(np.float32).reshape(hh, S, ww, S, arr.shape[2]).mean(axis=(1, 3))
        gray = _blur3(small.mean(axis=2))
        self.h, self.w = gray.shape
        h, w = self.h, self.w
        dv = np.zeros((h, w), np.float32)
        dh = np.zeros((h, w), np.float32)
        dv[:, 2:-2] = gray[:, 4:] - gray[:, :-4]
        dh[2:-2, :] = gray[4:, :] - gray[:-4, :]
        self.thr, self.cov, self.min_side = thr, cov, max(8, min_side // S)
        # işaret tutarlı basamak haritaları + integral görüntüleri
        self.ivp = self._integ(dv > thr)
        self.ivn = self._integ(dv < -thr)
        self.ihp = self._integ(dh > thr)
        self.ihn = self._integ(dh < -thr)
        # uzun çizgiler: görüntünün en az %18'ini kaplayan işaret tutarlı basamaklar
        # (ekran kenarları sanal çizgi: kapsama 1)
        lmin_v = max(self.min_side, int(h * 0.18))
        lmin_h = max(self.min_side, int(w * 0.18))
        def _cluster(vals: list[int]) -> list[int]:
            """Yakın çizgileri (bulanıklaştırmanın oluşturduğu kenar bandı) tek çizgiye indirger."""
            groups: list[list[int]] = []
            for v in sorted(vals):
                if groups and v - groups[-1][-1] <= 2:
                    groups[-1].append(v)
                else:
                    groups.append([v])
            return [int(round(sum(g) / len(g))) for g in groups]

        self.cols = [0, w - 1] + _cluster([x for x in range(2, w - 2) if self._vcount(x) >= lmin_v])
        self.rows = [0, h - 1] + _cluster([y for y in range(2, h - 2) if self._hcount(y) >= lmin_h])
        self.small = small
        # tam çözünürlük gri ton + kenar gradyanları (aday dikdörtgenleri piksel hassasiyetine oturtmak için)
        full = arr[:, :, :3].astype(np.float32).mean(axis=2) if arr.ndim == 3 else arr.astype(np.float32)
        self.gray = full
        self.gx = np.abs(full[:, 1:] - full[:, :-1])
        self.gy = np.abs(full[1:, :] - full[:-1, :])
        self._cache: dict[tuple[int, int], list[tuple[int, int, int, int]]] = {}

    @staticmethod
    def _integ(mask: np.ndarray) -> np.ndarray:
        return np.cumsum(np.cumsum(mask.astype(np.int32), axis=0), axis=1)

    @staticmethod
    def _rect(I: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> int:
        s = int(I[y1 - 1, x1 - 1])
        if y0 > 0:
            s -= int(I[y0 - 1, x1 - 1])
        if x0 > 0:
            s -= int(I[y1 - 1, x0 - 1])
        if y0 > 0 and x0 > 0:
            s += int(I[y0 - 1, x0 - 1])
        return s

    def _vcount(self, x: int) -> int:
        return max(self._rect(self.ivp, 0, self.h, x, x + 1), self._rect(self.ivn, 0, self.h, x, x + 1))

    def _hcount(self, y: int) -> int:
        return max(self._rect(self.ihp, y, y + 1, 0, self.w), self._rect(self.ihn, y, y + 1, 0, self.w))

    def vcov(self, x: int, y0: int, y1: int) -> float:
        if x in (0, self.w - 1):
            return 1.0
        n = y1 - y0
        if n <= 0:
            return 0.0
        return max(self._rect(self.ivp, y0, y1, x, x + 1), self._rect(self.ivn, y0, y1, x, x + 1)) / n

    def hcov(self, y: int, x0: int, x1: int) -> float:
        if y in (0, self.h - 1):
            return 1.0
        n = x1 - x0
        if n <= 0:
            return 0.0
        return max(self._rect(self.ihp, y, y + 1, x0, x1), self._rect(self.ihn, y, y + 1, x0, x1)) / n

    def candidates(self, x: int, y: int) -> list[tuple[int, int, int, int]]:
        """İmleci içeren dikdörtgenler (tam görüntü koordinatı); en küçük/en içteki önce."""
        cx, cy = int(x) // self.SCALE, int(y) // self.SCALE
        key = (cx // 3, cy // 3)
        if key in self._cache:
            return self._cache[key]
        S = self.SCALE
        # en yakın 14 çizgi + ekran kenarları (uzaktaki gerçek kenar kaybolmasın)
        left = sorted(set([c for c in self.cols if c <= cx][-14:]) | {0})
        right = sorted(set([c for c in self.cols if c > cx][:14]) | {self.w - 1})
        top = sorted(set([r for r in self.rows if r <= cy][-14:]) | {0})
        bottom = sorted(set([r for r in self.rows if r > cy][:14]) | {self.h - 1})
        found: set[tuple[int, int, int, int]] = set()
        for t in reversed(top):
            for b in bottom:
                if b - t < self.min_side:
                    continue
                l = None
                for c in reversed(left):
                    if self.vcov(c, t, b) >= self.cov:
                        l = c
                        break
                r = None
                for c in right:
                    if self.vcov(c, t, b) >= self.cov:
                        r = c
                        break
                if l is None or r is None or r - l < self.min_side:
                    continue
                if self.hcov(t, l, r) < self.cov or self.hcov(b, l, r) < self.cov:
                    continue
                found.add((l * S, t * S, (r - l) * S, (b - t) * S))
        # en dıştaki tutarlı dikdörtgen = uygulamanın TAM penceresi (ekran kenarları sayılmaz):
        # gerçek çizgilerden kurulan en geniş kutu. İç içe paneller sonra eleme ile düşer.
        lc = [c for c in self.cols if 0 < c < self.w - 1]
        lr = [r for r in self.rows if 0 < r < self.h - 1]
        outer = None
        for l in lc:
            for r in reversed(lc):
                if r - l < self.min_side:
                    continue
                for t in lr:
                    for b in reversed(lr):
                        if b - t < self.min_side:
                            continue
                        if (self.vcov(l, t, b) >= self.cov and self.vcov(r, t, b) >= self.cov
                                and self.hcov(t, l, r) >= self.cov and self.hcov(b, l, r) >= self.cov):
                            outer = (l * S, t * S, (r - l) * S, (b - t) * S)
                            break
                    if outer:
                        break
                if outer:
                    break
            if outer:
                break
        if outer is not None:
            found.add(outer)
        screen = self.W * self.H
        # 1) XWayland pencereleri: gerçek geometri, üstteki önce
        x11_rects: list[tuple[int, int, int, int]] = []
        for it in self.x11:
            rx, ry, rw, rh = int(it["x"]), int(it["y"]), int(it["w"]), int(it["h"])
            rx, ry = max(0, rx), max(0, ry)
            rw, rh = min(rw, self.W - rx), min(rh, self.H - ry)
            if rw < 64 or rh < 64:
                continue
            if rx <= x < rx + rw and ry <= y < ry + rh:
                x11_rects.append((rx, ry, rw, rh))
        # --- 1) GERÇEK pencere listesi (XWayland + GNOME eklentisi): imlecin üstünde bir
        #     uygulama penceresi varsa YALNIZ onlar aday olur. Görüntüden kenar kestirimi hiç
        #     kullanılmaz → uygulama içindeki paneller/araç çubukları pencere sanılmaz. ---
        if x11_rects:
            uniq_x: list[tuple[int, int, int, int]] = []
            for rc in x11_rects:          # üstteki pencere önce (list_windows sırası)
                if any(abs(rc[0] - o[0]) <= 6 and abs(rc[1] - o[1]) <= 6 and abs(rc[2] - o[2]) <= 6
                       and abs(rc[3] - o[3]) <= 6 for o in uniq_x):
                    continue
                uniq_x.append(rc)
            self._cache[key] = uniq_x
            return uniq_x
        # --- 2) Pencere listesi yok (saf Wayland, eklenti kapalı): görüntüden kestirim.
        #     Yalnız pencereye benzeyen BÜYÜK kutular aday olur; bir başkasının içinde kalan
        #     paneller elenir; sıralama en DIŞTAKİ (uygulamanın tamamı) önce, tam ekran en sonda. ---
        scored = []
        for rc in found:
            l, t, w, h = rc
            S = self.SCALE
            cl, ct, cw, ch = l // S, t // S, w // S, h // S
            cr, cb = cl + cw, ct + ch
            real = 0                       # ekran kenarına yapışık olmayan gerçek kenar sayısı
            if cl > 1:
                real += 1
            if ct > 1:
                real += 1
            if cr < self.w - 2:
                real += 1
            if cb < self.h - 2:
                real += 1
            scored.append((-real, -(w * h), rc))
        scored.sort(key=lambda k: (k[0], k[1]))
        cand: list[tuple[int, int, int, int, int]] = []      # (gerçek kenar sayısı, rect)
        for neg_real, _a, rc in scored:
            real = -neg_real
            if real < 3:                   # ekran kenarlarına yapışık sanal kutu (duvar kağıdı/panel) → pencere değil
                continue
            rc = self.refine(rc)
            if rc[2] < 160 or rc[3] < 110:          # pencere olamayacak kadar küçük (panel/düğme)
                continue
            if rc[2] * rc[3] < screen * 0.05:       # ekranın %5'inden küçük (iç panel/araç çubuğu)
                continue
            if not any(abs(rc[0] - o[1][0]) <= 8 and abs(rc[1] - o[1][1]) <= 8
                       and abs(rc[2] - o[1][2]) <= 8 and abs(rc[3] - o[1][3]) <= 8 for o in cand):
                cand.append((real, rc))

        def _inside_ratio(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
            ax, ay, aw, ah = a
            bx, by, bw, bh = b
            ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
            iy = max(0, min(ay + ah, by + bh) - max(ay, by))
            return (ix * iy) / float(aw * ah) if aw * ah else 0.0

        # iç içe olanlar: bir başkasının içinde kalan küçük kutu (uygulama içi panel/araç çubuğu)
        # ELENİR — ama yalnız kapsayan kutu en az onun kadar "gerçek kenarlı" ise.
        kept = [(real, rc) for real, rc in cand
                if not any(orl >= real and o[2] * o[3] > rc[2] * rc[3] * 1.15 and _inside_ratio(rc, o) >= 0.88
                           for orl, o in cand if o is not rc)]
        if outer is not None:
            # dış çerçeve bulunduysa yalnız onun içindeki tutarlı kutular kalır (dışarı taşan
            # "panel + ekran kenarı" melez kutuları atılır); içtekiler zaten yukarıda elendi
            kept = [(real, rc) for real, rc in kept if _inside_ratio(rc, outer) >= 0.88]
        kept.sort(key=lambda t: (-t[0], -(t[1][2] * t[1][3])))      # dört gerçek kenarlı, büyük (tüm uygulama) önce
        out = [rc for _r, rc in kept][:8]
        self._cache[key] = out
        return out

    def refine(self, rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """Kaba (1/4 ölçek) dikdörtgenin kenarlarını tam çözünürlükteki en güçlü çizgiye oturt."""
        x, y, w, h = rect
        H, W = self.H, self.W
        x1, y1 = x + w, y + h
        R = max(4, self.SCALE * 2)
        ys0, ys1 = max(0, y + 6), min(H - 1, y1 - 6)
        xs0, xs1 = max(0, x + 6), min(W - 1, x1 - 6)

        def edge_x(guess: int) -> int:
            lo, hi = max(1, guess - R), min(W - 1, guess + R)
            if hi <= lo:
                return guess
            if ys1 <= ys0:
                return guess
            prof = self.gx[ys0:ys1, lo - 1:hi].mean(axis=0)
            return lo + int(np.argmax(prof))

        def edge_y(guess: int) -> int:
            lo, hi = max(1, guess - R), min(H - 1, guess + R)
            if hi <= lo:
                return guess
            if xs1 <= xs0:
                return guess
            prof = self.gy[lo - 1:hi, xs0:xs1].mean(axis=1)
            return lo + int(np.argmax(prof))

        nx, nx1 = edge_x(x), edge_x(x1)
        ny, ny1 = edge_y(y), edge_y(y1)
        if nx1 - nx < 48 or ny1 - ny < 48:
            return rect
        return (nx, ny, nx1 - nx, ny1 - ny)

    def ring_contrast(self, rect: tuple[int, int, int, int]) -> float:
        """Pencere içi kenar halkası ile dışı arasındaki renk farkı (L2, 0-441)."""
        S = self.SCALE
        x, y = rect[0] // S, rect[1] // S
        rw, rh = rect[2] // S, rect[3] // S
        h, w = self.h, self.w
        if rw < 4 or rh < 4:
            return 0.0
        small = self.small
        x1, y1 = x + rw, y + rh

        def med(ys, xs):
            ys = np.clip(ys, 0, h - 1)
            xs = np.clip(xs, 0, w - 1)
            return np.median(small[ys, xs].reshape(-1, 3), axis=0)

        cols_i = np.concatenate([np.arange(x + 2, x1 - 2), np.arange(x + 2, x1 - 2)])
        rows_i = np.concatenate([np.full(rw - 4, y + 2), np.full(rw - 4, y1 - 3)])
        cols_o = np.concatenate([np.arange(x + 2, x1 - 2), np.arange(x + 2, x1 - 2)])
        rows_o = np.concatenate([np.full(rw - 4, y - 3), np.full(rw - 4, y1 + 2)])
        inside = med(rows_i, cols_i)
        outside = med(rows_o, cols_o)
        return float(np.sqrt(float(((inside - outside) ** 2).sum())))

    def detect(self, x: int, y: int, level: int = 0) -> tuple[int, int, int, int] | None:
        """İmleç altındaki en içteki pencere (level=1 bir dıştaki, …)."""
        cands = self.candidates(x, y)
        if not cands:
            return None
        return cands[min(max(0, level), len(cands) - 1)]
