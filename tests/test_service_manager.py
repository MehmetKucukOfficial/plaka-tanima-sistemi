"""Panelden plaka okuma yonetimi testleri: SAHTE okuma programi kullanir (kameraya/role'ye dokunmaz),
sifre dosyasi gecici klasorde olusturulur (gercek kamera_kimlik.bin'e dokunmaz).
Calistir: .venv\\Scripts\\python.exe tests\\test_service_manager.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import sys
import tempfile
import textwrap
import time

from app.adapters import credentials
from app.edge.service_manager import OkumaYoneticisi

SAHTE = textwrap.dedent('''
    import os, sys, time
    sayac = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calisma_sayisi.txt")
    n = int(open(sayac).read()) + 1 if os.path.exists(sayac) else 1
    open(sayac, "w").write(str(n))
    mod = os.environ.get("SAHTE_MOD", "normal")
    print("kullanici=" + os.environ.get("PLAKA_KAMERA_KULLANICI", ""))
    print("sifre_dogru=" + str(os.environ.get("PLAKA_KAMERA_SIFRE") == "Gizli-123"))
    print("bariyer_kapali=" + os.environ.get("PLAKA_BARIYER_KAPALI", "0"))
    if mod == "baglanamadi":
        print("Kameraya baglanilamadi.")
        sys.exit(3)
    print("Hazir. sahte okuma")
    if mod == "cokme" and n == 1:
        time.sleep(0.3)
        os._exit(1)
    sys.stdin.read()          # panel 'Durdur' -> stdin kapanir
    print("Plaka okuma durduruldu.")
''')


def kur(mod="normal"):
    d = tempfile.mkdtemp()
    yol = os.path.join(d, "sahte_okuyucu.py")
    with open(yol, "w", encoding="utf-8") as f:
        f.write(SAHTE)
    os.environ["SAHTE_MOD"] = mod
    # gunluk gecici klasore: testler gercek kayitlar/gunluk'e yazmasin
    return OkumaYoneticisi(komut=[sys.executable, yol], klasor=d, gunluk_klasoru=os.path.join(d, "gunluk")), d


def bekle(kosul, sure=8.0):
    bitis = time.time() + sure
    while time.time() < bitis:
        if kosul():
            return True
        time.sleep(0.05)
    return False


def test_baslat_calisiyor_ve_duzgun_durdur():
    y, _ = kur()
    y.baslat("admin", "Gizli-123")
    assert bekle(lambda: y.durum == "calisiyor"), (y.durum, y.son_satirlar)
    satirlar = "\n".join(y.son_satirlar)
    assert "kullanici=admin" in satirlar and "sifre_dogru=True" in satirlar
    assert "Gizli-123" not in " ".join(y.komut), "sifre komut satirinda olmamali"
    y.durdur()
    assert y.durum == "durduruldu" and not y.calisiyor_mu()
    assert bekle(lambda: any("durduruldu" in s for s in y.son_satirlar)), "program duzgun kapanmali (stdin)"


def test_cokunce_yeniden_baslatir():
    y, d = kur("cokme")
    y.baslat("admin", "Gizli-123")
    assert bekle(lambda: y.yeniden_baslatma >= 1, 5), y.son_satirlar
    assert bekle(lambda: y.durum == "calisiyor" and open(os.path.join(d, "calisma_sayisi.txt")).read() == "2", 8), \
        (y.durum, list(y.son_satirlar))
    y.durdur()


def test_baglanamazsa_yeniden_denemez():
    y, d = kur("baglanamadi")
    y.baslat("admin", "yanlis")
    assert bekle(lambda: y.durum == "baglanamadi"), y.durum
    time.sleep(2.5)
    assert open(os.path.join(d, "calisma_sayisi.txt")).read() == "1", "yanlis sifreyle tekrar denememeli"


def test_mesajlarda_sifre_gizlenir_ve_401_anlasilir():
    y, _ = kur()
    y._sifre = "Gizli-123"
    gizli = y._gizle("[rtsp @ 01] rtsp://admin:Gizli-123@192.168.1.211:554/stream0 DESCRIBE failed: 401 Unauthorized")
    assert "Gizli-123" not in gizli and "admin:" not in gizli and "***:***@192.168.1.211" in gizli, gizli
    assert y._gizle("baska yerde Gizli-123 gecti") == "baska yerde *** gecti"


def test_servis_mesajlari_gunluk_dosyasina_yazilir_sifre_gizli():
    y, d = kur()
    y.baslat("admin", "Gizli-123")
    assert bekle(lambda: y.durum == "calisiyor")
    y._satir("rtsp://admin:Gizli-123@192.168.1.211 deneme")   # gizlenmemis metin dogrudan gelse bile
    y._satir("sifre gecti: Gizli-123")
    y.durdur()
    gunluk = os.path.join(d, "gunluk", f"servis_{time.strftime('%Y-%m-%d')}.log")
    icerik = open(gunluk, encoding="utf-8").read()
    assert "Hazir. sahte okuma" in icerik and "***:***@192.168.1.211" in icerik
    assert "Gizli-123" not in icerik, "sifre gunluk dosyasina yazilmamali"


def test_ikinci_kez_baslatilamaz():
    y, _ = kur()
    y.baslat("admin", "Gizli-123")
    try:
        y.baslat("admin", "Gizli-123")
        assert False, "hata bekleniyordu"
    except RuntimeError:
        pass
    y.durdur()


def test_test_modu_aktarilir():
    y, _ = kur()
    y.baslat("admin", "Gizli-123", bariyer_kapali=True)
    assert bekle(lambda: any("bariyer_kapali=1" in s for s in y.son_satirlar))
    y.durdur()


def test_panel_api_sifre_kaydet_kullan_sil():
    from app.web import dashboard as P
    from tests.test_dashboard import iste, kur as panel_kur

    taban, p, s, r = panel_kur()
    y, _ = kur()
    p.yonetici = y
    p.kimlik_dosyasi = os.path.join(tempfile.mkdtemp(), "credentials.bin")
    gercek_once = os.path.getmtime(credentials.DOSYA) if os.path.exists(credentials.DOSYA) else None

    kod, b = iste(taban, "/api/okuma")
    assert kod == 200 and b["durum"] == "durduruldu" and b["kayitli_kimlik"] is False
    # kayitli sifre yokken bos sifre -> hata
    assert iste(taban, "/api/okuma/baslat", {"kullanici": "admin", "sifre": ""})[0] == 400
    # sifreyle baslat + hatirla
    kod, c = iste(taban, "/api/okuma/baslat", {"kullanici": "admin", "sifre": "Gizli-123", "hatirla": True})
    assert kod == 200, c
    assert bekle(lambda: y.durum == "calisiyor")
    kod, b = iste(taban, "/api/okuma")
    assert b["kayitli_kimlik"] is True and b["kullanici"] == "admin"
    assert "Gizli-123" not in str(b), "API sifreyi asla dondurmemeli"
    with open(p.kimlik_dosyasi, "rb") as f:
        assert b"Gizli-123" not in f.read(), "sifre dosyada acik metin olmamali"
    assert iste(taban, "/api/okuma/baslat", {"kullanici": "admin", "sifre": "x"})[0] == 409  # zaten calisiyor
    assert iste(taban, "/api/okuma/durdur", {})[0] == 200 and y.durum == "durduruldu"
    # sifre girmeden: kayitli sifreyle baslar
    assert iste(taban, "/api/okuma/baslat", {"kullanici": "", "sifre": ""})[0] == 200
    assert bekle(lambda: any("sifre_dogru=True" in x for x in y.son_satirlar))
    iste(taban, "/api/okuma/durdur", {})
    # baska siteden baslatma/silme reddedilir
    assert iste(taban, "/api/okuma/baslat", {}, origin="http://kotu.example")[0] == 403
    assert iste(taban, "/api/okuma/kimlik_sil", {}, origin="http://kotu.example")[0] == 403
    assert os.path.exists(p.kimlik_dosyasi)
    # sil
    assert iste(taban, "/api/okuma/kimlik_sil", {})[0] == 200 and not os.path.exists(p.kimlik_dosyasi)
    gercek_sonra = os.path.getmtime(credentials.DOSYA) if os.path.exists(credentials.DOSYA) else None
    assert gercek_once == gercek_sonra, "gercek kamera_kimlik.bin'e dokunulmamali"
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
