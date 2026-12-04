"""Gecis deposu testleri (gecici klasor).   Calistir: python tests/test_pass_store.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.adapters.pass_store import SUTUNLAR, GecisDeposu  # noqa: E402

SATIR = ["34ABC123", "2026-12-01", "10:00:00", "Türkiye", "ACILDI", "5", "1.0", "0.9", "karar", ""]


def depo():
    return GecisDeposu(os.path.join(tempfile.mkdtemp(), "gecisler.csv"))


def ham_bayt(d):
    with open(d.yol, "rb") as f:
        return f.read()


def test_dosya_bicimi_ayni():
    d = depo()
    assert d.ham() == [] and d.sozlukler() == []
    d.ekle(SATIR)
    d.ekle_sozluk({"plaka": "-", "tarih": "2026-12-01", "olay": "manuel (panel)"})
    beklenen = ";".join(SUTUNLAR) + "\r\n" + ";".join(SATIR) + "\r\n-;2026-12-01;;;;;;;manuel (panel);\r\n"
    assert ham_bayt(d) == b"\xef\xbb\xbf" + beklenen.encode("utf-8")


def test_ayni_satir_bir_kez_yazilir():
    d = depo()
    assert d.ekle_yeniler([tuple(SATIR), tuple(SATIR)]) == 1
    assert d.ekle_yeniler([tuple(SATIR)]) == 0
    assert d.ham() == [SUTUNLAR, SATIR]


def test_eski_bicim_kenara_alinir():
    d = depo()
    with open(d.yol, "w", encoding="utf-8-sig") as f:
        f.write("zaman;plaka\n2026;34ABC123\n")
    d.ekle(SATIR)
    assert d.ham() == [SUTUNLAR, SATIR]
    assert any("_eski_" in a for a in os.listdir(os.path.dirname(d.yol)))


def test_yeniden_yaz_ve_iz():
    d = depo()
    d.ekle(SATIR)
    iz, satirlar = d.izli_satirlar()
    assert satirlar == [SATIR] and iz == d.izi()
    with d.kilit():
        d.yeniden_yaz(SUTUNLAR, [])
    assert d.ham() == [SUTUNLAR] and d.izi() != iz


if __name__ == "__main__":
    testler = [(a, f) for a, f in list(globals().items()) if a.startswith("test_")]
    for a, f in testler:
        f()
        print("GECTI ", a)
    print(f"\n{len(testler)}/{len(testler)} test gecti")
