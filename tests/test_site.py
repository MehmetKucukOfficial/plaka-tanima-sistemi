"""Site yapisi, arac hakki, pasif arac, gorevli islemleri (elle gecis, ziyaretci, kargo) ve rapor testleri.
Gercek karta dokunmaz (sahte role). Calistir: .venv\\Scripts\\python.exe tests\\test_site.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import sqlite3
import time
import urllib.request
from datetime import date, timedelta

from app.web import auth
from app.domain import reports
from tests.test_dashboard import OTURUM, iste, kur


def gorevli(p):
    p.hesaplar.ekle("bekci", "Gizli-12345", auth.GOREVLI, "Hasan Bekçi")
    return p.hesaplar.giris("bekci", "Gizli-12345", "test")[0]


def test_daire_bilgileri_ve_kisiler():
    taban, p, s, r = kur()
    assert iste(taban, "/api/daireler", {"hedef": "A-1"})[0] == 200
    assert iste(taban, "/api/site/daire", {"hedef": "A-1", "blok": "A", "kat": "1", "arac_hakki": 3})[0] == 200
    assert iste(taban, "/api/site/daire", {"hedef": "A-1", "arac_hakki": 0})[0] == 400
    assert iste(taban, "/api/site/daire", {"hedef": "yok"})[0] == 400
    d = iste(taban, "/api/site/daireler")[1][0]
    assert (d["ad"], d["blok"], d["kat"], d["arac_hakki"]) == ("A-1", "A", "1", 3), d
    kod, c = iste(taban, "/api/site/kisi", {"daire": "A-1", "tur": "malik", "ad": "Ayşe Kaya", "telefon": "0555"})
    assert kod == 200
    assert iste(taban, "/api/site/kisi", {"daire": "A-1", "tur": "kiraci", "ad": "Ali Veli"})[0] == 200
    assert iste(taban, "/api/site/kisi", {"daire": "A-1", "tur": "patron", "ad": "x"})[0] == 400
    assert iste(taban, "/api/site/kisi", {"daire": "A-1", "tur": "malik", "ad": ""})[0] == 400
    assert len(iste(taban, "/api/site/kisiler?daire=A-1")[1]) == 2
    assert iste(taban, "/api/site/kisi/cikar", {"no": c["no"]})[0] == 200
    # cikan kisi silinmez: bitisi bugun, bugun hala gorunur; eskiler istenince de gorunur
    k = [x for x in iste(taban, "/api/site/kisiler?daire=A-1&eskiler=1")[1] if x["id"] == c["no"]][0]
    assert k["bitis"] == date.today().isoformat()
    # malik kaydi olan daire silinemez
    assert iste(taban, "/api/daireler/sil", {"hedef": "A-1"})[0] == 400
    s.shutdown(); r.shutdown()


def test_arac_hakki_ve_pasif_arac():
    taban, p, s, r = kur()
    iste(taban, "/api/daireler", {"hedef": "B-2"})
    iste(taban, "/api/ayarlar", {"arac_hakki": 2})
    assert iste(taban, "/api/izinli", {"plaka": "34AA11", "daire": "B-2", "marka": "Fiat", "renk": "Beyaz"})[0] == 200
    assert iste(taban, "/api/izinli", {"plaka": "34AA12", "daire": "B-2"})[0] == 200
    kod, c = iste(taban, "/api/izinli", {"plaka": "34AA13", "daire": "B-2"})
    assert kod == 400 and "hakkı" in c["hata"], c
    assert iste(taban, "/api/izinli", {"plaka": "34AA13", "daire": "B-2", "not": "misafir"})[0] == 200, "misafir sayilmaz"
    assert iste(taban, "/api/izinli", {"plaka": "34AA11", "daire": "B-2", "ad": "Yeni ad"})[0] == 200, "mevcut arac duzenlenir"
    k = [x for x in iste(taban, "/api/izinli")[1] if x["plaka"] == "34AA11"][0]
    assert (k["marka"], k["renk"], k["aktif"]) == ("Fiat", "Beyaz", True), k
    # pasif arac kapiyi acmaz ve hakka sayilmaz
    assert iste(taban, "/api/arac/durum", {"plaka": "34AA12", "aktif": False})[0] == 200
    assert p.liste.kontrol("34AA12") == (False, "arac pasif")
    assert iste(taban, "/api/izinli", {"plaka": "34AA14", "daire": "B-2"})[0] == 200
    kod, c = iste(taban, "/api/arac/durum", {"plaka": "34AA12", "aktif": True})
    assert kod == 400, "geri acinca hak asilmamali"
    # ikinci arac kapaliysa daireye ikinci arac eklenemez
    iste(taban, "/api/daireler", {"hedef": "C-3"})
    iste(taban, "/api/ayarlar", {"ikinci_arac": False})
    assert iste(taban, "/api/izinli", {"plaka": "35BB11", "daire": "C-3"})[0] == 200
    assert iste(taban, "/api/izinli", {"plaka": "35BB12", "daire": "C-3"})[0] == 400
    s.shutdown(); r.shutdown()


def test_elle_gecis_ve_acma_nedeni():
    taban, p, s, r = kur()
    g = gorevli(p)
    assert iste(taban, "/api/bariyer/ac", {}, oturum=g)[0] == 400, "neden yazmadan acilmaz"
    assert 5 not in r.kart["istekler"]
    assert iste(taban, "/api/elle_gecis", {"plaka": "34 AB 999", "yon": "giris", "aciklama": ""}, oturum=g)[0] == 400
    assert iste(taban, "/api/elle_gecis", {"plaka": "34 AB 999", "yon": "yan", "aciklama": "x"}, oturum=g)[0] == 400
    kod, c = iste(taban, "/api/elle_gecis", {"plaka": "34ab999", "yon": "giris", "aciklama": "plaka çamurlu", "ac": True}, oturum=g)
    assert kod == 200, c
    assert iste(taban, "/api/elle_gecis", {"plaka": "34AB999", "yon": "cikis", "aciklama": "kamera yok"}, oturum=g)[0] == 200
    gl = iste(taban, "/api/gecisler")[1]
    assert (gl[0]["plaka"], gl[0]["olay"], gl[0]["bariyer"]) == ("34 AB 999", "cikis (elle)", ""), gl[0]
    assert (gl[1]["olay"], gl[1]["bariyer"]) == ("giris (elle)", "ACILDI"), gl[1]
    kayit = iste(taban, "/api/islemler")[1]
    assert any("plaka çamurlu" in i["ayrinti"] and i["kullanici"] == "bekci" for i in kayit)
    assert iste(taban, "/api/istatistik")[1]["bugun"]["cikis"] == 1
    time.sleep(1.2)
    s.shutdown(); r.shutdown()


def test_ziyaretci_giris_cikis():
    taban, p, s, r = kur()
    g = gorevli(p)
    iste(taban, "/api/daireler", {"hedef": "A-1"})
    assert iste(taban, "/api/ziyaretci", {"ad": ""}, oturum=g)[0] == 400
    kod, c = iste(taban, "/api/ziyaretci", {"ad": "Mehmet Usta", "daire": "A-1", "plaka": "35 KL 12", "neden": "tamir"}, oturum=g)
    assert kod == 200
    z = iste(taban, "/api/ziyaretciler?iceride=1", oturum=g)[1]
    assert [(x["ad"], x["daire"], x["plaka"], x["gorevli"]) for x in z] == [("Mehmet Usta", "A-1", "35KL12", "Hasan Bekçi")], z
    assert iste(taban, "/api/ziyaretci/cikis", {"no": c["no"]}, oturum=g)[0] == 200
    assert iste(taban, "/api/ziyaretci/cikis", {"no": c["no"]}, oturum=g)[0] == 400, "iki kez cikamaz"
    assert iste(taban, "/api/ziyaretciler?iceride=1", oturum=g)[1] == []
    assert len(iste(taban, "/api/ziyaretciler")[1]) == 1
    s.shutdown(); r.shutdown()


def test_kargo_kaydi_ve_teslim():
    taban, p, s, r = kur()
    g = gorevli(p)
    iste(taban, "/api/daireler", {"hedef": "A-1"})
    assert iste(taban, "/api/kargo", {"daire": "", "firma": "Yurtiçi"}, oturum=g)[0] == 400, "daire zorunlu"
    kod, c = iste(taban, "/api/kargo", {"daire": "A-1", "alici": "Ayşe", "firma": "Yurtiçi", "tur": "kargo"}, oturum=g)
    assert kod == 200
    # sakin kendi dairesinin bekleyen kargosunu gorur
    p.hesaplar.ekle("ayse", "Gizli-12345", auth.SAKIN)
    p.daireler.kisiyi_yerlestir("ayse", "A-1")
    sakin = p.hesaplar.giris("ayse", "Gizli-12345", "test")[0]
    assert [k["firma"] for k in iste(taban, "/api/sakin/kargolar", oturum=sakin)[1]] == ["Yurtiçi"]
    assert iste(taban, "/api/kargo/teslim", {"no": c["no"], "teslim_alan": ""}, oturum=g)[0] == 400
    assert iste(taban, "/api/kargo/teslim", {"no": c["no"], "teslim_alan": "Ayşe Kaya"}, oturum=g)[0] == 200
    k = iste(taban, "/api/kargolar", oturum=g)[1][0]
    assert (k["durum"], k["teslim_alan"], k["teslim_eden"]) == ("teslim", "Ayşe Kaya", "Hasan Bekçi"), k
    assert iste(taban, "/api/sakin/kargolar", oturum=sakin)[1] == []
    assert iste(taban, "/api/kargolar?durum=yok", oturum=g)[0] == 400
    s.shutdown(); r.shutdown()


def test_rapor_suzme_ve_csv():
    taban, p, s, r = kur()  # ornek: 2026-12-01 iki izinsiz gecis
    iste(taban, "/api/daireler", {"hedef": "A-1"})
    iste(taban, "/api/izinli", {"plaka": "35BPT630", "daire": "A-1"})
    kod, c = iste(taban, "/api/rapor?tur=izinsiz&bas=2026-12-01&bit=2026-12-01")
    assert kod == 200 and c["toplam"] == 2 and c["satirlar"][0]["plaka"] == "34 GG 2259", c
    assert iste(taban, "/api/rapor?tur=gecis&daire=A-1")[1]["toplam"] == 1
    assert iste(taban, "/api/rapor?tur=gecis&plaka=34gg")[1]["toplam"] == 1
    o = iste(taban, "/api/rapor?tur=daire")[1]["satirlar"]
    assert {x["daire"]: x["izinsiz"] for x in o} == {"A-1": 1, "Dairesiz": 1}, o
    assert iste(taban, "/api/rapor?tur=yok")[0] == 400
    assert iste(taban, "/api/rapor?bas=01.12.2026")[0] == 400
    istek = urllib.request.Request(taban + "/api/rapor?tur=gecis&bicim=csv", headers={"Cookie": "oturum=" + OTURUM[taban]})
    with urllib.request.urlopen(istek, timeout=5) as c:
        govde = c.read().decode("utf-8")
        assert c.headers.get_content_type() == "text/csv" and "attachment" in c.headers["Content-Disposition"]
    assert govde.startswith("﻿Tarih;Saat;Plaka") and "34 GG 2259" in govde
    # gercek Excel dosyasi: zip icinde sayfa xml'i, Turkce baslik ve plaka metin olarak
    istek = urllib.request.Request(taban + "/api/rapor?tur=gecis&bicim=xlsx", headers={"Cookie": "oturum=" + OTURUM[taban]})
    with urllib.request.urlopen(istek, timeout=5) as c:
        veri = c.read()
        assert c.headers.get_content_type().endswith("spreadsheetml.sheet") and ".xlsx" in c.headers["Content-Disposition"]
    import io, zipfile
    from xml.etree import ElementTree
    with zipfile.ZipFile(io.BytesIO(veri)) as z:
        sayfa = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        ElementTree.fromstring(sayfa)  # bozuk xml olursa hata verir
        ElementTree.fromstring(z.read("xl/workbook.xml"))
    assert "Okuma güveni" in sayfa or "Plaka" in sayfa
    assert "34 GG 2259" in sayfa
    for tur in ("ziyaretci", "kargo", "islem", "elle", "cikis", "giris"):
        assert iste(taban, f"/api/rapor?tur={tur}")[0] == 200, tur
    g = gorevli(p)
    assert iste(taban, "/api/rapor", oturum=g)[0] == 403
    s.shutdown(); r.shutdown()


def test_rapor_turleri_saf_hesap():
    satirlar = [
        {"plaka": "35 BPT 630", "tarih": "2026-12-01", "bariyer": "ACILDI", "olay": "karar"},
        {"plaka": "06 TC 1", "tarih": "2026-12-01", "bariyer": "IZINSIZ", "olay": "karar"},
        {"plaka": "-", "tarih": "2026-12-01", "bariyer": "ACILDI", "olay": "manuel (panel)"},
        {"plaka": "34 AB 999", "tarih": "2026-12-02", "bariyer": "ACILDI", "olay": "giris (elle)"},
        {"plaka": "-", "tarih": "2026-12-02", "bariyer": "", "olay": "cikis (fotosel)"},
    ]
    say = lambda t: len(reports.gecisler(satirlar, t))  # noqa: E731
    assert (say("gecis"), say("giris"), say("izinsiz"), say("elle"), say("cikis")) == (5, 1, 1, 2, 1)
    assert len(reports.gecisler(satirlar, bas="2026-12-02")) == 2


def test_eski_ziyaretci_ve_kargo_kvkk_ile_silinir():
    taban, p, s, r = kur()
    iste(taban, "/api/daireler", {"hedef": "A-1"})
    iste(taban, "/api/ziyaretci", {"ad": "Eski"})
    iste(taban, "/api/kargo", {"daire": "A-1"})
    iste(taban, "/api/ziyaretci", {"ad": "İçeride"})
    eski = f"{date.today() - timedelta(days=400)} 10:00:00"
    with sqlite3.connect(p.liste.yol) as b:
        b.execute("UPDATE ziyaretciler SET giris = ?, cikis = ? WHERE ad = 'Eski'", (eski, eski))
        b.execute("UPDATE ziyaretciler SET giris = ? WHERE ad = 'İçeride'", (eski,))
        b.execute("UPDATE kargolar SET gelis = ?, durum = 'teslim'", (eski,))
    assert p.ziyaretciler.eskileri_temizle(365) == 1, "iceride olan silinmez"
    assert p.kargolar.eskileri_temizle(365) == 1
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
