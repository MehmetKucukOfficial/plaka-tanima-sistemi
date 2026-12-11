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
import csv
import io
import shutil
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
from app.adapters import settings
from app.adapters import site_store
from app.adapters import xlsx_writer
from app.adapters import credentials
from app.adapters.audit import IslemKaydi
from app.adapters.verify_store import DogrulamaDeposu
from app.adapters.pass_store import GecisDeposu
from app.adapters.allowlist import IzinliListe
from app.edge.service_manager import OkumaYoneticisi
from app.domain import reports
from app.domain.alerts import BaglantiIzleyici
from app.domain import stats
from app.domain.plate_rules import bicimle, temizle, tr_gecerli
from app.adapters import discovery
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
# Arayuz dosyalari: Bootstrap 5.3.2 (MIT) + panelin kendi css/js'i. Projeyle gelir, sahada internet gerekmez.
# Gizli bilgi icermez (veri API'den yetkiyle gelir); giris sayfasi da kullandigi icin herkese acik.
UI_KLASORU = os.path.join(KLASOR, "static", "ui")
UI_TURLERI = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
YEREL_ANAHTAR = os.path.join(KLASOR, "data", "yerel_anahtar.txt")
GOREVLI_SAAT = 24  # gorevli yalnizca bu kadar geriyi gorur
IZINLI_DOSYASI = os.path.join(KLASOR, "data", "anpr.db")
IZINLI_CSV = os.path.join(KLASOR, "izinli_plakalar.csv")  # eski dosya: varsa bir kez veritabanina tasinir
AYAR_DOSYASI = os.path.join(KLASOR, "data", "ayarlar.json")  # kapi turu, kepenk korumasi (bkz. settings.py)
BAKIM_ARALIGI_SN = 6 * 3600  # arsivleme/saklama bakimi (bkz. retention.py)
CANLI_URL ="http://127.0.0.1:8081/canli.mjpg"  # anpr_service.py'nin canli yayini
BARIYER_KANAL, BARIYER_DARBE_MS = 1, 1000  # kamera/role adresi Ayarlar'da (kamera_ip, role_ip)


# liste buluttaysa bunlar yalnizca bulut panelinde yapilir
LISTE_YOLLARI = ("/api/izinli", "/api/izinli/sil", "/api/sakin/istek", "/api/sakin/iptal", "/api/istekler/onayla", "/api/istekler/reddet")


class Panel:
    """Panelin durumu (testlerde sahte role/klasorle degistirilebilir).

    Bulut paneli (cloud.py) ayni sinifi kendi parcalariyla kurar: kamera orada olmadigi icin
    onizleme, canli_url ve kimlik_dosyasi None olur; saha_durumu kapinin bildirdigi durumdur.
    """

    def __init__(self, liste=None, role=None, kayit_klasoru=KAYIT_KLASORU, onizleme=ONIZLEME,
                 canli_url=CANLI_URL, yonetici=None, kimlik_dosyasi=credentials.DOSYA, *,
                 saha_durumu=None, manuel_kayit=True, sakin_acabilir=True, ayar_dosyasi=None):
        # 'is None' kontrolu sart: bos bir IzinliListe len()==0 oldugu icin 'or' ile yanlislikla
        # gercek dosyaya dusulur (testler gercek listeyi degistirmisti).
        self.liste = liste if liste is not None else IzinliListe(IZINLI_DOSYASI, IZINLI_CSV)
        # ayar dosyasi verilmezse veritabaninin yaninda durur (testte gecici klasor, sahada data/)
        ayar_dosyasi = ayar_dosyasi or os.path.join(os.path.dirname(os.path.abspath(self.liste.yol)), "ayarlar.json")
        self.ayarlar = settings.Ayarlar(ayar_dosyasi)
        # kepenkte acilirken ikinci sinyal kapiyi durdurmasin (door.py)
        self.role = settings.kapi_korumasi(
            role if role is not None else RoleKarti(ip_al=lambda: self.ayarlar.al("role_ip")), ayar_dosyasi)
        # yalnizca sahadaki panelde (main) kurulur: testler ve bulut paneli gercek agi taramasin
        self.adres_takibi = None  # discovery.AdresTakibi
        self.cihaz_bulucu = None  # discovery.cihazlari_bul
        # arac hakki ayarlardan her eklemede taze okunur
        self.liste.kota = lambda: (self.ayarlar.al("arac_hakki"), self.ayarlar.al("ikinci_arac"))
        self.kayit_klasoru = kayit_klasoru
        self.csv = os.path.join(kayit_klasoru, "gecisler.csv")
        self.onizleme = onizleme
        self.postaci = mailer.Postaci(self.liste.yol)
        self.hesaplar = auth.Hesaplar(self.liste.yol, lambda: self.postaci.kurulu_mu())
        self.daireler = residents.Daireler(self.liste.yol)
        self.istekler = requests_store.Istekler(self.liste.yol)
        self.site = site_store.SiteKayitlari(self.liste.yol)
        self.ziyaretciler = site_store.Ziyaretciler(self.liste.yol)
        self.kargolar = site_store.Kargolar(self.liste.yol)
        self.sakin_kapisi = requests_store.SakinKapisi(self.liste.yol)
        self.istekler.kota = self.liste.kota
        self.sakin_acabilir = sakin_acabilir  # bulut panelinde kapali: sakin kapiyi yalnizca binanin agindan acar
        self.manuel_kayit = manuel_kayit  # bulutta kapali: kapi kendi kaydini yazip gonderir
        self.saha_durumu = saha_durumu or self._yerel_durum
        self.islemler = IslemKaydi(self.liste.yol)
        # plaka okuma programinin emin olamadigi okumalar (verify_store.py); dosya veritabaninin yaninda
        self.simulasyon = None  # simulasyon kipinde simulation.Simulator (simulasyon_paneli kurar)
        self.dogrulama = DogrulamaDeposu(os.path.join(os.path.dirname(os.path.abspath(self.liste.yol)), "dogrula.json"))
        self.yerel_anahtar = secrets.token_urlsafe(32)
        self.canli_url = canli_url
        self.yonetici = yonetici if yonetici is not None else OkumaYoneticisi()
        self.kimlik_dosyasi = kimlik_dosyasi
        self.liste_bulutta = False  # buluta baglandiysa liste yalnizca buluttan degisir
        self.son_bakim = None
        self._bakim_kilidi = threading.Lock()
        self.izleyici = BaglantiIzleyici()

    def baglanti_denetle(self, simdi=None) -> list[tuple[str, str]]:
        """Kamera/role 2 dk kopuk kalirsa islem kaydina yazar ve (ayar acik ise) yoneticilere e-posta atar."""
        d = self.saha_durumu()
        olaylar = self.izleyici.adim({"Kamera": bool(d.get("kamera")), "Röle kartı": bool(d.get("role"))},
                                     time.time() if simdi is None else simdi)
        for cihaz, olay in olaylar:
            yazi = f"{cihaz} bağlantısı koptu" if olay == "koptu" else f"{cihaz} bağlantısı geri geldi"
            self.islemler.basla("sistem", "sistem", "-", "baglanti", yazi, "tamam")
            if self.ayarlar.al("baglanti_epostasi"):
                ek = ("\n\nKapı otomatik açılmıyor olabilir. Kabloyu, adaptörü ve cihazın ışıklarını kontrol edin."
                      if olay == "koptu" else "")
                self.hesaplar.yoneticilere_bildir(yazi, f"{datetime.now():%d.%m.%Y %H:%M}: {yazi}.{ek}")
        if self.adres_takibi is not None:  # uzun kopuklukta cihazi agda ara (adresi degismis olabilir)
            aranacak = self.adres_takibi.adim({"kamera": bool(d.get("kamera")), "role": bool(d.get("role"))})
            if aranacak:  # tarama birkac sn surer: denetim dongusu beklemesin
                threading.Thread(target=self.adres_takibi.ara, args=(aranacak,), daemon=True, name="cihaz-ara").start()
        return olaylar

    def adres_bildir(self, yazi: str):
        """Otomatik bulma bir adresi duzeltince (ya da secim gerekince) islem kaydi + yoneticilere e-posta."""
        self.islemler.basla("sistem", "sistem", "-", "ayar", yazi, "tamam")
        if self.ayarlar.al("baglanti_epostasi"):
            self.hesaplar.yoneticilere_bildir(yazi, f"{datetime.now():%d.%m.%Y %H:%M}: {yazi}.")

    def cihaz_sec(self, tur: str, ip: str, mac: str = "") -> dict:
        """Paneldeki 'Bunu kullan': adres ve donanim numarasi birlikte kaydedilir."""
        if tur not in ("kamera", "role"):
            raise ValueError("tur: kamera ya da role olmali")
        yeni = self.ayarlar.degistir({f"{tur}_ip": ip, f"{tur}_mac": mac or ""})
        self.islemler.basla("sistem", "panel", "-", "ayar", f"{'Kamera' if tur == 'kamera' else 'Röle kartı'} "
                            f"adresi seçildi: {ip}", "tamam")
        return yeni

    def okuma_bilgisi(self):
        b = self.yonetici.bilgi()
        b["kayitli_kimlik"] = self.kimlik_dosyasi is not None and credentials.var_mi(self.kimlik_dosyasi)
        if b["kayitli_kimlik"] and not b["kullanici"]:
            kayitli = credentials.yukle(self.kimlik_dosyasi)
            b["kullanici"] = kayitli[0] if kayitli else ""
        # Program acik olsa da kamera koptuysa yeni kare gelmez ve onizleme eskir: o zaman plaka okunmuyor.
        # 'durum' degismez (start_system.ps1 kullanir); ekran bu alana bakip "goruntu gelmiyor" der.
        yas = time.time() - os.path.getmtime(self.onizleme) if self.onizleme and os.path.exists(self.onizleme) else None
        b["goruntu_yok"] = b.get("durum") == "calisiyor" and (yas is None or yas >= 10)
        return b

    def okumayi_baslat(self, kullanici="", sifre="", hatirla=False, bariyer_kapali=False):
        if self.kimlik_dosyasi is None:  # bulut: sifre burada tutulmaz, cevabi okuma yoneticisi verir
            return self.yonetici.baslat(kullanici, sifre, bariyer_kapali)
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
    @property
    def gecis_deposu(self) -> GecisDeposu:
        return GecisDeposu(self.csv)

    def gecis_satirlari(self) -> list[dict]:
        return self.gecis_deposu.sozlukler()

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
                arsiv, saklama = self.saklama_sureleri()
                r = retention.bakim(self.kayit_klasoru, arsiv_gun=arsiv, saklama_gun=saklama)
                self.liste.eski_silinenleri_temizle(saklama)
                self.hesaplar.eski_bekleyenleri_temizle()
                self.istekler.eskileri_temizle(saklama)
                self.islemler.eskileri_temizle(saklama)
                self.ziyaretciler.eskileri_temizle(saklama)
                self.kargolar.eskileri_temizle(saklama)
                self.son_bakim = {k: v for k, v in r.items()}
            except Exception as e:  # bakim hatasi paneli durdurmasin
                self.son_bakim = {"zaman": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "hata": str(e)}
            return self.son_bakim

    def saklama_sureleri(self) -> tuple[int, int]:
        """(arsiv_gun, saklama_gun) ayarlardan (KVKK). Arsive gecis saklama suresini asamaz."""
        a = self.ayarlar.hepsi()
        return min(a["arsiv_gun"], a["saklama_gun"]), a["saklama_gun"]

    def depolama(self):
        arsiv, saklama = self.saklama_sureleri()
        return dict(retention.depolama_ozeti(self.kayit_klasoru), son_bakim=self.son_bakim,
                    arsiv_gun=arsiv, saklama_gun=saklama)

    def yerel_anahtari_yaz(self, yol=YEREL_ANAHTAR):
        """Baslat/durdur betikleri bu anahtarla konusur; yalnizca bu Windows kullanicisi okuyabilir."""
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        open(yol, "wb").close()
        tls.sadece_bu_kullanici(yol)  # icerik yazilmadan once
        with open(yol, "w", encoding="ascii") as f:
            f.write(self.yerel_anahtar)

    def bariyeri_ac(self) -> bool:
        return self.role.darbe(BARIYER_KANAL, self.ayarlar.al("darbe_ms") or BARIYER_DARBE_MS)

    def manuel_gecis_yaz(self, sonuc: str, plaka: str = "-", olay: str = "manuel (panel)"):
        if not self.manuel_kayit:  # iki kez yazilmasin
            return
        os.makedirs(self.kayit_klasoru, exist_ok=True)
        simdi = datetime.now()
        satir = {"plaka": plaka, "tarih": f"{simdi:%Y-%m-%d}", "saat": f"{simdi:%H:%M:%S}", "bariyer": sonuc,
                 "olay": olay}
        self.gecis_deposu.ekle_sozluk(satir)

    def plaka_daireleri(self) -> dict[str, str]:
        return self.liste.daireleri()

    def rapor(self, q: dict) -> tuple[list[tuple[str, str]], list[dict]]:
        """(sutunlar, satirlar). q: tur, bas, bit, plaka, daire."""
        al = lambda a: (q.get(a) or [""])[0].strip()  # noqa: E731
        tur, bas, bit, daire = al("tur") or "gecis", al("bas"), al("bit"), al("daire")
        if tur == "ziyaretci":
            sutun = [("giris", "Giriş"), ("cikis", "Çıkış"), ("ad", "Ziyaretçi"), ("daire", "Daire"), ("plaka", "Plaka"),
                     ("telefon", "Telefon"), ("neden", "Neden"), ("gorevli", "Kaydı açan")]
            return sutun, self.ziyaretciler.listele(bas, bit, daire=daire or None, limit=100_000)
        if tur == "kargo":
            sutun = [("gelis", "Geliş"), ("daire", "Daire"), ("alici", "Alıcı"), ("firma", "Firma"), ("tur", "Tür"),
                     ("durum", "Durum"), ("teslim", "Teslim zamanı"), ("teslim_alan", "Teslim alan"),
                     ("gorevli", "Kaydı açan"), ("teslim_eden", "Teslim eden"), ("aciklama", "Açıklama")]
            return sutun, self.kargolar.listele(daire=daire or None, bas=bas, bit=bit, limit=100_000)
        if tur == "islem":
            sutun = [("zaman", "Zaman"), ("kullanici", "Kim"), ("rol", "Rol"), ("islem", "İşlem"), ("ayrinti", "Ayrıntı"),
                     ("ip", "Adres"), ("sonuc", "Sonuç")]
            satirlar = [i for i in self.islemler.listele(100_000)
                        if (not bas or i["zaman"][:10] >= bas) and (not bit or i["zaman"][:10] <= bit)]
            return sutun, satirlar
        satirlar = reports.gecisler(self.gecis_satirlari(), tur if tur != "daire" else "gecis", bas, bit,
                                    al("plaka"), daire, self.plaka_daireleri())
        if tur == "daire":
            return [("daire", "Daire"), ("giris", "Giriş"), ("izinsiz", "İzinsiz deneme"), ("plaka", "Farklı plaka")], \
                reports.daire_ozeti(satirlar)
        return reports.GECIS_SUTUNLARI, satirlar

    def durum(self):
        return self.saha_durumu() | {"izinli_sayisi": len(self.liste.hepsi()), "saat": f"{datetime.now():%H:%M:%S}",
                                     "kopuk": self.izleyici.kopuklar(time.time()),
                                     "dogrula": self.dogrulama.bekleyenler(), "simulasyon": bool(self.simulasyon),
                                     "adres_olayi": self.adres_takibi.son_olay if self.adres_takibi else None}

    def _yerel_durum(self):
        """Kamera, role ve okuma programi; bu bilgisayardan bakilir."""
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
            "kamera": port_acik(self.ayarlar.al("kamera_ip"), 554),
            "role": self.role.baglanti_var_mi(),
            "okuma_programi": yas is not None and yas < 10,
            "onizleme_yasi_sn": None if yas is None else round(yas),
        }


def son_saatlerde_mi(dosya_adi: str, saat: int) -> bool:
    m = re.search(r"_(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)[^/]*\.jpg$", dosya_adi, re.IGNORECASE)
    try:
        return bool(m) and datetime.strptime(m[1], "%Y-%m-%d_%H-%M-%S") >= datetime.now() - timedelta(hours=saat)
    except ValueError:
        return False


# Adres -> isleyici fonksiyonu. Yeni adres: buraya bir satir, isleyiciye bir fonksiyon, auth.YETKILER'e yetki.
GET_YOLLARI = {
    "/": "_g_ana", "/hesabim.js": "_g_hesap_betigi", "/canli.js": "_g_canli_betigi", "/api/saglik": "_g_saglik",
    "/api/giris": "_g_giris", "/api/ben": "_g_ben", "/api/hesaplar": "_g_hesaplar", "/api/islemler": "_g_islemler",
    "/api/izinli": "_g_izinli", "/api/gecisler": "_g_gecisler", "/api/sakin": "_g_sakin", "/api/istekler": "_g_istekler",
    "/api/misafirler": "_g_misafirler", "/api/okuma": "_g_okuma", "/api/durum": "_g_durum", "/api/depolama": "_g_depolama",
    "/api/istatistik": "_g_istatistik", "/api/ayarlar": "_g_ayarlar", "/api/cihaz_bul": "_g_cihaz_bul",
    "/api/site/daireler": "_g_site_daireler", "/api/site/kisiler": "_g_site_kisiler", "/api/ziyaretciler": "_g_ziyaretciler",
    "/api/kargolar": "_g_kargolar", "/api/sakin/kargolar": "_g_sakin_kargolar", "/api/rapor": "_g_rapor",
    "/onizleme.jpg": "_g_onizleme", "/kare.jpg": "_g_kare", "/canli.mjpg": "_g_canli",
}
# On ekli adresler: ek sonrasi dosya adi isleyiciye verilir
ONEKLI_YOLLARI = {"/arsiv/": "_g_arsiv", "/kayit/": "_g_kayit", "/ui/": "_g_ui"}
POST_YOLLARI = {
    "/api/giris": "_p_giris", "/api/kayit_ol": "_p_kayit_ol", "/api/sifre_unuttum": "_p_sifre_unuttum",
    "/api/sifre_yenile": "_p_sifre_yenile", "/api/sifre_kurtar": "_p_sifre_kurtar", "/api/kurtarma": "_p_kurtarma",
    "/api/ilk_kurulum": "_p_ilk_kurulum", "/api/cikis": "_p_cikis", "/api/sifre": "_p_sifre",
    "/api/daireler": "_p_daire_ekle", "/api/daireler/sil": "_p_daire_sil", "/api/hesaplar/daire": "_p_hesap_daire",
    "/api/hesaplar": "_p_hesap_ekle", "/api/hesaplar/sifre": "_p_hesap_sifre", "/api/hesaplar/onayla": "_p_hesap_onayla",
    "/api/hesaplar/reddet": "_p_hesap_reddet", "/api/hesaplar/eposta": "_p_hesap_eposta", "/api/hesaplar/durum": "_p_hesap_durum",
    "/api/izinli": "_p_izinli", "/api/izinli/sil": "_p_izinli_sil", "/api/sakin/istek": "_p_sakin_istek",
    "/api/sakin/iptal": "_p_sakin_iptal", "/api/istekler/onayla": "_p_istek_onayla", "/api/istekler/reddet": "_p_istek_reddet",
    "/api/okuma/baslat": "_p_okuma_baslat", "/api/okuma/durdur": "_p_okuma_durdur", "/api/okuma/kimlik_sil": "_p_kimlik_sil",
    "/api/bakim": "_p_bakim", "/api/bariyer/ac": "_p_bariyer_ac", "/api/ayarlar": "_p_ayarlar",
    "/api/cihaz_sec": "_p_cihaz_sec",
    "/api/site/daire": "_p_site_daire", "/api/site/kisi": "_p_site_kisi", "/api/site/kisi/cikar": "_p_site_kisi_cikar",
    "/api/arac/durum": "_p_arac_durum", "/api/elle_gecis": "_p_elle_gecis", "/api/dogrula": "_p_dogrula",
    "/api/simulasyon/arac": "_p_simulasyon_arac", "/api/ziyaretci": "_p_ziyaretci",
    "/api/ziyaretci/cikis": "_p_ziyaretci_cikis", "/api/kargo": "_p_kargo", "/api/kargo/teslim": "_p_kargo_teslim",
}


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

        def _dosya(self, yol, tur, onbellek=False):
            try:
                with open(yol, "rb") as f:
                    veri = f.read()
            except OSError:
                return self._json({"hata": "bulunamadi"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", tur)
            self.send_header("Cache-Control", "public, max-age=86400" if onbellek else "no-store")
            self.send_header("Content-Length", str(len(veri)))
            self.end_headers()
            self.wfile.write(veri)

        def _canli_aktar(self):
            """Plaka okuma programinin canli yayinini (127.0.0.1) panelin kendi adresinden aktarir:
            boylece panel sifresi/ag kurallari canli goruntu icin de gecerli olur."""
            try:
                if not panel.canli_url:  # bulut: kamera kapida
                    raise OSError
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
                if not panel.canli_url:
                    raise OSError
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
            except ValueError as e:  # hatali sorgu (tarih bicimi, bilinmeyen rapor turu)
                self._json({"hata": str(e)}, 400)
            except sqlite3.Error as e:
                print(f"UYARI: veritabani hatasi: {e}")
                self._json({"hata": "Veritabanı okunamadı"}, 503)

        def _get(self):
            u = urlparse(self.path)
            if not self._yetkili("GET", u.path):
                return
            q = parse_qs(u.query)
            rol = self._kisi["rol"] if self._kisi else None
            for onek, ad in ONEKLI_YOLLARI.items():
                if u.path.startswith(onek):
                    return getattr(self, ad)(u.path[len(onek):], rol)
            ad = GET_YOLLARI.get(u.path)
            if not ad:
                return self._json({"hata": "bulunamadi"}, 404)
            return getattr(self, ad)(q, rol)

        # Her GET adresi bir fonksiyon: (sorgu, rol). Hangi rolun girebilecegi auth.YETKILER'de.
        def _g_ana(self, q, rol):
            sayfa = {auth.YONETICI: SAYFA, auth.GOREVLI: GOREVLI_SAYFASI, auth.SAKIN: SAKIN_SAYFASI}.get(rol, GIRIS_SAYFASI)
            return self._dosya(sayfa, "text/html; charset=utf-8")

        def _g_hesap_betigi(self, q, rol):
            return self._dosya(HESAP_BETIGI, "text/javascript; charset=utf-8")

        def _g_canli_betigi(self, q, rol):
            return self._dosya(CANLI_BETIGI, "text/javascript; charset=utf-8")

        def _g_ui(self, ad, rol):
            """Arayuz kiti dosyalari: yalnizca static/ui icindeki duz dosya adlari (alt klasor, '..' yok)."""
            tur = UI_TURLERI.get(os.path.splitext(ad)[1].lower())
            if not tur or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", ad):
                return self._json({"hata": "bulunamadi"}, 404)
            # Yalnizca degismeyen kit onbellege alinir; panelin kendi dosyalari guncellemeden sonra hemen gelsin
            return self._dosya(os.path.join(UI_KLASORU, ad), tur, onbellek=ad.startswith("bootstrap"))

        def _g_saglik(self, q, rol):
            return self._json({"tamam": True})

        def _g_giris(self, q, rol):  # giris sayfasi hangi formu gosterecek
            kisi = {a: self._kisi[a] for a in ("kullanici", "ad", "rol")} if self._kisi else None
            return self._json({"kurulum": self._bu_bilgisayar() and not panel.hesaplar.yonetici_var_mi(), "kisi": kisi,
                               "eposta": panel.postaci.kurulu_mu()})

        def _g_ben(self, q, rol):
            return self._json({a: self._kisi[a] for a in ("kullanici", "ad", "rol")} | {"kurtarma": bool(self._kisi.get("kurtarma"))})

        def _g_hesaplar(self, q, rol):
            return self._json({"dosya": os.path.abspath(panel.liste.yol), "kisiler": panel.hesaplar.listele(),
                               "daireler": panel.daireler.listele(), "eposta": panel.postaci.bilgi()})

        def _g_islemler(self, q, rol):
            return self._json(panel.islemler.listele(max(1, min(500, int((q.get("adet") or ["100"])[0])))))

        def _g_izinli(self, q, rol):
            kayitlar = sorted(panel.liste.hepsi(), key=lambda k: k["plaka"])
            daireler = panel.liste.daireleri()
            ayrinti = panel.site.arac_ayrintilari()
            for k in kayitlar:
                k["daire"] = daireler.get(k["plaka"], "")
                a = ayrinti.get(k["plaka"], {})
                k.update({x: a.get(x, "") for x in ("marka", "model", "renk", "tip")}, aktif=bool(a.get("aktif", 1)))
                k["gorunen"] = bicimle(k["plaka"])
                k["gecerli_mi"], k["aciklama"] = panel.liste.kontrol(k["plaka"])
            return self._json(kayitlar)

        def _g_gecisler(self, q, rol):
            if rol == auth.SAKIN:  # sakin yalnizca kendi dairesinin gecislerini gorur
                return self._json(panel.sakin_gecmisi(self._kisi)[:100])
            adet = min(500, int((q.get("adet") or ["100"])[0]))
            return self._json(panel.gecisler(adet, (q.get("ara") or [""])[0], GOREVLI_SAAT if rol == auth.GOREVLI else None))

        def _g_sakin(self, q, rol):
            return self._json(panel.sakin_bilgisi(self._kisi))

        def _g_istekler(self, q, rol):
            return self._json([i | {"gorunen": bicimle(temizle(i["plaka"]))} for i in panel.istekler.bekleyenler()])

        def _g_misafirler(self, q, rol):
            return self._json(panel.istekler.bugunku_misafirler())

        def _g_okuma(self, q, rol):
            return self._json(panel.okuma_bilgisi())

        def _g_durum(self, q, rol):
            return self._json(panel.durum())

        def _g_istatistik(self, q, rol):
            return self._json(stats.ozet(panel.gecis_satirlari(), datetime.now()))

        def _g_ayarlar(self, q, rol):
            return self._json(panel.ayarlar.hepsi() | {"kepenk_kalan_sn": round(getattr(panel.role, "kalan_kilit", lambda: 0)())})

        def _g_site_daireler(self, q, rol):
            return self._json(panel.site.daireler())

        def _g_site_kisiler(self, q, rol):
            return self._json(panel.site.kisiler((q.get("daire") or [""])[0] or None, (q.get("eskiler") or [""])[0] == "1"))

        def _g_ziyaretciler(self, q, rol):
            al = lambda a: (q.get(a) or [""])[0]  # noqa: E731
            bas = al("bas") or (f"{datetime.now() - timedelta(hours=GOREVLI_SAAT):%Y-%m-%d}" if rol == auth.GOREVLI else "")
            if rol == auth.GOREVLI and bas < f"{datetime.now() - timedelta(days=7):%Y-%m-%d}":
                bas = f"{datetime.now() - timedelta(days=7):%Y-%m-%d}"  # gorevli eski ziyaretcileri gormez
            return self._json(panel.ziyaretciler.listele(site_store.tarih(bas), site_store.tarih(al("bit")),
                                                         al("iceride") == "1", limit=300))

        def _g_kargolar(self, q, rol):
            durum = (q.get("durum") or [""])[0]
            if durum not in ("", "bekliyor", "teslim", "iade"):
                raise ValueError("gecersiz durum")
            return self._json(panel.kargolar.listele(durum, (q.get("daire") or [""])[0] or None, limit=300))

        def _g_sakin_kargolar(self, q, rol):  # sakin yalnizca kendi dairesinin bekleyen kargolarini gorur
            if not self._kisi.get("daire_id"):
                return self._json([])
            daire = next((d["ad"] for d in panel.daireler.listele_idli() if d["id"] == self._kisi["daire_id"]), None)
            return self._json([{a: k[a] for a in ("gelis", "firma", "tur", "alici")}
                               for k in panel.kargolar.listele("bekliyor", daire, limit=50)] if daire else [])

        def _g_rapor(self, q, rol):
            sutunlar, satirlar = panel.rapor(q)
            bicim = (q.get("bicim") or [""])[0]
            if bicim not in ("csv", "xlsx"):
                return self._json({"sutunlar": sutunlar, "satirlar": satirlar[:2000], "toplam": len(satirlar)})
            tur = re.sub(r"[^a-z]", "", (q.get("tur") or ["gecis"])[0]) or "gecis"
            ad = f"rapor_{tur}_{datetime.now():%Y%m%d_%H%M}.{bicim}"
            if bicim == "xlsx":
                govde = xlsx_writer.yaz([b for _, b in sutunlar], [[s.get(a, "") for a, _ in sutunlar] for s in satirlar])
                icerik = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                # Excel'in Turkce harfleri dogru acmasi icin BOM'lu UTF-8 ve noktali virgul
                tampon = io.StringIO()
                w = csv.writer(tampon, delimiter=";")
                w.writerow([b for _, b in sutunlar])
                w.writerows([[str(s.get(a, "")) for a, _ in sutunlar] for s in satirlar])
                govde, icerik = ("\ufeff" + tampon.getvalue()).encode("utf-8"), "text/csv; charset=utf-8"
            self._kaydet("rapor_indir", ad, "tamam")
            self.send_response(200)
            self.send_header("Content-Type", icerik)
            self.send_header("Content-Disposition", f'attachment; filename="{ad}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)

        def _g_depolama(self, q, rol):
            return self._json(panel.depolama())

        def _g_onizleme(self, q, rol):
            if not panel.onizleme:
                return self._json({"hata": "bulunamadi"}, 404)
            return self._dosya(panel.onizleme, "image/jpeg")

        def _g_kare(self, q, rol):
            return self._kare((q.get("sonra") or ["0"])[0])

        def _g_canli(self, q, rol):
            return self._canli_aktar()

        def _g_arsiv(self, ad, rol):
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

        def _g_kayit(self, istenen, rol):
            ad = os.path.basename(istenen)
            if not ad.lower().endswith(".jpg") or ad != istenen:  # klasor disina cikilmasin
                return self._json({"hata": "gecersiz dosya"}, 400)
            if rol == auth.GOREVLI and not son_saatlerde_mi(ad, GOREVLI_SAAT):
                return self._json({"hata": "Bu kayıt için yetkiniz yok"}, 403)
            if rol == auth.SAKIN and ad not in {g["dosya"] for g in panel.sakin_gecmisi(self._kisi)}:
                return self._json({"hata": "Bu kayıt için yetkiniz yok"}, 403)
            return self._dosya(os.path.join(panel.kayit_klasoru, ad), "image/jpeg")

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
                ayrinti = " -> ".join(str(veri[a]) for a in ("eski_plaka", "plaka", "hedef", "rol", "daire", "no", "tur", "yon",
                                                              "baslangic", "bitis", "ad", "aciklama") if veri.get(a))[:300]
                adsiz = ("/api/giris", "/api/ilk_kurulum", "/api/kayit_ol", "/api/sifre_unuttum", "/api/sifre_yenile", "/api/sifre_kurtar")
                kim = str(veri.get("kullanici") or "").strip() if yol in adsiz else None
                if yol == "/api/ayarlar":
                    ayrinti = ", ".join(f"{k}={v}" for k, v in veri.items())[:200]
                if yol == "/api/dogrula":
                    ayrinti = f"kart {veri.get('no')}: {'aç' if veri.get('ac') is True else 'açma'}"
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
            ad = POST_YOLLARI.get(yol)
            try:
                if ad and panel.liste_bulutta and yol in LISTE_YOLLARI:
                    raise ValueError("İzin listesi artık bulut panelinden değiştirilir")
                if not ad:
                    return self._json({"hata": "bulunamadi"}, 404)
                getattr(self, ad)(veri, self.client_address[0])
                if not self._kod:  # fonksiyon cevap gondermediyse islem basarili demektir
                    return self._json({"tamam": True})
            except auth.OnayBekliyor as e:
                return self._json({"hata": str(e)}, 403)
            except (auth.CokDeneme, requests_store.SinirAsildi) as e:
                return self._json({"hata": str(e)}, 429)
            except (ValueError, json.JSONDecodeError) as e:
                return self._json({"hata": str(e)}, 400)

        # Her POST adresi bir fonksiyon: (veri, ip). Cevap gondermezse cevap 'tamam' olur; hata icin ValueError atar.
        # --- giris ve hesap ---
        def _p_giris(self, veri, ip):
            sonuc = panel.hesaplar.giris(veri.get("kullanici"), veri.get("sifre"), ip)
            if not sonuc:
                kalan = panel.hesaplar.kalan_hak(veri.get("kullanici"), ip)
                if kalan <= 0:
                    panel.hesaplar.kilit_uyarisi(veri.get("kullanici"), ip)
                ek = f"Kalan hakkınız: {kalan}" if kalan > 0 else "1 dakika beklemeniz gerekiyor"
                return self._json({"hata": f"Kullanıcı adı ya da şifre yanlış. {ek}."}, 401)
            self._cerez_yaz(sonuc[0], panel.hesaplar.SURE[sonuc[1]["rol"]])
            return self._json({"tamam": True, "rol": sonuc[1]["rol"]})

        def _p_kayit_ol(self, veri, ip):
            panel.hesaplar.kayit_ol(veri.get("kullanici"), veri.get("sifre"), veri.get("ad"), veri.get("daire"), ip,
                                    veri.get("eposta"))

        def _p_sifre_unuttum(self, veri, ip):
            panel.hesaplar.kod_gonder(veri.get("kullanici"), ip)

        def _p_sifre_yenile(self, veri, ip):
            panel.hesaplar.kodla_yenile(veri.get("kullanici"), veri.get("kod"), veri.get("sifre"), ip)

        def _p_sifre_kurtar(self, veri, ip):
            panel.hesaplar.kurtar(veri.get("kullanici"), veri.get("kod"), veri.get("sifre"), ip)

        def _p_kurtarma(self, veri, ip):
            return self._json({"kod": panel.hesaplar.kurtarma_uret(self._kisi, veri.get("sifre"), ip)})

        def _p_ilk_kurulum(self, veri, ip):
            if not self._bu_bilgisayar():
                return self._json({"hata": "İlk hesap yalnızca bu bilgisayardan oluşturulur"}, 403)
            if panel.hesaplar.yonetici_var_mi():
                return self._json({"hata": "Yönetici hesabı zaten var"}, 409)
            panel.hesaplar.ekle(veri.get("kullanici"), veri.get("sifre"), auth.YONETICI, veri.get("ad") or "", True,
                                veri.get("eposta"))
            anahtar, kisi = panel.hesaplar.giris(veri["kullanici"], veri["sifre"], ip)
            self._cerez_yaz(anahtar, panel.hesaplar.SURE[kisi["rol"]])

        def _p_cikis(self, veri, ip):
            panel.hesaplar.cikis(self._anahtar)
            self._cerez_yaz("", 0)

        def _p_sifre(self, veri, ip):
            panel.hesaplar.sifre_degistir(self._kisi, veri.get("eski"), veri.get("yeni"), self._anahtar, ip)

        # --- daireler ve hesaplar (yonetici) ---
        def _p_daire_ekle(self, veri, ip):
            panel.daireler.ekle(veri.get("hedef"))

        def _p_daire_sil(self, veri, ip):
            panel.daireler.sil(veri.get("hedef"))

        def _p_hesap_daire(self, veri, ip):
            panel.daireler.kisiyi_yerlestir(veri.get("hedef"), veri.get("daire"))

        def _p_hesap_ekle(self, veri, ip):
            panel.hesaplar.ekle(veri.get("hedef"), veri.get("sifre"), str(veri.get("rol")), veri.get("ad") or "",
                                eposta=veri.get("eposta"))

        def _p_hesap_sifre(self, veri, ip):
            if veri.get("hedef") == self._kisi["kullanici"]:
                raise ValueError("Kendi şifreniz için yukarıdaki 'Şifre değiştir' düğmesini kullanın")
            panel.hesaplar.sifre_sifirla(str(veri.get("hedef")), veri.get("sifre"))

        def _p_hesap_onayla(self, veri, ip):
            panel.hesaplar.onayla(veri.get("hedef"), veri.get("rol"))

        def _p_hesap_reddet(self, veri, ip):
            panel.hesaplar.reddet(veri.get("hedef"))

        def _p_hesap_eposta(self, veri, ip):
            panel.hesaplar.eposta_degistir(veri.get("hedef"), veri.get("eposta"))

        def _p_hesap_durum(self, veri, ip):
            if not isinstance(veri.get("aktif"), bool):
                raise ValueError("gecersiz istek")
            panel.hesaplar.durum_degistir(self._kisi["id"], veri.get("hedef"), veri["aktif"])

        # --- izinli plakalar ve sakin istekleri ---
        def _p_izinli(self, veri, ip):
            plaka = panel.liste.ekle_veya_guncelle(veri, veri.get("eski_plaka"), veri.get("daire"))
            if any(a in veri for a in ("marka", "model", "renk", "tip")):
                panel.site.arac_ayrinti_kaydet(plaka, veri)
            uyari = "" if tr_gecerli(plaka) else "Turk plaka bicimine uymuyor (yabanci plaka olarak kaydedildi)"
            return self._json({"tamam": True, "plaka": plaka, "uyari": uyari})

        def _p_izinli_sil(self, veri, ip):
            if not panel.liste.sil(veri.get("plaka", "")):
                return self._json({"hata": "plaka listede yok"}, 404)

        def _p_sakin_istek(self, veri, ip):
            panel.istekler.ekle(self._kisi, veri.get("tur"), veri.get("plaka"), veri.get("ad"),
                                veri.get("baslangic", ""), veri.get("bitis", ""))

        def _p_sakin_iptal(self, veri, ip):
            panel.istekler.iptal(self._kisi, veri.get("no"))

        def _p_istek_onayla(self, veri, ip):
            panel.istekler.onayla(veri.get("no"))

        def _p_istek_reddet(self, veri, ip):
            panel.istekler.reddet(veri.get("no"))

        # --- plaka okuma, bakim, bariyer ---
        def _p_okuma_baslat(self, veri, ip):
            try:
                panel.okumayi_baslat(veri.get("kullanici", "").strip(), veri.get("sifre", ""),
                                     bool(veri.get("hatirla")), bool(veri.get("bariyer_kapali")))
            except RuntimeError as e:
                return self._json({"hata": str(e)}, 409)

        def _p_okuma_durdur(self, veri, ip):
            panel.yonetici.durdur()

        def _p_kimlik_sil(self, veri, ip):
            if panel.kimlik_dosyasi:
                credentials.sil(panel.kimlik_dosyasi)

        def _p_ayarlar(self, veri, ip):
            if isinstance(veri, dict):
                eski = panel.ayarlar.hepsi()
                for tur in ("kamera", "role"):  # adres elle degisti: eski cihazin donanim numarasi artik gecersiz
                    if f"{tur}_ip" in veri and veri[f"{tur}_ip"] != eski[f"{tur}_ip"] and f"{tur}_mac" not in veri:
                        veri[f"{tur}_mac"] = ""
            return self._json({"tamam": True, "ayarlar": panel.ayarlar.degistir(veri)})

        def _g_cihaz_bul(self, q, rol):
            if panel.simulasyon:  # demo: gercek ag taranmaz
                return self._json({"kameralar": [{"ip": "192.168.1.211", "mac": "", "ad": "SİMÜLASYON kamera"}],
                                   "roleler": [{"ip": "192.168.1.200", "mac": "", "ad": "SİMÜLASYON röle"}],
                                   "aglar": [], "simulasyon": True})
            if panel.cihaz_bulucu is None:
                raise ValueError("Cihaz arama yalnızca kapıdaki bilgisayarın panelinde çalışır.")
            return self._json(panel.cihaz_bulucu())

        def _p_cihaz_sec(self, veri, ip):
            if not isinstance(veri, dict):
                raise ValueError("gecersiz istek")
            return self._json({"tamam": True, "ayarlar": panel.cihaz_sec(veri.get("tur", ""), veri.get("ip", ""),
                                                                        veri.get("mac", ""))})

        # --- site yapisi (yonetici) ---
        def _p_site_daire(self, veri, ip):
            panel.site.daire_guncelle(veri.get("hedef"), veri.get("blok", ""), veri.get("kat", ""),
                                      veri.get("durum", "dolu"), veri.get("arac_hakki"))

        def _p_site_kisi(self, veri, ip):
            return self._json({"tamam": True, "no": panel.site.kisi_kaydet(veri)})

        def _p_site_kisi_cikar(self, veri, ip):
            panel.site.kisi_cikar(veri.get("no"))

        def _p_arac_durum(self, veri, ip):
            panel.site.arac_durum(veri.get("plaka", ""), veri.get("aktif"), panel.liste.kota())
            panel.liste.yukle()

        # --- gorevli islemleri ---
        def _gorevli_adi(self):
            return self._kisi.get("ad") or self._kisi.get("kullanici") or "-"

        def _p_elle_gecis(self, veri, ip):
            """Okunamayan ya da kamerasiz gecis: plaka elle yazilir. ac=True ise kapi da acilir."""
            yon = veri.get("yon")
            if yon not in ("giris", "cikis"):
                raise ValueError("Yön giriş ya da çıkış olmalı")
            plaka = temizle(str(veri.get("plaka") or ""))
            if not 2 <= len(plaka) <= 10:
                raise ValueError("Plakayı yazın")
            site_store.metin(veri.get("aciklama"), 200, "Açıklama", zorunlu=True)
            sonuc = ""
            if veri.get("ac") is True:
                sonuc = "ACILDI" if panel.bariyeri_ac() else "HATA"
            panel.manuel_gecis_yaz(sonuc, bicimle(plaka), f"{yon} (elle)")
            if sonuc == "HATA":
                return self._json({"hata": f"Kayıt yazıldı ama kapı açılamadı: {panel.role.son_hata}"}, 502)

        def _p_dogrula(self, veri, ip):
            """Emin olunamayan okuma: ac=True ise kapi acilir ve plakasiyla giris yazilir; False ise kart kapanir."""
            ac = veri.get("ac") is True
            kart = panel.dogrulama.kapat(veri.get("no"), "acildi" if ac else "reddedildi", self._gorevli_adi())
            if kart is None:
                raise ValueError("Bu kart artık geçerli değil (araç geçmiş ya da başka biri cevaplamış)")
            if not ac:
                return
            sonuc = "ACILDI" if panel.bariyeri_ac() else "HATA"
            panel.manuel_gecis_yaz(sonuc, kart["plaka"], "giris (elle, dogrulandi)")
            if sonuc == "HATA":
                return self._json({"hata": f"Kayıt yazıldı ama kapı açılamadı: {panel.role.son_hata}"}, 502)

        def _p_simulasyon_arac(self, veri, ip):
            """Simulasyon: kameranin okumasi yerine panelden plaka gonderilir."""
            if not panel.simulasyon:
                raise ValueError("Simülasyon kipi kapalı")
            return self._json({"tamam": True} | panel.simulasyon.arac(veri.get("plaka"), veri.get("yon", "giris"),
                                                                      veri.get("net", True) is not False))

        def _p_ziyaretci(self, veri, ip):
            return self._json({"tamam": True, "no": panel.ziyaretciler.giris(veri, self._gorevli_adi())})

        def _p_ziyaretci_cikis(self, veri, ip):
            panel.ziyaretciler.cikis(veri.get("no"))

        def _p_kargo(self, veri, ip):
            return self._json({"tamam": True, "no": panel.kargolar.ekle(veri, self._gorevli_adi())})

        def _p_kargo_teslim(self, veri, ip):
            panel.kargolar.teslim(veri.get("no"), veri.get("teslim_alan"), self._gorevli_adi(), veri.get("iade") is True)

        def _p_bakim(self, veri, ip):
            return self._json(panel.bakim_calistir())

        def _p_bariyer_ac(self, veri, ip):
            hak = None
            if self._kisi["rol"] in (auth.YONETICI, auth.GOREVLI):  # kim, ne zaman, NEDEN acti: islem kaydinda
                site_store.metin(veri.get("aciklama"), 200, "Açıklama", zorunlu=True)
            if self._kisi["rol"] == auth.SAKIN:  # sakinin gunluk hakki sinirli
                if not panel.sakin_acabilir:
                    raise ValueError("Kapı yalnızca binanın ağına bağlıyken açılır")
                hak = panel.sakin_kapisi.hak_al(self._kisi, ip)
            ok = panel.bariyeri_ac()
            if not ok and hak:
                panel.sakin_kapisi.geri_ver(hak)
            panel.manuel_gecis_yaz("ACILDI" if ok else "HATA")
            if not ok:
                return self._json({"hata": f"Bariyer açılamadı: {panel.role.son_hata}"}, 502)
            if getattr(panel.role, "son_atlanan", False):  # kepenk: kapi zaten aciliyordu, durmasin diye sinyal gitmedi
                return self._json({"tamam": True, "uyari": "Kepenk zaten açılıyor; kapı durmasın diye yeni sinyal gönderilmedi."})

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


SIMULASYON_KLASORU = os.path.join(KLASOR, "simulasyon")


def simulasyon_calistir(port: int):
    """Simulasyon panelini acar. Bulut, e-posta uyarisi ve kamera programi calismaz; durdurma betigi
    gercek panelle karismasin diye yerel anahtar yazilmaz."""
    panel = simulasyon_paneli()
    try:
        sunucu = sunucu_kur(panel, port=port)
    except OSError:
        raise SystemExit(f"Port {port} kullanimda: simulasyon zaten acik olabilir (http://localhost:{port}).")
    print(f"SIMULASYON calisiyor: http://localhost:{port}  (gercek kamera/role kullanilmaz; veri: {SIMULASYON_KLASORU})")
    if not panel.hesaplar.yonetici_var_mi():
        print("  Ilk giris: tarayicida bir yonetici hesabi olusturun (yalnizca simulasyonda gecerli).")
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        pass


def simulasyon_paneli(klasor: str = SIMULASYON_KLASORU) -> Panel:
    """Donanimsiz deneme paneli: ayri klasor, sahte role, kamera programi yok. Gercek veriye dokunmaz."""
    from app.edge import simulation

    data, kayit = os.path.join(klasor, "data"), os.path.join(klasor, "kayitlar")
    os.makedirs(data, exist_ok=True)
    os.makedirs(kayit, exist_ok=True)
    panel = Panel(IzinliListe(os.path.join(data, "anpr.db"), os.path.join(data, "izinli_plakalar.csv")),
                  simulation.SahteRole(), kayit, os.path.join(klasor, "onizleme.jpg"), canli_url=None,
                  yonetici=simulation.SahteYonetici(), kimlik_dosyasi=None, saha_durumu=simulation.saha_durumu)
    panel.simulasyon = simulation.Simulator(panel)
    return panel


def main():
    ap = argparse.ArgumentParser(description="Plaka tanima yonetim paneli")
    ap.add_argument("--simulasyon", action="store_true",
                    help="Kamera ve role olmadan deneme (ayri veri klasoru, varsayilan port 8090)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--ag", action="store_true", help="Agdaki diger cihazlara HTTPS ile ac (once yonetici hesabi gerekir)")
    ap.add_argument("--https-port", type=int, default=8443)
    ap.add_argument("--otomatik-baslatma-yok", action="store_true",
                    help="Kayitli kamera sifresi olsa da plaka okumayi kendiliginden baslatma")
    a = ap.parse_args()
    if a.simulasyon:
        simulasyon_calistir(a.port or 8090)
        return
    a.port = a.port or 8080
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

    def baglanti_dongusu():  # 30 sn'de bir kamera/role; hata paneli durdurmasin
        while True:
            try:
                for cihaz, olay in panel.baglanti_denetle():
                    print(f"[{datetime.now():%H:%M:%S}] {cihaz}: baglanti {olay}")
            except Exception as e:
                print(f"Baglanti denetimi hatasi: {e}")
            time.sleep(30)

    # kamera/role uzun sure cevap vermezse agda arar, adresi degismisse ayari kendisi duzeltir
    panel.adres_takibi = discovery.AdresTakibi(panel.ayarlar, panel.adres_bildir)
    panel.cihaz_bulucu = discovery.cihazlari_bul
    threading.Thread(target=baglanti_dongusu, daemon=True, name="baglanti").start()
    threading.Thread(target=camera_config.saat_dongusu, args=(credentials.yukle,),
                     kwargs={"ip_al": lambda: panel.ayarlar.al("kamera_ip")}, daemon=True, name="kamera-saati").start()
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
