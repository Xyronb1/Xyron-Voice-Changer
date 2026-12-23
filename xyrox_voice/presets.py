"""Hazır ses profilleri ve kullanıcı profillerinin saklanması."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .i18n import tr
from .params import VoiceParams

CATEGORIES = ("Kadın", "Erkek", "Çocuk", "Karakter", "Efekt", "Benim")
OWN_CATEGORY = "Benim"


@dataclass(frozen=True)
class Preset:
    key: str
    name: str
    category: str
    desc: str
    params: VoiceParams = field(default_factory=VoiceParams)
    builtin: bool = True


def _p(voice: str = "", **values: float) -> VoiceParams:
    return VoiceParams.from_dict({"voice": voice, **values})


# Kimlik (kadın/erkek/çocuk) tamamen `voice`'tan gelir; EQ ve dinamik sadece cilasıdır.
_BUILTIN: list[Preset] = [
    # ------------------------------------------------------------- Kadın
    Preset("f_natural", "Doğal Kadın", "Kadın", "Günlük konuşan, sıcak ve sıradan bir kadın",
           _p("dogal_kadin", hpf=90, presence=1.0)),
    Preset("f_young", "Genç Kız", "Kadın", "Yirmilerinde, hareketli ve parlak",
           _p("genc_kadin", intonation=1.15, hpf=110, presence=1.0, air=0.5)),
    Preset("f_mature", "Olgun Kadın", "Kadın", "Tok, sakin ve güven veren",
           _p("olgun_kadin", hpf=80, bass=1.0)),
    Preset("f_velvet", "Kadife", "Kadın", "Yakın mikrofonda yumuşacık bir gece sesi",
           _p("kadife_kadin", intonation=0.9, hpf=80, bass=1.5, body=1.0, presence=-1.0, comp=0.55)),
    Preset("f_announcer", "Spiker Kadın", "Kadın", "Net, ölçülü, yayına hazır",
           _p("spiker_kadin", hpf=100, presence=2.5, air=1.0, comp=0.65)),
    Preset("f_whisper", "Kadın Fısıltısı", "Kadın", "Ses telleri kapalı, gerçek fısıltı",
           _p("dogal_kadin", whisper=1, hpf=150, presence=1.0, comp=0.6, volume=2.0)),
    # ------------------------------------------------------------- Erkek
    Preset("m_natural", "Doğal Erkek", "Erkek", "Günlük konuşan sıradan bir adam",
           _p("dogal_erkek", hpf=70, presence=1.0)),
    Preset("m_young", "Genç Erkek", "Erkek", "Yirmilerinde, enerjik ve açık",
           _p("genc_erkek", intonation=1.1, hpf=85, presence=1.0)),
    Preset("m_deep", "Kalın Erkek", "Erkek", "Göğüsten gelen dolgun bariton",
           _p("kalin_erkek", hpf=55, bass=2.0, presence=1.0, comp=0.5)),
    Preset("m_bass", "Derin Bas", "Erkek", "Yerden gelen, çok kalın bir ses",
           _p("bas_erkek", intonation=0.9, hpf=45, bass=2.5, presence=1.5, comp=0.55)),
    Preset("m_radio", "Radyo DJ", "Erkek", "Gece yayını: yakın, sıcak, sıkı",
           _p("radyo_erkek", hpf=55, bass=3.0, presence=2.5, air=1.5, comp=0.8, volume=2.0)),
    Preset("m_trailer", "Fragman Sesi", "Erkek", "Sinema fragmanı anlatıcısı",
           _p("bas_erkek", pitch=-1.5, size=-0.05, intonation=0.8, hpf=40, bass=4.0, presence=2.0,
              comp=0.75, reverb=0.16, room=0.75, volume=-4.0)),
    Preset("m_old", "Yaşlı Adam", "Erkek", "Hafif titreyen, yorgun bir dede",
           _p("yasli_erkek", vibrato=0.35, vibrato_rate=5.2, hpf=120, lpf=9000, body=-1.0)),
    # ------------------------------------------------------------- Çocuk
    Preset("k_girl", "Küçük Kız", "Çocuk", "Altı yedi yaşlarında bir kız",
           _p("kiz_cocuk", intonation=1.2, hpf=150)),
    Preset("k_boy", "Küçük Oğlan", "Çocuk", "Okul bahçesinden bir oğlan",
           _p("erkek_cocuk", intonation=1.15, hpf=140)),
    Preset("k_toddler", "Minik", "Çocuk", "Yeni konuşmaya başlamış",
           _p("minik", intonation=1.25, hpf=180)),
    Preset("k_teen", "Ergen", "Çocuk", "Sesi yeni çatallanan on dört yaş",
           _p("ergen", intonation=1.1, hpf=100, presence=0.5)),
    # ------------------------------------------------------------- Karakter
    Preset("c_anime", "Anime Kızı", "Karakter", "Abartılı, tatlı ve çok canlı",
           _p("anime", intonation=1.45, hpf=150, presence=1.5, air=1.0)),
    Preset("c_ai", "Asistan", "Karakter", "Kusursuz sakin, hafif cam gibi",
           _p("asistan", intonation=0.55, hpf=120, presence=2.0, air=2.0, chorus=0.18, comp=0.6,
              volume=-4.0, reverb=0.08, room=0.3)),
    Preset("c_robot", "Robot", "Karakter", "Tek perdede konuşan metal kutu",
           _p("robot", intonation=0, hpf=140, presence=3.0, phaser=0.35, chorus=0.35, bitcrush=11,
              comp=0.6, volume=2.0)),
    Preset("c_demon", "Şeytan", "Karakter", "Boğazdan gelen, karanlık ve yanık",
           _p("iblis", intonation=0.85, hpf=40, bass=3.0, drive=8.0, chorus=0.15, reverb=0.22,
              room=0.65, comp=0.7, volume=-5.0)),
    Preset("c_giant", "Dev", "Karakter", "Mağara ağzından konuşan devasa yaratık",
           _p("dev", intonation=0.8, hpf=35, bass=3.0, body=1.0, reverb=0.28, room=0.85, comp=0.6, volume=-5.0)),
    Preset("c_dark_lord", "Karanlık Lord", "Karakter", "Maskenin ardından gelen otorite",
           _p("lord", intonation=0.75, hpf=70, lpf=5200, bass=2.5, drive=3.0, chorus=0.12, comp=0.75,
              reverb=0.12, room=0.45, volume=-4.0)),
    Preset("c_alien", "Uzaylı", "Karakter", "İnsana benzeyen ama insan olmayan",
           _p("uzayli", intonation=1.5, hpf=120, phaser=0.5, chorus=0.25, vibrato=0.5,
              vibrato_rate=3.0)),
    Preset("c_ghost", "Hayalet", "Karakter", "Uzak, soluk ve nefesten ibaret",
           _p("kadife_kadin", whisper=1, hpf=200, phaser=0.3, delay=0.3, delay_time=0.32,
              delay_feedback=0.35, reverb=0.5, room=0.9, volume=1.0)),
    Preset("c_chipmunk", "Sincap", "Karakter", "Helyum balonu yutmuş gibi",
           _p("sincap", intonation=1.2, hpf=220)),
    Preset("c_hacker", "Kimliksiz", "Karakter", "Röportajlardaki gizli tanık",
           _p("lord", pitch=-1, intonation=0.5, hpf=150, lpf=4800, bitcrush=9, drive=5.0,
              chorus=0.2, comp=0.7, volume=2.0)),
    # ------------------------------------------------------------- Efekt (kendi sesin)
    Preset("m_clean", "Kendi Sesim", "Efekt", "Dönüştürme yok; sadece stüdyo cilası, en düşük gecikme",
           _p(hpf=75, bass=1.0, body=-1.0, presence=2.0, air=1.5, comp=0.55)),
    Preset("e_phone", "Telefon", "Efekt", "Eski sabit hat",
           _p(hpf=400, lpf=3400, drive=5.0, presence=4.0, comp=0.7)),
    Preset("e_radio", "Telsiz", "Efekt", "Cızırtılı ve sıkışık saha telsizi",
           _p(hpf=500, lpf=3000, drive=12.0, bitcrush=9, presence=5.0, comp=0.8)),
    Preset("e_megaphone", "Megafon", "Efekt", "Sokakta bağıran sert megafon",
           _p(hpf=600, lpf=4200, drive=14.0, presence=6.0, comp=0.8)),
    Preset("e_cave", "Mağara", "Efekt", "Taş duvarlardan dönen yankı",
           _p(delay=0.35, delay_time=0.28, delay_feedback=0.35, reverb=0.45, room=0.9, comp=0.5)),
    Preset("e_hall", "Konser Salonu", "Efekt", "Geniş ve görkemli bir salon",
           _p(reverb=0.4, room=0.8, presence=1.0, comp=0.5)),
    Preset("e_underwater", "Su Altı", "Efekt", "Suyun altından gelen boğuk ses",
           _p(lpf=1000, chorus=0.6, phaser=0.4, bass=3.0, comp=0.5)),
    Preset("e_old_radio", "Eski Radyo", "Efekt", "1940'lardan bir yayın",
           _p(hpf=300, lpf=4500, bitcrush=10, drive=6.0, presence=3.0, comp=0.7)),
]

BUILTIN_PRESETS: dict[str, Preset] = {p.key: p for p in _BUILTIN}
DEFAULT_PRESET_KEY = "f_natural"
# 1.x sürümündeki anahtarlar: kayıtlı ayar ve CLI komutları çalışmaya devam etsin.
RENAMED_PRESETS = {"f_girl": "k_girl", "c_child": "k_boy", "f_anime": "c_anime",
                   "m_from_female": "m_natural", "c_cyborg": "c_robot", "c_monster": "c_demon",
                   "c_static_deep": "c_hacker", "e_choir": "e_hall"}


def slugify(name: str) -> str:
    table = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    slug = re.sub(r"[^a-z0-9]+", "_", name.translate(table).lower()).strip("_")
    return slug or "profil"


class PresetStore:
    """Kullanıcı profillerini JSON dosyasında tutar; hazır profillerle birleştirir."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.user: dict[str, Preset] = {}
        self.load_error: str | None = None
        self.load()

    def load(self) -> None:
        self.user = {}
        self.load_error = None
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for item in raw.get("presets", []):
                preset = self._from_json(item)
                if preset:
                    self.user[preset.key] = preset
        except (OSError, ValueError, AttributeError) as exc:
            self.load_error = tr("Kullanıcı profilleri okunamadı: {error}").format(error=exc)

    @staticmethod
    def _from_json(item: Any) -> Preset | None:
        if not isinstance(item, dict) or not item.get("name"):
            return None
        name = str(item["name"])[:40]
        key = "u_" + slugify(str(item.get("key", name)).removeprefix("u_"))
        return Preset(key=key, name=name, category=OWN_CATEGORY,
                      desc=str(item.get("desc", "Kendi kaydettiğin profil"))[:80],
                      params=VoiceParams.from_dict(item.get("params")), builtin=False)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 2, "presets": [
            {"key": p.key, "name": p.name, "desc": p.desc,
             "params": p.params.to_dict()} for p in self.user.values()]}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)  # yarım yazılmış dosya kalmasın

    def add(self, name: str, params: VoiceParams, desc: str = "") -> Preset:
        name = name.strip()[:40] or "Profilim"
        preset = Preset(key="u_" + slugify(name), name=name, category=OWN_CATEGORY,
                        desc=desc or "Kendi kaydettiğin profil", params=params, builtin=False)
        self.user[preset.key] = preset
        self.save()
        return preset

    def delete(self, key: str) -> bool:
        if key in self.user:
            del self.user[key]
            self.save()
            return True
        return False

    def all(self) -> dict[str, Preset]:
        merged = dict(BUILTIN_PRESETS)
        merged.update(self.user)
        return merged

    def get(self, key: str) -> Preset | None:
        presets = self.all()
        return presets.get(key) or presets.get(RENAMED_PRESETS.get(key, ""))
