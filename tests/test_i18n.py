"""Çeviriler: arayüzde görünen her metnin İngilizcesi var mı?"""

import ast
import re
import string
from pathlib import Path

import pytest

from xyrox_voice import controller, i18n, ui
from xyrox_voice.params import PARAM_SPECS, format_param
from xyrox_voice.presets import BUILTIN_PRESETS, CATEGORIES
from xyrox_voice.processor import QUALITY_MODES

PACKAGE = Path(ui.__file__).parent
SOURCES = [*PACKAGE.glob("*.py"), PACKAGE.parent / "main.py"]
LETTER = re.compile(r"[^\W\d_]")


@pytest.fixture(autouse=True)
def restore_language():
    yield
    i18n.set_language("tr")


def python_strings() -> set[str]:
    """Python kodunda _("...") ile sarılmış sabit metinler."""
    found = set()
    for source in SOURCES:
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in ("_", "tr") and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)):
                found.add(node.args[0].value)
    return found


def web_strings() -> set[str]:
    page, script = ("".join(f.read_text(encoding="utf-8") for f in (PACKAGE / "web").glob(kind))
                    for kind in ("*.html", "*.js"))
    return (set(re.findall(r'data-(?:t|ph)="([^"]+)"', page))
            | set(re.findall(r'\b(?:t|fill)\("([^"]+)"', script)))


def dynamic_strings() -> set[str]:
    """Değişken üzerinden çevrilen metinler (kaynakta aranarak bulunamaz)."""
    texts = {*CATEGORIES, *controller.HOTKEY_NAMES.values()}
    texts |= {title for title, _names in controller.SECTIONS}
    texts |= {label for label, *_rest in QUALITY_MODES.values()}
    texts |= {spec[3] for spec in PARAM_SPECS.values()}
    for preset in BUILTIN_PRESETS.values():
        texts |= {preset.name, preset.desc}
    return texts


def fields(text: str) -> set[str]:
    return {name for _lit, name, _spec, _conv in string.Formatter().parse(text) if name}


def test_every_string_has_english_translation():
    texts = python_strings() | web_strings() | dynamic_strings()
    assert len(texts) > 150
    missing = sorted(t for t in texts - set(i18n.EN) if LETTER.search(t))
    assert not missing, f"İngilizce çevirisi eksik: {missing}"


def test_no_leftover_translations():
    used = python_strings() | web_strings() | dynamic_strings()
    assert not sorted(set(i18n.EN) - used)


@pytest.mark.parametrize("name", ["index.html", "tray.html"])
def test_page_has_no_untranslated_text(name):
    """Sayfadaki Türkçe metin mutlaka data-t üzerinden gelir."""
    page = (PACKAGE / "web" / name).read_text(encoding="utf-8")
    body = page[page.index("<body"):]
    assert {t.strip() for t in re.findall(r">([^<>]+)<", body) if t.strip()} == set()


def test_placeholders_match_in_translations():
    for source, translated in i18n.EN.items():
        assert fields(source) == fields(translated), source


def test_no_empty_translations():
    assert all(value.strip() for value in i18n.EN.values())


def test_tr_switches_language_and_falls_back():
    assert i18n.tr("Başlat") == "Başlat"
    assert i18n.set_language("en") == "en"
    assert i18n.tr("Başlat") == "Start"
    assert i18n.tr("çevirisi olmayan metin") == "çevirisi olmayan metin"
    assert i18n.set_language("xx") == "tr"
    assert i18n.get_language() == "tr"


def test_format_param_follows_language():
    assert format_param("whisper", 0) == "Kapalı"
    i18n.set_language("en")
    assert format_param("whisper", 0) == "Off"
    assert format_param("pitch", 3) == "+3.0 st"


def test_sections_cover_every_parameter_once():
    assert sorted(n for _t, names in controller.SECTIONS for n in names) == sorted(PARAM_SPECS)
