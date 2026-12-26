# .deb paketi nasıl üretildi

`ekran-alintisi-py_1.0.0_amd64.deb` (340 MB indirme · ≈ 1,65 GB kurulu), uygulamayı gömülü bir çalışma zamanıyla paketler:

```
/opt/ekran-alintisi-python/
  python/          gömülü CPython 3.12.15 (uv python-build-standalone kopyası, 111 MB)
  site-packages/   PyQt6 6.12, numpy 2.5, Pillow 13, torch 2.16-cpu, easyocr 1.7, opencv, scipy… (1,6 GB)
  app/             app/ helpers/ tests/ extension/ assets/ + ekran-alintisi-launch başlatıcı
/usr/bin/ekran-alintisi      → /opt/ekran-alintisi-python/app/ekran-alintisi-launch
/usr/bin/ekran-alintisi-py   → aynı başlatıcı (ad çakışması olmasın diye)
/usr/share/applications/ekran-alintisi.desktop
/usr/share/icons/hicolor/256x256/apps/ekran-alintisi.png
```

- Bağımlılıklar: `libc6 (>= 2.35)`, `ffmpeg`, `pipewire-bin`, `xdg-desktop-portal(-gnome)`, `python3-gi`,
  `gir1.2-glib-2.0`, `libgl1`, `libegl1`, `libxkbcommon-x11-0`, `libx11-6`, `libxcb-*` (Qt xcb), `libxcb-cursor0`.
- Gömülü yorumlayıcı sistem Python'una dokunmaz; `PYTHONPATH` başlatıcıda ayarlanır, venv/pip gerekmez.
- Derleme: `dpkg-deb --root-owner-group -Zxz -z 3 --build <kök> ekran-alintisi-py_1.0.0_amd64.deb`
- Doğrulama: `dpkg-deb -x` ile başka bir dizine açılıp `ekran-alintisi selftest` → 38/38.
