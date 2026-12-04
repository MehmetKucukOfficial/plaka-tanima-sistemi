"""E-posta bildirimleri: once veritabanindaki kuyruga yazilir, ayri bir is parcacigi gonderir.

Internet yoksa kuyrukta bekler; panel, plaka okuma ve bariyer bundan etkilenmez.
Kurulum (gonderen Gmail adresi + uygulama sifresi, yalnizca bu bilgisayarda): scripts/setup_email.ps1
"""
from __future__ import annotations

import getpass
import os
import re
import smtplib
import sqlite3
import ssl
import time
from email.message import EmailMessage

from app.adapters import credentials
from app.adapters import database
from app.paths import KLASOR

KIMLIK = os.path.join(KLASOR, "data", "eposta_kimlik.bin")
SUNUCU, PORT = "smtp.gmail.com", 587
OMUR = 3 * 86400  # bu kadar surede gonderilemeyen bildirim silinir


def adres_denetle(adres, bos_olur: bool = True) -> str:
    a = adres.strip().lower() if isinstance(adres, str) else ""
    if not a and bos_olur:
        return ""
    if len(a) > 120 or not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)+", a):
        raise ValueError("E-posta adresi geçersiz (örnek: ad@gmail.com)")
    return a


def kuyruga(b, kime: str, konu: str, metin: str, omur: float = OMUR):
    """b: acik baglanti; bildirim, asil islemle birlikte ya yazilir ya hic yazilmaz."""
    if kime:
        b.execute("INSERT INTO postalar (kime, konu, metin, son, sonraki) VALUES (?,?,?,?,0)",
                  (kime, "Plaka Tanıma: " + konu, metin + "\n\nBu e-posta otomatik gönderildi.", time.time() + omur))


def gonder(kimlik, kime: str, konu: str, metin: str):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = kimlik[0], kime, konu
    m.set_content(metin)
    with smtplib.SMTP(SUNUCU, PORT, timeout=20) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(*kimlik)
        s.send_message(m)


class Postaci:
    def __init__(self, yol: str, kimlik_dosyasi: str = KIMLIK, gonderici=gonder):
        self.yol, self.kimlik_dosyasi, self.gonderici = yol, kimlik_dosyasi, gonderici
        self.son_hata = ""

    def kurulu_mu(self) -> bool:
        return credentials.var_mi(self.kimlik_dosyasi)

    def bilgi(self) -> dict:
        with database.baglan(self.yol) as b:
            bekleyen = b.execute("SELECT COUNT(*) FROM postalar WHERE son > ?", (time.time(),)).fetchone()[0]
        return {"kurulu": self.kurulu_mu(), "bekleyen": bekleyen, "hata": self.son_hata}

    def gonder_bekleyenleri(self) -> int:
        an = time.time()
        with database.baglan(self.yol, yaz=True) as b:
            b.execute("DELETE FROM postalar WHERE son <= ?", (an,))
            liste = [dict(s) for s in b.execute("SELECT * FROM postalar WHERE sonraki <= ? ORDER BY id LIMIT 20", (an,))]
        if not liste:
            return 0
        kimlik = credentials.yukle(self.kimlik_dosyasi)
        if not kimlik:
            self.son_hata = "E-posta hesabı okunamadı" if self.kurulu_mu() else ""
            return 0
        giden = 0
        for p in liste:
            if p["son"] <= time.time():
                continue
            try:
                self.gonderici(kimlik, p["kime"], p["konu"], p["metin"])
            except (smtplib.SMTPException, OSError, ValueError) as e:
                self.son_hata = hata_yazisi(e)
                with database.baglan(self.yol, yaz=True) as b:
                    if isinstance(e, smtplib.SMTPRecipientsRefused) and all(k >= 500 for k, _ in e.recipients.values()):
                        b.execute("DELETE FROM postalar WHERE id = ?", (p["id"],))  # adres yok: yeniden denemek bosuna
                        continue
                    bekle = min(900, 15 * 2 ** min(p["deneme"], 6))
                    # gonderen hesabi/baglanti ile ilgili: kuyrugun tamami bekler
                    b.execute("UPDATE postalar SET deneme = deneme + 1, sonraki = ?", (time.time() + bekle,))
                break
            with database.baglan(self.yol, yaz=True) as b:  # kod tasiyan metin gonderilince durmasin
                b.execute("DELETE FROM postalar WHERE id = ?", (p["id"],))
            self.son_hata = ""
            giden += 1
        return giden

    def dongu(self, bekle: float = 5.0):
        while True:
            try:
                self.gonder_bekleyenleri()
            except Exception as e:  # tek bir hata sonraki bildirimleri durdurmasin
                print(f"UYARI: e-posta kuyrugu: {type(e).__name__}")
            time.sleep(bekle)


def hata_yazisi(e: Exception) -> str:
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "Gmail şifreyi kabul etmedi (uygulama şifresini yeniden girin)"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "Alıcı adresi kabul edilmedi"
    if isinstance(e, smtplib.SMTPException):
        return f"E-posta sunucusu hatası ({type(e).__name__})"
    return "İnternete ya da e-posta sunucusuna ulaşılamadı"


def kurulum_ekrani(dosya: str = KIMLIK, sor=input, gizli_sor=getpass.getpass, gonderici=gonder) -> str:
    adres = adres_denetle(sor("Gönderen Gmail adresi: "), bos_olur=False)
    sifre = gizli_sor("Google uygulama şifresi (16 harf, yazarken görünmez): ").replace(" ", "")
    if not sifre:
        raise ValueError("Şifre boş; hiçbir şey kaydedilmedi.")
    print("Deneme e-postası gönderiliyor...")
    try:
        gonderici((adres, sifre), adres, "Plaka Tanıma: deneme", "E-posta bildirimleri çalışıyor.")
    except (smtplib.SMTPException, OSError, ValueError) as e:
        raise ValueError(hata_yazisi(e) + ". Hiçbir şey kaydedilmedi.")
    os.makedirs(os.path.dirname(dosya), exist_ok=True)
    credentials.kaydet(adres, sifre, dosya)
    return adres


if __name__ == "__main__":
    try:
        a = kurulum_ekrani()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Vazgeçildi; hiçbir şey değişmedi.")
    except (ValueError, OSError, sqlite3.Error) as e:
        raise SystemExit(f"HATA: {e}")
    print(f"Tamam. {a} kutusuna deneme e-postası gitti; bildirimler açıldı.")
