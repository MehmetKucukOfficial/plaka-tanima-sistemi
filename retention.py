"""Veri saklama ve arsivleme (KVKK uyumlu, az yer kaplayan).

Kademeler:
  0 - ARSIV_GUN (30) gun     : kayitlar/ altinda tam kalite (plaka JPG, gecisler.csv, servis gunlugu)
  ARSIV_GUN - SAKLAMA_GUN    : kayitlar/arsiv/ altinda AYLIK ZIP
                               - gecisler_YYYY-AA.zip : <gun>/gecisler_<parmakizi>.csv (sikistirilmis) + kucultulmus plaka JPG
                                 (genislik <= 240 px, kalite 60; olcumde %83 daha kucuk, plaka okunur)
                               - gunluk_YYYY-AA.zip   : servis gunlukleri (sikistirilmis)
  SAKLAMA_GUN (365) gunden eski: arsiv dosyasi silinir (kisisel veri suresiz tutulmaz)

Guvenlik:
  - gecisler.csv, plaka okuma servisiyle ortak dosya kilidi altinda yeniden yazilir (satir kaybi olmaz).
  - ZIP once gecici kopyaya yazilir, sonra atomik olarak yerine konur; dosyalar ancak arsive
    girdikten sonra silinir. Yarida kesilirse tekrar calistirmak guvenlidir (ayni girdi iki kez yazilmaz).

Kullanim:  .venv\\Scripts\\python.exe retention.py            (simdi calistir ve rapor yaz)
           .venv\\Scripts\\python.exe retention.py --durum    (sadece depolama ozeti)
"""
from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import io
import os
import re
import shutil
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta

import cv2
import numpy as np

from file_lock import kilitli

KLASOR = os.path.dirname(os.path.abspath(__file__))
KAYIT_KLASORU = os.path.join(KLASOR, "kayitlar")

ARSIV_GUN = 30
SAKLAMA_GUN = 365
FOTO_GENISLIK = 240
FOTO_KALITE = 60
DISK_UYARI_GB = 5.0

_FOTO_AD = re.compile(r"^([A-Z0-9]+)_(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})\.jpg$")
_GUNLUK_AD = re.compile(r"^servis_(\d{4}-\d{2}-\d{2})\.log$")
_ARSIV_AD = re.compile(r"^(gecisler|gunluk)_(\d{4})-(\d{2})\.zip$")


def foto_kucult(veri: bytes) -> bytes:
    """Arsiv icin plaka fotografini kucultur; cozulemezse aynen dondurur."""
    k = cv2.imdecode(np.frombuffer(veri, np.uint8), cv2.IMREAD_COLOR)
    if k is None:
        return veri
    h, w = k.shape[:2]
    if w > FOTO_GENISLIK:
        o = FOTO_GENISLIK / w
        k = cv2.resize(k, (FOTO_GENISLIK, max(1, int(h * o))), interpolation=cv2.INTER_AREA)
    ok, v = cv2.imencode(".jpg", k, [cv2.IMWRITE_JPEG_QUALITY, FOTO_KALITE])
    return v.tobytes() if ok and len(v) < len(veri) else veri


def _zip_ekle(zip_yolu: str, girdiler: list[tuple[str, bytes, int]]) -> int:
    """(ad, veri, sikistirma) girdilerini ZIP'e atomik olarak ekler; zaten olanlari atlar. Eklenen sayisi."""
    os.makedirs(os.path.dirname(zip_yolu), exist_ok=True)
    gecici = zip_yolu + ".yaziliyor"
    if os.path.exists(zip_yolu):
        shutil.copyfile(zip_yolu, gecici)
    elif os.path.exists(gecici):
        os.remove(gecici)
    eklenen = 0
    with zipfile.ZipFile(gecici, "a") as z:
        mevcut = set(z.namelist())
        for ad, veri, yontem in girdiler:
            if ad in mevcut:
                continue
            z.writestr(zipfile.ZipInfo(ad, date_time=datetime.now().timetuple()[:6]), veri, compress_type=yontem)
            mevcut.add(ad)
            eklenen += 1
    os.replace(gecici, zip_yolu)
    return eklenen


def _gecisleri_arsivle(kayit: str, sinir: date, rapor: dict):
    csv_yolu = os.path.join(kayit, "gecisler.csv")
    arsiv = os.path.join(kayit, "arsiv")
    with kilitli(csv_yolu):
        baslik, satirlar = [], []
        if os.path.exists(csv_yolu):
            with open(csv_yolu, encoding="utf-8-sig", newline="") as f:
                okuyucu = csv.reader(f, delimiter=";")
                baslik = next(okuyucu, [])
                satirlar = list(okuyucu)
        ti = baslik.index("tarih") if "tarih" in baslik else None
        di = baslik.index("dosya") if "dosya" in baslik else None

        eski_gun = defaultdict(list)  # 'YYYY-AA-GG' -> satirlar
        kalan = []
        for s in satirlar:
            try:
                g = date.fromisoformat(s[ti]) if ti is not None else None
            except (ValueError, IndexError):
                g = None
            (eski_gun[g.isoformat()] if g and g < sinir else kalan).append(s)

        # Fotograflar: CSV'de gecenler + dosya adindan tarihi eski olan (CSV'si kayip olanlar dahil)
        fotolar = defaultdict(set)  # gun -> dosya adlari
        for gun, ss in eski_gun.items():
            for s in ss:
                if di is not None and di < len(s) and s[di]:
                    fotolar[gun].add(s[di])
        for ad in os.listdir(kayit):
            m = _FOTO_AD.match(ad)
            if m and date.fromisoformat(m.group(2)) < sinir:
                fotolar[m.group(2)].add(ad)

        aylar = defaultdict(list)  # 'YYYY-AA' -> girdiler
        silinecek = []
        for gun in sorted(set(eski_gun) | set(fotolar)):
            ay = gun[:7]
            if eski_gun.get(gun):
                tampon = io.StringIO()
                w = csv.writer(tampon, delimiter=";", lineterminator="\r\n")
                w.writerow(baslik)
                w.writerows(eski_gun[gun])
                veri = ("﻿" + tampon.getvalue()).encode("utf-8")
                # Ad = icerigin parmak izi: yarida kesilen bakim tekrarlaninca ayni parca iki kez yazilmaz;
                # ayni gune sonradan gelen FARKLI satirlar ise ayri parca olarak eklenir (kaybolmaz).
                parmak_izi = hashlib.sha1(veri).hexdigest()[:10]
                aylar[ay].append((f"{gun}/gecisler_{parmak_izi}.csv", veri, zipfile.ZIP_DEFLATED))
            for ad in sorted(fotolar.get(gun, ())):
                yol = os.path.join(kayit, ad)
                if not os.path.isfile(yol):
                    continue
                with open(yol, "rb") as f:
                    ham = f.read()
                kucuk = foto_kucult(ham)
                rapor["foto_once"] += len(ham)
                rapor["foto_sonra"] += len(kucuk)
                aylar[ay].append((f"{gun}/{ad}", kucuk, zipfile.ZIP_STORED))
                silinecek.append(yol)

        for ay, girdiler in aylar.items():
            _zip_ekle(os.path.join(arsiv, f"gecisler_{ay}.zip"), girdiler)
            rapor["arsivlenen_ay"].add(ay)

        # Arsive giren satirlari aktif dosyadan cikar (atomik), sonra fotograflari sil
        arsivlenen_satir = sum(len(v) for v in eski_gun.values())
        if arsivlenen_satir:
            gecici = csv_yolu + ".yaziliyor"
            with open(gecici, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(baslik)
                w.writerows(kalan)
            os.replace(gecici, csv_yolu)
        for yol in silinecek:
            try:
                os.remove(yol)
            except OSError:
                pass
        rapor["satir"] += arsivlenen_satir
        rapor["foto"] += len(silinecek)


def _gunlukleri_arsivle(kayit: str, sinir: date, rapor: dict):
    gunluk = os.path.join(kayit, "gunluk")
    if not os.path.isdir(gunluk):
        return
    aylar = defaultdict(list)
    for ad in sorted(os.listdir(gunluk)):
        m = _GUNLUK_AD.match(ad)
        if m and date.fromisoformat(m.group(1)) < sinir:
            with open(os.path.join(gunluk, ad), "rb") as f:
                aylar[m.group(1)[:7]].append((ad, f.read(), zipfile.ZIP_DEFLATED))
    for ay, girdiler in aylar.items():
        _zip_ekle(os.path.join(kayit, "arsiv", f"gunluk_{ay}.zip"), girdiler)
        for ad, _, _ in girdiler:
            os.remove(os.path.join(gunluk, ad))
        rapor["gunluk"] += len(girdiler)


def _eski_arsivleri_sil(kayit: str, bugun: date, saklama_gun: int, rapor: dict):
    arsiv = os.path.join(kayit, "arsiv")
    if not os.path.isdir(arsiv):
        return
    sinir = bugun - timedelta(days=saklama_gun)
    for ad in os.listdir(arsiv):
        m = _ARSIV_AD.match(ad)
        if not m:
            continue
        yil, ay = int(m.group(2)), int(m.group(3))
        ay_sonu = date(yil, ay, calendar.monthrange(yil, ay)[1])
        if ay_sonu < sinir:  # ayin tamami saklama suresinin disinda
            os.remove(os.path.join(arsiv, ad))
            rapor["silinen_arsiv"].append(ad)


def bakim(kayit: str = KAYIT_KLASORU, bugun: date | None = None, arsiv_gun: int = ARSIV_GUN,
          saklama_gun: int = SAKLAMA_GUN) -> dict:
    """Arsivleme + saklama suresi temizligi. Rapor sozlugu dondurur."""
    bugun = bugun or date.today()
    rapor = {"zaman": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "satir": 0, "foto": 0, "gunluk": 0,
             "foto_once": 0, "foto_sonra": 0, "arsivlenen_ay": set(), "silinen_arsiv": []}
    if os.path.isdir(kayit):
        sinir = bugun - timedelta(days=arsiv_gun)
        _gecisleri_arsivle(kayit, sinir, rapor)
        _gunlukleri_arsivle(kayit, sinir, rapor)
        _eski_arsivleri_sil(kayit, bugun, saklama_gun, rapor)
    rapor["arsivlenen_ay"] = sorted(rapor["arsivlenen_ay"])
    return rapor


def _boyut(yol: str, dosya_filtre=None) -> int:
    if not os.path.isdir(yol):
        return 0
    return sum(os.path.getsize(os.path.join(yol, a)) for a in os.listdir(yol)
               if os.path.isfile(os.path.join(yol, a)) and (dosya_filtre is None or dosya_filtre(a)))


def depolama_ozeti(kayit: str = KAYIT_KLASORU) -> dict:
    arsiv = os.path.join(kayit, "arsiv")
    arsivler = []
    if os.path.isdir(arsiv):
        for ad in sorted(os.listdir(arsiv), reverse=True):
            m = _ARSIV_AD.match(ad)
            if m:
                arsivler.append({"ad": ad, "tur": m.group(1), "ay": f"{m.group(2)}-{m.group(3)}",
                                 "boyut": os.path.getsize(os.path.join(arsiv, ad))})
    bos = shutil.disk_usage(kayit if os.path.isdir(kayit) else KLASOR).free
    return {
        "aktif_bayt": _boyut(kayit, lambda a: not a.endswith(".lock")),
        "foto_sayisi": len([a for a in os.listdir(kayit) if a.endswith(".jpg")]) if os.path.isdir(kayit) else 0,
        "gunluk_bayt": _boyut(os.path.join(kayit, "gunluk")),
        "arsiv_bayt": sum(a["boyut"] for a in arsivler),
        "arsivler": arsivler,
        "disk_bos_bayt": bos,
        "disk_uyari": bos < DISK_UYARI_GB * 1024 ** 3,
        "arsiv_gun": ARSIV_GUN, "saklama_gun": SAKLAMA_GUN,
    }


def main():
    ap = argparse.ArgumentParser(description="Kayit arsivleme ve saklama suresi bakimi")
    ap.add_argument("--durum", action="store_true", help="Sadece depolama ozetini goster")
    a = ap.parse_args()
    if not a.durum:
        r = bakim()
        oran = (1 - r["foto_sonra"] / r["foto_once"]) * 100 if r["foto_once"] else 0
        print(f"Arsivlenen: {r['satir']} gecis, {r['foto']} fotograf (%{oran:.0f} kuculdu), {r['gunluk']} gunluk dosyasi"
              f"{'; aylar: ' + ', '.join(r['arsivlenen_ay']) if r['arsivlenen_ay'] else ''}")
        if r["silinen_arsiv"]:
            print(f"Saklama suresi dolan arsivler silindi: {', '.join(r['silinen_arsiv'])}")
    o = depolama_ozeti()
    mb = 1024 ** 2
    print(f"Aktif kayitlar: {o['aktif_bayt'] / mb:.1f} MB ({o['foto_sayisi']} fotograf) | gunluk: {o['gunluk_bayt'] / mb:.1f} MB"
          f" | arsiv: {o['arsiv_bayt'] / mb:.1f} MB ({len(o['arsivler'])} dosya) | disk bos: {o['disk_bos_bayt'] / 1024 ** 3:.1f} GB")


if __name__ == "__main__":
    main()
