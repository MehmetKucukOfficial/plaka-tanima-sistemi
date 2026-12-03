"""Sozlesmeler: is kurallarinin dis dunyadan bekledigi en az sey.

Kurallar gercek karti ya da veritabanini degil bu sozlesmeyi bilir; parca degisince kural degismez.
"""
from typing import Protocol


class Role(Protocol):
    """Bariyere 'ac' darbesi verebilen sey (kart, bulut ya da testteki sahte kart)."""

    def darbe(self, kanal: int, sure_ms: int) -> bool: ...


class IzinKontrol(Protocol):
    """Plakanin izinli olup olmadigini ve nedenini soyleyen sey."""

    def kontrol(self, plaka: str) -> tuple[bool, str]: ...
