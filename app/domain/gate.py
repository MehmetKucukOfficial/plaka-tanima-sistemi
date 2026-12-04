"""Bariyer karari: okunan plaka izinli listede ise role kartiyla bariyere 'ac' darbesi verir.

Kurallar:
  - Sadece canli karar anlarinda ('karar', 'duzeltme') acilir. 'kapanis' (arac kameradan cikmis,
    az okumayla sonradan verilen karar) bariyeri ACMAZ; sadece kayda gecer.
  - Ayni arac (takip izi) icin bariyer en fazla bir kez acilir.
  - aktif=False (test modu): her sey hesaplanir ve kaydedilir ama role tetiklenmez.
  - Role karti cevap vermezse program durmaz; sonuc 'HATA' olarak kaydedilir.
"""
from __future__ import annotations


from app.ports import IzinKontrol, Role


class Bariyer:
    def __init__(self, role: Role | None, liste: IzinKontrol, kanal: int = 1, darbe_ms: int = 1000, aktif: bool = True):
        self.role, self.liste, self.kanal, self.darbe_ms, self.aktif = role, liste, kanal, darbe_ms, aktif
        self._acilan_izler: set[int] = set()

    def karar(self, tur: str, iz_id: int, kompakt: str) -> tuple[str, str]:
        """(durum, aciklama). durum: ACILDI | IZINLI_TEST | IZINLI_ACILMADI | IZINSIZ | HATA"""
        izinli, aciklama = self.liste.kontrol(kompakt)
        if not izinli:
            return "IZINSIZ", aciklama
        if tur == "kapanis":
            return "IZINLI_ACILMADI", f"{aciklama} (arac gecmisti)"
        if iz_id in self._acilan_izler:
            return "IZINLI_ACILMADI", f"{aciklama} (bu arac icin zaten acildi)"
        if not self.aktif or self.role is None:
            self._acilan_izler.add(iz_id)
            return "IZINLI_TEST", f"{aciklama} (test modu, role tetiklenmedi)"
        if self.role.darbe(self.kanal, self.darbe_ms):
            self._acilan_izler.add(iz_id)
            return "ACILDI", aciklama
        return "HATA", f"role karti cevap vermedi: {getattr(self.role, 'son_hata', '')}"
