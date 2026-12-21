"""İsteğe bağlı anlamsal arama (RAG) köprüsü.

Varsayılan KAPALI: araç sıfır bağımlılıkla kelime aramasıyla çalışır. Elinde bir anlamsal arama
komutu olan kullanıcı `HAFIZA_RAG_KOMUT` ayarlar (ör. `qmd query`, `my-rag search`); sorgu
son argüman olarak eklenir, komutun düz metin çıktısı kısa satırlara indirilir.
Kelime araması zayıf kaldığında (`zaman ara`, `pano`) yedek olarak çağrılır; hata ya da zaman
aşımında sessizce boş döner, hiçbir aracı bozmaz. Sır içeren sorgu dışarı gönderilmez.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess

import ortak

ZAMAN_ASIMI = 25  # sn; ağ üzerinden çalışan bir RAG yavaşsa aramayı bekletmesin
_PUANLI = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s+(\S.*)$")  # "0.700  /yol/dosya.md#3" biçimi


def komut() -> list[str]:
    """Ayarlı RAG komutu; yoksa boş liste (özellik kapalı)."""
    ham = os.environ.get("HAFIZA_RAG_KOMUT", "").strip()
    return shlex.split(ham) if ham else []


def acik_mi() -> bool:
    return bool(komut())


def ara(sorgu: str, limit: int = 3, en_uzun: int = 160) -> list[str]:
    """Sorguyu RAG komutuna verir; en çok `limit` kısa sonuç satırı döndürür (kaynak + özet)."""
    cmd = komut()
    sorgu = " ".join(sorgu.split())
    if not cmd or not sorgu or ortak.GIZLI.search(sorgu):
        return []
    try:
        sonuc = subprocess.run([*cmd, sorgu], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=ZAMAN_ASIMI, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    if sonuc.returncode != 0:
        return []
    return ozetle(sonuc.stdout, limit, en_uzun)


def ozetle(cikti: str, limit: int = 3, en_uzun: int = 160) -> list[str]:
    """RAG çıktısını "kaynak: özet" satırlarına indirir; puanlı biçim yoksa ilk dolu satırları alır."""
    satirlar = [s.rstrip() for s in cikti.splitlines()]
    sonuclar: list[str] = []
    i = 0
    while i < len(satirlar) and len(sonuclar) < limit:
        eslesme = _PUANLI.match(satirlar[i])
        if eslesme:
            kaynak = eslesme.group(2).strip()
            ozet = []
            j = i + 1
            while j < len(satirlar) and not _PUANLI.match(satirlar[j]) and len(" ".join(ozet)) < en_uzun:
                if satirlar[j].strip() and not satirlar[j].strip().startswith("#"):
                    ozet.append(satirlar[j].strip())
                j += 1
            sonuclar.append(_kirp(f"{kaynak}: {' '.join(ozet)}".rstrip(": "), en_uzun))
            i = j
        else:
            i += 1
    if not sonuclar:  # puansız serbest çıktı
        sonuclar = [_kirp(s.strip(), en_uzun) for s in satirlar if s.strip()][:limit]
    return ["[gizli]" if ortak.GIZLI.search(s) else s for s in sonuclar]


def _kirp(metin: str, en_uzun: int) -> str:
    metin = " ".join(metin.split())
    return metin if len(metin) <= en_uzun else metin[: en_uzun - 3].rstrip() + "..."
