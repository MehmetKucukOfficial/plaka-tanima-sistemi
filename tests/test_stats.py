"""Panel ozeti testleri (saf hesap; dosya ve ag yok).   Calistir: python tests/test_stats.py"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from datetime import datetime

from app.domain.stats import ozet

SIMDI = datetime(2026, 12, 4, 18, 30)


def _s(plaka, tarih, saat, bariyer, guven="0.90", okuma="3", olay="karar"):
    return {"plaka": plaka, "tarih": tarih, "saat": saat, "bariyer": bariyer, "ortalama_guven": guven,
            "okuma_sayisi": okuma, "olay": olay}


def test_bugunun_sayilari():
    satirlar = [
        _s("35 BPT 630", "2026-12-04", "08:10:00", "ACILDI", "0.98", "5"),
        _s("35 BPT 630", "2026-12-04", "17:05:00", "ACILDI", "0.94", "3"),
        _s("06 TC 297", "2026-12-04", "17:20:00", "IZINSIZ", "0.88", "4"),
        _s("-", "2026-12-04", "17:30:00", "ACILDI", "", "", "manuel (panel)"),
        _s("-", "2026-12-04", "17:31:00", "HATA", "", "", "manuel (panel)"),
        _s("34 AB 123", "2026-12-03", "09:00:00", "IZINSIZ"),
        _s("-", "2026-12-04", "17:40:00", "", "", "", "cikis (fotosel)"),
        _s("-", "2026-12-03", "17:40:00", "", "", "", "cikis (fotosel)"),
        _s("35 KL 120", "2026-12-04", "17:45:00", "ACILDI", "0", "0", "giris (elle)"),  # sayilir, guvene girmez
    ]
    o = ozet(satirlar, SIMDI)
    assert o["bugun"] == {"toplam": 4, "acilan": 3, "izinsiz": 1, "elle": 2, "hata": 1, "cikis": 1, "tekil_plaka": 3}, o["bugun"]
    assert o["kalite"] == {"ortalama_guven": 0.93, "ortalama_okuma": 4.0}, o["kalite"]


def test_saatlik_ve_gunluk_dagilim():
    satirlar = [
        _s("35 BPT 630", "2026-12-04", "08:10:00", "ACILDI"),
        _s("06 TC 297", "2026-12-04", "08:50:00", "IZINSIZ"),
        _s("-", "2026-12-04", "08:55:00", "ACILDI", olay="manuel (panel)"),  # elle acma arac sayilmaz
        _s("34 AB 123", "2026-12-03", "23:59:59", "IZINSIZ"),
        _s("34 AB 123", "2026-11-20", "10:00:00", "IZINSIZ"),  # 7 gunden eski
        _s("bozuk", "2026-12-04", "xx", "IZINSIZ"),            # bozuk saat cokertmez
    ]
    o = ozet(satirlar, SIMDI)
    assert o["saatlik"]["bugun"][8] == 2 and o["saatlik"]["bugun"][0] == 1 and sum(o["saatlik"]["bugun"]) == 3
    assert o["saatlik"]["dun"][23] == 1 and sum(o["saatlik"]["dun"]) == 1
    assert [g["tarih"] for g in o["gunluk"]] == [f"2026-11-{g}" for g in (28, 29, 30)] + [f"2026-12-0{g}" for g in (1, 2, 3, 4)]
    assert o["gunluk"][-1] == {"tarih": "2026-12-04", "toplam": 3, "izinsiz": 2}
    assert o["gunluk"][-2] == {"tarih": "2026-12-03", "toplam": 1, "izinsiz": 1}


def test_site_icindeki_araclar():
    satirlar = [
        _s("35 AA 111", "2026-12-04", "08:00:00", "ACILDI"),
        _s("35 BB 222", "2026-12-04", "09:00:00", "ACILDI"),
        _s("35 CC 333", "2026-12-04", "10:00:00", "IZINSIZ"),            # kapi acilmadi: iceride degil
        _s("35 DD 444", "2026-12-04", "11:00:00", "ACILDI"),
        _s("35 DD 444", "2026-12-04", "12:00:00", "", olay="cikis (elle)"),  # plakali cikis: duser
        _s("35 EE 555", "2026-12-02", "10:00:00", "ACILDI"),             # 24 saatten eski
    ]
    o = ozet(satirlar, SIMDI)["iceride"]
    assert o == {"sayi": 2, "tahmini": False, "plakalar": ["35 BB 222", "35 AA 111"], "cikisi_bilinmiyor": 1}, o
    satirlar.append(_s("-", "2026-12-04", "13:00:00", "", olay="cikis (fotosel)"))
    o = ozet(satirlar, SIMDI)["iceride"]
    assert o["sayi"] == 1 and o["tahmini"], o


def test_bos_kayit():
    o = ozet([], SIMDI)
    assert o["bugun"]["toplam"] == 0 and o["kalite"]["ortalama_guven"] is None and len(o["gunluk"]) == 7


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
