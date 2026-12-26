"""Çok dilli arayüz. Kaynak dil Türkçe'dir; metnin kendisi çeviri anahtarıdır.

Yeni dil eklemek için: LANGUAGES'e kodu ekle ve TRANSLATIONS'a o kodla bir sözlük koy.
Çevirisi olmayan metin Türkçe gösterilir (uygulama asla çökmez).
"""

from __future__ import annotations

import locale
import os
import sys

LANGUAGES: dict[str, str] = {"tr": "Türkçe", "en": "English"}
DEFAULT_LANGUAGE = "tr"
FALLBACK_SYSTEM_LANGUAGE = "en"  # sistem dili desteklenmiyorsa (global kullanıcılar)
_LANG_TURKISH = 0x1F  # Windows LANGID birincil dil kodu

_current = DEFAULT_LANGUAGE

EN: dict[str, str] = {
    # ------------------------------------------------------------ sesler
    "Doğal Kadın": "Natural Female",
    "Günlük konuşan, sıcak ve sıradan bir kadın": "A warm, ordinary woman in everyday talk",
    "Genç Kız": "Young Woman",
    "Yirmilerinde, hareketli ve parlak": "In her twenties, lively and bright",
    "Olgun Kadın": "Mature Female",
    "Tok, sakin ve güven veren": "Full, calm and reassuring",
    "Kadife": "Velvet",
    "Yakın mikrofonda yumuşacık bir gece sesi": "A soft night voice, close to the microphone",
    "Spiker Kadın": "Female Announcer",
    "Net, ölçülü, yayına hazır": "Clear, measured, ready for air",
    "Kadın Fısıltısı": "Female Whisper",
    "Ses telleri kapalı, gerçek fısıltı": "Vocal cords off, a real whisper",
    "Doğal Erkek": "Natural Male",
    "Günlük konuşan sıradan bir adam": "An ordinary man in everyday talk",
    "Genç Erkek": "Young Male",
    "Yirmilerinde, enerjik ve açık": "In his twenties, energetic and open",
    "Kalın Erkek": "Deep Male",
    "Göğüsten gelen dolgun bariton": "A full baritone from the chest",
    "Derin Bas": "Deep Bass",
    "Yerden gelen, çok kalın bir ses": "A very deep voice from the ground up",
    "Radyo DJ": "Radio DJ",
    "Gece yayını: yakın, sıcak, sıkı": "Late-night show: close, warm, tight",
    "Fragman Sesi": "Trailer Voice",
    "Sinema fragmanı anlatıcısı": "The movie trailer narrator",
    "Yaşlı Adam": "Old Man",
    "Hafif titreyen, yorgun bir dede": "A tired grandfather with a slight tremble",
    "Küçük Kız": "Little Girl",
    "Altı yedi yaşlarında bir kız": "A girl of six or seven",
    "Küçük Oğlan": "Little Boy",
    "Okul bahçesinden bir oğlan": "A boy from the schoolyard",
    "Minik": "Toddler",
    "Yeni konuşmaya başlamış": "Only just learned to talk",
    "Ergen": "Teenager",
    "Sesi yeni çatallanan on dört yaş": "Fourteen, with a voice that just broke",
    "Anime Kızı": "Anime Girl",
    "Abartılı, tatlı ve çok canlı": "Exaggerated, sweet and full of life",
    "Asistan": "Assistant",
    "Kusursuz sakin, hafif cam gibi": "Perfectly calm, slightly glassy",
    "Robot": "Robot",
    "Tek perdede konuşan metal kutu": "A metal box speaking on one note",
    "Şeytan": "Demon",
    "Boğazdan gelen, karanlık ve yanık": "From the throat, dark and scorched",
    "Dev": "Giant",
    "Mağara ağzından konuşan devasa yaratık": "A huge creature speaking from a cave mouth",
    "Karanlık Lord": "Dark Lord",
    "Maskenin ardından gelen otorite": "Authority from behind a mask",
    "Uzaylı": "Alien",
    "İnsana benzeyen ama insan olmayan": "Like a human, but not one",
    "Hayalet": "Ghost",
    "Uzak, soluk ve nefesten ibaret": "Distant, pale and made of breath",
    "Sincap": "Chipmunk",
    "Helyum balonu yutmuş gibi": "As if on helium",
    "Kimliksiz": "Anonymous",
    "Röportajlardaki gizli tanık": "The hidden witness in an interview",
    "Kendi Sesim": "My Own Voice",
    "Dönüştürme yok; sadece stüdyo cilası, en düşük gecikme":
        "No conversion, just studio polish at the lowest delay",
    "Telefon": "Telephone",
    "Eski sabit hat": "An old landline",
    "Telsiz": "Walkie-Talkie",
    "Cızırtılı ve sıkışık saha telsizi": "A crackling, squeezed field radio",
    "Megafon": "Megaphone",
    "Sokakta bağıran sert megafon": "A harsh megaphone shouting in the street",
    "Mağara": "Cave",
    "Taş duvarlardan dönen yankı": "Echo bouncing off stone walls",
    "Konser Salonu": "Concert Hall",
    "Geniş ve görkemli bir salon": "A wide, grand hall",
    "Su Altı": "Underwater",
    "Suyun altından gelen boğuk ses": "A muffled voice from under the water",
    "Eski Radyo": "Old Radio",
    "1940'lardan bir yayın": "A broadcast from the 1940s",
    # ------------------------------------------------------------ arayüz, bildirimler, komut satırı
    "<- kulaklık": "<- headphones",
    "<- sanal kablo": "<- virtual cable",
    "<- önerilen mikrofon": "<- suggested microphone",
    "Alçak kesici": "Low cut",
    "Arayüz için Microsoft WebView2 gerekiyor. Açılan sayfadan “Evergreen” sürümünü kurup uygulamayı yeniden aç.":
        "The interface needs Microsoft WebView2. Install the “Evergreen” version from the page that just opened, then start the app again.",
    "Arayüz ve çıktı dili (varsayılan: kayıtlı ayar, yoksa sistem dili)":
        "Interface and output language (default: saved setting, else system language)",
    "Aygıt koptu, yeniden bağlanılıyor ({n}/{limit}).": "Device lost, reconnecting ({n}/{limit}).",
    "Aygıt listesi yenilendi.": "Device list refreshed.",
    "Aygıtları yenile": "Refresh devices",
    "Açık": "On",
    "Açık, {ms} ms gecikme, yük %{load}": "On, {ms} ms delay, {load}% load",
    "Bas": "Bass",
    "Bağlantı": "Connection",
    "Başlat": "Start",
    "Başlat / durdur": "Start / stop",
    "Beden": "Body size",
    "Bedeni geçersiz kıl (-0.3 dev, 0 olağan, 0.4 minik)":
        "Override the body size (-0.3 giant, 0 normal, 0.4 tiny)",
    "Benim": "Mine",
    "Bilgisayar yetişemiyor, daha yüksek gecikme seç.":
        "This computer can't keep up, choose a higher delay.",
    "Bilinmeyen profil: {key} (--list-presets ile bak)":
        "Unknown preset: {key} (see --list-presets)",
    "Bu adda bir ses yok.": "No voice by that name.",
    "Bulunamadı": "None found",
    "Dalgalanma": "Phaser",
    "Dengeli": "Balanced",
    "Dijital bozulma": "Bit crush",
    "Dikkat: karşı taraf şu an gerçek sesini duyuyor.":
        "Careful: the other side now hears your real voice.",
    "Discord’da ya da oyunda mikrofon olarak “CABLE Output” seç.":
        "In Discord or your game, pick “CABLE Output” as the microphone.",
    "Distorsiyon": "Distortion",
    "Dosya seç": "Choose file",
    "Durdur": "Stop",
    "Dönüştürme başarısız: {error}": "Conversion failed: {error}",
    "Dönüştürülüyor: {name}": "Converting: {name}",
    "Efekt": "Effect",
    "Eko": "Echo",
    "Eko süresi": "Echo time",
    "Eko tekrarı": "Echo repeats",
    "Ekran kartı geçen sefer yanıt vermedi; işlemciyle devam ediliyor.":
        "The graphics card stopped responding last time; using the processor instead.",
    "Ekran kartı kullanılamadı, işlemciye dönüldü: {error}":
        "The graphics card could not be used, back to the processor: {error}",
    "Ekran kartı yanıt vermedi, işlemciye geçiliyor: {error}":
        "The graphics card stopped responding, switching to the processor: {error}",
    "Ekran kartını kullan": "Use graphics card",
    "En az bir çıkış seç: sanal kablo veya kulaklık.":
        "Select at least one output: virtual cable or headphones.",
    "Erkek": "Male",
    "Fısıltı": "Whisper",
    "Gecikme ve kalite": "Delay and quality",
    "Deneysel, henüz yeterince denenmedi. Gecikmeyi düşürebilir ama bazı sürücülerde bilgisayarı dondurabilir; açmadan önce işlerini kaydet.":
        "Experimental and not properly tested yet. It can lower the delay, but with some drivers it may freeze the computer; save your work before turning it on.",
    "Girdi dosyası bulunamadı: {path}": "Input file not found: {path}",
    "Gövde": "Body",
    "Gürültü engelleme": "Noise blocking",
    "Güvenli": "Safe",
    "GİRDİ": "INPUT",
    "Ham ses": "Raw voice",
    "Hata olursa tam iz göster": "Show the full traceback on errors",
    "Hata: {error}": "Error: {error}",
    "Hazır profilleri listele": "List the built-in and saved voice presets",
    "Hızlı": "Fast",
    "Kadın": "Female",
    "Kapalı": "Off",
    "Kapat": "Close",
    "Karakter": "Character",
    "Kaydedilemedi: {error}": "Could not save: {error}",
    "Kaydet ve dinle": "Record and listen",
    "Kaydı dinlemek için bir kulaklık seç.": "Select headphones to listen to the recording.",
    "Kayıt çalınamadı: {error}": "Could not play the recording: {error}",
    "Kendimi duy": "Hear myself",
    "Kompresör": "Compressor",
    "Konuş: {seconds} saniye kaydediliyor.": "Speak now: recording {seconds} seconds.",
    "Koro": "Choir",
    "Kulaklık": "Headphones",
    "Kulaklık açılamadı: {error}": "Could not open the headphones: {error}",
    "Kullanıcı profilleri okunamadı: {error}": "Could not read user profiles: {error}",
    "Kur": "Install",
    "Kurulum başlatılamadı (izin verilmedi olabilir).":
        "Could not start the installer (permission may have been denied).",
    "Kısayol alınamadı (başka program kullanıyor): {keys}":
        "Hotkey unavailable (used by another program): {keys}",
    "Mikrofon": "Microphone",
    "Mikrofon susturuldu": "Microphone muted",
    "Netlik": "Clarity",
    "Oda boyutu": "Room size",
    "Otomatik": "Automatic",
    "Parlaklık": "Brightness",
    "Pencereyi aç": "Open window",
    "Perde": "Pitch",
    "Perdeyi geçersiz kıl (yarım ton)": "Override the pitch (semitones)",
    "Profil anahtarı (varsayılan f_natural)": "Preset key (default: f_natural)",
    "Sanal mikrofon": "Virtual microphone",
    "Ses": "Voice",
    "Ses ara": "Search voices",
    "Ses aygıtlarını listele": "List audio devices, grouped by audio system",
    "Ses aygıtının bağlantısı koptu. Aygıtları yenileyip tekrar başlat.":
        "The audio device was disconnected. Refresh the devices and start again.",
    "Ses başlatılamadı: {error}. Mikrofonu başka program kullanıyor olabilir; başka bir ses sistemi dene.":
        "Audio could not start: {error}. Another program may be using the microphone; try a different audio system.",
    "Ses dosyaları": "Audio files",
    "Ses dosyası dönüştür": "Convert an audio file",
    "Ses dosyasını işleyip WAV olarak kaydet":
        "Process an audio file and save the result as a 24-bit WAV",
    "Ses kütüphanesi yüklenemedi: {error}": "Audio library failed to load: {error}",
    "Ses modeli hâlâ yükleniyor, birkaç saniye sonra tekrar dene.":
        "The voice model is still loading, try again in a few seconds.",
    "Ses modeli yüklenemedi: {error}": "The voice model could not be loaded: {error}",
    "Ses modeli yükleniyor": "Loading the voice model",
    "Ses olarak kaydet": "Save as a voice",
    "Ses sistemi": "Audio system",
    "Ses sistemi yüklenemedi: {error}": "Audio system failed to load: {error}",
    "Sesine bir ad ver": "Name your voice",
    "Sesini gerçek zamanlı olarak başka bir insanın sesine dönüştürür":
        "Turns your voice into another person's voice in real time",
    "Sil": "Delete",
    "Silinsin mi?": "Really delete?",
    "Sustur": "Mute",
    "Sıfırla": "Reset",
    "Tamam: {seconds} sn ses '{name}' ile işlendi -> {dst}":
        "Done: processed {seconds} s of audio with '{name}' -> {dst}",
    "Titreme": "Vibrato",
    "Titreme hızı": "Vibrato rate",
    "Tiz kesici": "High cut",
    "Ton": "Tone",
    "Tonlama": "Intonation",
    "Uygulama başlatılamadı:\n\n{error}": "The application could not start:\n\n{error}",
    "VB-Cable kurulu değil: Discord ve oyunlar değişen sesini duyamaz.":
        "VB-Cable is not installed: Discord and games can't hear your new voice.",
    "Yankı": "Reverb",
    "Yok": "None",
    "Yükleniyor": "Loading",
    "{seconds} sn ses kaydedildi: {path}": "{seconds} s of audio saved: {path}",
    "ÇIKTI": "OUTPUT",
    "Çalınıyor: karşı taraf seni böyle duyuyor.": "Playing: this is how the other side hears you.",
    "Çift tıkla: başlangıç değerine dön": "Double-click to go back to the starting value",
    "Çocuk": "Child",
    "Çıkış": "Output",
    "Çıkış yap": "Quit",
    "Çıkış seviyesi": "Output level",
    "Çıkış yok: VB-Cable kur ya da “Kendimi duy”u aç.":
        "No output: install VB-Cable or turn on “Hear myself”.",
    "Önce Bağlantı bölümünden bir mikrofon seç.": "First pick a microphone under Connection.",
    "Önce başlat, sonra kaydet.": "Start first, then record.",
    "İşleme hatası: {error}": "Processing error: {error}",
    "“{name}” kaydedildi.": "“{name}” saved.",
    "“{name}” silindi.": "“{name}” deleted.",
}

TRANSLATIONS: dict[str, dict[str, str]] = {"en": EN}


def set_language(code: str) -> str:
    """Arayüz dilini ayarlar; bilinmeyen kodda varsayılana döner. Geçerli olan kodu döndürür."""
    global _current
    _current = code if code in LANGUAGES else DEFAULT_LANGUAGE
    return _current


def get_language() -> str:
    return _current


def detect_system_language() -> str:
    """İşletim sisteminin arayüz dilinden uygulama dilini seçer: Türkçe ise tr, değilse en."""
    if sys.platform == "win32":
        try:
            import ctypes
            langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "tr" if (langid & 0x3FF) == _LANG_TURKISH else FALLBACK_SYSTEM_LANGUAGE
        except (AttributeError, OSError):
            pass
    candidates = [os.environ.get(var, "") for var in ("LC_ALL", "LC_MESSAGES", "LANG")]
    try:
        candidates.append(locale.getlocale()[0] or "")
    except (ValueError, locale.Error):
        pass
    for value in candidates:
        if value:
            return "tr" if value.lower().startswith(("tr", "turkish")) else FALLBACK_SYSTEM_LANGUAGE
    return FALLBACK_SYSTEM_LANGUAGE


def resolve_language(saved: str | None) -> str:
    """Kayıtlı dil geçerliyse onu, değilse (ilk açılış) sistem dilini döndürür."""
    return saved if saved in LANGUAGES else detect_system_language()


def tr(text: str) -> str:
    """Metni geçerli dile çevirir; çevirisi yoksa metnin kendisini (Türkçe) döndürür."""
    if _current == DEFAULT_LANGUAGE:
        return text
    return TRANSLATIONS.get(_current, {}).get(text, text)
