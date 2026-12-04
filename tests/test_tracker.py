"""Takip mantiginin kamerasiz testleri.  Calistir: .venv\\Scripts\\python.exe tests\\test_tracker.py"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import re

from app.domain import tracker
from app.domain.tracker import Takipci

TR = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])[A-Z]{1,3}[0-9]{2,5}$")
dogrula = lambda p: bool(TR.match(p))  # noqa: E731
KUTU = (100, 100, 300, 150)


def kaydir(k, dx):
    return (k[0] + dx, k[1], k[2] + dx, k[3])


def calistir(adimlar, olay_zamani=False):
    """adimlar: [(zaman, [(plaka|None, guven, kutu[, kesin])])] -> olay listesi [(tur, plaka[, zaman])]"""
    t = Takipci(dogrula)
    olaylar = []
    for zaman, tespitler in adimlar:
        girdi = [(x[0], x[1], x[2], None, None, x[3] if len(x) > 3 else False) for x in tespitler]
        for tur, iz, plaka, _ in t.guncelle(girdi, zaman):
            olaylar.append((tur, plaka, zaman) if olay_zamani else (tur, plaka))
    return olaylar


def test_kesin_okuma_ikinci_karede_karar_verir():
    # Net kareler: iki karede iki bagimsiz okuma uyustu -> 3 normal okuma beklemeden, ikinci karede karar
    adimlar = [(0.0, [("34ABC123", 0.99, KUTU, True)]), (0.1, [("34ABC123", 0.99, KUTU, True)])]
    adimlar += [(0.2 + i * 0.1, [("34ABC123", 0.9, KUTU)]) for i in range(4)]
    assert calistir(adimlar, True) == [("karar", "34ABC123", 0.1)], calistir(adimlar, True)


def test_tek_kesin_okuma_karar_icin_yetmez():
    adimlar = [(0.0, [("34ABC123", 0.99, KUTU, True)])] + [(0.1 + i * 0.2, []) for i in range(10)]
    assert calistir(adimlar) == [], calistir(adimlar)


def test_kesik_plaka_hizli_karara_takilmaz():
    # Sahadan regresyon (2026-12-01 17:21): plaka kadraja tam girmeden '06EUB31' iki okumada da %97+ guvenle
    # 'kesin' okundu ve hemen kaydedildi; dogrusu 06EUB319 idi.
    adimlar = [(0.0, [("06EUB31", 0.98, KUTU, True)])]
    adimlar += [(0.1 + i * 0.1, [("06EUB319", 0.99, KUTU, True)]) for i in range(4)]
    assert calistir(adimlar) == [("karar", "06EUB319")], calistir(adimlar)


def test_kesin_okuma_cogunluga_ters_dusmez():
    # Daha once 3 kez 07CZA02 okunduysa tek bir 'kesin' 07CZA07 karari degistirmez
    adimlar = [(i * 0.1, [("07CZA02", 0.8, KUTU)]) for i in range(2)]
    adimlar += [(0.2, [("07CZA07", 0.99, KUTU, True)])]
    adimlar += [(0.3 + i * 0.1, [("07CZA02", 0.95, KUTU)]) for i in range(3)]
    olaylar = calistir(adimlar)
    assert olaylar == [("karar", "07CZA02")], olaylar


def test_kesin_degilse_tek_okumayla_karar_vermez():
    adimlar = [(0.0, [("34ABC123", 0.99, KUTU, False)])] + [(0.1 + i * 0.2, []) for i in range(10)]
    assert calistir(adimlar) == [], calistir(adimlar)


def test_gurultulu_okumalar_tek_karar():
    okumalar = ["07CZA02", "07CZA07", "07CZA02", None, "07CZA02", "07CZA07", "07CZA02", "07CZA02"]
    adimlar = [(i * 0.1, [(p, 0.9, kaydir(KUTU, i * 3))]) for i, p in enumerate(okumalar)]
    assert calistir(adimlar) == [("karar", "07CZA02")], calistir(adimlar)


def test_harf_harf_oylama():
    okumalar = ["34GG2259", "74GG2259", "34GG2259", "24GG2259", "34GG2259"]
    adimlar = [(i * 0.1, [(p, 0.9, KUTU)]) for i, p in enumerate(okumalar)]
    assert calistir(adimlar) == [("karar", "34GG2259")], calistir(adimlar)


def test_kisa_kayip_izi_koparmaz():
    adimlar = [(i * 0.1, [("06EUB319", 0.9, KUTU)]) for i in range(4)]
    adimlar += [(0.4 + i * 0.1, []) for i in range(8)]              # 0.8 sn gorunmuyor
    adimlar += [(1.3 + i * 0.1, [("06EUB319", 0.9, KUTU)]) for i in range(4)]
    assert calistir(adimlar) == [("karar", "06EUB319")], calistir(adimlar)


def test_ayni_plaka_tekrar_kaydedilmez():
    adimlar = [(i * 0.1, [("06EUB319", 0.9, KUTU)]) for i in range(4)]
    adimlar += [(3.0 + i * 0.1, [("06EUB319", 0.9, KUTU)]) for i in range(4)]  # 2.6 sn sonra yeni iz
    assert calistir(adimlar) == [("karar", "06EUB319")], calistir(adimlar)


def test_tekrar_suresi_dolunca_yeniden_kaydedilir():
    adimlar = [(i * 0.1, [("06EUB319", 0.9, KUTU)]) for i in range(4)]
    s = tracker.TEKRAR_SN + 5
    adimlar += [(s + i * 0.1, [("06EUB319", 0.9, KUTU)]) for i in range(4)]
    assert calistir(adimlar) == [("karar", "06EUB319"), ("karar", "06EUB319")], calistir(adimlar)


def test_tek_karakter_farkli_okuma_ayni_arac_sayilir():
    # Gercek kayit: 34 NT 9943 ve 9 sn sonra 34 NT 9941 ayri kaydedilmisti
    adimlar = [(i * 0.1, [("34NT9943", 0.95, KUTU)]) for i in range(4)]
    adimlar += [(9.0 + i * 0.1, [("34NT9941", 0.95, KUTU)]) for i in range(4)]
    assert calistir(adimlar) == [("karar", "34NT9943")], calistir(adimlar)


def test_onde_duran_arac_tekrar_kaydedilmez():
    # Gercek kayit: masadaki 35 BPT 630 her ~35 sn'de tekrar kaydediliyordu (iz arada kopuyordu)
    adimlar = []
    t = 0.0
    for _ in range(4):                      # 4 x (10 sn gorunur + 2 sn kayip) = 48 sn
        adimlar += [(t + i * 0.5, [("35BPT630", 0.95, KUTU)]) for i in range(20)]
        t += 10.0
        adimlar += [(t + i * 0.5, []) for i in range(4)]
        t += 2.0
    assert calistir(adimlar) == [("karar", "35BPT630")], calistir(adimlar)


def test_iki_arac_ayni_anda():
    diger = (600, 100, 800, 150)
    adimlar = [(i * 0.1, [("34GG2259", 0.9, KUTU), ("07CZA02", 0.9, diger)]) for i in range(4)]
    assert sorted(calistir(adimlar)) == [("karar", "07CZA02"), ("karar", "34GG2259")], calistir(adimlar)


def test_az_okumali_iz_kapanista_kaydedilir():
    adimlar = [(0.0, [("16BGT133", 0.9, KUTU)]), (0.1, [("16BGT133", 0.9, KUTU)])]
    adimlar += [(0.2 + i * 0.2, []) for i in range(10)]
    assert calistir(adimlar) == [("kapanis", "16BGT133")], calistir(adimlar)


def test_tek_hatali_okuma_kaydedilmez():
    adimlar = [(0.0, [("41ASA25", 0.9, KUTU)])] + [(0.2 + i * 0.2, []) for i in range(10)]
    assert calistir(adimlar) == [], calistir(adimlar)


def test_cop_okumalar_kaydedilmez():
    # Gercek bulanik kirpintilardan olculen cop okumalar (dusuk guven, her harf farkli)
    okumalar = [("44RN1411", 0.70), ("14DA1441", 0.70), ("24LV4144", 0.62), ("44JA213", 0.65)]
    adimlar = [(i * 0.1, [(p, g, KUTU)]) for i, (p, g) in enumerate(okumalar)]
    adimlar += [(1.0 + i * 0.2, []) for i in range(10)]
    assert calistir(adimlar) == [], calistir(adimlar)


def test_dusuk_guvenli_tutarli_okuma_kaydedilmez():
    adimlar = [(i * 0.1, [("11A717", 0.6, KUTU)]) for i in range(6)]
    adimlar += [(1.0 + i * 0.2, []) for i in range(10)]
    assert calistir(adimlar) == [], calistir(adimlar)


def test_gecersiz_format_karar_vermez():
    adimlar = [(i * 0.1, [("ABC123", 0.9, KUTU)]) for i in range(6)]
    assert calistir(adimlar) == [], calistir(adimlar)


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
