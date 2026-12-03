"""Gecis kayitlari (gecisler.csv) icin tek kapi: okuma, ekleme, yeniden yazma.

Plaka okuma, panel, bakim ve bulut ayni dosyayi kullanir; bu yuzden her yazma dosya kilidi altindadir.
Dosya bicimi: noktali virgulle ayrilmis, basi BOM'lu UTF-8 (Excel Turkce harfleri dogru acsin).
"""
from __future__ import annotations

import csv
import os
from datetime import datetime

from app.adapters.file_lock import kilitli

SUTUNLAR = ["plaka", "tarih", "saat", "ulke", "bariyer", "okuma_sayisi", "uyum_orani", "ortalama_guven", "olay", "dosya"]


class GecisDeposu:
    def __init__(self, yol: str):
        self.yol = yol

    def kilit(self):
        """Oku-degistir-yaz gibi birden cok adim tek seferde yapilacaksa disaridan alinir (ic ice alinmaz)."""
        return kilitli(self.yol)

    def var_mi(self) -> bool:
        return os.path.exists(self.yol)

    def izi(self) -> tuple[int, int]:
        """Dosya degisti mi diye bakmak icin (zaman, boyut)."""
        d = os.stat(self.yol)
        return d.st_mtime_ns, d.st_size

    # --- okuma ---
    def ham(self) -> list[list[str]]:
        """Baslik dahil butun satirlar; dosya yoksa bos."""
        if not self.var_mi():
            return []
        with open(self.yol, encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f, delimiter=";"))

    def sozlukler(self) -> list[dict]:
        if not self.var_mi():
            return []
        with open(self.yol, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter=";"))

    def izli_satirlar(self) -> tuple[tuple[int, int], list[list[str]]]:
        """Dosyanin izi ve SUTUNLAR sirasindaki satirlari; ikisi ayni ana ait olsun diye kilit altinda."""
        with self.kilit():
            return self.izi(), [[(s.get(a) or "") for a in SUTUNLAR] for s in self.sozlukler()]

    # --- yazma ---
    def ekle(self, satir: list):
        """SUTUNLAR sirasinda tek satir ekler; eski bicimdeki dosya kenara alinir, silinmez."""
        with self.kilit():
            if self.var_mi() and self._baslik() != SUTUNLAR:
                os.replace(self.yol, self.yol.replace(".csv", f"_eski_{datetime.now():%Y%m%d%H%M%S}.csv"))
            self._sona_yaz([satir] if self.var_mi() else [SUTUNLAR, satir])

    def ekle_sozluk(self, satir: dict):
        """Adlariyla verilen alanlari dosyanin kendi sutun sirasina gore ekler; olmayan alan bos kalir."""
        with self.kilit():
            yeni = not self.var_mi()
            baslik = SUTUNLAR if yeni else self._baslik()
            degerler = [satir.get(a, "") for a in baslik]
            self._sona_yaz([baslik, degerler] if yeni else [degerler])

    def ekle_yeniler(self, satirlar: list[tuple]) -> int:
        """Dosyada olmayanlari ekler (ayni satir iki kez gelirse bir kez yazilir). Eklenen sayisi."""
        with self.kilit():
            var = {tuple(s) for s in self.ham()}
            yeni = [s for s in dict.fromkeys(satirlar) if s not in var]
            if yeni:
                self._sona_yaz(yeni if var else [SUTUNLAR, *yeni], diske=True)
        return len(yeni)

    def yeniden_yaz(self, baslik: list, satirlar: list[list]):
        """Dosyayi tek hamlede degistirir. Kilidi cagiran almis olmalidir (bkz. kilit)."""
        gecici = self.yol + ".yaziliyor"
        with open(gecici, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(baslik)
            w.writerows(satirlar)
        os.replace(gecici, self.yol)

    # --- ic ---
    def _baslik(self) -> list[str]:
        with open(self.yol, encoding="utf-8-sig") as f:
            return f.readline().strip().split(";")

    def _sona_yaz(self, satirlar: list, diske: bool = False):
        # 'a' ile acilan dolu dosyaya Python ikinci kez BOM yazmaz
        with open(self.yol, "a", encoding="utf-8-sig", newline="") as f:
            csv.writer(f, delimiter=";").writerows(satirlar)
            if diske:  # 'aldim' demeden once gercekten diskte olsun
                f.flush()
                os.fsync(f.fileno())
