"""Hesaplar, oturumlar ve yetki tablosu.

Unutulan sifre (yalnizca bu bilgisayarda):  .venv\\Scripts\\python.exe auth.py KULLANICI_ADI
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import re
import secrets
import sys
import threading
import time

import database

YONETICI, GOREVLI, SAKIN = "yonetici", "gorevli", "sakin"
YEREL = "yerel"  # baslat/durdur betikleri (data/yerel_anahtar.txt dosyasini okuyabilen)
HERKES = "herkes"
GIRISLI = {YONETICI, GOREVLI, SAKIN}

# Her adres burada olmali; tabloda olmayan adres reddedilir. '/' ile biten anahtar alt adresleri kapsar.
YETKILER = {
    ("GET", "/"): {HERKES},  # girisli degilse yalnizca giris sayfasi gosterilir
    ("GET", "/api/saglik"): {HERKES},
    ("GET", "/api/giris"): {HERKES},
    ("POST", "/api/giris"): {HERKES},
    ("POST", "/api/ilk_kurulum"): {HERKES},  # yalnizca bu bilgisayardan ve hic yonetici yokken
    ("GET", "/api/ben"): GIRISLI,
    ("POST", "/api/cikis"): GIRISLI,
    ("POST", "/api/sifre"): GIRISLI,
    ("GET", "/api/durum"): {YONETICI, GOREVLI},
    ("GET", "/api/gecisler"): {YONETICI, GOREVLI},  # gorevli: son 24 saat
    ("GET", "/kayit/"): {YONETICI, GOREVLI},  # gorevli: son 24 saat
    ("GET", "/onizleme.jpg"): {YONETICI, GOREVLI},
    ("GET", "/canli.mjpg"): {YONETICI, GOREVLI},
    ("POST", "/api/bariyer/ac"): {YONETICI, GOREVLI},  # sakin: gunluk sinirlarla birlikte 4. asamada
    ("GET", "/api/izinli"): {YONETICI},
    ("POST", "/api/izinli"): {YONETICI},
    ("POST", "/api/izinli/sil"): {YONETICI},
    ("GET", "/api/okuma"): {YONETICI, YEREL},
    ("POST", "/api/okuma/durdur"): {YONETICI, YEREL},
    ("POST", "/api/okuma/baslat"): {YONETICI},
    ("POST", "/api/okuma/kimlik_sil"): {YONETICI},
    ("GET", "/api/depolama"): {YONETICI},
    ("POST", "/api/bakim"): {YONETICI},
    ("GET", "/arsiv/"): {YONETICI},
    ("GET", "/api/islemler"): {YONETICI},
}


def izinli_roller(yontem: str, yol: str) -> set:
    tam = YETKILER.get((yontem, yol))
    if tam is not None:
        return tam
    for (y, on), roller in YETKILER.items():
        if y == yontem and on != "/" and on.endswith("/") and yol.startswith(on):
            return roller
    return set()


# --- sifre ---
_N, _R, _P = 2 ** 15, 8, 1
_scrypt_sirasi = threading.Semaphore(2)  # her hesap ~32 MB bellek kullanir


def _scrypt(sifre: str, tuz: bytes, n=_N, r=_R, p=_P) -> bytes:
    with _scrypt_sirasi:
        return hashlib.scrypt(sifre.encode("utf-8", "replace"), salt=tuz, n=n, r=r, p=p, maxmem=128 * 1024 * 1024, dklen=32)


def sifre_ozeti(sifre: str) -> str:
    tuz = secrets.token_bytes(16)
    return f"scrypt${_N}${_R}${_P}${tuz.hex()}${_scrypt(sifre, tuz).hex()}"


def sifre_dogru_mu(sifre: str, kayit: str) -> bool:
    _, n, r, p, tuz, ozet = kayit.split("$")
    return hmac.compare_digest(_scrypt(sifre, bytes.fromhex(tuz), int(n), int(r), int(p)), bytes.fromhex(ozet))


_BOS_OZET = f"scrypt${_N}${_R}${_P}${'00' * 16}${'00' * 32}"  # olmayan kullanici da ayni surede cevap alsin


def _sifre_denetle(sifre):
    if not isinstance(sifre, str) or not 8 <= len(sifre) <= 128:
        raise ValueError("Şifre 8-128 karakter olmalı")


def _kullanici_denetle(kullanici) -> str:
    k = kullanici.strip().lower() if isinstance(kullanici, str) else ""
    if not re.fullmatch(r"[a-z0-9._-]{3,32}", k):
        raise ValueError("Kullanıcı adı 3-32 karakter olmalı (a-z, 0-9, nokta, tire; Türkçe harf yok)")
    return k


class CokDeneme(Exception):
    def __init__(self, saniye: float):
        super().__init__(f"Çok fazla hatalı deneme. {max(1, round(saniye))} saniye sonra tekrar deneyin.")


class DenemeSayaci:
    """Deneme, sifre kontrolunden ONCE sayilir (ayni anda gelen istekler siniri asamasin)."""

    def __init__(self, sinir: int, bekleme: float = 60.0):
        self.sinir, self.bekleme = sinir, bekleme
        self._d: dict = {}  # anahtar -> [sayi, son deneme]
        self._kilit = threading.Lock()

    def say(self, anahtar):
        an = time.monotonic()
        with self._kilit:
            if len(self._d) > 5000:
                self._d = {k: v for k, v in self._d.items() if an - v[1] < self.bekleme}
            kayit = self._d.get(anahtar)
            if kayit is None or an - kayit[1] >= self.bekleme:
                kayit = self._d[anahtar] = [0, an]
            if kayit[0] >= self.sinir:
                raise CokDeneme(self.bekleme - (an - kayit[1]))
            kayit[0] += 1
            kayit[1] = an

    def sifirla(self, anahtar):
        with self._kilit:
            self._d.pop(anahtar, None)


class Hesaplar:
    SURE = {YONETICI: 12 * 3600, GOREVLI: 12 * 3600, SAKIN: 30 * 86400}

    def __init__(self, yol: str):
        self.yol = yol
        self._kisi_sayaci = DenemeSayaci(5)  # ayni adresten ayni hesaba
        self._ip_sayaci = DenemeSayaci(20)   # ayni adresten tum hesaplara

    def yonetici_var_mi(self) -> bool:
        with database.baglan(self.yol) as b:
            return b.execute("SELECT 1 FROM kisiler WHERE rol = 'yonetici'").fetchone() is not None

    def ekle(self, kullanici, sifre, rol: str, ad="", yalniz_ilk: bool = False) -> int:
        kullanici = _kullanici_denetle(kullanici)
        _sifre_denetle(sifre)
        ozet = sifre_ozeti(sifre)
        with database.baglan(self.yol, yaz=True) as b:
            if yalniz_ilk and b.execute("SELECT 1 FROM kisiler WHERE rol = 'yonetici'").fetchone():
                raise ValueError("Yönetici hesabı zaten var")
            if b.execute("SELECT 1 FROM kisiler WHERE kullanici = ?", (kullanici,)).fetchone():
                raise ValueError("Bu kullanıcı adı zaten var")
            return b.execute("INSERT INTO kisiler (kullanici, ad, rol, sifre, eklenme) VALUES (?,?,?,?,?)",
                             (kullanici, str(ad).strip()[:80], rol, ozet, database.simdi())).lastrowid

    def giris(self, kullanici, sifre, ip: str):
        """Dogruysa (oturum anahtari, kisi); degilse None. Cok denemede CokDeneme."""
        k = kullanici.strip().lower()[:64] if isinstance(kullanici, str) else ""
        self._ip_sayaci.say(ip)
        self._kisi_sayaci.say((ip, k))
        with database.baglan(self.yol) as b:
            s = b.execute("SELECT * FROM kisiler WHERE kullanici = ? AND aktif = 1", (k,)).fetchone()
        sifre = sifre if isinstance(sifre, str) and len(sifre) <= 128 else ""
        if not sifre_dogru_mu(sifre, s["sifre"] if s else _BOS_OZET) or not s:
            return None
        # IP sayaci sifirlanmaz: kendi hesabi olan biri, araya dogru giris koyup baskalarini sinirsiz deneyemesin
        self._kisi_sayaci.sifirla((ip, k))
        anahtar = secrets.token_urlsafe(32)
        with database.baglan(self.yol, yaz=True) as b:
            # sifre bu arada degistiyse eski sifreyle oturum acilmasin
            if not b.execute("SELECT 1 FROM kisiler WHERE id = ? AND aktif = 1 AND sifre = ?", (s["id"], s["sifre"])).fetchone():
                return None
            b.execute("DELETE FROM oturumlar WHERE bitis < ?", (time.time(),))
            b.execute("INSERT INTO oturumlar VALUES (?,?,?)", (self._ozet(anahtar), s["id"], time.time() + self.SURE[s["rol"]]))
        return anahtar, {a: s[a] for a in ("id", "kullanici", "ad", "rol", "daire_id")}

    @staticmethod
    def _ozet(anahtar: str) -> str:
        return hashlib.sha256(anahtar.encode("utf-8", "replace")).hexdigest()

    def oturum(self, anahtar: str | None):
        if not anahtar:
            return None
        with database.baglan(self.yol) as b:
            s = b.execute("SELECT k.id, k.kullanici, k.ad, k.rol, k.daire_id FROM oturumlar o JOIN kisiler k ON k.id = o.kisi_id "
                          "WHERE o.ozet = ? AND o.bitis > ? AND k.aktif = 1", (self._ozet(anahtar), time.time())).fetchone()
        return dict(s) if s else None

    def cikis(self, anahtar: str):
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("DELETE FROM oturumlar WHERE ozet = ?", (self._ozet(anahtar),))

    def sifre_degistir(self, kisi: dict, eski, yeni, anahtar: str, ip: str):
        """Diger cihazlardaki oturumlari da kapatir."""
        _sifre_denetle(yeni)
        self._kisi_sayaci.say((ip, kisi["kullanici"]))
        with database.baglan(self.yol) as b:
            kayit = b.execute("SELECT sifre FROM kisiler WHERE id = ?", (kisi["id"],)).fetchone()[0]
        if not isinstance(eski, str) or len(eski) > 128 or not sifre_dogru_mu(eski, kayit):
            raise ValueError("Şu anki şifre yanlış")
        self._kisi_sayaci.sifirla((ip, kisi["kullanici"]))
        self._sifre_yaz(kisi["id"], yeni, koru=self._ozet(anahtar))

    def _sifre_yaz(self, kisi_id: int, yeni: str, koru: str = ""):
        ozet = sifre_ozeti(yeni)
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("UPDATE kisiler SET sifre = ? WHERE id = ?", (ozet, kisi_id))
            b.execute("DELETE FROM oturumlar WHERE kisi_id = ? AND ozet <> ?", (kisi_id, koru))

    def sifre_sifirla(self, kullanici: str, yeni: str):
        _sifre_denetle(yeni)
        with database.baglan(self.yol) as b:
            s = b.execute("SELECT id FROM kisiler WHERE kullanici = ?", (kullanici.strip().lower(),)).fetchone()
        if not s:
            raise ValueError("Böyle bir kullanıcı yok")
        self._sifre_yaz(s[0], yeni)


if __name__ == "__main__":
    from audit import IslemKaydi
    if len(sys.argv) != 2:
        raise SystemExit("Kullanim: python auth.py KULLANICI_ADI")
    vt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "anpr.db")
    s1 = getpass.getpass("Yeni sifre (yazarken gorunmez): ")
    if s1 != getpass.getpass("Yeni sifre tekrar: "):
        raise SystemExit("Sifreler ayni degil.")
    try:
        Hesaplar(vt).sifre_sifirla(sys.argv[1], s1)
        IslemKaydi(vt).basla(sys.argv[1], YEREL, "127.0.0.1", "sifre_sifirla", sonuc="tamam")
    except ValueError as e:
        raise SystemExit(str(e))
    print("Sifre degisti.")
