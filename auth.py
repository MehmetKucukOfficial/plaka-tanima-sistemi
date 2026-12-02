"""Hesaplar, oturumlar ve yetki tablosu.

Unutulan sifre (yalnizca bu bilgisayarda): scripts/reset_password.ps1 ya da python auth.py [KULLANICI_ADI]
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta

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
    ("POST", "/api/kayit_ol"): {HERKES},  # hesap yonetici onaylayana kadar hicbir yere giremez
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
    ("GET", "/api/hesaplar"): {YONETICI},
    ("POST", "/api/hesaplar"): {YONETICI},
    ("POST", "/api/hesaplar/sifre"): {YONETICI},
    ("POST", "/api/hesaplar/durum"): {YONETICI},
    ("POST", "/api/hesaplar/onayla"): {YONETICI},
    ("POST", "/api/hesaplar/reddet"): {YONETICI},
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


class OnayBekliyor(Exception):
    """Sifre dogru ama yonetici henuz onaylamadi."""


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

    def kalan(self, anahtar) -> int:
        with self._kilit:
            kayit = self._d.get(anahtar)
            return self.sinir - kayit[0] if kayit else self.sinir

    def sifirla(self, anahtar):
        with self._kilit:
            self._d.pop(anahtar, None)


class Hesaplar:
    EN_COK_BEKLEYEN = 100
    SURE = {YONETICI: 12 * 3600, GOREVLI: 12 * 3600, SAKIN: 30 * 86400}

    def __init__(self, yol: str):
        self.yol = yol
        self._kisi_sayaci = DenemeSayaci(5)  # ayni adresten ayni hesaba
        self._ip_sayaci = DenemeSayaci(20)   # ayni adresten tum hesaplara
        self._kayit_sayaci = DenemeSayaci(10, bekleme=600)

    def yonetici_var_mi(self) -> bool:
        with database.baglan(self.yol) as b:
            return b.execute("SELECT 1 FROM kisiler WHERE rol = 'yonetici'").fetchone() is not None

    def ekle(self, kullanici, sifre, rol: str, ad="", yalniz_ilk: bool = False) -> int:
        kullanici = _kullanici_denetle(kullanici)
        _sifre_denetle(sifre)
        if rol not in GIRISLI:
            raise ValueError("Rol seçin")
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
            s = b.execute("SELECT * FROM kisiler WHERE kullanici = ?", (k,)).fetchone()
        sifre = sifre if isinstance(sifre, str) and len(sifre) <= 128 else ""
        if not sifre_dogru_mu(sifre, s["sifre"] if s else _BOS_OZET) or not s:
            return None
        if not s["onay"]:  # yalnizca sifreyi bilen gorur
            raise OnayBekliyor("Hesabınız yönetici onayı bekliyor. Onaylanınca girebilirsiniz.")
        if not s["aktif"]:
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

    def kalan_hak(self, kullanici, ip: str) -> int:
        """Beklemeden once kalan deneme. Hesap var olsa da olmasa da ayni sayar (ad tahminine yaramaz)."""
        k = kullanici.strip().lower()[:64] if isinstance(kullanici, str) else ""
        return min(self._kisi_sayaci.kalan((ip, k)), self._ip_sayaci.kalan(ip))

    def listele(self) -> list[dict]:
        with database.baglan(self.yol) as b:
            return [dict(s) for s in b.execute("SELECT id, kullanici, ad, rol, aktif, onay, daire_notu, eklenme FROM kisiler ORDER BY id")]

    def kayit_ol(self, kullanici, sifre, ad, daire, ip: str):
        """Onay bekleyen sakin hesabi acar; rolu yonetici onaylarken belirler."""
        kullanici = _kullanici_denetle(kullanici)
        _sifre_denetle(sifre)
        ad = ad.strip()[:80] if isinstance(ad, str) else ""
        daire = daire.strip()[:40] if isinstance(daire, str) else ""
        if not ad or not daire:
            raise ValueError("Ad ve daire yazın (yönetici sizi bunlarla tanır)")
        self._kayit_sayaci.say(ip)
        ozet = sifre_ozeti(sifre)
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("SELECT 1 FROM kisiler WHERE rol = 'yonetici' AND onay = 1").fetchone():
                raise ValueError("Sistemde henüz yönetici yok; kayıt alınamıyor")
            if b.execute("SELECT 1 FROM kisiler WHERE kullanici = ?", (kullanici,)).fetchone():
                raise ValueError("Bu kullanıcı adı alınmış, başka bir ad seçin")
            if b.execute("SELECT COUNT(*) FROM kisiler WHERE onay = 0").fetchone()[0] >= self.EN_COK_BEKLEYEN:
                raise ValueError("Çok fazla bekleyen kayıt var; yöneticinize haber verin")
            b.execute("INSERT INTO kisiler (kullanici, ad, rol, sifre, aktif, onay, daire_notu, eklenme) VALUES (?,?,?,?,0,0,?,?)",
                      (kullanici, ad, SAKIN, ozet, daire, database.simdi()))

    def onayla(self, kullanici, rol):
        if rol not in GIRISLI:
            raise ValueError("Rol seçin")
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("UPDATE kisiler SET onay = 1, aktif = 1, rol = ? WHERE kullanici = ? AND onay = 0",
                             (rol, str(kullanici))).rowcount:
                raise ValueError("Bekleyen böyle bir kayıt yok")

    def reddet(self, kullanici):
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("DELETE FROM kisiler WHERE kullanici = ? AND onay = 0", (str(kullanici),)).rowcount:
                raise ValueError("Bekleyen böyle bir kayıt yok")

    def eski_bekleyenleri_temizle(self, gun: int = 30) -> int:
        sinir = (datetime.now() - timedelta(days=gun)).strftime("%Y-%m-%d %H:%M:%S")
        with database.baglan(self.yol, yaz=True) as b:
            return b.execute("DELETE FROM kisiler WHERE onay = 0 AND eklenme < ?", (sinir,)).rowcount

    def durum_degistir(self, yapan_id: int, kullanici, aktif: bool):
        """Hesabi kapatir/acar; kapatilanin butun oturumlari duser. Kisi kendini kapatamaz, boylece hep bir yonetici kalir."""
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("SELECT 1 FROM kisiler WHERE id = ? AND aktif = 1", (yapan_id,)).fetchone():
                raise ValueError("Hesabınız kapatılmış")  # iki yonetici ayni anda birbirini kapatamasin
            s = b.execute("SELECT id FROM kisiler WHERE kullanici = ? AND onay = 1", (str(kullanici),)).fetchone()
            if not s:
                raise ValueError("Böyle bir kullanıcı yok")
            if s["id"] == yapan_id:
                raise ValueError("Kendi hesabınızı kapatamazsınız")
            b.execute("UPDATE kisiler SET aktif = ? WHERE id = ?", (1 if aktif else 0, s["id"]))
            if not aktif:
                b.execute("DELETE FROM oturumlar WHERE kisi_id = ?", (s["id"],))

    @staticmethod
    def _ozet(anahtar: str) -> str:
        return hashlib.sha256(anahtar.encode("utf-8", "replace")).hexdigest()

    def oturum(self, anahtar: str | None):
        if not anahtar:
            return None
        with database.baglan(self.yol) as b:
            s = b.execute("SELECT k.id, k.kullanici, k.ad, k.rol, k.daire_id FROM oturumlar o JOIN kisiler k ON k.id = o.kisi_id "
                          "WHERE o.ozet = ? AND o.bitis > ? AND k.aktif = 1 AND k.onay = 1", (self._ozet(anahtar), time.time())).fetchone()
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


def sifirlama_ekrani(hesaplar: Hesaplar, kullanici: str = "", sor=input, gizli_sor=getpass.getpass) -> str:
    """Kullaniciyi listeden secip yeni sifre verir; secilen kullanici adini dondurur. Hatali secimde ValueError."""
    from audit import IslemKaydi
    kisiler = hesaplar.listele()
    if not kisiler:
        raise ValueError("Henüz hesap yok. Paneli açın; ilk hesap orada oluşturulur.")
    if not kullanici:
        print("Kayıtlı kullanıcılar:")
        for n, k in enumerate(kisiler, 1):
            print(f"  {n}) {k['kullanici']}  ({k['ad'] or '-'}, {k['rol']}{'' if k['aktif'] else ', kapalı' if k['onay'] else ', onay bekliyor'})")
        secim = sor("Numara yazıp Enter'a basın: ").strip()
        if not secim.isdecimal() or not 1 <= int(secim) <= len(kisiler):
            raise ValueError("Listede böyle bir numara yok; hiçbir şey değişmedi.")
        kullanici = kisiler[int(secim) - 1]["kullanici"]
    sifre = gizli_sor(f"{kullanici} için yeni şifre (en az 8 karakter, yazarken görünmez): ")
    _sifre_denetle(sifre)
    if sifre != gizli_sor("Yeni şifre tekrar: "):
        raise ValueError("Şifreler aynı değil; hiçbir şey değişmedi.")
    kayit = IslemKaydi(hesaplar.yol)
    no = kayit.basla(kullanici, YEREL, "127.0.0.1", "sifre_sifirla")  # kayit yazilamazsa sifre de degismez
    hesaplar.sifre_sifirla(kullanici, sifre)
    kayit.bitir(no, "tamam")
    return kullanici


if __name__ == "__main__":
    vt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "anpr.db")
    try:
        ad = sifirlama_ekrani(Hesaplar(vt), sys.argv[1] if len(sys.argv) > 1 else "")
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Vazgeçildi; hiçbir şey değişmedi.")
    except (ValueError, sqlite3.Error) as e:
        raise SystemExit(f"HATA: {e}")
    print(f"Şifre değişti. Panele '{ad}' adıyla girin (çok deneme yaptıysanız 1 dakika bekleyin).")
