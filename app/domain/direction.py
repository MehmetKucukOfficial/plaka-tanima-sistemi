"""Aracin yonu: tek kapili sitede giris ve cikis ayni kepenkten, ayni kameranin onunden gecer.

Kamera disari bakar: giren aracin onu yaklasir (plaka kutusu buyur), cikan aracin arkasi uzaklasir
(kutu kuculur). Cikan araca 'ac' sinyali gitmemeli: kepengi fotosel zaten acmistir ve tek dugmeli
kepenkte ikinci sinyal kapiyi aracin onunde durdurur.

Iki ipucu kullanilir:
  1. Plaka kutusunun buyuklugu iz boyunca nasil degisti (yaklasiyor / uzaklasiyor).
  2. Cikis fotoseli az once calistiysa, yonu belirsiz okuma cikis sayilir.
Acikca yaklasan arac, fotosel yeni calismis olsa bile giristir (cikanin arkasindan gelen arac beklemesin).
"""
from __future__ import annotations

UZAK_ORAN = 0.8      # son kutu alani / ilk kutu alani bu kadar ya da kucukse arac uzaklasiyor
YAKIN_ORAN = 1.25    # ... bu kadar ya da buyukse yaklasiyor
MIN_KUTU = 3         # yon icin gereken en az kutu
MIN_SURE = 0.25      # sn: kutular en az bu kadar zamana yayilmali
YON_BEKLE_SN = 0.6   # yon belirsizse karar en fazla bu kadar bekletilir (giren arac icin fark edilmez)


def _alan(k) -> float:
    return max(0.0, k[2] - k[0]) * max(0.0, k[3] - k[1])


def yon(kutular) -> str | None:
    """kutular: [(zaman, (x1, y1, x2, y2))]. 'yaklasiyor' | 'uzaklasiyor' | None (belli degil)."""
    if len(kutular) < MIN_KUTU or kutular[-1][0] - kutular[0][0] < MIN_SURE:
        return None
    # Ilk ve son ikiser kutunun ortalamasi: tek bozuk kutu yonu cevirmesin
    bas = sum(_alan(k) for _, k in kutular[:2]) / 2
    son = sum(_alan(k) for _, k in kutular[-2:]) / 2
    if bas <= 0:
        return None
    oran = son / bas
    if oran <= UZAK_ORAN:
        return "uzaklasiyor"
    if oran >= YAKIN_ORAN:
        return "yaklasiyor"
    return None


def cikis_mi(arac_yonu: str | None, fotosel_once_sn: float | None, pencere_sn: float) -> bool:
    """Okunan plaka cikis mi? fotosel_once_sn: cikis fotoseli kac saniye once calisti (None: hic)."""
    if arac_yonu == "uzaklasiyor":
        return True
    if arac_yonu == "yaklasiyor":
        return False
    return fotosel_once_sn is not None and 0 <= fotosel_once_sn <= pencere_sn


class YonBekletici:
    """Yonu henuz belli olmayan karari kisa bir sure bekletir.

    Neden: takipci net bir karede ikinci karede karar verebilir; o an yon icin yeterli kutu yoktur.
    Cikan araci giris sanip kepenge sinyal gondermektense birkac kare beklenir. Sure dolunca ya da yon
    belli olunca olay geri verilir.
    """

    def __init__(self, bekle_sn: float = YON_BEKLE_SN):
        self.bekle_sn = bekle_sn
        self._bekleyen: list[tuple[float, tuple]] = []

    def ekle(self, olay: tuple, zaman: float):
        self._bekleyen.append((zaman, olay))

    def hazir(self, zaman: float, kutular_al) -> list[tuple[tuple, str | None]]:
        """[(olay, yon)] : yonu belli olan ya da suresi dolan olaylar. kutular_al(olay) -> kutu gecmisi."""
        cikan, kalan = [], []
        for t, olay in self._bekleyen:
            y = yon(kutular_al(olay))
            if y is not None or zaman - t >= self.bekle_sn:
                cikan.append((olay, y))
            else:
                kalan.append((t, olay))
        self._bekleyen = kalan
        return cikan

    def __len__(self):
        return len(self._bekleyen)
