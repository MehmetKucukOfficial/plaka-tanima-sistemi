"""Izinli plaka listesi (SQLite: data/anpr.db) ve izin kontrolu.

  - plaka: bosluklu ya da bosluksuz yazilabilir (34 ABC 123 = 34ABC123)
  - baslangic / bitis: istege bagli, YYYY-AA-GG. Bos = sinirsiz.
  - Panelden yapilan degisiklik plaka okuma servisinde hemen gecerli olur.

Guvenlik:
  - Eslesme TAM olmalidir (tek karakter farki bile izin vermez).
  - Veritabani okunamazsa son okunan liste kullanilir; hic okunamadiysa KIMSEYE izin verilmez.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import date, datetime, timedelta

import database
from plate_rules import temizle

ALANLAR = ["plaka", "ad", "baslangic", "bitis", "not"]
_OKUMA_HATALARI = (sqlite3.Error, OSError)


class IzinliListe:
    def __init__(self, yol: str, csv_yolu: str | None = None):
        self.yol = yol
        self._kayitlar: dict[str, dict] = {}
        self._son_uyari = 0.0
        try:
            tasinan = database.hazirla(yol, csv_yolu)
            if tasinan:
                print(f"Izinli liste veritabanina tasindi: {tasinan} plaka (eski dosya data/yedek klasorunde).")
        except (*_OKUMA_HATALARI, ValueError) as e:  # servis cokmesin; liste bos kalirsa kapi acilmaz
            self._uyar(f"izinli liste hazirlanamadi: {e}")
        self.yukle()

    def _uyar(self, metin: str):
        if time.time() - self._son_uyari > 60:  # her karede ayni uyariyi yazma
            self._son_uyari = time.time()
            print(f"UYARI: {metin}")

    def yukle(self) -> bool:
        """Listeyi veritabanindan okur. Okunamazsa bellekteki son liste korunur."""
        try:
            with database.baglan(self.yol) as b:
                satirlar = b.execute("SELECT plaka, ad, baslangic, bitis, notu FROM araclar "
                                     "WHERE silinme IS NULL ORDER BY id").fetchall()
        except _OKUMA_HATALARI as e:
            self._uyar(f"izinli liste okunamadi ({e}); son okunan liste kullaniliyor ({len(self._kayitlar)} plaka).")
            return False
        self._kayitlar = {s["plaka"]: {"plaka": s["plaka"], "ad": s["ad"], "baslangic": s["baslangic"],
                                       "bitis": s["bitis"], "not": s["notu"]} for s in satirlar}
        return True

    def __len__(self):
        return len(self._kayitlar)

    def hepsi(self) -> list[dict]:
        """Gecerli kayitlar (eklenme sirasiyla)."""
        self.yukle()
        return [dict(v) for v in self._kayitlar.values()]

    def ekle_veya_guncelle(self, kayit: dict, eski_plaka: str | None = None) -> str:
        """Kaydi ekler/gunceller; plakanin kompakt halini dondurur. Hatali girdide ValueError."""
        k = {a: (kayit.get(a) or "").strip() for a in ALANLAR}
        plaka = temizle(k["plaka"])
        if not 4 <= len(plaka) <= 10:
            raise ValueError("Plaka 4-10 harf/rakam olmali")
        for alan in ("baslangic", "bitis"):
            if k[alan]:
                try:
                    date.fromisoformat(k[alan])
                except ValueError:
                    raise ValueError(f"{alan} tarihi YYYY-AA-GG biciminde olmali") from None
        if k["baslangic"] and k["bitis"] and k["baslangic"] > k["bitis"]:
            raise ValueError("Bitis tarihi baslangictan once olamaz")
        eski = temizle(eski_plaka or "")
        an = database.simdi()
        with database.baglan(self.yol) as b:
            if eski and eski != plaka:  # plaka degisti: eski kayit kapanir, gecmisi karismaz
                b.execute("UPDATE araclar SET silinme = ? WHERE plaka = ? AND silinme IS NULL", (an, eski))
            b.execute("INSERT INTO araclar (plaka, ad, baslangic, bitis, notu, eklenme) VALUES (?,?,?,?,?,?) "
                      "ON CONFLICT (plaka) WHERE silinme IS NULL DO UPDATE SET ad = excluded.ad, "
                      "baslangic = excluded.baslangic, bitis = excluded.bitis, notu = excluded.notu",
                      (plaka, k["ad"], k["baslangic"], k["bitis"], k["not"], an))
        self.yukle()
        return plaka

    def sil(self, plaka: str) -> bool:
        with database.baglan(self.yol) as b:
            n = b.execute("UPDATE araclar SET silinme = ? WHERE plaka = ? AND silinme IS NULL",
                          (database.simdi(), temizle(plaka))).rowcount
        self.yukle()
        return n > 0

    def eski_silinenleri_temizle(self, gun: int = 365) -> int:
        """Silinmis kayitlari saklama suresi dolunca tamamen siler (KVKK)."""
        sinir = (datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S")
        with database.baglan(self.yol) as b:
            return b.execute("DELETE FROM araclar WHERE silinme IS NOT NULL AND silinme < ?", (sinir,)).rowcount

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
