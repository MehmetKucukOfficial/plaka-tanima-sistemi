"""Simulasyon kipi: kamera ve role olmadan ayni kurallar; gercek veriye ve cihaza dokunmaz.
Calistir: .venv\\Scripts\\python.exe tests\\test_simulation.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import tempfile
import time

from app.web import dashboard as P


def _panel():
    klasor = tempfile.mkdtemp()
    p = P.simulasyon_paneli(klasor)
    p.liste.ekle_veya_guncelle({"plaka": "35ABC123", "ad": "Ayşe Kaya"})
    return p, klasor


def test_izinli_arac_girer_izinsiz_girmez():
    p, klasor = _panel()
    assert p.simulasyon.arac("35 abc 123")["sonuc"] == "ACILDI"
    assert len(p.role.role.darbeler) == 1  # sahte role (kapi korumasinin arkasinda)
    assert p.simulasyon.arac("06 KL 999")["sonuc"] == "IZINSIZ"
    assert len(p.role.role.darbeler) == 1
    gl = p.gecisler()
    assert [(g["plaka"], g["bariyer"]) for g in gl] == [("06 KL 999", "IZINSIZ"), ("35 ABC 123", "ACILDI")], gl
    assert p.gecis_deposu.yol.startswith(klasor)  # veri simulasyon klasorunde


def test_cikis_ve_bulanik_okuma():
    p, _ = _panel()
    p.simulasyon.arac("35ABC123")
    assert p.simulasyon.arac("35ABC123", "cikis")["sonuc"] == "cikis"
    assert len(p.role.role.darbeler) == 1  # cikista sinyal yok
    assert p.durum()["dogrula"] == []
    assert p.simulasyon.arac("35ABC123", net=False)["sonuc"] == "dogrula"
    d = p.durum()
    assert d["simulasyon"] is True and [k["plaka"] for k in d["dogrula"]] == ["35 ABC 123"]
    assert d["kamera"] is False  # gercek kamera varmis gibi gosterilmez


def test_hatali_istek_ve_gercek_okuma_baslamaz():
    p, _ = _panel()
    for plaka, yon in (("", "giris"), ("35ABC123", "yan")):
        try:
            p.simulasyon.arac(plaka, yon)
            assert False, (plaka, yon)
        except ValueError:
            pass
    try:
        p.okumayi_baslat("admin", "x")
        assert False, "simulasyonda kamera programi baslamamali"
    except ValueError:
        pass


def test_gercek_panelde_simulasyon_kapali():
    from tests.test_dashboard import iste, kur
    taban, p, s, r = kur()
    kod, c = iste(taban, "/api/simulasyon/arac", {"plaka": "35ABC123"})
    assert kod == 400 and "kapalı" in c["hata"], c
    assert iste(taban, "/api/durum")[1]["simulasyon"] is False
    time.sleep(1.2)
    s.shutdown(); r.shutdown()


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
