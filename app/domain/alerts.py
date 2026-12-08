"""Baglanti uyarisi: kamera ya da role karti bir sure ulasilamazsa bir kez 'koptu', geri gelince 'duzeldi'.

Saf kural: cihaza kendisi bakmaz, durumlar ve saat disaridan verilir. Kisa kopmalar (kablo oynamasi,
kameranin yeniden acilmasi) uyari yagdirmasin diye cihaz `esik_sn` boyunca kesintisiz kopuk kalmalidir.
"""
from __future__ import annotations


class BaglantiIzleyici:
    def __init__(self, esik_sn: float = 120):
        self.esik_sn = esik_sn
        self._kopus: dict[str, float] = {}   # cihaz -> ilk kopuk gorulme zamani
        self._uyarildi: set[str] = set()     # 'koptu' bildirilmis cihazlar

    def adim(self, durumlar: dict[str, bool], simdi: float) -> list[tuple[str, str]]:
        """durumlar: cihaz adi -> bagli mi. Donen: [(cihaz, 'koptu' | 'duzeldi'), ...]"""
        olaylar = []
        for ad, bagli in durumlar.items():
            if bagli:
                self._kopus.pop(ad, None)
                if ad in self._uyarildi:
                    self._uyarildi.discard(ad)
                    olaylar.append((ad, "duzeldi"))
            else:
                bas = self._kopus.setdefault(ad, simdi)
                if ad not in self._uyarildi and simdi - bas >= self.esik_sn:
                    self._uyarildi.add(ad)
                    olaylar.append((ad, "koptu"))
        return olaylar

    def kopuklar(self, simdi: float) -> dict[str, int]:
        """Uyarisi verilmis cihazlar ve kac saniyedir kopuk oldugu (ekranda gostermek icin)."""
        return {ad: round(simdi - self._kopus[ad]) for ad in self._uyarildi if ad in self._kopus}
