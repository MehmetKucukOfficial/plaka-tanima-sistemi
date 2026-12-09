"""Dogrula kartlari: emin olunamayan okuma gorevliye sorulur (gercek karta dokunmaz: sahte role).
Calistir: .venv\\Scripts\\python.exe tests\\test_verify.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import tempfile
import time

from app.adapters.verify_store import SURE_SN, DogrulamaDeposu
from app.domain.tracker import Takipci
from app.domain.plate_rules import gecerli


def test_kart_bir_kez_kapanir_ve_suresi_dolar():
    d = DogrulamaDeposu(os.path.join(tempfile.mkdtemp(), "dogrula.json"))
    assert d.bekleyenler() == []
    no = d.ekle("35 BPT 630", listede=True, ad="Mehmet", okuma=3, guven=0.7, zaman=1000.0)
    assert [k["plaka"] for k in d.bekleyenler(1001.0)] == ["35 BPT 630"]
    assert d.kapat(no, "acildi", "bekci", simdi=1002.0)["durum"] == "acildi"
    assert d.kapat(no, "acildi", "bekci", simdi=1003.0) is None   # ikinci gorevli: kapi iki kez acilmaz
    assert d.bekleyenler(1003.0) == []
    eski = d.ekle("06 AB 123", zaman=1000.0)
    assert d.bekleyenler(1000.0 + SURE_SN + 1) == []
    assert d.kapat(eski, "acildi", simdi=1000.0 + SURE_SN + 1) is None


def test_bozuk_dosya_kapiyi_durdurmaz():
    yol = os.path.join(tempfile.mkdtemp(), "dogrula.json")
    with open(yol, "w", encoding="utf-8") as f:
        f.write("{bozuk")
    d = DogrulamaDeposu(yol)
    assert d.bekleyenler() == []
    assert d.ekle("35 BPT 630") == 1


def _kutu(i):
    return (100, 100, 200 + i, 140)


def test_karara_varamayan_iz_bir_kez_aday_olur():
    t = Takipci(gecerli)
    # Tutarli ama dusuk guvenli okumalar: otomatik karar yok
    for i in range(4):
        assert t.guncelle([("35BPT630", 0.6, _kutu(i), None)], 10.0 + i * 0.5) == []
    adaylar = t.adaylar(12.1)  # arac 2 sn'dir kapida
    assert [a[1] for a in adaylar] == ["35BPT630"], adaylar
    assert t.adaylar(12.3) == []              # ayni iz ikinci kez sorulmaz


def test_net_okunan_iz_aday_olmaz():
    t = Takipci(gecerli)
    for i in range(4):
        t.guncelle([("35BPT630", 0.97, _kutu(i), None)], 10.0 + i * 0.5)
    assert t.adaylar(12.0) == []


def test_kisa_sure_beklemeden_sorulmaz():
    t = Takipci(gecerli)
    t.guncelle([("35BPT630", 0.6, _kutu(0), None)], 10.0)
    t.guncelle([("35BPT630", 0.6, _kutu(1), None)], 10.3)
    assert t.adaylar(10.5) == []


def test_panelden_dogrula_kapiyi_acar_ve_girisi_yazar():
    from tests.test_dashboard import iste, kur
    from tests.test_site import gorevli
    taban, p, s, r = kur()
    g = gorevli(p)
    no = p.dogrulama.ekle("35 BPT 630", listede=True, ad="Mehmet", okuma=3, guven=0.7)
    durum = iste(taban, "/api/durum", oturum=g)[1]
    assert [k["no"] for k in durum["dogrula"]] == [no], durum
    kod, c = iste(taban, "/api/dogrula", {"no": no, "ac": True}, oturum=g)
    assert kod == 200, c
    assert 5 in r.kart["istekler"]  # role darbesi gitti
    gl = iste(taban, "/api/gecisler")[1]
    assert (gl[0]["plaka"], gl[0]["bariyer"], gl[0]["olay"]) == ("35 BPT 630", "ACILDI", "giris (elle, dogrulandi)"), gl[0]
    assert iste(taban, "/api/dogrula", {"no": no, "ac": True}, oturum=g)[0] == 400  # ikinci kez acilmaz
    red = p.dogrulama.ekle("06 AB 123")
    adet = len(r.kart["istekler"])
    assert iste(taban, "/api/dogrula", {"no": red, "ac": False}, oturum=g)[0] == 200
    assert len(r.kart["istekler"]) == adet
    assert iste(taban, "/api/durum", oturum=g)[1]["dogrula"] == []
    assert any(i["islem"] == "dogrula" and "açma" in i["ayrinti"] for i in iste(taban, "/api/islemler")[1])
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
