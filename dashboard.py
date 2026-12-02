"""Plaka tanima yonetim paneli (tarayicidan): izinli plakalar, son gecisler, bariyer, durum.

Calistir:  .venv\\Scripts\\python.exe dashboard.py
Ac:        http://localhost:8080

Guvenlik:
  - Varsayilan olarak SADECE bu bilgisayardan erisilir (127.0.0.1). Ag uzerinden acmak icin
    --ag ve PANEL_SIFRE ortam degiskeni gerekir (sifresiz ag erisimine izin verilmez).
  - Degisiklik yapan istekler (POST) sadece panelin kendi sayfasindan kabul edilir (Origin kontrolu).
  - Resim istekleri sadece kayitlar/ klasorundeki .jpg dosyalariyla sinirlidir.
Ek kutuphane gerektirmez (Python'un kendi web sunucusu).
"""
from __future__ import annotations

import argparse
import base64
import shutil
import csv
import hmac
import json
import os
import socket
import sqlite3
import threading
import time
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from live_stream import TekSunucu
import retention
import credentials
from file_lock import kilitli
from allowlist import IzinliListe
from service_manager import OkumaYoneticisi
from plate_rules import bicimle, temizle, tr_gecerli
from relay import RoleKarti

KLASOR = os.path.dirname(os.path.abspath(__file__))
KAYIT_KLASORU = os.path.join(KLASOR, "kayitlar")
CSV_DOSYASI = os.path.join(KAYIT_KLASORU, "gecisler.csv")
ONIZLEME = os.path.join(KLASOR, "onizleme", "son_kare.jpg")
SAYFA = os.path.join(KLASOR, "static", "index.html")
IZINLI_DOSYASI = os.path.join(KLASOR, "data", "anpr.db")
IZINLI_CSV = os.path.join(KLASOR, "izinli_plakalar.csv")  # eski dosya: varsa bir kez veritabanina tasinir
BAKIM_ARALIGI_SN = 6 * 3600  # arsivleme/saklama bakimi (bkz. retention.py)
CANLI_URL ="http://127.0.0.1:8081/canli.mjpg"  # anpr_service.py'nin canli yayini
KAMERA_IP, ROLE_IP, BARIYER_KANAL, BARIYER_DARBE_MS = "192.168.1.211", "192.168.1.200", 1, 1000


class Panel:
    """Panelin durumu (testlerde sahte role/klasorle degistirilebilir)."""

    def __init__(self, liste=None, role=None, kayit_klasoru=KAYIT_KLASORU, onizleme=ONIZLEME, sifre="",
                 canli_url=CANLI_URL, yonetici=None, kimlik_dosyasi=credentials.DOSYA):
        # 'is None' kontrolu sart: bos bir IzinliListe len()==0 oldugu icin 'or' ile yanlislikla
        # gercek dosyaya dusulur (testler gercek listeyi degistirmisti).
        self.liste = liste if liste is not None else IzinliListe(IZINLI_DOSYASI, IZINLI_CSV)
        self.role = role if role is not None else RoleKarti(ROLE_IP)
        self.kayit_klasoru = kayit_klasoru
        self.csv = os.path.join(kayit_klasoru, "gecisler.csv")
        self.onizleme = onizleme
        self.sifre = sifre
        self.canli_url = canli_url
        self.yonetici = yonetici if yonetici is not None else OkumaYoneticisi()
        self.kimlik_dosyasi = kimlik_dosyasi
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
    def gecisler(self, adet=100, ara=""):
        if not os.path.exists(self.csv):
            return []
        with open(self.csv, encoding="utf-8-sig") as f:
            satirlar = list(csv.DictReader(f, delimiter=";"))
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
                self.son_bakim = {k: v for k, v in r.items()}
            except Exception as e:  # bakim hatasi paneli durdurmasin
                self.son_bakim = {"zaman": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "hata": str(e)}
            return self.son_bakim

    def depolama(self):
        return dict(retention.depolama_ozeti(self.kayit_klasoru), son_bakim=self.son_bakim)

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


def isleyici_sinifi(panel: Panel):
    class Isleyici(BaseHTTPRequestHandler):
        server_version = "PlakaPanel/1.0"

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
                self.end_headers()
                try:
                    while True:
                        parca = kaynak.read1(65536) if hasattr(kaynak, "read1") else kaynak.read(65536)
                        if not parca:
                            break
                        self.wfile.write(parca)
                except OSError:
                    pass  # izleyici sayfayi kapatti ya da yayin durdu

        def _yetkili(self):
            if not panel.sifre:
                return True
            basl = self.headers.get("Authorization", "")
            if basl.startswith("Basic "):
                try:
                    _, _, s = base64.b64decode(basl[6:]).decode("utf-8").partition(":")
                    if hmac.compare_digest(s, panel.sifre):
                        return True
                except Exception:
                    pass
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Plaka paneli"')
            self.end_headers()
            return False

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
            if not self._yetkili():
                return
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/", "/index.html"):
                return self._dosya(SAYFA, "text/html; charset=utf-8")
            if u.path == "/api/izinli":
                kayitlar = sorted(panel.liste.hepsi(), key=lambda k: k["plaka"])
                for k in kayitlar:
                    k["gorunen"] = bicimle(k["plaka"])
                    k["gecerli_mi"], k["aciklama"] = panel.liste.kontrol(k["plaka"])
                return self._json(kayitlar)
            if u.path == "/api/gecisler":
                adet = min(500, int((q.get("adet") or ["100"])[0]))
                return self._json(panel.gecisler(adet, (q.get("ara") or [""])[0]))
            if u.path == "/api/okuma":
                return self._json(panel.okuma_bilgisi())
            if u.path == "/api/durum":
                return self._json(panel.durum())
            if u.path == "/onizleme.jpg":
                return self._dosya(panel.onizleme, "image/jpeg")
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
                return self._dosya(os.path.join(panel.kayit_klasoru, ad), "image/jpeg")
            return self._json({"hata": "bulunamadi"}, 404)

        # --- POST ---
        def do_POST(self):
            self._ham_govdeyi_oku()
            if not self._yetkili():
                return
            if not self._ayni_kaynak():
                return self._json({"hata": "izin yok (istek panel sayfasindan gelmeli)"}, 403)
            u = urlparse(self.path)
            try:
                veri = self._govde()
                if u.path == "/api/izinli":
                    plaka = panel.liste.ekle_veya_guncelle(veri, veri.get("eski_plaka"))
                    uyari = "" if tr_gecerli(plaka) else "Turk plaka bicimine uymuyor (yabanci plaka olarak kaydedildi)"
                    return self._json({"tamam": True, "plaka": plaka, "uyari": uyari})
                if u.path == "/api/izinli/sil":
                    if not panel.liste.sil(veri.get("plaka", "")):
                        return self._json({"hata": "plaka listede yok"}, 404)
                    return self._json({"tamam": True})
                if u.path == "/api/okuma/baslat":
                    try:
                        panel.okumayi_baslat(veri.get("kullanici", "").strip(), veri.get("sifre", ""),
                                             bool(veri.get("hatirla")), bool(veri.get("bariyer_kapali")))
                    except RuntimeError as e:
                        return self._json({"hata": str(e)}, 409)
                    return self._json({"tamam": True})
                if u.path == "/api/bakim":
                    return self._json(panel.bakim_calistir())
                if u.path == "/api/okuma/durdur":
                    panel.yonetici.durdur()
                    return self._json({"tamam": True})
                if u.path == "/api/okuma/kimlik_sil":
                    credentials.sil(panel.kimlik_dosyasi)
                    return self._json({"tamam": True})
                if u.path == "/api/bariyer/ac":
                    ok = panel.role.darbe(BARIYER_KANAL, BARIYER_DARBE_MS)
                    panel.manuel_gecis_yaz("ACILDI" if ok else "HATA")
                    if not ok:
                        return self._json({"hata": f"role karti cevap vermedi: {panel.role.son_hata}"}, 502)
                    return self._json({"tamam": True})
            except sqlite3.Error as e:
                return self._json({"hata": f"Veritabanina yazilamadi: {e}"}, 500)
            except (ValueError, json.JSONDecodeError) as e:
                return self._json({"hata": str(e)}, 400)
            return self._json({"hata": "bulunamadi"}, 404)

    return Isleyici


def sunucu_kur(panel: Panel, adres="127.0.0.1", port=8080):
    # TekSunucu: port doluysa hata verir (Windows'ta iki panel ayni portu dinleyemesin)
    return TekSunucu((adres, port), isleyici_sinifi(panel))


def main():
    ap = argparse.ArgumentParser(description="Plaka tanima yonetim paneli")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--ag", action="store_true", help="Agdaki diger cihazlardan erisime ac (PANEL_SIFRE gerekir)")
    ap.add_argument("--otomatik-baslatma-yok", action="store_true",
                    help="Kayitli kamera sifresi olsa da plaka okumayi kendiliginden baslatma")
    a = ap.parse_args()
    sifre = os.environ.get("PANEL_SIFRE", "")
    if a.ag and not sifre:
        raise SystemExit("--ag icin once PANEL_SIFRE ortam degiskenini tanimlayin (sifresiz ag erisimine izin verilmez).")
    adres = "0.0.0.0" if a.ag else "127.0.0.1"
    panel = Panel(sifre=sifre)
    try:
        sunucu = sunucu_kur(panel, adres, a.port)
    except OSError:
        raise SystemExit(f"Port {a.port} kullanimda: panel zaten acik olabilir (http://localhost:{a.port}). "
                         "Baska port icin: --port 8090")
    print(f"Panel calisiyor: http://localhost:{a.port}   (kapatmak icin Ctrl+C)")
    if a.ag:
        print("  Agdan erisim acik; kullanici adi bos, sifre PANEL_SIFRE.")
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

    threading.Thread(target=bakim_dongusu, daemon=True, name="bakim").start()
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
