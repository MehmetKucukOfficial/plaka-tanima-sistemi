"""Izinli plaka listesi (SQLite: data/anpr.db) ve izin kontrolu.

  - plaka: bosluklu ya da bosluksuz yazilabilir (34 ABC 123 = 34ABC123)
  - baslangic / bitis: istege bagli, YYYY-AA-GG. Bos = sinirsiz.
  - Panelden yapilan degisiklik plaka okuma servisinde hemen gecerli olur.

Guvenlik:
  - Eslesme TAM olmalidir (tek karakter farki bile izin vermez).
  - Veritabani okunamazsa son okunan liste kullanilir; hic okunamadiysa KIMSEYE izin verilmez.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from datetime import date, datetime, timedelta

from app.adapters import database
from app.adapters.site_store import kota_denetle
from app.domain.plate_rules import temizle

ALANLAR = ["plaka", "ad", "baslangic", "bitis", "not"]
_OKUMA_HATALARI = (sqlite3.Error, OSError)


def kayit_denetle(kayit: dict) -> dict:
    k = {a: (kayit.get(a) or "").strip() for a in ALANLAR}
    k["plaka"] = temizle(k["plaka"])
    if not 4 <= len(k["plaka"]) <= 10:
        raise ValueError("Plaka 4-10 harf/rakam olmali")
    for alan in ("baslangic", "bitis"):
        if k[alan]:
            try:
                date.fromisoformat(k[alan])
            except ValueError:
                raise ValueError(f"{alan} tarihi YYYY-AA-GG biciminde olmali") from None
    if k["baslangic"] and k["bitis"] and k["baslangic"] > k["bitis"]:
        raise ValueError("Bitis tarihi baslangictan once olamaz")
    return k


def liste_denetle(liste) -> list[dict]:
    """Agdan gelen liste: tek bir bozuk kayit bile varsa hicbiri kabul edilmez (eldeki liste korunur)."""
    if not isinstance(liste, list) or len(liste) > 10_000:
        raise ValueError("gecersiz liste")
    if not all(isinstance(k, dict) and all(isinstance(k.get(a, ""), str) for a in ALANLAR) for k in liste):
        raise ValueError("gecersiz liste kaydi")
    return [kayit_denetle(k) for k in liste]


class IzinliListe:
    def __init__(self, yol: str, csv_yolu: str | None = None):
        self.yol = yol
        self._kayitlar: dict[str, dict] = {}
        self._pasif: set[str] = set()  # pasife alinmis araclar: listede gorunur ama kapiyi acmaz
        self._son_uyari = 0.0
        self.kota = None  # (varsayilan_hak, ikinci_arac) dondurur ya da None; panel ayarlardan baglar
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
                satirlar = b.execute("SELECT plaka, ad, baslangic, bitis, notu, aktif FROM araclar "
                                     "WHERE silinme IS NULL ORDER BY id").fetchall()
        except _OKUMA_HATALARI as e:
            self._uyar(f"izinli liste okunamadi ({e}); son okunan liste kullaniliyor ({len(self._kayitlar)} plaka).")
            return False
        self._kayitlar = {s["plaka"]: {"plaka": s["plaka"], "ad": s["ad"], "baslangic": s["baslangic"],
                                       "bitis": s["bitis"], "not": s["notu"]} for s in satirlar}
        self._pasif = {s["plaka"] for s in satirlar if not s["aktif"]}
        return True

    def __len__(self):
        return len(self._kayitlar)

    def hepsi(self) -> list[dict]:
        """Gecerli kayitlar (eklenme sirasiyla)."""
        self.yukle()
        return [dict(v) for v in self._kayitlar.values()]

    def ekle_veya_guncelle(self, kayit: dict, eski_plaka: str | None = None, daire: str | None = None) -> str:
        """Kaydi ekler/gunceller; plakanin kompakt halini dondurur. Hatali girdide ValueError.

        daire: None = oldugu gibi kalir, '' = daireden cikar, ad = o daireye bagla."""
        k = kayit_denetle(kayit)
        plaka = k["plaka"]
        eski = temizle(eski_plaka or "")
        an = database.simdi()
        with database.baglan(self.yol, yaz=True) as b:
            onceki = b.execute("SELECT daire_id, notu FROM araclar WHERE plaka = ? AND silinme IS NULL", (eski or plaka,)).fetchone()
            no = onceki["daire_id"] if onceki else None
            if daire is not None:
                s = b.execute("SELECT id FROM daireler WHERE ad = ?", (str(daire),)).fetchone()
                if daire and not s:
                    raise ValueError("Böyle bir daire yok")
                no = s["id"] if s else None
            # arac hakki yalnizca daireye YENI katilan aracta denenir: hakki zaten asan eski dairede
            # mevcut aracin adini duzeltmek engellenmesin
            zaten_dairede = onceki and onceki["daire_id"] == no and onceki["notu"] != "misafir"
            if no is not None and k["not"] != "misafir" and not zaten_dairede:
                kota_denetle(b, no, (plaka, eski or plaka), self.kota() if self.kota else None)
            # daire degisti: eski kayit kapanir, yeni daire eskisinin gecislerini gormez
            b.execute("UPDATE araclar SET silinme = ? WHERE plaka = ? AND silinme IS NULL AND daire_id IS NOT ?", (an, plaka, no))
            if eski and eski != plaka:  # plaka degisti: eski kayit kapanir, gecmisi karismaz
                b.execute("UPDATE araclar SET silinme = ? WHERE plaka = ? AND silinme IS NULL", (an, eski))
            b.execute("INSERT INTO araclar (plaka, ad, baslangic, bitis, notu, eklenme, daire_id) VALUES (?,?,?,?,?,?,?) "
                      "ON CONFLICT (plaka) WHERE silinme IS NULL DO UPDATE SET ad = excluded.ad, "
                      "baslangic = excluded.baslangic, bitis = excluded.bitis, notu = excluded.notu",
                      (plaka, k["ad"], k["baslangic"], k["bitis"], k["not"], an, no))
        self.yukle()
        return plaka

    def daireleri(self) -> dict[str, str]:
        with database.baglan(self.yol) as b:
            return {s[0]: s[1] for s in b.execute("SELECT a.plaka, d.ad FROM araclar a JOIN daireler d ON d.id = a.daire_id "
                                                  "WHERE a.silinme IS NULL")}

    def ozet(self) -> str:
        """Listenin parmak izi: iki taraftaki liste ayni mi?"""
        kayitlar = sorted(self.hepsi(), key=lambda k: k["plaka"])
        return hashlib.sha256(json.dumps(kayitlar, sort_keys=True).encode()).hexdigest()

    def degistir(self, kayitlar: list[dict], bayrak: str = ""):
        """Listeyi tek islemde verilenle esitler (ya hepsi ya hic). bayrak: ayni islemde yazilan meta anahtari."""
        yeni = {k["plaka"]: k for k in kayitlar}
        an = database.simdi()
        with database.baglan(self.yol, yaz=True) as b:
            for s in b.execute("SELECT plaka FROM araclar WHERE silinme IS NULL").fetchall():
                if s[0] not in yeni:
                    b.execute("UPDATE araclar SET silinme = ? WHERE plaka = ? AND silinme IS NULL", (an, s[0]))
            for k in yeni.values():
                b.execute("INSERT INTO araclar (plaka, ad, baslangic, bitis, notu, eklenme) VALUES (?,?,?,?,?,?) "
                          "ON CONFLICT (plaka) WHERE silinme IS NULL DO UPDATE SET ad = excluded.ad, "
                          "baslangic = excluded.baslangic, bitis = excluded.bitis, notu = excluded.notu",
                          (k["plaka"], k["ad"], k["baslangic"], k["bitis"], k["not"], an))
            if bayrak:
                b.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (bayrak, an))
        self.yukle()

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
        if k["plaka"] in self._pasif:
            return False, "arac pasif"
        bugun = an.date()
        try:
            if k["baslangic"] and bugun < date.fromisoformat(k["baslangic"]):
                return False, f"izin {k['baslangic']} tarihinde basliyor"
            if k["bitis"] and bugun > date.fromisoformat(k["bitis"]):
                return False, f"izin {k['bitis']} tarihinde bitti"
        except ValueError:
            return False, "tarih bicimi hatali (YYYY-AA-GG olmali)"
        return True, k["ad"] or "izinli"
