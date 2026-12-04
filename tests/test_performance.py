"""Asama 1 (performans) testleri: islem kapisi, hareket, arac sensoru, canli yayin izleyici kontrolu,
olcum ve ilgi alani. Kameraya/role'ye dokunmaz.  Calistir: .venv\\Scripts\\python.exe tests\\test_performance.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku

import socket
import time
import urllib.request

import cv2
import numpy as np

from app.edge.live_stream import CanliYayin, YayinUretici
from app.edge.motion_gate import AracSensoru, HareketAlgilayici, IslemKapisi


def _kare(x=None, parlaklik=100):
    k = np.full((720, 1280, 3), parlaklik, np.uint8)
    if x is not None:
        cv2.rectangle(k, (x, 300), (x + 250, 500), (20, 20, 220), -1)  # "arac"
    return k


def test_sabit_goruntude_hareket_yok():
    h = HareketAlgilayici()
    assert [h.hareket_var_mi(_kare()) for _ in range(10)] == [False] * 10


def test_hareket_eden_nesne_algilanir():
    h = HareketAlgilayici()
    for _ in range(5):
        h.hareket_var_mi(_kare())
    assert h.hareket_var_mi(_kare(400)) is True


def test_yavas_isik_degisimine_uyum():
    h = HareketAlgilayici()
    sonuc = [h.hareket_var_mi(_kare(parlaklik=100 + i // 2)) for i in range(60)]  # ~1 seviye/2 kare
    assert not any(sonuc[5:]), sonuc


def test_kapi_bosta_sadece_periyodik_tarar():
    kapi = IslemKapisi(HareketAlgilayici(), bekleme_sn=3.0, bos_tarama_araligi=2.0)
    taranan = [t for t in [i * 0.1 for i in range(60)] if kapi.islenmeli_mi(_kare(), t, False)]
    # 6 sn bosta: ilk kare + her 2 sn'de bir -> 3-4 tarama (eskisi: ~72 tarama)
    assert 2 <= len(taranan) <= 4, taranan


def test_kapi_harekette_ve_bekleme_suresinde_acik():
    # 10 kare/sn akis: 1. sn'de arac gelir ve durur; duran arac zamanla arka plana karisir.
    kapi = IslemKapisi(HareketAlgilayici(), bekleme_sn=3.0, bos_tarama_araligi=100)
    sonuc = {}
    for i in range(150):
        t = round(i * 0.1, 1)
        sonuc[t] = (kapi.islenmeli_mi(_kare(400 if t >= 1.0 else None), t, False), kapi.sebep)
    assert sonuc[0.5][0] is False                               # bos sahne
    assert sonuc[1.0] == (True, "hareket")                      # arac geldi
    assert sonuc[3.5][0] is True                                # durdu ama bekleme/uyum suresi icinde
    assert sonuc[14.9] == (False, "bekleme"), sonuc[14.9]       # duran arac arka plan oldu, bekleme bitti
    assert kapi.islenmeli_mi(_kare(400), 15.0, True) and kapi.sebep == "takip"  # takip edilen plaka varsa acik


def test_kapisiz_mod_her_zaman_tarar():
    kapi = IslemKapisi(None)
    assert all(kapi.islenmeli_mi(_kare(), t, False) for t in (0, 0.1, 0.2))


def test_arac_sensoru_hareketin_yerine_gecer():
    from tests.test_gate import sahte_kart
    sunucu, role = sahte_kart()
    sunucu.kart["girisler"] = [False] * 8
    sensor = AracSensoru(role, giris=1, aralik=0.05)
    kapi = IslemKapisi(HareketAlgilayici(), sensor, bekleme_sn=0.5, bos_tarama_araligi=100)
    time.sleep(0.2)
    kapi.islenmeli_mi(_kare(), 0.0, False)
    assert not kapi.islenmeli_mi(_kare(400), 0.1, False), "sensor varken goruntudeki hareket tetiklememeli"
    sunucu.kart["girisler"][0] = True   # DI1: arac geldi
    time.sleep(0.2)
    assert kapi.islenmeli_mi(_kare(), 10.0, False) and kapi.sebep == "sensor"
    sensor.durdur(); sunucu.shutdown()


def test_sensor_kopunca_harekete_doner():
    class Bozuk:
        def girisler(self):
            raise OSError("kart yok")
    sensor = AracSensoru(Bozuk(), giris=1, aralik=0.05)
    kapi = IslemKapisi(HareketAlgilayici(), sensor, bekleme_sn=0.5, bos_tarama_araligi=100)
    for i in range(5):
        kapi.islenmeli_mi(_kare(), i * 0.1, False)
    assert kapi.islenmeli_mi(_kare(400), 1.0, False) and kapi.sebep == "hareket"
    sensor.durdur()


def test_canli_yayin_izleyici_yokken_kare_uretmez():
    y = CanliYayin(port=0)
    assert y.baslat()
    port = y._sunucu.server_address[1]
    assert y.gerekli_mi() is False, "izleyici yokken kodlama yapilmamali"
    s = socket.create_connection(("127.0.0.1", port), timeout=3)
    s.sendall(b"GET /canli.mjpg HTTP/1.1\r\nHost: x\r\n\r\n")
    time.sleep(0.3)
    assert y.izleyici_sayisi() == 1 and y.gerekli_mi() is True
    s.close()
    y.guncelle(b"\xff\xd8x\xff\xd9")  # yazma denemesi kopuk baglantiyi fark ettirir
    time.sleep(0.5)
    y.guncelle(b"\xff\xd8y\xff\xd9")
    time.sleep(0.5)
    assert y.izleyici_sayisi() == 0, y.izleyici_sayisi()
    y.durdur()


def test_uretici_plaka_okumayi_beklemez_ve_hatada_durmaz():
    y = CanliYayin(port=0, fps=100)
    y._izleyici = 1
    sayac, cizilen = [0], []

    def al():  # 'kamera': her cagrida yeni kare, 3'ten sonra donar
        sayac[0] = min(3, sayac[0] + 1)
        return sayac[0], float(sayac[0])

    def hazirla(kare, zaman):
        cizilen.append(kare)
        if kare == 1:
            raise ValueError("bozuk kare")
        return b"\xff\xd8" + bytes([kare])

    u = YayinUretici(y, al, hazirla)
    time.sleep(0.6)  # 'plaka okuma' mesgul; kareler yine de uretilmeli
    assert cizilen == [1, 2, 3], cizilen  # hata uretimi durdurmaz, donmus kare yeniden uretilmez
    assert y._jpg == b"\xff\xd8\x03"
    u.durdur()
    assert not u.is_parcacigi.is_alive()


def test_uretici_izleyici_yokken_calismaz():
    y = CanliYayin(port=0)
    istenen = []
    u = YayinUretici(y, lambda: (1, time.time()), lambda k, z: istenen.append(k))
    time.sleep(0.2)
    u.durdur()
    assert not istenen


def test_anlik_istek_kisa_sureli_uretim_ister():
    y = CanliYayin(port=0)
    y.baslat()
    port = y._sunucu.server_address[1]

    def uretici():
        for _ in range(40):
            if y.gerekli_mi():
                y.guncelle(b"\xff\xd8kare\xff\xd9")
            time.sleep(0.05)
    import threading
    threading.Thread(target=uretici, daemon=True).start()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/anlik.jpg", timeout=5) as c:
        assert c.read() == b"\xff\xd8kare\xff\xd9"
    y.durdur()


def test_olcum_degerleri():
    from app.edge import anpr_service as p
    o = p.Olcum(pencere_sn=1.0)
    for _ in range(20):
        o.kare()
    for _ in range(5):
        o.islem(40)
    d = o.degerler()
    assert d["gelen_fps"] == 20 and d["islenen_fps"] == 5 and d["ortalama_islem_ms"] == 40, d


def test_kamera_kare_hizi_ana_donguden_bagimsiz_olculur():
    from app.edge import anpr_service as p
    sayac = [0]
    o = p.Olcum(pencere_sn=1.0, kamera_sayaci=lambda: sayac[0])
    o._t0 -= 2.0          # 2 sn gecmis gibi
    sayac[0] = 40         # goruntu alma is parcacigi 2 sn'de 40 kare aldi (ana dongu hic kare gormese bile)
    d = o.degerler()
    assert 19 <= d["kamera_fps"] <= 21 and d["gelen_fps"] == 0, d


def test_ilgi_alani_ayari():
    from app.edge import anpr_service as p
    eski = _os.environ.pop("PLAKA_ILGI_ALANI", None)
    try:
        _os.environ["PLAKA_ILGI_ALANI"] = "0.25,0.5,0.75,1.0"
        assert p._ilgi_alani_oku() == (0.25, 0.5, 0.75, 1.0)
        _os.environ["PLAKA_ILGI_ALANI"] = "0.8,0.5,0.2,1.0"   # gecersiz (x1 > x2)
        assert p._ilgi_alani_oku() is None
        p._ILGI_ALANI_ETKIN = (0.25, 0.5, 0.75, 1.0)
        assert p.ilgi_alani_piksel((1296, 2304, 3)) == (576, 648, 1728, 1296)
    finally:
        p._ILGI_ALANI_ETKIN = None
        _os.environ.pop("PLAKA_ILGI_ALANI", None)
        if eski is not None:
            _os.environ["PLAKA_ILGI_ALANI"] = eski


def test_kamera_saati_yok_sayilir():
    from app.edge import anpr_service as p
    sekil = (720, 1280, 3)
    assert p.yoksayilir((945, 655, 1255, 690), sekil)      # sag alttaki tarih/saat yazisi
    assert not p.yoksayilir((560, 500, 720, 545), sekil)   # ortadaki plaka
    assert not p.yoksayilir((900, 560, 1060, 600), sekil)  # sag alta yakin ama disarida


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
