"""Cikis fotoseli testleri (gercek karta dokunmaz: girisler bir listeden okunur).
Calistir: .venv\\Scripts\\python.exe tests\\test_exit.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import tempfile

from app.edge.motion_gate import CikisFotoseli


def kur(ara_sn=3.0):
    durum = {"di": [False] * 8, "t": 0.0, "cikis": 0}
    f = CikisFotoseli(lambda: durum["di"], 2, lambda: durum.__setitem__("cikis", durum["cikis"] + 1),
                      ara_sn=ara_sn, saat=lambda: durum["t"], basla=False)
    return f, durum


def test_her_arac_bir_kez_sayilir():
    f, d = kur()
    f.adim()
    d["di"][1] = True
    for _ in range(5):  # arac onunde dururken tekrar sayilmaz
        d["t"] += 0.2
        f.adim()
    assert d["cikis"] == 1
    d["di"][1] = False; d["t"] += 1; f.adim()
    d["di"][1] = True; d["t"] += 3; f.adim()
    assert d["cikis"] == 2


def test_titresim_iki_cikis_sayilmaz():
    f, d = kur(ara_sn=3.0)
    f.adim()
    d["di"][1] = True; f.adim()
    d["di"][1] = False; d["t"] += 0.3; f.adim()
    d["di"][1] = True; d["t"] += 0.3; f.adim()
    assert d["cikis"] == 1


def test_acilista_arac_onundeyse_sayilmaz():
    f, d = kur()
    d["di"][1] = True
    f.adim()
    assert d["cikis"] == 0


def test_kart_hatasi_izlemeyi_durdurmaz():
    hatali = {"kez": 0}

    def oku():
        hatali["kez"] += 1
        if hatali["kez"] == 2:
            raise OSError("kart yok")
        return [False, hatali["kez"] > 2] + [False] * 6
    sayac = []
    f = CikisFotoseli(oku, 2, lambda: sayac.append(1), saat=lambda: 100.0, basla=False)
    f.adim(); f.adim(); f.adim()
    assert sayac == [1]


def test_cikis_kaydi_csvye_yazilir():
    from app.edge import anpr_service as p
    d = tempfile.mkdtemp()
    p.KAYIT_KLASORU, p.CSV_DOSYASI = d, os.path.join(d, "gecisler.csv")
    p.cikis_yaz()
    with open(p.CSV_DOSYASI, encoding="utf-8-sig") as f:
        satir = f.read().splitlines()[1].split(";")
    assert satir[0] == "-" and satir[8] == "cikis (fotosel)", satir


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
