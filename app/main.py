"""Uygulama denetleyicisi: tek örnek (IPC), tepsi simgesi, yakalama akışları, CLI."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QRect, QTimer, Qt, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QImage, QKeySequence, QShortcut
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (QApplication, QLabel, QMenu, QMessageBox, QSystemTrayIcon, QWidget)

from . import actions, fileio, gnomepick, gnomewindows, hotkeys, icons, livepick, ocr, recorder, theme
from .annotate import Doc
from .capture import (CaptureError, CaptureOverlay, ColorPickerOverlay, CountdownOverlay,
                      grab_screen, log_event, qimage_to_rgb)
from .detect import content_bbox
from .config import (APP_NAME, APP_ID, DEFAULT_PROFILE, DELAY_VALUES, HELPERS, IPC_NAME, MODE_LABELS,
                     MODE_ORDER, SYSTEM_PYTHON, VERSION, Settings, timestamp_name, unique_path)
from .editor import EditorWindow
from .home import HomeWindow
from .recorderbar import RecorderBar
from .settings_dialog import SettingsDialog
from .videoeditor import VideoWindow


class Toast(QLabel):
    def __init__(self, text: str):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setText(text)
        self.setStyleSheet(f"QLabel {{ background-color: {theme.SURFACE}; color: {theme.TEXT}; "
                           f"border: 1px solid {theme.BORDER_STRONG}; border-radius: 10px; "
                           f"padding: 10px 18px; font-size: 14px; }}")
        self.adjustSize()
        scr = QGuiApplication.primaryScreen().geometry()
        self.move(scr.width() // 2 - self.width() // 2, 48)
        self.show()
        QTimer.singleShot(2600, self.close)


class Controller(QObject):
    def __init__(self, app: QApplication, settings: Settings):
        super().__init__()
        self.app = app
        self.settings = settings
        self.home: HomeWindow | None = None
        self.editors: set[EditorWindow] = set()
        self.video_windows: set[VideoWindow] = set()
        self.overlay: QWidget | None = None
        self.countdown: CountdownOverlay | None = None
        self.rec_bar: RecorderBar | None = None
        self.picker: ColorPickerOverlay | None = None
        self._gpick = None
        self._liveproc = None
        self._livebuf = None
        self._liveov = None
        self._live_state = None
        self.busy = False
        self._video_finished = False
        self._ocr_warmed = False
        self.tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._rec_action = None
        self._rec_toggle_action = None
        self._rec_state = "idle"
        self._rec_prev_state = "idle"
        self._rec_seconds = 0.0
        from . import capture as _capture
        _capture.SILENT_CAPTURE = bool(settings.get("silent_capture", True) is not False)
        self.server: QLocalServer | None = None
        self._bg_threads: list = []
        self.app.setWindowIcon(icons.app_icon())
        self.app.setDesktopFileName(APP_ID)
        self._setup_tray()

    # ------------------------------------------------------------------ tepsi
    def _setup_tray(self):
        """Tek tepsi simgesi: menü her zaman yeniden kurulur, simge asla çoğalmaz."""
        if not self.settings.get("tray") or not QSystemTrayIcon.isSystemTrayAvailable():
            if self.tray is not None:
                self.tray.hide()
                self.tray.deleteLater()
                self.tray = None
            self._tray_menu = None          # yeni simgeyle menü de yeniden kurulur
            self._profile_actions = []
            self._profile_marks = {}
            self._profile_names_shown = None
            self.app.setQuitOnLastWindowClosed(True)
            return
        self.app.setQuitOnLastWindowClosed(False)
        if self.tray is None:
            tray = QSystemTrayIcon(icons.app_icon(), self)
            tray.setToolTip(APP_NAME)
            tray.activated.connect(self._tray_activated)
            self.tray = tray
            self._tray_menu = None
        self._rebuild_tray_menu()
        self.tray.show()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_home(True)

    def _ensure_tray_menu(self) -> None:
        """Tepsi menüsünü BİR KEZ kurar; menü nesnesi bir daha değiştirilmez.

        Neden? QSystemTrayIcon menüyü DBusMenu olarak yayınlar ve her QAction'a bir öğe
        kimliği verir. Menüyü yenisine çevirmek (setContextMenu) kimlikleri değiştirir;
        GNOME'un o an açık/önbellekteki menüsü eski kimliklerle tıklama gönderince komut
        boşa gider ("Çıkış yapmıyor", "Tam ekranı kaydet çalışmıyor"). Artık tüm
        değişiklikler (kayıt denetimleri, gecikme/profil tikleri, etiketler) AYNI QAction
        nesneleri üzerinde yerinde yapılır; kimlikler sabit kalır."""
        if self.tray is None:
            return
        if self._tray_menu is not None:
            return
        m = QMenu()
        # --- kayıt denetimleri (kayıt sürerken görünür; boşta gizli) ---
        self._rec_sep0 = m.addSeparator()
        self._rec_action = m.addAction(icons.icon("record"), "Kayıt")
        self._rec_action.setEnabled(False)
        self._rec_toggle_action = m.addAction(icons.icon("pause"), "Beklet (duraklat)",
                                             lambda: self.rec_bar and self.rec_bar.tray_toggle_pause())
        self._rec_stop_action = m.addAction(icons.icon("stop", "#e81123"), "Durdur ve kaydet",
                                           lambda: self.rec_bar and self.rec_bar.tray_stop())
        self._rec_cancel_action = m.addAction(icons.icon("close", "#e81123"), "Sonlandır (kaydı sil)",
                                             lambda: self.rec_bar and self.rec_bar.tray_cancel())
        self._rec_sep1 = m.addSeparator()
        # --- yakalama türleri (hepsi ayrı ayrı, alt menüye gizlenmeden) ---
        m.addAction(icons.icon("rect"), "Dikdörtgen alıntı", lambda: self.run_snip(mode="rect"))
        m.addAction(icons.icon("freeform"), "Serbest biçimli alıntı", lambda: self.run_snip(mode="freeform"))
        m.addAction(icons.icon("window"), "Pencere alıntısı", lambda: self.run_snip(mode="window"))
        m.addAction(icons.icon("full"), "Tam ekran alıntısı", lambda: self.run_snip(mode="full"))
        m.addMenu(actions.build_app_menu(self, "snip", m))      # açık uygulamalardan seç → alıntı
        m.addSeparator()
        # --- ekran kaydı türleri ---
        m.addAction(icons.icon("video"), "Dikdörtgen bölge seç ve kaydet", lambda: self.run_video(mode="rect"))
        m.addAction(icons.icon("video"), "Pencere seç ve kaydet", lambda: self.run_video(mode="window"))
        m.addAction(icons.icon("video"), "Tam ekranı kaydet", lambda: self.run_video(mode="full"))
        m.addMenu(actions.build_app_menu(self, "video", m))     # açık uygulamalardan seç → kayıt
        m.addSeparator()
        m.addAction(icons.icon("eyedropper"), "Renk seçici", lambda: self.run_color())
        m.addSeparator()
        # --- gecikme (seçili olan tek ✓ + kalın) ---
        self._delay_marks = actions.populate_delay_actions(m, self, self.settings, label_fmt="Gecikme: {}")
        m.addSeparator()
        # --- profiller: bu ayırıcının ÖNÜNE eklenir (liste değişince yalnız bunlar tazelenir) ---
        self._profile_end_sep = m.addSeparator()
        self._profile_actions: list = []
        self._profile_marks = {}
        self._profile_names_shown = None
        self._repeat_action = m.addAction(
            icons.icon("repeat"), "Son işlemi tekrarla",
            lambda: self.run_snip(mode=self.settings.get("mode", "rect"),
                                  delay=int(self.settings.get("delay", 0)),
                                  perfect=bool(self.settings.get("perfect")),
                                  quick=bool(self.settings.get("quick_mark", False))))
        m.addAction(icons.icon("new"), "Ekran Alıntısı Aracı'nı aç", lambda: self.show_home(True))
        m.addAction(icons.icon("settings"), "Ayarlar", lambda: self.open_settings(None))
        m.addSeparator()
        m.addAction(icons.icon("close"), "Çıkış", lambda: self.quit_app())
        self._tray_menu = m
        self._fill_profile_actions()
        self._refresh_tray_marks()
        self._sync_tray_rec()
        self.tray.setContextMenu(m)

    def _fill_profile_actions(self) -> None:
        """Profil öğelerini sabit menüde tazeler (öncekiler çıkarılır, yenileri ayırıcının önüne eklenir)."""
        m = getattr(self, "_tray_menu", None)
        if m is None:
            return
        for a in getattr(self, "_profile_actions", []):
            try:
                m.removeAction(a)
            except RuntimeError:
                pass
        self._profile_actions = []
        self._profile_marks = {}
        cur = self.settings.get("profile", "")
        for name in self.settings.profile_names():
            act = m.addAction(f"Profil: {name}")
            actions._mark_selected(act, name == cur, "profile")
            act.triggered.connect(lambda _=False, n=name: self.select_profile(n))
            m.insertAction(self._profile_end_sep, act)
            self._profile_actions.append(act)
            self._profile_marks[name] = act
        self._profile_names_shown = list(self.settings.profile_names())

    def _rebuild_tray_menu(self):
        """Tepsi menüsünü kurar/tazeler — menü nesnesi ve öğe kimlikleri KORUNUR."""
        if self.tray is None:
            return
        self._ensure_tray_menu()
        if self._tray_menu is None:
            return
        if list(self.settings.profile_names()) != getattr(self, "_profile_names_shown", None):
            self._fill_profile_actions()
        self._refresh_tray_marks()
        self._sync_tray_rec()

    def _sync_tray_rec(self) -> None:
        """Kayıt denetimlerini menüde yerinde gösterir/gizler (menü yeniden kurulmaz)."""
        if getattr(self, "_tray_menu", None) is None:
            if self.tray is None:
                return
            self._ensure_tray_menu()
            if self._tray_menu is None:
                return
        active = (self.rec_bar is not None
                  and self._rec_state in ("countdown", "recording", "paused", "stopping"))
        for a in (self._rec_sep0, self._rec_action, self._rec_toggle_action, self._rec_stop_action,
                  self._rec_cancel_action, self._rec_sep1):
            a.setVisible(active)
        if not active:
            return
        st = self._rec_state
        label = {"countdown": "Başlıyor…", "recording": "Kaydediliyor", "paused": "Duraklatıldı",
                 "stopping": "Dosya hazırlanıyor…"}.get(st, "Kayıt")
        self._rec_action.setText(f"{label}  {self._fmt_sec(self._rec_seconds)}")
        self._rec_action.setIcon(icons.recording_icon(
            {"paused": "paused", "countdown": "starting", "stopping": "starting"}.get(st, "recording")))
        show_ctl = st in ("recording", "paused")
        self._rec_toggle_action.setVisible(show_ctl)
        self._rec_stop_action.setVisible(show_ctl)
        self._rec_cancel_action.setVisible(st in ("countdown", "recording", "paused"))
        self._rec_toggle_action.setText("Devam et" if st == "paused" else "Beklet (duraklat)")
        self._rec_toggle_action.setIcon(icons.icon("play" if st == "paused" else "pause"))

    def _refresh_tray_marks(self):
        """Seçili gecikme/profil tikini menüyü yeniden kurmadan YERİNDE günceller.

        Menüyü yeniden kurmak (setContextMenu) tepsi DBusMenu'sini baştan yayınlatır; seçim
        birkaç yüz ms gecikmeli görünür ve eski menüde iki tik birden kalabiliyordu. Yerinde
        güncelleme tek tik + kalın yazıyı anında değiştirir."""
        from .actions import _mark_selected
        if getattr(self, "_tray_menu", None) is None:
            self._rebuild_tray_menu()
            return
        if not getattr(self, "_delay_marks", None) and not getattr(self, "_profile_marks", None):
            return
        cur_d = int(self.settings.get("delay", 0) or 0)
        for d, act in list(getattr(self, "_delay_marks", {}).items()):
            try:
                _mark_selected(act, d == cur_d, "timer")
            except RuntimeError:
                pass
        cur_p = self.settings.get("profile", "")
        for name, act in list(getattr(self, "_profile_marks", {}).items()):
            try:
                _mark_selected(act, name == cur_p, "profile")
            except RuntimeError:
                pass

    def _snip_name(self, ext: str) -> str:
        """Varsayılan dosya adı: tarih-saat (ayardaki önek varsa başına eklenir)."""
        prefix = str(self.settings.get("name_prefix", "") or "").strip()
        return timestamp_name(prefix, ext)

    @staticmethod
    def _fmt_sec(sec: float) -> str:
        sec = max(0, int(sec))
        return f"{sec // 60}:{sec % 60:02d}"

    def _on_recbar_state(self, state: str, seconds: float):
        """RecorderBar → tepsi simgesi/rozeti ve menü metni."""
        self._rec_state = state
        self._rec_seconds = seconds
        if self.tray is not None:
            if state in ("recording", "paused", "countdown", "stopping"):
                icon_state = {"paused": "paused", "countdown": "starting", "stopping": "starting"}.get(state, "recording")
                self.tray.setIcon(icons.recording_icon(icon_state))
                label = {"recording": "Kaydediliyor", "paused": "Duraklatıldı", "countdown": "Başlıyor…",
                         "stopping": "Dosya hazırlanıyor…"}.get(state, "Kayıt")
                self.tray.setToolTip(f"{APP_NAME} — {label} {self._fmt_sec(seconds)}")
            else:
                self.tray.setIcon(icons.app_icon())
                self.tray.setToolTip(APP_NAME)
        if self.home is not None:
            self.home.set_recording(state, seconds)
        self._rec_prev_state = state
        # Menü yeniden kurulmaz; kayıt denetimleri aynı QAction'lar üzerinde yerinde güncellenir
        self._sync_tray_rec()

    def set_delay(self, seconds: int):
        """Gecikme ayarını değiştirir (menüler/ana pencere/tepsi aynı değeri gösterir)."""
        self.settings.update(delay=int(seconds))
        self.settings.save()
        if self.home:
            self.home._load_settings()
        self._refresh_tray_marks()

    # ------------------------------------------------------------------ bildirim
    def notify(self, text: str):
        if self.tray is not None and self.tray.isVisible():
            self.tray.showMessage(APP_NAME, text, icons.app_icon(), 2500)
        else:
            Toast(text)

    def error(self, title: str, msg: str):
        box = QMessageBox(QMessageBox.Icon.Warning, title, msg)
        box.setWindowTitle(title)
        box.exec()

    # ------------------------------------------------------------------ ana pencere
    def show_home(self, raise_it=True):
        if self.home is None:
            self.home = HomeWindow(self, self.settings)
            self.home.closed.connect(self._home_closed)
        self.home.refresh_recent()
        self.home._load_settings()
        self.home.show()
        log_event(f"home.show visible={self.home.isVisible()} geo={self.home.geometry().getRect()}")
        if raise_it:
            self.home.raise_()
            self.home.activateWindow()

    def _home_closed(self, *_):
        if getattr(self, "_recreating_home", False):
            return
        kept = bool(self.tray and self.tray.isVisible()) or bool(self.editors) or bool(self.video_windows)
        if not kept:
            self.app.quit()

    # ------------------------------------------------------------------ profil / tema
    def select_profile(self, name: str) -> bool:
        if not self.settings.select_profile(name):
            self.notify(f"Profil bulunamadı: {name}")
            return False
        if self.home is not None:
            self.home._load_settings()
        self.apply_theme_settings(recreate_home=False)
        if self.tray is not None:
            self.tray.setIcon(icons.app_icon())
        self._refresh_tray_marks()      # profildeki ✓ anında taşınır (menü yeniden kurulmaz)
        self.notify(f"Profil: {name}")
        return True

    def apply_theme_settings(self, recreate_home: bool = True):
        """Tema ayarını uygular; açık pencerelerin ikon/renklerini tazeler."""
        theme.apply_theme(self.app, self.settings.get("theme", "auto"))
        for ed in list(self.editors):
            ed.retheme()
        for vw in list(self.video_windows):
            vw.retheme()
        if recreate_home and self.home is not None:
            was_visible = self.home.isVisible()
            self._recreating_home = True
            try:
                self.home.close()
                self.home = None
                if was_visible:
                    self.show_home(True)
            finally:
                self._recreating_home = False

    # ------------------------------------------------------------------ ekran alıntısı akışı
    def _set_tray_count(self, n: int | None = None):
        """Geri sayımı tepsi simgesinde göster: rozet + ipucu. n=None/0 → normale dön."""
        if self.tray is None:
            return
        if n:
            self.tray.setIcon(icons.countdown_icon(n))
            self.tray.setToolTip(f"{APP_NAME} — {n} saniye sonra yakalanacak")
        elif self.rec_bar is not None and self.rec_bar.is_active():
            self._on_recbar_state(self._rec_state or "recording", self._rec_seconds)
        else:
            self.tray.setIcon(icons.app_icon())
            self.tray.setToolTip(APP_NAME)

    def _countdown_then(self, seconds: int, go):
        """Gecikme: ekranı kaplamayan saydam sayaç → sayaç gizlenir → 0.26 sn sonra yakala.

        Sayaç pencereyi kapatmadan önce gizlenip kompozitörün kaldırması beklenir; böylece
        yakalanan görüntüde sayaç/siyah ekran görünmez.
        """
        if seconds and seconds > 0:
            cd = CountdownOverlay(int(seconds))
            self.countdown = cd
            self._set_tray_count(int(seconds))
            if self.tray is not None:
                self.tray.showMessage(APP_NAME, f"{seconds} saniye sonra ekran alıntısı alınacak…",
                                      icons.countdown_icon(int(seconds)), 1500)
            log_event(f"main.countdown start {seconds}s")

            def on_tick(n: int):
                self._set_tray_count(n)

            def finished():
                self.countdown = None
                self._set_tray_count(0)
                cd.hide()
                log_event("main.countdown done → grab")
                QTimer.singleShot(260, go)

            cd.tick.connect(on_tick)
            cd.done.connect(finished)
            cd.show()
            cd.raise_()
            cd.start()
        else:
            QTimer.singleShot(60, go)

    def snip_region(self, rect: QRect, delay: int | None = None):
        """Belirli bir bölgenin (ör. menüden seçilen uygulama penceresinin) alıntısını alır."""
        if self.busy:
            self.notify("Zaten devam eden bir yakalama var")
            return
        delay = int(self.settings.get("delay", 0) if delay is None else delay)
        self.busy = True

        def go():
            self.countdown = None
            log_event(f"main.snip_region rect={rect.x()},{rect.y()},{rect.width()}x{rect.height()} delay={delay}")
            try:
                img = grab_screen()
            except CaptureError as exc:
                self.busy = False
                log_event(f"main.grab_failed {exc}")
                self.error("Ekran görüntüsü alınamadı",
                           f"{exc}\n\nGNOME ekran görüntüsü iznini reddetmiş olabilir. "
                           "Ayarlar → Gizlilik → Ekran Görüntüsü bölümünden izin verin.")
                return
            r = rect.intersected(QRect(0, 0, img.width(), img.height()))
            if r.width() < 8 or r.height() < 8:
                self.busy = False
                self.notify("Pencere artık görünmüyor")
                return
            crop = img.copy(r).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            self.busy = False
            self._snip_done({"image": crop, "rect": QRect(r), "mask": None, "items": [], "source": img})

        self._countdown_then(delay, go)

    def run_app_snip(self, key: str):
        """Menüden seçilen uygulama penceresinin TAMAMINI alıntılar (pencere listesindeki gerçek geometri)."""
        if self.busy:
            self.notify("Zaten devam eden bir yakalama var")
            return
        w = gnomewindows.find_window(key)
        if not w:
            log_event(f"main.app_snip_missing {key!r}")
            self.notify("Pencere bulunamadı (kapanmış olabilir)")
            return
        log_event(f"main.app_snip cls={w.get('cls')} title={w.get('title')} "
                  f"rect={w['x']},{w['y']},{w['w']}x{w['h']}")
        self.snip_region(QRect(int(w["x"]), int(w["y"]), int(w["w"]), int(w["h"])))

    def run_app_video(self, key: str):
        """Menüden seçilen uygulama penceresinin TAMAMINI video olarak kaydeder."""
        if self.busy:
            self.notify("Zaten devam eden bir yakalama var")
            return
        w = gnomewindows.find_window(key)
        if not w:
            log_event(f"main.app_video_missing {key!r}")
            self.notify("Pencere bulunamadı (kapanmış olabilir)")
            return
        delay = int(self.settings.get("delay", 0))
        self.busy = True

        def go():
            self.countdown = None
            scr = QGuiApplication.primaryScreen().geometry()
            r = QRect(int(w["x"]), int(w["y"]), int(w["w"]), int(w["h"])).intersected(
                QRect(0, 0, scr.width(), scr.height()))
            if r.width() < 8 or r.height() < 8:
                self.busy = False
                self.notify("Pencere artık görünmüyor")
                return
            log_event(f"main.app_video cls={w.get('cls')} title={w.get('title')} "
                      f"rect={r.x()},{r.y()},{r.width()}x{r.height()}")
            self._start_recording(r, 1.0, 1.0)

        self._countdown_then(delay, go)

    def run_snip(self, mode: str | None = None, delay: int | None = None,
                 perfect: bool | None = None, quick: bool | None = None):
        if self.busy:
            self.notify("Zaten devam eden bir yakalama var")
            return
        mode = mode or self.settings.get("mode", "rect")
        if mode == "video":
            return self.run_video()
        if mode == "color":
            return self.run_color()
        delay = int(self.settings.get("delay", 0) if delay is None else delay)
        state = {
            "mode": mode,
            "perfect": bool(self.settings["perfect"] if perfect is None else perfect),
            "quick": bool(self.settings["quick_mark"] if quick is None else quick),
        }
        self.busy = True

        def go():
            self.countdown = None
            log_event(f"main.run_snip mode={state['mode']} delay={delay} perfect={state['perfect']} quick={state['quick']}")
            # Tam ekran alıntı: tıklama gerekmez, hemen yakalanır (gecikme sayacı zaten bitti)
            if state["mode"] == "full" and not state["quick"]:
                try:
                    img = grab_screen()
                except CaptureError as exc:
                    self.busy = False
                    log_event(f"main.grab_failed {exc}")
                    self.error("Ekran görüntüsü alınamadı",
                               f"{exc}\n\nGNOME ekran görüntüsü iznini reddetmiş olabilir. "
                               "Ayarlar → Gizlilik → Ekran Görüntüsü bölümünden izin verin.")
                    return
                rect = QRect(0, 0, img.width(), img.height())
                if state["perfect"]:
                    x, y, w, h = content_bbox(qimage_to_rgb(img), (0, 0, img.width(), img.height()))
                    rect = QRect(x, y, w, h)
                self.busy = False
                log_event(f"main.full_direct rect={rect.x()},{rect.y()},{rect.width()}x{rect.height()}")
                self._snip_done({"image": img.copy(), "rect": rect, "mask": None, "items": []})
                return
            # Canlı saydam katman: önce ekran görüntüsü alınıp karartılmış donuk ekran GÖSTERİLMEZ.
            # Işık geçirgen katman masaüstünü olduğu gibi gösterir; seçim bitince taze görüntü alınır.
            snap = None
            if state["mode"] == "window":
                try:
                    snap = grab_screen()          # yalnız pencere algılama için (karartma yok)
                except CaptureError as exc:
                    log_event(f"main.grab_failed {exc}")
                    self.busy = False
                    self.error("Ekran görüntüsü alınamadı",
                               f"{exc}\n\nGNOME ekran görüntüsü iznini reddetmiş olabilir. "
                               "Ayarlar → Gizlilik → Ekran Görüntüsü bölümünden izin verin.")
                    return
            x11 = gnomewindows.list_windows() if state["mode"] == "window" else None
            ov = CaptureOverlay(snap, state["mode"], self.settings, perfect=state["perfect"],
                                quick=state["quick"], live=True, grabber=self._grab_fresh, x11_windows=x11)
            ov.finished.connect(self._snip_done)
            ov.cancelled.connect(self._snip_cancelled)
            self.overlay = ov
            self._show_overlay(ov)

        self._countdown_then(delay, go)

    def cancel_active(self):
        """Süren katmanı/seçimi iptal et (Esc eşdeğeri; tepsi ve CLI bu yolu kullanır)."""
        if self.countdown is not None:
            try:
                self.countdown.close()
            except Exception:  # noqa: BLE001
                pass
            self.countdown = None
            self._set_tray_count(0)
        if self.overlay is not None:
            try:
                self.overlay.cancel()
            except Exception:  # noqa: BLE001
                pass
        if self.picker is not None:
            try:
                self.picker.close()
            except Exception:  # noqa: BLE001
                pass
            self.picker = None
        if self.rec_bar is not None:
            self.rec_bar.tray_cancel()
        self.busy = False

    def _show_overlay(self, ov):
        """Katmanı ekran boyutunda göster (tam ekran durumu DEĞİL).

        GNOME Wayland'de `showFullScreen()` + saydam arka plan siyah çiziliyor; pencere
        normal pencere olarak ekran boyutunda gösterilince masaüstü canlı ve saydam görünür.
        """
        geo = QGuiApplication.primaryScreen().geometry()
        ov.setGeometry(geo)
        ov.show()
        ov.raise_()
        ov.activateWindow()
        ov.setFocus()

    def _grab_fresh(self):
        """Canlı katman gizlendikten sonra taze ekran görüntüsü (portal)."""
        return grab_screen()

    def _snip_cancelled(self):
        log_event("main.snip_cancelled")
        self.overlay = None
        self.busy = False

    def _snip_done(self, res: dict):
        log_event(f"main.snip_done action={res.get('action')} size={res['image'].width()}x{res['image'].height()}")
        self.overlay = None
        self.busy = False
        action = res.get("action")
        items = copy.deepcopy(res.get("items") or [])
        if action == "copy":
            img = res.get("flattened") or res["image"]
            fileio.copy_image(img)
            self.notify("Ekran alıntısı panoya kopyalandı")
            return
        if action == "save":
            img = res.get("flattened") or res["image"]
            path = unique_path(self.settings.snips_dir(), self._snip_name(".png"))
            img.save(str(path), "PNG")
            self.settings.add_recent(str(path))
            if self.home:
                self.home.refresh_recent()
            self.notify(f"Kaydedildi: {path.name}")
            return
        doc = Doc(res["image"])
        doc.items = items
        if self.settings.get("copy_to_clipboard", True):
            fileio.copy_image(doc.render())
        self.open_editor(doc)

    def open_editor(self, doc: Doc, saved_path: str | None = None) -> EditorWindow:
        if not self._ocr_warmed:
            self._ocr_warmed = True
            threading.Thread(target=ocr.warmup, args=(self.settings.get("ocr_lang", "tr"),),
                             daemon=True).start()
        ed = EditorWindow(self, self.settings, doc, saved_path=saved_path)
        ed.closed.connect(self._editor_closed)
        self.editors.add(ed)
        ed.show()
        ed.raise_()
        ed.activateWindow()
        if self.home is not None and self.home.isVisible():
            # ana pencere öne çıkmasın; düzenleyici onun üstünde kalsın
            pass
        return ed

    def _editor_closed(self, ed):
        self.editors.discard(ed)
        if self.home:
            self.home.refresh_recent()

    def open_file(self, path: Path):
        path = Path(path)
        if path.suffix.lower() in (".html", ".htm"):
            fileio.open_url(path.as_uri())
            return
        if path.suffix.lower() in (".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v", ".ogv", ".gif") and path.exists():
            if path.suffix.lower() == ".gif":
                im = QImage(str(path))
                if not im.isNull():
                    self.open_editor(Doc(im), saved_path=str(path))
                    return
            self.open_video(path)          # ffmpeg tabanlı oynatıcı: her biçim
            return
        img = QImage(str(path))
        if img.isNull():
            self.error("Açılamadı", f"Görüntü okunamadı: {path}")
            return
        self.open_editor(Doc(img), saved_path=str(path))

    # ------------------------------------------------------------------ renk seçici
    def run_color(self):
        if self.busy:
            self.notify("Zaten devam eden bir yakalama var")
            return
        self.busy = True

        def go():
            self.countdown = None
            mode = self._color_mode()
            if mode == "live":
                self._start_live_pick()
            elif mode == "stream" and livepick.available():
                self._start_live_stream()
            elif mode != "loupe" and gnomepick.available():
                self._start_gnome_pick()
            else:
                self._screenshot_pick()

        self._countdown_then(int(self.settings.get("delay", 0)), go)

    def _color_mode(self) -> str:
        """Renk seçici kipi: live (saydam + canlı kod) · gnome (GNOME saydam seçici) · loupe (mercek)."""
        m = str(self.settings.get("color_mode", "") or "")
        if m in ("live", "stream", "gnome", "loupe"):
            return m
        return "gnome" if self.settings.get("color_native", True) else "loupe"

    def _set_color_fmt(self, f: str):
        """Kod biçimi (HEX/RGB/HSL) seçimini hatırla."""
        try:
            self.settings["color_fmt"] = f
            self.settings.save()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------- saydam kod göstergesi (tek kare örnekleme)
    def _start_live_pick(self):
        """Saydam katman + TEK sessiz kare: ekran donmaz, akış yok, devam eden CPU yükü yok.

        Önceki akış tasarımı (Screencast pipeline) mutter sahneyi değiştikçe yakaladığı için
        shell CPU'sunu sürekli ~+%8 yiyordu (fps 4 olsa da). Artık kare bir kez alınır,
        imlecin altındaki kod bu kareden ANLIK örneklenir; masaüstü saydam katmandan
        olduğu gibi canlı görünür.
        """
        from .capture import qimage_to_rgb  # noqa: F401 (worker'da kullanılır)
        scr = QGuiApplication.primaryScreen()
        geo = scr.geometry() if scr else None
        if geo is None or geo.width() < 8:
            self._screenshot_pick()
            return
        ov = livepick.LiveColorOverlay(geo.width(), geo.height(),
                                       fmt=str(self.settings.get("color_fmt", "HEX")))
        ov.picked.connect(self._live_picked)
        ov.cancelled.connect(self._live_cancelled)
        ov.fmt_changed.connect(self._set_color_fmt)
        self._live_state = {"ready": False}
        self.picker = ov
        self._show_overlay(ov)
        ov.raise_()
        ov.activateWindow()
        ov.setFocus()
        self.notify("Renk seçici açık: bir renge tıklayın (Esc iptal)")
        threading.Thread(target=self._live_grab_worker, args=(ov,), daemon=True).start()
        QTimer.singleShot(100, lambda: self._live_grab_poll(ov))
        QTimer.singleShot(180000, lambda: self._live_auto_close(ov))
        log_event("main.live_pick açıldı (tek kare örnekleme)")

    def _live_grab_worker(self, ov):
        from .capture import qimage_to_rgb
        try:
            arr = qimage_to_rgb(grab_screen())
        except Exception as exc:  # noqa: BLE001
            arr = exc
        st = dict(getattr(self, "_live_state", None) or {})
        st["arr"] = arr
        self._live_state = st

    def _live_grab_poll(self, ov):
        st = getattr(self, "_live_state", None)
        if self.picker is not ov or st is None:
            return
        if "arr" not in st:
            QTimer.singleShot(80, lambda: self._live_grab_poll(ov))
            return
        arr = st["arr"]
        if arr is None or isinstance(arr, Exception):
            log_event(f"main.live_pick kare alınamadı → GNOME saydam seçici: {arr}")
            self._close_live_overlay(ov)
            if gnomepick.available():
                self._start_gnome_pick()
            else:
                self._screenshot_pick()
            return
        st["ready"] = True
        ov.arm(arr)
        log_event(f"main.live_pick kare hazır {arr.shape[1]}x{arr.shape[0]}")

    def _live_auto_close(self, ov):
        if self.picker is ov:
            log_event("main.live_pick 180 sn zaman aşımı; kapatıldı")
            self.notify("Renk seçici otomatik kapatıldı (3 dk)")
            self._close_live_overlay(ov)
            self._color_cancelled()

    def _close_live_overlay(self, ov):
        if self.picker is ov:
            self.picker = None
        try:
            ov.cancelled.disconnect()
            ov.picked.disconnect()
        except (TypeError, RuntimeError):
            pass
        try:
            ov.close()
        except RuntimeError:
            pass

    # ------------------------------------------------------- canlı renk akışı (saydam)
    def _start_live_stream(self):
        """Saydam katman + Screencast akışı: hareketli içerikte canlı kod (daha çok CPU)."""
        from PyQt6.QtCore import QProcess
        import tempfile
        scr = QGuiApplication.primaryScreen()
        geo = scr.geometry() if scr else None
        if geo is None or geo.width() < 8:
            self._screenshot_pick()
            return
        fw = max(16, geo.width() // livepick.SCALE)
        fh = max(9, geo.height() // livepick.SCALE)
        stem = os.path.join(tempfile.gettempdir(), f"ea-live-{os.getpid()}")
        p = QProcess(self)
        self._liveproc = p
        self._livebuf = livepick.FrameBuffer(fw, fh)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        p.readyReadStandardError.connect(self._live_stderr)
        p.readyReadStandardOutput.connect(self._live_stdout)
        p.finished.connect(self._live_finished)
        p.errorOccurred.connect(self._live_error)
        cmd = livepick.helper_cmd(stem, fw, fh)
        p.start(cmd[0], cmd[1:])
        self._live_state = {"ready": False, "fw": fw, "fh": fh, "stem": stem, "err": ""}
        self.notify("Renk seçici açık: imleci gezdirdiğinizde kod anlık görünür")
        # akış 5 sn içinde başlamazsa GNOME'un kendi saydam seçicisine düş
        QTimer.singleShot(5000, lambda: self._live_ready_timeout(p))

    def _live_ready_timeout(self, p):
        if self._liveproc is p and not getattr(self, "_live_state", {}).get("ready"):
            log_event("main.live_pick zaman aşımı → GNOME saydam seçici")
            self._stop_live()
            if self.busy:
                if gnomepick.available():
                    self._start_gnome_pick()
                else:
                    self._screenshot_pick()

    def _live_stderr(self):
        p = self._liveproc
        if p is None:
            return
        txt = bytes(p.readAllStandardError()).decode("utf-8", "replace")
        st = getattr(self, "_live_state", None)
        if st is None:
            return
        for line in txt.splitlines():
            if line.startswith("READY") and not st["ready"]:
                st["ready"] = True
                ov = livepick.LiveColorOverlay(st["fw"], st["fh"],
                                               fmt=str(self.settings.get("color_fmt", "HEX")))
                ov.picked.connect(self._live_picked)
                ov.cancelled.connect(self._live_cancelled)
                ov.fmt_changed.connect(self._set_color_fmt)
                ov.arm()
                self._liveov = ov
                self.picker = ov
                self._show_overlay(ov)
                ov.raise_()
                ov.activateWindow()
                ov.setFocus()
                log_event(f"main.live_pick hazır {st['fw']}x{st['fh']} · akış {livepick.FPS} fps")
            elif line.startswith("ERR"):
                st["err"] = line

    def _live_stdout(self):
        p = self._liveproc
        if p is None or self._livebuf is None:
            return
        data = bytes(p.readAllStandardOutput())
        arr = self._livebuf.add(data)
        if arr is not None and self._liveov is not None:
            self._liveov.set_frame(arr)

    def _live_picked(self, text: str):
        self._stop_live()
        self._color_picked(text)

    def _live_cancelled(self):
        log_event("main.live_pick iptal (Esc)")
        self._stop_live()
        self._color_cancelled()

    def _stop_live(self):
        p = self._liveproc
        self._liveproc = None
        self._livebuf = None
        self._liveov = None
        st = getattr(self, "_live_state", None)
        self._live_state = None
        if p is not None:
            try:
                p.write(b"STOP\n")
                if not p.waitForFinished(1500):
                    p.kill()
                    p.waitForFinished(800)
            except Exception:  # noqa: BLE001
                pass
            p.deleteLater()
        stem = st.get("stem") if st else None
        if stem:
            for ext in (".undefined", ".webm", ".mp4", ""):
                try:
                    os.unlink(stem + ext)
                except OSError:
                    pass

    def _live_finished(self, code: int, _status):
        p = self._liveproc
        if p is None:
            return
        st = getattr(self, "_live_state", None) or {}
        err = st.get("err", "")
        was_ready = bool(st.get("ready"))
        self._stop_live()
        if not was_ready:
            if self.busy:
                log_event(f"main.live_pick başarısız ({code}: {err[:120]}) → GNOME saydam seçici")
                if gnomepick.available():
                    self._start_gnome_pick()
                else:
                    self._screenshot_pick()
            return
        # akış hazırdı ama beklenmedik sonlandı (ör. başka Screencast devreye girdi):
        # seçici katmanını kapat, kullanıcıyı serbest bırak
        ov, self.picker = self.picker, None
        self.busy = False
        if ov is not None:
            try:
                ov.cancelled.disconnect(self._live_cancelled)
            except (TypeError, RuntimeError):
                pass
            ov.close()
        log_event("main.live_pick akışı beklenmedik sonlandı; seçici kapatıldı")
        self.notify("Renk akışı sonlandı; seçici kapatıldı")

    def _live_error(self, err):
        from PyQt6.QtCore import QProcess
        if err in (QProcess.ProcessError.FailedToStart, QProcess.ProcessError.Crashed):
            if self._liveproc is not None:
                log_event(f"main.live_pick süreç hatası {err} → GNOME saydam seçici")
                self._stop_live()
                if gnomepick.available():
                    self._start_gnome_pick()
                else:
                    self._screenshot_pick()

    def _start_gnome_pick(self):
        """org.gnome.Shell.Screenshot.PickColor çağrısını arka planda başlatır."""
        from PyQt6.QtCore import QProcess
        p = QProcess(self)
        self._gpick = p
        p.finished.connect(self._gnome_pick_done)
        p.errorOccurred.connect(self._gnome_pick_error)
        cmd = gnomepick.command()
        p.start(cmd[0], cmd[1:])
        self.notify("Renk seçici açık: bir renge tıklayın (Esc iptal)")

    def _gnome_pick_done(self, code: int, _status):
        p = self._gpick
        self._gpick = None
        if p is None:
            return
        out = bytes(p.readAllStandardOutput()).decode("utf-8", "replace")
        err = bytes(p.readAllStandardError()).decode("utf-8", "replace")
        p.deleteLater()
        if code == 0:
            rgb = gnomepick.parse(out)
            if rgb:
                col = QColor(*rgb)
                self._color_picked(ColorPickerOverlay.format_color(col, "HEX"))
                return
        if gnomepick.is_cancel(err) or gnomepick.is_timeout(err):
            # Esc ile kapatıldı ya da kimse tıklamadı: sessizce bitir, ekranı dondurma
            self._color_cancelled()
            return
        log_event(f"main.gnome_pick başarısız → ekran görüntüsü seçicisi: {(err or out)[:160]}")
        self._screenshot_pick()

    def _gnome_pick_error(self, err):
        from PyQt6.QtCore import QProcess
        if err == QProcess.ProcessError.FailedToStart:
            self._gpick = None
            log_event("main.gnome_pick başlatılamadı → ekran görüntüsü seçicisi")
            self._screenshot_pick()
        elif err == QProcess.ProcessError.Crashed:
            if self._gpick is not None:
                self._gpick = None
                self._screenshot_pick()

    def _screenshot_pick(self):
        """Yedek yol: sessiz tek kare + mercekli seçici katmanı."""
        try:
            img = grab_screen()
        except CaptureError as exc:
            self.busy = False
            self.error("Ekran görüntüsü alınamadı", str(exc))
            return
        pk = ColorPickerOverlay(img)
        pk.picked.connect(self._color_picked)
        pk.cancelled.connect(self._color_cancelled)
        self.picker = pk
        self._show_overlay(pk)
        pk.raise_()
        pk.activateWindow()
        pk.setFocus()

    def _color_picked(self, text: str):
        self.picker = None
        self.busy = False
        fileio.copy_text(text)
        self.notify(f"Renk panoya kopyalandı: {text}")

    def _color_cancelled(self):
        self.picker = None
        self.busy = False

    # ------------------------------------------------------------------ video akışı
    def run_video(self, mode: str = "rect", delay: int | None = None):
        """Ekran kaydı: rect (bölge seç) · window (pencere seç) · full (tüm ekran)."""
        if self.busy:
            self.notify("Zaten devam eden bir yakalama var")
            return
        self.busy = True
        delay = int(self.settings.get("delay", 0) if delay is None else delay)
        mode = mode if mode in ("rect", "window", "full") else "rect"

        def go():
            self.countdown = None
            log_event(f"main.run_video mode={mode} delay={delay}")
            if mode == "full":
                geo = QGuiApplication.primaryScreen().geometry()
                self._start_recording(QRect(0, 0, geo.width(), geo.height()), 1.0, 1.0)
                return
            snap = None
            if mode == "window":
                try:
                    snap = grab_screen()      # pencere algılama için anlık görüntü
                except CaptureError as exc:
                    self.busy = False
                    log_event(f"main.grab_failed {exc}")
                    self.error("Ekran görüntüsü alınamadı", str(exc))
                    return
            x11 = gnomewindows.list_windows() if mode == "window" else None
            ov = CaptureOverlay(snap, mode, self.settings, quick=False, perfect=False, toolbar=False,
                                live=True, grabber=self._grab_fresh, x11_windows=x11)
            ov.finished.connect(self._video_region)
            ov.cancelled.connect(self._snip_cancelled)
            self.overlay = ov
            self._show_overlay(ov)

        self._countdown_then(delay, go)

    def _video_region(self, res: dict):
        ov = self.overlay
        self.overlay = None
        sx = ov.sx if ov else 1.0
        sy = ov.sy if ov else 1.0
        self._start_recording(res["rect"], sx, sy)

    def _start_recording(self, rect, sx: float, sy: float):
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        # çift sayılar (yuv420) ve en az 32 px
        x -= x % 2
        y -= y % 2
        w -= w % 2
        h -= h % 2
        if w < 32 or h < 32:
            self.busy = False
            self.notify("Seçim çok küçük")
            return
        region_widget = (int(x / sx), int(y / sy), int(w / sx), int(h / sy))
        vfmt = str(self.settings.get("video_format", "mp4") or "mp4").lower()
        if vfmt not in recorder.VIDEO_FORMATS:
            vfmt = "mp4"
        prefix = str(self.settings.get("name_prefix", "") or "").strip()
        out = unique_path(self.settings.videos_dir(), timestamp_name(prefix, f".{vfmt}"))
        self._video_finished = False
        bar = RecorderBar((x, y, w, h), region_widget, self.settings, out)
        bar.on_finished = self._video_done
        bar.closed.connect(self._recbar_closed)
        bar.stateChanged.connect(self._on_recbar_state)
        self.rec_bar = bar
        self._rec_state = "countdown"
        self._rec_seconds = 0.0
        self._rebuild_tray_menu()
        bar.show()              # geri sayım çubuğu görünür (kayıt başlarken kendini gizler)
        bar._start()            # 3-2-1 geri sayım → kayıt

    def _recbar_closed(self):
        self.rec_bar = None
        self._rec_state = "idle"
        self._rec_seconds = 0.0
        self._rec_prev_state = "idle"
        if self.home is not None:
            self.home.set_recording("idle")
        if self.tray is not None:
            self.tray.setIcon(icons.app_icon())
            self.tray.setToolTip(APP_NAME)
        self._rebuild_tray_menu()
        if not self._video_finished:
            self.busy = False

    def _video_done(self, path: str):
        self._video_finished = True
        self.busy = False
        self.settings.add_recent(str(path))
        if self.home:
            self.home.refresh_recent()
        self.open_video(path)

    def open_video(self, path):
        vw = VideoWindow(self, self.settings, path)
        vw.closed.connect(self._video_closed)
        self.video_windows.add(vw)
        vw.show()
        vw.raise_()
        vw.activateWindow()

    def _video_closed(self, vw):
        self.video_windows.discard(vw)

    # ------------------------------------------------------------------ ayarlar / çıkış
    def open_settings(self, parent=None):
        dlg = SettingsDialog(self.settings, parent or self.home)
        if dlg.exec():
            if self.home:
                self.home._load_settings()
                self.home.refresh_recent()
            from . import capture as _capture
            _capture.SILENT_CAPTURE = bool(self.settings.get("silent_capture", True) is not False)
            self.apply_theme_settings(recreate_home=True)
            self._setup_tray()          # aynı simge, yalnız menü tazelenir
            for ed in list(self.editors):   # değişen kısayolları düzenleyicilere uygula
                try:
                    ed.refresh_shortcuts()
                except Exception:  # noqa: BLE001
                    pass
            for vw in list(self.video_windows):   # oynatıcı kısayolları da tazele
                try:
                    vw.refresh_shortcuts()
                except Exception:  # noqa: BLE001
                    pass

    def quit_app(self):
        """Tepsi/CLI çıkışı: kayıt ve yakalamayı hemen kes, pencereleri kapat, uygulamayı bitir."""
        import time as _t
        t0 = _t.monotonic()
        log_event("quit.start")
        if self.rec_bar is not None:
            try:
                self.rec_bar.tray_cancel()      # kayıt sürüyorsa beklemeden iptal (dönüştürme yok)
            except Exception:  # noqa: BLE001
                pass
            self.rec_bar = None
        if self.overlay is not None:
            try:
                self.overlay.close()
            except Exception:  # noqa: BLE001
                pass
            self.overlay = None
        if self.picker is not None:
            try:
                self.picker.close()
            except Exception:  # noqa: BLE001
                pass
            self.picker = None
        if self.countdown is not None:
            try:
                self.countdown.close()
            except Exception:  # noqa: BLE001
                pass
            self.countdown = None
        self.settings.save()
        if self.tray:
            self.tray.hide()
        log_event(f"quit.cleanup {_t.monotonic() - t0:.2f}s")
        for w in list(self.editors) + list(self.video_windows):
            w.close()
        if self.home:
            self.home.close()
        log_event(f"quit.quit_called {_t.monotonic() - t0:.2f}s")
        self.app.quit()

    def shutdown_children(self):
        """Çıkışta hızlı temizlik: kayıt/oynatıcı alt süreçlerini kes, IPC sunucusunu kapat.

        Python yorumlayıcısının normal yıkımı (torch/OCR modülleri, arka plan iş parçacıkları)
        saniyeler sürebiliyor; bu yüzden `cli()` bunu çağırdıktan sonra `os._exit` ile çıkar."""
        rb = self.rec_bar
        if rb is not None:
            try:
                rb.tray_cancel()
            except Exception:  # noqa: BLE001
                pass
            self.rec_bar = None
        for vw in list(self.video_windows):
            try:
                vw.player.stop()
            except Exception:  # noqa: BLE001
                pass
        for w in self.overlays_alive():
            try:
                w.close()
            except Exception:  # noqa: BLE001
                pass
        if self.server is not None:
            try:
                self.server.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            QLocalServer.removeServer(IPC_NAME)
        except Exception:  # noqa: BLE001
            pass

    def overlays_alive(self) -> list:
        return [w for w in (self.overlay, self.picker, self.countdown) if w is not None]
        log_event(f"quit.quit_called {_t.monotonic() - t0:.2f}s")

    # ------------------------------------------------------------------ komutlar
    def handle_command(self, cmd: dict):
        name = cmd.get("cmd")
        if cmd.get("profile"):
            self.select_profile(str(cmd["profile"]))
        if name == "profile":
            if cmd.get("name"):
                self.select_profile(str(cmd["name"]))
        elif name == "snip":
            self.run_snip(mode=cmd.get("mode"), delay=cmd.get("delay"),
                          perfect=cmd.get("perfect"), quick=cmd.get("quick"))
        elif name == "video":
            self.run_video(mode=str(cmd.get("mode") or "rect"))
        elif name == "color":
            self.run_color()
        elif name == "home":
            self.show_home(True)
        elif name == "open" and cmd.get("path"):
            self.open_file(str(cmd["path"]))
        elif name == "rec":
            self._rec_command(str(cmd.get("action") or ""))
        elif name == "state":
            log_event(f"state {self.status_line()}")
        elif name == "cancel":
            self.cancel_active()
        elif name == "quit":
            self.quit_app()

    def _rec_command(self, action: str):
        """CLI/otomasyon: kaydı duraklat/devam/durdur/sonlandır (tepsi ve ekran çubuğuyla aynı yollar)."""
        rb = self.rec_bar
        if rb is None:
            log_event(f"rec.{action} kayıt yok")
            return
        try:
            if action == "pause":
                if rb.session is not None and rb.session.state == "recording":
                    rb.tray_toggle_pause()
            elif action == "resume":
                if rb.session is not None and rb.session.state == "paused":
                    rb.tray_toggle_pause()
            elif action == "stop":
                rb.tray_stop()
            elif action == "cancel":
                rb.tray_cancel()
        except Exception as exc:  # noqa: BLE001
            log_event(f"rec.{action} hata: {exc}")
            return
        log_event(f"rec.{action} → durum={self._rec_state} süre={self._rec_seconds:.1f}")

    def status_line(self) -> str:
        return (f"mode={self.settings.get('mode')} delay={self.settings.get('delay')} "
                f"profile={self.settings.get('profile')} rec={self._rec_state} "
                f"recbar={'var' if self.rec_bar is not None else 'yok'} "
                f"bar_görünür={bool(self.rec_bar is not None and self.rec_bar.isVisible())} busy={self.busy}")


# --------------------------------------------------------------------------- #
#  Tek örnek IPC                                                               #
# --------------------------------------------------------------------------- #
def _connect(per_attempt_ms: int = 500):
    """Çalışan örneğin IPC soketine bağlanır. Soket yoksa hemen None döner (~1 ms),
    sunucu meşgulse per_attempt_ms kadar bekler."""
    sock = QLocalSocket()
    sock.connectToServer(IPC_NAME)
    if sock.waitForConnected(per_attempt_ms):
        return sock
    sock.abort()
    return None


def try_send(cmd: dict, per_attempt_ms: int = 500) -> bool:
    """Komutu çalışan örneğe iletir. Sunucu meşgulse (ör. ilk açılışta OCR ısınıyor)
    birkaç kez dener; soket hiç yoksa hemen False döner (yeni örnek açılır)."""
    for attempt in range(4):
        t0 = time.monotonic()
        sock = _connect(per_attempt_ms)
        if sock is not None:
            try:
                sock.write((json.dumps(cmd) + "\n").encode("utf-8"))
                sock.flush()
                sock.waitForBytesWritten(1200)
            finally:
                sock.disconnectFromServer()
            return True
        # Bağlantı anında reddedildiyse (soket yok) sunucu yok demektir; bekleme
        if (time.monotonic() - t0) < per_attempt_ms / 2000.0:
            return False
        time.sleep(0.15)
    return False


def server_alive() -> bool:
    """Ad üzerinde canlı bir örnek var mı? (bağlan, bir şey yazma, bırak)"""
    sock = _connect(300)
    if sock is None:
        return False
    sock.abort()
    return True


def start_server(controller: Controller) -> QLocalServer:
    """IPC sunucusunu kurar. Ad başka bir CANLI örnekte ise onu devralmaz (ikinci örnek oluşmaz)."""
    server = QLocalServer(controller)
    if not server.listen(IPC_NAME):
        if server_alive():
            return None
        QLocalServer.removeServer(IPC_NAME)      # bayat soket dosyası
        if not server.listen(IPC_NAME):
            return None
    server.newConnection.connect(lambda: _serve(server, controller))
    controller.server = server
    return server


def _serve(server: QLocalServer, controller: Controller):
    while server.hasPendingConnections():
        sock = server.nextPendingConnection()
        if sock is None:
            break

        def ready(s=sock):
            try:
                data = bytes(s.readAll()).decode("utf-8", "replace").strip()
                for line in data.splitlines():
                    if line:
                        controller.handle_command(json.loads(line))
            except RuntimeError:
                return                      # soket bu arada silinmiş (istemci kapattı)
            except Exception:  # noqa: BLE001
                pass
            finally:
                try:
                    s.disconnectFromServer()
                except RuntimeError:
                    pass

        sock.readyRead.connect(ready)
        if sock.bytesAvailable():
            ready()
        sock.disconnected.connect(sock.deleteLater)


# --------------------------------------------------------------------------- #
#  CLI                                                                         #
# --------------------------------------------------------------------------- #
USAGE = f"""Ekran Alıntısı Aracı v{VERSION} — Windows 11 Ekran Alıntısı ve Taslak'ın Linux karşılığı

Kullanım:
  ekran-alintisi                 Ana pencereyi aç (tepsiye yerleşir)
  ekran-alintisi snip [mod]      Ekran alıntısı yakala (mod: rect|freeform|window|full|video)
  ekran-alintisi video           Ekran kaydı başlat
  ekran-alintisi color           Renk seçici
  ekran-alintisi shot <dosya>    Etkileşimsiz tam ekran görüntüsü (betikler için)
  ekran-alintisi open <dosya>    Görüntü/videoyu düzenleyicide veya oynatıcıda aç
  ekran-alintisi rec pause|resume|stop|cancel   Süren kaydı denetle
  ekran-alintisi state           Durum satırını günlüğe yaz (otomasyon)
  ekran-alintisi cancel          Süren seçimi/geri sayımı/kaydı iptal et
  ekran-alintisi hotkeys [install|uninstall|status]   GNOME kısayolları
  ekran-alintisi profile [ad]    Ayar profillerini listele / etkin profili seç
  ekran-alintisi --profile <ad> snip|video|color|home   Seçili profille çalıştır
  ekran-alintisi selftest        Uçtan uca kendi kendini test (OCR, kayıt, GIF, çizim, tema, profil)
  ekran-alintisi --version
"""


def install_excepthook():
    """Yakalanmayan hataları günlüğe yaz (arayüz olaylarında hata ayıklamak için)."""
    import traceback

    from .config import CACHE_DIR

    def hook(t, v, tb):
        text = "".join(traceback.format_exception(t, v, tb))
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            with open(CACHE_DIR / "error.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + text + "\n")
        except OSError:
            pass
        sys.stderr.write(text)

    sys.excepthook = hook


def cli() -> int:
    install_excepthook()
    args = [a for a in sys.argv[1:]]
    profile_arg: str | None = None
    if "--profile" in args:
        i = args.index("--profile")
        profile_arg = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    if args and args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    if args and args[0] in ("-V", "--version"):
        print(VERSION)
        return 0

    # --- Qt gerektirmeyen komutlar ---
    if args and args[0] == "shot":
        if len(args) < 2:
            print("kullanım: ekran-alintisi shot <dosya.png>", file=sys.stderr)
            return 2
        out_png = os.path.abspath(args[1])
        for script, extra in (("still_shot.py", []), ("portal_shot.py", ["--timeout", "20"])):
            try:
                proc = subprocess.run([SYSTEM_PYTHON, str(HELPERS / script), out_png] + extra,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=40)
            except subprocess.TimeoutExpired:
                continue
            if proc.returncode == 0 and os.path.exists(out_png):
                print(proc.stdout.strip() or out_png)
                return 0
        print("ekran görüntüsü alınamadı", file=sys.stderr)
        return 1
    if args and args[0] == "hotkeys":
        act = args[1] if len(args) > 1 else "status"
        st = Settings()
        if act == "install":
            print(hotkeys.install(st))
        elif act == "uninstall":
            print(hotkeys.uninstall())
        else:
            print(hotkeys.status(st))
        return 0
    if args and args[0] == "profile" and len(args) < 2:
        st = Settings()
        for n in st.profile_names():
            print(("* " if n == st.get("profile") else "  ") + n)
        return 0
    if args and args[0] == "selftest":
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from tests.selftest import run as run_tests
        app = QApplication(sys.argv[:1])
        theme.apply_theme(app)
        return run_tests(app)

    # --- GUI komutları ---
    cmd: dict | None = None
    if not args or args[0] == "home":
        cmd = {"cmd": "home"}
    elif args[0] == "snip":
        mode = args[1] if len(args) > 1 else None
        if mode and mode not in MODE_ORDER + ["color"]:
            print(f"bilinmeyen mod: {mode}\n{USAGE}", file=sys.stderr)
            return 2
        cmd = {"cmd": "snip", "mode": mode}
    elif args[0] == "video":
        cmd = {"cmd": "video", "mode": args[1] if len(args) > 1 else "rect"}
    elif args[0] == "color":
        cmd = {"cmd": "color"}
    elif args[0] == "profile":
        cmd = {"cmd": "profile", "name": args[1] if len(args) > 1 else None}
    elif args[0] == "rec" and len(args) > 1 and args[1] in ("pause", "resume", "stop", "cancel"):
        cmd = {"cmd": "rec", "action": args[1]}
    elif args[0] == "state":
        cmd = {"cmd": "state"}
    elif args[0] == "cancel":
        cmd = {"cmd": "cancel"}
    elif args[0] == "open" and len(args) > 1:
        cmd = {"cmd": "open", "path": os.path.abspath(args[1])}
    elif args[0] == "quit":
        cmd = {"cmd": "quit"}
    else:
        print(f"bilinmeyen komut: {args[0]}\n{USAGE}", file=sys.stderr)
        return 2
    if profile_arg:
        cmd["profile"] = profile_arg

    # Çalışan örnek varsa komutu ilet ve çık.
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    if try_send(cmd):
        return 0

    settings = Settings()
    if profile_arg and settings.select_profile(profile_arg):
        cmd.pop("profile", None)
    theme.apply_theme(app, settings.get("theme", "auto"))
    controller = Controller(app, settings)
    if start_server(controller) is None:
        # Başka bir canlı örnek adı elinde tutuyor: komutu ona ilet, ikinci örnek AÇMA.
        for _ in range(25):
            if try_send(cmd, 1, 500):
                return 0
            time.sleep(0.12)
        print("çalışan Ekran Alıntısı örneğine ulaşılamadı", file=sys.stderr)
        return 1
    if cmd["cmd"] == "home":
        controller.show_home(True)
    elif cmd["cmd"] == "snip":
        # yakalama için ana pencereyi göstermeye gerek yok; tepsi simgesi yeterli
        QTimer.singleShot(250, lambda: controller.handle_command(cmd))
    else:
        QTimer.singleShot(250, lambda: controller.handle_command(cmd))
    rc = app.exec()
    # Hızlı çıkış: alt süreçleri kes, sonra Python yıkımını beklemeden çık.
    t0 = time.monotonic()
    try:
        controller.shutdown_children()
    except Exception:  # noqa: BLE001
        pass
    log_event(f"quit.shutdown {time.monotonic() - t0:.2f}s → os._exit({rc})")
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001
        pass
    os._exit(int(rc or 0))


if __name__ == "__main__":
    sys.exit(cli())
