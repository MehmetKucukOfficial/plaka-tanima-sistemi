"""Islem kaydi: kim, ne zaman, nereden, ne yapti.

Kayit islemden ONCE acilir ('basladi'), sonra sonucuyla kapatilir. Kayit acilamazsa islem yapilmaz;
program yarida kapanirsa satir 'basladi' olarak kalir. Sifreler hicbir zaman yazilmaz.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from app.adapters import database


class IslemKaydi:
    def __init__(self, yol: str):
        self.yol = yol

    def basla(self, kullanici: str, rol: str, ip: str, islem: str, ayrinti: str = "", sonuc: str = "basladi") -> int:
        with database.baglan(self.yol, yaz=True) as b:
            return b.execute("INSERT INTO islemler (zaman, kullanici, rol, ip, islem, ayrinti, sonuc) VALUES (?,?,?,?,?,?,?)",
                             (database.simdi(), kullanici[:64], rol, ip, islem, ayrinti[:200], sonuc)).lastrowid

    def bitir(self, no: int, sonuc: str):
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("UPDATE islemler SET sonuc = ? WHERE id = ?", (sonuc, no))

    def listele(self, adet: int = 100) -> list[dict]:
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute("SELECT * FROM islemler ORDER BY id DESC LIMIT ?", (adet,))]

    def eskileri_temizle(self, gun: int = 365) -> int:
        sinir = (datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S")
        with database.baglan(self.yol, yaz=True) as b:
            return b.execute("DELETE FROM islemler WHERE zaman < ?", (sinir,)).rowcount
