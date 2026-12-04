"""Role, izinli liste ve bariyer testleri (gercek karta dokunmaz: sahte Modbus sunucusu kullanir).
Calistir: .venv\\Scripts\\python.exe tests\\test_gate.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import socketserver
import struct
import tempfile
import threading
import time
from datetime import datetime

from app.domain.gate import Bariyer
from app.adapters.allowlist import IzinliListe
from app.adapters.relay import RoleKarti


# --- Sahte Waveshare role karti (Modbus TCP) ---
class _Isleyici(socketserver.BaseRequestHandler):
    def handle(self):
        veri = self.request.recv(260)
        tid, _, _, birim = struct.unpack(">HHHB", veri[:7])
        fc = veri[7]
        kart = self.server.kart
        kart["istekler"].append(fc)
        if fc == 5:
            adres, deger = struct.unpack(">HH", veri[8:12])
            kart["roleler"][adres] = deger == 0xFF00
            kart["gecmis"].append((round(time.time(), 2), adres + 1, deger == 0xFF00))
            pdu = veri[7:12]
        elif fc in (1, 2):
            bitler = kart["roleler"] if fc == 1 else kart["girisler"]
            bayt = sum(1 << i for i, b in enumerate(bitler) if b)
            pdu = bytes([fc, 1, bayt])
        else:
            pdu = bytes([fc | 0x80, 1])
        self.request.sendall(struct.pack(">HHHB", tid, 0, len(pdu) + 1, birim) + pdu)


def sahte_kart():
    sunucu = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Isleyici)
    sunucu.daemon_threads = True
    sunucu.kart = {"roleler": [False] * 8, "girisler": [False, True] + [False] * 6, "istekler": [], "gecmis": []}
    threading.Thread(target=sunucu.serve_forever, daemon=True).start()
    return sunucu, RoleKarti("127.0.0.1", sunucu.server_address[1], zaman_asimi=1.0)


def test_role_ac_kapat_oku():
    sunucu, k = sahte_kart()
    assert k.baglanti_var_mi()
    assert k.ac(3) and sunucu.kart["roleler"][2] is True
    assert k.roleler()[2] is True
    assert k.kapat(3) and sunucu.kart["roleler"][2] is False
    assert k.girisler()[1] is True       # DI2 acik
    sunucu.shutdown()


def test_darbe_arka_planda_ve_kendiliginden_kapanir():
    sunucu, k = sahte_kart()
    t0 = time.time()
    assert k.darbe(1, 300)
    assert time.time() - t0 < 0.2, "darbe programi bekletmemeli"
    assert sunucu.kart["roleler"][0] is True
    time.sleep(0.6)
    assert sunucu.kart["roleler"][0] is False, "role kendiliginden kapanmali"
    sunucu.shutdown()


def test_darbe_suresi_sinirli():
    sunucu, k = sahte_kart()
    from app.adapters import relay
    eski = relay.MAKS_DARBE_MS
    relay.MAKS_DARBE_MS = 300
    try:
        k.darbe(1, 60000)  # 1 dakika istense de 300 ms'de kapanmali
        time.sleep(0.6)
        assert sunucu.kart["roleler"][0] is False
    finally:
        relay.MAKS_DARBE_MS = eski
    sunucu.shutdown()


def test_ulasilamayan_kart_programi_durdurmaz():
    k = RoleKarti("127.0.0.1", 1, zaman_asimi=0.3)  # port 1: kapali
    assert k.baglanti_var_mi() is False and k.son_hata
    assert k.darbe(1, 100) is False


def _liste(icerik):
    d = tempfile.mkdtemp()
    yol = os.path.join(d, "izinli.csv")
    with open(yol, "w", encoding="utf-8-sig") as f:
        f.write(icerik)
    db = os.path.join(d, "izinli.db")
    return IzinliListe(db, yol), db


def test_izinli_liste_eslesme_ve_tarih():
    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n34 ABC 123;Ahmet;;;\n06XY4567;Misafir;2026-12-01;2026-12-03;\n")
    assert liste.kontrol("34ABC123") == (True, "Ahmet")
    assert liste.kontrol("34 abc 123")[0] is True
    assert liste.kontrol("34ABC124")[0] is False          # tek karakter farki IZIN VERMEZ
    assert liste.kontrol("06XY4567", datetime(2026, 12, 2))[0] is True
    assert liste.kontrol("06XY4567", datetime(2026, 11, 30))[0] is False
    assert liste.kontrol("06XY4567", datetime(2026, 12, 4))[0] is False


def test_izinli_liste_calisirken_guncellenir():
    liste, yol = _liste("plaka;ad;baslangic;bitis;not\n")
    assert liste.kontrol("35BPT630")[0] is False
    IzinliListe(yol).ekle_veya_guncelle({"plaka": "35BPT630", "ad": "Test"})  # baska surec (panel) gibi
    assert liste.kontrol("35BPT630")[0] is True


def test_bos_liste_dosyasi_olusturulur():
    d = tempfile.mkdtemp()
    yol = os.path.join(d, "yok.db")
    liste = IzinliListe(yol)
    assert os.path.exists(yol) and len(liste) == 0


def test_bariyer_kurallari():
    sunucu, k = sahte_kart()
    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n")
    b = Bariyer(k, liste, kanal=1, darbe_ms=200)
    assert b.karar("karar", 1, "34ABC123")[0] == "IZINSIZ"
    assert b.karar("kapanis", 2, "35BPT630")[0] == "IZINLI_ACILMADI"   # arac gecmis: acma
    assert b.karar("karar", 3, "35BPT630") == ("ACILDI", "Mehmet")
    assert b.karar("duzeltme", 3, "35BPT630")[0] == "IZINLI_ACILMADI"  # ayni arac: ikinci kez acma
    time.sleep(0.5)
    acmalar = [g for g in sunucu.kart["gecmis"] if g[2]]
    assert len(acmalar) == 1, sunucu.kart["gecmis"]
    assert sunucu.kart["roleler"][0] is False
    sunucu.shutdown()


def test_bariyer_test_modu_roleye_dokunmaz():
    sunucu, k = sahte_kart()
    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n")
    b = Bariyer(k, liste, aktif=False)
    assert b.karar("karar", 1, "35BPT630")[0] == "IZINLI_TEST"
    assert 5 not in sunucu.kart["istekler"]
    sunucu.shutdown()


def test_bariyer_kart_yoksa_hata_kaydi():
    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n")
    b = Bariyer(RoleKarti("127.0.0.1", 1, zaman_asimi=0.3), liste)
    assert b.karar("karar", 1, "35BPT630")[0] == "HATA"


def test_olay_isle_bariyeri_acip_kaydeder():
    from app.edge import anpr_service as p
    from app.domain.tracker import Iz

    sunucu, k = sahte_kart()
    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n")
    d = tempfile.mkdtemp()
    p.KAYIT_KLASORU, p.CSV_DOSYASI = d, os.path.join(d, "gecisler.csv")
    iz = Iz(7, (0, 0, 10, 10), 0, 0)
    p.olay_isle("karar", iz, "35BPT630", (3, 1.0, 0.99), bariyer=Bariyer(k, liste, darbe_ms=150))
    with open(p.CSV_DOSYASI, encoding="utf-8-sig") as f:
        satirlar = f.read().splitlines()
    assert satirlar[0].split(";")[4] == "bariyer" and satirlar[1].split(";")[4] == "ACILDI", satirlar
    assert iz.bariyer == "ACILDI"
    time.sleep(0.4)
    assert sunucu.kart["roleler"][0] is False
    sunucu.shutdown()


def test_listeden_duzelt_tek_hane_yanlis_okumayi_kurtarir():
    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n06AB123;Ayse;;;\n06AB128;Ali;;;\n")
    b = Bariyer(None, liste)
    # Oylama bir haneyi kaydirdi ama okumalardan biri listedeki plakayla birebir ayni
    assert b.listeden_duzelt("35BPT680", [("35BPT680", 0.9), ("35BPT630", 0.95)]) == "35BPT630"
    # Listedeki sonuc oldugu gibi kalir
    assert b.listeden_duzelt("35BPT630", [("35BPT680", 0.99)]) == "35BPT630"
    # Okumalarin hicbiri listedekiyle birebir ayni degilse duzeltme yok (tek hane farki tek basina yetmez)
    assert b.listeden_duzelt("35BPT680", [("35BPT680", 0.99), ("35BPT681", 0.99)]) == "35BPT680"
    # Dusuk guvenli okuma yetmez
    assert b.listeden_duzelt("35BPT680", [("35BPT680", 0.9), ("35BPT630", 0.7)]) == "35BPT680"
    # Iki haneden fazla farkliysa duzeltme yok
    assert b.listeden_duzelt("35BPX680", [("35BPX680", 0.9), ("35BPT630", 0.99)]) == "35BPX680"
    # Iki farkli izinli plakaya benziyorsa hangisi belli degil: duzeltme yok
    assert b.listeden_duzelt("06AB12", [("06AB123", 0.99), ("06AB128", 0.99)]) == "06AB12"


def test_olay_isle_yanlis_okunan_haneyi_listeden_duzeltir():
    from app.edge import anpr_service as p
    from app.domain.tracker import Iz

    liste, _ = _liste("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n")
    d = tempfile.mkdtemp()
    p.KAYIT_KLASORU, p.CSV_DOSYASI = d, os.path.join(d, "gecisler.csv")
    iz = Iz(8, (0, 0, 10, 10), 0, 0)
    for okuma in (("35BPT680", 0.9), ("35BPT680", 0.88), ("35BPT630", 0.95)):
        iz.ekle(*okuma)
    p.olay_isle("karar", iz, "35BPT680", (3, 0.82, 0.9), bariyer=Bariyer(None, liste))
    with open(p.CSV_DOSYASI, encoding="utf-8-sig") as f:
        satir = f.read().splitlines()[1].split(";")
    assert satir[0] == "35 BPT 630" and satir[4] == "IZINLI_TEST", satir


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
