"""Simulasyon kipi: kamera ve role karti olmadan sistemi gostermek (musteri demosu, egitim).

Gercek cihazin yerine sahte parcalar konur; veriler ayri klasorde durur (gercek kayitlara dokunulmaz).
Panelden 'arac gonder' denince ayni is kurallari calisir: izinli liste, kapi karari, kepenk korumasi,
dogrula karti, cikis. Ekranda her yerde SIMULASYON yazar; gercek donanim varmis gibi gosterilmez.
"""
from __future__ import annotations

import time
from datetime import datetime

from app.domain.gate import Bariyer
from app.domain.plate_rules import bicimle, temizle


class SahteRole:
    """Role karti yerine: sinyali yalnizca sayar, hicbir cihaza baglanmaz."""

    son_hata = None

    def __init__(self):
        self.darbeler: list[float] = []

    def darbe(self, kanal: int, sure_ms: int) -> bool:
        self.darbeler.append(time.time())
        return True

    def ac(self, kanal: int) -> bool:
        return True

    def kapat(self, kanal: int) -> bool:
        return True

    def girisler(self) -> list[bool]:
        return [False] * 8

    def baglanti_var_mi(self) -> bool:
        return True


class SahteYonetici:
    """Plaka okuma programi yerine: simulasyonda gercek kamera programi baslatilmaz."""

    def calisiyor_mu(self) -> bool:
        return False

    def durdur(self, *a):
        return None

    def baslat(self, *a):
        raise ValueError("Simülasyonda gerçek plaka okuma başlatılmaz; 'Araç gönder' ile deneyin.")

    def bilgi(self) -> dict:
        return {"durum": "durdu", "kullanici": "", "baslama": None, "yeniden_baslatma": 0, "bariyer_kapali": False,
                "sebep": "Simülasyon: kamera yerine 'Araç gönder' kullanılır.", "son_satirlar": []}


def saha_durumu() -> dict:
    """Kamera yok, role sahte: panel bunu SIMULASYON etiketiyle gosterir."""
    return {"performans": None, "kamera": False, "role": True, "okuma_programi": False, "onizleme_yasi_sn": None}


class Simulator:
    """Kameranin okumasi yerine panelden gelen plakayi gercek kurallardan gecirir.

    panel: dashboard.Panel (liste, role, dogrulama, gecis_deposu, ayarlar).
    """

    def __init__(self, panel):
        self.panel = panel
        self._iz = 0

    def arac(self, plaka: str, yon: str = "giris", net: bool = True) -> dict:
        kompakt = temizle(str(plaka or ""))
        if not 4 <= len(kompakt) <= 10:
            raise ValueError("Plakayı yazın")
        if yon not in ("giris", "cikis"):
            raise ValueError("Yön giriş ya da çıkış olmalı")
        p = self.panel
        if yon == "cikis":  # uzaklasan arac: kepenge sinyal gitmez
            self._yaz(kompakt, "", "cikis (kamera)")
            return {"sonuc": "cikis", "yazi": "Çıkış yazıldı, kepenge sinyal gönderilmedi."}
        izinli, aciklama = p.liste.kontrol(kompakt)
        if not net:  # okuma bulanik: kapi acilmaz, gorevliye sorulur
            p.dogrulama.ekle(bicimle(kompakt), "", bool(izinli), aciklama if izinli else "", 3, 0.7)
            return {"sonuc": "dogrula", "yazi": "Plaka net okunamadı: görevliye doğrula kartı gitti."}
        self._iz += 1
        bariyer = Bariyer(p.role, p.liste, darbe_ms=p.ayarlar.al("darbe_ms"))
        durum, aciklama = bariyer.karar("karar", self._iz, kompakt)
        self._yaz(kompakt, durum, "karar")
        return {"sonuc": durum, "yazi": aciklama}

    def _yaz(self, kompakt: str, durum: str, olay: str):
        simdi = datetime.now()
        self.panel.gecis_deposu.ekle_sozluk({
            "plaka": bicimle(kompakt), "tarih": f"{simdi:%Y-%m-%d}", "saat": f"{simdi:%H:%M:%S}", "ulke": "Turkiye",
            "bariyer": durum, "okuma_sayisi": 5, "uyum_orani": "1.00", "ortalama_guven": "0.95", "olay": olay})
