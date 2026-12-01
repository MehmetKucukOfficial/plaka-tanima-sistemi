"""Roboflow bulut plaka bulucu ("turkish-number-plates/1") - istege bagli, varsayilan KAPALI.

Bu model sadece plakanin YERINI bulur (nesne tespiti); yazisi yine yerel OCR modeliyle okunur.
Yerel plaka bulucunun alternatifi olarak resim/klasor okuma ve dogruluk olcumunde kullanilir:
    .venv\\Scripts\\python.exe plaka_oku.py --resim ornek.jpg --dedektor roboflow
    .venv\\Scripts\\python.exe degerlendir.py test_resimleri --dedektor roboflow   (yerel ile karsilastirmak
    icin ayni komutu --dedektor yerel ile de calistirin; ikisi = iki bulucunun birlesimi)

DIKKAT:
  - Goruntu Roboflow sunucularina (serverless.roboflow.com) gonderilir. Kamera goruntulerinde plaka ve
    insan yuzu vardir (KVKK kisisel veri). Bu yuzden canli modda kullanilmaz.
  - Her istek internet gecikmesi ekler ve Roboflow API kotasindan duser.
  - API anahtari koda/diske yazilmaz; ROBOFLOW_API_KEY ortam degiskeninden okunur ve
    Authorization: Bearer basligiyla gonderilir (sorgu dizesinde degil).
"""
from __future__ import annotations

import os

import cv2

MODEL_ID = os.environ.get("ROBOFLOW_MODEL_ID", "turkish-number-plates/1")
API_URL = "https://serverless.roboflow.com"
ANAHTAR_DEGISKENI = "ROBOFLOW_API_KEY"
MIN_GUVEN = 0.4

_istemci = None


class RoboflowHatasi(RuntimeError):
    pass


def _istemci_al():
    global _istemci
    if _istemci is not None:
        return _istemci
    anahtar = os.environ.get(ANAHTAR_DEGISKENI, "").strip()
    if not anahtar:
        raise RoboflowHatasi(
            f"{ANAHTAR_DEGISKENI} ortam degiskeni tanimli degil.\n"
            "  Anahtarinizi https://app.roboflow.com/settings/api adresinden alin ve PowerShell'de SIZ tanimlayin:\n"
            f"    [Environment]::SetEnvironmentVariable('{ANAHTAR_DEGISKENI}', '<anahtariniz>', 'User')\n"
            "  Sonra yeni bir terminal acin.")
    from inference_sdk import InferenceConfiguration, InferenceHTTPClient
    _istemci = InferenceHTTPClient(api_url=API_URL, api_key=anahtar).configure(
        InferenceConfiguration(api_key_transport="header"))  # anahtar Authorization basliginda gider
    return _istemci


def yanittan_kutular(sonuc, w: int, h: int, min_guven: float = MIN_GUVEN):
    """Roboflow JSON yanitini [(guven, (x1, y1, x2, y2))] listesine cevirir (merkez+boyut -> kose)."""
    if isinstance(sonuc, list):  # bazi surumler toplu cagrida liste dondurur
        sonuc = sonuc[0] if sonuc else {}
    kutular = []
    for p in (sonuc or {}).get("predictions", []):
        guven = float(p.get("confidence", 0.0))
        if guven < min_guven:
            continue
        cx, cy, bw, bh = (float(p[k]) for k in ("x", "y", "width", "height"))
        kutu = (max(0, int(cx - bw / 2)), max(0, int(cy - bh / 2)), min(w, int(cx + bw / 2)), min(h, int(cy + bh / 2)))
        if kutu[2] - kutu[0] >= 4 and kutu[3] - kutu[1] >= 4:
            kutular.append((guven, kutu))
    return sorted(kutular, reverse=True)


def plaka_kutulari(kare):
    """BGR goruntudeki plaka kutularini Roboflow modeliyle bulur: [(x1, y1, x2, y2)]."""
    h, w = kare.shape[:2]
    istemci = _istemci_al()
    try:
        # inference-sdk numpy (BGR) goruntuyu dogrudan kabul eder
        sonuc = istemci.infer(kare, model_id=MODEL_ID)
    except Exception as e:  # ag hatasi, kota, yanlis anahtar...
        mesaj = str(e)
        anahtar = os.environ.get(ANAHTAR_DEGISKENI, "")
        if anahtar:
            mesaj = mesaj.replace(anahtar, "***")  # anahtar hata metninde gorunmesin
        raise RoboflowHatasi(f"Roboflow istegi basarisiz: {mesaj[:300]}") from None
    return [k for _, k in yanittan_kutular(sonuc, w, h)]


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Kullanim: .venv\\Scripts\\python.exe roboflow_dedektor.py <resim>")
        raise SystemExit(1)
    import numpy as np

    img = cv2.imdecode(np.fromfile(sys.argv[1], dtype=np.uint8), cv2.IMREAD_COLOR)
    try:
        print(plaka_kutulari(img))
    except RoboflowHatasi as e:
        print(e)
        raise SystemExit(2)
