"""Kapi tarafi: bulutla esitleme. Baglantiyi hep kapi baslatir; modemde port acilmaz.

Baglanti kurulumu (yalnizca bu bilgisayarda):  python door_sync.py

- Plaka okuma ve bariyer karari bu dosyaya hic ugramaz: bulut ya da internet yokken kapi aynen calisir.
- Kayit tamponu gecisler.csv'nin kendisidir. Bulutun aldigini onayladigi satirlar isaretlenir, digerleri yeniden gonderilir.
- Kapida 30 gunden eski kayit arsive kaldirilir; internet 30 gunden uzun kesilirse o kayitlar buluta gitmez (arsivde durur).
"""
from __future__ import annotations

import csv
import getpass
import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from app.adapters import allowlist
from app.adapters import credentials
from app.adapters import database
from app.adapters import retention
from app.adapters.file_lock import kilitli
from app.paths import KLASOR

KIMLIK = os.path.join(KLASOR, "data", "bulut_kimlik.bin")
SUTUNLAR = ["plaka", "tarih", "saat", "ulke", "bariyer", "okuma_sayisi", "uyum_orani", "ortalama_guven", "olay", "dosya"]
PARTI = 5
ARALIK, EN_UZUN_ARALIK = 2.0, 60.0
ZAMAN_ASIMI = 8


class _Yonlendirme(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None  # anahtar baska bir adrese gitmesin


_acici = urllib.request.build_opener(_Yonlendirme)


def adres_denetle(adres: str) -> str:
    u = urlparse(adres.strip().rstrip("/"))
    if u.scheme == "https" and u.hostname or u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1"):
        return f"{u.scheme}://{u.netloc}"
    raise ValueError("Adres https:// ile başlamalı")


def satir_ozeti(s: list) -> str:
    return hashlib.sha256("\x1f".join(s).encode()).hexdigest()


class Esitleyici:
    def __init__(self, panel, adres: str, anahtar: str):
        self.panel, self.adres, self.anahtar = panel, adres_denetle(adres), anahtar
        self.son_hata = ""
        self._sonuc = None
        self._liste_gonder = False
        self._durum, self._durum_zamani = {}, 0.0
        self._csv_izi = None

    # --- ag ---
    def _gonder(self, yol: str, veri: bytes) -> dict:
        istek = urllib.request.Request(self.adres + yol, veri, {"X-Kapi-Anahtar": self.anahtar, "Content-Type": "application/octet-stream"})
        with _acici.open(istek, timeout=ZAMAN_ASIMI) as c:
            cevap = json.loads(c.read(5_000_000))
        if not isinstance(cevap, dict):
            raise ValueError("bulut cevabi anlasilamadi")
        return cevap

    # --- tampon ---
    def bekleyenler(self) -> list[list]:
        """CSV'de olup bulutun henuz onaylamadigi satirlar (eskiden yeniye)."""
        yol = self.panel.csv
        if not os.path.exists(yol):
            return []
        d = os.stat(yol)
        if self._csv_izi == (d.st_mtime_ns, d.st_size):
            return []  # son okumada hepsi gitmisti, dosya degismedi
        with kilitli(yol):
            d = os.stat(yol)
            with open(yol, encoding="utf-8-sig", newline="") as f:
                satirlar = [[(s.get(a) or "") for a in SUTUNLAR] for s in csv.DictReader(f, delimiter=";")]
        ozetler = {satir_ozeti(s) for s in satirlar}
        with database.baglan(self.panel.liste.yol, yaz=True) as b:
            giden = {s[0] for s in b.execute("SELECT ozet FROM buluta_giden")}
            b.executemany("DELETE FROM buluta_giden WHERE ozet = ?", [(o,) for o in giden - ozetler])  # arsivlenenler
        bekleyen = [s for s in satirlar if satir_ozeti(s) not in giden]
        if not bekleyen:
            self._csv_izi = (d.st_mtime_ns, d.st_size)
        return bekleyen

    def _isaretle(self, satirlar):
        with database.baglan(self.panel.liste.yol, yaz=True) as b:
            b.executemany("INSERT OR IGNORE INTO buluta_giden VALUES (?)", [(satir_ozeti(s),) for s in satirlar])

    def _foto_gonder(self, ad: str):
        if not retention._FOTO_AD.match(ad):
            return
        try:
            with open(os.path.join(self.panel.kayit_klasoru, ad), "rb") as f:
                veri = f.read()
        except OSError:
            return  # fotograf yoksa satir yine gider
        if veri.startswith(b"\xff\xd8\xff") and len(veri) <= 2_000_000:
            self._gonder("/kapi/foto/" + ad, veri)

    # --- bir tur ---
    def tur(self) -> bool:
        """Bir kez esitler. True: hemen bir tur daha gerekli."""
        if time.monotonic() - self._durum_zamani > 5:
            self._durum, self._durum_zamani = self.panel.durum(), time.monotonic()
        istek = {"durum": self._durum, "liste_ozet": self.panel.liste.ozet()}
        if self._sonuc:
            istek["sonuc"] = self._sonuc
        if self._liste_gonder:
            istek["liste"] = self.panel.liste.hepsi()
        # sonuc bekletilmez: bulutta biri bariyer dugmesinin cevabini bekliyor
        # fotograflar yavas: kucuk parcalarla gidilir, bariyer istegi gecikmesin
        parti = [] if self._sonuc else self.bekleyenler()[:PARTI]
        uygun = []
        for s in parti:
            try:
                time.strptime(f"{s[1]} {s[2]}", "%Y-%m-%d %H:%M:%S")
            except ValueError:
                self._isaretle([s])  # bozuk satir kuyrugu sonsuza dek tikamasin (dosyada durur)
                continue
            s9 = s[9] if retention._FOTO_AD.match(s[9]) else ""
            uygun.append([x[:100] if x.isprintable() else "" for x in s[:9]] + [s9])
        for s in uygun:
            self._foto_gonder(s[9])
        istek["gecisler"] = uygun
        basladi = time.monotonic()
        cevap = self._gonder("/kapi/esitle", json.dumps(istek).encode())
        if cevap.get("tamam") is not True:
            raise ValueError("bulut onaylamadi")
        self._sonuc, self._liste_gonder = None, cevap.get("liste_iste") is True
        if cevap.get("komut"):  # once bariyer, gecikmesin
            self._komut(cevap["komut"], gec=time.monotonic() - basladi > ZAMAN_ASIMI)
        if parti:
            self._isaretle(parti)
        if "liste" in cevap:
            self.panel.liste.degistir(allowlist.liste_denetle(cevap["liste"]))
        self.son_hata = ""
        return bool(parti or self._sonuc or self._liste_gonder)

    def _komut(self, komut, gec=False):
        if not isinstance(komut, dict) or komut.get("islem") != "bariyer_ac":
            return
        tamam, hata = False, ""
        if gec:  # istek yolda cok kalmis: bariyer beklenmedik anda acilmasin
            self._sonuc = {"id": komut.get("id"), "tamam": False, "hata": "istek kapıya geç ulaştı, bariyer açılmadı"}
            return
        try:  # kayit yazilamazsa bariyer acilmaz
            no = self.panel.islemler.basla("bulut", "bulut", "bulut", "bariyer/ac")
            tamam = bool(self.panel.bariyeri_ac())
            hata = "" if tamam else f"röle kartı cevap vermedi: {self.panel.role.son_hata}"
            self.panel.islemler.bitir(no, "tamam" if tamam else "hata")
            self.panel.manuel_gecis_yaz("ACILDI" if tamam else "HATA")
        except (sqlite3.Error, OSError) as e:
            hata = hata or ("" if tamam else f"kapı kayıt yazamadı ({type(e).__name__})")
        self._sonuc = {"id": komut.get("id"), "tamam": tamam, "hata": hata}

    def dongu(self):
        bekle = ARALIK
        while True:
            hemen = False
            try:
                hemen = self.tur()
                bekle = ARALIK
            except Exception as e:  # esitleme hatasi kapiyi durdurmasin
                yeni = hata_yazisi(e)
                if yeni != self.son_hata:
                    print(f"UYARI: bulut: {yeni}")
                self.son_hata = yeni
                bekle = min(EN_UZUN_ARALIK, bekle * 2)
                self._sonuc = None if bekle > 15 else self._sonuc  # bulut artik beklemiyor
            if not hemen:
                time.sleep(bekle)


def hata_yazisi(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return "Kapı anahtarı geçersiz" if e.code == 401 else f"Bulut hatası ({e.code})"
    if isinstance(e, OSError):
        return "Buluta ulaşılamıyor; kayıtlar burada bekliyor"
    return f"Eşitleme hatası ({type(e).__name__}: {e})"


def bagla(panel, dosya: str = KIMLIK):
    """Baglanti kuruluysa esitleyiciyi dondurur; degilse None (sistem bulutsuz, eskisi gibi calisir)."""
    if not credentials.var_mi(dosya):
        return None
    kimlik = credentials.yukle(dosya)
    if not kimlik:
        print("UYARI: bulut baglantisi okunamadi; bulutsuz calisiliyor.")
        return None
    panel.liste_bulutta = True
    return Esitleyici(panel, *kimlik)


def kurulum_ekrani(dosya: str = KIMLIK, sor=input, gizli_sor=getpass.getpass):
    adres = adres_denetle(sor("Bulut adresi (https://...): "))
    anahtar = gizli_sor("Kapı anahtarı (yazarken görünmez): ").strip()
    if not anahtar:
        raise ValueError("Anahtar boş; hiçbir şey kaydedilmedi.")
    os.makedirs(os.path.dirname(dosya), exist_ok=True)
    credentials.kaydet(adres, anahtar, dosya)


if __name__ == "__main__":
    try:
        kurulum_ekrani()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Vazgeçildi; hiçbir şey değişmedi.")
    except (ValueError, OSError) as e:
        raise SystemExit(f"HATA: {e}")
    print("Kaydedildi. Sistemi Durdur/Başlat ile yeniden açın.")
