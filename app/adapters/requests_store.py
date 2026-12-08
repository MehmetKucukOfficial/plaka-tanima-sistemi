"""Sakinlerin arac/misafir istekleri ve telefondan kapi acma siniri.

Sakinin dairesi istekten degil oturumdan alinir. Yonetici onaylamadan hicbir istek kapiyi acmaz.
"""
from __future__ import annotations

import ipaddress
from datetime import date, datetime, timedelta

from app.adapters import database
from app.adapters.allowlist import kayit_denetle
from app.adapters.site_store import kota_denetle
from app.domain.plate_rules import temizle


def _daire_no(kisi: dict) -> int:
    if not kisi.get("daire_id"):
        raise ValueError("Hesabınız bir daireye bağlı değil. Yöneticinize başvurun.")
    return kisi["daire_id"]


def _no(no) -> int:
    if not isinstance(no, int) or isinstance(no, bool) or not 0 < no < 2 ** 62:
        raise ValueError("gecersiz istek")
    return no


class Istekler:
    EN_COK_BEKLEYEN = 10     # kisi basina
    EN_UZUN_MISAFIR = 30     # gun
    EN_ILERI = 90            # gun

    def __init__(self, yol: str):
        self.yol = yol
        self.kota = None  # arac hakki: (varsayilan_hak, ikinci_arac) dondurur; panel baglar

    def ekle(self, kisi: dict, tur, plaka, ad, baslangic="", bitis=""):
        daire = _daire_no(kisi)
        if tur not in ("arac", "misafir") or not all(isinstance(x, str) for x in (plaka, ad, baslangic, bitis)):
            raise ValueError("gecersiz istek")
        ad = " ".join(ad.split())
        if not 1 <= len(ad) <= 60 or not ad.isprintable():
            raise ValueError("Ad 1-60 karakter olmalı")
        if tur == "arac":
            baslangic = bitis = ""
        k = kayit_denetle({"plaka": plaka, "ad": ad, "baslangic": baslangic, "bitis": bitis})
        if tur == "misafir":
            if not (k["baslangic"] and k["bitis"]):
                raise ValueError("Misafirin geliş ve gidiş gününü seçin")
            # 20261203 gibi yazim da gecerli sayilir; hep ayni bicimde saklanir
            ilk, son, bugun = date.fromisoformat(k["baslangic"]), date.fromisoformat(k["bitis"]), date.today()
            if ilk < bugun:
                raise ValueError("Geliş günü geçmişte olamaz")
            if son < ilk:
                raise ValueError("Gidiş günü gelişten önce olamaz")
            if (ilk - bugun).days > self.EN_ILERI:
                raise ValueError(f"En fazla {self.EN_ILERI} gün sonrası için istek yapılabilir")
            if (son - ilk).days >= self.EN_UZUN_MISAFIR:
                raise ValueError(f"Misafir izni en fazla {self.EN_UZUN_MISAFIR} gün olabilir")
            k["baslangic"], k["bitis"] = ilk.isoformat(), son.isoformat()
        with database.baglan(self.yol, yaz=True) as b:
            if b.execute("SELECT COUNT(*) FROM istekler WHERE kisi_id = ? AND durum = 'bekliyor'",
                         (kisi["id"],)).fetchone()[0] >= self.EN_COK_BEKLEYEN:
                raise ValueError("Çok fazla bekleyen isteğiniz var")
            if b.execute("SELECT 1 FROM istekler WHERE daire_id = ? AND plaka = ? AND durum = 'bekliyor'",
                         (daire, k["plaka"])).fetchone():
                raise ValueError("Bu plaka için bekleyen bir istek zaten var")
            b.execute("INSERT INTO istekler (kisi_id, daire_id, tur, plaka, ad, baslangic, bitis, zaman) VALUES (?,?,?,?,?,?,?,?)",
                      (kisi["id"], daire, tur, k["plaka"], ad, k["baslangic"], k["bitis"], database.simdi()))

    def iptal(self, kisi: dict, no):
        """Kendi bekleyen istegini ya da onaylanmis misafirini iptal eder; onayli misafirin izni hemen kalkar."""
        daire = _daire_no(kisi)
        with database.baglan(self.yol, yaz=True) as b:
            s = b.execute("SELECT * FROM istekler WHERE id = ? AND kisi_id = ? AND daire_id = ?",
                          (_no(no), kisi["id"], daire)).fetchone()
            if not s:
                raise ValueError("Böyle bir isteğiniz yok")
            if s["durum"] == "onaylandi" and s["tur"] == "misafir":
                # yonetici kaydi sonradan degistirdiyse (tarih, daire) onun karari gecerlidir
                if not b.execute("UPDATE araclar SET silinme = ? WHERE id = ? AND silinme IS NULL AND daire_id = ? "
                                 "AND baslangic = ? AND bitis = ?",
                                 (database.simdi(), s["arac_id"], daire, s["baslangic"], s["bitis"])).rowcount:
                    raise ValueError("Bu izni yönetici değiştirmiş ya da kaldırmış. Yöneticinize başvurun.")
            elif s["durum"] != "bekliyor":
                raise ValueError("Bu istek artık iptal edilemez")
            b.execute("UPDATE istekler SET durum = 'iptal' WHERE id = ?", (s["id"],))

    def bekleyenler(self) -> list[dict]:
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute(
                "SELECT i.id, i.tur, i.plaka, i.ad, i.baslangic, i.bitis, i.zaman, d.ad AS daire, "
                "COALESCE(NULLIF(k.ad, ''), k.kullanici) AS kisi "
                "FROM istekler i JOIN daireler d ON d.id = i.daire_id JOIN kisiler k ON k.id = i.kisi_id "
                "WHERE i.durum = 'bekliyor' ORDER BY i.id")]

    def onayla(self, no):
        an, bugun = database.simdi(), date.today().isoformat()
        with database.baglan(self.yol, yaz=True) as b:
            s = self._bekleyen(b, no)
            if not b.execute("SELECT 1 FROM kisiler WHERE id = ? AND daire_id = ? AND aktif = 1 AND onay = 1 AND rol = 'sakin'",
                             (s["kisi_id"], s["daire_id"])).fetchone():
                raise ValueError("İsteyen kişinin hesabı kapalı ya da dairesi değişmiş; isteği reddedin")
            if s["bitis"] and s["bitis"] < bugun:
                raise ValueError("Bu isteğin tarihi geçmiş; isteği reddedin")
            ad, bas, bit, notu = s["ad"], s["baslangic"], s["bitis"], "misafir" if s["tur"] == "misafir" else ""
            var = b.execute("SELECT * FROM araclar WHERE plaka = ? AND silinme IS NULL", (s["plaka"],)).fetchone()
            if var and not (var["bitis"] and var["bitis"] < bugun):
                if s["tur"] == "arac" and var["daire_id"] is None:  # listedeki arac daireye baglanir, izni genislemez
                    ad, bas, bit, notu = var["ad"] or ad, var["baslangic"], var["bitis"], var["notu"]
                elif s["tur"] == "misafir" or var["daire_id"] != s["daire_id"]:
                    raise ValueError("Bu plaka izinli listede zaten var; önce oradaki kaydı düzenleyin ya da isteği reddedin")
            if s["tur"] == "arac":
                kota_denetle(b, s["daire_id"], s["plaka"], self.kota() if self.kota else None)
            if var:
                b.execute("UPDATE araclar SET silinme = ? WHERE id = ?", (an, var["id"]))
            arac = b.execute("INSERT INTO araclar (plaka, ad, baslangic, bitis, notu, daire_id, eklenme) VALUES (?,?,?,?,?,?,?)",
                             (s["plaka"], ad, bas, bit, notu, s["daire_id"], an)).lastrowid
            b.execute("UPDATE istekler SET durum = 'onaylandi', arac_id = ? WHERE id = ?", (arac, s["id"]))

    def reddet(self, no):
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("UPDATE istekler SET durum = 'reddedildi' WHERE id = ?", (self._bekleyen(b, no)["id"],))

    @staticmethod
    def _bekleyen(b, no):
        s = b.execute("SELECT * FROM istekler WHERE id = ? AND durum = 'bekliyor'", (_no(no),)).fetchone()
        if not s:
            raise ValueError("Bekleyen böyle bir istek yok")
        return s

    def bugunku_misafirler(self) -> list[dict]:
        """Gorevli icin: bugun gecerli, onaylanmis misafirler."""
        bugun = date.today().isoformat()
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute(
                "SELECT a.plaka, a.ad, a.bitis, d.ad AS daire FROM istekler i JOIN araclar a ON a.id = i.arac_id "
                "JOIN daireler d ON d.id = a.daire_id "
                "WHERE i.tur = 'misafir' AND i.durum = 'onaylandi' AND a.silinme IS NULL AND a.baslangic <= ? "
                "AND (a.bitis = '' OR a.bitis >= ?) ORDER BY d.ad, a.plaka", (bugun, bugun))]

    def sakin_ozeti(self, kisi: dict) -> dict:
        if not kisi.get("daire_id"):
            return {"daire": "", "araclar": [], "istekler": []}
        bugun = date.today().isoformat()
        with database.baglan(self.yol) as b:
            return {
                "daire": b.execute("SELECT ad FROM daireler WHERE id = ?", (kisi["daire_id"],)).fetchone()[0],
                "araclar": [dict(s) for s in b.execute(
                    "SELECT plaka, ad, baslangic, bitis FROM araclar a WHERE daire_id = ? AND silinme IS NULL AND (bitis = '' OR bitis >= ?) "
                    "AND NOT EXISTS (SELECT 1 FROM istekler i WHERE i.arac_id = a.id AND i.tur = 'misafir') ORDER BY id",
                    (kisi["daire_id"], bugun))],
                # izin yonetici tarafindan kaldirildiysa sakin 'onaylandi' gormesin
                "istekler": [dict(s) for s in b.execute(
                    "SELECT i.id, i.tur, i.plaka, i.ad, i.baslangic, i.bitis, i.zaman, CASE "
                    "WHEN i.durum IN ('bekliyor', 'onaylandi') AND i.bitis <> '' AND i.bitis < ? THEN 'bitti' "
                    "WHEN i.durum = 'onaylandi' AND (a.id IS NULL OR a.silinme IS NOT NULL) THEN 'kaldirildi' ELSE i.durum END AS durum "
                    "FROM istekler i LEFT JOIN araclar a ON a.id = i.arac_id "
                    "WHERE i.kisi_id = ? AND i.daire_id = ? ORDER BY i.id DESC LIMIT 50", (bugun, kisi["id"], kisi["daire_id"]))],
            }

    def gecmis(self, kisi: dict, satirlar: list[dict]) -> list[dict]:
        """Dairenin araclarinin, o dairede ve izinli olduklari surede yaptiklari gecisler + kisinin kendi actiklari (yeniden eskiye)."""
        if not kisi.get("daire_id"):
            return []
        yerlesme = kisi.get("daire_zamani") or ""
        araliklar: dict[str, list] = {}
        with database.baglan(self.yol) as b:
            for a in b.execute("SELECT plaka, baslangic, bitis, eklenme, silinme FROM araclar WHERE daire_id = ?", (kisi["daire_id"],)):
                ilk = max(a["eklenme"], a["baslangic"], yerlesme)
                son = min(a["silinme"] or "9", f"{a['bitis']} 23:59:60" if a["bitis"] else "9")
                araliklar.setdefault(a["plaka"], []).append((ilk, son))
            sonuc = [{"plaka": "-", "tarih": z[0][:10], "saat": z[0][11:], "bariyer": "ACILDI", "dosya": ""} for z in
                     b.execute("SELECT zaman FROM acmalar WHERE kisi_id = ? AND zaman >= ?", (kisi["id"], yerlesme))]
        for s in satirlar:
            an = f"{s.get('tarih')} {s.get('saat')}"
            if any(ilk <= an < son for ilk, son in araliklar.get(temizle(s.get("plaka") or ""), ())):
                sonuc.append({a: s.get(a) or "" for a in ("plaka", "tarih", "saat", "bariyer", "dosya")})
        return sorted(sonuc, key=lambda s: (s["tarih"], s["saat"]), reverse=True)

    def eskileri_temizle(self, gun: int):
        sinir = (datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S")
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("DELETE FROM acmalar WHERE zaman < ?", (sinir,))
            b.execute("DELETE FROM istekler WHERE zaman < ? AND durum <> 'onaylandi'", (sinir,))
            b.execute("DELETE FROM istekler WHERE zaman < ? AND (arac_id IS NULL OR (bitis <> '' AND bitis < ?))", (sinir, sinir[:10]))


class SinirAsildi(Exception):
    """Sakin kapiyi cok sik acmak istedi."""


class SakinKapisi:
    """Sakinin telefondan kapi acma siniri. Hak, kapi acilmadan ONCE yazilir: ayni anda gelen istekler siniri asamaz."""
    ARA_SN = 60
    GUNLUK = 10

    def __init__(self, yol: str):
        self.yol = yol

    def hak_al(self, kisi: dict, ip: str) -> int:
        _daire_no(kisi)
        if not ipaddress.ip_address(ip).is_private:
            raise ValueError("Kapı yalnızca binanın ağına bağlıyken açılır")
        with database.baglan(self.yol, yaz=True) as b:
            an = datetime.now()
            n, son = b.execute("SELECT COUNT(*), MAX(zaman) FROM acmalar WHERE kisi_id = ? AND zaman >= ?",
                               (kisi["id"], f"{an:%Y-%m-%d} 00:00:00")).fetchone()
            if n >= self.GUNLUK:
                raise SinirAsildi(f"Bugünkü {self.GUNLUK} açma hakkınız doldu")
            if b.execute("SELECT 1 FROM acmalar WHERE kisi_id = ? AND zaman > ?",
                         (kisi["id"], f"{an - timedelta(seconds=self.ARA_SN):%Y-%m-%d %H:%M:%S}")).fetchone():
                raise SinirAsildi("Kapıyı az önce açtınız. 1 dakika bekleyin.")
            return b.execute("INSERT INTO acmalar (kisi_id, zaman) VALUES (?, ?)", (kisi["id"], f"{an:%Y-%m-%d %H:%M:%S}")).lastrowid

    def geri_ver(self, no: int):
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("DELETE FROM acmalar WHERE id = ?", (no,))

    def kalan(self, kisi: dict) -> int:
        with database.baglan(self.yol) as b:
            n = b.execute("SELECT COUNT(*) FROM acmalar WHERE kisi_id = ? AND zaman >= ?",
                          (kisi["id"], f"{date.today()} 00:00:00")).fetchone()[0]
        return max(0, self.GUNLUK - n)
