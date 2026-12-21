"""ortak.sona_ekle ve tek yazıcı makine testleri."""
import importlib
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_DIZIN = str(Path(__file__).resolve().parent)
sys.path.insert(0, _DIZIN)
import ortak  # noqa: E402


class YaziciTesti(unittest.TestCase):
    def test_sona_ekle_tekrarlamaz(self) -> None:
        with tempfile.TemporaryDirectory() as k:
            yol = Path(k) / "a.md"
            ortak.sona_ekle(yol, "# A\n", "## x\nbir")
            ortak.sona_ekle(yol, "# A\n", "## x\nbir")
            self.assertEqual(yol.read_text(encoding="utf-8").count("## x"), 1)

    def test_yazici_olmayan_makine(self) -> None:
        with mock.patch.dict(os.environ, {"HAFIZA_YAZICI_MAKINE": "baska-makine"}):
            izinli, neden = ortak.yazici_makine_mi()
        self.assertFalse(izinli)
        self.assertIn("baska-makine", neden)
        with mock.patch.dict(os.environ, {"HAFIZA_YAZICI_MAKINE": socket.gethostname()}):
            self.assertTrue(ortak.yazici_makine_mi()[0])


class EszamanliYazimTesti(unittest.TestCase):
    """T2-F00: aynı arşive eşzamanlı yazan süreçler blok kaybetmez (2026-12-19 zor test)."""

    def test_eszamanli_arsive_ekle_kayipsiz(self) -> None:
        kod = (
            f"import sys; sys.path.insert(0, {_DIZIN!r})\n"
            "import ortak\n"
            "for i in range(40):\n"
            "    ortak.arsive_ekle('a.md', f'{sys.argv[1]}-{i}', 'govde', kimlik=f'k{sys.argv[1]}-{i}')\n"
        )
        with tempfile.TemporaryDirectory() as k:
            ortam = dict(os.environ, HAFIZA_VAULT=f"{k}/v", HAFIZA_DURUM=f"{k}/d", HAFIZA_AYAR="/dev/null")
            surecler = [subprocess.Popen([sys.executable, "-c", kod, str(n)], env=ortam,
                                         stderr=subprocess.PIPE, text=True) for n in range(4)]
            hatalar = [s.communicate(timeout=120)[1] for s in surecler]
            arsiv = Path(k) / "v" / "memory" / "Arşiv"
            metin = (arsiv / "a.md").read_text(encoding="utf-8")
            eksik = [f"{n}-{i}" for n in range(4) for i in range(40) if f"hafiza-uyku:k{n}-{i} -->" not in metin]
            self.assertEqual(eksik, [], "".join(hatalar)[-600:])
            self.assertEqual([p.name for p in arsiv.iterdir() if p.name != "a.md"], [])

    def test_atomik_yaz_baskasinin_gecici_dosyasini_ezmez(self) -> None:
        with tempfile.TemporaryDirectory() as k:
            yol = Path(k) / "a.md"
            eski_ad = yol.with_name(".a.md.hafiza-tmp")
            eski_ad.write_text("baska surecin yarim yazimi", encoding="utf-8")
            with mock.patch.object(os, "replace", wraps=os.replace) as tasi:
                ortak.atomik_yaz(yol, "yeni")
            self.assertEqual(yol.read_text(encoding="utf-8"), "yeni")
            self.assertEqual(eski_ad.read_text(encoding="utf-8"), "baska surecin yarim yazimi")
            gecici = Path(tasi.call_args[0][0]).name
            self.assertTrue(gecici.startswith(".a.md.") and gecici.endswith(".hafiza-tmp"), gecici)


class ArsivGizlilikTesti(unittest.TestCase):
    """T3-03/T4-09 + hB-01: yeni arşiv dosyaları private frontmatter ile açılır."""

    def test_yeni_arsiv_dosyasi_private(self) -> None:
        with tempfile.TemporaryDirectory() as k, mock.patch.object(ortak, "ARSIV", Path(k) / "Arşiv"):
            yol = ortak.arsive_ekle("Topics-uyku.md", "2026-12-19 uyku · X", "govde", kimlik="abc")
            metin = yol.read_text(encoding="utf-8")
        self.assertTrue(metin.startswith(
            '---\n{"kind": "note", "visibility": "private", "title": "Topics-uyku"}\n---\n# Topics-uyku\n'), metin[:120])
        self.assertIn("hafiza-uyku:abc", metin)

    def test_var_olan_arsivin_basina_dokunmaz(self) -> None:
        with tempfile.TemporaryDirectory() as k, mock.patch.object(ortak, "ARSIV", Path(k) / "Arşiv"):
            ortak.ARSIV.mkdir()
            (ortak.ARSIV / "Topics-uyku.md").write_text("# Topics-uyku\n\n## eski\nx\n", encoding="utf-8")
            metin = ortak.arsive_ekle("Topics-uyku.md", "yeni", "y").read_text(encoding="utf-8")
        self.assertTrue(metin.startswith("# Topics-uyku\n\n## eski\nx\n"))


if __name__ == "__main__":
    unittest.main()
