"""plate_rules.py testleri.  Calistir: .venv\\Scripts\\python.exe tests\\test_plate_rules.py"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import cv2
import numpy as np

from app.domain.plate_rules import mavi_serit_orani, sinifla, tr_bicimle, tr_duzelt, tr_gecerli


def test_tr_gecerli_bicimler():
    for p in ["34A1234", "34A12345", "06AB123", "34AB12", "06AB1234", "07CZA02", "07CZA020", "81ABC12"]:
        assert tr_gecerli(p), p
    for p in ["00A1234", "82A1234", "34A123", "34ABC1", "34ABC1234", "34QA123", "34WX123", "34ABCD12"]:
        assert not tr_gecerli(p), p


def test_tr_duzelt_karisik_karakterler():
    assert tr_duzelt("34 GG 2259") == "34GG2259"
    assert tr_duzelt("O7 CZA O2") == "07CZA02"      # O -> 0 rakam pozisyonunda
    assert tr_duzelt("34 6G 2259") == "34GG2259"    # 6 -> G harf pozisyonunda
    assert tr_duzelt("06EUB3I9") == "06EUB319"      # I -> 1 rakam pozisyonunda
    assert tr_duzelt("06EU8319") == "06EU8319"      # 06 EU 8319 da gecerli bir TR plakasi
    assert tr_duzelt("34-abc-123") == "34ABC123"
    assert tr_duzelt("ASLY1374") is None            # il kodu yok
    assert tr_duzelt("12") is None


def test_tr_bicimle():
    assert tr_bicimle("34GG2259") == "34 GG 2259"
    assert tr_bicimle("07CZA02") == "07 CZA 02"


def _plaka(mavi=True):
    img = np.full((60, 300, 3), 245, np.uint8)
    if mavi:
        img[:, :38] = (160, 60, 0)  # BGR koyu mavi
    return img


def test_mavi_serit():
    assert mavi_serit_orani(_plaka(True)) > 0.8
    assert mavi_serit_orani(_plaka(False)) < 0.05
    sari = np.full((60, 300, 3), (0, 210, 240), np.uint8)
    assert mavi_serit_orani(sari) < 0.05


def test_sinifla_tr():
    assert sinifla("34GG2259", 0.95, "Turkey", 0.99, 0.9)[:2] == ("TR", "34GG2259")
    assert sinifla("34GG2259", 0.95, None, None, 0.0)[:2] == ("TR", "34GG2259")   # ulke yok, kurallar yeter


def test_sinifla_yabanci():
    tur, k, ulke = sinifla("B AB 1234", 0.97, "Germany", 0.95, 0.9)
    assert (tur, k, ulke) == ("YABANCI", "BAB1234", "Germany"), (tur, k, ulke)
    assert sinifla("AB12CDE", 0.95, "United Kingdom", 0.9, 0.0)[:2] == ("YABANCI", "AB12CDE")


def test_sinifla_dusuk_guvenli_yabanci_reddedilir():
    assert sinifla("XY1234Z", 0.6, "France", 0.9, 0.0)[0] is None
    assert sinifla("XY1234Z", 0.95, "France", 0.3, 0.0)[0] is None


def test_iki_harfle_baslayan_tr_sayilmaz():
    assert tr_duzelt("SDY4989") is None          # degerlendirmede 50 Y 4989 diye yanlis TR sayilmisti
    assert tr_duzelt("O6AB123") == "06AB123"     # tek harf karisikligi hala duzeltilir


def test_ulkesi_bilinmeyen_yabanci():
    assert sinifla("SDY4989", 0.99, "Unknown", 0.4, 0.0) == ("YABANCI", "SDY4989", "Bilinmiyor")
    assert sinifla("SDY4989", 0.90, "Unknown", 0.4, 0.0)[0] is None   # guven yetersiz


def test_il_koduyla_baslayan_plaka_model_baska_ulke_dese_de_tr():
    # Gercek kayit: 34 TC 814, "34TC8I4 [France]" diye yabanci kaydedilmisti
    assert sinifla("34TC8I4", 0.93, "France", 0.9, 0.0)[:2] == ("TR", "34TC814")


def test_sinifla_tr_kurali_tutan_ama_model_baska_ulke_diyor():
    # Mavi serit var ve TR kuralina uyuyor: TR kabul et
    assert sinifla("06AB123", 0.95, "Germany", 0.9, 0.9)[0] == "TR"


if __name__ == "__main__":
    testler = [(ad, f) for ad, f in globals().items() if ad.startswith("test_")]
    hata = 0
    for ad, f in testler:
        try:
            f()
            print(f"GECTI  {ad}")
        except AssertionError as e:
            hata += 1
            print(f"KALDI  {ad}: {e}")
    print(f"\n{len(testler) - hata}/{len(testler)} test gecti")
    raise SystemExit(1 if hata else 0)
