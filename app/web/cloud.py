"""Bulut tarafi: ayni yonetim paneli, ama kamera ve role yerine kapidaki bilgisayarla konusur.

Anahtar uret:  python cloud.py --kapi-anahtari   (bir kez gosterilir; kapidaki bilgisayara girilir)
Calistir:      python cloud.py

- Baglantiyi hep kapi baslatir (bkz. door_sync.py). Panel ve kapi ucu yalnizca 127.0.0.1'i dinler;
  internete acilmasi (HTTPS, alan adi) sonraki asamadir.
- Izin listesinin asli buluttadir. Ilk baglantida kapinin listesi alinir, kapidaki liste silinmez.
- Uzaktan "bariyeri ac" istegi kapiya en cok bir kez verilir ve KOMUT_OMRU sonra gecersiz olur.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler

from app.adapters import allowlist
from app.web import dashboard
from app.adapters import database
from app.adapters import retention
from app.adapters.file_lock import kilitli
from app.edge.live_stream import TekSunucu

from app.paths import KLASOR
SUTUNLAR = ["plaka", "tarih", "saat", "ulke", "bariyer", "okuma_sayisi", "uyum_orani", "ortalama_guven", "olay", "dosya"]
EN_BUYUK = 2_000_000
KOMUT_OMRU = 10.0   # kapi bu surede almazsa istek iptal
BAGLI_SAYILIR = 15.0


def anahtar_uret(yol: str) -> str:
    """Yeni kapi anahtari; veritabaninda yalnizca ozeti durur. Eski anahtar gecersiz olur."""
    anahtar = secrets.token_urlsafe(32)
    with database.baglan(yol, yaz=True) as b:
        b.execute("INSERT OR REPLACE INTO meta VALUES ('kapi_anahtari', ?)", (hashlib.sha256(anahtar.encode()).hexdigest(),))
    return anahtar


def anahtar_dogru_mu(yol: str, anahtar: str) -> bool:
    with database.baglan(yol) as b:
        s = b.execute("SELECT deger FROM meta WHERE anahtar = 'kapi_anahtari'").fetchone()
    return bool(s) and hmac.compare_digest(s[0], hashlib.sha256(anahtar.encode("utf-8", "replace")).hexdigest())


class Kapi:
    """Kapinin buluttaki temsili. Panelin gozunde bir role karti gibi davranir (darbe, baglanti_var_mi)."""

    def __init__(self):
        self.son_hata = ""
        self.durum: dict = {}
        self._son = None
        self._komut = None  # ayni anda tek istek
        self._kosul = threading.Condition()

    def bagli_mi(self) -> bool:
        return self._son is not None and time.monotonic() - self._son < BAGLI_SAYILIR

    def baglanti_var_mi(self) -> bool:
        return self.bagli_mi() and self.durum.get("role") is True

    def goruldu(self, durum):
        self._son = time.monotonic()
        if isinstance(durum, dict):
            self.durum = durum

    def darbe(self, kanal: int = 1, ms: int = 1000) -> bool:
        if not self.bagli_mi():
            self.son_hata = "kapıya ulaşılamıyor, istek gönderilmedi"
            return False
        with self._kosul:
            if self._komut:
                self.son_hata = "önceki istek bitmedi"
                return False
            k = self._komut = {"id": secrets.token_hex(8), "bitis": time.monotonic() + KOMUT_OMRU, "verildi": False, "sonuc": None}
            try:
                self._kosul.wait_for(lambda: k["sonuc"] is not None, KOMUT_OMRU)
            finally:
                self._komut = None
            if k["sonuc"] is None:
                self.son_hata = ("kapı isteği aldı ama sonucu bildirmedi; bariyer açılmış olabilir" if k["verildi"]
                                 else "kapı isteği almadı; bariyer açılmadı")
                return False
            self.son_hata = k["sonuc"]
            return k["sonuc"] == ""

    def komut_ver(self):
        with self._kosul:
            k = self._komut
            if not k or k["verildi"] or time.monotonic() >= k["bitis"]:
                return None
            k["verildi"] = True
            return {"id": k["id"], "islem": "bariyer_ac"}

    def sonuc_al(self, sonuc):
        with self._kosul:
            if isinstance(sonuc, dict) and self._komut and sonuc.get("id") == self._komut["id"]:
                self._komut["sonuc"] = "" if sonuc.get("tamam") is True else str(sonuc.get("hata") or "kapı açamadı")[:200]
                self._kosul.notify_all()


class UzakOkuma:
    """Plaka okuma kapida calisir; buradan yalnizca durumu gorulur."""

    def __init__(self, kapi: Kapi):
        self.kapi = kapi

    def calisiyor_mu(self):
        return False  # bulutta durdurulacak bir program yok

    def bilgi(self):
        calisiyor = self.kapi.bagli_mi() and self.kapi.durum.get("okuma_programi") is True
        return {"durum": "calisiyor" if calisiyor else "durduruldu", "kullanici": "", "baslama": None, "yeniden_baslatma": 0,
                "bariyer_kapali": False, "sebep": "", "son_satirlar": []}

    def baslat(self, *a):
        raise RuntimeError("Plaka okuma kapıdaki bilgisayardan başlatılır")

    def durdur(self, *a):
        raise ValueError("Plaka okuma kapıdaki bilgisayardan durdurulur")


class BulutPanel(dashboard.Panel):
    def __init__(self, liste, kayit_klasoru):
        kapi = Kapi()
        super().__init__(liste, kapi, kayit_klasoru, os.path.join(kayit_klasoru, "onizleme-yok.jpg"), "http://127.0.0.1:1/",
                         UzakOkuma(kapi), os.path.join(kayit_klasoru, "kimlik-yok.bin"))
        self.kapi = kapi
        self.sakin_acabilir = False

    def okumayi_baslat(self, *a, **k):
        self.yonetici.baslat()

    def manuel_gecis_yaz(self, sonuc):
        pass  # kapi kendi kaydini yazip gonderir; iki kez yazilmasin

    def durum(self):
        bagli, d = self.kapi.bagli_mi(), self.kapi.durum
        return {"kapi": bagli, "performans": d.get("performans") if bagli and isinstance(d.get("performans"), dict) else None,
                "kamera": bagli and d.get("kamera") is True, "role": bagli and d.get("role") is True,
                "okuma_programi": bagli and d.get("okuma_programi") is True, "onizleme_yasi_sn": None,
                "izinli_sayisi": len(self.liste.hepsi()), "saat": time.strftime("%H:%M:%S")}

    # --- kapidan gelenler ---
    def gecisleri_ekle(self, satirlar) -> int:
        """Ayni satir yeniden gelirse (cevap yolda kaybolmussa) ikinci kez yazilmaz."""
        temiz = [satir_denetle(s) for s in satirlar]
        os.makedirs(self.kayit_klasoru, exist_ok=True)
        with kilitli(self.csv):
            var = set()
            if os.path.exists(self.csv):
                with open(self.csv, encoding="utf-8-sig", newline="") as f:
                    var = {tuple(s) for s in csv.reader(f, delimiter=";")}
            yeni = [s for s in dict.fromkeys(temiz) if s not in var]
            if yeni:
                with open(self.csv, "a", encoding="utf-8" if var else "utf-8-sig", newline="") as f:
                    w = csv.writer(f, delimiter=";")
                    if not var:
                        w.writerow(SUTUNLAR)
                    w.writerows(yeni)
                    f.flush()
                    os.fsync(f.fileno())
        return len(yeni)

    def foto_yaz(self, ad: str, veri: bytes):
        if not retention._FOTO_AD.match(ad) or not veri.startswith(b"\xff\xd8\xff"):
            raise ValueError("gecersiz fotograf")
        os.makedirs(self.kayit_klasoru, exist_ok=True)
        yol = os.path.join(self.kayit_klasoru, ad)
        with open(yol + ".yaziliyor", "wb") as f:
            f.write(veri)
        os.replace(yol + ".yaziliyor", yol)

    def esitle(self, veri: dict) -> dict:
        satirlar = veri.get("gecisler") or []
        if not isinstance(satirlar, list):
            raise ValueError("gecersiz istek")
        self.gecisleri_ekle(satirlar)
        self.kapi.sonuc_al(veri.get("sonuc"))
        cevap = {"tamam": True}
        with database.baglan(self.liste.yol) as b:
            kurulu = b.execute("SELECT 1 FROM meta WHERE anahtar = 'kapi_listesi'").fetchone()
        if not kurulu:
            if "liste" not in veri:
                self.kapi.goruldu(veri.get("durum"))
                return {**cevap, "liste_iste": True}
            bendeki = {k["plaka"] for k in self.liste.hepsi()}
            gelen = allowlist.liste_denetle(veri["liste"])
            self.liste.degistir(self.liste.hepsi() + [k for k in gelen if k["plaka"] not in bendeki], bayrak="kapi_listesi")
        if veri.get("liste_ozet") != self.liste.ozet():
            cevap["liste"] = self.liste.hepsi()
        self.kapi.goruldu(veri.get("durum"))
        komut = self.kapi.komut_ver()
        if komut:
            cevap["komut"] = komut
        return cevap


def satir_denetle(s) -> tuple:
    if not isinstance(s, list) or len(s) != len(SUTUNLAR) or not all(isinstance(x, str) and len(x) <= 100 and x.isprintable() for x in s):
        raise ValueError("gecersiz gecis satiri")
    try:
        time.strptime(f"{s[1]} {s[2]}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise ValueError("gecersiz gecis zamani") from None
    if s[9] and not retention._FOTO_AD.match(s[9]):
        raise ValueError("gecersiz dosya adi")
    return tuple(s)


def kapi_ucu(panel: BulutPanel):
    class Isleyici(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *a):
            pass

        def _json(self, veri, kod=200):
            govde = json.dumps(veri, ensure_ascii=False).encode()
            self.send_response(kod)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(govde)))
            self.end_headers()
            self.wfile.write(govde)

        def do_POST(self):
            try:
                if not anahtar_dogru_mu(panel.liste.yol, self.headers.get("X-Kapi-Anahtar", "")):
                    self.close_connection = True  # govde hic okunmaz
                    return self._json({"hata": "kapi anahtari gecersiz"}, 401)
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 < n <= EN_BUYUK:
                    self.close_connection = True
                    return self._json({"hata": "istek boyutu gecersiz"}, 413)
                ham = self.rfile.read(n)
                if len(ham) != n:
                    raise ValueError("istek yarim kaldi")
                if self.path == "/kapi/esitle":
                    veri = json.loads(ham)
                    if not isinstance(veri, dict):
                        raise ValueError("gecersiz istek")
                    return self._json(panel.esitle(veri))
                if self.path.startswith("/kapi/foto/"):
                    panel.foto_yaz(self.path[len("/kapi/foto/"):], ham)
                    return self._json({"tamam": True})
                return self._json({"hata": "bulunamadi"}, 404)
            except ValueError as e:
                self._json({"hata": str(e)}, 400)
            except (sqlite3.Error, TimeoutError, OSError) as e:
                print(f"UYARI: kapi ucu: {type(e).__name__}: {e}")
                self._json({"hata": "bulut yazamadi"}, 503)

    return Isleyici


def kapi_sunucusu(panel: BulutPanel, port: int):
    return dashboard.PanelSunucu(("127.0.0.1", port), kapi_ucu(panel))


def main():
    ap = argparse.ArgumentParser(description="Bulut paneli")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--kapi-port", type=int, default=8082)
    ap.add_argument("--veri", default=os.path.join(KLASOR, "data", "bulut"), help="Veri klasoru")
    ap.add_argument("--kapi-anahtari", action="store_true", help="Yeni kapi anahtari uret ve cik (eskisi gecersiz olur)")
    a = ap.parse_args()
    liste = allowlist.IzinliListe(os.path.join(a.veri, "anpr.db"))
    if a.kapi_anahtari:
        print("Kapi anahtari (bir daha gosterilmez):", anahtar_uret(liste.yol))
        return
    panel = BulutPanel(liste, os.path.join(a.veri, "kayitlar"))
    panel.postaci.kimlik_dosyasi = os.path.join(a.veri, "eposta_kimlik.bin")
    threading.Thread(target=kapi_sunucusu(panel, a.kapi_port).serve_forever, daemon=True, name="kapi").start()
    sunucu = dashboard.sunucu_kur(panel, port=a.port)
    threading.Thread(target=panel.postaci.dongu, daemon=True, name="eposta").start()

    def bakim():
        time.sleep(60)
        while True:
            panel.bakim_calistir()
            time.sleep(dashboard.BAKIM_ARALIGI_SN)
    threading.Thread(target=bakim, daemon=True, name="bakim").start()
    print(f"Bulut paneli: http://localhost:{a.port}   kapi ucu: http://localhost:{a.kapi_port}")
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
