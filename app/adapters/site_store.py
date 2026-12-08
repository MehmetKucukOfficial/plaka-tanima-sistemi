"""Site yapisi ve gorevli kayitlari: daire bilgileri, malik/kiraci, arac ayrintilari, ziyaretci, kargo.

Daire adi (ornek 'B-12') tekil anahtar olarak kalir; blok/kat yalnizca bilgi ve suzme icindir.
Hicbir kisi kaydi silinmez: cikan kisinin 'bitis' tarihi dolar, boylece kim ne zaman oturdu belli olur.
KVKK: ziyaretci ve kargo kayitlari saklama suresi dolunca bakimda silinir (eskileri_temizle).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from app.adapters import database
from app.domain.plate_rules import bicimle, temizle

KISI_TURLERI = ("malik", "kiraci", "sakin")
KARGO_TURLERI = ("kargo", "kurye", "yemek", "diger")
ARAC_TIPLERI = ("", "otomobil", "suv", "ticari", "motosiklet", "diger")


def metin(deger, en_cok: int = 80, ad: str = "alan", zorunlu: bool = False) -> str:
    d = " ".join(deger.split()) if isinstance(deger, str) else ""
    if zorunlu and not d:
        raise ValueError(f"{ad} boş olamaz")
    if len(d) > en_cok or not d.isprintable():
        raise ValueError(f"{ad} en fazla {en_cok} karakter olmalı")
    return d


def tarih(deger, ad: str = "tarih") -> str:
    d = deger.strip() if isinstance(deger, str) else ""
    if d:
        try:
            date.fromisoformat(d)
        except ValueError:
            raise ValueError(f"{ad} YYYY-AA-GG biçiminde olmalı") from None
    return d


def no_denetle(no) -> int:
    if not isinstance(no, int) or isinstance(no, bool) or not 0 < no < 2 ** 62:
        raise ValueError("gecersiz istek")
    return no


def daire_no(b, ad, zorunlu: bool = True):
    if not ad:
        if zorunlu:
            raise ValueError("Daire seçin")
        return None
    s = b.execute("SELECT id FROM daireler WHERE ad = ?", (str(ad),)).fetchone()
    if not s:
        raise ValueError("Böyle bir daire yok")
    return s[0]


def kota_denetle(b, daire_id, plaka, kota):
    """Daireye yeni (misafir olmayan) arac eklenirken arac hakkini denetler.

    kota: (varsayilan_hak, ikinci_arac_izni) ya da None (sinir yok). Daireye ozel hak varsa o gecerlidir.
    Pasif, suresi bitmis ve misafir kayitlari sayilmaz; duzenlenen kaydin kendisi de sayilmaz
    (plaka: tek plaka ya da plaka degisiyorsa (yeni, eski) ikilisi).
    """
    if kota is None or daire_id is None:
        return
    varsayilan, ikinci = kota
    s = b.execute("SELECT arac_hakki FROM daireler WHERE id = ?", (daire_id,)).fetchone()
    hak = s["arac_hakki"] if s and s["arac_hakki"] else varsayilan
    if not ikinci:
        hak = 1
    bugun = date.today().isoformat()
    haric = (plaka,) if isinstance(plaka, str) else tuple(plaka)
    sayi = b.execute("SELECT COUNT(*) FROM araclar WHERE daire_id = ? AND silinme IS NULL AND aktif = 1 "
                     f"AND plaka NOT IN ({','.join('?' * len(haric))}) AND notu <> 'misafir' AND (bitis = '' OR bitis >= ?)",
                     (daire_id, *haric, bugun)).fetchone()[0]
    if sayi >= hak:
        raise ValueError(f"Bu dairenin araç hakkı dolu ({hak} araç). Önce eski aracı pasife alın ya da hakkı artırın.")


class SiteKayitlari:
    def __init__(self, yol: str):
        self.yol = yol

    # --- daire bilgileri ---
    def daireler(self) -> list[dict]:
        bugun = date.today().isoformat()
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute(
                "SELECT d.ad, d.blok, d.kat, d.durum, d.arac_hakki, "
                "(SELECT COUNT(*) FROM kisiler k WHERE k.daire_id = d.id) AS hesap, "
                "(SELECT COUNT(*) FROM araclar a WHERE a.daire_id = d.id AND a.silinme IS NULL AND a.aktif = 1 "
                " AND a.notu <> 'misafir') AS arac, "
                "(SELECT COUNT(*) FROM daire_kisileri p WHERE p.daire_id = d.id AND (p.bitis = '' OR p.bitis >= ?)) AS kisi "
                "FROM daireler d ORDER BY d.blok, d.ad", (bugun,))]

    def daire_guncelle(self, ad, blok="", kat="", durum="dolu", arac_hakki=None):
        blok, kat = metin(blok, 20, "Blok"), metin(kat, 10, "Kat")
        if durum not in ("dolu", "bos"):
            raise ValueError("Durum dolu ya da boş olmalı")
        if arac_hakki in ("", None):
            arac_hakki = None
        elif isinstance(arac_hakki, bool) or not isinstance(arac_hakki, int) or not 1 <= arac_hakki <= 20:
            raise ValueError("Araç hakkı 1-20 arasında olmalı (boş: varsayılan)")
        with database.baglan(self.yol, yaz=True) as b:
            no = daire_no(b, ad)
            b.execute("UPDATE daireler SET blok = ?, kat = ?, durum = ?, arac_hakki = ? WHERE id = ?",
                      (blok, kat, durum, arac_hakki, no))

    # --- malik / kiraci / sakin ---
    def kisiler(self, daire=None, eskiler: bool = False) -> list[dict]:
        bugun = date.today().isoformat()
        kosul, deger = ["1=1"], []
        if daire:
            kosul.append("d.ad = ?"); deger.append(str(daire))
        if not eskiler:
            kosul.append("(p.bitis = '' OR p.bitis >= ?)"); deger.append(bugun)
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute(
                "SELECT p.id, d.ad AS daire, d.blok, p.tur, p.ad, p.telefon, p.eposta, p.baslangic, p.bitis "
                f"FROM daire_kisileri p JOIN daireler d ON d.id = p.daire_id WHERE {' AND '.join(kosul)} "
                "ORDER BY d.blok, d.ad, p.tur, p.ad", deger)]

    def kisi_kaydet(self, veri: dict) -> int:
        """no varsa gunceller, yoksa ekler. Donen: kaydin numarasi."""
        tur = veri.get("tur")
        if tur not in KISI_TURLERI:
            raise ValueError("Tür malik, kiracı ya da sakin olmalı")
        ad = metin(veri.get("ad"), 80, "Ad", zorunlu=True)
        telefon = metin(veri.get("telefon"), 20, "Telefon")
        eposta = metin(veri.get("eposta"), 120, "E-posta")
        bas, bit = tarih(veri.get("baslangic"), "Başlangıç"), tarih(veri.get("bitis"), "Bitiş")
        if bas and bit and bas > bit:
            raise ValueError("Bitiş başlangıçtan önce olamaz")
        with database.baglan(self.yol, yaz=True) as b:
            daire = daire_no(b, veri.get("daire"))
            if veri.get("no"):
                n = b.execute("UPDATE daire_kisileri SET daire_id = ?, tur = ?, ad = ?, telefon = ?, eposta = ?, "
                              "baslangic = ?, bitis = ? WHERE id = ?",
                              (daire, tur, ad, telefon, eposta, bas, bit, no_denetle(veri["no"]))).rowcount
                if not n:
                    raise ValueError("Böyle bir kişi kaydı yok")
                return veri["no"]
            return b.execute("INSERT INTO daire_kisileri (daire_id, tur, ad, telefon, eposta, baslangic, bitis, eklenme) "
                             "VALUES (?,?,?,?,?,?,?,?)", (daire, tur, ad, telefon, eposta, bas, bit, database.simdi())).lastrowid

    def kisi_cikar(self, no):
        """Kisi daireden ayrildi: kayit silinmez, bitis bugun olur."""
        with database.baglan(self.yol, yaz=True) as b:
            n = b.execute("UPDATE daire_kisileri SET bitis = ? WHERE id = ?",
                          (date.today().isoformat(), no_denetle(no))).rowcount
        if not n:
            raise ValueError("Böyle bir kişi kaydı yok")

    # --- arac ayrintilari (izinli listenin disinda tutulur: bulut esitlemesi yalnizca izin bilgisini tasir) ---
    def arac_ayrintilari(self) -> dict[str, dict]:
        with database.baglan(self.yol) as b:
            return {s["plaka"]: dict(s) for s in b.execute(
                "SELECT plaka, marka, model, renk, tip, aktif FROM araclar WHERE silinme IS NULL")}

    def arac_ayrinti_kaydet(self, plaka, veri: dict):
        tip = veri.get("tip") or ""
        if tip not in ARAC_TIPLERI:
            raise ValueError("Araç tipi geçersiz")
        alanlar = (metin(veri.get("marka"), 30, "Marka"), metin(veri.get("model"), 30, "Model"),
                   metin(veri.get("renk"), 20, "Renk"), tip)
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("UPDATE araclar SET marka = ?, model = ?, renk = ?, tip = ? WHERE plaka = ? AND silinme IS NULL",
                      (*alanlar, temizle(str(plaka))))

    def arac_durum(self, plaka, aktif: bool, kota=None):
        """Araci pasife alir ya da yeniden acar (pasif arac kapiyi acmaz, kayit silinmez)."""
        if not isinstance(aktif, bool):
            raise ValueError("gecersiz istek")
        p = temizle(str(plaka))
        with database.baglan(self.yol, yaz=True) as b:
            s = b.execute("SELECT daire_id, notu FROM araclar WHERE plaka = ? AND silinme IS NULL", (p,)).fetchone()
            if not s:
                raise ValueError("Plaka listede yok")
            if aktif and s["notu"] != "misafir":
                kota_denetle(b, s["daire_id"], p, kota)
            b.execute("UPDATE araclar SET aktif = ? WHERE plaka = ? AND silinme IS NULL", (int(aktif), p))


class Ziyaretciler:
    def __init__(self, yol: str):
        self.yol = yol

    def giris(self, veri: dict, gorevli: str) -> int:
        ad = metin(veri.get("ad"), 80, "Ziyaretçi adı", zorunlu=True)
        plaka = temizle(metin(veri.get("plaka"), 12, "Plaka"))
        telefon, neden = metin(veri.get("telefon"), 20, "Telefon"), metin(veri.get("neden"), 120, "Neden")
        with database.baglan(self.yol, yaz=True) as b:
            daire = daire_no(b, veri.get("daire"), zorunlu=False)
            return b.execute("INSERT INTO ziyaretciler (ad, daire_id, plaka, telefon, neden, giris, gorevli) VALUES (?,?,?,?,?,?,?)",
                             (ad, daire, plaka, telefon, neden, database.simdi(), gorevli)).lastrowid

    def cikis(self, no):
        with database.baglan(self.yol, yaz=True) as b:
            n = b.execute("UPDATE ziyaretciler SET cikis = ? WHERE id = ? AND cikis = ''",
                          (database.simdi(), no_denetle(no))).rowcount
        if not n:
            raise ValueError("İçeride böyle bir ziyaretçi yok")

    def listele(self, bas: str = "", bit: str = "", sadece_iceride: bool = False, daire=None, limit: int = 500) -> list[dict]:
        kosul, deger = ["1=1"], []
        if sadece_iceride:
            kosul.append("z.cikis = ''")
        if bas:
            kosul.append("z.giris >= ?"); deger.append(bas)
        if bit:
            kosul.append("z.giris < ?"); deger.append(_ertesi(bit))
        if daire:
            kosul.append("d.ad = ?"); deger.append(str(daire))
        with database.baglan(self.yol) as b:
            # plaka kayitta bitisik (35KL120); ekranda okunur bicimde (35 KL 120) verilir
            return [dict(s) | {"plaka": bicimle(s["plaka"]) if s["plaka"] else ""} for s in b.execute(
                "SELECT z.id, z.ad, COALESCE(d.ad, '') AS daire, z.plaka, z.telefon, z.neden, z.giris, z.cikis, z.gorevli "
                f"FROM ziyaretciler z LEFT JOIN daireler d ON d.id = z.daire_id WHERE {' AND '.join(kosul)} "
                "ORDER BY z.giris DESC LIMIT ?", (*deger, limit))]

    def eskileri_temizle(self, gun: int) -> int:
        sinir = (datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S")
        with database.baglan(self.yol, yaz=True) as b:
            return b.execute("DELETE FROM ziyaretciler WHERE giris < ? AND cikis <> ''", (sinir,)).rowcount


class Kargolar:
    def __init__(self, yol: str):
        self.yol = yol

    def ekle(self, veri: dict, gorevli: str) -> int:
        tur = veri.get("tur") or "kargo"
        if tur not in KARGO_TURLERI:
            raise ValueError("Tür kargo, kurye, yemek ya da diğer olmalı")
        alici, firma = metin(veri.get("alici"), 80, "Alıcı"), metin(veri.get("firma"), 40, "Firma")
        aciklama = metin(veri.get("aciklama"), 200, "Açıklama")
        with database.baglan(self.yol, yaz=True) as b:
            daire = daire_no(b, veri.get("daire"))
            return b.execute("INSERT INTO kargolar (daire_id, alici, firma, tur, gelis, aciklama, gorevli) VALUES (?,?,?,?,?,?,?)",
                             (daire, alici, firma, tur, database.simdi(), aciklama, gorevli)).lastrowid

    def teslim(self, no, teslim_alan, gorevli: str, iade: bool = False):
        alan = metin(teslim_alan, 80, "Teslim alan", zorunlu=not iade)
        with database.baglan(self.yol, yaz=True) as b:
            n = b.execute("UPDATE kargolar SET durum = ?, teslim = ?, teslim_alan = ?, teslim_eden = ? "
                          "WHERE id = ? AND durum = 'bekliyor'",
                          ("iade" if iade else "teslim", database.simdi(), alan, gorevli, no_denetle(no))).rowcount
        if not n:
            raise ValueError("Bekleyen böyle bir kargo yok")

    def listele(self, durum: str = "", daire=None, bas: str = "", bit: str = "", limit: int = 500) -> list[dict]:
        kosul, deger = ["1=1"], []
        if durum:
            kosul.append("k.durum = ?"); deger.append(durum)
        if daire:
            kosul.append("d.ad = ?"); deger.append(str(daire))
        if bas:
            kosul.append("k.gelis >= ?"); deger.append(bas)
        if bit:
            kosul.append("k.gelis < ?"); deger.append(_ertesi(bit))
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute(
                "SELECT k.id, COALESCE(d.ad, '') AS daire, k.alici, k.firma, k.tur, k.gelis, k.durum, k.teslim, "
                "k.teslim_alan, k.aciklama, k.gorevli, k.teslim_eden "
                f"FROM kargolar k LEFT JOIN daireler d ON d.id = k.daire_id WHERE {' AND '.join(kosul)} "
                "ORDER BY k.gelis DESC LIMIT ?", (*deger, limit))]

    def eskileri_temizle(self, gun: int) -> int:
        sinir = (datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S")
        with database.baglan(self.yol, yaz=True) as b:
            return b.execute("DELETE FROM kargolar WHERE gelis < ? AND durum <> 'bekliyor'", (sinir,)).rowcount


def _ertesi(gun: str) -> str:
    """'bit' gunu dahil olsun diye ust sinir ertesi gunun basi."""
    return (date.fromisoformat(tarih(gun)) + timedelta(days=1)).isoformat()
