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

from app.adapters import database
from app.adapters import mailer
from app.paths import KLASOR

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
    ("POST", "/api/sifre_unuttum"): {HERKES},  # cevap hesap olsa da olmasa da ayni
    ("POST", "/api/sifre_yenile"): {HERKES},
    ("POST", "/api/sifre_kurtar"): {HERKES},  # kurtarma koduyla yeni sifre
    ("GET", "/ui/"): {HERKES},  # arayuz kiti (Bootstrap); giris sayfasi da kullanir, kisisel veri yok
    ("GET", "/hesabim.js"): GIRISLI,
    ("GET", "/canli.js"): {YONETICI, GOREVLI},
    ("POST", "/api/kurtarma"): GIRISLI,
    ("POST", "/api/ilk_kurulum"): {HERKES},  # yalnizca bu bilgisayardan ve hic yonetici yokken
    ("GET", "/api/ben"): GIRISLI,
    ("POST", "/api/cikis"): GIRISLI,
    ("POST", "/api/sifre"): GIRISLI,
    ("GET", "/api/durum"): {YONETICI, GOREVLI},
    ("GET", "/api/istatistik"): {YONETICI, GOREVLI},
    ("GET", "/api/gecisler"): GIRISLI,  # gorevli: son 24 saat, sakin: kendi araclari
    ("GET", "/kayit/"): GIRISLI,  # gorevli: son 24 saat, sakin: kendi araclari
    ("GET", "/onizleme.jpg"): {YONETICI, GOREVLI},
    ("GET", "/canli.mjpg"): {YONETICI, GOREVLI},
    ("GET", "/kare.jpg"): {YONETICI, GOREVLI},
    ("POST", "/api/bariyer/ac"): GIRISLI,  # sakin: sinirli (requests_store.SakinKapisi)
    ("GET", "/api/sakin"): {SAKIN},
    ("POST", "/api/sakin/istek"): {SAKIN},
    ("POST", "/api/sakin/iptal"): {SAKIN},
    ("GET", "/api/misafirler"): {YONETICI, GOREVLI},
    ("GET", "/api/istekler"): {YONETICI},
    ("POST", "/api/istekler/onayla"): {YONETICI},
    ("POST", "/api/istekler/reddet"): {YONETICI},
    ("GET", "/api/izinli"): {YONETICI, GOREVLI},  # gorevli plaka ekler/duzenler/pasife alir, silemez
    ("POST", "/api/izinli"): {YONETICI, GOREVLI},
    ("POST", "/api/arac/durum"): {YONETICI, GOREVLI},  # araci pasife al / ac (kayit silinmez)
    ("POST", "/api/izinli/sil"): {YONETICI},
    ("GET", "/api/okuma"): {YONETICI, YEREL},
    ("POST", "/api/okuma/durdur"): {YONETICI, YEREL},
    ("POST", "/api/okuma/baslat"): {YONETICI},
    ("POST", "/api/okuma/kimlik_sil"): {YONETICI},
    ("GET", "/api/depolama"): {YONETICI},
    ("POST", "/api/bakim"): {YONETICI},
    ("GET", "/api/site/daireler"): {YONETICI, GOREVLI},  # blok, kat, arac sayisi
    ("GET", "/api/site/kisiler"): {YONETICI, GOREVLI},  # malik/kiraci telefonu (kargo, ziyaretci icin)
    ("POST", "/api/site/daire"): {YONETICI},
    ("POST", "/api/site/kisi"): {YONETICI},
    ("POST", "/api/site/kisi/cikar"): {YONETICI},
    ("POST", "/api/elle_gecis"): {YONETICI, GOREVLI},  # okunamayan plaka, aciklama zorunlu
    ("POST", "/api/dogrula"): {YONETICI, GOREVLI},  # emin olunamayan okuma: gorevli 'ac' ya da 'acma' der
    ("POST", "/api/simulasyon/arac"): {YONETICI},  # yalnizca simulasyon kipinde (demo); gercek sistemde 400
    ("GET", "/api/ziyaretciler"): {YONETICI, GOREVLI},  # gorevli: en fazla son 7 gun
    ("POST", "/api/ziyaretci"): {YONETICI, GOREVLI},
    ("POST", "/api/ziyaretci/cikis"): {YONETICI, GOREVLI},
    ("GET", "/api/kargolar"): {YONETICI, GOREVLI},
    ("POST", "/api/kargo"): {YONETICI, GOREVLI},
    ("POST", "/api/kargo/teslim"): {YONETICI, GOREVLI},
    ("GET", "/api/sakin/kargolar"): {SAKIN},  # yalnizca kendi dairesinin bekleyenleri
    ("GET", "/api/rapor"): {YONETICI},
    ("GET", "/api/ayarlar"): {YONETICI},  # kapi turu, kepenk korumasi, fotosel girisi, arac hakki
    ("POST", "/api/ayarlar"): {YONETICI},
    ("GET", "/api/cihaz_bul"): {YONETICI},   # agdaki kamera/role kartlarini listeler (yalnizca okur)
    ("POST", "/api/cihaz_sec"): {YONETICI},  # bulunanlardan birini kamera/role adresi yapar
    ("GET", "/arsiv/"): {YONETICI},
    ("GET", "/api/islemler"): {YONETICI},
    ("GET", "/api/hesaplar"): {YONETICI},
    ("POST", "/api/hesaplar"): {YONETICI},
    ("POST", "/api/hesaplar/sifre"): {YONETICI},
    ("POST", "/api/hesaplar/daire"): {YONETICI},
    ("POST", "/api/daireler"): {YONETICI},
    ("POST", "/api/daireler/sil"): {YONETICI},
    ("POST", "/api/hesaplar/eposta"): {YONETICI},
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

    KOD_SURE = 15 * 60
    UYARI_ARASI = 3600  # bir kisiye en cok bu araliklarla "yanlis sifre" uyarisi gider

    def __init__(self, yol: str, posta_acik=lambda: False):
        self.yol = yol
        self.posta_acik = posta_acik
        self._kod_ip_sayaci = DenemeSayaci(10, bekleme=600)
        self._kod_kisi_sayaci = DenemeSayaci(5, bekleme=3600)
        self._yenile_sayaci = DenemeSayaci(10, bekleme=600)
        self._kisi_sayaci = DenemeSayaci(5)  # ayni adresten ayni hesaba
        self._ip_sayaci = DenemeSayaci(20)   # ayni adresten tum hesaplara
        self._kayit_sayaci = DenemeSayaci(10, bekleme=600)

    def yonetici_var_mi(self) -> bool:
        with database.baglan(self.yol) as b:
            return b.execute("SELECT 1 FROM kisiler WHERE rol = 'yonetici'").fetchone() is not None

    def ekle(self, kullanici, sifre, rol: str, ad="", yalniz_ilk: bool = False, eposta="") -> int:
        eposta = mailer.adres_denetle(eposta)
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
            return b.execute("INSERT INTO kisiler (kullanici, ad, rol, sifre, eklenme, eposta) VALUES (?,?,?,?,?,?)",
                             (kullanici, str(ad).strip()[:80], rol, ozet, database.simdi(), eposta)).lastrowid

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
            return [dict(s) for s in b.execute(
                "SELECT k.id, k.kullanici, k.ad, k.rol, k.aktif, k.onay, k.daire_notu, k.eposta, k.eklenme, COALESCE(d.ad, '') AS daire, "
                "k.kurtarma <> '' AS kurtarma FROM kisiler k LEFT JOIN daireler d ON d.id = k.daire_id ORDER BY k.id")]

    def kayit_ol(self, kullanici, sifre, ad, daire, ip: str, eposta=""):
        """Onay bekleyen sakin hesabi acar; rolu yonetici onaylarken belirler."""
        kullanici = _kullanici_denetle(kullanici)
        _sifre_denetle(sifre)
        eposta = mailer.adres_denetle(eposta)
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
            b.execute("INSERT INTO kisiler (kullanici, ad, rol, sifre, aktif, onay, daire_notu, eklenme, eposta) VALUES (?,?,?,?,0,0,?,?,?)",
                      (kullanici, ad, SAKIN, ozet, daire, database.simdi(), eposta))
            if self.posta_acik():  # kisinin yazdigi metin e-postaya konmaz (zararli baglanti yazilabilir)
                for y in b.execute("SELECT eposta FROM kisiler WHERE rol = 'yonetici' AND aktif = 1 AND onay = 1").fetchall():
                    mailer.kuyruga(b, y[0], "Yeni kayıt", "Onay bekleyen yeni bir kayıt var. Panelde 'Onay bekleyenler' bölümüne bakın.")

    def onayla(self, kullanici, rol):
        if rol not in GIRISLI:
            raise ValueError("Rol seçin")
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("UPDATE kisiler SET onay = 1, aktif = 1, rol = ? WHERE kullanici = ? AND onay = 0",
                             (rol, str(kullanici))).rowcount:
                raise ValueError("Bekleyen böyle bir kayıt yok")
            self._bildir(b, kullanici, "Kaydınız onaylandı", "Kaydınız onaylandı. Artık kullanıcı adınız ve şifrenizle girebilirsiniz.")

    def _bildir(self, b, kullanici, konu: str, metin: str):
        s = b.execute("SELECT eposta FROM kisiler WHERE kullanici = ?", (str(kullanici),)).fetchone()
        if s and self.posta_acik():
            mailer.kuyruga(b, s[0], konu, metin)

    def yoneticilere_bildir(self, konu: str, metin: str) -> int:
        """Aktif yoneticilerin hepsine e-posta kuyruga yazar; e-posta kurulu degilse hic yazmaz."""
        if not self.posta_acik():
            return 0
        with database.baglan(self.yol, yaz=True) as b:
            adresler = [y[0] for y in b.execute(
                "SELECT eposta FROM kisiler WHERE rol = 'yonetici' AND aktif = 1 AND onay = 1 AND eposta <> ''")]
            for a in adresler:
                mailer.kuyruga(b, a, konu, metin)
        return len(adresler)

    def eposta_degistir(self, kullanici, eposta):
        eposta = mailer.adres_denetle(eposta)
        with database.baglan(self.yol, yaz=True) as b:
            s = b.execute("SELECT id FROM kisiler WHERE kullanici = ?", (str(kullanici),)).fetchone()
            if not s:
                raise ValueError("Böyle bir kullanıcı yok")
            b.execute("UPDATE kisiler SET eposta = ? WHERE id = ?", (eposta, s[0]))
            b.execute("DELETE FROM sifre_kodlari WHERE kisi_id = ?", (s[0],))  # eski adrese giden kod gecersiz

    def kilit_uyarisi(self, kullanici, ip: str):
        """Ust uste yanlis sifre: hesabin sahibine ve yoneticilere, kisi basina saatte en cok bir e-posta."""
        k = kullanici.strip().lower()[:64] if isinstance(kullanici, str) else ""
        if not self.posta_acik():
            return
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("SELECT 1 FROM kisiler WHERE kullanici = ? AND onay = 1 AND aktif = 1", (k,)).fetchone():
                return
            an = time.time()
            for s in b.execute("SELECT id, eposta FROM kisiler WHERE (kullanici = ? OR rol = 'yonetici') AND onay = 1 AND aktif = 1 "
                               "AND eposta <> '' AND son_uyari < ?", (k, an - self.UYARI_ARASI)).fetchall():
                b.execute("UPDATE kisiler SET son_uyari = ? WHERE id = ?", (an, s["id"]))
                mailer.kuyruga(b, s["eposta"], "Yanlış şifre denemesi",
                               f"'{k}' hesabına üst üste yanlış şifreyle girilmeye çalışıldı ({database.simdi()}, cihaz {ip}).\n"
                               "Siz denediyseniz bir şey yapmanız gerekmez. Değilse yöneticinize haber verin.")

    # --- e-postayla sifre yenileme (yonetici haric: onun yolu bu bilgisayardaki sifirlama kisayolu) ---
    _YENILENIR = "aktif = 1 AND onay = 1 AND rol <> 'yonetici' AND eposta <> ''"

    def kod_gonder(self, kullanici, ip: str):
        """Hesap olsa da olmasa da ayni sekilde doner."""
        k = kullanici.strip().lower()[:64] if isinstance(kullanici, str) else ""
        if not self.posta_acik():
            raise ValueError("E-posta kurulu değil; yöneticinize başvurun")
        self._kod_ip_sayaci.say(ip)
        self._kod_kisi_sayaci.say(k)
        kod = f"{secrets.randbelow(10 ** 8):08d}"
        with database.baglan(self.yol, yaz=True) as b:
            s = b.execute(f"SELECT id, eposta FROM kisiler WHERE kullanici = ? AND {self._YENILENIR}", (k,)).fetchone()
            if s:
                b.execute("INSERT OR REPLACE INTO sifre_kodlari VALUES (?,?,?,0)",
                          (s["id"], self._ozet(f"{s['id']}:{kod}"), time.time() + self.KOD_SURE))
                mailer.kuyruga(b, s["eposta"], "Şifre yenileme kodu",
                               f"Kodunuz: {kod}\nKod 15 dakika geçerlidir ve bir kez kullanılır. Kimseyle paylaşmayın.\n"
                               "Siz istemediyseniz bu e-postayı yok sayın; şifreniz değişmedi.", self.KOD_SURE)

    def kodla_yenile(self, kullanici, kod, yeni, ip: str):
        _sifre_denetle(yeni)
        k = kullanici.strip().lower()[:64] if isinstance(kullanici, str) else ""
        kod = re.sub(r"\s", "", kod) if isinstance(kod, str) else ""
        self._yenile_sayaci.say(ip)
        ozet = sifre_ozeti(yeni)  # uzun suren is her durumda yapilir: sure hesabin varligini belli etmesin
        tamam = False
        with database.baglan(self.yol, yaz=True) as b:  # icinde hata firlatilmaz: deneme sayisi geri alinmasin
            s = b.execute(f"SELECT id, o.ozet, o.deneme FROM kisiler JOIN sifre_kodlari o ON o.kisi_id = id WHERE kullanici = ? "
                          f"AND o.bitis > ? AND {self._YENILENIR}", (k, time.time())).fetchone()
            if s and s["deneme"] < 5:
                tamam = hmac.compare_digest(s["ozet"], self._ozet(f"{s['id']}:{kod}"))
                b.execute("UPDATE sifre_kodlari SET deneme = deneme + 1 WHERE kisi_id = ?", (s["id"],))
            if tamam:
                self._sifre_kaydet(b, s["id"], ozet)
                self._bildir(b, k, "Şifreniz değişti", "Şifreniz e-posta koduyla değiştirildi. Siz yapmadıysanız yöneticinize haber verin.")
        if not tamam:
            raise ValueError("Kod yanlış ya da süresi dolmuş. 5 yanlış denemeden sonra yeni kod isteyin.")

    # --- kurtarma kodu: e-posta kurulu olmasa da, yonetici icin de calisir ---
    _KOD_HARF = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # karisan harfler yok (I, L, O, 0, 1)

    def kurtarma_uret(self, kisi: dict, sifre, ip: str) -> str:
        """Sifreyi yeniden ister (acik birakilan ekrandan kod alinmasin). Kod yalnizca burada gorunur."""
        self._kisi_sayaci.say((ip, kisi["kullanici"]))
        with database.baglan(self.yol) as b:
            kayit = b.execute("SELECT sifre FROM kisiler WHERE id = ?", (kisi["id"],)).fetchone()[0]
        if not isinstance(sifre, str) or len(sifre) > 128 or not sifre_dogru_mu(sifre, kayit):
            raise ValueError("Şu anki şifre yanlış")
        self._kisi_sayaci.sifirla((ip, kisi["kullanici"]))
        kod = "".join(secrets.choice(self._KOD_HARF) for _ in range(20))
        with database.baglan(self.yol, yaz=True) as b:
            # sifre bu arada degistiyse kod yazilmaz
            if not b.execute("UPDATE kisiler SET kurtarma = ? WHERE id = ? AND sifre = ? AND aktif = 1",
                             (self._ozet(f"kurtarma:{kisi['id']}:{kod}"), kisi["id"], kayit)).rowcount:
                raise ValueError("Şifre değişmiş; yeniden deneyin")
        return "-".join(kod[i:i + 4] for i in range(0, 20, 4))

    def kurtar(self, kullanici, kod, yeni, ip: str):
        """Kurtarma koduyla yeni sifre. Kod bir kez kullanilir, butun oturumlar kapanir."""
        _sifre_denetle(yeni)
        k = kullanici.strip().lower()[:64] if isinstance(kullanici, str) else ""
        kod = re.sub(r"[^A-Z0-9]", "", kod.upper()) if isinstance(kod, str) and len(kod) <= 100 else ""
        self._yenile_sayaci.say(ip)
        ozet = sifre_ozeti(yeni)  # her durumda: sure hesabin varligini belli etmesin
        tamam = False
        with database.baglan(self.yol, yaz=True) as b:
            s = b.execute("SELECT id, kurtarma FROM kisiler WHERE kullanici = ? AND aktif = 1 AND onay = 1 AND kurtarma <> ''", (k,)).fetchone()
            if s and hmac.compare_digest(s["kurtarma"], self._ozet(f"kurtarma:{s['id']}:{kod}")):
                tamam = True
                self._sifre_kaydet(b, s["id"], ozet)
                self._bildir(b, k, "Şifreniz değişti", "Şifreniz kurtarma koduyla değiştirildi. Siz yapmadıysanız yöneticinize haber verin.")
        if not tamam:
            raise ValueError("Kullanıcı adı ya da kurtarma kodu yanlış")

    def reddet(self, kullanici):
        with database.baglan(self.yol, yaz=True) as b:
            if not b.execute("SELECT 1 FROM kisiler WHERE kullanici = ? AND onay = 0", (str(kullanici),)).fetchone():
                raise ValueError("Bekleyen böyle bir kayıt yok")
            self._bildir(b, kullanici, "Kaydınız reddedildi", "Kaydınız reddedildi ve bilgileriniz silindi. Yanlışlık varsa yöneticinize başvurun.")
            b.execute("DELETE FROM kisiler WHERE kullanici = ? AND onay = 0", (str(kullanici),))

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
            s = b.execute("SELECT k.id, k.kullanici, k.ad, k.rol, k.daire_id, k.daire_zamani, k.kurtarma <> '' AS kurtarma FROM oturumlar o JOIN kisiler k ON k.id = o.kisi_id "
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
            self._sifre_kaydet(b, kisi_id, ozet, koru)

    @staticmethod
    def _sifre_kaydet(b, kisi_id: int, ozet: str, koru: str = ""):
        # kurtarma kodu da duser: sifreyi degistiren, baskasinin urettigi koddan da kurtulsun
        b.execute("UPDATE kisiler SET sifre = ?, kurtarma = '' WHERE id = ?", (ozet, kisi_id))
        b.execute("DELETE FROM oturumlar WHERE kisi_id = ? AND ozet <> ?", (kisi_id, koru))
        b.execute("DELETE FROM sifre_kodlari WHERE kisi_id = ?", (kisi_id,))

    def sifre_sifirla(self, kullanici: str, yeni: str):
        _sifre_denetle(yeni)
        with database.baglan(self.yol) as b:
            s = b.execute("SELECT id FROM kisiler WHERE kullanici = ?", (kullanici.strip().lower(),)).fetchone()
        if not s:
            raise ValueError("Böyle bir kullanıcı yok")
        self._sifre_yaz(s[0], yeni)


def sifirlama_ekrani(hesaplar: Hesaplar, kullanici: str = "", sor=input, gizli_sor=getpass.getpass) -> str:
    """Kullaniciyi listeden secip yeni sifre verir; secilen kullanici adini dondurur. Hatali secimde ValueError."""
    from app.adapters.audit import IslemKaydi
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
    vt = os.path.join(KLASOR, "data", "anpr.db")
    try:
        ad = sifirlama_ekrani(Hesaplar(vt), sys.argv[1] if len(sys.argv) > 1 else "")
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Vazgeçildi; hiçbir şey değişmedi.")
    except (ValueError, sqlite3.Error) as e:
        raise SystemExit(f"HATA: {e}")
    print(f"Şifre değişti. Panele '{ad}' adıyla girin (çok deneme yaptıysanız 1 dakika bekleyin).")
