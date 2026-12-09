"""Tek kapili site: uzaklasan arac cikis sayilir, kepenge sinyal gitmez (gercek karta dokunmaz).
Calistir: .venv\\Scripts\\python.exe tests\\test_direction.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import tempfile
import time
from datetime import datetime

from app.domain.direction import YonBekletici, cikis_mi, yon
from app.domain.stats import iceride, ozet


def _kutular(alanlar, adim=0.1):
    """Kare alanlari verilen kutular: kenar = karekok(alan)."""
    return [(i * adim, (0, 0, a ** 0.5, a ** 0.5)) for i, a in enumerate(alanlar)]


def test_yon_kutu_buyuklugunden():
    assert yon(_kutular([400, 500, 650, 800])) == "yaklasiyor"
    assert yon(_kutular([900, 700, 500, 400])) == "uzaklasiyor"
    assert yon(_kutular([500, 510, 495, 505])) is None       # duran arac
    assert yon(_kutular([900, 400])) is None                 # az kutu
    assert yon(_kutular([900, 700, 400], adim=0.05)) is None  # cok kisa sure


def test_cikis_karari():
    assert cikis_mi("uzaklasiyor", None, 20)
    assert not cikis_mi("yaklasiyor", 2.0, 20)   # fotosel yeni calisti ama arac yaklasiyor: giris
    assert cikis_mi(None, 5.0, 20)               # belirsiz, fotosel az once: cikis
    assert not cikis_mi(None, 30.0, 20)
    assert not cikis_mi(None, None, 20)


def test_bekletici_yonu_bekler_sonra_birakir():
    b = YonBekletici(bekle_sn=0.6)
    kutular = {"a": _kutular([400]), "b": _kutular([400])}
    b.ekle(("karar", "a"), 0.0)
    b.ekle(("karar", "b"), 0.0)
    assert b.hazir(0.1, lambda o: kutular[o[1]]) == []
    kutular["a"] = _kutular([900, 700, 500, 400])
    assert b.hazir(0.3, lambda o: kutular[o[1]]) == [(("karar", "a"), "uzaklasiyor")]
    assert b.hazir(0.7, lambda o: kutular[o[1]]) == [(("karar", "b"), None)]  # sure doldu
    assert len(b) == 0


class _SayanRole:
    def __init__(self):
        self.darbeler = 0

    def darbe(self, kanal, sure_ms):
        self.darbeler += 1
        return True


def _kur():
    from app.edge import anpr_service as p
    from app.adapters.allowlist import IzinliListe
    from app.domain.gate import Bariyer

    d = tempfile.mkdtemp()
    with open(os.path.join(d, "izinli.csv"), "w", encoding="utf-8-sig") as f:
        f.write("plaka;ad;baslangic;bitis;not\n35BPT630;Mehmet;;;\n")
    p.KAYIT_KLASORU, p.CSV_DOSYASI = d, os.path.join(d, "gecisler.csv")
    p.AYAR_DOSYASI = os.path.join(d, "ayarlar.json")
    p._SON_FOTOSEL[0] = 0.0
    role = _SayanRole()
    return p, Bariyer(role, IzinliListe(os.path.join(d, "izinli.db"), os.path.join(d, "izinli.csv"))), role


def _iz(no, alanlar):
    from app.domain.tracker import Iz
    iz = Iz(no, (0, 0, 10, 10), 0, 0)
    iz.kutular = _kutular(alanlar)
    iz.ekle("35BPT630", 0.95)
    return iz


def _satirlar(p):
    if not os.path.exists(p.CSV_DOSYASI):
        return []
    with open(p.CSV_DOSYASI, encoding="utf-8-sig") as f:
        return [s.split(";") for s in f.read().splitlines()[1:]]


def test_uzaklasan_izinli_arac_cikis_yazilir_kepenk_acilmaz():
    p, bariyer, role = _kur()
    b = YonBekletici()
    p.olaylari_isle([("karar", _iz(1, [900, 700, 500, 400]), "35BPT630", (3, 1.0, 0.95))], b, bariyer, 0.0)
    p.olaylari_isle([], b, bariyer, 0.1)
    s = _satirlar(p)
    assert role.darbeler == 0
    assert len(s) == 1 and s[0][8] == "cikis (kamera)" and s[0][4] == "", s


def test_yaklasan_izinli_arac_kepengi_acar():
    p, bariyer, role = _kur()
    b = YonBekletici()
    p.olaylari_isle([("karar", _iz(2, [400, 500, 650, 800]), "35BPT630", (3, 1.0, 0.95))], b, bariyer, 0.0)
    assert role.darbeler == 1 and _satirlar(p)[0][4] == "ACILDI"


def test_fotoselden_hemen_sonra_belirsiz_okuma_cikistir():
    p, bariyer, role = _kur()
    p._SON_FOTOSEL[0] = time.time() - 3
    b = YonBekletici()
    p.olaylari_isle([("karar", _iz(3, [500]), "35BPT630", (3, 1.0, 0.95))], b, bariyer, 0.0)
    assert role.darbeler == 0 and not _satirlar(p)  # yon icin bekletiliyor
    p.olaylari_isle([], b, bariyer, 1.0)
    assert role.darbeler == 0 and _satirlar(p)[0][8] == "cikis (kamera)"


def test_ayar_kapaliysa_eskisi_gibi_giris():
    from app.adapters import settings
    p, bariyer, role = _kur()
    settings.Ayarlar(p.AYAR_DOSYASI).degistir({"kamera_cikis": False})
    p.olaylari_isle([("karar", _iz(4, [900, 700, 500, 400]), "35BPT630", (3, 1.0, 0.95))], YonBekletici(), bariyer, 0.0)
    assert role.darbeler == 1


def test_cikis_yazilan_aracin_duzeltmesi_yeni_kayit_acmaz():
    p, bariyer, role = _kur()
    b = YonBekletici()
    iz = _iz(5, [900, 700, 500, 400])
    p.olaylari_isle([("karar", iz, "35BPT630", (3, 1.0, 0.95))], b, bariyer, 0.0)
    p.olaylari_isle([("duzeltme", iz, "35BPT631", (9, 0.9, 0.95))], b, bariyer, 0.5)
    p.olaylari_isle([], b, bariyer, 2.0)
    assert len(_satirlar(p)) == 1 and role.darbeler == 0


def _s(saat, plaka, olay, bariyer=""):
    return {"tarih": "2026-12-09", "saat": saat, "plaka": plaka, "olay": olay, "bariyer": bariyer}


def test_fotosel_ve_kamera_ayni_cikisi_bir_kez_sayar():
    simdi = datetime(2026, 12, 9, 12, 0, 0)
    satirlar = [_s("08:00:00", "35 BPT 630", "karar", "ACILDI"), _s("08:10:00", "06 AB 123", "karar", "ACILDI"),
                _s("09:00:00", "-", "cikis (fotosel)"), _s("09:00:04", "35 BPT 630", "cikis (kamera)")]
    ic = iceride(satirlar, simdi)
    assert ic["sayi"] == 1 and ic["plakalar"] == ["06 AB 123"] and not ic["tahmini"], ic
    assert ozet(satirlar, simdi)["bugun"]["cikis"] == 1
    # Kamera okuyamazsa fotosel cikisi yine sayilir ve sayi tahmini olur
    ic = iceride(satirlar[:3] + [_s("10:00:00", "-", "cikis (fotosel)")], simdi)
    assert ic["tahmini"] and ic["sayi"] == 0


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
