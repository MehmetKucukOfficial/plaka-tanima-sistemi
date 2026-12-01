"""Izinli plaka listesi (izinli_plakalar.csv) ve bariyer karari.

izinli_plakalar.csv (Excel'de duzenlenebilir, ; ile ayrilmis):
    plaka;ad;baslangic;bitis;not
    34ABC123;Ahmet Yilmaz;;;personel
    06XY4567;Misafir;2026-12-01;2026-12-03;sadece 3 gun

  - plaka: bosluklu ya da bosluksuz yazilabilir (34 ABC 123 = 34ABC123)
  - baslangic / bitis: istege bagli, YYYY-AA-GG. Bos = sinirsiz.
  - Dosya program calisirken degistirilirse yeni hali otomatik okunur.

Guvenlik: eslesme TAM olmalidir (tek karakter farki bile izin vermez).
"""
from __future__ import annotations

import csv
import os
from datetime import date, datetime

from plate_rules import temizle

BASLIK = ["plaka", "ad", "baslangic", "bitis", "not"]


class IzinliListe:
    def __init__(self, yol: str):
        self.yol = yol
        self._mtime = None
        self._kayitlar: dict[str, dict] = {}
        if not os.path.exists(yol):
            with open(yol, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f, delimiter=";").writerow(BASLIK)
        self.yukle()

    def yukle(self, zorla: bool = False):
        try:
            mtime = os.path.getmtime(self.yol)
        except OSError:
            return
        if not zorla and mtime == self._mtime:
            return
        kayitlar = {}
        try:
            with open(self.yol, encoding="utf-8-sig") as f:
                for s in csv.DictReader(f, delimiter=";"):
                    p = temizle(s.get("plaka", ""))
                    if p:
                        kayitlar[p] = {k: (s.get(k) or "").strip() for k in BASLIK}
        except (OSError, csv.Error) as e:
            print(f"UYARI: izinli liste okunamadi ({e}); onceki liste kullaniliyor.")
            return
        self._kayitlar, self._mtime = kayitlar, mtime

    def __len__(self):
        return len(self._kayitlar)

    # --- Yonetim paneli icin okuma/yazma ---
    def hepsi(self) -> list[dict]:
        """Listedeki kayitlar (dosyadaki sirayla)."""
        self.yukle()
        return [dict(v, plaka=k) for k, v in self._kayitlar.items()]

    def kaydet(self, kayitlar: list[dict]):
        """Tum listeyi atomik olarak yazar (yari yazilmis dosya olusmaz).

        Dosya Excel'de acik oldugu icin kilitliyse PermissionError firlar.
        """
        gecici = self.yol + ".yaziliyor"
        with open(gecici, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=BASLIK, delimiter=";", extrasaction="ignore")
            w.writeheader()
            for k in kayitlar:
                w.writerow({b: (k.get(b) or "").strip() for b in BASLIK})
        os.replace(gecici, self.yol)
        self.yukle(zorla=True)

    def ekle_veya_guncelle(self, kayit: dict, eski_plaka: str | None = None) -> str:
        """Kaydi ekler/gunceller; plakanin kompakt halini dondurur. Hatalarda ValueError."""
        plaka = temizle(kayit.get("plaka", ""))
        if not 4 <= len(plaka) <= 10:
            raise ValueError("Plaka 4-10 harf/rakam olmali")
        for alan in ("baslangic", "bitis"):
            deger = (kayit.get(alan) or "").strip()
            if deger:
                try:
                    date.fromisoformat(deger)
                except ValueError:
                    raise ValueError(f"{alan} tarihi YYYY-AA-GG biciminde olmali") from None
        if kayit.get("baslangic") and kayit.get("bitis") and kayit["baslangic"] > kayit["bitis"]:
            raise ValueError("Bitis tarihi baslangictan once olamaz")
        kayitlar = [k for k in self.hepsi() if k["plaka"] not in {plaka, temizle(eski_plaka or "")}]
        kayitlar.append(dict(kayit, plaka=plaka))
        self.kaydet(kayitlar)
        return plaka

    def sil(self, plaka: str) -> bool:
        plaka = temizle(plaka)
        kayitlar = self.hepsi()
        kalan = [k for k in kayitlar if k["plaka"] != plaka]
        if len(kalan) == len(kayitlar):
            return False
        self.kaydet(kalan)
        return True

    def kontrol(self, plaka: str, an: datetime | None = None):
        """(izinli_mi, aciklama) dondurur."""
        self.yukle()
        an = an or datetime.now()
        k = self._kayitlar.get(temizle(plaka))
        if not k:
            return False, "listede yok"
        bugun = an.date()
        try:
            if k["baslangic"] and bugun < date.fromisoformat(k["baslangic"]):
                return False, f"izin {k['baslangic']} tarihinde basliyor"
            if k["bitis"] and bugun > date.fromisoformat(k["bitis"]):
                return False, f"izin {k['bitis']} tarihinde bitti"
        except ValueError:
            return False, "tarih bicimi hatali (YYYY-AA-GG olmali)"
        return True, k["ad"] or "izinli"
