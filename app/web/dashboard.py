"""Plaka tanima yonetim paneli (tarayicidan): izinli plakalar, son gecisler, bariyer, durum.

Calistir:  .venv\\Scripts\\python.exe dashboard.py
Ac:        http://localhost:8080

Guvenlik:
  - Giris yapmayan yalnizca giris sayfasini gorur. Hangi adresin hangi role acik oldugu auth.YETKILER'dedir.
  - Bu bilgisayardan http://localhost:8080; --ag ile agdaki cihazlara yalnizca HTTPS (8443) acilir.
  - Ilk yonetici hesabi yalnizca bu bilgisayardan olusturulur. Her degisiklik islem kaydina yazilir.
  - Degisiklik yapan istekler (POST) sadece panelin kendi sayfasindan kabul edilir (Origin kontrolu).
  - Resim istekleri sadece kayitlar/ klasorundeki .jpg dosyalariyla sinirlidir.
Ek kutuphane gerektirmez (Python'un kendi web sunucusu).
"""
from __future__ import annotations

import argparse
import shutil
import csv
import hmac
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from app.edge.live_stream import TekSunucu
from app.web import auth
from app.adapters import camera_config
from app.adapters import door_sync
from app.adapters import mailer
from app.adapters import requests_store
from app.adapters import residents
from app.adapters import retention
from app.adapters import tls
from app.adapters import credentials
from app.adapters.audit import IslemKaydi
from app.adapters.file_lock import kilitli
from app.adapters.allowlist import IzinliListe
from app.edge.service_manager import OkumaYoneticisi
from app.domain.plate_rules import bicimle, temizle, tr_gecerli
from app.adapters.relay import RoleKarti

from app.paths import KLASOR
KAYIT_KLASORU = os.path.join(KLASOR, "kayitlar")
CSV_DOSYASI = os.path.join(KAYIT_KLASORU, "gecisler.csv")
ONIZLEME = os.path.join(KLASOR, "onizleme", "son_kare.jpg")
SAYFA = os.path.join(KLASOR, "static", "index.html")
GIRIS_SAYFASI = os.path.join(KLASOR, "static", "login.html")
GOREVLI_SAYFASI = os.path.join(KLASOR, "static", "guard.html")
SAKIN_SAYFASI = os.path.join(KLASOR, "static", "resident.html")
CANLI_BETIGI = os.path.join(KLASOR, "static", "live.js")
HESAP_BETIGI = os.path.join(KLASOR, "static", "account.js")
YEREL_ANAHTAR = os.path.join(KLASOR, "data", "yerel_anahtar.txt")
GOREVLI_SAAT = 24  # gorevli yalnizca bu kadar geriyi gorur
IZINLI_DOSYASI = os.path.join(KLASOR, "data", "anpr.db")
IZINLI_CSV = os.path.join(KLASOR, "izinli_plakalar.csv")  # eski dosya: varsa bir kez veritabanina tasinir
BAKIM_ARALIGI_SN = 6 * 3600  # arsivleme/saklama bakimi (bkz. retention.py)
CANLI_URL ="http://127.0.0.1:8081/canli.mjpg"  # anpr_service.py'nin canli yayini
KAMERA_IP, ROLE_IP, BARIYER_KANAL, BARIYER_DARBE_MS = "192.168.1.211", "192.168.1.200", 1, 1000


# liste buluttaysa bunlar yalnizca bulut panelinde yapilir
LISTE_YOLLARI = ("/api/izinli", "/api/izinli/sil", "/api/sakin/istek", "/api/sakin/iptal", "/api/istekler/onayla", "/api/istekler/reddet")


class Panel:
    """Panelin durumu (testlerde sahte role/klasorle degistirilebilir)."""

    def __init__(self, liste=None, role=None, kayit_klasoru=KAYIT_KLASORU, onizleme=ONIZLEME,
                 canli_url=CANLI_URL, yonetici=None, kimlik_dosyasi=credentials.DOSYA):
        # 'is None' kontrolu sart: bos bir IzinliListe len()==0 oldugu icin 'or' ile yanlislikla
        # gercek dosyaya dusulur (testler gercek listeyi degistirmisti).
        self.liste = liste if liste is not None else IzinliListe(IZINLI_DOSYASI, IZINLI_CSV)
        self.role = role if role is not None else RoleKarti(ROLE_IP)
        self.kayit_klasoru = kayit_klasoru
        self.csv = os.path.join(kayit_klasoru, "gecisler.csv")
        self.onizleme = onizleme
        self.postaci = mailer.Postaci(self.liste.yol)
        self.hesaplar = auth.Hesaplar(self.liste.yol, lambda: self.postaci.kurulu_mu())
        self.daireler = residents.Daireler(self.liste.yol)
        self.istekler = requests_store.Istekler(self.liste.yol)
        self.sakin_kapisi = requests_store.SakinKapisi(self.liste.yol)
        self.sakin_acabilir = True  # bulut panelinde kapali: sakin kapiyi yalnizca binanin agindan acar
        self.islemler = IslemKaydi(self.liste.yol)
        self.yerel_anahtar = secrets.token_urlsafe(32)
        self.canli_url = canli_url
        self.yonetici = yonetici if yonetici is not None else OkumaYoneticisi()
        self.kimlik_dosyasi = kimlik_dosyasi
        self.liste_bulutta = False  # buluta baglandiysa liste yalnizca buluttan degisir
        self.son_bakim = None
        self._bakim_kilidi = threading.Lock()

    def okuma_bilgisi(self):
        b = self.yonetici.bilgi()
        b["kayitli_kimlik"] = credentials.var_mi(self.kimlik_dosyasi)
        if b["kayitli_kimlik"] and not b["kullanici"]:
            kayitli = credentials.yukle(self.kimlik_dosyasi)
            b["kullanici"] = kayitli[0] if kayitli else ""
        return b

    def okumayi_baslat(self, kullanici="", sifre="", hatirla=False, bariyer_kapali=False):
        if not sifre:  # sifre girilmediyse kayitli olani kullan
            kayitli = credentials.yukle(self.kimlik_dosyasi)
            if not kayitli:
                raise ValueError("Kullanici adi ve sifre girin (kayitli sifre yok)")
            kullanici, sifre = kayitli
        elif not kullanici:
            raise ValueError("Kullanici adi bos olamaz")
        elif hatirla:
            credentials.kaydet(kullanici, sifre, self.kimlik_dosyasi)
        self.yonetici.baslat(kullanici, sifre, bariyer_kapali)

    # --- veri ---
    def gecis_satirlari(self) -> list[dict]:
        if not os.path.exists(self.csv):
            return []
        with open(self.csv, encoding="utf-8-sig") as f:
            return list(csv.DictReader(f, delimiter=";"))

    def sakin_bilgisi(self, kisi: dict) -> dict:
        return self.istekler.sakin_ozeti(kisi) | {"acabilir": self.sakin_acabilir and bool(kisi.get("daire_id")),
                                                  "kalan": self.sakin_kapisi.kalan(kisi), "istek_acik": not self.liste_bulutta}

    def sakin_gecmisi(self, kisi: dict) -> list[dict]:
        return self.istekler.gecmis(kisi, self.gecis_satirlari())

    def gecisler(self, adet=100, ara="", saat=None):
        satirlar = self.gecis_satirlari()
        if saat:
            sinir = f"{datetime.now() - timedelta(hours=saat):%Y-%m-%d %H:%M:%S}"
            satirlar = [s for s in satirlar if f"{s.get('tarih')} {s.get('saat')}" >= sinir]
        ara = temizle(ara)
        if ara:
            satirlar = [s for s in satirlar if ara in temizle(s.get("plaka", ""))]
        izinli = {k["plaka"] for k in self.liste.hepsi()}
        sonuc = []
        for s in reversed(satirlar[-2000:]):
            s["izinli_listede"] = temizle(s.get("plaka", "")) in izinli
            sonuc.append(s)
            if len(sonuc) >= adet:
                break
        return sonuc

    def bakim_calistir(self):
        """Arsivleme + saklama suresi temizligi (ayni anda tek bakim)."""
        with self._bakim_kilidi:
            try:
                r = retention.bakim(self.kayit_klasoru)
                self.liste.eski_silinenleri_temizle(retention.SAKLAMA_GUN)
                self.hesaplar.eski_bekleyenleri_temizle()
                self.istekler.eskileri_temizle(retention.SAKLAMA_GUN)
                self.islemler.eskileri_temizle(retention.SAKLAMA_GUN)
                self.son_bakim = {k: v for k, v in r.items()}
            except Exception as e:  # bakim hatasi paneli durdurmasin
                self.son_bakim = {"zaman": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "hata": str(e)}
            return self.son_bakim

    def depolama(self):
        return dict(retention.depolama_ozeti(self.kayit_klasoru), son_bakim=self.son_bakim)

    def yerel_anahtari_yaz(self, yol=YEREL_ANAHTAR):
        """Baslat/durdur betikleri bu anahtarla konusur; yalnizca bu Windows kullanicisi okuyabilir."""
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        open(yol, "wb").close()
        tls.sadece_bu_kullanici(yol)  # icerik yazilmadan once
        with open(yol, "w", encoding="ascii") as f:
            f.write(self.yerel_anahtar)

    def bariyeri_ac(self) -> bool:
        return self.role.darbe(BARIYER_KANAL, BARIYER_DARBE_MS)

    def manuel_gecis_yaz(self, sonuc: str):
        os.makedirs(self.kayit_klasoru, exist_ok=True)
        simdi = datetime.now()
        satir = {"plaka": "-", "tarih": f"{simdi:%Y-%m-%d}", "saat": f"{simdi:%H:%M:%S}", "bariyer": sonuc,
                 "olay": "manuel (panel)"}
        with kilitli(self.csv):  # bakim/plaka okuma ayni dosyaya yazabilir
            yeni = not os.path.exists(self.csv)
            if yeni:
                baslik = ["plaka", "tarih", "saat", "ulke", "bariyer", "okuma_sayisi", "uyum_orani",
                          "ortalama_guven", "olay", "dosya"]
            else:
                with open(self.csv, encoding="utf-8-sig") as f:
                    baslik = f.readline().strip().split(";")
            with open(self.csv, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=baslik, delimiter=";", extrasaction="ignore")
                if yeni:
                    w.writeheader()
                w.writerow(satir)

    def durum(self):
        def port_acik(ip, port):
            try:
                with socket.create_connection((ip, port), timeout=0.8):
                    return True
            except OSError:
                return False

        yas = time.time() - os.path.getmtime(self.onizleme) if os.path.exists(self.onizleme) else None
        performans = None
        try:  # plaka okuma programinin canli olcumleri (her 3 sn'de yazilir)
            with open(os.path.join(os.path.dirname(self.onizleme), "durum.json"), encoding="utf-8") as f:
                p = json.load(f)
            if time.time() - p.get("zaman", 0) < 10:
                performans = p
        except (OSError, ValueError):
            pass
        return {
            "performans": performans,
            "kamera": port_acik(KAMERA_IP, 554),
            "role": self.role.baglanti_var_mi(),
            "okuma_programi": yas is not None and yas < 10,
            "onizleme_yasi_sn": None if yas is None else round(yas),
            "izinli_sayisi": len(self.liste.hepsi()),
            "saat": f"{datetime.now():%H:%M:%S}",
        }


def son_saatlerde_mi(dosya_adi: str, saat: int) -> bool:
    m = re.search(r"_(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)[^/]*\.jpg$", dosya_adi, re.IGNORECASE)
    try:
        return bool(m) and datetime.strptime(m[1], "%Y-%m-%d_%H-%M-%S") >= datetime.now() - timedelta(hours=saat)
    except ValueError:
        return False


def isleyici_sinifi(panel: Panel, https: bool = False):
    # iki adresin cerezi karismasin; __Host- on eki tarayicida Secure sartini zorunlu kilar
    cerez_adi = "__Host-oturum" if https else "oturum"

    class Isleyici(BaseHTTPRequestHandler):
        server_version = "PlakaPanel/1.0"
        protocol_version = "HTTP/1.1"  # baglanti acik kalir: her istekte yeniden HTTPS el sikismasi yapilmaz
        disable_nagle_algorithm = True  # acik baglantida baslik+govde ~40 ms beklemesin
        timeout = 30  # yarim birakilan baglanti is parcacigini sonsuza dek tutmasin
        _cerez = None
        _kod = 0

        def parse_request(self):
            self._cerez, self._kod = None, 0  # ayni baglantinin onceki isteginden kalmasin
            tamam = super().parse_request()
            if tamam and (self.headers.get("Transfer-Encoding") or (self.command == "GET" and self.headers.get("Content-Length", "0") != "0")):
                self.close_connection = True  # okunmayacak govde sonraki istek sanilmasin
            return tamam

        def send_response(self, kod, mesaj=None):
            self._kod = kod
            super().send_response(kod, mesaj)

        def end_headers(self):
            if self.close_connection:
                self.send_header("Connection", "close")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "same-origin")
            if self._cerez is not None:
                self.send_header("Set-Cookie", self._cerez)
            super().end_headers()

        def log_message(self, fmt, *args):  # konsolu her istekte doldurma
            pass

        # --- yardimcilar ---
        def _json(self, veri, kod=200):
            govde = json.dumps(veri, ensure_ascii=False).encode("utf-8")
            self.send_response(kod)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)

        def _dosya(self, yol, tur):
            try:
                with open(yol, "rb") as f:
                    veri = f.read()
            except OSError:
                return self._json({"hata": "bulunamadi"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", tur)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(veri)))
            self.end_headers()
            self.wfile.write(veri)

        def _canli_aktar(self):
            """Plaka okuma programinin canli yayinini (127.0.0.1) panelin kendi adresinden aktarir:
            boylece panel sifresi/ag kurallari canli goruntu icin de gecerli olur."""
            try:
                kaynak = urllib.request.urlopen(panel.canli_url, timeout=3)
            except OSError:
                return self._json({"hata": "canli yayin yok (plaka okuma programi calismiyor)"}, 503)
            with kaynak:
                self.send_response(200)
                self.send_header("Content-Type", kaynak.headers.get("Content-Type", "multipart/x-mixed-replace; boundary=kare"))
                self.send_header("Cache-Control", "no-store")
                self.close_connection = True  # uzunlugu belli olmayan akis
                self.end_headers()
                try:
                    son_kontrol = time.monotonic()
                    while True:
                        if time.monotonic() - son_kontrol > 5:  # cikis yapildiysa yayini kes
                            son_kontrol = time.monotonic()
                            kisi = panel.hesaplar.oturum(self._anahtar)
                            if not kisi or kisi["rol"] not in auth.izinli_roller("GET", "/canli.mjpg"):
                                break
                        parca = kaynak.read1(65536) if hasattr(kaynak, "read1") else kaynak.read(65536)
                        if not parca:
                            break
                        self.wfile.write(parca)
                except (OSError, sqlite3.Error):
                    pass  # izleyici sayfayi kapatti ya da yayin durdu

        def _kare(self, sonra):
            """Tek taze kare. Sayfa bir kareyi gosterince sonrakini ister: yavas telefonda eski kare birikmez."""
            try:
                sonra = float(sonra)
                with urllib.request.urlopen(f"{panel.canli_url.rsplit('/', 1)[0]}/anlik.jpg?sonra={sonra!r}", timeout=3) as k:
                    veri, no = k.read(), k.headers.get("X-Kare", "0")
            except (OSError, ValueError):
                return self._json({"hata": "canli goruntu yok"}, 503)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Kare", no)
            self.send_header("Content-Length", str(len(veri)))
            self.end_headers()
            self.wfile.write(veri)

        def _cerez_yaz(self, anahtar, sure):
            self._cerez = (f"{cerez_adi}={anahtar}; Path=/; HttpOnly; SameSite=Strict; Max-Age={sure}"
                           + ("; Secure" if https else ""))

        def _bu_bilgisayar(self):
            """Yalnizca yerel HTTP adresi. Host kontrolu: baska bir site adini 127.0.0.1'e yonlendirip giremesin."""
            host = urlparse("//" + self.headers.get("Host", "")).hostname
            return not https and self.client_address[0] == "127.0.0.1" and host in ("localhost", "127.0.0.1")

        def _yetkili(self, yontem, yol):
            """Kisiyi oturumdan bulur ve yetki tablosuna bakar. Red cevabini kendisi gonderir."""
            self._anahtar = None
            try:
                parca = SimpleCookie(self.headers.get("Cookie", "")).get(cerez_adi)
                self._anahtar = parca.value if parca else None
            except CookieError:
                pass
            yerel = self.headers.get("X-Yerel-Anahtar", "")
            if yerel and self._bu_bilgisayar() and hmac.compare_digest(yerel.encode(), panel.yerel_anahtar.encode()):
                self._kisi = {"id": None, "kullanici": "bu bilgisayar", "ad": "", "rol": auth.YEREL}
            else:
                self._kisi = panel.hesaplar.oturum(self._anahtar)
            roller = auth.izinli_roller(yontem, yol)
            if auth.HERKES in roller:
                return True
            if not self._kisi:
                self._json({"hata": "Giriş yapmanız gerekiyor"}, 401)
                return False
            if self._kisi["rol"] not in roller:
                self._json({"hata": "Bu işlem için yetkiniz yok"}, 403)
                return False
            return True

        def _kaydet(self, islem, ayrinti="", sonuc="basladi", kullanici=None):
            kisi = self._kisi or {}
            return panel.islemler.basla(kullanici or kisi.get("kullanici", "-"), kisi.get("rol", "-"),
                                        self.client_address[0], islem, ayrinti, sonuc)

        def _ayni_kaynak(self):
            """POST'lar sadece panelin kendi sayfasindan (baska sitelerin tarayicidan gonderdigi istekleri engeller)."""
            kaynak = self.headers.get("Origin") or self.headers.get("Referer") or ""
            host = self.headers.get("Host", "")
            return bool(host) and urlparse(kaynak).netloc == host

        def _ham_govdeyi_oku(self):
            """Govdeyi reddetmeden ONCE okur: okunmamis veriyle cevap verilirse Windows baglantiyi
            sert keser (WinError 10053) ve tarayici 'baglanti hatasi' gorur."""
            n = int(self.headers.get("Content-Length") or 0)
            self._cok_buyuk = n > 100_000
            self._ham = self.rfile.read(min(n, 100_000)) if n > 0 else b""
            if self._cok_buyuk:
                self.close_connection = True

        def _govde(self):
            if self._cok_buyuk:
                raise ValueError("istek cok buyuk")
            return json.loads(self._ham or b"{}")

        # --- GET ---
        def do_GET(self):
            try:
                self._get()
            except sqlite3.Error as e:
                print(f"UYARI: veritabani hatasi: {e}")
                self._json({"hata": "Veritabanı okunamadı"}, 503)

        def _get(self):
            u = urlparse(self.path)
            if not self._yetkili("GET", u.path):
                return
            q = parse_qs(u.query)
            rol = self._kisi["rol"] if self._kisi else None
            if u.path == "/":
                return self._dosya({auth.YONETICI: SAYFA, auth.GOREVLI: GOREVLI_SAYFASI, auth.SAKIN: SAKIN_SAYFASI}.get(rol, GIRIS_SAYFASI), "text/html; charset=utf-8")
            if u.path == "/hesabim.js":
                return self._dosya(HESAP_BETIGI, "text/javascript; charset=utf-8")
            if u.path == "/api/saglik":
                return self._json({"tamam": True})
            if u.path == "/api/giris":  # giris sayfasi hangi formu gosterecek
                kisi = {a: self._kisi[a] for a in ("kullanici", "ad", "rol")} if self._kisi else None
                return self._json({"kurulum": self._bu_bilgisayar() and not panel.hesaplar.yonetici_var_mi(), "kisi": kisi,
                                   "eposta": panel.postaci.kurulu_mu()})
            if u.path == "/api/ben":
                return self._json({a: self._kisi[a] for a in ("kullanici", "ad", "rol")} | {"kurtarma": bool(self._kisi.get("kurtarma"))})
            if u.path == "/api/hesaplar":
                return self._json({"dosya": os.path.abspath(panel.liste.yol), "kisiler": panel.hesaplar.listele(), "daireler": panel.daireler.listele(),
                                   "eposta": panel.postaci.bilgi()})
            if u.path == "/api/islemler":
                return self._json(panel.islemler.listele(max(1, min(500, int((q.get("adet") or ["100"])[0])))))
            if u.path == "/api/izinli":
                kayitlar = sorted(panel.liste.hepsi(), key=lambda k: k["plaka"])
                daireler = panel.liste.daireleri()
                for k in kayitlar:
                    k["daire"] = daireler.get(k["plaka"], "")
                    k["gorunen"] = bicimle(k["plaka"])
                    k["gecerli_mi"], k["aciklama"] = panel.liste.kontrol(k["plaka"])
                return self._json(kayitlar)
            if u.path == "/api/gecisler":
                if rol == auth.SAKIN:
                    return self._json(panel.sakin_gecmisi(self._kisi)[:100])
                adet = min(500, int((q.get("adet") or ["100"])[0]))
                return self._json(panel.gecisler(adet, (q.get("ara") or [""])[0],
                                                 GOREVLI_SAAT if rol == auth.GOREVLI else None))
            if u.path == "/api/sakin":
                return self._json(panel.sakin_bilgisi(self._kisi))
            if u.path == "/api/istekler":
                return self._json(panel.istekler.bekleyenler())
            if u.path == "/api/misafirler":
                return self._json(panel.istekler.bugunku_misafirler())
            if u.path == "/api/okuma":
                return self._json(panel.okuma_bilgisi())
            if u.path == "/api/durum":
                return self._json(panel.durum())
            if u.path == "/onizleme.jpg":
                return self._dosya(panel.onizleme, "image/jpeg")
            if u.path == "/canli.js":
                return self._dosya(CANLI_BETIGI, "text/javascript; charset=utf-8")
            if u.path == "/kare.jpg":
                return self._kare((q.get("sonra") or ["0"])[0])
            if u.path == "/canli.mjpg":
                return self._canli_aktar()
            if u.path == "/api/depolama":
                return self._json(panel.depolama())
            if u.path.startswith("/arsiv/"):
                ad = u.path[len("/arsiv/"):]
                if not retention._ARSIV_AD.match(ad):  # sadece gecisler_YYYY-AA.zip / gunluk_YYYY-AA.zip
                    return self._json({"hata": "gecersiz dosya"}, 400)
                yol = os.path.join(panel.kayit_klasoru, "arsiv", ad)
                if not os.path.isfile(yol):
                    return self._json({"hata": "bulunamadi"}, 404)
                self._kaydet("arsiv_indir", ad, "tamam")
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{ad}"')
                self.send_header("Content-Length", str(os.path.getsize(yol)))
                self.end_headers()
                with open(yol, "rb") as f:
                    shutil.copyfileobj(f, self.wfile)
                return
            if u.path.startswith("/kayit/"):
                ad = os.path.basename(u.path[len("/kayit/"):])
                if not ad.lower().endswith(".jpg") or ad != u.path[len("/kayit/"):]:
                    return self._json({"hata": "gecersiz dosya"}, 400)
                if rol == auth.GOREVLI and not son_saatlerde_mi(ad, GOREVLI_SAAT):
                    return self._json({"hata": "Bu kayıt için yetkiniz yok"}, 403)
                if rol == auth.SAKIN and ad not in {g["dosya"] for g in panel.sakin_gecmisi(self._kisi)}:
                    return self._json({"hata": "Bu kayıt için yetkiniz yok"}, 403)
                return self._dosya(os.path.join(panel.kayit_klasoru, ad), "image/jpeg")
            return self._json({"hata": "bulunamadi"}, 404)

        # --- POST ---
        def do_POST(self):
            self._ham_govdeyi_oku()
            if not self._ayni_kaynak():
                return self._json({"hata": "izin yok (istek panel sayfasindan gelmeli)"}, 403)
            no = None
            try:
                yol = urlparse(self.path).path
                if not self._yetkili("POST", yol):
                    return
                try:
                    veri = self._govde()
                    if not isinstance(veri, dict):
                        raise ValueError("gecersiz istek")
                except ValueError as e:
                    return self._json({"hata": str(e)}, 400)
                # Kayit islemden ONCE acilir: yazilamiyorsa islem de yapilmaz (bariyer dahil).
                ayrinti = " -> ".join(str(veri[a]) for a in ("eski_plaka", "plaka", "hedef", "rol", "daire", "no", "tur", "baslangic", "bitis") if veri.get(a))
                adsiz = ("/api/giris", "/api/ilk_kurulum", "/api/kayit_ol", "/api/sifre_unuttum", "/api/sifre_yenile", "/api/sifre_kurtar")
                kim = str(veri.get("kullanici") or "").strip() if yol in adsiz else None
                no = self._kaydet(yol.removeprefix("/api/"), ayrinti, kullanici=kim)
                self._post(yol, veri)
            except sqlite3.Error as e:
                print(f"UYARI: veritabani hatasi: {e}")
                self._json({"hata": "Veritabanına yazılamadı, işlem yapılmadı"}, 500)
            finally:
                if no is not None:
                    try:
                        panel.islemler.bitir(no, "tamam" if self._kod == 200 else f"hata {self._kod}")
                    except sqlite3.Error as e:
                        print(f"UYARI: islem kaydi kapatilamadi: {e}")

        def _post(self, yol, veri):
            ip = self.client_address[0]
            try:
                if yol == "/api/giris":
                    sonuc = panel.hesaplar.giris(veri.get("kullanici"), veri.get("sifre"), ip)
                    if not sonuc:
                        kalan = panel.hesaplar.kalan_hak(veri.get("kullanici"), ip)
                        if kalan <= 0:
                            panel.hesaplar.kilit_uyarisi(veri.get("kullanici"), ip)
                        ek = f"Kalan hakkınız: {kalan}" if kalan > 0 else "1 dakika beklemeniz gerekiyor"
                        return self._json({"hata": f"Kullanıcı adı ya da şifre yanlış. {ek}."}, 401)
                    self._cerez_yaz(sonuc[0], panel.hesaplar.SURE[sonuc[1]["rol"]])
                    return self._json({"tamam": True, "rol": sonuc[1]["rol"]})
                if yol == "/api/kayit_ol":
                    panel.hesaplar.kayit_ol(veri.get("kullanici"), veri.get("sifre"), veri.get("ad"), veri.get("daire"), ip,
                                            veri.get("eposta"))
                    return self._json({"tamam": True})
                if yol == "/api/sifre_unuttum":
                    panel.hesaplar.kod_gonder(veri.get("kullanici"), ip)
                    return self._json({"tamam": True})
                if yol == "/api/sifre_yenile":
                    panel.hesaplar.kodla_yenile(veri.get("kullanici"), veri.get("kod"), veri.get("sifre"), ip)
                    return self._json({"tamam": True})
                if yol == "/api/sifre_kurtar":
                    panel.hesaplar.kurtar(veri.get("kullanici"), veri.get("kod"), veri.get("sifre"), ip)
                    return self._json({"tamam": True})
                if yol == "/api/kurtarma":
                    return self._json({"kod": panel.hesaplar.kurtarma_uret(self._kisi, veri.get("sifre"), ip)})
                if yol == "/api/daireler":
                    panel.daireler.ekle(veri.get("hedef"))
                    return self._json({"tamam": True})
                if yol == "/api/daireler/sil":
                    panel.daireler.sil(veri.get("hedef"))
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar/daire":
                    panel.daireler.kisiyi_yerlestir(veri.get("hedef"), veri.get("daire"))
                    return self._json({"tamam": True})
                if yol == "/api/ilk_kurulum":
                    if not self._bu_bilgisayar():
                        return self._json({"hata": "İlk hesap yalnızca bu bilgisayardan oluşturulur"}, 403)
                    if panel.hesaplar.yonetici_var_mi():
                        return self._json({"hata": "Yönetici hesabı zaten var"}, 409)
                    panel.hesaplar.ekle(veri.get("kullanici"), veri.get("sifre"), auth.YONETICI, veri.get("ad") or "", True,
                                        veri.get("eposta"))
                    anahtar, kisi = panel.hesaplar.giris(veri["kullanici"], veri["sifre"], ip)
                    self._cerez_yaz(anahtar, panel.hesaplar.SURE[kisi["rol"]])
                    return self._json({"tamam": True})
                if yol == "/api/cikis":
                    panel.hesaplar.cikis(self._anahtar)
                    self._cerez_yaz("", 0)
                    return self._json({"tamam": True})
                if yol == "/api/sifre":
                    panel.hesaplar.sifre_degistir(self._kisi, veri.get("eski"), veri.get("yeni"), self._anahtar, ip)
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar":
                    panel.hesaplar.ekle(veri.get("hedef"), veri.get("sifre"), str(veri.get("rol")), veri.get("ad") or "",
                                        eposta=veri.get("eposta"))
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar/sifre":
                    if veri.get("hedef") == self._kisi["kullanici"]:
                        raise ValueError("Kendi şifreniz için yukarıdaki 'Şifre değiştir' düğmesini kullanın")
                    panel.hesaplar.sifre_sifirla(str(veri.get("hedef")), veri.get("sifre"))
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar/onayla":
                    panel.hesaplar.onayla(veri.get("hedef"), veri.get("rol"))
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar/reddet":
                    panel.hesaplar.reddet(veri.get("hedef"))
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar/eposta":
                    panel.hesaplar.eposta_degistir(veri.get("hedef"), veri.get("eposta"))
                    return self._json({"tamam": True})
                if yol == "/api/hesaplar/durum":
                    if not isinstance(veri.get("aktif"), bool):
                        raise ValueError("gecersiz istek")
                    panel.hesaplar.durum_degistir(self._kisi["id"], veri.get("hedef"), veri["aktif"])
                    return self._json({"tamam": True})
                if panel.liste_bulutta and yol in LISTE_YOLLARI:
                    raise ValueError("İzin listesi artık bulut panelinden değiştirilir")
                if yol == "/api/izinli":
                    plaka = panel.liste.ekle_veya_guncelle(veri, veri.get("eski_plaka"), veri.get("daire"))
                    uyari = "" if tr_gecerli(plaka) else "Turk plaka bicimine uymuyor (yabanci plaka olarak kaydedildi)"
                    return self._json({"tamam": True, "plaka": plaka, "uyari": uyari})
                if yol == "/api/izinli/sil":
                    if not panel.liste.sil(veri.get("plaka", "")):
                        return self._json({"hata": "plaka listede yok"}, 404)
                    return self._json({"tamam": True})
                if yol == "/api/sakin/istek":
                    panel.istekler.ekle(self._kisi, veri.get("tur"), veri.get("plaka"), veri.get("ad"),
                                        veri.get("baslangic", ""), veri.get("bitis", ""))
                    return self._json({"tamam": True})
                if yol == "/api/sakin/iptal":
                    panel.istekler.iptal(self._kisi, veri.get("no"))
                    return self._json({"tamam": True})
                if yol == "/api/istekler/onayla":
                    panel.istekler.onayla(veri.get("no"))
                    return self._json({"tamam": True})
                if yol == "/api/istekler/reddet":
                    panel.istekler.reddet(veri.get("no"))
                    return self._json({"tamam": True})
                if yol == "/api/okuma/baslat":
                    try:
                        panel.okumayi_baslat(veri.get("kullanici", "").strip(), veri.get("sifre", ""),
                                             bool(veri.get("hatirla")), bool(veri.get("bariyer_kapali")))
                    except RuntimeError as e:
                        return self._json({"hata": str(e)}, 409)
                    return self._json({"tamam": True})
                if yol == "/api/bakim":
                    return self._json(panel.bakim_calistir())
                if yol == "/api/okuma/durdur":
                    panel.yonetici.durdur()
                    return self._json({"tamam": True})
                if yol == "/api/okuma/kimlik_sil":
                    credentials.sil(panel.kimlik_dosyasi)
                    return self._json({"tamam": True})
                if yol == "/api/bariyer/ac":
                    hak = None
                    if self._kisi["rol"] == auth.SAKIN:
                        if not panel.sakin_acabilir:
                            raise ValueError("Kapı yalnızca binanın ağına bağlıyken açılır")
                        hak = panel.sakin_kapisi.hak_al(self._kisi, ip)
                    ok = panel.bariyeri_ac()
                    if not ok and hak:
                        panel.sakin_kapisi.geri_ver(hak)
                    panel.manuel_gecis_yaz("ACILDI" if ok else "HATA")
                    if not ok:
                        return self._json({"hata": f"Bariyer açılamadı: {panel.role.son_hata}"}, 502)
                    return self._json({"tamam": True})
            except auth.OnayBekliyor as e:
                return self._json({"hata": str(e)}, 403)
            except (auth.CokDeneme, requests_store.SinirAsildi) as e:
                return self._json({"hata": str(e)}, 429)
            except (ValueError, json.JSONDecodeError) as e:
                return self._json({"hata": str(e)}, 400)
            return self._json({"hata": "bulunamadi"}, 404)

    return Isleyici


class PanelSunucu(TekSunucu):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):  # kopan baglanti / yarim HTTPS el sikismasi konsolu doldurmasin
            super().handle_error(request, client_address)


def sunucu_kur(panel: Panel, adres="127.0.0.1", port=8080, sertifika=None):
    # TekSunucu: port doluysa hata verir (Windows'ta iki panel ayni portu dinleyemesin)
    if adres != "127.0.0.1" and not sertifika:
        raise ValueError("Agdan erisim yalnizca HTTPS ile acilir")
    sunucu = PanelSunucu((adres, port), isleyici_sinifi(panel, https=bool(sertifika)))
    if sertifika:
        tls.sar(sunucu, *sertifika)
    return sunucu


def main():
    ap = argparse.ArgumentParser(description="Plaka tanima yonetim paneli")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--ag", action="store_true", help="Agdaki diger cihazlara HTTPS ile ac (once yonetici hesabi gerekir)")
    ap.add_argument("--https-port", type=int, default=8443)
    ap.add_argument("--otomatik-baslatma-yok", action="store_true",
                    help="Kayitli kamera sifresi olsa da plaka okumayi kendiliginden baslatma")
    a = ap.parse_args()
    panel = Panel()
    try:
        yonetici_var = panel.hesaplar.yonetici_var_mi()
    except sqlite3.Error as e:
        raise SystemExit(f"Veritabani acilamadi ({IZINLI_DOSYASI}): {e}")
    if a.ag and not yonetici_var:
        raise SystemExit("--ag icin once yonetici hesabi gerekir: paneli --ag olmadan acin, http://localhost:8080 "
                         "adresinde ilk hesabi olusturun.")
    try:
        sunucu = sunucu_kur(panel, port=a.port)
    except OSError:
        raise SystemExit(f"Port {a.port} kullanimda: panel zaten acik olabilir (http://localhost:{a.port}). "
                         "Baska port icin: --port 8090")
    print(f"Panel calisiyor: http://localhost:{a.port}   (kapatmak icin Ctrl+C)")
    if not yonetici_var:
        print("  Ilk giris: tarayicida yonetici hesabini olusturun.")
    try:
        panel.yerel_anahtari_yaz()
    except (OSError, subprocess.SubprocessError, KeyError) as e:
        print(f"UYARI: yerel anahtar yazilamadi ({e}); durdurma betigi plaka okumayi duzgun durduramaz.")
    if a.ag:
        try:
            ag_sunucu = sunucu_kur(panel, "0.0.0.0", a.https_port, tls.hazirla(os.path.join(KLASOR, "data", "tls")))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            raise SystemExit(f"Agdan erisim acilamadi: {e}")
        threading.Thread(target=ag_sunucu.serve_forever, daemon=True, name="https").start()
        print(f"  Agdan erisim: https://{tls.ag_adresi()}:{a.https_port}  (tarayici ilk seferde sertifika uyarisi verir)")
    if not a.otomatik_baslatma_yok and credentials.var_mi():
        try:
            panel.okumayi_baslat()  # kayitli sifreyle
            print("Kayitli kamera sifresiyle plaka okuma baslatildi.")
        except (ValueError, RuntimeError, OSError) as e:
            print(f"Plaka okuma otomatik baslatilamadi: {e}")

    def bakim_dongusu():  # acilistan 1 dk sonra, sonra her BAKIM_ARALIGI_SN'de bir
        time.sleep(60)
        while True:
            r = panel.bakim_calistir()
            if r.get("hata"):
                print(f"[{r['zaman']}] Bakim hatasi: {r['hata']}")
            elif r.get("satir") or r.get("foto") or r.get("gunluk") or r.get("silinen_arsiv"):
                print(f"[{r['zaman']}] Bakim: {r['satir']} gecis, {r['foto']} fotograf, {r['gunluk']} gunluk arsivlendi; "
                      f"silinen arsiv: {len(r['silinen_arsiv'])}")
            time.sleep(BAKIM_ARALIGI_SN)

    esitleyici = door_sync.bagla(panel)
    if esitleyici:
        print(f"Bulut baglantisi: {esitleyici.adres}")
        threading.Thread(target=esitleyici.dongu, daemon=True, name="bulut").start()
    threading.Thread(target=panel.postaci.dongu, daemon=True, name="eposta").start()
    threading.Thread(target=bakim_dongusu, daemon=True, name="bakim").start()
    threading.Thread(target=camera_config.saat_dongusu, args=(credentials.yukle,), daemon=True, name="kamera-saati").start()
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if panel.yonetici.calisiyor_mu():
            print("Plaka okuma durduruluyor...")
            panel.yonetici.durdur()


if __name__ == "__main__":
    main()
