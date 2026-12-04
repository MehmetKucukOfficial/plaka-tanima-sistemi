"""Veritabani, CSV tasima ve izinli liste testleri (gecici klasor; gercek veriye dokunmaz).
Calistir: .venv\\Scripts\\python.exe tests\\test_database.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku

import os
import sqlite3
import subprocess
import sys
import tempfile

from app.adapters import database
from app.adapters.allowlist import IzinliListe

KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
CSV = "plaka;ad;baslangic;bitis;not\n35 BPT 630;Mehmet;;;a notu\n06XY4567;Misafir;2026-12-01;2026-12-03;\n"


def kur(csv=CSV, kodlama="utf-8-sig"):
    d = tempfile.mkdtemp()
    yol, c = os.path.join(d, "data", "anpr.db"), os.path.join(d, "izinli_plakalar.csv")
    if csv is not None:
        with open(c, "w", encoding=kodlama) as f:
            f.write(csv)
    return d, yol, c


def satir_sayisi(yol):
    with database.baglan(yol) as b:
        return b.execute("SELECT COUNT(*) FROM araclar").fetchone()[0]


def test_csv_tasinir_ve_yedeklenir():
    d, yol, c = kur()
    l = IzinliListe(yol, c)
    assert [k["plaka"] for k in l.hepsi()] == ["35BPT630", "06XY4567"]
    assert l.hepsi()[0]["not"] == "a notu" and l.kontrol("35 bpt 630") == (True, "Mehmet")
    yedek = os.listdir(os.path.join(d, "data", "yedek"))
    assert not os.path.exists(c) and len(yedek) == 1
    with open(os.path.join(d, "data", "yedek", yedek[0]), encoding="utf-8-sig") as f:
        assert f.read() == CSV, "yedek asil dosyayla ayni olmali"


def test_tekrar_acmak_ve_geri_konan_csv_kayit_cogaltmaz():
    d, yol, c = kur()
    IzinliListe(yol, c)
    IzinliListe(yol, c).sil("35BPT630")
    with open(c, "w", encoding="utf-8-sig") as f:
        f.write(CSV)  # eski dosya geri konmus olsun
    l = IzinliListe(yol, c)
    assert [k["plaka"] for k in l.hepsi()] == ["06XY4567"], "silinen plaka eski CSV yuzunden geri gelmemeli"
    assert os.path.exists(c) and satir_sayisi(yol) == 2


def test_bozuk_csv_tasinmaz_yerinde_kalir_sonra_tasinabilir():
    for csv, kodlama in (("baska;sutun\n1;2\n", "utf-8-sig"), ("plaka;ad\n34ABC123;Çağrı\n", "cp1254")):
        d, yol, c = kur(csv, kodlama)
        assert len(IzinliListe(yol, c)) == 0 and os.path.exists(c)
        with open(c, "w", encoding="utf-8-sig") as f:
            f.write(CSV)
        assert len(IzinliListe(yol, c)) == 2, "dosya duzeltilince tasinmali"


def test_iki_surec_ayni_anda_acilsa_da_bir_kez_tasinir():
    d, yol, c = kur()
    kod = f"import sys; sys.path.insert(0, {KOK!r}); from app.adapters.allowlist import IzinliListe; print(len(IzinliListe({yol!r}, {c!r})))"
    ps = [subprocess.Popen([sys.executable, "-c", kod], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8")) for _ in range(4)]
    for p in ps:
        cikti, hata = p.communicate(timeout=60)
        assert p.returncode == 0 and cikti.strip().splitlines()[-1] == "2", (cikti, hata)
    assert satir_sayisi(yol) == 2


def test_baska_surecin_degisikligi_hemen_gorulur():
    d, yol, c = kur()
    servis, panel = IzinliListe(yol, c), IzinliListe(yol, c)
    panel.ekle_veya_guncelle({"plaka": "47 abz 813", "ad": "Yeni"})
    assert servis.kontrol("47ABZ813") == (True, "Yeni")
    panel.sil("47ABZ813")
    assert servis.kontrol("47ABZ813")[0] is False


def test_veritabani_silinirse_son_liste_korunur_bos_dosya_olusmaz():
    d, yol, c = kur()
    l = IzinliListe(yol, c)
    os.remove(yol)
    assert l.kontrol("35BPT630")[0] is True and l.kontrol("34ABC123")[0] is False
    assert not os.path.exists(yol)
    try:
        l.ekle_veya_guncelle({"plaka": "34ABC123"})
        assert False, "yazma hata vermeli"
    except sqlite3.Error:
        pass


def test_bozuk_veritabani_coktirmez_ve_kimseye_izin_vermez():
    d, yol, c = kur(None)
    os.makedirs(os.path.dirname(yol))
    with open(yol, "wb") as f:
        f.write(b"bu bir veritabani degil" * 100)
    l = IzinliListe(yol, c)
    assert len(l) == 0 and l.kontrol("35BPT630")[0] is False


def test_plaka_degisince_eski_kayit_kapanir_gecmis_kalir():
    d, yol, c = kur()
    l = IzinliListe(yol, c)
    l.ekle_veya_guncelle({"plaka": "35BPT631", "ad": "Mehmet"}, "35 BPT 630")
    assert l.kontrol("35BPT630")[0] is False and l.kontrol("35BPT631")[0] is True
    assert satir_sayisi(yol) == 3
    l.ekle_veya_guncelle({"plaka": "35BPT631", "ad": "Ayse"}, "35BPT631")  # ad degisimi yeni satir acmaz
    assert satir_sayisi(yol) == 3 and l.kontrol("35BPT631") == (True, "Ayse")
    l.sil("35BPT631"); l.ekle_veya_guncelle({"plaka": "35BPT631", "ad": "Yeni sahip"})
    assert satir_sayisi(yol) == 4 and l.kontrol("35BPT631") == (True, "Yeni sahip")


def test_hatali_kayit_hicbir_seyi_degistirmez():
    d, yol, c = kur()
    l = IzinliListe(yol, c)
    for kotu in ({"plaka": "AB"}, {"plaka": "34ABC123", "bitis": "31.12.2026"},
                 {"plaka": "34ABC123", "baslangic": "2026-12-10", "bitis": "2026-12-01"}):
        try:
            l.ekle_veya_guncelle(kotu, "35BPT630")
            assert False, kotu
        except ValueError:
            pass
    assert [k["plaka"] for k in l.hepsi()] == ["35BPT630", "06XY4567"]


def test_silinen_kayit_saklama_suresi_dolunca_temizlenir():
    d, yol, c = kur()
    l = IzinliListe(yol, c)
    l.sil("35BPT630"); l.sil("06XY4567")
    with database.baglan(yol) as b:
        b.execute("UPDATE araclar SET silinme = '2020-01-01 00:00:00' WHERE plaka = '35BPT630'")
    assert l.eski_silinenleri_temizle(365) == 1 and satir_sayisi(yol) == 1


def test_daha_yeni_surum_veritabanina_dokunulmaz():
    d, yol, c = kur(None)
    database.hazirla(yol)
    b = sqlite3.connect(yol); b.execute("PRAGMA user_version = 99"); b.close()
    try:
        database.hazirla(yol)
        assert False
    except sqlite3.DatabaseError:
        pass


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
