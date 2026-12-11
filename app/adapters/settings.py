"""Saha ayarlari (data/ayarlar.json): kapi turu, kepenk korumasi, fotosel girisi, arac hakki.

Panel ve plaka okuma ayri programlardir; ikisi de ayari her kullanimda dosyadan okur, boylece panelden
yapilan degisiklik okumayi yeniden baslatmadan gecerli olur. Dosya yoksa ya da bozuksa varsayilanlar kullanilir.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re

from app.adapters.file_lock import kilitli

VARSAYILAN = {
    "kapi_turu": "bariyer",   # bariyer | kepenk
    # Tek dugmeli (ac-dur-kapat) kepenkte acilirken gelen ikinci sinyal kapiyi durdurur. Son sinyalden
    # sonra bu kadar saniye yeni sinyal gonderilmez (acilma + acik bekleme suresi kadar olmali).
    "kepenk_kilit_sn": 30,
    "darbe_ms": 1000,         # role kac ms kapali kalsin (kumanda dugmesine basma suresi)
    "cikis_girisi": 0,        # cikis fotoselinin bagli oldugu role karti girisi (DI1-8); 0 = yok
    "arac_hakki": 2,          # daire basina varsayilan aktif arac sayisi
    "ikinci_arac": True,      # False: daireye ikinci arac eklenemez
    "baglanti_epostasi": True,  # kamera/role 2 dk kopuk kalirsa yoneticilere e-posta
    # Tek kapili site: kameranin onunden uzaklasan arac (arkasi gorunen) cikis sayilir, kepenge sinyal gitmez
    "kamera_cikis": True,
    "cikis_pencere_sn": 20,   # cikis fotoseli calistiktan sonra bu kadar sn yonu belirsiz okuma cikis sayilir
    # KVKK saklama (retention.py): bu kadar gun tam kalite, sonra kucuk fotografli aylik arsiv;
    # saklama_gun dolunca gecis, fotograf, islem kaydi, ziyaretci ve kargo kayitlari silinir
    "arsiv_gun": 30,
    "saklama_gun": 365,
    # Cihaz adresleri. Kamera ve role ayri bir cihaz aginda (2. Ethernet) olabilir. Role adresi her
    # sinyalde, kamera adresi her yeniden baglanmada okunur: yeniden baslatma gerekmez.
    "kamera_ip": "192.168.1.211",
    "role_ip": "192.168.1.200",
    # Cihazin degismeyen donanim numarasi (discovery.py): adres degisirse cihaz bununla yeniden bulunur.
    # Bos: henuz okunmadi (calisan cihazdan ilk denetimde okunur).
    "kamera_mac": "",
    "role_mac": "",
    "otomatik_bul": True,     # kamera/role cevap vermezse agda arayip adresi kendiliginden duzelt
}

# alan -> (tur, en az, en cok) ya da izin verilen degerler
_KURALLAR = {
    "kapi_turu": ("bariyer", "kepenk"),
    "kepenk_kilit_sn": (int, 0, 600),
    "darbe_ms": (int, 100, 5000),
    "cikis_girisi": (int, 0, 8),
    "arac_hakki": (int, 1, 20),
    "ikinci_arac": (bool,),
    "baglanti_epostasi": (bool,),
    "kamera_cikis": (bool,),
    "cikis_pencere_sn": (int, 0, 120),
    "arsiv_gun": (int, 7, 365),
    "saklama_gun": (int, 30, 3650),
    "kamera_ip": ("ip",),
    "role_ip": ("ip",),
    "kamera_mac": ("mac",),
    "role_mac": ("mac",),
    "otomatik_bul": (bool,),
}


def denetle(degisiklik: dict) -> dict:
    """Panelden gelen degisikligi denetler; bilinmeyen alan ya da gecersiz degerde ValueError."""
    if not isinstance(degisiklik, dict):
        raise ValueError("gecersiz istek")
    temiz = {}
    for ad, deger in degisiklik.items():
        kural = _KURALLAR.get(ad)
        if kural is None:
            raise ValueError(f"Bilinmeyen ayar: {ad}")
        if kural[0] is bool:
            if not isinstance(deger, bool):
                raise ValueError(f"{ad}: evet/hayır olmalı")
        elif kural[0] is int:
            if isinstance(deger, bool) or not isinstance(deger, int) or not kural[1] <= deger <= kural[2]:
                raise ValueError(f"{ad}: {kural[1]}-{kural[2]} arasında tam sayı olmalı")
        elif kural[0] == "ip":
            # Yalnizca yerel ag adresi: panelden internetteki bir adrese baglanilmasin
            try:
                adres = ipaddress.IPv4Address(deger if isinstance(deger, str) else "")
            except ValueError:
                raise ValueError(f"{ad}: 192.168.1.211 gibi bir IP adresi olmalı") from None
            if not adres.is_private or adres.is_loopback or adres.is_link_local:
                raise ValueError(f"{ad}: yerel ağ adresi olmalı (192.168.x.x, 10.x.x.x, 172.16-31.x.x)")
            deger = str(adres)
        elif kural[0] == "mac":
            # bos = bilinmiyor; yoksa aa-bb-cc-dd-ee-ff (':' de kabul edilir, '-' ile saklanir)
            temiz_mac = deger.strip().lower().replace(":", "-") if isinstance(deger, str) else None
            if temiz_mac is None or (temiz_mac and not re.fullmatch(r"(?:[0-9a-f]{2}-){5}[0-9a-f]{2}", temiz_mac)):
                raise ValueError(f"{ad}: aa-bb-cc-dd-ee-ff biçiminde donanım adresi olmalı")
            deger = temiz_mac
        elif deger not in kural:
            raise ValueError(f"{ad}: {', '.join(kural)} olmalı")
        temiz[ad] = deger
    return temiz


class Ayarlar:
    def __init__(self, yol: str):
        self.yol = yol

    def hepsi(self) -> dict:
        try:
            with open(self.yol, encoding="utf-8") as f:
                kayitli = json.load(f)
            kayitli = denetle({k: v for k, v in kayitli.items() if k in VARSAYILAN})
        except (OSError, ValueError, AttributeError):
            kayitli = {}  # bozuk dosya kapiyi kilitlemesin: varsayilanla devam
        return VARSAYILAN | kayitli

    def al(self, ad: str):
        return self.hepsi()[ad]

    def degistir(self, degisiklik: dict) -> dict:
        temiz = denetle(degisiklik)
        os.makedirs(os.path.dirname(os.path.abspath(self.yol)), exist_ok=True)
        with kilitli(self.yol):
            yeni = self.hepsi() | temiz
            gecici = self.yol + ".yaziliyor"
            with open(gecici, "w", encoding="utf-8") as f:
                json.dump(yeni, f, ensure_ascii=False, indent=1)
            os.replace(gecici, self.yol)
        return yeni


# --- son 'ac' sinyalinin zamani (panel ve plaka okuma ortak kullanir) ---
def son_sinyal_oku(yol: str) -> float:
    try:
        with open(yol, encoding="ascii") as f:
            return float(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0.0


def son_sinyal_yaz(yol: str, zaman: float):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(yol)), exist_ok=True)
        gecici = yol + ".yaziliyor"
        with open(gecici, "w", encoding="ascii") as f:
            f.write(f"{zaman:.3f}")
        os.replace(gecici, yol)
    except OSError:
        pass  # yazilamazsa kapi yine acilmistir; en kotu ihtimalle koruma bir kez calismaz


def kapi_korumasi(role, ayar_yolu: str):
    """Role kartini kapi korumasiyla sarar. Son sinyal zamani ayar dosyasinin yanindaki dosyada durur."""
    from app.domain.door import KapiKorumasi

    ayarlar = Ayarlar(ayar_yolu)
    zaman_yolu = os.path.join(os.path.dirname(os.path.abspath(ayar_yolu)), "son_sinyal.txt")
    return KapiKorumasi(role, ayarlar.hepsi, lambda: son_sinyal_oku(zaman_yolu),
                        lambda t: son_sinyal_yaz(zaman_yolu, t))
