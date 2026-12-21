"""Hafıza araçlarının ortak parçaları: yollar, konu kartları, tarih bulma, güvenli yazma.

Yalnız Python standart kütüphanesi.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import socket
import stat
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterator


# Hafıza klasörü ve dosya adları. Her çift (yeni, eski): eski adlar yalnız geriye uyumluluk içindir;
# eski düzendeki (Companion/Threads.md/Last-Session.md) vault'lar ayar değiştirmeden çalışmaya devam eder.
HAFIZA_KLASORU = "memory"
ESKI_KLASOR_SONEKI = "companion"  # eski düzen: adı "companion" ile biten klasör (büyük/küçük harf fark etmez)
KONU_ADLARI = ("Topics.md", "Threads.md")
OTURUM_ADLARI = ("Sessions.md", "Last-Session.md")
AKTIF_BASLIKLAR = ("## Active Topics", "## Active Threads")


def _hafiza_klasoru(vault: Path) -> Path:
    """Sıra: HAFIZA_MEMORY_DIR, eski HAFIZA_COMPANION, var olan memory/, tek *companion klasörü, memory."""
    for anahtar in ("HAFIZA_MEMORY_DIR", "HAFIZA_COMPANION"):
        ozel = os.environ.get(anahtar, "").strip()
        if ozel:
            return vault / ozel
    if (vault / HAFIZA_KLASORU).is_dir():
        return vault / HAFIZA_KLASORU
    if vault.is_dir():
        adaylar = sorted(
            p for p in vault.iterdir()
            if p.is_dir() and p.name.casefold().endswith(ESKI_KLASOR_SONEKI)
        )
        if len(adaylar) == 1:
            return adaylar[0]
    return vault / HAFIZA_KLASORU


def _dosya_sec(klasor: Path, adlar: tuple[str, str]) -> Path:
    """Yeni ad varsa onu, yoksa eski ad varsa onu, ikisi de yoksa yeni adı döndürür."""
    yeni, eski = adlar
    if not (klasor / yeni).exists() and (klasor / eski).exists():
        return klasor / eski
    return klasor / yeni


def _aile(ad: str) -> tuple[str, str]:
    """Dosya adının (yeni, eski) ad çiftini döndürür; bilinmeyen ad kendi başına kalır."""
    for adlar in (KONU_ADLARI, OTURUM_ADLARI):
        if ad in adlar:
            return adlar
    return (ad, ad)


def ad_esdegerleri(ad: str) -> tuple[str, ...]:
    """Bir dosya adı ve onun yeni/eski karşılığı (önce verilen ad). Ör. sınır ayarı anahtarları için."""
    return tuple(dict.fromkeys((ad, *_aile(ad))))


def _arsivler(adlar: tuple[str, str], ek: str) -> list[Path]:
    """Arşiv klasöründe iki ad ailesinin (yeni ve eski) dosyalarını sıralı döndürür."""
    if not ARSIV.is_dir():
        return []
    bulunan = {y for ad in adlar for y in ARSIV.glob(f"{Path(ad).stem}{ek}")}
    return sorted(bulunan)


def konu_arsivleri() -> list[Path]:
    """Konu kartı arşivleri: Topics-*.md ve eski düzendeki Threads-*.md."""
    return _arsivler(KONU_ADLARI, "-*.md")


def oturum_arsivleri() -> list[Path]:
    """Aylık oturum kartı arşivleri: Sessions-*.md ve eski düzendeki Last-Session-*.md."""
    return _arsivler(OTURUM_ADLARI, "-*.md")


def oturum_arsiv_yolu(ay: str) -> Path:
    """Kullanılan düzene uyan aylık oturum arşivi (Sessions-YYYY-MM.md ya da Last-Session-YYYY-MM.md)."""
    return ARSIV / f"{SESSIONS.stem}-{ay}.md"


def uyku_arsiv_adi() -> str:
    """Kullanılan düzene uyan uyku arşivi adı (Topics-uyku.md ya da Threads-uyku.md)."""
    return f"{TOPICS.stem}-uyku.md"


def _ayar_dosyasini_yukle() -> None:
    """~/.config/hafiza/env içindeki ANAHTAR=değer satırlarını, ortamda yoksa, ortama koyar."""
    # Testler kullanıcının kişisel ayarından (ör. HAFIZA_YAZICI_MAKINE) etkilenmesin.
    if "unittest" in sys.modules and "HAFIZA_AYAR" not in os.environ:
        return
    yol = Path(os.environ.get("HAFIZA_AYAR", Path.home() / ".config" / "hafiza" / "env"))
    try:
        satirlar = yol.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for satir in satirlar:
        satir = satir.strip()
        if not satir or satir.startswith("#") or "=" not in satir:
            continue
        anahtar, deger = satir.split("=", 1)
        deger = deger.strip().strip('"').strip("'")
        if deger and anahtar.strip() not in os.environ:
            os.environ[anahtar.strip()] = deger


_ayar_dosyasini_yukle()

VAULT = Path(os.environ.get("HAFIZA_VAULT") or Path.cwd()).expanduser()
MEMORY = _hafiza_klasoru(VAULT)
TOPICS = _dosya_sec(MEMORY, KONU_ADLARI)
SESSIONS = _dosya_sec(MEMORY, OTURUM_ADLARI)
ARSIV = MEMORY / "Arşiv"
DURUM = Path(os.environ.get("HAFIZA_DURUM") or Path.home() / ".local/state/hafiza").expanduser()

TARIH = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")
AKTIF_BASLIK = AKTIF_BASLIKLAR[0]  # yeni dosyalar için; okuma iki başlığı da kabul eder
# Sır kalıbı: "parola: x", "token=..." gibi değer taşıyan atamalar ve gerçek anahtar biçimleri.
# "Veritabanı şifresi" gibi yapılacak iş cümleleri sır sayılmaz.
# 2026-12-19 zor test (T4-05, T2-F08) dar ekleri: iyelik ekli atama ("parolası:"), *secret*_key,
# Bearer, URL içi parola, iki noktasız "şifrem/şifresi X" (değer rakam + harf taşımalı; tırnak,
# kesme ve parantez içermez: "disk şifresi (TPM2)", "şifresi 2026-12-19'da" sır değil), tırnaklı değer, PEM sonu.
GIZLI = re.compile(
    r"(?i)((parola|şifre|sifre|password|passwd|token|api[_-]?key|secret)\s*[:=]\s*\S{4,}"
    r"|\b(parola|şifre|sifre|password)(s[ıi]|m|n|n[ıi]z|m[ıi]z)?\s*[:=]\s*\S{4,}"
    r"|secret[_a-z]*\s*[:=]\s*\S{4,}"
    r"|\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"
    r"|://[^/\s:@]+:[^/\s@]{4,}@"
    r"|\b(parola|şifre|sifre)(m|s[ıi]|n|n[ıi]z|m[ıi]z)?\s+[\"“]?(?=[^\s'’\"”()]*\d)(?=[^\s'’\"”()]*[A-Za-z])[^\s'’\"”()]{6,}"
    r"|\b(parola|şifre|sifre|password)\w*\s+[\"“][^\"”\n]{4,}[\"”]"
    r"|BEGIN [A-Z ]*PRIVATE KEY|(?-i:END [A-Z ]*PRIVATE KEY)|\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b|\bxox[abp]-[A-Za-z0-9-]{10,})"
)
_PEM_BAS = re.compile(r"BEGIN [A-Z ]*PRIVATE KEY")
_PEM_SON = re.compile(r"END [A-Z ]*PRIVATE KEY")


@dataclass
class Kart:
    """Topics.md içindeki tek bir ### konu kartı."""

    baslik: str  # "### " olmadan
    govde: str  # başlıktan sonraki metin, sondaki boşluk kırpılmış

    def metin(self) -> str:
        return f"### {self.baslik}\n{self.govde}".rstrip() + "\n"


def tarihler(metin: str) -> list[date]:
    """Metindeki geçerli YYYY-MM-DD tarihleri (sırayla)."""
    bulunan = []
    for yil, ay, gun in TARIH.findall(metin):
        try:
            bulunan.append(date(int(yil), int(ay), int(gun)))
        except ValueError:
            continue
    return bulunan


def en_yeni_tarih(metin: str) -> date | None:
    hepsi = tarihler(metin)
    return max(hepsi) if hepsi else None


def kartlari_ayir(metin: str) -> tuple[str, list[Kart], str]:
    """Konu dosyası metnini (önsöz, aktif kartlar, sonsöz) olarak böler.

    Önsöz: "## Active Topics" (eski düzende "## Active Threads") satırına kadar (dahil); başlık
    önsözde kaldığı için yazarken dosyanın kullandığı başlık korunur. Sonsöz: aktif bölümden sonraki
    ilk "## " başlığından itibaren (ör. "## Closed Topics"). Birleştirme kayıpsızdır:
    kartlari_birlestir(*kartlari_ayir(m)) yalnız kart sonlarındaki boşlukları düzenler.
    """
    satirlar = metin.splitlines(keepends=True)
    bas = next((i for i, s in enumerate(satirlar) if s.strip() in AKTIF_BASLIKLAR), None)
    if bas is None:
        return metin, [], ""
    onsoz = "".join(satirlar[: bas + 1])
    son = next((i for i in range(bas + 1, len(satirlar)) if satirlar[i].startswith("## ")), len(satirlar))
    sonsoz = "".join(satirlar[son:])
    kartlar: list[Kart] = []
    for satir in satirlar[bas + 1 : son]:
        if satir.startswith("### "):
            kartlar.append(Kart(satir[4:].strip(), ""))
        elif kartlar:
            kartlar[-1].govde += satir
        # aktif başlıkla ilk kart arasındaki serbest metin önsöze eklenir
        else:
            onsoz += satir
    for kart in kartlar:
        kart.govde = kart.govde.rstrip()
    return onsoz, kartlar, sonsoz


def kartlari_birlestir(onsoz: str, kartlar: list[Kart], sonsoz: str) -> str:
    govde = "\n".join(k.metin() for k in kartlar)
    ayrac = "\n" if sonsoz else ""
    return onsoz.rstrip("\n") + "\n" + govde + ayrac + sonsoz


def gizli_satirlari_sil(metin: str) -> str:
    """GIZLI ile eşleşen satırları ve BEGIN…END PRIVATE KEY bloğunun tamamını (gövde dahil) düşürür.
    END yoksa blok metnin sonuna kadar sürer."""
    kalan: list[str] = []
    blokta = False
    for satir in metin.splitlines():
        if _PEM_BAS.search(satir):
            blokta = True
        if blokta:
            blokta = not _PEM_SON.search(satir)
            continue
        if not GIZLI.search(satir):
            kalan.append(satir)
    return "\n".join(kalan)


def sha(metin: str) -> str:
    return hashlib.sha256(metin.encode("utf-8")).hexdigest()


def simdi() -> datetime:
    return datetime.now().astimezone()


def yedekle(yol: Path) -> Path:
    """Dosyanın zaman damgalı kopyasını DURUM/yedek altına alır, yolunu döner."""
    hedef = DURUM / "yedek" / f"{yol.stem}-{simdi():%Y%m%d-%H%M%S}{yol.suffix}"
    hedef.parent.mkdir(parents=True, exist_ok=True)
    hedef.write_bytes(yol.read_bytes())
    return hedef


_kilit_derinligi = 0  # aynı süreçte iç içe yazim_kilidi çağrıları yeniden kilitlemez


@contextlib.contextmanager
def yazim_kilidi(bekle: bool = True) -> Iterator[bool]:
    """Arşive ekleme ve boşaltma için süreçler arası tek kilit (DURUM/hafiza-yaz.lock, fcntl.flock).

    T2-F00 (2026-12-19): kilitsiz oku-ekle-yaz eşzamanlı boşaltmada arşiv dosyalarını kesiyordu.
    bekle=False ise kilit doluyken beklemez, False verir. Süreç ölünce kilidi çekirdek bırakır.
    """
    global _kilit_derinligi
    if _kilit_derinligi:
        _kilit_derinligi += 1
        try:
            yield True
        finally:
            _kilit_derinligi -= 1
        return
    yol = DURUM / "hafiza-yaz.lock"
    yol.parent.mkdir(parents=True, exist_ok=True)
    with open(yol, "a", encoding="utf-8") as dosya:
        try:
            fcntl.flock(dosya, fcntl.LOCK_EX if bekle else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        _kilit_derinligi = 1
        try:
            yield True
        finally:
            _kilit_derinligi = 0


def atomik_yaz(yol: Path, metin: str, beklenen_sha: str | None = None) -> None:
    """Benzersiz adlı geçici dosyaya yazıp yerine taşır. beklenen_sha verilirse dosya arada değiştiyse durur.

    Geçici ad süreç başına benzersizdir (`.<ad>.<rastgele>.hafiza-tmp`, kasa .gitignore'unda):
    sabit ad eşzamanlı iki yazarda birinin dosyasını ötekinin boşaltmasına yol açıyordu (T2-F00).
    Var olan dosyanın izinleri korunur; yeni dosya 644 olur."""
    if beklenen_sha is not None and yol.exists() and sha(yol.read_text(encoding="utf-8")) != beklenen_sha:
        raise RuntimeError(f"{yol.name} okunduktan sonra değişti; yazılmadı")
    fd, gecici = tempfile.mkstemp(dir=yol.parent, prefix=f".{yol.name}.", suffix=".hafiza-tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(metin)
        os.chmod(gecici, stat.S_IMODE(yol.stat().st_mode) if yol.exists() else 0o644)
        os.replace(gecici, yol)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(gecici)
        raise


def _yeni_dosya_basi(yol: Path, baslik_satiri: str) -> str:
    """Arşivde yeni açılan dosya private frontmatter ile başlar: bayat kartlar ve oturum geçmişi
    hook bağlamına girmesin (T3-03/T4-09, hB-01; companion arşivlerinin biçimi)."""
    if yol.parent != ARSIV:
        return baslik_satiri
    baslik = baslik_satiri.strip().lstrip("#").strip() or yol.stem
    on = json.dumps({"kind": "note", "visibility": "private", "title": baslik}, ensure_ascii=False)
    return f"---\n{on}\n---\n{baslik_satiri}"


def sona_ekle(yol: Path, baslik_satiri: str, blok: str) -> Path:
    """Dosyanın sonuna bloğu atomik ve yazım kilidi altında ekler: yarıda kesilen yazım dosyayı
    bozmaz, eşzamanlı yazar blok kaybettirmez; aynı blok zaten sondaysa ikinci kez eklenmez."""
    yol.parent.mkdir(parents=True, exist_ok=True)
    with yazim_kilidi():
        onceki = yol.read_text(encoding="utf-8") if yol.exists() else _yeni_dosya_basi(yol, baslik_satiri)
        blok = blok.strip("\n")
        if onceki.rstrip("\n").endswith(blok):
            return yol
        atomik_yaz(yol, onceki.rstrip("\n") + "\n\n" + blok + "\n")
    return yol


def yazici_makine_mi() -> tuple[bool, str]:
    """HAFIZA_YAZICI_MAKINE ayarlıysa yalnız o makine konu/oturum dosyalarını yeniden yazar.
    Vault git ile birden çok makinede eşitleniyorsa iki makinenin aynı anda boşaltması çakışır."""
    yazici = os.environ.get("HAFIZA_YAZICI_MAKINE", "").strip()
    bu = socket.gethostname()
    if yazici and yazici != bu:
        return False, f"Bu makine ({bu}) yazıcı değil; boşaltma/uyku yalnız '{yazici}' üzerinde çalışır (HAFIZA_YAZICI_MAKINE)."
    return True, ""


def arsive_ekle(dosya_adi: str, baslik: str, metin: str, kimlik: str | None = None) -> Path:
    """Arşiv dosyasının sonuna metni aynen ekler (silme yok, yalnız ekleme, atomik).

    kimlik verilirse blok `<!-- hafiza-uyku:<kimlik> -->` satırını taşır; bu satır dosyada
    zaten varsa (çakışma sonrası yeniden deneme) blok ikinci kez eklenmez."""
    yol = ARSIV / dosya_adi
    if kimlik is None:
        return sona_ekle(yol, f"# {Path(dosya_adi).stem}\n", f"## {baslik}\n{metin.rstrip()}")
    isaret = f"<!-- hafiza-uyku:{kimlik} -->"
    with yazim_kilidi():  # kimlik denetimi ile ekleme arasında başka yazar araya girmesin
        if yol.exists() and isaret in yol.read_text(encoding="utf-8"):
            return yol
        return sona_ekle(yol, f"# {Path(dosya_adi).stem}\n", f"## {baslik}\n{isaret}\n{metin.rstrip()}")
