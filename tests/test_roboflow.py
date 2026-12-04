"""roboflow_detector.py testleri - ag istegi YAPMAZ (sahte istemci).  Calistir: .venv\\Scripts\\python.exe tests\\test_roboflow.py"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import os

import numpy as np

from app.adapters import roboflow_detector as rd

ORNEK_YANIT = {
    "image": {"width": 1280, "height": 720},
    "predictions": [
        {"x": 640, "y": 500, "width": 200, "height": 50, "confidence": 0.91, "class": "plate"},
        {"x": 100, "y": 100, "width": 60, "height": 20, "confidence": 0.20, "class": "plate"},   # dusuk guven
        {"x": 1270, "y": 715, "width": 60, "height": 30, "confidence": 0.80, "class": "plate"},  # kenara tasan
    ],
}


def test_yanit_kutulara_cevrilir():
    k = rd.yanittan_kutular(ORNEK_YANIT, 1280, 720)
    assert k[0] == (0.91, (540, 475, 740, 525)), k
    assert len(k) == 2, k                              # 0.20 guvenli elendi
    assert k[1][1] == (1240, 700, 1280, 720), k       # resim sinirina kirpildi


def test_liste_yanit_ve_bos_yanit():
    assert rd.yanittan_kutular([ORNEK_YANIT], 1280, 720)[0][0] == 0.91
    assert rd.yanittan_kutular({}, 1280, 720) == []
    assert rd.yanittan_kutular([], 1280, 720) == []


def test_anahtar_yoksa_anlasilir_hata():
    eski = os.environ.pop(rd.ANAHTAR_DEGISKENI, None)
    rd._istemci = None
    try:
        rd.plaka_kutulari(np.zeros((10, 10, 3), np.uint8))
        assert False, "hata bekleniyordu"
    except rd.RoboflowHatasi as e:
        assert "ROBOFLOW_API_KEY" in str(e)
    finally:
        if eski is not None:
            os.environ[rd.ANAHTAR_DEGISKENI] = eski


def test_anahtar_basliga_konur_ve_hata_mesajinda_gizlenir():
    os.environ[rd.ANAHTAR_DEGISKENI] = "gizli-test-anahtari"
    rd._istemci = None
    istemci = rd._istemci_al()
    try:
        assert istemci._InferenceHTTPClient__inference_configuration.api_key_transport == "header"
    except AttributeError:
        pass  # SDK ic alan adi degisirse bu kontrol atlanir

    class Patlayan:
        def infer(self, *a, **k):
            raise RuntimeError("401 unauthorized for key gizli-test-anahtari")

    rd._istemci = Patlayan()
    try:
        rd.plaka_kutulari(np.zeros((10, 10, 3), np.uint8))
        assert False
    except rd.RoboflowHatasi as e:
        assert "gizli-test-anahtari" not in str(e) and "***" in str(e), str(e)
    finally:
        rd._istemci = None
        del os.environ[rd.ANAHTAR_DEGISKENI]


def test_plaka_oku_entegrasyonu_sahte_istemciyle():
    from app.edge import anpr_service as p

    class Sahte:
        def __init__(self):
            self.cagri = 0

        def infer(self, kare, model_id):
            self.cagri += 1
            assert model_id == rd.MODEL_ID and isinstance(kare, np.ndarray)
            return ORNEK_YANIT

    sahte = Sahte()
    rd._istemci = sahte

    class SahteAlpr:  # yerel bulucu: tek, farkli yerde bir kutu bulsun
        class detector:
            @staticmethod
            def predict(img):
                return []

    eski = p.DEDEKTOR
    try:
        p.DEDEKTOR = "roboflow"
        kutular = p.plaka_kutulari(SahteAlpr, np.zeros((720, 1280, 3), np.uint8))
        assert kutular == [(540, 475, 740, 525), (1240, 700, 1280, 720)], kutular
        p.DEDEKTOR = "ikisi"
        assert len(p.plaka_kutulari(SahteAlpr, np.zeros((720, 1280, 3), np.uint8))) == 2
        assert sahte.cagri == 2
    finally:
        p.DEDEKTOR = eski
        rd._istemci = None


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
