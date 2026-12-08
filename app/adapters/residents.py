"""Daireler ve kisilerin dairesi. (Arac ve misafir istekleri: requests_store.py)"""
from __future__ import annotations

from app.adapters import database


def _ad_denetle(ad) -> str:
    ad = " ".join(ad.split()) if isinstance(ad, str) else ""
    if not 1 <= len(ad) <= 40 or not ad.isprintable():
        raise ValueError("Daire adı 1-40 karakter olmalı (örnek: B-12)")
    return ad


class Daireler:
    def __init__(self, yol: str):
        self.yol = yol

    def listele(self) -> list[dict]:
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute(
                "SELECT d.ad, COUNT(k.id) AS kisi FROM daireler d LEFT JOIN kisiler k ON k.daire_id = d.id "
                "GROUP BY d.id ORDER BY d.ad")]

    def listele_idli(self) -> list[dict]:
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute("SELECT id, ad FROM daireler")]

    def ekle(self, ad):
        ad = _ad_denetle(ad)
        with database.baglan(self.yol, yaz=True) as b:
            if any(s[0].casefold() == ad.casefold() for s in b.execute("SELECT ad FROM daireler")):
                raise ValueError("Bu daire zaten var")
            b.execute("INSERT INTO daireler (ad) VALUES (?)", (ad,))

    def sil(self, ad):
        with database.baglan(self.yol, yaz=True) as b:
            no = self._no(b, ad)
            if b.execute("SELECT 1 FROM kisiler WHERE daire_id = ?", (no,)).fetchone():
                raise ValueError("Bu dairede kişi var; önce kişilerin dairesini değiştirin")
            if b.execute("SELECT 1 FROM araclar WHERE daire_id = ?", (no,)).fetchone():
                raise ValueError("Bu dairenin araç geçmişi var, silinemez")
            if b.execute("SELECT 1 FROM daire_kisileri WHERE daire_id = ?", (no,)).fetchone():
                raise ValueError("Bu dairenin malik/kiracı kaydı var, silinemez")
            b.execute("DELETE FROM istekler WHERE daire_id = ?", (no,))
            b.execute("DELETE FROM daireler WHERE id = ?", (no,))

    def kisiyi_yerlestir(self, kullanici, ad):
        """ad bos ise kisi daireden cikarilir."""
        with database.baglan(self.yol, yaz=True) as b:
            no = self._no(b, ad) if ad else None
            k = b.execute("SELECT id, daire_id FROM kisiler WHERE kullanici = ? AND onay = 1", (str(kullanici),)).fetchone()
            if not k:
                raise ValueError("Böyle bir kullanıcı yok")
            if k["daire_id"] == no:
                return
            b.execute("UPDATE kisiler SET daire_id = ?, daire_zamani = ? WHERE id = ?", (no, database.simdi(), k["id"]))
            b.execute("UPDATE istekler SET durum = 'iptal' WHERE kisi_id = ? AND durum = 'bekliyor'", (k["id"],))

    @staticmethod
    def _no(b, ad) -> int:
        s = b.execute("SELECT id FROM daireler WHERE ad = ?", (str(ad),)).fetchone()
        if not s:
            raise ValueError("Böyle bir daire yok")
        return s[0]
