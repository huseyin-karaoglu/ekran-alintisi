"""Paylaşılan menüler: "Yeni" (yakalama) ve "Ekran kaydı" menüleri.

Ana pencere, düzenleyici ve sistem tepsisi aynı menü yapısını kullanır; böylece
bir yerde eklenen yakalama türü her yerde görünür. Seçili gecikme/profil öğeleri
onay işaretiyle (✓) gösterilir; menüler açılmadan önce tazelenir.
"""
from __future__ import annotations

from PyQt6.QtWidgets import QMenu

from . import icons, theme
from .config import DELAY_VALUES


def _mark_selected(act, on: bool, base_icon: str) -> None:
    """Seçili öğeyi TEK bir işaretle belli eder: satırın ikon sütununda vurgu renkli ✓ + kalın yazı.

    Neden checkable DEĞİL? QMenu'nün kendi onay kutusu (setCheckable) ikonlu satırlarda
    çizilmiyor; tepsi DBusMenu üzerinden GNOME'a gittiğinde ise ayrı bir onay kutusu olarak
    geliyor ve tıklamada eski seçenekle birlikte İKİ tik görünüyordu. Bu yüzden eylem
    checkable yapılmaz; seçim yalnızca ikon + kalın yazıyla gösterilir (tek tik).
    """
    f = act.font()
    f.setBold(on)
    act.setFont(f)
    act.setIcon(icons.icon("check" if on else base_icon, theme.ACCENT if on else theme.ICON))


def fill_app_menu(menu: QMenu, controller, kind: str = "snip") -> None:
    """Açık uygulama pencerelerini menüye doldurur (menü her açılışta tazelenir).

    kind="snip": seçilen uygulamanın penceresinin tamamı alıntılanır (controller.run_app_snip).
    kind="video": seçilen uygulamanın penceresinin tamamı kaydedilir (controller.run_app_video).
    Pencere = uygulamanın tamamı; uygulama içi paneller listelenmez (gnomewindows.app_windows).
    """
    from . import gnomewindows
    menu.clear()
    try:
        items = gnomewindows.app_windows()
    except Exception:  # noqa: BLE001
        items = []
    if not items:
        empty = menu.addAction(icons.icon("window"), "Açık uygulama penceresi bulunamadı")
        empty.setEnabled(False)
        return
    for it in items:
        label = gnomewindows.app_label(it)
        key = gnomewindows.app_key(it)
        act = menu.addAction(icons.icon("video" if kind == "video" else "window"), label)
        act.setToolTip(f"{it.get('cls') or '—'} · {int(it['w'])}×{int(it['h'])}")
        if kind == "video":
            act.triggered.connect(lambda _=False, k=key: controller.run_app_video(k))
        else:
            act.triggered.connect(lambda _=False, k=key: controller.run_app_snip(k))


def build_app_menu(controller, kind: str = "snip", parent=None) -> QMenu:
    """Uygulama listesi alt menüsü: açık uygulamalardan birini doğrudan seçip alıntı/kayıt yap."""
    title = "Uygulama seç ve kaydet" if kind == "video" else "Uygulamadan alıntı"
    m = QMenu(title, parent)
    m.setIcon(icons.icon("video" if kind == "video" else "window"))
    m.aboutToShow.connect(lambda: fill_app_menu(m, controller, kind))
    return m


def build_video_menu(controller, parent=None) -> QMenu:
    """Ekran kaydı türü seçimi: Dikdörtgen bölge · Pencere · Tam ekran · Uygulama seç."""
    m = QMenu("Ekran kaydı", parent)
    m.setIcon(icons.icon("video"))
    m.addAction(icons.icon("rect"), "Dikdörtgen bölge seç ve kaydet",
                lambda: controller.run_video(mode="rect"))
    m.addAction(icons.icon("window"), "Pencere seç ve kaydet",
                lambda: controller.run_video(mode="window"))
    m.addAction(icons.icon("full"), "Tam ekranı kaydet",
                lambda: controller.run_video(mode="full"))
    m.addSeparator()
    m.addMenu(build_app_menu(controller, "video", m))
    return m


def populate_delay_actions(menu: QMenu, controller, settings, label_fmt="{}") -> dict:
    """Gecikme seçeneklerini ekler; seçili olan ✓ ikonu + kalın yazıyla belli olur.

    Döndürür: {saniye: QAction} — çağıran, seçim değişince işaretleri menüyü yeniden
    kurmadan yerinde güncelleyebilir (tepsi DBusMenu'si anında güncellenir)."""
    cur = int(settings.get("delay", 0) or 0)
    acts = {}
    for d in DELAY_VALUES:
        act = menu.addAction(label_fmt.format("Kapalı" if d == 0 else f"{d} saniye"))
        _mark_selected(act, d == cur, "timer")
        act.triggered.connect(lambda _=False, dd=d: controller.set_delay(dd))
        acts[d] = act
    return acts


def populate_profile_actions(menu: QMenu, controller, settings, label_fmt="{}") -> dict:
    """Profil seçeneklerini ekler; seçili olan ✓ ikonu + kalın yazıyla belli olur.

    Döndürür: {ad: QAction} — işaretler menü yeniden kurulmadan yerinde güncellenebilir."""
    cur = settings.get("profile", "")
    acts = {}
    for name in settings.profile_names():
        act = menu.addAction(label_fmt.format(name))
        _mark_selected(act, name == cur, "profile")
        act.triggered.connect(lambda _=False, n=name: controller.select_profile(n))
        acts[name] = act
    return acts


def populate_new_menu(m: QMenu, controller, settings, *, include_delay: bool = True) -> None:
    m.addAction(icons.icon("rect"), "Dikdörtgen alıntı", lambda: controller.run_snip(mode="rect"))
    m.addAction(icons.icon("freeform"), "Serbest biçimli alıntı", lambda: controller.run_snip(mode="freeform"))
    m.addAction(icons.icon("window"), "Pencere alıntısı", lambda: controller.run_snip(mode="window"))
    m.addAction(icons.icon("full"), "Tam ekran alıntısı", lambda: controller.run_snip(mode="full"))
    m.addSeparator()
    m.addMenu(build_app_menu(controller, "snip", m))
    m.addSeparator()
    m.addMenu(build_video_menu(controller, m))
    m.addAction(icons.icon("eyedropper"), "Renk seçici", lambda: controller.run_color())
    if include_delay:
        m.addSeparator()
        dm = m.addMenu(icons.icon("timer"), "Gecikme")
        populate_delay_actions(dm, controller, settings)


def build_new_menu(controller, settings, parent=None, *, include_delay: bool = True) -> QMenu:
    """Yeni yakalama menüsü: tüm alıntı türleri + ekran kaydı + renk seçici (+ gecikme)."""
    m = QMenu(parent)
    populate_new_menu(m, controller, settings, include_delay=include_delay)
    return m


def apply_new_button(btn, controller, settings, *, include_delay: bool = True):
    """Bir düğmeyi "Yeni" açılır menüsüne bağlar (tıklayınca menü açılır).

    Menü, her açılışta yeniden doldurulur; böylece seçili gecikme/profil işareti güncel kalır."""
    from PyQt6.QtWidgets import QToolButton

    menu = QMenu(btn)
    populate_new_menu(menu, controller, settings, include_delay=include_delay)

    def _refresh():
        menu.clear()
        populate_new_menu(menu, controller, settings, include_delay=include_delay)

    menu.aboutToShow.connect(_refresh)
    btn.setMenu(menu)
    if isinstance(btn, QToolButton):
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    # QPushButton menüsü tıklanınca açılır (setPopupMode yok) — ikisi de "diğer menüler gibi" davranır
    return menu
