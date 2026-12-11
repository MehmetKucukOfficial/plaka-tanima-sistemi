"""Yonetim paneli testleri: gecici klasor + sahte role karti, gercek HTTP istekleri (gercek karta dokunmaz).
Calistir: .venv\\Scripts\\python.exe tests\\test_dashboard.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request

from app.web import auth
from app.web import dashboard as P
from app.adapters.allowlist import IzinliListe
from app.adapters.relay import RoleKarti
from tests.test_gate import sahte_kart


OTURUM = {}  # sunucu adresi -> yonetici oturumu (testler varsayilan olarak girisli)


def kur(girisli=True):
    d = tempfile.mkdtemp()
    kayit = os.path.join(d, "kayitlar")
    os.makedirs(kayit)
    with open(os.path.join(kayit, "gecisler.csv"), "w", encoding="utf-8-sig") as f:
        f.write("plaka;tarih;saat;ulke;bariyer;okuma_sayisi;uyum_orani;ortalama_guven;olay;dosya\n"
                "35 BPT 630;2026-12-01;10:00:00;Turkiye;IZINSIZ;3;1.00;0.99;karar;35BPT630_2026-12-01_10-00-00.jpg\n"
                "34 GG 2259;2026-12-01;10:05:00;Turkiye;IZINSIZ;3;1.00;0.97;karar;\n")
    with open(os.path.join(kayit, "35BPT630_2026-12-01_10-00-00.jpg"), "wb") as f:
        f.write(b"\xff\xd8\xffsahte-jpg")
    role_sunucu, role = sahte_kart()
    p = P.Panel(IzinliListe(os.path.join(d, "izinli.db")), role, kayit, os.path.join(d, "yok.jpg"))
    p.postaci.kimlik_dosyasi = os.path.join(d, "eposta-yok.bin")  # gercek e-posta hesabi testte kullanilmasin
    sunucu = P.sunucu_kur(p, "127.0.0.1", 0)
    threading.Thread(target=sunucu.serve_forever, daemon=True).start()
    taban = f"http://127.0.0.1:{sunucu.server_address[1]}"
    OTURUM.pop(taban, None)
    if girisli:
        p.hesaplar.ekle("yonetici", "Gizli-12345", auth.YONETICI)
        OTURUM[taban] = p.hesaplar.giris("yonetici", "Gizli-12345", "test")[0]
    return taban, p, sunucu, role_sunucu


def iste(taban, yol, govde=None, origin="self", oturum="self"):
    basliklar = {"Content-Type": "application/json"}
    if origin == "self":
        basliklar["Origin"] = taban
    elif origin:
        basliklar["Origin"] = origin
    if oturum == "self":
        oturum = OTURUM.get(taban)
    if oturum:
        basliklar["Cookie"] = "oturum=" + oturum
    veri = json.dumps(govde).encode() if govde is not None else None
    istek = urllib.request.Request(taban + yol, data=veri, headers=basliklar, method="POST" if veri is not None else "GET")
    try:
        with urllib.request.urlopen(istek, timeout=5) as c:
            icerik = c.read()
            return c.status, (json.loads(icerik) if c.headers.get_content_type() == "application/json" else icerik)
    except urllib.error.HTTPError as e:
        icerik = e.read()
        try:
            return e.code, json.loads(icerik)
        except ValueError:
            return e.code, icerik


def test_sayfa_ve_durum():
    taban, p, s, r = kur()
    kod, html = iste(taban, "/")
    assert kod == 200 and b"Plaka Tan" in html
    kod, d = iste(taban, "/api/durum")
    assert kod == 200 and d["role"] is True and d["okuma_programi"] is False and "kamera" in d
    s.shutdown(); r.shutdown()


def test_izinli_ekle_duzenle_sil():
    taban, p, s, r = kur()
    kod, c = iste(taban, "/api/izinli", {"plaka": "47 abz 813", "ad": "Mehmet", "baslangic": "", "bitis": "", "not": ""})
    assert kod == 200 and c["plaka"] == "47ABZ813" and not c["uyari"], c
    kod, liste = iste(taban, "/api/izinli")
    assert [k["gorunen"] for k in liste] == ["47 ABZ 813"] and liste[0]["gecerli_mi"]
    # duzenle: plakayi degistir (eski kayit kalmamali)
    kod, c = iste(taban, "/api/izinli", {"plaka": "47ABZ814", "ad": "Mehmet", "eski_plaka": "47ABZ813"})
    kod, liste = iste(taban, "/api/izinli")
    assert [k["plaka"] for k in liste] == ["47ABZ814"], liste
    assert p.liste.kontrol("47ABZ813")[0] is False and p.liste.kontrol("47ABZ814")[0] is True
    kod, c = iste(taban, "/api/izinli/sil", {"plaka": "47 ABZ 814"})
    assert kod == 200 and iste(taban, "/api/izinli")[1] == []
    assert iste(taban, "/api/izinli/sil", {"plaka": "47ABZ814"})[0] == 404
    s.shutdown(); r.shutdown()


def test_izinli_hatali_girdi():
    taban, p, s, r = kur()
    assert iste(taban, "/api/izinli", {"plaka": "AB"})[0] == 400
    assert iste(taban, "/api/izinli", {"plaka": "34ABC123", "bitis": "31.12.2026"})[0] == 400
    assert iste(taban, "/api/izinli", {"plaka": "34ABC123", "baslangic": "2026-12-10", "bitis": "2026-12-01"})[0] == 400
    kod, c = iste(taban, "/api/izinli", {"plaka": "B AB 1234"})
    assert kod == 200 and c["uyari"], c  # yabanci plaka: kaydedilir, uyari verilir
    s.shutdown(); r.shutdown()


def test_baska_siteden_gelen_istek_reddedilir():
    taban, p, s, r = kur()
    assert iste(taban, "/api/izinli", {"plaka": "34ABC123"}, origin=None)[0] == 403
    assert iste(taban, "/api/izinli", {"plaka": "34ABC123"}, origin="http://kotu-site.example")[0] == 403
    assert iste(taban, "/api/bariyer/ac", {}, origin="http://kotu-site.example")[0] == 403
    assert p.liste.hepsi() == [] and 5 not in r.kart["istekler"]
    s.shutdown(); r.shutdown()


def test_resim_erisimi_sinirli():
    taban, p, s, r = kur()
    assert iste(taban, "/kayit/35BPT630_2026-12-01_10-00-00.jpg")[0] == 200
    for kotu in ("/kayit/../izinli.csv", "/kayit/..%5Cizinli.csv", "/kayit/gecisler.csv", "/kayit/yok.jpg"):
        assert iste(taban, kotu)[0] in (400, 404), kotu
    s.shutdown(); r.shutdown()


def test_arayuz_kiti_oturumsuz_ve_yalnizca_kendi_klasoru():
    taban, p, s, r = kur(girisli=False)
    kod, css = iste(taban, "/ui/bootstrap.min.css")
    assert kod == 200 and b"Bootstrap" in css[:300]
    assert iste(taban, "/ui/bootstrap.bundle.min.js")[0] == 200
    for kotu in ("/ui/../app/web/auth.py", "/ui/..%5Cauth.py", "/ui/BOOTSTRAP-LICENSE.txt", "/ui/yok.css",
                 "/ui/.gizli.css", "/ui/alt/klasor.css", "/ui/"):
        assert iste(taban, kotu)[0] in (400, 404), kotu
    s.shutdown(); r.shutdown()


def test_istatistik_yetkisi_ve_bicimi():
    taban, p, s, r = kur()
    kod, o = iste(taban, "/api/istatistik")
    assert kod == 200 and set(o) >= {"bugun", "saatlik", "gunluk", "kalite"} and len(o["saatlik"]["bugun"]) == 24, o
    p.hesaplar.ekle("sakin1", "Gizli-12345", auth.SAKIN)
    sakin = p.hesaplar.giris("sakin1", "Gizli-12345", "test")[0]
    assert iste(taban, "/api/istatistik", oturum=sakin)[0] == 403
    assert iste(taban, "/api/istatistik", oturum=None)[0] == 401
    s.shutdown(); r.shutdown()


def test_gecisler_arama_ve_listede_isareti():
    taban, p, s, r = kur()
    iste(taban, "/api/izinli", {"plaka": "35BPT630"})
    kod, g = iste(taban, "/api/gecisler")
    assert [x["plaka"] for x in g] == ["34 GG 2259", "35 BPT 630"]  # en yeni ustte
    assert g[1]["izinli_listede"] is True and g[0]["izinli_listede"] is False
    assert [x["plaka"] for x in iste(taban, "/api/gecisler?ara=35%20bpt")[1]] == ["35 BPT 630"]
    s.shutdown(); r.shutdown()


def test_bariyeri_elle_ac():
    taban, p, s, r = kur()
    kod, c = iste(taban, "/api/bariyer/ac", {"aciklama": "test"})
    assert kod == 200 and r.kart["roleler"][0] is True
    time.sleep(1.3)
    assert r.kart["roleler"][0] is False, "role kendiliginden kapanmali"
    g = iste(taban, "/api/gecisler")[1]
    assert g[0]["olay"] == "manuel (panel)" and g[0]["bariyer"] == "ACILDI", g[0]
    s.shutdown(); r.shutdown()


def test_bariyer_kart_yoksa_hata():
    taban, p, s, r = kur()
    p.role = RoleKarti("127.0.0.1", 1, zaman_asimi=0.3)
    kod, c = iste(taban, "/api/bariyer/ac", {"aciklama": "test"})
    assert kod == 502 and "hata" in c
    assert iste(taban, "/api/gecisler")[1][0]["bariyer"] == "HATA"
    s.shutdown(); r.shutdown()


def test_ag_https_siz_acilmaz():
    taban, p, s, r = kur()
    try:
        P.sunucu_kur(p, "0.0.0.0", 0)
        raise AssertionError("agdan sifresiz HTTP acilmamali")
    except ValueError:
        pass
    s.shutdown(); r.shutdown()


def _yayin_kur():
    from app.edge.live_stream import CanliYayin
    y = CanliYayin(port=0, fps=50)
    assert y.baslat()
    port = y._sunucu.server_address[1]
    dur = threading.Event()

    def uret():
        n = 0
        while not dur.is_set():
            n += 1
            y.guncelle(b"\xff\xd8kare" + str(n).encode() + b"\xff\xd9")
            time.sleep(0.03)

    threading.Thread(target=uret, daemon=True).start()
    return y, port, dur


def _kare_say(url, sure=1.0):
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    s = socket.create_connection((u.hostname, u.port), timeout=3)
    oturum = OTURUM.get(f"http://{u.netloc}", "")
    s.sendall(f"GET {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\nCookie: oturum={oturum}\r\n\r\n".encode())
    veri, bitis = b"", time.time() + sure
    s.settimeout(0.5)
    while time.time() < bitis:
        try:
            parca = s.recv(65536)
        except socket.timeout:
            continue
        if not parca:
            break
        veri += parca
    s.close()
    return veri


def test_canli_yayin_kare_gonderir():
    y, port, dur = _yayin_kur()
    veri = _kare_say(f"http://127.0.0.1:{port}/canli.mjpg")
    assert b"multipart/x-mixed-replace" in veri and veri.count(b"--kare") >= 5, veri[:200]
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/anlik.jpg", timeout=3) as c:
        assert c.read().startswith(b"\xff\xd8")
    dur.set(); y.durdur()


def test_kare_ve_acik_baglanti():
    import http.client
    from app.edge.live_stream import CanliYayin
    taban, p, s, r = kur()
    y = CanliYayin(0)
    assert y.baslat()
    p.canli_url = f"http://127.0.0.1:{y._sunucu.server_address[1]}/canli.mjpg"
    h = http.client.HTTPConnection(taban[7:], timeout=5)
    cerez = {"Cookie": "oturum=" + OTURUM[taban]}

    def al(yol, yontem="GET", govde=None, **ek):
        h.request(yontem, yol, govde, {**cerez, **ek})
        c = h.getresponse()
        return c, c.read()

    y.guncelle(b"\xff\xd8bir")
    c, veri = al("/kare.jpg")
    soket = h.sock
    assert c.status == 200 and veri == b"\xff\xd8bir" and soket is not None, "baglanti acik kalmali"
    threading.Timer(0.3, y.guncelle, (b"\xff\xd8iki",)).start()
    c, veri = al("/kare.jpg?sonra=" + c.headers["X-Kare"])  # ayni kare iki kez gelmez, yenisi beklenir
    assert veri == b"\xff\xd8iki" and h.sock is soket
    time.sleep(1.1)
    assert al("/kare.jpg")[0].status == 503, "bayat kare canli diye verilmemeli"
    assert al("/kare.jpg?sonra=abc")[0].status == 503 and h.sock is soket
    c, _ = al("/api/giris", "POST", json.dumps({"kullanici": "yonetici", "sifre": "Gizli-12345"}), Origin=taban)
    assert c.headers["Set-Cookie"]
    c, _ = al("/api/ben")
    assert h.sock is soket and c.headers["Set-Cookie"] is None, "cerez sonraki cevaba sizmamali"
    al("/api/ben", "GET", "GET /x HTTP/1.1")
    assert h.sock is None, "okunmayan govde baglantiyi kapatmali"
    h.close(); y.durdur(); s.shutdown(); r.shutdown()


def test_panel_canli_yayini_aktarir():
    y, port, dur = _yayin_kur()
    taban, p, s, r = kur()
    p.canli_url = f"http://127.0.0.1:{port}/canli.mjpg"
    veri = _kare_say(taban + "/canli.mjpg")
    assert b" 200 " in veri.split(b"\r\n")[0] and veri.count(b"--kare") >= 5, veri[:200]
    dur.set(); y.durdur(); s.shutdown(); r.shutdown()


def test_panel_yayin_yoksa_503():
    taban, p, s, r = kur()
    p.canli_url = "http://127.0.0.1:1/canli.mjpg"
    assert iste(taban, "/canli.mjpg")[0] == 503
    s.shutdown(); r.shutdown()


def test_yayin_portu_doluysa_cokmez():
    from app.edge.live_stream import CanliYayin
    y1 = CanliYayin(port=0)
    assert y1.baslat()
    y2 = CanliYayin(port=y1._sunucu.server_address[1])
    assert y2.baslat() is False  # uyari verir, program devam eder
    y1.durdur()


def test_kamera_koptuysa_okuma_calisiyor_denmez():
    """Program acik ama kameradan kare gelmiyorsa (onizleme eski) ekran 'Çalışıyor' dememeli."""
    taban, p, s, r = kur()

    class SahteYonetici:
        def bilgi(self):
            return {"durum": "calisiyor", "kullanici": "x"}

    p.yonetici, p.kimlik_dosyasi = SahteYonetici(), None
    p.onizleme = os.path.join(tempfile.mkdtemp(), "son_kare.jpg")
    assert iste(taban, "/api/okuma")[1]["goruntu_yok"] is True          # hic kare yok
    with open(p.onizleme, "wb") as f:
        f.write(b"x")
    eski = time.time() - 60
    os.utime(p.onizleme, (eski, eski))
    kod, o = iste(taban, "/api/okuma")
    assert kod == 200 and o["goruntu_yok"] is True and o["durum"] == "calisiyor"  # kamera koptu
    os.utime(p.onizleme, None)
    assert iste(taban, "/api/okuma")[1]["goruntu_yok"] is False         # kare geliyor
    s.shutdown(); r.shutdown()


def test_gercek_liste_dosyasina_dokunulmaz():
    oncesi = os.path.getmtime(P.IZINLI_DOSYASI) if os.path.exists(P.IZINLI_DOSYASI) else None
    taban, p, s, r = kur()
    assert os.path.abspath(p.liste.yol) != os.path.abspath(P.IZINLI_DOSYASI)
    iste(taban, "/api/izinli", {"plaka": "99ZZ999"})
    sonrasi = os.path.getmtime(P.IZINLI_DOSYASI) if os.path.exists(P.IZINLI_DOSYASI) else None
    assert oncesi == sonrasi, "testler gercek izinli_plakalar.csv dosyasini degistirmemeli"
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
