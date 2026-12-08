"""Kapi korumasi: role kartinin onune konur, kapi turune gore 'ac' sinyalini suzer.

Neden: tek dugmeli kepenk kontrol kartlari her sinyalde sirayla ac -> dur -> kapat yapar. Kepenk acilirken
ikinci bir arac okunur ya da gorevli dugmeye basarsa kepenk aracin onunde durur. Bu yuzden kepenkte son
sinyalden sonra 'kilit' suresi boyunca yeni sinyal gonderilmez; kapi zaten aciliyor/acik sayilir.

Bariyerde suzme yoktur (her sinyal yalnizca acar).
Panel ve plaka okuma ayri programlar oldugu icin son sinyal zamani disaridan verilen bir yerde tutulur.
"""
from __future__ import annotations

import time
from typing import Callable

from app.ports import Role


class KapiKorumasi:
    """Role sozlesmesini uygular; darbe() True donerse kapi aciliyor demektir.

    ayar(): {"kapi_turu", "kepenk_kilit_sn", ...} sozlugu (her cagrida taze okunur).
    son_oku() / son_yaz(t): son sinyal zamani (saniye, time.time()).
    son_atlanan: son darbe() sinyal gondermeden 'zaten aciliyor' dediyse True.
    """

    def __init__(self, role: Role, ayar: Callable[[], dict], son_oku: Callable[[], float],
                 son_yaz: Callable[[float], None], saat: Callable[[], float] = time.time):
        self.role, self.ayar, self.son_oku, self.son_yaz, self.saat = role, ayar, son_oku, son_yaz, saat
        self.son_atlanan = False

    @property
    def son_hata(self):
        return getattr(self.role, "son_hata", None)

    def kalan_kilit(self) -> float:
        """Kepenkte yeni sinyal icin beklenecek saniye (bariyerde 0)."""
        a = self.ayar()
        if a.get("kapi_turu") != "kepenk":
            return 0.0
        gecen = self.saat() - self.son_oku()
        return max(0.0, a.get("kepenk_kilit_sn", 0) - gecen)

    def darbe(self, kanal: int, sure_ms: int) -> bool:
        if self.kalan_kilit() > 0:
            self.son_atlanan = True
            return True
        self.son_atlanan = False
        ok = self.role.darbe(kanal, sure_ms)
        if ok:
            self.son_yaz(self.saat())
        return ok

    _KENDI = {"role", "ayar", "son_oku", "son_yaz", "saat", "son_atlanan"}

    def __getattr__(self, ad):  # girisler(), baglanti_var_mi() gibi geri kalan her sey kartin kendisinden
        return getattr(self.role, ad)

    def __setattr__(self, ad, deger):  # kartin ayarini degistiren (test, bulut) sarmalayiciyi degil karti degistirsin
        if ad in self._KENDI:
            object.__setattr__(self, ad, deger)
        else:
            setattr(self.role, ad, deger)
