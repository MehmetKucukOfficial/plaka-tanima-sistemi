"""Kamera kullanici adi/sifresini Windows DPAPI ile sifreli saklar.

- Sifre diske ACIK METIN yazilmaz. DPAPI (CryptProtectData) ile, sadece bu bilgisayardaki ayni Windows
  kullanicisinin cozebilecegi bicimde sifrelenir. Dosya baska bilgisayara/kullaniciya kopyalanirsa acilmaz.
- Dosya: kamera_kimlik.bin (git'e girmez).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os

KLASOR = os.path.dirname(os.path.abspath(__file__))
DOSYA = os.path.join(KLASOR, "kamera_kimlik.bin")
_EK_ENTROPI = b"plaka-tanima-kamera-v1"  # ayni kullanicinin baska programlari kolayca cozemesin


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(veri: bytes) -> _Blob:
    tampon = ctypes.create_string_buffer(veri, len(veri))
    b = _Blob(len(veri), ctypes.cast(tampon, ctypes.POINTER(ctypes.c_char)))
    b._tampon = tampon  # cop toplayici silmesin
    return b


def _cagir(fonksiyon, veri: bytes) -> bytes:
    giris, entropi, cikis = _blob(veri), _blob(_EK_ENTROPI), _Blob()
    if not fonksiyon(ctypes.byref(giris), None, ctypes.byref(entropi), None, None, 0x1, ctypes.byref(cikis)):
        raise OSError("Windows sifreleme (DPAPI) basarisiz")
    try:
        return ctypes.string_at(cikis.pbData, cikis.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(cikis.pbData)


def sifrele(veri: bytes) -> bytes:
    return _cagir(ctypes.windll.crypt32.CryptProtectData, veri)


def coz(veri: bytes) -> bytes:
    return _cagir(ctypes.windll.crypt32.CryptUnprotectData, veri)


def kaydet(kullanici: str, sifre: str, dosya: str = DOSYA):
    gecici = dosya + ".yaziliyor"
    with open(gecici, "wb") as f:
        f.write(sifrele(json.dumps({"k": kullanici, "s": sifre}).encode("utf-8")))
    os.replace(gecici, dosya)


def yukle(dosya: str = DOSYA):
    """(kullanici, sifre) ya da None (dosya yok / cozulemedi)."""
    try:
        with open(dosya, "rb") as f:
            d = json.loads(coz(f.read()).decode("utf-8"))
        return d["k"], d["s"]
    except (OSError, ValueError, KeyError):
        return None


def var_mi(dosya: str = DOSYA) -> bool:
    return os.path.exists(dosya)


def sil(dosya: str = DOSYA) -> bool:
    try:
        os.remove(dosya)
        return True
    except FileNotFoundError:
        return False
