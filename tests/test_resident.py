"""Sakin ekrani testleri: istek, onay, daire ayrimi, kapi acma siniri (gercek HTTP sunucusu, sahte role).
Calistir: .venv\\Scripts\\python.exe tests\\test_resident.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import tempfile
import threading
import time
from datetime import date, datetime, timedelta

from app.web import auth
from app.web import cloud
from app.adapters import database
from app.adapters import requests_store
from app.adapters.allowlist import IzinliListe
from app.adapters.relay import RoleKarti
from tests.test_auth import kapat, kisi_ekle
from tests.test_dashboard import iste, kur

BUGUN = date.today()


def gun(n):
    return (BUGUN + timedelta(days=n)).isoformat()


class Ev:
    """Iki daire (A-1: ayse, B-2: burak), bir gorevli, bir yonetici."""

    def __init__(self):
        self.taban, self.p, self.s, self.r = kur()
        self.acilma = 0
        self.calisir = True

        def darbe(*a):
            self.acilma += 1
            return self.calisir
        self.p.role.darbe = darbe
        self.o = {"": None}
        for ad, daire in (("ayse", "A-1"), ("burak", "B-2")):
            self.o[ad] = kisi_ekle(self.p, ad, auth.SAKIN)
            self.p.daireler.ekle(daire)
            self.p.daireler.kisiyi_yerlestir(ad, daire)
        self.o["bekci"] = kisi_ekle(self.p, "bekci", auth.GOREVLI)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        kapat(self.s, self.r)

    def al(self, kim, yol):
        return iste(self.taban, yol, oturum=self.o[kim])

    def yap(self, kim, yol, **g):
        return iste(self.taban, yol, g, oturum=self.o[kim])[0]

    def yonetici(self, yol, **g):
        return iste(self.taban, yol, g)[0]

    def istek(self, kim="ayse", tur="misafir", plaka="34 ABC 123", ad="Ali", baslangic=None, bitis=None):
        return self.yap(kim, "/api/sakin/istek", tur=tur, plaka=plaka, ad=ad, baslangic=baslangic or gun(0), bitis=bitis or gun(1))

    def son(self):
        return iste(self.taban, "/api/istekler")[1][-1]["id"]

    def izinli(self, plaka="34ABC123", an=None):
        return self.p.liste.kontrol(plaka, an)[0]

    def durum(self, kim="ayse"):
        return [(i["plaka"], i["durum"]) for i in self.al(kim, "/api/sakin")[1]["istekler"]]

    def gecis(self, plaka, an, dosya=""):
        with open(self.p.csv, "a", encoding="utf-8") as f:
            f.write(f"{plaka};{an:%Y-%m-%d};{an:%H:%M:%S};Turkiye;ACILDI;3;1.00;0.99;karar;{dosya}\n")

    def sql(self, komut, *d):
        with database.baglan(self.p.liste.yol, yaz=True) as b:
            return b.execute(komut, d).fetchall()


def test_sakin_kendi_ekranini_gorur():
    with Ev() as e:
        kod, html = e.al("ayse", "/")
        assert kod == 200 and b"Sakin ekran" in html and b"izinli-form" not in html and b"canli.mjpg" not in html
        assert e.al("ayse", "/canli.mjpg")[0] == 403 and e.al("ayse", "/api/izinli")[0] == 403


def test_misafir_akisi():
    with Ev() as e:
        assert e.istek() == 200 and not e.izinli(), "onaysiz plaka kapiyi acmaz"
        assert e.durum() == [("34ABC123", "bekliyor")]
        assert e.istek() == 400, "ayni plaka iki kez beklemez"
        no = e.son()
        for kim in ("ayse", "bekci"):
            assert e.yap(kim, "/api/istekler/onayla", no=no) == 403
        assert not e.izinli()
        assert e.yonetici("/api/istekler/onayla", no=no) == 200 and e.izinli()
        assert e.yonetici("/api/istekler/onayla", no=no) == 400, "iki kez onaylanmaz"
        assert e.al("bekci", "/api/misafirler")[1][0]["daire"] == "A-1"
        assert not e.izinli(an=datetime.now() - timedelta(days=1)), "suresi gelmemis"
        assert not e.izinli(an=datetime.now() + timedelta(days=2)), "suresi bitmis"
        assert e.yap("ayse", "/api/sakin/iptal", no=no) == 200 and not e.izinli()
        assert e.durum() == [("34ABC123", "iptal")] and e.al("bekci", "/api/misafirler")[1] == []
        assert e.istek() == 200 and e.yonetici("/api/istekler/reddet", no=e.son()) == 200 and not e.izinli()
        islemler = {i["islem"] for i in iste(e.taban, "/api/islemler")[1]}
        assert {"sakin/istek", "sakin/iptal", "istekler/onayla", "istekler/reddet"} <= islemler


def test_hatali_istek():
    with Ev() as e:
        for k in ({"tur": "x"}, {"plaka": "1"}, {"plaka": None}, {"ad": " "}, {"ad": "x" * 61}, {"ad": "a\x00"}, {"baslangic": "yarin"},
                  {"baslangic": gun(-1)}, {"baslangic": gun(3), "bitis": gun(2)}, {"bitis": gun(30)},
                  {"baslangic": gun(91), "bitis": gun(91)}, {"baslangic": 5}):
            assert e.istek(**k) == 400, k
        assert e.yap("ayse", "/api/sakin/istek", tur="misafir", plaka="34ABC12", ad="x") == 400, "tarihsiz misafir olmaz"
        for no in (None, "1", True, -1, 99, 2 ** 70, 1.5):
            assert e.yap("ayse", "/api/sakin/iptal", no=no) == 400 and e.yonetici("/api/istekler/onayla", no=no) == 400, no
        for i in range(requests_store.Istekler.EN_COK_BEKLEYEN):
            assert e.istek(plaka=f"34ABC{i}0") == 200
        assert e.istek(plaka="34ZZ999") == 400, "bekleyen siniri"
        assert e.istek("burak", plaka="34ZZ999") == 200


def test_daireler_birbirini_gormez():
    with Ev() as e:
        assert e.istek() == 200
        no = e.son()
        assert e.yonetici("/api/istekler/onayla", no=no) == 200
        assert e.durum("burak") == [] and e.yap("burak", "/api/sakin/iptal", no=no) == 400 and e.izinli()
        foto = "34ABC123_2099-01-01_10-00-00.jpg"
        with open(os.path.join(e.p.kayit_klasoru, foto), "wb") as f:
            f.write(b"\xff\xd8\xff")
        e.gecis("34 ABC 123", datetime.now() + timedelta(seconds=5), foto)
        e.gecis("35 BPT 630", datetime.now() + timedelta(seconds=5))
        assert [g["plaka"] for g in e.al("ayse", "/api/gecisler")[1]] == ["34 ABC 123"]
        assert e.al("burak", "/api/gecisler")[1] == []
        assert e.al("ayse", "/kayit/" + foto)[0] == 200 and e.al("burak", "/kayit/" + foto)[0] == 403
        for yol in ("/kayit/35BPT630_2026-12-01_10-00-00.jpg", "/kayit/yok.jpg"):
            assert e.al("ayse", yol)[0] == 403
        assert e.yap("burak", "/api/sakin/istek", tur="arac", plaka="34ZZ111", ad="x", daire="A-1", daire_id=1) == 200
        assert iste(e.taban, "/api/istekler")[1][-1]["daire"] == "B-2", "daire istekten degil oturumdan alinir"


def test_gecmis_sinirlari():
    with Ev() as e:
        dun, yarin = datetime.now() - timedelta(days=1), datetime.now() + timedelta(days=1)
        e.sql("UPDATE kisiler SET daire_zamani = ?", f"{dun - timedelta(days=9):%Y-%m-%d %H:%M:%S}")
        e.p.liste.ekle_veya_guncelle({"plaka": "34ABC123"}, daire="A-1")
        e.sql("UPDATE araclar SET eklenme = ?", f"{dun:%Y-%m-%d %H:%M:%S}")
        e.gecis("34 ABC 123", dun - timedelta(hours=1))  # daireye girmeden once
        e.gecis("34 ABC 123", dun + timedelta(hours=1))
        assert len(e.al("ayse", "/api/gecisler")[1]) == 1
        e.p.liste.ekle_veya_guncelle({"plaka": "34ABC123"}, daire="B-2")  # plaka el degistirdi
        e.gecis("34 ABC 123", yarin)
        assert len(e.al("ayse", "/api/gecisler")[1]) == 1, "eski sahip yeni gecisi gormez"
        assert [g["tarih"] for g in e.al("burak", "/api/gecisler")[1]] == [f"{yarin:%Y-%m-%d}"], "yeni sahip eskiyi gormez"
        # daireye sonradan yerlesen, oncekinin gecmisini gormez
        e.o["can"] = kisi_ekle(e.p, "can", auth.SAKIN)
        e.p.daireler.kisiyi_yerlestir("can", "A-1")
        assert e.al("can", "/api/gecisler")[1] == []


def test_arac_istegi_ve_cakisma():
    with Ev() as e:
        onayla = lambda: e.yonetici("/api/istekler/onayla", no=e.son())
        assert e.istek(tur="arac", plaka="34 AA 111") == 200 and onayla() == 200
        assert e.izinli("34AA111", datetime.now() + timedelta(days=900)), "arac suresiz"
        assert [a["plaka"] for a in e.al("ayse", "/api/sakin")[1]["araclar"]] == ["34AA111"]
        assert e.istek("burak", plaka="34AA111") == 200 and onayla() == 400, "baskasinin araci ezilmez"
        assert e.yonetici("/api/istekler/reddet", no=e.son()) == 200 and e.izinli("34AA111")
        # listede dairesiz duran arac daireye baglanir, suresi uzamaz
        e.p.liste.ekle_veya_guncelle({"plaka": "34BB222", "ad": "Eski", "bitis": gun(5)})
        assert e.istek(tur="arac", plaka="34BB222") == 200 and onayla() == 200
        k = [k for k in iste(e.taban, "/api/izinli")[1] if k["plaka"] == "34BB222"][0]
        assert (k["ad"], k["bitis"], k["daire"]) == ("Eski", gun(5), "A-1")
        # suresi dolmus kayit yeni misafire engel degil
        e.p.liste.ekle_veya_guncelle({"plaka": "34CC333", "bitis": gun(-3)})
        assert e.istek(plaka="34CC333") == 200 and onayla() == 200 and e.izinli("34CC333")
        # yonetici misafiri degistirdiyse sakin kaldiramaz
        no = [i["id"] for i in e.al("ayse", "/api/sakin")[1]["istekler"] if i["plaka"] == "34CC333"][0]
        e.p.liste.ekle_veya_guncelle({"plaka": "34CC333", "ad": "kalici"})
        assert e.yap("ayse", "/api/sakin/iptal", no=no) == 400 and e.izinli("34CC333")
        e.p.liste.sil("34CC333")
        assert ("34CC333", "kaldirildi") in e.durum()


def test_tasinan_ve_kapatilan_kisi():
    with Ev() as e:
        assert e.istek() == 200
        no = e.son()
        e.p.daireler.kisiyi_yerlestir("ayse", "B-2")
        assert e.yonetici("/api/istekler/onayla", no=no) == 400 and e.durum() == [], "tasinanin bekleyen istegi duser"
        assert e.istek("burak", plaka="34DD444") == 200
        assert e.yonetici("/api/hesaplar/durum", hedef="burak", aktif=False) == 200
        assert e.yonetici("/api/istekler/onayla", no=e.son()) == 400 and not e.izinli("34DD444")
        assert e.yap("burak", "/api/bariyer/ac") == 401
        assert e.yonetici("/api/daireler/sil", hedef="A-1") == 200, "eski istekler daireyi kilitlemez"


def test_suresi_gecen_istek_onaylanmaz():
    with Ev() as e:
        assert e.istek() == 200
        e.sql("UPDATE istekler SET baslangic = ?, bitis = ?", gun(-3), gun(-1))
        assert e.yonetici("/api/istekler/onayla", no=e.son()) == 400 and not e.izinli()
        assert e.durum() == [("34ABC123", "bitti")]


def test_kapi_acma_siniri():
    with Ev() as e:
        kodlar = []
        isler = [threading.Thread(target=lambda: kodlar.append(e.yap("ayse", "/api/bariyer/ac"))) for _ in range(6)]
        [t.start() for t in isler]; [t.join() for t in isler]
        assert sorted(kodlar) == [200] + [429] * 5 and e.acilma == 1, (kodlar, e.acilma)
        assert e.yap("burak", "/api/bariyer/ac") == 200, "sinir kisi basina"
        assert e.yap("bekci", "/api/bariyer/ac") == 200 and e.yap("bekci", "/api/bariyer/ac") == 200
        assert e.al("ayse", "/api/gecisler")[1][0]["plaka"] == "-" and len(e.al("ayse", "/api/gecisler")[1]) == 1
        # gunluk sinir
        n = requests_store.SakinKapisi.GUNLUK
        e.sql("DELETE FROM acmalar")
        kimlik = e.sql("SELECT id FROM kisiler WHERE kullanici = 'ayse'")[0][0]
        for _ in range(n - 1):
            e.sql("INSERT INTO acmalar (kisi_id, zaman) VALUES (?, ?)", kimlik, f"{BUGUN} 00:00:00")
        if datetime.now() - datetime.combine(BUGUN, datetime.min.time()) > timedelta(minutes=2):
            assert e.al("ayse", "/api/sakin")[1]["kalan"] == 1
            assert e.yap("ayse", "/api/bariyer/ac") == 200
        e.sql("UPDATE acmalar SET zaman = ?", f"{BUGUN} 00:00:00")
        e.sql("INSERT INTO acmalar (kisi_id, zaman) VALUES (?, ?)", kimlik, f"{BUGUN} 00:00:00")
        once = e.acilma
        assert e.yap("ayse", "/api/bariyer/ac") == 429 and e.acilma == once


def test_acilmayan_kapi_hakki_yemez():
    with Ev() as e:
        e.calisir = False
        assert e.yap("ayse", "/api/bariyer/ac") == 502
        assert e.al("ayse", "/api/sakin")[1]["kalan"] == requests_store.SakinKapisi.GUNLUK
        e.calisir = True
        assert e.yap("ayse", "/api/bariyer/ac") == 200


def test_dairesiz_sakin_hicbir_sey_yapamaz():
    with Ev() as e:
        e.p.daireler.kisiyi_yerlestir("ayse", "")
        assert e.yap("ayse", "/api/bariyer/ac") == 400 and e.acilma == 0
        assert e.istek() == 400 and e.al("ayse", "/api/gecisler")[1] == []
        assert e.al("ayse", "/api/sakin")[1]["daire"] == "" and not e.al("ayse", "/api/sakin")[1]["acabilir"]


def test_bina_agi_sarti():
    with Ev() as e:
        kisi = {"id": 1, "daire_id": 1}
        try:
            e.p.sakin_kapisi.hak_al(kisi, "8.8.8.8")
            raise AssertionError("internet adresinden acilmamali")
        except ValueError:
            pass
        e.p.sakin_acabilir = False  # bulut paneli
        assert e.yap("ayse", "/api/bariyer/ac") == 400 and e.acilma == 0
        e.p.liste_bulutta = True
        assert e.istek() == 400 and e.yonetici("/api/istekler/onayla", no=1) == 400
    d = tempfile.mkdtemp()
    assert cloud.Bulut(IzinliListe(os.path.join(d, "b.db")), d).panel.sakin_acabilir is False


def test_sakin_supheli_plakada_uyarilir():
    """Eksik harfli plaka isteginde sakine sorulur; yine de gonderirse yonetici listede uyariyi gorur."""
    with Ev() as e:
        assert e.istek(tur="arac", plaka="34EE55") == 409 and e.durum() == []
        assert e.yap("ayse", "/api/sakin/istek", tur="arac", plaka="34EE55", ad="Ali", onay=True) == 200
        i = iste(e.taban, "/api/istekler")[1][-1]
        assert i["supheli"] is True and i["gorunen"] == "34EE55"
        assert e.istek(tur="arac", plaka="34 EE 555") == 200
        i = iste(e.taban, "/api/istekler")[1][-1]
        assert i["supheli"] is False and i["gorunen"] == "34 EE 555"


def test_yonetici_aracin_dairesini_belirler():
    with Ev() as e:
        y = lambda **g: e.yonetici("/api/izinli", **g)
        daire = lambda: {k["plaka"]: k["daire"] for k in iste(e.taban, "/api/izinli")[1]}
        assert y(plaka="34EE555", daire="A-1") == 200 and daire() == {"34EE555": "A-1"}
        assert y(plaka="34EE555", ad="x") == 200 and daire() == {"34EE555": "A-1"}, "daire gonderilmezse korunur"
        assert y(plaka="34EE666", eski_plaka="34EE555") == 200 and daire() == {"34EE666": "A-1"}, "plaka duzeltilince korunur"
        assert y(plaka="34EE666", daire="yok") == 400 and e.izinli("34EE666")
        assert y(plaka="34EE666", daire="") == 200 and daire() == {"34EE666": ""}


def test_eski_kayitlar_silinir():
    with Ev() as e:
        assert e.istek() == 200 and e.yonetici("/api/istekler/onayla", no=e.son()) == 200
        assert e.istek(plaka="34ZZ111") == 200 and e.yonetici("/api/istekler/reddet", no=e.son()) == 200
        e.sql("UPDATE istekler SET zaman = '2020-01-01 00:00:00'")
        e.p.istekler.eskileri_temizle(365)
        assert e.durum() == [("34ABC123", "onaylandi")], "gecerli izin durur"
        e.p.liste.sil("34ABC123")
        e.sql("UPDATE araclar SET silinme = '2020-01-01 00:00:00'")
        e.p.liste.eski_silinenleri_temizle(365)
        e.p.istekler.eskileri_temizle(365)
        assert e.sql("SELECT * FROM istekler") == []


def test_ayni_anda_iki_darbe_birbirini_kesmez():
    olay, kilit = [], threading.Lock()

    def kart():
        k = RoleKarti("test", 1)

        def ayarla(kanal, acik):
            with kilit:
                olay.append(acik)
            return True
        k.ayarla = ayarla
        return k
    a, b = kart(), kart()  # panel ve plaka okuma ayri nesneler kullanir
    assert a.darbe(1, 200) and b.darbe(1, 200)
    time.sleep(0.6)
    assert olay == [True, False, True, False], olay


if __name__ == "__main__":
    testler = [(ad, f) for ad, f in globals().items() if ad.startswith("test_")]
    hata = 0
    for ad, f in testler:
        try:
            f()
            print(f"GECTI  {ad}")
        except Exception as e:
            hata += 1
            print(f"KALDI  {ad}: {type(e).__name__} {e} (satir {e.__traceback__.tb_next.tb_lineno if e.__traceback__.tb_next else '?'})")
    print(f"\n{len(testler) - hata}/{len(testler)} test gecti")
    raise SystemExit(1 if hata else 0)
