"""Kapi-bulut esitleme testleri (iki gercek HTTP sunucusu, gecici klasor, sahte role).
Calistir: .venv\\Scripts\\python.exe tests\\test_cloud.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import csv
import json
import os
import tempfile
import threading
import time
import urllib.error

from app.web import cloud
from app.adapters import credentials
from app.web import dashboard
from app.adapters import door_sync
from app.adapters.allowlist import IzinliListe

FOTO = "34ABC123_2026-12-01_10-00-00.jpg"


class Role:
    def __init__(self):
        self.son_hata, self.acilma, self.calisir = "", 0, True

    def baglanti_var_mi(self):
        return self.calisir

    def darbe(self, *a):
        self.acilma += 1
        self.son_hata = "" if self.calisir else "kart yok"
        return self.calisir


def satir_ekle(panel, plaka="34 ABC 123", saat="10:00:00", dosya=""):
    yeni = not os.path.exists(panel.csv)
    with open(panel.csv, "a", encoding="utf-8-sig" if yeni else "utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        if yeni:
            w.writerow(cloud.SUTUNLAR)
        w.writerow([plaka, "2026-12-01", saat, "Turkiye", "ACILDI", "3", "1.00", "0.99", "karar", dosya])


def kur(kapi_listesi=("34ABC123",), bulut_listesi=()):
    d = tempfile.mkdtemp()
    b = cloud.Bulut(IzinliListe(os.path.join(d, "bulut.db")), os.path.join(d, "bulut_kayit"))
    k = dashboard.Panel(IzinliListe(os.path.join(d, "kapi.db")), Role(), os.path.join(d, "kapi_kayit"), os.path.join(d, "yok.jpg"))
    os.makedirs(k.kayit_klasoru)
    k.durum = lambda: {"role": True, "kamera": True, "okuma_programi": True}
    for liste, plakalar in ((k.liste, kapi_listesi), (b.liste, bulut_listesi)):
        for p in plakalar:
            liste.ekle_veya_guncelle({"plaka": p, "ad": "x"})
    anahtar = cloud.anahtar_uret(b.liste.yol)
    s = cloud.kapi_sunucusu(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    e = door_sync.Esitleyici(k, f"http://127.0.0.1:{s.server_address[1]}", anahtar)
    return b, k, e, s


def esitle(e):
    for _ in range(30):
        if not e.tur():
            return
    raise AssertionError("esitleme bitmedi")


def plakalar(liste):
    return sorted(x["plaka"] for x in liste.hepsi())


def bulutta(b):
    return [x["plaka"] + x["saat"] for x in b.panel.gecisler()]


def test_ilk_baglantida_kapi_listesi_silinmez():
    b, k, e, s = kur(("34ABC123", "06XY99"), ("35AA111",))
    esitle(e)
    assert plakalar(b.liste) == plakalar(k.liste) == ["06XY99", "34ABC123", "35AA111"]
    assert b.liste.ozet() == k.liste.ozet()
    s.shutdown()


def test_liste_buluttan_degisir():
    b, k, e, s = kur()
    esitle(e)
    b.liste.ekle_veya_guncelle({"plaka": "06 XY 99", "bitis": "2030-01-01"})
    b.liste.sil("34ABC123")
    esitle(e)
    assert plakalar(k.liste) == ["06XY99"] and k.liste.kontrol("06XY99")[0] and not k.liste.kontrol("34ABC123")[0]
    b.liste.sil("06XY99")
    esitle(e)
    assert plakalar(k.liste) == [], "bulutta bilerek bosaltilan liste kapida da bosalir"
    s.shutdown()


def test_bozuk_liste_kabul_edilmez():
    b, k, e, s = kur()
    esitle(e)
    asil = e._gonder
    for bozuk in ("x", [1], [{"plaka": "06XY99"}, {"plaka": "!"}], [{"plaka": 5}], [{"plaka": "06XY99", "bitis": "yarin"}], None):
        e._gonder = lambda yol, veri: {"tamam": True, "liste": bozuk}
        try:
            e.tur()
            assert False, bozuk
        except ValueError:
            pass
        assert plakalar(k.liste) == ["34ABC123"]
    e._gonder = asil
    s.shutdown()


def test_gecis_ve_foto_gider():
    b, k, e, s = kur()
    with open(os.path.join(k.kayit_klasoru, FOTO), "wb") as f:
        f.write(b"\xff\xd8\xfffoto")
    satir_ekle(k, dosya=FOTO)
    satir_ekle(k, saat="10:05:00", dosya="34ABC123_2026-12-01_10-05-00.jpg")  # fotografi kayip
    satir_ekle(k, saat="bozuk")
    for i in range(12):
        satir_ekle(k, saat=f"11:00:{i:02d}")
    esitle(e)
    assert len(bulutta(b)) == 14 and e.bekleyenler() == []
    with open(os.path.join(b.kayit_klasoru, FOTO), "rb") as f:
        assert f.read() == b"\xff\xd8\xfffoto"
    s.shutdown()


def test_internet_kesilince_kayit_bekler():
    b, k, e, s = kur()
    esitle(e)
    port = s.server_address[1]
    s.shutdown(); s.server_close()
    satir_ekle(k)
    try:
        e.tur()
        assert False
    except OSError as h:
        assert "bekliyor" in door_sync.hata_yazisi(h)
    assert k.liste.kontrol("34ABC123")[0], "internet yokken izin kontrolu calisir"
    # kapi programi yeniden baslasa da bekleyen kaybolmaz
    e = door_sync.Esitleyici(k, e.adres, e.anahtar)
    assert len(e.bekleyenler()) == 1
    s = cloud.kapi_sunucusu(b, port)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    esitle(e)
    assert bulutta(b) == ["34 ABC 12310:00:00"]
    s.shutdown()


def test_cevap_kaybolursa_iki_kez_yazilmaz():
    b, k, e, s = kur()
    esitle(e)
    satir_ekle(k)
    asil = e._gonder

    def kayip(yol, veri):
        asil(yol, veri)
        raise OSError("cevap kayboldu")
    e._gonder = kayip
    try:
        e.tur()
        assert False
    except OSError:
        pass
    e._gonder = asil
    assert len(e.bekleyenler()) == 1
    esitle(e)
    assert len(bulutta(b)) == 1
    s.shutdown()


def ac(b, e, turlar=True):
    """Bulut panelinden 'bariyeri ac'; kapi bu sirada esitler."""
    sonuc = []
    t = threading.Thread(target=lambda: sonuc.append(b.panel.bariyeri_ac()))
    t.start()
    son = time.time() + 5
    while turlar and t.is_alive() and time.time() < son:
        e.tur()
        time.sleep(0.02)
    t.join(8)
    return sonuc[0]


def test_uzaktan_bariyer():
    b, k, e, s = kur()
    assert not b.panel.bariyeri_ac() and "ulaşılamıyor" in b.panel.role.son_hata and k.role.acilma == 0
    esitle(e)
    assert ac(b, e) and k.role.acilma == 1
    esitle(e)
    assert k.role.acilma == 1, "bir istek bariyeri bir kez acar"
    assert k.islemler.listele()[0]["kullanici"] == "bulut"
    assert [x["bariyer"] for x in b.panel.gecisler()] == ["ACILDI"], "acilma buluta bir kez yazilir"
    k.role.calisir = False
    assert not ac(b, e) and "kart yok" in b.panel.role.son_hata
    s.shutdown()


def test_bariyer_istegi_eskir():
    b, k, e, s = kur()
    esitle(e)
    eski, cloud.KOMUT_OMRU = cloud.KOMUT_OMRU, 0.3
    try:
        assert not ac(b, e, turlar=False) and "açılmadı" in b.panel.role.son_hata
    finally:
        cloud.KOMUT_OMRU = eski
    esitle(e)
    assert k.role.acilma == 0, "eskiyen istek sonradan calismaz"
    e._komut({"id": "1", "islem": "bariyer_ac"}, gec=True)
    e._komut({"id": "1", "islem": "baska"})
    assert k.role.acilma == 0
    s.shutdown()


def test_kayit_yazilamazsa_bariyer_acilmaz():
    b, k, e, s = kur()
    esitle(e)

    def patla(*a):
        raise OSError("disk dolu")
    k.islemler.basla = patla
    assert not ac(b, e) and k.role.acilma == 0
    s.shutdown()


def test_yanlis_anahtar_ve_bozuk_istek():
    b, k, e, s = kur()
    esitle(e)

    def kod(yol, veri, anahtar=e.anahtar):
        y = door_sync.Esitleyici(k, e.adres, anahtar)
        try:
            y._gonder(yol, veri)
            return 200
        except urllib.error.HTTPError as h:
            return h.code
    for a in ("", "yanlis"):
        assert kod("/kapi/esitle", b"{}", a) == 401 and kod("/kapi/foto/" + FOTO, b"\xff\xd8\xff", a) == 401
    for ad in ("..%2Fx.jpg", "../x.jpg", "x.html", "34ABC123_2026-12-01_10-00-00.jpg/../x"):
        assert kod("/kapi/foto/" + ad, b"\xff\xd8\xff") == 400, ad
    assert kod("/kapi/foto/" + FOTO, b"<html>") == 400
    iyi = ["34 A", "2026-12-01", "10:00:00", "", "", "", "", "", "", ""]
    for satir in (["x"], "x", iyi[:9] + ["../a.jpg"], iyi[:8] + ["a\nb", ""], ["x" * 200] + iyi[1:], [iyi[0], "dun"] + iyi[2:], [1] + iyi[1:]):
        assert kod("/kapi/esitle", json.dumps({"gecisler": [satir]}).encode()) == 400, satir
    for govde in (b"[]", b"{", b'{"gecisler": 5}'):
        assert kod("/kapi/esitle", govde) == 400, govde
    assert kod("/baska", b"{}") == 404 and b.panel.gecisler() == []
    eski = e.anahtar
    cloud.anahtar_uret(b.liste.yol)
    assert kod("/kapi/esitle", b"{}", eski) == 401, "yeni anahtar eskisini gecersiz kilar"
    s.shutdown()


def test_baglanti_kopunca_durum_kirmizi():
    b, k, e, s = kur()
    esitle(e)
    assert b.panel.durum()["kapi"] and b.panel.durum()["kamera"] and b.panel.yonetici.bilgi()["durum"] == "calisiyor"
    b.kapi._son -= 60
    d = b.panel.durum()
    assert not (d["kapi"] or d["kamera"] or d["role"] or d["okuma_programi"])
    s.shutdown()


def test_bulut_panelinde_kamera_yok():
    """Bulut paneli kamera sifresi tutmaz, okumayi baslatmaz, manuel gecisi ikinci kez yazmaz."""
    b, k, e, s = kur()
    p = b.panel
    assert p.okuma_bilgisi()["kayitli_kimlik"] is False and p.onizleme is None and p.canli_url is None
    try:
        p.okumayi_baslat("kullanici", "sifre")
        assert False
    except RuntimeError:
        pass
    p.manuel_gecis_yaz("ACILDI")
    assert p.gecisler() == []
    d = p.durum()
    assert d["kapi"] is False and d["izinli_sayisi"] == 0 and "saat" in d
    s.shutdown()


def test_adres_ve_kurulum():
    for kotu in ("http://ornek.com", "ftp://x", "ornek.com", "https://", "http://localhost.kotu.com"):
        try:
            door_sync.adres_denetle(kotu)
            assert False, kotu
        except ValueError:
            pass
    assert door_sync.adres_denetle("https://ornek.com/ ") == "https://ornek.com"
    dosya = os.path.join(tempfile.mkdtemp(), "b.bin")
    b, k, e, s = kur()
    assert door_sync.bagla(k, dosya) is None and not k.liste_bulutta, "baglanti yoksa eski davranis"
    door_sync.kurulum_ekrani(dosya, lambda m: "https://ornek.com", lambda m: "gizli")
    assert credentials.yukle(dosya) == ("https://ornek.com", "gizli")
    assert door_sync.bagla(k, dosya).adres == "https://ornek.com" and k.liste_bulutta
    s.shutdown()


if __name__ == "__main__":
    testler = [(ad, f) for ad, f in globals().items() if ad.startswith("test_")]
    hata = 0
    for ad, f in testler:
        try:
            f()
            print(f"GECTI  {ad}")
        except Exception as e:
            hata += 1
            import traceback
            traceback.print_exc()
            print(f"KALDI  {ad}: {type(e).__name__} {e}")
    print(f"\n{len(testler) - hata}/{len(testler)} test gecti")
    raise SystemExit(1 if hata else 0)
