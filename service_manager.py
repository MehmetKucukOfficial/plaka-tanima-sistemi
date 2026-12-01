"""Yonetim panelinden plaka okuma programini baslatir, izler ve durdurur.

- Program penceresiz (--pencere-yok) alt surec olarak calisir; kamera kullanici adi/sifresi komut
  satirina DEGIL, sadece alt surecin ortam degiskenine (bellekte) verilir.
- Beklenmedik sekilde kapanirsa artan bekleme suresiyle yeniden baslatilir.
- Kameraya baglanilamazsa (cikis kodu 3: genelde yanlis kullanici adi/sifre) yeniden DENEMEZ, durumu bildirir.
- durdur(): standart girisi kapatir -> program acik izleri kaydedip roleyi kapatarak duzgunce cikar.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from collections import deque

KLASOR = os.path.dirname(os.path.abspath(__file__))
CIKIS_BAGLANAMADI = 3
_RTSP_KIMLIK = re.compile(r"(rtsps?://)[^/@\s]+@", re.I)


class OkumaYoneticisi:
    def __init__(self, komut=None, klasor=KLASOR, gunluk_klasoru=os.path.join(KLASOR, "kayitlar", "gunluk")):
        self.gunluk_klasoru = gunluk_klasoru
        self.komut = komut or [sys.executable, os.path.join(KLASOR, "anpr_service.py"), "--alt-surec", "--pencere-yok"]
        self.klasor = klasor
        self._kilit = threading.Lock()
        self._surec: subprocess.Popen | None = None
        self._kullanici = self._sifre = None
        self._bariyer_kapali = False
        self._durduruluyor = False
        self.durum = "durduruldu"  # durduruldu | baslatiliyor | calisiyor | yeniden_baslatiliyor | baglanamadi
        self.baslama = None
        self.yeniden_baslatma = 0
        self.son_satirlar: deque[str] = deque(maxlen=200)
        self.sebep = ""  # baglanamadi durumunda anlasilir aciklama

    # --- disaridan ---
    def baslat(self, kullanici: str, sifre: str, bariyer_kapali: bool = False):
        with self._kilit:
            if self._surec and self._surec.poll() is None:
                raise RuntimeError("Plaka okuma zaten calisiyor")
            self._kullanici, self._sifre, self._bariyer_kapali = kullanici, sifre, bariyer_kapali
            self._durduruluyor = False
            self.yeniden_baslatma = 0
            self.son_satirlar.clear()
            self.sebep = ""
            self._calistir()

    def durdur(self, bekle: float = 10.0):
        with self._kilit:
            self._durduruluyor = True
            s = self._surec
        if s and s.poll() is None:
            try:
                s.stdin.close()  # program bunu 'dur' olarak algilar ve duzgunce kapanir
            except OSError:
                pass
            try:
                s.wait(timeout=bekle)
            except subprocess.TimeoutExpired:
                s.kill()
                self._satir("(program zamaninda kapanmadi, zorla durduruldu)")
        self.durum = "durduruldu"
        self._sifre = None  # bellekte gereksiz tutma

    def calisiyor_mu(self) -> bool:
        return self._surec is not None and self._surec.poll() is None

    def bilgi(self) -> dict:
        return {"durum": self.durum, "kullanici": self._kullanici or "", "baslama": self.baslama,
                "yeniden_baslatma": self.yeniden_baslatma, "bariyer_kapali": self._bariyer_kapali,
                "sebep": self.sebep,
                "son_satirlar": list(self.son_satirlar)[-40:]}

    # --- ic ---
    def _satir(self, metin: str):
        metin = self._gizle(metin)  # ikinci savunma hatti: hangi yoldan gelirse gelsin kimlik bilgisi yazilmaz
        satir = f"[{time.strftime('%H:%M:%S')}] {metin}" if not metin.startswith("[") else metin
        self.son_satirlar.append(satir)
        if self.gunluk_klasoru:  # gunluk dosya: kayitlar/gunluk/servis_YYYY-AA-GG.log (30 gun sonra arsivlenir)
            try:
                os.makedirs(self.gunluk_klasoru, exist_ok=True)
                with open(os.path.join(self.gunluk_klasoru, f"servis_{time.strftime('%Y-%m-%d')}.log"), "a",
                          encoding="utf-8") as f:
                    f.write(satir + "\n")
            except OSError:
                pass  # gunluk yazilamazsa servis durmasin

    def _calistir(self):
        ortam = dict(os.environ, PLAKA_KAMERA_KULLANICI=self._kullanici, PLAKA_KAMERA_SIFRE=self._sifre,
                     PLAKA_DURDUR_STDIN="1", PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        if self._bariyer_kapali:
            ortam["PLAKA_BARIYER_KAPALI"] = "1"
        else:
            ortam.pop("PLAKA_BARIYER_KAPALI", None)
        self.durum = "baslatiliyor"
        self.baslama = time.strftime("%Y-%m-%d %H:%M:%S")
        bayrak = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._surec = subprocess.Popen(self.komut, cwd=self.klasor, env=ortam, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                       encoding="utf-8", errors="replace", creationflags=bayrak)
        surec = self._surec
        threading.Thread(target=self._oku, args=(surec,), daemon=True).start()
        threading.Thread(target=self._izle, args=(surec,), daemon=True).start()

    def _gizle(self, satir: str) -> str:
        """Kutuphane mesajlarinda gecebilecek kimlik bilgilerini gizler (rtsp://kullanici:sifre@... ve sifrenin kendisi)."""
        satir = _RTSP_KIMLIK.sub(r"\1***:***@", satir)
        if self._sifre:
            satir = satir.replace(self._sifre, "***")
        return satir

    def _oku(self, surec):
        for satir in surec.stdout:
            satir = self._gizle(satir.rstrip())
            if not satir:
                continue
            if "401 Unauthorized" in satir or "403 Forbidden" in satir:
                self.sebep = "Kullanici adi veya sifre yanlis"
            self._satir(satir)
            if satir.startswith("Hazir.") and surec is self._surec:
                self.durum = "calisiyor"

    def _izle(self, surec):
        kod = surec.wait()
        with self._kilit:
            if surec is not self._surec or self._durduruluyor:
                return
            if kod == 0:
                self.durum = "durduruldu"
                return
            if kod == CIKIS_BAGLANAMADI:
                self.durum = "baglanamadi"
                if not self.sebep:
                    self.sebep = "Kameraya ulasilamadi (kablo/IP) ya da kullanici adi/sifre yanlis"
                self._satir(f"Kameraya baglanilamadi: {self.sebep}.")
                return
            self.yeniden_baslatma += 1
            bekle = min(30, 2 * self.yeniden_baslatma)
            self.durum = "yeniden_baslatiliyor"
            self._satir(f"Program beklenmedik sekilde kapandi (kod {kod}); {bekle} sn sonra yeniden baslatiliyor "
                        f"({self.yeniden_baslatma}. kez).")
        time.sleep(bekle)
        with self._kilit:
            if not self._durduruluyor and surec is self._surec:
                self._calistir()
