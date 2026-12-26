# Ekran Alıntısı (Snipping Tool for Linux)

Windows 11 **Ekran Alıntısı ve Taslak**'ın GNOME/Wayland karşılığı — Türkçe arayüz, Fluent görünüm, PyQt6. **İlk sürüm (Python).**

[![Sayfa](https://img.shields.io/badge/sayfa-huseyin--karaoglu.github.io%2Fekran--alintisi-60cdff)](https://huseyin-karaoglu.github.io/ekran-alintisi/)
[![.deb](https://img.shields.io/badge/.deb-340%20MB-ffd43b)](https://github.com/huseyin-karaoglu/ekran-alintisi/releases/latest)
[![selftest](https://img.shields.io/badge/selftest-38%2F38-3ddc97)](tests/selftest.py)
[![lisans](https://img.shields.io/badge/lisans-MIT-blue)](LICENSE)

![Ana pencere](docs/img/python-ana-pencere.png)

## Yakalama
- **Yeni** düğmesi bir açılır menüdür (ana pencere, düzenleyici ve tepsi birebir aynı menü): Dikdörtgen alıntı · Serbest biçimli alıntı · Pencere alıntısı · Tam ekran alıntısı, Ekran kaydı (Dikdörtgen bölge / Pencere / Tam ekran), Renk seçici, Gecikme
- **Sessiz yakalama** (varsayılan): GNOME portalının deklanşör sesi ve beyaz parlaması yok — yakalama `org.gnome.Shell.Screencast` ile kısa kayıttan kare çıkarılarak yapılır (Ayarlar → Yakalama ile kapatılabilir, o zaman portal kullanılır)
- **Saydam canlı katman**: seçim sırasında ekran karartılmaz; katman tamamen saydamdır (masaüstü canlı görünür, yalnız seçim çerçevesi, artı çizgisi ve büyüteç çizilir). Seçim bitince katman gizlenir ve ekran **taze** yakalanır
- **İki seçim yolu**: basılı tutup sürükle **veya** 1. tıkla başlangıcı sabitle, 2. tıkla bitir (sağ tık seçimi bırakır)
- **Tam ekran** modunda tıklama gerekmez, gecikme bitince hemen yakalanır
- **Gecikme** (0/1/3/5/10 sn): ekranı kaplamayan, saydam, girdi geçirgen sayaç hapı; tepsi simgesinde rozet + bildirim; sayaç kalktıktan 260 ms sonra yakalanır (görüntüye karışmaz)
- **Mükemmel ekran görüntüsü**: seçimi ekrandaki içeriğe oturtur (içerik kutusu)
- **Pencere yakalama**: XWayland uygulamaları (Chrome, Electron, VS Code…) X11 geometrisiyle birebir; tüm uygulamalar için GNOME eklentisi `ea-windowlist@ekranalintisi.dev` (kurulunca oturum açılışında etkinleşir) → `com.ekranalintisi.Windows.List`. Fare tekeri veya Tab ile aday pencereler arasında geçilir
- **Hızlı işaretleme** (`quick_mark`), **renk seçici** (`Super+Shift+C`)
- **Renk seçici — canlı kod göstergesi** (varsayılan, `color_mode=live`): ekranı kaplamayan **tamamen saydam** bir katman açılır (geri sayım hapı gibi); imlecin yanında dolaşan küçük hap, imlecin altındaki rengi **anlık** gösterir: renk örneği + `#RRGGBB` + `r, g, b` (`C` biçimi değiştirir: HEX/RGB/HSL, `Ok` tuşları 1 px kaydırır, `Tıkla` kopyalar, `Esc` iptal, 3 dk otomatik kapanma). Renk kaynağı **tek bir sessiz karedir** (~1 sn): açılışta bir kez alınır, kodlar bu kareden anında örneklenir; masaüstü saydam katmandan canlı görünür, ekran donmaz, **devam eden CPU yükü yoktur** (ölçüm: seçici açıkken gnome-shell CPU ≈ taban ~%5; eski sürekli akış tasarımında %15–19 idi çünkü mutter sahneyi her değiştirmede yakalıyordu ve fps ayarı bunu düşürmüyordu). Katman "hazır" olana kadar hiçbir şey çizmez (alınan kareye kendi nişangâhı yazılmasın).
- **Renk seçici — diğer kipleri** (Ayarlar → Renk seçici): **Canlı akış** (`color_mode=stream`, hareketli içerik/video için: GNOME Screencast özel pipeline'ı ham kareleri FIFO'ya akıtır — `helpers/live_frames.py`; sürekli yakalama olduğu için shell CPU'sunu ~+%8 artırır, fps düşürmez), **GNOME saydam seçici** (`color_mode=gnome`, `org.gnome.Shell.Screenshot.PickColor`: imleç renk örnekleyiciye döner, renk ancak tıklayınca döner) ve **Mercek** (`color_mode=loupe`: sessiz tek kare + büyüteç, yedek yol)

## Ekran kaydı
- Varsayılan biçim **MP4 (H.264 + AAC)**; Ayarlar → Video biçimi ile `mp4 · webm · mkv · mov · avi` seçilebilir
- Ekran kaydı kayıttan **önce** tür seçtirir: Dikdörtgen bölge · Pencere · Tam ekran (menü: Yeni → Ekran kaydı, tepsi → Ekran kaydı)
- **Kayıt denetim çubuğu** (kayıt boyunca ekranda kalır, videoya girmez): saydam, çerçevesiz, her zaman üstte bir hap — durum noktası, `Kaydediliyor 0:12`, kaydedilen boyut ve **Duraklat / Devam et · Durdur · Sonlandır** düğmeleri. Çubuk kaydedilen alanın **dışına** yerleşir (alt/üst/sağ/sol); tam ekran kaydında alttan ince bir şerit ayrılır (ör. 1920×1080 → 1920×1016), böylece çubuk kayda girmez. Konumu istemcinin belirleyebilmesi için çubuk ayrı bir XWayland (xcb) sürecinde çalışır (`app/recbar_ui.py`); xcb yoksa aynı pencere süreç içinde gösterilir. Çubuk fareyle sürüklenebilir; Esc = sonlandır, Boşluk = duraklat/devam
- Kayıt sürerken denetimler **üç yerde** birden: ekran çubuğu, **ana penceredeki kırmızı kayıt şeridi** (durum + süre + aynı üç düğme) ve **tepsi menüsü**; ayrıca `ekran-alintisi rec pause|resume|stop|cancel`. Geri sayım 3-2-1 hem çubukta hem ana pencerede görünür
- Kayıt bölgesi GNOME'a `ScreencastArea` ile verilir (tam ekranı kaydedip kırpma yok); kırpma gerekmediğinde birleştirme kopyalayarak yapılır — kayıt bitince dosya saniyeler içinde hazır
- Tepsi: **tek simge** — kayıtta kırmızı nokta, duraklatıldığında amber duraklat; menünün **en üstünde** kayıt denetimleri: durum + süre, **Beklet (duraklat) / Devam et**, **Durdur ve kaydet**, **Sonlandır (kaydı sil)**
- **Video sesi (kayıt)**: Ayarlar → **Video sesi**: Sessiz · Mikrofon · Sistem sesi (hoparlör çıkışı) · Mikrofon + Sistem sesi (varsayılan: **Sistem sesi**). Mikrofon `pulse default`, sistem sesi `pulse @DEFAULT_MONITOR@` kaynağından ayrı WAV olarak alınır; birleştirmede ikisi `amix` ile karıştırılıp segment süresine eşitlenir (sessizlik `apad` ile doldurulur) ve MP4'e AAC olarak yazılır. Ses kaynağı yoksa/başarısızsa kayıt sessiz devam eder (bildirim).
- **Video izleme sesi**: sonuç penceresinde (ve GIF ön izlemesini açan oynatıcıda) **hoparlör düğmesi (sessiz/aç, kısayol M) + ses düzeyi kaydırıcısı + yüzde** vardır; düzey ve sessiz durumu `video_volume`/`video_muted` ayarlarında saklanır. Oynatıcı sesi QtMultimedia (ffmpeg arka ucu) ile çalar; kare akışıyla birlikte oynat/duraklat/konum değiştir senkron çalışır. Ses izi olmayan eski kayıtlarda denetimler kilitlenir, ipucu "Bu videoda ses izi yok — Ayarlar → Video sesi" der; durum satırı `MP4 · h264 + aac` / `· sessiz` gösterir.
- **Pencere seçimi (Pencere alıntısı / Pencere seç ve kaydet)**: imlecin altındaki pencere **gerçek pencere listesinden** (GNOME Shell köprüsü `ea-windowlist@ekranalintisi.dev` → XWayland) gelir; liste varsa görüntüden kenar kestirimi hiç kullanılmaz, böylece uygulama içi paneller/araç çubukları pencere sanılmaz. Kabuk/masaüstü yüzeyleri (gnome-shell, dock, 160×110 px altı yardımcılar) listeye girmez. Pencere listesi yoksa (saf Wayland, eklenti kapalı) kestirim yalnız **en dıştaki tutarlı dikdörtgeni** (uygulamanın tamamı) aday yapar; bir başkasının içinde kalan paneller ve ekran kenarına yapışık sanal kutular elenir.
- **Menüden uygulama seçme**: "Yeni" menüsünde **Uygulamadan alıntı**, "Ekran kaydı" menüsünde **Uygulama seç ve kaydet** alt menüleri açık uygulama pencerelerini listeler (başlık — sınıf); seçince o pencerenin tamamı alıntılanır (`snip_region`) ya da kaydedilir (`run_app_video`, ekran sınırına kırpılır). Tepsi menüsünde de aynı iki alt menü vardır; liste menü açılırken tazelenir.
- **Seçim işareti**: gecikme ve profil listelerinde yalnız **seçili** öğenin solunda vurgu renkli tek bir ✓ ikonu olur, yazısı kalınlaşır (checkable kutu yok → çift tik olmaz). Seçim değişince işaret menü yeniden kurulmadan **yerinde** taşınır
- **Tepsi menüsü tek kez kurulur, bir daha değiştirilmez**: kayıt denetimleri, tikler ve etiketler aynı menü öğeleri üzerinde yerinde güncellenir. Böylece DBusMenu öğe kimlikleri sabit kalır; GNOME'un açık/önbellekteki menüsünden gelen tıklamalar boşa gitmez ("Çıkış" ve "Tam ekranı kaydet" dahil her öğe her zaman çalışır)
- Sonuç penceresi: ffmpeg tabanlı oynatıcı (mp4/webm/mkv/mov/avi hepsi; kare akışı, otomatik oynatma, Boşluk ile duraklat, ok tuşları ±2 sn), **GIF oluştur**, **Farklı kaydet** (MP4/WebM/MKV/MOV/AVI/GIF), harici düzenleyici, klasörde göster, paylaş

## Düzenleyici
Kalem, fosforlu, şekil, emoji, redaksiyon, kırpma, döndürme, metin; OCR (EasyOCR, yerel) ile metin kopyalama / e-posta–telefon redaksiyonu / tablo (TSV); panoya kopyala, kaydet, paylaş (e-posta, Telegram), yazdır, harici düzenleyici.
**Görselden ara**: Google Lens · Yandex Görseller · Bing Görseller · DuckDuckGo (Google/Yandex görüntüyü yükleyip sonuç sayfasını açar; Bing/DuckDuckGo panoya kopyalayıp arama sayfasını açar)

## Kaydetme
- Türler: **PNG, JPEG, BMP, HTML** (gömülü PNG + URL satırı), GIF (video)
- **Farklı kaydet…**: seçilen tür dosya adının **uzantısını** değiştirir (`örnek.png` → `örnek.jpg`); uzantısız adı türün uzantısıyla tamamlar; son seçilen tür hatırlanır (`save_filter`)
- Otomatik ad: **`YYYY-MM-DD HH-MM-SS.ext`** (varsayılan, yalnız tarih-saat); Ayarlar → **Dosya adı öneki** doldurulursa başına eklenir (ör. `Ekran alıntısı 2026-12-23 20-37-44.png`); çakışmada ` (2)`

## Pencere ve arayüz standartları
- Tüm pencereler (ana, düzenleyici, video) çerçevesizdir; **kenar ve köşelerden fare ile en-boy boyutlandırılır** (6 px şeffaf tutamaçlar, çift yönlü imleç). Boyutlandırma `QWindow.startSystemResize` ile pencere yöneticisine devredilir: **hangi köşe/kenardan çekilirse o köşe fareyi izler, karşı köşe sabit kalır** (Wayland'da istemci konum belirleyemediği için elle `setGeometry` sol tarafı kaydırıyordu); sistem boyutlandırması desteklenmeyen platformlarda (offscreen test) elle geometri yedeği kullanılır
- Düzenleyici araç çubuğu: araçlar ikon-only (ipuçlarıyla), metinli düğmeler (`Görsel ara`, `Kopyala`, `Farklı kaydet`, `Kaydet`) tam sığar, kısaltma/`…` yok; "Diğer seçenekler" taşma düğmesi kaldırıldı — aynı menü başlık çubuğundaki uygulama simgesi ve sağ tık menüsünde
- **Son ekran alıntıları** dar pencerede satırlara sarar, üst üste binmez; pencere kısalınca dikey kaydırma çıkar; durum çubuğu yazısı genişliğe göre kısalır (kesilmez)

## Ayarlar
- **Görünüm**: Koyu / Açık / Otomatik (sistem `color-scheme`'ini izler). Tema değişince açık düzenleyici, video ve ana pencere ikonları yeniden renklendirilir
- **Profiller** (`Varsayılan` = fabrika ayarları + kullanıcı profilleri `İş`, `Gece`…):
  - Ana pencere araç çubuğu (dar pencerede satırlara sarar), Ayarlar penceresindeki profil çubuğu (Kaydet / Yeni… / Sil), tepsi menüsü → **Profil**
  - Profil seçilince tüm ayarlar o profilden gelir; etkin profilde yapılan değişiklikler profile işlenir
  - CLI: `ekran-alintisi profile` (liste), `ekran-alintisi profile "İş"` (etkinleştir), `ekran-alintisi --profile "İş" snip full`
  - Tepsi: **Son işlemi tekrarla** son profille aynı işlemi yineler
- Otomatik kaydetme, klasörler, kopyalama, video fps/biçim/mikrofon, OCR dili, tepsi, GNOME kısayolu kurulumu
- **Kısayollar (yazılı ve düzenlenebilir)**: düzenleyicinin uygulama menüsünde ve **Klavye kısayolları** alt menüsü — her eylem adının sağında güncel tuş birleşimi yazılıdır (ör. `Kaydet  Ctrl+S`; kapatılan kısayol `(kapalı)` görünür). Öğeye tıklamak veya Ayarlar → **Kısayolları düzenle…** penceresini açar: 4 grupta 31 eylem (Düzenleyici 14 · Video oynatıcı 7 · Seçim katmanı 7 · Sistem (GNOME) 3), her satırda tuş yakalayıcı (`QKeySequenceEdit`), satır başına ↺ varsayılan, çakışan kısayol kayda izin vermez (uyarı listesi). Değişiklikler `settings["keys"]` altında saklanır, açık düzenleyici/oynatıcı/seçim katmanı QShortcut'ları ve düğme ipuçları anında tazelenir; Esc (seçim katmanı/renk seçici) her zaman çalışır. **Sistem (GNOME) grubu** (`sys_snip`, `sys_video`, `sys_color`; Qt'de Super = `Meta`) GNOME genel kısayollarını uygulama içinden değiştirir: kaydedince `hotkeys.py` tuş dizisini `<Super><Shift>s` biçimine çevirip `gsettings`'e yazar (mevcut bağlamaları günceller), kapatılan kısayolu GNOME'dan kaldırır; Ayarlar penceresindeki metin güncel tuşlarla canlı yenilenir
- **Ayarlar düğmesi**: ana pencerenin durum çubuğunda **dişli simgesi + "Ayarlar" yazısı** birlikte (`ToolButtonTextBesideIcon`); uygulama/tepsi menülerindeki "Ayarlar" öğeleri de aynı dişli simgesini kullanır (eski güneş/ışın görünümlü simge kaldırıldı)
- Ana pencere en küçük 420×300'e kadar küçültülebilir (araç çubuğu sarar, hero görseli gizlenir)

## Komut satırı
```
ekran-alintisi [home]          ana pencere
ekran-alintisi snip [mod]      rect|freeform|window|full|video (çalışan örneğe IPC)
ekran-alintisi video | color
ekran-alintisi rec pause|resume|stop|cancel   süren kaydı duraklat / devam et / durdur / sonlandır
  ekran-alintisi state           durumu günlüğe yaz (otomasyon/denetim)
  ekran-alintisi cancel          süren seçimi / geri sayımı / kaydı iptal et
ekran-alintisi open <dosya>    görüntü veya videoyu düzenleyicide / oynatıcıda aç
ekran-alintisi shot <dosya>    portal ile etkileşimsiz tam ekran görüntüsü
ekran-alintisi profile [ad]    profiller
ekran-alintisi --profile <ad> snip|video|color|home
ekran-alintisi hotkeys [install|uninstall|status]
ekran-alintisi selftest        38 uçtan uca test (offscreen)
```
Çıkış kodları: 0 başarı, 1 hata, 2 kullanım hatası. Tek örnek IPC (`ekran-alintisi-<uid>`); ikinci çağrı çalışan örneğe iletilir.

## Kurulum

### .deb ile (önerilen; ek indirme gerekmez)

```bash
curl -LO https://github.com/huseyin-karaoglu/ekran-alintisi/releases/latest/download/ekran-alintisi-py_1.0.0_amd64.deb
sudo apt install ./ekran-alintisi-py_1.0.0_amd64.deb     # 340 MB indirme · ≈ 1,65 GB disk
ekran-alintisi home
ekran-alintisi hotkeys install
```

Paket gömülü CPython 3.12 + PyQt6 + torch/EasyOCR içerir (`/opt/ekran-alintisi-python`); sistem Python'una dokunmaz.
Kaldırma: `sudo apt remove ekran-alintisi-py`.

### Kaynaktan

`./install.sh` — `.venv` sanal ortamı + `requirements.txt` bağımlılıkları (gerekiyorsa), uygulama simgesi, `~/.local/bin` bağlantısı, `.desktop` dosyası, GNOME pencere listesi eklentisi (`ea-windowlist@ekranalintisi.dev`); `./install.sh --hotkeys` GNOME kısayollarını da kurar. Elle kurulum: `python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt`.

## Kimlik adayları
`assets/identities/` — uygulama için **10 aday ad + logo + ico**: Kesit, Kare, Anlık, Çerçeve, Yakala, İz, Pencere, Makas, Alıntı, Deklanşör. Her klasörde `logo.svg`, `icon-16…256.png`, çoklu boyutlu `<slug>.ico` (16–256) ve `brand.json` (ad, slogan, renkler) var; `index.html` önizleme sayfası. Yeniden üretmek için: `.venv/bin/python tools/build_identities.py`
Gereksinimler: Python 3.12 ve `requirements.txt` (PyQt6, numpy, python-xlib; OCR için Pillow + EasyOCR + torch-cpu), sistem `ffmpeg`, `gdbus`, `xdg-desktop-portal` (Screenshot + ScreenCast) ve `org.gnome.Shell.Screencast` servisi (GNOME 46+, Ubuntu 24.04+). Kayıt çubuğunun XWayland'de açılması için `libxcb-cursor0` (yoksa kayıt çubuğu süreç içinde açılır, konumu sistem belirler).

## Dosyalar
- Ayar: `~/.config/ekran-alintisi/config.json` (bozuk/eksik JSON varsayılanlarla onarılır)
- Günlükler: `~/.cache/ekran-alintisi/{app,error}.log`
- Çıktılar: `~/Pictures/Screenshots` ve `~/Videos/Ekran Kayıtları` (ayarlardan değiştirilebilir)

## Lisans
MIT — bkz. `LICENSE`.
