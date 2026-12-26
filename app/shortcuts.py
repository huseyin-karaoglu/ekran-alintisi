"""Uygulama içi klavye kısayolları: gruplar, varsayılanlar ve ayara bağlı çözümleme.

Kısayollar `settings["keys"]` sözlüğünde tutulur: {kısayol kimliği: Qt tuş dizisi}
(ör. "save": "Ctrl+S"). Boş/eksik değer varsayılana düşer; "" (boş dize) o eylemin
kısayolunu kapatır.
"""
from __future__ import annotations

# (grup kimliği, görünen ad, [(kısayol kimliği, eylem adı, varsayılan tuş dizisi), ...])
GROUPS: list[tuple[str, str, list[tuple[str, str, str]]]] = [
    ("edit", "Düzenleyici", [
        ("copy", "Kopyala", "Ctrl+C"),
        ("save", "Kaydet", "Ctrl+S"),
        ("save_as", "Farklı kaydet", "Ctrl+Shift+S"),
        ("undo", "Geri al", "Ctrl+Z"),
        ("redo", "Yinele", "Ctrl+Y"),
        ("redo_alt", "Yinele (alternatif)", "Ctrl+Shift+Z"),
        ("new_snip", "Aynı modda yeni alıntı", "Alt+N"),
        ("fit", "Pencereye sığdır", "Ctrl+0"),
        ("zoom_100", "Gerçek boyut (%100)", "Ctrl+1"),
        ("zoom_in", "Yakınlaştır", "Ctrl+="),
        ("zoom_out", "Uzaklaştır", "Ctrl+-"),
        ("delete", "Seçileni sil", "Delete"),
        ("escape", "Kırpmayı iptal / seçimi bırak", "Esc"),
        ("shortcuts_help", "Kısayollar penceresi", "F1"),
    ]),
    ("video", "Video oynatıcı", [
        ("v_play", "Oynat / duraklat", "Space"),
        ("v_mute", "Sessize al / aç", "M"),
        ("v_gif", "GIF olarak kaydet", "Ctrl+G"),
        ("v_save_as", "Farklı biçimde kaydet", "Ctrl+Shift+S"),
        ("v_left", "2 sn geri sar", "Left"),
        ("v_right", "2 sn ileri sar", "Right"),
        ("v_close", "Pencereyi kapat", "Escape"),
    ]),
    ("overlay", "Seçim katmanı", [
        ("o_quick", "Hızlı işaretlemeyi aç/kapat", "Ctrl+E"),
        ("o_mode", "Alıntı modunu değiştir", "Alt+M"),
        ("o_capture", "Hızlı işaretlemeyi yakala", "Ctrl+Enter"),
        ("o_save", "Hızlı işaretlemeyi kaydet", "Ctrl+S"),
        ("o_copy", "Hızlı işaretlemeyi kopyala", "Ctrl+C"),
        ("o_undo", "Hızlı işaretlemede geri al", "Ctrl+Z"),
        ("o_redo", "Hızlı işaretlemede yinele", "Ctrl+Y"),
    ]),
    # Sistem kısayolları: GNOME genel kısayolları (hotkeys.py gsettings'e yazar).
    # Qt'de Super tuşunun adı "Meta"dır.
    ("system", "Sistem (GNOME · Meta = Super tuşu)", [
        ("sys_snip", "Ekran alıntısı (tüm masaüstü)", "Meta+Shift+S"),
        ("sys_video", "Ekran kaydı (tüm masaüstü)", "Meta+Shift+R"),
        ("sys_color", "Renk seçici (tüm masaüstü)", "Meta+Shift+C"),
    ]),
]

# Aynı işi yapan alternatifler (redo/redo_alt) ve aynı tuşun farklı pencerelerdeki
# karşılıkları (Ctrl+C düzenleyicide kopyala, seçim katmanında hızlı kopyala) çakışma
# sayılmaz. Bir ailedeki kimlikler birbirleriyle çakışmaz; aile dışı biriyle çakışır.
_FAMILIES: list[set[str]] = [
    {"redo", "redo_alt", "o_redo"},
    {"copy", "o_copy"},
    {"save", "o_save"},
    {"save_as", "v_save_as"},
    {"undo", "o_undo"},
    {"escape", "v_close"},
]


def defaults() -> dict[str, str]:
    return {sid: seq for _, _, items in GROUPS for sid, _, seq in items}


def labels() -> dict[str, str]:
    return {sid: label for _, _, items in GROUPS for sid, label, _ in items}


def groups() -> list[tuple[str, str, list[tuple[str, str, str]]]]:
    return GROUPS


def group(gid: str) -> list[tuple[str, str, str]]:
    for g, _, items in GROUPS:
        if g == gid:
            return items
    return []


def current(settings) -> dict[str, str]:
    """Varsayılanlarla ayardaki değişiklikleri birleştirir (boş dizi = kısayol kapalı)."""
    out = defaults()
    user = settings.get("keys", {}) if settings is not None else {}
    if isinstance(user, dict):
        for k, v in user.items():
            if k in out:
                out[k] = "" if v is None else friendly(str(v))
    return out


def seq(settings, sid: str) -> str:
    """Tek kısayolun etkin tuş dizisi (boş dize → kapalı), normalize edilmiş."""
    user = settings.get("keys", {}) if settings is not None else {}
    if isinstance(user, dict) and sid in user:
        return "" if user[sid] is None else friendly(str(user[sid]))
    return friendly(defaults().get(sid, ""))


def friendly(seq_text: str) -> str:
    """Kısayol metnini tutarlı, okunur biçime getirir.

    Qt aynı tuşu bağlama göre farklı yazar (Return ↔ Enter, Del ↔ Delete). Gösterimde
    ve karşılaştırmada tek biçim: Enter, Delete, Esc, Space...
    """
    if not seq_text:
        return ""
    from PyQt6.QtGui import QKeySequence
    ks = QKeySequence(seq_text)
    if ks.isEmpty():
        return ""
    s = ks.toString(QKeySequence.SequenceFormat.PortableText)
    parts = s.split("+")
    key = parts[-1]
    key = {"Return": "Enter", "Del": "Delete", "Esc": "Esc", "Space": "Space"}.get(key, key)
    return "+".join(parts[:-1] + [key])


def matches(ev, seq_text: str) -> bool:
    """QKeyEvent, verilen tuş dizisiyle eşleşiyor mu (boş dizi → hep False)."""
    if not seq_text:
        return False
    from PyQt6.QtGui import QKeySequence
    try:
        pressed = QKeySequence(ev.keyCombination()).toString(
            QKeySequence.SequenceFormat.PortableText)
    except AttributeError:
        pressed = QKeySequence(int(ev.modifiers().value) | ev.key()).toString(
            QKeySequence.SequenceFormat.PortableText)
    return bool(pressed) and friendly(pressed) == friendly(seq_text)


def save(settings, values: dict[str, str]) -> None:
    """Değiştirilmiş değerleri ayara yazar; varsayılana eşit olanlar saklanmaz."""
    d = defaults()
    keys = dict(settings.get("keys", {}) or {})
    for sid, s in values.items():
        if sid not in d:
            continue
        s = friendly((s or "").strip())
        if s == friendly(d[sid]):
            keys.pop(sid, None)
        else:
            keys[sid] = s
    settings["keys"] = keys


def _family(sid: str) -> str:
    for fam in _FAMILIES:
        if sid in fam:
            return "|".join(sorted(fam))
    return sid


def conflicts(values: dict[str, str]) -> list[tuple[str, list[str]]]:
    """Aynı tuş dizisini kullanan, birbiriyle eşdeğer olmayan eylemler: [(dizi, [ad])]."""
    seen: dict[str, list[str]] = {}
    order: list[str] = []
    for _gid, _gname, items in GROUPS:
        for sid, _label, _ in items:
            s = friendly((values.get(sid) or "").strip())
            if not s:
                continue
            key = s.lower()
            if key not in seen:
                seen[key] = []
                order.append(key)
            seen[key].append(sid)
    lab = labels()
    out: list[tuple[str, list[str]]] = []
    for k in order:
        sids = seen[k]
        if len(sids) > 1 and len({_family(x) for x in sids}) > 1:
            out.append((k, [lab.get(x, x) for x in sids]))
    return out
