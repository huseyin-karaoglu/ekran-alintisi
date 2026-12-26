"""10 aday kimlik (ad + logo SVG + PNG boyutları + .ico) üretir.

Çalıştırma:  .venv/bin/python tools/build_identities.py
Çıktı:       assets/identities/<slug>/logo.svg, icon-16..256.png, <slug>.ico, brand.json
             assets/identities/contact-sheet.png, assets/identities/index.html
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "identities"
SIZES = (16, 24, 32, 48, 64, 128, 256)

TILE = '''<defs>
  <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="{c1}"/>
    <stop offset="1" stop-color="{c2}"/>
  </linearGradient>
</defs>
<rect x="8" y="8" width="240" height="240" rx="54" fill="url(#g)"/>
<rect x="8.8" y="8.8" width="238.4" height="238.4" rx="53.2" fill="none" stroke="#ffffff" stroke-opacity=".28" stroke-width="1.6"/>'''

# Her kimlik: slug, ad, slogan, renk çifti, glif SVG (256 kutusunda, ortada)
IDENTITIES = [
    {
        "slug": "kesit", "name": "Kesit", "tagline": "Kes, yakala, paylaş",
        "c1": "#1f6feb", "c2": "#60cdff",
        "glyph": '''<path d="M96 84h64a12 12 0 0 1 12 12v64" fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round"/>
<path d="M160 172H96a12 12 0 0 1-12-12V96" fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round"/>
<path d="M96 96l24 24M160 160l-24-24" stroke="#fff" stroke-width="10" stroke-linecap="round" opacity=".9"/>
<circle cx="128" cy="128" r="9" fill="#fff"/>''',
    },
    {
        "slug": "kare", "name": "Kare", "tagline": "Tek karede an",
        "c1": "#0f766e", "c2": "#5eead4",
        "glyph": '''<rect x="86" y="86" width="84" height="84" rx="12" fill="#fff" fill-opacity=".22" stroke="#fff" stroke-width="14"/>
<path d="M104 112h48M104 128h48M104 144h28" stroke="#fff" stroke-width="9" stroke-linecap="round"/>
<path d="M70 100V70h30M156 70h30v30M186 156v30h-30M100 186H70v-30" fill="none" stroke="#fff" stroke-width="8" stroke-linecap="round" opacity=".75"/>''',
    },
    {
        "slug": "anlik", "name": "Anlık", "tagline": "Bir anda, hazır",
        "c1": "#7c3aed", "c2": "#c4b5fd",
        "glyph": '''<circle cx="128" cy="128" r="52" fill="none" stroke="#fff" stroke-width="11" opacity=".55"/>
<path d="M138 70l-42 66h30l-10 52 46-70h-32z" fill="#fff"/>
<circle cx="128" cy="128" r="0" fill="#fff"/>''',
    },
    {
        "slug": "cerceve", "name": "Çerçeve", "tagline": "Çerçeveye al",
        "c1": "#be123c", "c2": "#fda4af",
        "glyph": '''<path d="M92 78v-6a10 10 0 0 1 10-10h10M144 62h10a10 10 0 0 1 10 10v6M164 164v6a10 10 0 0 1-10 10h-10M112 180h-10a10 10 0 0 1-10-10v-6" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round"/>
<rect x="100" y="100" width="56" height="56" rx="10" fill="none" stroke="#fff" stroke-width="10" stroke-dasharray="14 10"/>
<circle cx="128" cy="128" r="9" fill="#fff"/>''',
    },
    {
        "slug": "yakala", "name": "Yakala", "tagline": "Hedefe tıkla, yakala",
        "c1": "#c2410c", "c2": "#fdba74",
        "glyph": '''<circle cx="122" cy="122" r="46" fill="none" stroke="#fff" stroke-width="12"/>
<circle cx="122" cy="122" r="16" fill="#fff"/>
<path d="M122 56v26M122 162v26M56 122h26M162 122h26" stroke="#fff" stroke-width="10" stroke-linecap="round"/>
<path d="M148 148l44 16-20 8-8 20z" fill="#fff" stroke="#fff" stroke-width="6" stroke-linejoin="round"/>''',
    },
    {
        "slug": "iz", "name": "İz", "tagline": "İzini bırak, işaretle",
        "c1": "#0369a1", "c2": "#7dd3fc",
        "glyph": '''<path d="M80 152c18-40 34-52 48-36s26 22 40-6 22-30 34-22" fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round"/>
<circle cx="84" cy="154" r="11" fill="#fff"/>
<circle cx="172" cy="120" r="9" fill="#fff" opacity=".85"/>
<path d="M76 84h12M172 84h12M76 180h12M172 180h12" stroke="#fff" stroke-width="8" stroke-linecap="round" opacity=".7"/>''',
    },
    {
        "slug": "pencere", "name": "Pencere", "tagline": "Pencereyi seç, al",
        "c1": "#374151", "c2": "#9ca3af",
        "glyph": '''<rect x="86" y="70" width="96" height="76" rx="12" fill="#fff" opacity=".35"/>
<rect x="74" y="94" width="108" height="86" rx="14" fill="none" stroke="#fff" stroke-width="12"/>
<path d="M74 114h108" stroke="#fff" stroke-width="10"/>
<circle cx="92" cy="106" r="5" fill="#fff"/><circle cx="108" cy="106" r="5" fill="#fff"/>
<rect x="92" y="128" width="46" height="10" rx="5" fill="#fff" opacity=".9"/>''',
    },
    {
        "slug": "makas", "name": "Makas", "tagline": "Kes ve al",
        "c1": "#4338ca", "c2": "#a5b4fc",
        "glyph": '''<circle cx="94" cy="176" r="20" fill="none" stroke="#fff" stroke-width="12"/>
<circle cx="162" cy="176" r="20" fill="none" stroke="#fff" stroke-width="12"/>
<path d="M106 160L168 74M150 160L88 74" stroke="#fff" stroke-width="12" stroke-linecap="round"/>
<circle cx="128" cy="126" r="7" fill="#fff"/>''',
    },
    {
        "slug": "alinti", "name": "Alıntı", "tagline": "Andıçla, paylaş",
        "c1": "#15803d", "c2": "#86efac",
        "glyph": '''<path d="M96 112c0-18 12-30 30-34v18c-8 3-12 8-12 16h16v42H96zM140 112c0-18 12-30 30-34v18c-8 3-12 8-12 16h16v42h-34z" fill="#fff"/>''',
    },
    {
        "slug": "deklansor", "name": "Deklanşör", "tagline": "Deklanşöre bas, kalsın",
        "c1": "#b91c1c", "c2": "#fca5a5",
        "glyph": '''<circle cx="128" cy="128" r="58" fill="none" stroke="#fff" stroke-width="12"/>
<path d="M128 70L160 128H96zM186 128L128 160V96zM128 186L96 128h64zM70 128l58-32v64z" fill="#fff" opacity=".55"/>
<circle cx="128" cy="128" r="17" fill="#fff"/>''',
    },
]


def svg_for(it: dict) -> str:
    tile = TILE.format(c1=it["c1"], c2=it["c2"])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">\n'
            f'{tile}\n{it["glyph"]}\n</svg>\n')


def main() -> int:
    from PyQt6.QtCore import QByteArray, QRectF, Qt
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer
    from PyQt6.QtWidgets import QApplication
    from PIL import Image

    app = QApplication(sys.argv[:1])
    OUT.mkdir(parents=True, exist_ok=True)
    for it in IDENTITIES:
        d = OUT / it["slug"]
        d.mkdir(parents=True, exist_ok=True)
        svg = svg_for(it)
        (d / "logo.svg").write_text(svg, encoding="utf-8")
        (d / "brand.json").write_text(json.dumps({
            "name": it["name"], "tagline": it["tagline"],
            "colors": [it["c1"], it["c2"]], "slug": it["slug"],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        renderer = QSvgRenderer(QByteArray(svg.encode()))
        pngs = {}
        for sz in SIZES:
            img = QImage(sz, sz, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(p, QRectF(0, 0, sz, sz))
            p.end()
            path = d / f"icon-{sz}.png"
            img.save(str(path))
            pngs[sz] = path
        # .ico: çoklu boyut (16,24,32,48,64,128,256)
        base = Image.open(pngs[256]).convert("RGBA")
        base.save(d / f"{it['slug']}.ico",
                  sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
        print(f"{it['name']:<12} {it['slug']:<10} {it['tagline']}")

    # temas sayfası (önizleme)
    html = ['''<!doctype html><html lang="tr"><head><meta charset="utf-8">
<title>Ekran Alıntısı — 10 kimlik</title>
<style>
body{margin:0;background:#202020;color:#eaeaea;font-family:"Segoe UI",system-ui,sans-serif;padding:28px}
h1{font-size:22px;font-weight:600;margin:0 0 4px}p.sub{color:#9a9a9a;margin:0 0 22px;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px}
.card{background:#2b2b2b;border:1px solid #3a3a3a;border-radius:12px;padding:18px;display:flex;gap:16px;align-items:center}
.card img{width:72px;height:72px;border-radius:14px}
.card .small{display:flex;gap:6px;margin-top:10px;align-items:center}
.card .small img{width:16px;height:16px;border-radius:4px}
.nm{font-size:19px;font-weight:600}.tg{font-size:12px;color:#9a9a9a;margin-top:2px}
.sw{display:flex;gap:5px;margin-top:8px}.sw i{width:14px;height:14px;border-radius:4px;display:inline-block}
</style></head><body><h1>Ekran Alıntısı — 10 aday kimlik</h1>
<p class="sub">Her kartta: ad, slogan, 256 px logo, 16/32 px küçük boylar ve renk çifti. Dosyalar assets/identities/&lt;slug&gt;/ altında (logo.svg, PNG boyutları, çoklu .ico).</p><div class="grid">''']
    for it in IDENTITIES:
        s = it["slug"]
        html.append(f'''<div class="card"><img src="{s}/icon-128.png" alt="{it['name']}">
<div><div class="nm">{it['name']}</div><div class="tg">{it['tagline']}</div>
<div class="sw"><i style="background:{it['c1']}"></i><i style="background:{it['c2']}"></i></div>
<div class="small"><img src="{s}/icon-16.png" alt=""><img src="{s}/icon-32.png" alt="">
<span class="tg">16 · 32 · .ico</span></div></div></div>''')
    html.append("</div></body></html>")
    (OUT / "index.html").write_text("\n".join(html), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
