"""Giris, yetki tablosu, islem kaydi ve HTTPS testleri (gecici klasor, gercek HTTP).
Calistir: .venv\\Scripts\\python.exe tests\\test_auth.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import json
import os
import re
import sqlite3
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from app.web import auth
from app.web import dashboard as P
from app.adapters import tls
from tests.test_dashboard import OTURUM, iste, kur

SIFRE = "Gizli-12345"


def ham(taban, yol, govde=None, basliklar=None, ctx=None):
    b = {"Origin": taban, "Content-Type": "application/json", **(basliklar or {})}
    veri = None if govde is None else json.dumps(govde).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(taban + yol, veri, b), timeout=10, context=ctx) as c:
            return c.status, c.headers, c.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def kisi_ekle(p, ad, rol):
    p.hesaplar.ekle(ad, SIFRE, rol)
    return p.hesaplar.giris(ad, SIFRE, "test-" + ad)[0]


def kapat(s, r):
    s.shutdown(); r.shutdown()


def test_her_adres_her_rol():
    taban, p, s, r = kur()
    p.bakim_calistir = lambda: {}
    p.okumayi_baslat = lambda *a: None
    p.yonetici.durdur = lambda *a: None
    p.kimlik_dosyasi = os.path.join(p.kayit_klasoru, "kimlik-yok.bin")
    p.canli_url = "http://127.0.0.1:1/x"
    p.role.darbe = lambda *a: True
    oturum = {"": None, "yonetici": OTURUM[taban], "gorevli": kisi_ekle(p, "gorevli", auth.GOREVLI),
              "sakin": kisi_ekle(p, "sakin", auth.SAKIN)}
    beklenen = {  # tablodan bagimsiz: tablo yanlislikla genislerse test yakalasin
        "gorevli": {"/hesabim.js", "/api/kurtarma", "/api/ben", "/api/sifre", "/api/durum", "/api/gecisler", "/kayit/", "/onizleme.jpg", "/canli.mjpg", "/kare.jpg", "/canli.js",
                    "/api/bariyer/ac", "/api/misafirler", "/api/istatistik",
                    # gorevli islemleri: plaka ekle/duzenle/pasife al (silemez), elle gecis, ziyaretci, kargo
                    "/api/izinli", "/api/arac/durum", "/api/site/daireler", "/api/site/kisiler", "/api/elle_gecis",
                    "/api/ziyaretciler", "/api/ziyaretci", "/api/ziyaretci/cikis", "/api/kargolar", "/api/kargo",
                    "/api/kargo/teslim", "/api/dogrula"},
        "sakin": {"/hesabim.js", "/api/kurtarma", "/api/ben", "/api/sifre", "/api/gecisler", "/kayit/", "/api/bariyer/ac",
                  "/api/sakin", "/api/sakin/istek", "/api/sakin/iptal", "/api/sakin/kargolar"}, "": set()}
    for (yontem, yol), roller in auth.YETKILER.items():
        if auth.HERKES in roller or yol == "/api/cikis":
            continue
        for rol, anahtar in oturum.items():
            kod, _ = iste(taban, yol, {} if yontem == "POST" else None, oturum=anahtar)
            if (rol == "yonetici" and not yol.startswith("/api/sakin")) or yol in beklenen.get(rol, ()):
                assert kod not in (401, 403), (rol, yontem, yol, kod)
            else:
                assert kod == (403 if rol else 401), (rol, yontem, yol, kod)
    assert iste(taban, "/api/tabloda_yok")[0] == 403 and iste(taban, "/api/tabloda_yok", {})[0] == 403
    assert iste(taban, "/static/index.html")[0] == 403 and iste(taban, "/api/izinli/")[0] == 403
    kapat(s, r)


def test_koddaki_her_adres_tabloda():
    yollar = {("GET", y) for y in P.GET_YOLLARI} | {("POST", y) for y in P.POST_YOLLARI} | {("GET", y) for y in P.ONEKLI_YOLLARI}
    assert yollar == set(auth.YETKILER), yollar ^ set(auth.YETKILER)


def test_girissiz_yalnizca_giris_sayfasi():
    taban, p, s, r = kur()
    kod, html = iste(taban, "/", oturum=None)
    assert kod == 200 and b"izinli-form" not in html and b"sifre" in html
    for rol in (auth.GOREVLI, auth.SAKIN):
        assert b"izinli-form" not in iste(taban, "/", oturum=kisi_ekle(p, rol, rol))[1]
    assert b"izinli-form" in iste(taban, "/")[1]
    assert iste(taban, "/api/saglik", oturum=None)[1] == {"tamam": True}
    kapat(s, r)


def test_her_rol_kendi_ekranini_gorur():
    taban, p, s, r = kur()
    g, k = (iste(taban, "/", oturum=kisi_ekle(p, rol, rol))[1].decode() for rol in (auth.GOREVLI, auth.SAKIN))
    assert "Görevli ekranı" in g and "hesap-form" not in g and "Görevli ekranı" not in k
    assert "Görevli ekranı" not in iste(taban, "/", oturum=None)[1].decode()
    kapat(s, r)


def test_kurtarma_kodu():
    taban, p, s, r = kur()
    p.hesaplar._yenile_sayaci = auth.DenemeSayaci(100)
    SIFRE2 = SIFRE + "x"
    g = kisi_ekle(p, "gorevli", auth.GOREVLI)

    def kurtar(kod, kim="gorevli", sifre=SIFRE2):
        return iste(taban, "/api/sifre_kurtar", {"kullanici": kim, "kod": kod, "sifre": sifre}, oturum=None)[0]
    assert kurtar("") == kurtar(None) == 400, "kodu olmayan hesap bos kodla acilmaz"
    assert iste(taban, "/api/kurtarma", {"sifre": SIFRE2}, oturum=g)[0] == 400, "sifre yeniden sorulur"
    assert iste(taban, "/api/ben", oturum=g)[1]["kurtarma"] is False
    eski = iste(taban, "/api/kurtarma", {"sifre": SIFRE}, oturum=g)[1]["kod"]
    kod = iste(taban, "/api/kurtarma", {"sifre": SIFRE}, oturum=g)[1]["kod"]
    assert len(kod) == 24 and iste(taban, "/api/ben", oturum=g)[1]["kurtarma"] is True
    with open(p.liste.yol, "rb") as f:
        assert kod.replace("-", "").encode() not in f.read(), "kod acik saklanmaz"
    assert kod not in json.dumps(iste(taban, "/api/islemler")[1]) + json.dumps(iste(taban, "/api/hesaplar")[1])
    assert kurtar(eski) == 400 and kurtar(kod, "yonetici") == 400 and kurtar(kod, sifre=SIFRE[:4]) == 400
    assert kurtar(kod.lower().replace("-", " ")) == 200
    assert iste(taban, "/api/ben", oturum=g)[0] == 401 and p.hesaplar.giris("gorevli", SIFRE2, "a")
    assert kurtar(kod) == 400, "kod bir kez kullanilir"
    # kapali hesap kurtarilamaz; sifre degisince kod duser; yonetici icin de calisir
    g = p.hesaplar.giris("gorevli", SIFRE2, "b")[0]
    kod = iste(taban, "/api/kurtarma", {"sifre": SIFRE2}, oturum=g)[1]["kod"]
    assert iste(taban, "/api/hesaplar/durum", {"hedef": "gorevli", "aktif": False})[0] == 200 and kurtar(kod) == 400
    assert iste(taban, "/api/hesaplar/durum", {"hedef": "gorevli", "aktif": True})[0] == 200
    assert iste(taban, "/api/hesaplar/sifre", {"hedef": "gorevli", "sifre": SIFRE})[0] == 200 and kurtar(kod) == 400
    y = iste(taban, "/api/kurtarma", {"sifre": SIFRE})[1]["kod"]
    assert kurtar(y, "yonetici") == 200 and p.hesaplar.giris("yonetici", SIFRE2, "c")
    kapat(s, r)


def test_kurtarma_denemesi_sinirli():
    taban, p, s, r = kur()
    kodlar = [iste(taban, "/api/sifre_kurtar", {"kullanici": "yonetici", "kod": "x", "sifre": SIFRE}, oturum=None)[0] for _ in range(11)]
    assert kodlar == [400] * 10 + [429]
    kapat(s, r)


def test_daireler():
    taban, p, s, r = kur()
    kisi_ekle(p, "ayse", auth.SAKIN)

    def d(yol, **g):
        return iste(taban, "/api/" + yol, g)[0]
    assert d("daireler", hedef=" B-12 ") == 200
    for kotu in ("b-12", "", "x" * 41, None, 5, "a\x00b"):
        assert d("daireler", hedef=kotu) == 400, kotu
    assert d("hesaplar/daire", hedef="ayse", daire="yok") == 400 and d("hesaplar/daire", hedef="yok", daire="B-12") == 400
    assert d("hesaplar/daire", hedef="ayse", daire="B-12") == 200
    h = iste(taban, "/api/hesaplar")[1]
    assert h["daireler"] == [{"ad": "B-12", "kisi": 1}] and [k["daire"] for k in h["kisiler"] if k["kullanici"] == "ayse"] == ["B-12"]
    assert d("daireler/sil", hedef="B-12") == 400, "kisisi olan daire silinmez"
    assert d("hesaplar/daire", hedef="ayse", daire="") == 200
    assert d("daireler/sil", hedef="B-12") == 200 and d("daireler/sil", hedef="B-12") == 400
    assert iste(taban, "/api/hesaplar")[1]["daireler"] == []
    kapat(s, r)


def test_ilk_kurulum_giris_cikis():
    taban, p, s, r = kur(girisli=False)
    assert iste(taban, "/api/giris")[1] == {"kurulum": True, "kisi": None, "eposta": False}
    assert iste(taban, "/api/ilk_kurulum", {"kullanici": "mehmet", "sifre": "kisa"})[0] == 400
    # baska bir alan adi 127.0.0.1'e yonlendirilmis olsa bile kurulum yapilamaz
    assert ham(taban, "/api/ilk_kurulum", {"kullanici": "kotu", "sifre": SIFRE},
               {"Host": "kotu.example", "Origin": "http://kotu.example"})[0] == 403
    kod, b, _ = ham(taban, "/api/ilk_kurulum", {"kullanici": "Mehmet", "sifre": SIFRE, "ad": "Mehmet"})
    cerez = b["Set-Cookie"]
    assert kod == 200 and "HttpOnly" in cerez and "SameSite=Strict" in cerez
    anahtar = re.match(r"oturum=([^;]+)", cerez)[1]
    assert iste(taban, "/api/ben", oturum=anahtar)[1]["rol"] == "yonetici"
    assert iste(taban, "/api/ilk_kurulum", {"kullanici": "ikinci", "sifre": SIFRE})[0] == 409
    assert iste(taban, "/api/giris")[1]["kurulum"] is False
    assert iste(taban, "/api/cikis", {}, oturum=anahtar)[0] == 200
    assert iste(taban, "/api/ben", oturum=anahtar)[0] == 401
    with open(p.liste.yol, "rb") as f:
        icerik = f.read()
    assert SIFRE.encode() not in icerik and anahtar.encode() not in icerik, "sifre/oturum acik yazilmamali"
    kapat(s, r)


def test_hatali_denemede_bekletir():
    taban, p, s, r = kur()
    for _ in range(5):
        assert iste(taban, "/api/giris", {"kullanici": "yonetici", "sifre": "yanlis"}, oturum=None)[0] == 401
    assert iste(taban, "/api/giris", {"kullanici": "YONETICI ", "sifre": SIFRE}, oturum=None)[0] == 429
    p.hesaplar._kisi_sayaci.bekleme = 0
    assert iste(taban, "/api/giris", {"kullanici": "yonetici", "sifre": SIFRE}, oturum=None)[0] == 200
    for kotu in (None, 5, [], {"a": 1}):
        assert iste(taban, "/api/giris", {"kullanici": kotu, "sifre": kotu}, oturum=None)[0] == 401
    assert iste(taban, "/api/giris", [], oturum=None)[0] == 400
    # dogru giris, adres basina siniri (20) sifirlamaz
    kodlar = [iste(taban, "/api/giris", {"kullanici": f"kisi{i}", "sifre": "x"}, oturum=None)[0] for i in range(12)]
    assert kodlar[-1] == 429, kodlar
    kapat(s, r)


def test_kalan_hak_hesap_varligini_belli_etmez():
    taban, p, s, r = kur()
    for kalan in ("Kalan hakkınız: 4", "Kalan hakkınız: 3"):
        mesajlar = [iste(taban, "/api/giris", {"kullanici": k, "sifre": "x"}, oturum=None)[1]["hata"] for k in ("yonetici", "olmayan")]
        assert mesajlar[0] == mesajlar[1] and kalan in mesajlar[0], mesajlar
    kapat(s, r)


def test_sifre_sifirlama_ekrani():
    taban, p, s, r = kur()
    g = kisi_ekle(p, "gorevli", auth.GOREVLI)

    def dene(secim, *sifreler):
        kalan = iter(sifreler)
        return auth.sifirlama_ekrani(p.hesaplar, sor=lambda _: secim, gizli_sor=lambda _: next(kalan))

    for kotu in (("0",), ("3",), ("",), ("x",), ("2", "kisa"), ("2", "Yeni-123456", "Farkli-12345")):
        try:
            dene(*kotu)
            raise AssertionError(f"kabul edilmemeliydi: {kotu}")
        except ValueError:
            pass
    assert iste(taban, "/api/ben", oturum=g)[0] == 200, "hatali girdi hicbir seyi degistirmemeli"
    assert dene("2", "Yeni-123456", "Yeni-123456") == "gorevli"
    assert iste(taban, "/api/ben", oturum=g)[0] == 401 and iste(taban, "/api/ben")[0] == 200
    assert p.hesaplar.giris("gorevli", "Yeni-123456", "z")
    k = p.islemler.listele()[0]
    assert (k["kullanici"], k["islem"], k["sonuc"]) == ("gorevli", "sifre_sifirla", "tamam"), k
    kapat(s, r)


def test_yonetici_hesaplari_yonetir():
    taban, p, s, r = kur()
    yeni = {"hedef": "kapici", "ad": "Ali", "rol": "gorevli", "sifre": "Kapici-123"}
    assert iste(taban, "/api/hesaplar", yeni)[0] == 200 and iste(taban, "/api/hesaplar", yeni)[0] == 400
    for kotu in ({**yeni, "hedef": "x1y", "rol": "patron"}, {**yeni, "hedef": "x1y", "sifre": "kisa"}, {**yeni, "hedef": "a b"}):
        assert iste(taban, "/api/hesaplar", kotu)[0] == 400, kotu
    h = iste(taban, "/api/hesaplar")[1]
    assert [k["kullanici"] for k in h["kisiler"]] == ["yonetici", "kapici"] and h["dosya"].endswith("izinli.db")
    assert "scrypt" not in json.dumps(h), "sifre ozeti disari verilmemeli"
    g = p.hesaplar.giris("kapici", "Kapici-123", "a")[0]
    assert iste(taban, "/api/hesaplar/sifre", {"hedef": "kapici", "sifre": "Yeni-12345"})[0] == 200
    assert iste(taban, "/api/ben", oturum=g)[0] == 401
    g = p.hesaplar.giris("kapici", "Yeni-12345", "a")[0]
    assert iste(taban, "/api/hesaplar/durum", {"hedef": "kapici", "aktif": False})[0] == 200
    assert iste(taban, "/api/ben", oturum=g)[0] == 401 and p.hesaplar.giris("kapici", "Yeni-12345", "a") is None
    assert iste(taban, "/api/hesaplar/durum", {"hedef": "kapici", "aktif": True})[0] == 200
    assert iste(taban, "/api/ben", oturum=g)[0] == 401 and p.hesaplar.giris("kapici", "Yeni-12345", "a")
    for yol, govde in (("durum", {"hedef": "yonetici", "aktif": False}), ("sifre", {"hedef": "yonetici", "sifre": "Baska-12345"}),
                       ("durum", {"hedef": "yok", "aktif": False}), ("durum", {"hedef": "kapici"}), ("sifre", {"hedef": "yok", "sifre": "Baska-12345"})):
        assert iste(taban, "/api/hesaplar/" + yol, govde)[0] == 400, (yol, govde)
    kayit = json.dumps(iste(taban, "/api/islemler")[1])
    assert "kapici" in kayit and "Yeni-12345" not in kayit and "Kapici-123" not in kayit
    kapat(s, r)


def test_kayit_ol_ve_onay():
    taban, p, s, r = kur()
    k = {"kullanici": "ayse", "sifre": SIFRE, "ad": "Ayşe", "daire": "B-12", "rol": "yonetici", "onay": 1, "aktif": 1}
    giris = {"kullanici": "ayse", "sifre": SIFRE}
    for kotu in ({**k, "ad": " "}, {**k, "daire": None}, {**k, "sifre": SIFRE[:4]}, {**k, "kullanici": auth.YONETICI}, {**k, "kullanici": "a b"}):
        assert iste(taban, "/api/kayit_ol", kotu, oturum=None)[0] == 400, kotu
    assert iste(taban, "/api/kayit_ol", k, oturum=None)[0] == 200
    b = [x for x in iste(taban, "/api/hesaplar")[1]["kisiler"] if x["kullanici"] == "ayse"][0]
    assert (b["rol"], b["onay"], b["aktif"], b["daire_notu"]) == ("sakin", 0, 0, "B-12"), "kisi kendine rol/onay veremez"
    kod, c = iste(taban, "/api/giris", giris, oturum=None)
    assert kod == 403 and "onay" in c["hata"]
    assert iste(taban, "/api/giris", {**giris, "sifre": "yanlis"}, oturum=None)[0] == 401
    assert iste(taban, "/api/hesaplar/durum", {"hedef": "ayse", "aktif": True})[0] == 400, "onay atlanamaz"
    p.hesaplar.sifre_sifirla("ayse", SIFRE)
    assert iste(taban, "/api/giris", giris, oturum=None)[0] == 403
    assert iste(taban, "/api/hesaplar/onayla", {"hedef": "ayse", "rol": "patron"})[0] == 400
    assert iste(taban, "/api/hesaplar/onayla", {"hedef": "ayse", "rol": "sakin"})[0] == 200
    assert iste(taban, "/api/giris", giris, oturum=None)[1]["rol"] == "sakin"
    # onayli hesap reddedilip silinemez, yeniden onaylanip rolu yukseltilemez
    assert iste(taban, "/api/hesaplar/reddet", {"hedef": "ayse"})[0] == 400
    assert iste(taban, "/api/hesaplar/onayla", {"hedef": "ayse", "rol": "yonetici"})[0] == 400
    assert iste(taban, "/api/kayit_ol", {**k, "kullanici": "veli"}, oturum=None)[0] == 200
    assert iste(taban, "/api/hesaplar/reddet", {"hedef": "veli"})[0] == 200
    assert iste(taban, "/api/giris", {**giris, "kullanici": "veli"}, oturum=None)[0] == 401
    kodlar = [iste(taban, "/api/kayit_ol", {**k, "kullanici": f"kisi{i}"}, oturum=None)[0] for i in range(12)]
    assert 429 in kodlar, kodlar
    kapat(s, r)


def test_yonetici_yokken_kayit_alinmaz():
    taban, p, s, r = kur(girisli=False)
    assert iste(taban, "/api/kayit_ol", {"kullanici": "ayse", "sifre": SIFRE, "ad": "A", "daire": "1"})[0] == 400
    assert iste(taban, "/api/giris")[1]["kurulum"] is True
    kapat(s, r)


def test_eski_hesaplar_onayli_tasinir():
    from app.adapters import database
    yol = os.path.join(tempfile.mkdtemp(), "a.db")
    tam = database.SEMALAR
    try:
        database.SEMALAR = tam[:2]
        database.hazirla(yol)
        with database.baglan(yol, yaz=True) as b:
            b.execute("INSERT INTO kisiler (kullanici, rol, sifre, eklenme) VALUES ('eski', 'yonetici', ?, 'x')", (auth.sifre_ozeti(SIFRE),))
    finally:
        database.SEMALAR = tam
    database.hazirla(yol)
    assert auth.Hesaplar(yol).giris("eski", SIFRE, "z")


def test_sifre_degisince_diger_oturumlar_kapanir():
    taban, p, s, r = kur()
    diger = p.hesaplar.giris("yonetici", SIFRE, "x")[0]
    assert iste(taban, "/api/sifre", {"eski": "yanlis", "yeni": "Yeni-123456"})[0] == 400
    assert iste(taban, "/api/sifre", {"eski": SIFRE, "yeni": "Yeni-123456"})[0] == 200
    assert iste(taban, "/api/ben")[0] == 200 and iste(taban, "/api/ben", oturum=diger)[0] == 401
    assert p.hesaplar.giris("yonetici", SIFRE, "x") is None
    p.hesaplar.sifre_sifirla("yonetici", SIFRE)  # unutulan sifre: butun oturumlar kapanir
    assert iste(taban, "/api/ben")[0] == 401 and p.hesaplar.giris("yonetici", SIFRE, "x")
    kapat(s, r)


def test_suresi_dolan_ve_kapatilan_hesap():
    taban, p, s, r = kur()
    g = kisi_ekle(p, "gorevli", auth.GOREVLI)
    b = sqlite3.connect(p.liste.yol)
    b.execute("UPDATE kisiler SET aktif = 0 WHERE kullanici = 'gorevli'")
    b.execute("UPDATE oturumlar SET bitis = ? WHERE kisi_id = 1", (time.time() - 1,))
    b.commit(); b.close()
    assert iste(taban, "/api/ben", oturum=g)[0] == 401 and iste(taban, "/api/ben")[0] == 401
    assert p.hesaplar.giris("gorevli", SIFRE, "y") is None
    kapat(s, r)


def test_gorevli_son_24_saat():
    taban, p, s, r = kur()
    g = kisi_ekle(p, "gorevli", auth.GOREVLI)
    an = datetime.now()
    zamanlar = (an - timedelta(hours=1), an - timedelta(hours=25))
    yeni, eski = adlar = [f"34AB12_{z:%Y-%m-%d_%H-%M-%S}.jpg" for z in zamanlar]
    for ad, z in zip(adlar, zamanlar):
        with open(os.path.join(p.kayit_klasoru, ad), "wb") as f:
            f.write(b"\xff\xd8")
        with open(p.csv, "a", encoding="utf-8") as f:
            f.write(f"34 AB 12;{z:%Y-%m-%d};{z:%H:%M:%S};Turkiye;IZINSIZ;3;1;1;karar;{ad}\n")
    assert iste(taban, "/kayit/" + yeni, oturum=g)[0] == 200 and iste(taban, "/kayit/" + eski, oturum=g)[0] == 403
    assert iste(taban, "/kayit/" + eski)[0] == 200
    sinir = f"{an - timedelta(hours=24):%Y-%m-%d %H:%M:%S}"
    gorulen = iste(taban, "/api/gecisler", oturum=g)[1]
    assert yeni in [x["dosya"] for x in gorulen] and all(f"{x['tarih']} {x['saat']}" >= sinir for x in gorulen)
    kapat(s, r)


def test_islem_kaydi():
    taban, p, s, r = kur()
    iste(taban, "/api/izinli", {"plaka": "34ABC123"})
    iste(taban, "/api/bariyer/ac", {"aciklama": "kurye"})
    iste(taban, "/api/giris", {"kullanici": "yonetici", "sifre": "Yanlis-Sifre"}, oturum=None)
    k = iste(taban, "/api/islemler")[1]
    assert [(x["kullanici"], x["islem"], x["sonuc"]) for x in k] == [
        ("yonetici", "giris", "hata 401"), ("yonetici", "bariyer/ac", "tamam"), ("yonetici", "izinli", "tamam")], k
    assert k[1]["ayrinti"] == "kurye", "elle acmanin nedeni kayitta gorunmeli"
    assert k[2]["ayrinti"] == "34ABC123" and "Yanlis-Sifre" not in json.dumps(k)
    kapat(s, r)


def test_kayit_yazilamazsa_bariyer_acilmaz():
    taban, p, s, r = kur()

    def bozuk(*a, **k):
        raise sqlite3.OperationalError("disk dolu")

    p.islemler.basla = bozuk
    assert iste(taban, "/api/bariyer/ac", {"aciklama": "test"})[0] == 500 and 5 not in r.kart["istekler"]
    kapat(s, r)


def test_yerel_anahtar():
    taban, p, s, r = kur()
    p.yonetici.durdur = lambda *a: None
    yol = os.path.join(p.kayit_klasoru, "anahtar.txt")
    p.yerel_anahtari_yaz(yol)
    p.yerel_anahtari_yaz(yol)  # ikinci acilista da yazilabilmeli
    with open(yol) as f:
        b = {"X-Yerel-Anahtar": f.read()}
    assert ham(taban, "/api/okuma", None, b)[0] == 200 and ham(taban, "/api/okuma/durdur", {}, b)[0] == 200
    assert ham(taban, "/api/izinli", None, b)[0] == 403 and ham(taban, "/api/bariyer/ac", {}, b)[0] == 403
    assert ham(taban, "/api/okuma", None, {"X-Yerel-Anahtar": "yanlis"})[0] == 401
    assert ham(taban, "/api/okuma", None, {**b, "Host": "kotu.example"})[0] == 401
    kapat(s, r)


def test_https():
    taban, p, s, r = kur()
    d = tempfile.mkdtemp()
    crt, key = tls.hazirla(d, ["localhost", "127.0.0.1"])
    once = os.path.getmtime(crt)
    assert tls.hazirla(d, ["localhost"]) == (crt, key) and os.path.getmtime(crt) == once, "gereksiz yere yenilenmemeli"
    ag = P.sunucu_kur(p, "0.0.0.0", 0, (crt, key))
    threading.Thread(target=ag.serve_forever, daemon=True).start()
    adres = f"https://127.0.0.1:{ag.server_address[1]}"
    ctx = ssl.create_default_context(cafile=crt)  # ad ve imza dogrulamasi acik
    kod, b, _ = ham(adres, "/api/giris", {"kullanici": "yonetici", "sifre": SIFRE}, ctx=ctx)
    assert kod == 200 and b["Set-Cookie"].startswith("__Host-oturum=") and "Secure" in b["Set-Cookie"]
    cerez = {"Cookie": b["Set-Cookie"].split(";")[0]}
    assert ham(adres, "/api/ben", None, cerez, ctx)[0] == 200 and ham(adres, "/api/ben", None, None, ctx)[0] == 401
    # yerel ayricaliklar agdan gecmez
    assert ham(adres, "/api/okuma", None, {"X-Yerel-Anahtar": p.yerel_anahtar}, ctx)[0] == 401
    assert ham(adres, "/api/ilk_kurulum", {"kullanici": "baska", "sifre": SIFRE}, None, ctx)[0] == 403
    ag.shutdown(); kapat(s, r)


def posta_kur(p):
    """Sahte e-posta sunucusu: gidenler listeye yazilir."""
    giden = []
    p.postaci.kurulu_mu = lambda: True
    P.credentials.kaydet("site@example.com", "sahte", p.postaci.kimlik_dosyasi)
    p.postaci.gonderici = lambda kimlik, kime, konu, metin: giden.append((kime, konu, metin))
    return giden


def test_eposta_kayit_bildirimleri():
    taban, p, s, r = kur()
    giden = posta_kur(p)
    assert iste(taban, "/api/hesaplar/eposta", {"hedef": "yonetici", "eposta": "Y@example.com"})[0] == 200
    k = {"kullanici": "ayse", "sifre": SIFRE, "ad": "http://kotu.example", "daire": "1", "eposta": "ayse@example.com"}
    for kotu in ("a@b", "a@b.c\nBcc: x@y.z", "a@b.c,d@e.f", "x" * 130 + "@a.b"):
        assert iste(taban, "/api/kayit_ol", {**k, "eposta": kotu}, oturum=None)[0] == 400, kotu
    for ad in ("ayse", "veli"):
        assert iste(taban, "/api/kayit_ol", {**k, "kullanici": ad, "eposta": ad + "@example.com"}, oturum=None)[0] == 200
    assert iste(taban, "/api/hesaplar/onayla", {"hedef": "ayse", "rol": "sakin"})[0] == 200
    assert iste(taban, "/api/hesaplar/reddet", {"hedef": "veli"})[0] == 200
    assert p.postaci.gonder_bekleyenleri() == 4 and p.postaci.gonder_bekleyenleri() == 0
    assert [g[0] for g in giden] == ["y@example.com", "y@example.com", "ayse@example.com", "veli@example.com"]
    assert "onaylandı" in giden[2][1] and "reddedildi" in giden[3][1]
    assert not any("kotu" in g[2] or SIFRE in g[2] for g in giden)
    kapat(s, r)


def test_eposta_kurulu_degilken():
    taban, p, s, r = kur()
    assert iste(taban, "/api/giris", oturum=None)[1]["eposta"] is False
    assert iste(taban, "/api/sifre_unuttum", {"kullanici": "yonetici"}, oturum=None)[0] == 400
    k = {"kullanici": "ayse", "sifre": SIFRE, "ad": "A", "daire": "1", "eposta": "a@example.com"}
    assert iste(taban, "/api/kayit_ol", k, oturum=None)[0] == 200
    assert iste(taban, "/api/hesaplar/onayla", {"hedef": "ayse", "rol": "sakin"})[0] == 200
    assert p.postaci.bilgi()["bekleyen"] == 0
    kapat(s, r)


def test_kodla_sifre_yenileme():
    taban, p, s, r = kur()
    giden = posta_kur(p)
    p.hesaplar.ekle("ayse", SIFRE, auth.SAKIN, eposta="a@example.com")
    p.hesaplar.eposta_degistir("yonetici", "y@example.com")
    p.hesaplar.ekle("postasiz", SIFRE, auth.SAKIN)
    oturum = p.hesaplar.giris("ayse", SIFRE, "x")[0]
    cevaplar = {str(iste(taban, "/api/sifre_unuttum", {"kullanici": k}, oturum=None)) for k in ("ayse", "yonetici", "postasiz", "hicyok")}
    assert len(cevaplar) == 1, "cevap hesabin varligini belli ediyor"
    p.postaci.gonder_bekleyenleri()
    assert [g[0] for g in giden] == ["a@example.com"], "yonetici sifresi e-postayla yenilenmez"
    kod = re.search(r"\d{8}", giden[0][2])[0]
    yeni = {"kullanici": "ayse", "kod": kod, "sifre": "Yepyeni-999"}
    assert iste(taban, "/api/sifre_yenile", {**yeni, "sifre": "kisa"}, oturum=None)[0] == 400
    assert iste(taban, "/api/sifre_yenile", {**yeni, "kod": "x"}, oturum=None)[0] == 400
    assert iste(taban, "/api/sifre_yenile", {**yeni, "kullanici": "yonetici"}, oturum=None)[0] == 400
    assert iste(taban, "/api/sifre_yenile", yeni, oturum=None)[0] == 200
    assert p.hesaplar.oturum(oturum) is None and p.hesaplar.giris("ayse", "Yepyeni-999", "x") and not p.hesaplar.giris("ayse", SIFRE, "x")
    assert iste(taban, "/api/sifre_yenile", yeni, oturum=None)[0] == 400, "kod ikinci kez kullanildi"
    p.postaci.gonder_bekleyenleri()
    assert "değişti" in giden[-1][1]
    kapat(s, r)


def test_kod_deneme_siniri_ve_suresi():
    taban, p, s, r = kur()
    giden = posta_kur(p)
    p.hesaplar.ekle("ayse", SIFRE, auth.SAKIN, eposta="a@example.com")

    def kod_al():
        p.hesaplar.kod_gonder("ayse", "ip")
        p.postaci.gonder_bekleyenleri()
        return re.search(r"\d{8}", giden[-1][2])[0]

    def dene(kod, ip):
        try:
            p.hesaplar.kodla_yenile("ayse", kod, "Yepyeni-999", ip)
            return True
        except ValueError:
            return False
    kod = kod_al()
    assert not any(dene("yanlis", f"ip{i}") for i in range(5)) and not dene(kod, "ip9"), "5 yanlistan sonra dogru kod da gecmez"
    kod = kod_al()
    with sqlite3.connect(p.liste.yol) as b:
        b.execute("UPDATE sifre_kodlari SET bitis = 1")
    assert not dene(kod, "ip10")
    kod = kod_al()
    p.hesaplar.eposta_degistir("ayse", "yeni@example.com")
    assert not dene(kod, "ip11"), "eski adrese giden kod gecmemeli"
    kod = kod_al()
    p.hesaplar.durum_degistir(1, "ayse", False)
    assert not dene(kod, "ip12"), "kapali hesap yenilenemez"
    kod_al_hata = 0
    for i in range(3):
        try:
            p.hesaplar.kod_gonder("ayse", f"baska{i}")
        except auth.CokDeneme:
            kod_al_hata += 1
    assert kod_al_hata == 2, "hesap basina 5 kod"
    kapat(s, r)


def test_yanlis_sifre_uyarisi_saatte_bir():
    taban, p, s, r = kur()
    giden = posta_kur(p)
    p.hesaplar.ekle("ayse", SIFRE, auth.SAKIN, eposta="a@example.com")
    p.hesaplar.eposta_degistir("yonetici", "y@example.com")
    for i in range(4):
        iste(taban, "/api/giris", {"kullanici": "ayse", "sifre": "x"}, oturum=None)
    p.postaci.gonder_bekleyenleri()
    assert not giden, "her yanlista e-posta gitmemeli"
    iste(taban, "/api/giris", {"kullanici": "ayse", "sifre": "x"}, oturum=None)
    p.hesaplar.kilit_uyarisi("ayse", "ip")
    p.hesaplar.kilit_uyarisi("hicyok", "ip")
    p.postaci.gonder_bekleyenleri()
    assert sorted(g[0] for g in giden) == ["a@example.com", "y@example.com"]
    kapat(s, r)


def test_internet_kesilince_kuyrukta_bekler():
    import smtplib
    taban, p, s, r = kur()
    giden = posta_kur(p)
    calisan = p.postaci.gonderici

    def ekle(kime):
        with P.mailer.database.baglan(p.liste.yol, yaz=True) as b:
            P.mailer.kuyruga(b, kime, "k", "m")

    def kopuk(*a):
        raise OSError("ag yok")

    def red(kimlik, kime, *a):
        if kime == "yok@example.com":
            raise smtplib.SMTPRecipientsRefused({kime: (550, b"yok")})
        calisan(kimlik, kime, *a)
    ekle("a@example.com")
    p.postaci.gonderici = kopuk
    assert p.postaci.gonder_bekleyenleri() == 0 and p.postaci.bilgi()["bekleyen"] == 1 and p.postaci.son_hata
    p.postaci.gonderici = red
    assert p.postaci.gonder_bekleyenleri() == 0, "hemen yeniden denenmez"
    with sqlite3.connect(p.liste.yol) as b:
        b.execute("UPDATE postalar SET sonraki = 0")
    ekle("yok@example.com"); ekle("b@example.com")
    assert p.postaci.gonder_bekleyenleri() == 2 and p.postaci.bilgi()["bekleyen"] == 0
    assert [g[0] for g in giden] == ["a@example.com", "b@example.com"] and not p.postaci.son_hata
    kapat(s, r)


def test_eposta_kurulum_ekrani():
    import smtplib
    dosya = os.path.join(tempfile.mkdtemp(), "k.bin")

    def red(*a):
        raise smtplib.SMTPAuthenticationError(535, b"hayir")
    try:
        P.mailer.kurulum_ekrani(dosya, lambda m: "a@gmail.com", lambda m: "abcd efgh", red)
        assert False
    except ValueError as e:
        assert "Gmail" in str(e) and not os.path.exists(dosya)
    P.mailer.kurulum_ekrani(dosya, lambda m: "a@gmail.com", lambda m: "abcd efgh", lambda *a: None)
    assert P.credentials.yukle(dosya) == ("a@gmail.com", "abcdefgh")
    with open(dosya, "rb") as f:
        assert b"abcdefgh" not in f.read()


if __name__ == "__main__":
    testler = [(ad, f) for ad, f in globals().items() if ad.startswith("test_")]
    hata = 0
    for ad, f in testler:
        try:
            f()
            print(f"GECTI  {ad}")
        except Exception as e:
            hata += 1
            print(f"KALDI  {ad}: {type(e).__name__} {e}")
    print(f"\n{len(testler) - hata}/{len(testler)} test gecti")
    raise SystemExit(1 if hata else 0)
