"""Klasor duzeni testleri.   Calistir: python tests/test_structure.py"""
import ast
import glob
import os
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)

from app.adapters import credentials, door_sync, mailer, retention, tls  # noqa: E402
from app.edge import anpr_service, service_manager  # noqa: E402
from app.web import dashboard  # noqa: E402


def test_kurallar_dis_dunyayi_tanimaz():
    dosyalar = glob.glob(os.path.join(KOK, "app", "domain", "*.py"))
    assert len(dosyalar) > 3
    for yol in dosyalar:
        with open(yol, encoding="utf-8") as f:
            agac = ast.parse(f.read())
        for d in ast.walk(agac):
            adlar = [d.module or ""] if isinstance(d, ast.ImportFrom) else [a.name for a in d.names] if isinstance(d, ast.Import) else []
            for ad in adlar:
                assert not ad.startswith("app") or ad == "app.ports" or ad.startswith("app.domain"), (yol, ad)


def test_veri_yollari_degismedi():
    """Yol kayarsa program sessizce bos bir veritabani acar."""
    beklenen = {
        dashboard.IZINLI_DOSYASI: "data/anpr.db", anpr_service.IZINLI_DOSYASI: "data/anpr.db",
        dashboard.CSV_DOSYASI: "kayitlar/gecisler.csv", anpr_service.CSV_DOSYASI: "kayitlar/gecisler.csv",
        dashboard.YEREL_ANAHTAR: "data/yerel_anahtar.txt", credentials.DOSYA: "kamera_kimlik.bin",
        mailer.KIMLIK: "data/eposta_kimlik.bin", door_sync.KIMLIK: "data/bulut_kimlik.bin",
        retention.KAYIT_KLASORU: "kayitlar", dashboard.ONIZLEME: "onizleme/son_kare.jpg",
    }
    for yol, b in beklenen.items():
        assert yol == os.path.join(KOK, *b.split("/")), (yol, b)
    for yol in (tls.BETIK, dashboard.SAYFA, service_manager.OkumaYoneticisi().komut[1]):
        assert os.path.isfile(yol), yol


def test_baslaticilar_dogru_modulu_calistirir():
    for ad in "dashboard anpr_service auth mailer door_sync cloud camera_config relay retention".split():
        with open(os.path.join(KOK, ad + ".py"), encoding="utf-8") as f:
            modul = f.read().split('run_module("')[1].split('"')[0]
        assert os.path.isfile(os.path.join(KOK, *modul.split(".")) + ".py"), modul


def test_panel_adresleri_tanimli():
    """Tablodaki her adresin fonksiyonu ve auth.YETKILER'de yetkisi olmali (yetkisiz adres herkese kapali kalir)."""
    from app.web import auth
    isleyici = dashboard.isleyici_sinifi(dashboard.Panel.__new__(dashboard.Panel))
    for yontem, tablo in (("GET", dashboard.GET_YOLLARI), ("POST", dashboard.POST_YOLLARI)):
        for yol, ad in tablo.items():
            assert callable(getattr(isleyici, ad, None)), (yol, ad)
            assert auth.izinli_roller(yontem, yol), (yontem, yol)
    assert set(dashboard.LISTE_YOLLARI) <= set(dashboard.POST_YOLLARI)


if __name__ == "__main__":
    testler = [(a, f) for a, f in list(globals().items()) if a.startswith("test_")]
    for a, f in testler:
        f()
        print("GECTI ", a)
    print(f"\n{len(testler)}/{len(testler)} test gecti")
