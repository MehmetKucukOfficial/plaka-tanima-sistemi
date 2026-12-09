"""Kapi korumasi (kepenk) ve saha ayarlari testleri (gercek karta dokunmaz: sahte role).
Calistir: .venv\\Scripts\\python.exe tests\\test_door.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os
import tempfile

from app.adapters import settings
from app.domain.door import KapiKorumasi
from app.domain.gate import Bariyer


class SahteRole:
    def __init__(self, ok=True):
        self.ok, self.darbeler, self.son_hata = ok, [], None

    def darbe(self, kanal, sure_ms):
        self.darbeler.append((kanal, sure_ms))
        return self.ok

    def girisler(self):
        return [False] * 8


class Saat:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def koruma(tur="kepenk", kilit=30, ok=True):
    role, saat, son = SahteRole(ok), Saat(), {"t": 0.0}
    k = KapiKorumasi(role, lambda: {"kapi_turu": tur, "kepenk_kilit_sn": kilit},
                     lambda: son["t"], lambda t: son.__setitem__("t", t), saat)
    return k, role, saat


def test_bariyerde_her_sinyal_gider():
    k, role, saat = koruma("bariyer")
    assert k.darbe(1, 1000) and k.darbe(1, 1000)
    assert len(role.darbeler) == 2 and not k.son_atlanan


def test_kepenk_acilirken_ikinci_sinyal_gitmez():
    k, role, saat = koruma("kepenk", 30)
    assert k.darbe(1, 1000) and not k.son_atlanan
    saat.t += 10
    assert k.darbe(1, 1000) and k.son_atlanan, "kapi aciliyor sayilmali"
    assert len(role.darbeler) == 1
    assert round(k.kalan_kilit()) == 20
    saat.t += 21
    assert k.darbe(1, 1000) and not k.son_atlanan
    assert len(role.darbeler) == 2


def test_basarisiz_sinyal_kilit_baslatmaz():
    k, role, saat = koruma("kepenk", 30, ok=False)
    assert k.darbe(1, 1000) is False
    role.ok = True
    assert k.darbe(1, 1000) and not k.son_atlanan  # ilk sinyal gitmediyse ikinci denenir


def test_kart_ozellikleri_aktarilir():
    k, role, saat = koruma()
    assert k.girisler() == [False] * 8 and k.son_hata is None


def test_bariyer_karari_kepenk_atlamasini_yazar():
    class Liste:
        def kontrol(self, p):
            return True, "Mehmet"
    k, role, saat = koruma("kepenk", 30)
    b = Bariyer(k, Liste())
    assert b.karar("karar", 1, "35BPT630") == ("ACILDI", "Mehmet")
    durum, aciklama = b.karar("karar", 2, "34ABC123")
    assert durum == "ACILDI" and "zaten" in aciklama and len(role.darbeler) == 1


def test_ayarlar_varsayilan_ve_denetim():
    yol = os.path.join(tempfile.mkdtemp(), "ayarlar.json")
    a = settings.Ayarlar(yol)
    assert a.al("kapi_turu") == "bariyer"
    a.degistir({"kapi_turu": "kepenk", "kepenk_kilit_sn": 45})
    assert settings.Ayarlar(yol).hepsi()["kepenk_kilit_sn"] == 45
    for kotu in ({"kapi_turu": "kapi"}, {"kepenk_kilit_sn": -1}, {"kepenk_kilit_sn": "30"}, {"bilinmeyen": 1},
                 {"darbe_ms": True}, {"ikinci_arac": 1}):
        try:
            a.degistir(kotu)
            raise AssertionError(f"kabul edilmemeliydi: {kotu}")
        except ValueError:
            pass
    assert a.al("kapi_turu") == "kepenk"


def test_cihaz_adresleri_yalnizca_yerel_ip():
    yol = os.path.join(tempfile.mkdtemp(), "ayarlar.json")
    a = settings.Ayarlar(yol)
    assert a.al("kamera_ip") == "192.168.1.211" and a.al("role_ip") == "192.168.1.200"
    a.degistir({"kamera_ip": "10.77.0.11", "role_ip": "172.16.5.20"})
    assert settings.Ayarlar(yol).al("kamera_ip") == "10.77.0.11"
    for kotu in ("8.8.8.8", "127.0.0.1", "169.254.1.1", "192.168.1", "kamera.local", "", 5, "10.0.0.1:554"):
        try:
            a.degistir({"kamera_ip": kotu})
            raise AssertionError(f"kabul edilmemeliydi: {kotu}")
        except ValueError:
            pass
    assert a.al("kamera_ip") == "10.77.0.11"


def test_bozuk_ayar_dosyasi_varsayilana_doner():
    yol = os.path.join(tempfile.mkdtemp(), "ayarlar.json")
    with open(yol, "w", encoding="utf-8") as f:
        f.write("{bozuk")
    assert settings.Ayarlar(yol).hepsi() == settings.VARSAYILAN


def test_son_sinyal_dosyasi_programlar_arasi_paylasilir():
    yol = os.path.join(tempfile.mkdtemp(), "ayarlar.json")
    settings.Ayarlar(yol).degistir({"kapi_turu": "kepenk", "kepenk_kilit_sn": 60})
    r1, r2 = SahteRole(), SahteRole()
    panel, okuma = settings.kapi_korumasi(r1, yol), settings.kapi_korumasi(r2, yol)
    assert panel.darbe(1, 1000)
    assert okuma.darbe(1, 1000) and okuma.son_atlanan  # panel acti; okuma programi ikinci sinyal gondermez
    assert len(r1.darbeler) == 1 and r2.darbeler == []


def test_panel_ayarlar_adresi():
    from tests.test_dashboard import iste, kur
    from app.web import auth
    taban, p, s, r = kur()
    kod, a = iste(taban, "/api/ayarlar")
    assert kod == 200 and a["kapi_turu"] == "bariyer"
    kod, c = iste(taban, "/api/ayarlar", {"kapi_turu": "kepenk", "kepenk_kilit_sn": 40})
    assert kod == 200 and c["ayarlar"]["kapi_turu"] == "kepenk"
    assert iste(taban, "/api/ayarlar", {"kapi_turu": "yok"})[0] == 400
    # elle acma: ikinci basista uyari, role bir kez
    assert iste(taban, "/api/bariyer/ac", {"aciklama": "test"})[0] == 200
    kod, c = iste(taban, "/api/bariyer/ac", {"aciklama": "test"})
    assert kod == 200 and "zaten" in c.get("uyari", ""), c
    assert sum(1 for g in r.kart["gecmis"] if g[2]) == 1
    p.hesaplar.ekle("gorevli1", "Gizli-12345", auth.GOREVLI)
    gorevli = p.hesaplar.giris("gorevli1", "Gizli-12345", "test")[0]
    assert iste(taban, "/api/ayarlar", oturum=gorevli)[0] == 403
    assert iste(taban, "/api/ayarlar", {"kapi_turu": "bariyer"}, oturum=gorevli)[0] == 403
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
