"""Ayarlar iletişim kutusu: profiller, görünüm (Koyu/Açık/Otomatik), kaydetme, video, OCR."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
                             QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QVBoxLayout, QWidget)

from . import hotkeys, theme
from .config import APP_NAME, AUDIO_SOURCES, DEFAULT_PROFILE, DELAY_VALUES, audio_flags
from .widgets import push_button


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Ayarlar")
        self.setMinimumWidth(600)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)
        head = QLabel("Ekran Alıntısı Aracı ayarları")
        head.setProperty("head", True)
        v.addWidget(head)

        # ---- profil çubuğu ----
        prow = QHBoxLayout()
        prow.setSpacing(6)
        plbl = QLabel("Profil")
        prow.addWidget(plbl)
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(170)
        self.profile_combo.setToolTip("Kayıtlı ayar profili seçin; değerler hemen uygulanır")
        self.profile_combo.activated.connect(self._profile_selected)
        prow.addWidget(self.profile_combo, 1)
        self.profile_save_btn = push_button(" Kaydet", "save", tip="Bu penceredeki ayarları seçili profile yaz")
        self.profile_save_btn.clicked.connect(self._profile_save)
        self.profile_new_btn = push_button(" Yeni…", "new", tip="Yeni bir profil oluştur")
        self.profile_new_btn.clicked.connect(self._profile_new)
        self.profile_del_btn = push_button(" Sil", "eraser", tip="Seçili profili sil (Varsayılan silinemez)")
        self.profile_del_btn.clicked.connect(self._profile_delete)
        for b in (self.profile_save_btn, self.profile_new_btn, self.profile_del_btn):
            prow.addWidget(b)
        v.addLayout(prow)
        self.profile_hint = QLabel("")
        self.profile_hint.setProperty("dim", True)
        self.profile_hint.setWordWrap(True)
        v.addWidget(self.profile_hint)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)

        # --- görünüm ---
        self.theme_combo = QComboBox()
        for code, label in (("dark", "Koyu"), ("light", "Açık"), ("auto", "Otomatik (sistem)")):
            self.theme_combo.addItem(label, code)
        form.addRow("Görünüm", self.theme_combo)

        # --- otomatik kaydetme ---
        self.auto_save = QCheckBox("Ekran alıntılarını otomatik kaydet")
        form.addRow("Kaydetme", self.auto_save)

        self.name_prefix = QLineEdit()
        self.name_prefix.setPlaceholderText("Boş: yalnız tarih-saat (2026-12-23 19-28-58)")
        self.name_prefix.setToolTip("Dosya adının başına eklenecek önek. Boş bırakılırsa ad yalnız tarih-saat olur.")
        form.addRow("Dosya adı öneki", self.name_prefix)

        self.silent_capture = QCheckBox("Sessiz yakalama (fotoğraf efekti ve deklanşör sesi yok)")
        form.addRow("Yakalama", self.silent_capture)

        self.snips_dir = QLineEdit()
        browse1 = QPushButton("Gözat…")
        browse1.clicked.connect(lambda: self._browse(self.snips_dir))
        row1 = QHBoxLayout()
        row1.addWidget(self.snips_dir, 1)
        row1.addWidget(browse1)
        w1 = QWidget()
        w1.setLayout(row1)
        row1.setContentsMargins(0, 0, 0, 0)
        form.addRow("Ekran alıntıları klasörü", w1)

        self.videos_dir = QLineEdit()
        browse2 = QPushButton("Gözat…")
        browse2.clicked.connect(lambda: self._browse(self.videos_dir))
        row2 = QHBoxLayout()
        row2.addWidget(self.videos_dir, 1)
        row2.addWidget(browse2)
        row2.setContentsMargins(0, 0, 0, 0)
        w2 = QWidget()
        w2.setLayout(row2)
        form.addRow("Video kayıtları klasörü", w2)

        self.html_url = QCheckBox("Ekran alıntılarının altına URL ekle (yalnızca HTML)")
        form.addRow("HTML", self.html_url)
        self.copy_clip = QCheckBox("Yakalanan görüntüyü panoya kopyala")
        form.addRow("Pano", self.copy_clip)

        # --- video ---
        self.fps = QComboBox()
        for f in (15, 30, 60):
            self.fps.addItem(f"{f} kare/sn", f)
        form.addRow("Video kare hızı", self.fps)
        self.vfmt = QComboBox()
        self.vfmt.setToolTip("Kayıtların kaydedileceği biçim; sonuç penceresinden diğer biçimlere de dönüştürülebilir")
        from .recorder import VIDEO_FORMATS
        for code, spec in VIDEO_FORMATS.items():
            self.vfmt.addItem(spec["label"], code)
        form.addRow("Video biçimi", self.vfmt)
        self.audio_src = QComboBox()
        self.audio_src.setToolTip("Kayda hangi ses kaynakları eklensin: mikrofon, sistem sesi (hoparlör çıkışı) "
                                  "ya da ikisi birden. 'Sessiz' seçilirse videoda ses izi olmaz.")
        for code, label in AUDIO_SOURCES.items():
            self.audio_src.addItem(label, code)
        form.addRow("Video sesi", self.audio_src)

        # --- OCR ---
        self.ocr_lang = QComboBox()
        for code, label in (("tr", "Türkçe"), ("en", "İngilizce"), ("tr,en", "Türkçe + İngilizce")):
            self.ocr_lang.addItem(label, code)
        form.addRow("OCR dili", self.ocr_lang)

        self.tray = QCheckBox("Sistem tepsisinde simge göster")
        form.addRow("Tepsi", self.tray)
        self.color_mode = QComboBox()
        for label, val in (("Canlı kod göstergesi (saydam)", "live"),
                           ("Canlı akış (hareketli içerik · daha çok CPU)", "stream"),
                           ("GNOME saydam seçici", "gnome"),
                           ("Mercek (sessiz kare)", "loupe")):
            self.color_mode.addItem(label, val)
        self.color_mode.setToolTip(
            "Canlı kod göstergesi: tamamen saydam katman; imlecin yanındaki hap, tek bir "
            "sessiz kareden okunan HEX/RGB kodunu ANLIK gösterir (ekran donmaz, sürekli yük yok).\n"
            "Canlı akış: hareketli içerik (video) için sürekli yakalama — shell CPU'sunu artırır.\n"
            "GNOME saydam seçici: GNOME'un kendi renk seçicisi (yalnızca tıklayınca sonuç).\n"
            "Mercek: sessiz tek kare + büyüteçli seçici (yedek yol).")
        form.addRow("Renk seçici", self.color_mode)
        v.addLayout(form)

        # --- kısayollar ---
        box = QLabel("")
        box.setProperty("dim", True)
        box.setWordWrap(True)
        self.keys_info = box
        v.addWidget(box)
        hrow = QHBoxLayout()
        self.keys_btn = push_button(" Kısayolları düzenle…", "text")
        self.keys_btn.clicked.connect(self._edit_keys)
        hrow.addWidget(self.keys_btn)
        hrow.addStretch(1)
        v.addLayout(hrow)
        hrow = QHBoxLayout()
        self.hotkey_btn = push_button(" GNOME kısayollarını kur", "settings")
        self.hotkey_btn.clicked.connect(self._install_hotkeys)
        self.hotkey_state = QLabel("")
        self.hotkey_state.setProperty("dim", True)
        hrow.addWidget(self.hotkey_btn)
        hrow.addWidget(self.hotkey_state, 1)
        v.addLayout(hrow)

        brow = QHBoxLayout()
        brow.addStretch(1)
        cancel = QPushButton("İptal")
        cancel.clicked.connect(self.reject)
        ok = push_button(" Tamam", "check", accent=True)
        ok.clicked.connect(self._apply)
        brow.addWidget(cancel)
        brow.addWidget(ok)
        v.addLayout(brow)

        self._load_profiles()
        self._load()
        self._refresh_hotkey_state()
        self.adjustSize()

    # ------------------------------------------------------------------ profiller
    def _load_profiles(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        cur = self.settings.get("profile", DEFAULT_PROFILE)
        for name in self.settings.profile_names():
            self.profile_combo.addItem(name)
        i = self.profile_combo.findText(cur)
        self.profile_combo.setCurrentIndex(max(0, i))
        self.profile_combo.blockSignals(False)
        is_def = self.profile_combo.currentText() == DEFAULT_PROFILE
        self.profile_del_btn.setEnabled(not is_def)
        self.profile_hint.setText(
            "Varsayılan fabrika ayarlarıdır. Diğer profiller kayıtlı ayar kümesidir; seçince tüm ayarlar profilden gelir."
            if is_def else
            f"'{self.profile_combo.currentText()}' profili etkin — değişiklikler bu profile kaydedilir."
        )

    def _profile_selected(self, _i):
        name = self.profile_combo.currentText()
        if name == self.settings.get("profile"):
            return
        if self.settings.select_profile(name):
            self._load()
            self._load_profiles()
        else:
            self._load_profiles()

    def _profile_new(self):
        name, ok = QInputDialog.getText(self, "Yeni profil", "Profil adı:")
        name = (name or "").strip()
        if not ok or not name:
            return
        if name == DEFAULT_PROFILE:
            QMessageBox.information(self, "Profil", "'Varsayılan' ayrılmış bir addır.")
            return
        if name in self.settings.get("profiles", {}):
            if QMessageBox.question(self, "Profil", f"'{name}' zaten var. Üzerine yazılsın mı?") \
                    != QMessageBox.StandardButton.Yes:
                return
        self._collect()
        self.settings.save_profile(name)
        self._load_profiles()
        self._load()
        self.profile_hint.setText(f"'{name}' profili kaydedildi ({len(self.settings.get('profiles', {}))} profil).")

    def _profile_save(self):
        name = self.profile_combo.currentText()
        if name == DEFAULT_PROFILE:
            QMessageBox.information(
                self, "Profil",
                "Varsayılan profil fabrika ayarlarıdır. Değişiklikleri saklamak için 'Yeni…' ile bir "
                "profil oluşturun.")
            return
        self._collect()
        self.settings.save_profile(name)
        self._load_profiles()
        self.profile_hint.setText(f"'{name}' profiline kaydedildi.")

    def _profile_delete(self):
        name = self.profile_combo.currentText()
        if name == DEFAULT_PROFILE:
            return
        if QMessageBox.question(self, "Profili sil", f"'{name}' profili silinsin mi?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.settings.delete_profile(name)
        self._load_profiles()
        self._load()

    # ------------------------------------------------------------------ alanlar
    def _load(self):
        s = self.settings
        self.auto_save.setChecked(bool(s["auto_save"]))
        self.name_prefix.setText(str(s.get("name_prefix", "") or ""))
        self.silent_capture.setChecked(s.get("silent_capture", True) is not False)
        self.snips_dir.setText(str(s["snips_dir"]))
        self.videos_dir.setText(str(s["videos_dir"]))
        for e in (self.snips_dir, self.videos_dir):      # uzun yolda baştan göster + tam yol ipucu
            e.setCursorPosition(0)
            e.setToolTip(str(e.text()))
        self.html_url.setChecked(bool(s["html_add_url"]))
        self.copy_clip.setChecked(bool(s["copy_to_clipboard"]))
        i = self.fps.findData(int(s["video_fps"]))
        self.fps.setCurrentIndex(max(0, i))
        vf = self.vfmt.findData(s.get("video_format", "mp4"))
        self.vfmt.setCurrentIndex(max(0, vf))
        mic_on, sys_on = audio_flags(s)
        src = str(s.get("audio_source", "") or "")
        if src not in AUDIO_SOURCES:
            src = "both" if (mic_on and sys_on) else ("mic" if mic_on else ("system" if sys_on else "none"))
        self.audio_src.setCurrentIndex(max(0, self.audio_src.findData(src)))
        j = self.ocr_lang.findData(s["ocr_lang"])
        self.ocr_lang.setCurrentIndex(max(0, j))
        self.tray.setChecked(bool(s["tray"]))
        mode = str(s.get("color_mode", "") or "")
        if mode not in ("live", "stream", "gnome", "loupe"):
            mode = "gnome" if s.get("color_native", True) else "loupe"
        self.color_mode.setCurrentIndex(max(0, self.color_mode.findData(mode)))
        k = self.theme_combo.findData(s.get("theme", "auto"))
        self.theme_combo.setCurrentIndex(max(0, k))

    def _collect(self):
        """Pencere alanlarını ayarlara yazar (kaydetmeden)."""
        s = self.settings
        s["auto_save"] = self.auto_save.isChecked()
        s["name_prefix"] = self.name_prefix.text().strip()
        s["silent_capture"] = self.silent_capture.isChecked()
        s["snips_dir"] = self.snips_dir.text().strip() or s["snips_dir"]
        s["videos_dir"] = self.videos_dir.text().strip() or s["videos_dir"]
        s["html_add_url"] = self.html_url.isChecked()
        s["copy_to_clipboard"] = self.copy_clip.isChecked()
        s["video_fps"] = int(self.fps.currentData())
        s["video_format"] = self.vfmt.currentData()
        src = str(self.audio_src.currentData() or "system")
        s["audio_source"] = src
        s["mic_default"] = src in ("mic", "both")       # eski anahtar: kayıt çubuğu mikrofon düğmesi için
        s["ocr_lang"] = self.ocr_lang.currentData()
        s["tray"] = self.tray.isChecked()
        s["color_mode"] = self.color_mode.currentData()
        s["color_native"] = s["color_mode"] != "loupe"
        s["theme"] = self.theme_combo.currentData()

    def _browse(self, line: QLineEdit):
        d = QFileDialog.getExistingDirectory(self, "Klasör seç", line.text())
        if d:
            line.setText(d)

    def _edit_keys(self):
        from . import shortcuts_ui
        if shortcuts_ui.open_dialog(self.settings, self) == QDialog.DialogCode.Accepted:
            self._keys_changed = True
            self._refresh_keys_info()
            self._refresh_hotkey_state()

    def _refresh_keys_info(self):
        from . import shortcuts
        cur = shortcuts.current(self.settings)
        parts = [f"{hotkeys.pretty(cur.get(sid, ''))} {label}" for sid, label in (
            ("sys_snip", "ekran alıntısı"), ("sys_video", "video"), ("sys_color", "renk seçici"))]
        self.keys_info.setText("Sistem kısayolları:  " + " · ".join(parts))

    def _install_hotkeys(self):
        res = hotkeys.install(self.settings)
        self._refresh_hotkey_state()
        if res.get("errors"):
            self.hotkey_state.setText("Bazı kısayollar kurulamadı: " + "; ".join(res["errors"])[:120])
        elif res.get("off"):
            self.hotkey_state.setText("Kuruldu (kapalı olanlar atlandı).")
        else:
            self.hotkey_state.setText("Kısayollar kuruldu.")

    def _refresh_hotkey_state(self):
        st = hotkeys.status(self.settings)
        n = sum(1 for v in st.values() if v)
        self.hotkey_state.setText(f"{n}/{len(st)} GNOME kısayolu kurulu")
        self._refresh_keys_info()

    def _apply(self):
        self._collect()
        self.settings.update_active_profile()
        self.settings.save()
        self.accept()
