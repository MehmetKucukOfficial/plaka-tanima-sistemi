"""Bariyer karari: okunan plaka izinli listede ise role kartiyla bariyere 'ac' darbesi verir.

Kurallar:
  - Sadece canli karar anlarinda ('karar', 'duzeltme') acilir. 'kapanis' (arac kameradan cikmis,
    az okumayla sonradan verilen karar) bariyeri ACMAZ; sadece kayda gecer.
  - Ayni arac (takip izi) icin bariyer en fazla bir kez acilir.
  - aktif=False (test modu): her sey hesaplanir ve kaydedilir ama role tetiklenmez.
  - Role karti cevap vermezse program durmaz; sonuc 'HATA' olarak kaydedilir.
  - Kepenkte role, kapi korumasiyla (door.py) sarili gelir: kapi aciliyorsa yeni sinyal gitmez.
  - Oylama sonucu listede yoksa izin okumalarina bakilir (listeden_duzelt): kamera bir haneyi
    yanlis okuyup oylamayi kaydirmis olabilir (sahada goruldu, 2026-12-04).
"""
from __future__ import annotations


from app.domain.tracker import benzer
from app.ports import IzinKontrol, Role

LISTE_OKUMA_GUVENI = 0.85  # listedeki plakayla birebir ayni okumanin en az OCR guveni


class Bariyer:
    def __init__(self, role: Role | None, liste: IzinKontrol, kanal: int = 1, darbe_ms: int = 1000, aktif: bool = True):
        self.role, self.liste, self.kanal, self.darbe_ms, self.aktif = role, liste, kanal, darbe_ms, aktif
        self._acilan_izler: set[int] = set()

    def listeden_duzelt(self, kompakt: str, okumalar) -> str:
        """Sonuc listede yoksa: okumalardan biri listedeki bir plakayla birebir ayni (yeterli guvenle)
        ve sonuctan yalnizca tek karakter farkliysa o plakayi dondurur; yoksa sonucu aynen dondurur.

        Neden tek aday sarti: iki farkli izinli plakaya benziyorsa hangisi oldugu belli degildir.
        """
        if self.liste.kontrol(kompakt)[0]:
            return kompakt
        adaylar = {p for p, g in okumalar
                   if p != kompakt and g >= LISTE_OKUMA_GUVENI and benzer(p, kompakt) and self.liste.kontrol(p)[0]}
        return adaylar.pop() if len(adaylar) == 1 else kompakt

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
            if getattr(self.role, "son_atlanan", False):  # kepenk korumasi: kapi zaten aciliyordu
                return "ACILDI", f"{aciklama} (kepenk zaten aciliyordu, yeni sinyal gonderilmedi)"
            return "ACILDI", aciklama
        return "HATA", f"role karti cevap vermedi: {getattr(self.role, 'son_hata', '')}"
