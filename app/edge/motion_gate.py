"""Islem kapisi: plaka aramayi yalnizca gerektiginde calistirir (bosta islemci harcanmasin).

- HareketAlgilayici: kucultulmus gri goruntude (varsayilan 320 px) hareketli ortalama arka plana gore
  degisen piksel orani. Maliyeti ihmal edilebilir (~1 ms).
- AracSensoru: role kartinin dijital girisinden (ornegin DI1'e bagli dongu dedektoru / fotosel) arac
  varligini arka planda okur.
- CikisFotoseli: cikistaki fotoselin girisini izler, her araci bir 'cikis' olarak bildirir.
- IslemKapisi: 'simdi plaka ara' kararini verir:
    sensor tanimliysa -> sensor aktifken (+ bekleme suresi)
    yoksa             -> hareket varken (+ bekleme suresi)
    her durumda       -> takip edilen plaka varken ve BOS_TARAMA_ARALIGI'nda bir (duran arac kacmasin)
"""
from __future__ import annotations

import threading
import time

import cv2
import numpy as np


class HareketAlgilayici:
    # esik=15: gri tonda yola yakin renkli araclar (ornegin kirmizi arac / gri asfalt ~20 fark) da yakalansin;
    # kamera gurultusu bulaniklastirma + en az %0.4 pikselin degismesi sartiyla elenir.
    def __init__(self, genislik: int = 320, esik: int = 15, min_oran: float = 0.004, ogrenme: float = 0.05):
        self.genislik, self.esik, self.min_oran, self.ogrenme = genislik, esik, min_oran, ogrenme
        self._arka = None
        self.son_oran = 0.0

    def hareket_var_mi(self, kare) -> bool:
        h, w = kare.shape[:2]
        olcek = self.genislik / max(1, w)
        gri = cv2.cvtColor(cv2.resize(kare, (self.genislik, max(1, int(h * olcek))), interpolation=cv2.INTER_AREA),
                           cv2.COLOR_BGR2GRAY)
        gri = cv2.GaussianBlur(gri, (5, 5), 0).astype(np.float32)
        if self._arka is None or self._arka.shape != gri.shape:
            self._arka = gri.copy()
            self.son_oran = 0.0
            return False
        fark = cv2.absdiff(gri, self._arka)
        cv2.accumulateWeighted(gri, self._arka, self.ogrenme)  # yavas isik degisimlerine uyum saglar
        self.son_oran = float((fark > self.esik).mean())
        return self.son_oran >= self.min_oran


class AracSensoru:
    """Role kartinin DI girisini arka planda okur (arac varken True)."""

    def __init__(self, role, giris: int, aralik: float = 0.2, ters: bool = False):
        self.role, self.giris, self.aralik, self.ters = role, giris, aralik, ters
        self.aktif = False
        self.son_okuma = 0.0
        self._dur = threading.Event()
        threading.Thread(target=self._dongu, daemon=True, name="arac-sensoru").start()

    def _dongu(self):
        while not self._dur.is_set():
            try:
                deger = self.role.girisler()[self.giris - 1]
                self.aktif = (not deger) if self.ters else deger
                self.son_okuma = time.time()
            except Exception:
                pass  # okunamazsa son deger korunur; saglik bilgisi son_okuma ile izlenir
            self._dur.wait(self.aralik)

    def calisiyor_mu(self) -> bool:
        return time.time() - self.son_okuma < 3.0

    def durdur(self):
        self._dur.set()


class CikisFotoseli:
    """Cikis fotoselini role kartinin bir girisinden izler; aracin isini kestigi her an icin bir kez geri cagirir.

    Neden kenar (kapali -> acik) sayilir: arac fotoselin onunde birkac saniye durur, bu sure boyunca giris
    acik kalir. Ayni aracin titresimi iki cikis sayilmasin diye iki sayim arasi en az 'ara_sn' olur.
    """

    def __init__(self, oku, giris: int, geri_cagir, aralik: float = 0.15, ara_sn: float = 3.0,
                 saat=time.monotonic, basla: bool = True):
        self.oku, self.giris, self.geri_cagir = oku, giris, geri_cagir
        self.aralik, self.ara_sn, self.saat = aralik, ara_sn, saat
        self._onceki = None  # ilk okuma kenar sayilmaz (program acilirken arac onundeyse cikis yazilmasin)
        self._son_sayim = -1e9
        self.son_okuma = 0.0
        self.sayac = 0
        self._dur = threading.Event()
        if basla:
            threading.Thread(target=self._dongu, daemon=True, name="cikis-fotoseli").start()

    def adim(self):
        """Bir okuma yapar; cikis saydiysa True. (Testler dogrudan cagirir.)"""
        try:
            deger = bool(self.oku()[self.giris - 1])
        except Exception:
            return False  # kart cevap vermedi: son durum korunur
        self.son_okuma = time.time()
        kenar = self._onceki is False and deger
        self._onceki = deger
        if kenar and self.saat() - self._son_sayim >= self.ara_sn:
            self._son_sayim = self.saat()
            self.sayac += 1
            try:
                self.geri_cagir()
            except Exception as e:  # kayit yazilamazsa izleme durmasin
                print(f"UYARI: cikis kaydi yazilamadi: {e}")
            return True
        return False

    def _dongu(self):
        while not self._dur.is_set():
            self.adim()
            self._dur.wait(self.aralik)

    def calisiyor_mu(self) -> bool:
        return time.time() - self.son_okuma < 3.0

    def durdur(self):
        self._dur.set()


class IslemKapisi:
    def __init__(self, hareket: HareketAlgilayici | None, sensor: AracSensoru | None = None,
                 bekleme_sn: float = 3.0, bos_tarama_araligi: float = 2.0):
        self.hareket, self.sensor = hareket, sensor
        self.bekleme_sn, self.bos_tarama_araligi = bekleme_sn, bos_tarama_araligi
        self._son_tetik = -1e9
        self._son_tarama = -1e9
        self.sebep = ""

    def islenmeli_mi(self, kare, zaman: float, izler_var: bool) -> bool:
        if self.sensor is not None and self.sensor.calisiyor_mu():
            tetik = self.sensor.aktif
            kaynak = "sensor"
        elif self.hareket is not None:
            tetik = self.hareket.hareket_var_mi(kare)
            kaynak = "hareket"
        else:
            tetik, kaynak = True, "surekli"
        if tetik:
            self._son_tetik = zaman
        if tetik or zaman - self._son_tetik < self.bekleme_sn:
            self.sebep = kaynak
        elif izler_var:
            self.sebep = "takip"
        elif zaman - self._son_tarama >= self.bos_tarama_araligi:
            self.sebep = "periyodik"
        else:
            self.sebep = "bekleme"
            return False
        self._son_tarama = zaman
        return True
