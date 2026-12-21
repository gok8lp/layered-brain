"""rag.py testleri: kapalıyken boş, çıktı özeti, sır sorgusu dışarı gitmez."""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rag  # noqa: E402

ORNEK = "0.700  /v/notlar/backup.md#0\n    # backup\n    Gece yedeği ve geri yükleme\n0.650  /v/b.md#1\n    ikinci not\n"


class RagTesti(unittest.TestCase):
    def test_kapaliyken_bos_ve_komut_cagrilmaz(self):
        with mock.patch.dict(os.environ, {"HAFIZA_RAG_KOMUT": ""}), mock.patch("subprocess.run") as cagri:
            self.assertEqual(rag.ara("backup"), [])
            cagri.assert_not_called()

    def test_puanli_cikti_ozetlenir(self):
        self.assertEqual(rag.ozetle(ORNEK, limit=2),
                         ["/v/notlar/backup.md#0: Gece yedeği ve geri yükleme", "/v/b.md#1: ikinci not"])

    def test_sir_iceren_sorgu_gonderilmez(self):
        with mock.patch.dict(os.environ, {"HAFIZA_RAG_KOMUT": "rag ara"}), mock.patch("subprocess.run") as cagri:
            self.assertEqual(rag.ara("token=abcd1234 nerede"), [])
            cagri.assert_not_called()

    def test_hata_ve_zaman_asimi_sessiz(self):
        with mock.patch.dict(os.environ, {"HAFIZA_RAG_KOMUT": "rag ara"}), \
                mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("rag", 25)):
            self.assertEqual(rag.ara("backup"), [])


if __name__ == "__main__":
    unittest.main()
