"""Waveshare Modbus POE ETH Relay (B) kontrolu (Modbus TCP, ek kutuphane gerektirmez).

  CH1..CH8 roleler: fonksiyon 05 (tek bobin yaz), adres = kanal-1, FF00 = acik, 0000 = kapali
  Role durumu: fonksiyon 01, giris (DI1..DI8) durumu: fonksiyon 02

Guvenlik:
  - darbe() roleyi arka planda acar ve sure dolunca HER DURUMDA kapatir (hata olsa bile 'finally').
  - Darbe suresi en fazla MAKS_DARBE_MS ile sinirlidir (bariyer acik kalmasin).
  - Ag hatasi programi durdurmaz; False dondurur ve son hatayi 'son_hata' alaninda tutar.
"""
from __future__ import annotations

import os
import socket
import struct
import tempfile
import threading
import time

from app.adapters.file_lock import kilitli

MAKS_DARBE_MS = 5000


class RoleHatasi(RuntimeError):
    pass


class RoleKarti:
    def __init__(self, ip: str = "192.168.1.200", port: int = 502, birim: int = 1, zaman_asimi: float = 1.5,
                 ip_al=None):
        # ip_al: adres her istekte ayardan okunur (adres panelden ya da otomatik bulmayla degisince
        # program yeniden baslatilmadan yeni adres kullanilir)
        self._ip, self.ip_al = ip, ip_al
        self.port, self.birim, self.zaman_asimi = port, birim, zaman_asimi
        self._islem_no = 0
        self._kilit = threading.Lock()
        self.son_hata: str | None = None

    @property
    def ip(self) -> str:
        return self.ip_al() if self.ip_al else self._ip

    # --- Modbus TCP ---
    def _istek(self, pdu: bytes) -> bytes:
        with self._kilit:
            self._islem_no = (self._islem_no + 1) & 0xFFFF
            baslik = struct.pack(">HHHB", self._islem_no, 0, len(pdu) + 1, self.birim)
            with socket.create_connection((self.ip, self.port), timeout=self.zaman_asimi) as s:
                s.settimeout(self.zaman_asimi)
                s.sendall(baslik + pdu)
                cevap = b""
                while len(cevap) < 9:
                    parca = s.recv(260)
                    if not parca:
                        break
                    cevap += parca
                    if len(cevap) >= 6:
                        beklenen = 6 + struct.unpack(">H", cevap[4:6])[0]
                        if len(cevap) >= beklenen:
                            break
        if len(cevap) < 9:
            raise RoleHatasi("Role karti cevap vermedi")
        islem_no = struct.unpack(">H", cevap[0:2])[0]
        if islem_no != self._islem_no:
            raise RoleHatasi("Role kartindan beklenmeyen cevap")
        govde = cevap[7:]
        if govde[0] & 0x80:
            raise RoleHatasi(f"Role karti hata kodu dondu: {govde[1]}")
        return govde

    def _kanal_kontrol(self, kanal: int):
        if not 1 <= kanal <= 8:
            raise ValueError("kanal 1-8 arasinda olmali")

    def ayarla(self, kanal: int, acik: bool) -> bool:
        self._kanal_kontrol(kanal)
        try:
            self._istek(struct.pack(">BHH", 5, kanal - 1, 0xFF00 if acik else 0x0000))
            self.son_hata = None
            return True
        except (OSError, RoleHatasi) as e:
            self.son_hata = str(e)
            return False

    def ac(self, kanal: int) -> bool:
        return self.ayarla(kanal, True)

    def kapat(self, kanal: int) -> bool:
        return self.ayarla(kanal, False)

    def _bitler(self, fonksiyon: int) -> list[bool]:
        govde = self._istek(struct.pack(">BHH", fonksiyon, 0, 8))
        bayt = govde[2]
        return [bool(bayt & (1 << i)) for i in range(8)]

    def roleler(self) -> list[bool]:
        return self._bitler(1)

    def girisler(self) -> list[bool]:
        return self._bitler(2)

    def baglanti_var_mi(self) -> bool:
        try:
            self.roleler()
            return True
        except (OSError, RoleHatasi) as e:
            self.son_hata = str(e)
            return False

    def _darbe_kilidi(self, kanal: int, sure_ms: int):
        """Panel ve plaka okuma ayni anda acarsa ilkinin 'kapat'i ikincinin darbesini yarida kesmesin: ikincisi bekler.
        Kilit alinamazsa kapi yine acilir. Birakma fonksiyonunu dondurur."""
        kilit = kilitli(os.path.join(tempfile.gettempdir(), f"anpr_role_{self.ip}_{self.port}_{kanal}"), sure_ms / 1000 + 1)
        try:
            kilit.__enter__()
        except OSError:  # TimeoutError dahil
            return lambda: None
        return lambda: kilit.__exit__(None, None, None)

    def darbe(self, kanal: int, sure_ms: int = 1000, bekle: bool = False) -> bool:
        """Roleyi sure_ms boyunca acar, sonra kapatir. Varsayilan: arka planda (program beklemez).

        Acma basarisizsa False doner. Kapatma her durumda denenir; ilk deneme basarisizsa tekrar edilir.
        """
        self._kanal_kontrol(kanal)
        sure_ms = max(50, min(int(sure_ms), MAKS_DARBE_MS))
        birak = self._darbe_kilidi(kanal, sure_ms)
        if not self.ac(kanal):
            self.kapat(kanal)  # yarim kalmis bir acmaya karsi
            birak()
            return False

        def kapat_sonra():
            try:
                time.sleep(sure_ms / 1000)
            finally:
                for _ in range(3):
                    if self.kapat(kanal):
                        break
                    time.sleep(0.2)
                birak()

        if bekle:
            kapat_sonra()
        else:
            threading.Thread(target=kapat_sonra, daemon=False, name=f"role-darbe-ch{kanal}").start()
        return True

    def hepsini_kapat(self) -> bool:
        return all([self.kapat(k) for k in range(1, 9)])


if __name__ == "__main__":
    import sys

    kart = RoleKarti()
    komut = sys.argv[1] if len(sys.argv) > 1 else "durum"
    if komut == "durum":
        print("Roleler :", ["ACIK" if b else "kapali" for b in kart.roleler()])
        print("Girisler:", ["ACIK" if b else "kapali" for b in kart.girisler()])
    elif komut == "darbe":
        kanal = int(sys.argv[2]) if len(sys.argv) > 2 else 1
        ms = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
        print("darbe:", kart.darbe(kanal, ms, bekle=True), kart.son_hata or "")
    else:
        print("Kullanim: python relay.py durum | darbe [kanal] [ms]")
