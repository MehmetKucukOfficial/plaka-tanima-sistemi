"""Baglanti uyarisi testleri: saf kural + panelin islem kaydi ve e-posta kuyrugu (gercek cihaz ve e-posta yok).
Calistir: python tests/test_alerts.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import sqlite3
import tempfile

from app.domain.alerts import BaglantiIzleyici
from app.web import auth
from app.web import dashboard as P
from app.adapters.allowlist import IzinliListe


def test_kisa_kopma_uyari_vermez():
    iz = BaglantiIzleyici(esik_sn=120)
    assert iz.adim({"Kamera": False}, 0) == []
    assert iz.adim({"Kamera": False}, 60) == []
    assert iz.adim({"Kamera": True}, 90) == []      # 2 dk dolmadan geri geldi: sessiz
    assert iz.adim({"Kamera": False}, 100) == []    # sayac bastan baslar
    assert iz.adim({"Kamera": False}, 200) == []


def test_koptu_bir_kez_duzeldi_bir_kez():
    iz = BaglantiIzleyici(esik_sn=120)
    iz.adim({"Kamera": False, "Röle kartı": True}, 0)
    assert iz.adim({"Kamera": False, "Röle kartı": True}, 130) == [("Kamera", "koptu")]
    assert iz.adim({"Kamera": False, "Röle kartı": True}, 500) == []  # tekrar tekrar gonderilmez
    assert iz.kopuklar(500) == {"Kamera": 500}
    assert iz.adim({"Kamera": True, "Röle kartı": True}, 510) == [("Kamera", "duzeldi")]
    assert iz.kopuklar(510) == {}


class _Role:  # gercek karta dokunmayan sahte role
    def darbe(self, kanal, sure_ms): return True
    def baglanti_var_mi(self): return False
    son_hata = ""


def _panel(durum):
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "kayitlar"))
    p = P.Panel(IzinliListe(os.path.join(d, "izinli.db")), _Role(), os.path.join(d, "kayitlar"), os.path.join(d, "yok.jpg"),
                saha_durumu=lambda: dict(durum))
    p.hesaplar.ekle("yonetici", "Gizli-12345", auth.YONETICI, eposta="yonetici@example.com")
    return p


def _postalar(p):
    with sqlite3.connect(p.liste.yol) as b:
        return [r[0] for r in b.execute("SELECT konu FROM postalar")]


def test_panel_kayda_yazar_ve_eposta_kuyruga():
    durum = {"kamera": False, "role": True}
    p = _panel(durum)
    p.hesaplar.posta_acik = lambda: True
    assert p.baglanti_denetle(0) == []
    assert p.baglanti_denetle(150) == [("Kamera", "koptu")]
    assert any(i["islem"] == "baglanti" and "Kamera" in i["ayrinti"] for i in p.islemler.listele())
    assert _postalar(p) == ["Plaka Tanıma: Kamera bağlantısı koptu"], _postalar(p)
    durum["kamera"] = True
    assert p.baglanti_denetle(200) == [("Kamera", "duzeldi")]
    assert len(_postalar(p)) == 2


def test_eposta_kapaliysa_yalniz_kayit():
    durum = {"kamera": True, "role": False}
    p = _panel(durum)
    p.hesaplar.posta_acik = lambda: True
    p.ayarlar.degistir({"baglanti_epostasi": False})
    p.baglanti_denetle(0)
    assert p.baglanti_denetle(150) == [("Röle kartı", "koptu")]
    assert _postalar(p) == []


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
