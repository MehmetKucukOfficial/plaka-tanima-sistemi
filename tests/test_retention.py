"""Veri saklama / arsivleme testleri (gecici klasor; gercek kayitlara dokunmaz).
Calistir: .venv\\Scripts\\python.exe tests\\test_retention.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku

import csv
import os
import tempfile
import threading
import time
import zipfile
from datetime import date, timedelta

import cv2
import numpy as np

from app.adapters import retention

BUGUN = date(2026, 12, 1)
BASLIK = ["plaka", "tarih", "saat", "ulke", "bariyer", "okuma_sayisi", "uyum_orani", "ortalama_guven", "olay", "dosya"]


def _foto(yol, w=600):
    k = np.full((150, w, 3), 240, np.uint8)
    cv2.putText(k, "34 ABC 123", (20, 110), cv2.FONT_HERSHEY_DUPLEX, 3, (0, 0, 0), 6)
    k = np.clip(k.astype(np.int16) + np.random.default_rng(1).normal(0, 12, k.shape), 0, 255).astype(np.uint8)
    ok, v = cv2.imencode(".jpg", k, [cv2.IMWRITE_JPEG_QUALITY, 95])
    v.tofile(yol)


def kur():
    d = tempfile.mkdtemp()
    kayit = os.path.join(d, "kayitlar")
    os.makedirs(os.path.join(kayit, "gunluk"))
    satirlar = []
    for gun_once, plaka in [(5, "34ABC123"), (40, "06XY4567"), (40, "35BPT630"), (70, "47ABZ813")]:
        g = BUGUN - timedelta(days=gun_once)
        ad = f"{plaka}_{g.isoformat()}_10-00-00.jpg"
        _foto(os.path.join(kayit, ad))
        satirlar.append([plaka, g.isoformat(), "10:00:00", "Turkiye", "ACILDI", "3", "1.00", "0.99", "karar", ad])
    satirlar.append(["-", "bozuk-tarih", "", "", "ACILDI", "", "", "", "manuel (panel)", ""])
    with open(os.path.join(kayit, "gecisler.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(BASLIK)
        w.writerows(satirlar)
    _foto(os.path.join(kayit, f"99ZZ999_{(BUGUN - timedelta(days=50)).isoformat()}_09-00-00.jpg"))  # CSV'siz eski foto
    for gun_once in (2, 45):
        g = BUGUN - timedelta(days=gun_once)
        with open(os.path.join(kayit, "gunluk", f"servis_{g.isoformat()}.log"), "w", encoding="utf-8") as f:
            f.write(f"[10:00:00] Hazir. {g}\n" * 50)
    return kayit


def _zip_csvleri(zip_yolu, gun):
    """Arsivdeki bir gune ait tum CSV parcalarinin icerigi (birlestirilmis) ve parca adlari."""
    with zipfile.ZipFile(zip_yolu) as z:
        adlar = [a for a in z.namelist() if a.startswith(f"{gun}/gecisler_") and a.endswith(".csv")]
        return "".join(z.read(a).decode("utf-8-sig") for a in adlar), adlar


def _csv_satirlari(kayit):
    with open(os.path.join(kayit, "gecisler.csv"), encoding="utf-8-sig") as f:
        return list(csv.reader(f, delimiter=";"))[1:]


def test_30_gunden_eski_kayitlar_aylik_arsive_tasinir():
    kayit = kur()
    r = retention.bakim(kayit, BUGUN)
    kalan = [s[0] for s in _csv_satirlari(kayit)]
    assert kalan == ["34ABC123", "-"], kalan  # son 30 gun + tarihi okunamayan satir kalir
    assert r["satir"] == 3 and r["foto"] == 4 and r["gunluk"] == 1, r
    eski = BUGUN - timedelta(days=40)
    with zipfile.ZipFile(os.path.join(kayit, "arsiv", f"gecisler_{eski:%Y-%m}.zip")) as z:
        adlar = z.namelist()
        assert f"{eski.isoformat()}/06XY4567_{eski.isoformat()}_10-00-00.jpg" in adlar
    icerik, parcalar = _zip_csvleri(os.path.join(kayit, "arsiv", f"gecisler_{eski:%Y-%m}.zip"), eski.isoformat())
    assert len(parcalar) == 1 and "06XY4567" in icerik and "35BPT630" in icerik and "plaka;tarih" in icerik
    with zipfile.ZipFile(os.path.join(kayit, "arsiv", f"gecisler_{eski:%Y-%m}.zip")) as z:
        foto = z.read(f"{eski.isoformat()}/06XY4567_{eski.isoformat()}_10-00-00.jpg")
        k = cv2.imdecode(np.frombuffer(foto, np.uint8), cv2.IMREAD_COLOR)
        assert k is not None and k.shape[1] == retention.FOTO_GENISLIK, "arsivdeki foto kucultulmus ve acilabilir olmali"
    assert r["foto_sonra"] < r["foto_once"] * 0.5, r
    # eski fotolar silindi, yenisi duruyor; CSV'siz eski foto da arsivlendi
    jpgler = sorted(a for a in os.listdir(kayit) if a.endswith(".jpg"))
    assert jpgler == [f"34ABC123_{(BUGUN - timedelta(days=5)).isoformat()}_10-00-00.jpg"], jpgler
    # gunluk: eskisi zip'te, yenisi yerinde
    assert os.listdir(os.path.join(kayit, "gunluk")) == [f"servis_{(BUGUN - timedelta(days=2)).isoformat()}.log"]
    g45 = BUGUN - timedelta(days=45)
    with zipfile.ZipFile(os.path.join(kayit, "arsiv", f"gunluk_{g45:%Y-%m}.zip")) as z:
        info = z.getinfo(f"servis_{g45.isoformat()}.log")
        assert info.compress_size < info.file_size / 4, "gunluk sikistirilmali"


def test_tekrar_calistirmak_guvenli():
    kayit = kur()
    retention.bakim(kayit, BUGUN)
    zipler = {a: os.path.getsize(os.path.join(kayit, "arsiv", a)) for a in os.listdir(os.path.join(kayit, "arsiv"))}
    r = retention.bakim(kayit, BUGUN)
    assert r["satir"] == 0 and r["foto"] == 0 and r["gunluk"] == 0, r
    assert zipler == {a: os.path.getsize(os.path.join(kayit, "arsiv", a)) for a in os.listdir(os.path.join(kayit, "arsiv"))}


def test_yarida_kesilen_bakim_tekrarda_tamamlanir_cift_kayit_olmaz():
    import shutil
    kayit = kur()
    eski = BUGUN - timedelta(days=40)
    yedek_csv = os.path.join(kayit, "gecisler_yedek.csv")
    shutil.copyfile(os.path.join(kayit, "gecisler.csv"), yedek_csv)
    retention.bakim(kayit, BUGUN)
    # Cokme: ZIP yazilmis ama CSV eski haliyle kalmis olsun
    shutil.copyfile(yedek_csv, os.path.join(kayit, "gecisler.csv"))
    os.remove(yedek_csv)
    retention.bakim(kayit, BUGUN)
    _, parcalar = _zip_csvleri(os.path.join(kayit, "arsiv", f"gecisler_{eski:%Y-%m}.zip"), eski.isoformat())
    assert len(parcalar) == 1, parcalar  # ayni icerik ikinci kez yazilmadi
    assert "06XY4567" not in [s[0] for s in _csv_satirlari(kayit)]


def test_arsivlenmis_gune_sonradan_gelen_satir_kaybolmaz():
    # Hata (bulundu ve duzeltildi): arsivlenmis bir gune yeni satir gelince ZIP'te ayni ad oldugu icin
    # atlanir ama CSV'den silinirdi.
    kayit = kur()
    eski = BUGUN - timedelta(days=40)
    retention.bakim(kayit, BUGUN)
    with open(os.path.join(kayit, "gecisler.csv"), "a", encoding="utf-8-sig", newline="") as f:
        csv.writer(f, delimiter=";").writerow(["16BGT133", eski.isoformat(), "11:00:00", "", "IZINSIZ", "", "", "", "karar", ""])
    retention.bakim(kayit, BUGUN)
    icerik, parcalar = _zip_csvleri(os.path.join(kayit, "arsiv", f"gecisler_{eski:%Y-%m}.zip"), eski.isoformat())
    assert "16BGT133" in icerik and "06XY4567" in icerik and len(parcalar) == 2, (parcalar, icerik)


def test_saklama_suresi_dolan_arsiv_silinir():
    kayit = kur()
    arsiv = os.path.join(kayit, "arsiv")
    os.makedirs(arsiv)
    for ad in ("gecisler_2025-10.zip", "gunluk_2025-11.zip", "gecisler_2025-12.zip", "baska_dosya.zip"):
        with zipfile.ZipFile(os.path.join(arsiv, ad), "w") as z:
            z.writestr("x", "x")
    r = retention.bakim(kayit, BUGUN, saklama_gun=365)  # sinir: 2025-12-01
    kalan = sorted(os.listdir(arsiv))
    assert "gecisler_2025-10.zip" not in kalan and "gunluk_2025-11.zip" not in kalan, kalan
    assert "gecisler_2025-12.zip" in kalan and "baska_dosya.zip" in kalan, kalan  # ay icinde gun kalan / tanimsiz dokunulmaz
    assert sorted(r["silinen_arsiv"]) == ["gecisler_2025-10.zip", "gunluk_2025-11.zip"]


def test_arsivleme_sirasinda_yazilan_gecis_kaybolmaz():
    from app.edge import anpr_service as p
    kayit = kur()
    eski = (p.KAYIT_KLASORU, p.CSV_DOSYASI)
    p.KAYIT_KLASORU, p.CSV_DOSYASI = kayit, os.path.join(kayit, "gecisler.csv")
    yeni_str = (BUGUN - timedelta(days=1)).isoformat()
    eski_gun = BUGUN - timedelta(days=40)
    dur = threading.Event()

    def yazar():
        for i in range(150):
            p.csv_yaz([f"34T{i:04d}", yeni_str, "12:00:00", "Turkiye", "IZINSIZ", "3", "1", "1", "karar", ""])
            p.csv_yaz([f"06E{i:04d}", eski_gun.isoformat(), "12:00:00", "Turkiye", "IZINSIZ", "3", "1", "1", "karar", ""])
        dur.set()

    try:
        t = threading.Thread(target=yazar)
        t.start()
        while not dur.is_set():
            retention.bakim(kayit, BUGUN)  # ayni dosyayi tekrar tekrar yeniden yazar
        t.join()
        retention.bakim(kayit, BUGUN)
        plakalar = [s[0] for s in _csv_satirlari(kayit)]
        assert len([x for x in plakalar if x.startswith("34T")]) == 150, len(plakalar)
        icerik, _ = _zip_csvleri(os.path.join(kayit, "arsiv", f"gecisler_{eski_gun:%Y-%m}.zip"), eski_gun.isoformat())
        arsivde = {satir.split(";")[0] for satir in icerik.splitlines() if satir.startswith("06E")}
        assert len(arsivde) == 150, len(arsivde)  # bakim dosyayi defalarca yeniden yazsa da hicbir satir kaybolmadi
    finally:
        p.KAYIT_KLASORU, p.CSV_DOSYASI = eski


def test_depolama_ozeti():
    kayit = kur()
    retention.bakim(kayit, BUGUN)
    o = retention.depolama_ozeti(kayit)
    assert o["foto_sayisi"] == 1 and o["arsiv_bayt"] > 0 and o["gunluk_bayt"] > 0 and o["disk_bos_bayt"] > 0
    assert {a["tur"] for a in o["arsivler"]} == {"gecisler", "gunluk"}


def test_panel_depolama_ve_arsiv_indirme():
    from tests.test_dashboard import iste, kur as panel_kur
    taban, p, s, r = panel_kur()
    p.kayit_klasoru = kur()
    p.csv = os.path.join(p.kayit_klasoru, "gecisler.csv")
    assert iste(taban, "/api/bakim", {}, origin="http://kotu.example")[0] == 403
    kod, rapor = iste(taban, "/api/bakim", {})
    assert kod == 200 and rapor["satir"] == 3 and rapor["foto"] == 4, rapor
    kod, d = iste(taban, "/api/depolama")
    assert kod == 200 and d["son_bakim"] and d["arsivler"], d
    ad = d["arsivler"][0]["ad"]
    kod, veri = iste(taban, "/arsiv/" + ad)
    assert kod == 200 and veri[:2] == b"PK", "zip indirilebilmeli"
    for kotu in ("/arsiv/../gecisler.csv", "/arsiv/..%5Cgecisler.csv", "/arsiv/gecisler_2026-1.zip", "/arsiv/x.zip"):
        assert iste(taban, kotu)[0] in (400, 404), kotu
    s.shutdown(); r.shutdown()


def test_saklama_sureleri_ayarlardan():
    from app.web import dashboard as P
    p = P.simulasyon_paneli(tempfile.mkdtemp())  # gecici klasorlu panel (gercek veriye dokunmaz)
    assert p.saklama_sureleri() == (retention.ARSIV_GUN, retention.SAKLAMA_GUN)
    p.ayarlar.degistir({"arsiv_gun": 60, "saklama_gun": 45})
    assert p.saklama_sureleri() == (45, 45)  # arsive gecis saklamayi asamaz
    d = p.depolama()
    assert (d["arsiv_gun"], d["saklama_gun"]) == (45, 45), d
    for hatali in ({"saklama_gun": 10}, {"arsiv_gun": 0}, {"saklama_gun": "365"}):
        try:
            p.ayarlar.degistir(hatali)
            assert False, hatali
        except ValueError:
            pass
    assert "hata" not in p.bakim_calistir()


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
