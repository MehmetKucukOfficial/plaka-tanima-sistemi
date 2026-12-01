"""Yari otomatik etiketleme: klasordeki fotograflari okuyup etiketler.csv taslagi olusturur.

Akis:
  1) Fotograflari bir klasore koyun (alt klasorler de taranir; Roboflow'un train/valid/test yapisi olur).
  2) .venv\\Scripts\\python.exe etiketle.py test_resimleri
  3) test_resimleri\\etiketler.csv dosyasini Excel'de acin:
       - 'plaka' sutunu programin TAHMINIDIR. Her satiri fotografla karsilastirip yanlislari duzeltin.
       - 'durum' sutununda KONTROL ET yazanlara ozellikle bakin (dusuk guven ya da okunamadi).
       - Plakasi okunamayacak kadar kotu ya da plakasiz fotograflarda 'plaka' hucresini BOS birakin
         (degerlendirmeye katilmaz).
       - Duzelttiginiz satirin 'durum' hucresine OK yazin.
  4) .venv\\Scripts\\python.exe degerlendir.py test_resimleri

UYARI: Tahmini kontrol etmeden kabul etmek skoru yapay olarak yukseltir. Skorun anlamli olmasi icin
her etiket fotografa bakilarak dogrulanmali.

Var olan etiketler.csv'deki elle girilmis (durum=OK) satirlar korunur; sadece yeni fotograflar eklenir.
"""
import argparse
import csv
import logging
import os

import cv2
import numpy as np

UZANTILAR = (".jpg", ".jpeg", ".png", ".bmp")
BASLIK = ["dosya", "plaka", "durum", "tahmin_guveni", "ulke"]
GUVENLI = 0.95  # bu guvenin altindaki tahminler 'KONTROL ET' olarak isaretlenir


def resimleri_bul(klasor):
    for kok, _, dosyalar in os.walk(klasor):
        if os.path.basename(kok) in ("degerlendirme",):
            continue
        for ad in sorted(dosyalar):
            if ad.lower().endswith(UZANTILAR) and "_sonuc" not in ad:
                yield os.path.relpath(os.path.join(kok, ad), klasor)


def main():
    ap = argparse.ArgumentParser(description="Yari otomatik plaka etiketleme")
    ap.add_argument("klasor")
    a = ap.parse_args()
    csv_yolu = os.path.join(a.klasor, "etiketler.csv")

    mevcut = {}
    if os.path.exists(csv_yolu):
        with open(csv_yolu, encoding="utf-8-sig") as f:
            for s in csv.DictReader(f, delimiter=";"):
                mevcut[s["dosya"]] = s

    yeni = [r for r in resimleri_bul(a.klasor) if r not in mevcut]
    if not yeni:
        print(f"Yeni fotograf yok. Etiket dosyasi: {csv_yolu}")
        return

    logging.disable(logging.INFO)
    import plaka_oku as p
    from degerlendir import en_iyi_tahmin
    from plaka_turu import tr_bicimle

    print(f"{len(yeni)} yeni fotograf okunuyor...")
    alpr = p.ALPR(detector_model="yolo-v9-t-512-license-plate-end2end", ocr_model="cct-s-v2-global-model")
    kontrol = 0
    for i, yol in enumerate(yeni, 1):
        kare = cv2.imdecode(np.fromfile(os.path.join(a.klasor, yol), dtype=np.uint8), cv2.IMREAD_COLOR)
        if kare is None:
            mevcut[yol] = {"dosya": yol, "plaka": "", "durum": "ACILAMADI", "tahmin_guveni": "", "ulke": ""}
            continue
        sonuc = en_iyi_tahmin(p.tespit_et(alpr, kare))
        if sonuc:
            metin, guven, ulke = sonuc
            durum = "" if guven >= GUVENLI else "KONTROL ET"
            mevcut[yol] = {"dosya": yol, "plaka": tr_bicimle(metin), "durum": durum,
                           "tahmin_guveni": f"{guven:.2f}", "ulke": ulke or ""}
        else:
            durum = "KONTROL ET (okunamadi)"
            mevcut[yol] = {"dosya": yol, "plaka": "", "durum": durum, "tahmin_guveni": "", "ulke": ""}
        kontrol += durum.startswith("KONTROL")
        if i % 20 == 0:
            print(f"  {i}/{len(yeni)}")

    # Once kontrol edilmesi gerekenler, sonra digerleri
    satirlar = sorted(mevcut.values(), key=lambda s: (not s["durum"].startswith("KONTROL"), s["dosya"]))
    with open(csv_yolu, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=BASLIK, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(satirlar)
    print(f"\nTaslak yazildi: {csv_yolu}")
    print(f"  {len(yeni)} yeni fotograf, {kontrol} tanesi 'KONTROL ET' (listenin basinda).")
    print("  Excel'de acip her plakayi fotografla karsilastirin, yanlislari duzeltin; sonra:")
    print(f"  .venv\\Scripts\\python.exe degerlendir.py {a.klasor}")


if __name__ == "__main__":
    main()
