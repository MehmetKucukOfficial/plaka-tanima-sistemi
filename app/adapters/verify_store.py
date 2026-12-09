"""Dogrulama kartlari (data/dogrula.json): emin olunamayan okumalar gorevliye sorulur.

Plaka okuma programi karti yazar, panel gosterir ve gorevlinin cevabini isler. Iki ayri program
oldugu icin kartlar kilitli bir dosyada durur. Bir kart en fazla bir kez kapanir: iki gorevli ayni anda
'Ac' derse kepenge iki sinyal gitmez. Cevapsiz kart SURE_SN sonra kendiliginden duser.
"""
from __future__ import annotations

import json
import os
import time

from app.adapters.file_lock import kilitli

SURE_SN = 300   # cevapsiz kart bu kadar sn sonra listeden duser (arac coktan gitmistir)
EN_COK = 30     # dosyada tutulan son kart sayisi


class DogrulamaDeposu:
    def __init__(self, yol: str):
        self.yol = yol

    def _oku(self) -> list[dict]:
        try:
            with open(self.yol, encoding="utf-8") as f:
                liste = json.load(f)
            return liste if isinstance(liste, list) else []
        except (OSError, ValueError):
            return []

    def _yaz(self, liste: list[dict]):
        os.makedirs(os.path.dirname(os.path.abspath(self.yol)), exist_ok=True)
        gecici = self.yol + ".yaziliyor"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump(liste[-EN_COK:], f, ensure_ascii=False)
        os.replace(gecici, self.yol)

    def ekle(self, plaka: str, dosya: str = "", listede: bool = False, ad: str = "", okuma: int = 0,
             guven: float = 0.0, zaman: float | None = None) -> int:
        with kilitli(self.yol):
            liste = self._oku()
            no = max((k.get("no", 0) for k in liste), default=0) + 1
            liste.append({"no": no, "plaka": plaka, "dosya": dosya, "listede": listede, "ad": ad,
                          "okuma": okuma, "guven": round(guven, 2), "t": zaman or time.time(), "durum": "bekliyor"})
            self._yaz(liste)
        return no

    def bekleyenler(self, simdi: float | None = None) -> list[dict]:
        simdi = simdi or time.time()
        return [k for k in self._oku() if k.get("durum") == "bekliyor" and simdi - k.get("t", 0) < SURE_SN]

    def kapat(self, no, durum: str, kim: str = "", simdi: float | None = None) -> dict | None:
        """Bekleyen karti kapatir ve dondurur; kart yoksa, suresi dolduysa ya da zaten kapandiysa None."""
        simdi = simdi or time.time()
        with kilitli(self.yol):
            liste = self._oku()
            for k in liste:
                if k.get("no") == no and k.get("durum") == "bekliyor" and simdi - k.get("t", 0) < SURE_SN:
                    k.update(durum=durum, kim=kim)
                    self._yaz(liste)
                    return k
        return None
