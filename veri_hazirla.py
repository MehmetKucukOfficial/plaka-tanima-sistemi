"""Roboflow (YOLO formatli) plaka veri setini egitim verisine cevirir.

Girdi: Roboflow'dan "YOLOv8/v5/v11" formatinda indirilip acilmis klasor:
    <set>/data.yaml
    <set>/train|valid|test/images/*.jpg
    <set>/train|valid|test/labels/*.txt   (her satir: sinif cx cy w h, 0-1 arasi)

Iki durum desteklenir (data.yaml'daki sinif adlarina bakilarak otomatik secilir):
  A) Sadece plaka kutusu (tek sinif "plate/plaka/..."): plakalar kesilir, yazisi programin tahminiyle
     ON ETIKETLENIR (durum bos/KONTROL ET) -> kullanici Excel'de dogrular.
  B) Karakterler ayri ayri isaretli (0-9, A-Z siniflari): plaka yazisi karakter kutularinin
     soldan saga (iki satirli plakada ustten alta) siralanmasiyla OTOMATIK cikarilir (durum=OK).

Cikti (fast-plate-ocr egitimine ve degerlendir.py --kirpinti moduna uygun):
    egitim_verisi/<set>/plakalar/<bolum>_<ad>_<n>.jpg
    egitim_verisi/<set>/etiketler.csv   (dosya;plaka;durum;tahmin_guveni;ulke;bolum;kaynak)

Kullanim:
    .venv\\Scripts\\python.exe veri_hazirla.py veri\\roboflow\\turkish-number-plates
"""
import argparse
import csv
import logging
import os
import re

import cv2
import numpy as np

from plaka_turu import temizle, tr_bicimle

KLASOR = os.path.dirname(os.path.abspath(__file__))
UZANTILAR = (".jpg", ".jpeg", ".png", ".bmp")
KARAKTERLER = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")
PLAKA_ADLARI = ("plate", "plaka", "license", "licence", "number", "lp", "car_plate")
BASLIK = ["dosya", "plaka", "durum", "tahmin_guveni", "ulke", "bolum", "kaynak"]


def sinif_adlari(yaml_yolu: str) -> list[str]:
    """data.yaml'dan sinif adlarini okur (names: [..] ya da names:\\n  0: x bicimleri)."""
    with open(yaml_yolu, encoding="utf-8") as f:
        metin = f.read()
    m = re.search(r"^names\s*:\s*\[(.*?)\]", metin, re.M | re.S)
    if m:
        return [s.strip().strip("'\"") for s in m.group(1).split(",") if s.strip()]
    m = re.search(r"^names\s*:\s*\n((?:[ \t]+.*\n?)+)", metin, re.M)
    if not m:
        return []
    adlar = {}
    for i, satir in enumerate(m.group(1).splitlines()):
        satir = satir.strip()
        if not satir:
            continue
        if satir.startswith("-"):
            adlar[i] = satir[1:].strip().strip("'\"")
        elif ":" in satir:
            k, v = satir.split(":", 1)
            adlar[int(k.strip())] = v.strip().strip("'\"")
    return [adlar[k] for k in sorted(adlar)]


def kutular(etiket_yolu: str, w: int, h: int):
    """[(sinif_id, x1, y1, x2, y2)] piksel cinsinden."""
    sonuc = []
    if not os.path.exists(etiket_yolu):
        return sonuc
    with open(etiket_yolu, encoding="utf-8") as f:
        for satir in f:
            p = satir.split()
            if len(p) < 5:
                continue
            c, cx, cy, bw, bh = int(p[0]), *map(float, p[1:5])
            if len(p) > 5:  # poligon (segmentasyon) etiketi: kutuya cevir
                xs, ys = list(map(float, p[1::2])), list(map(float, p[2::2]))
                cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
                bw, bh = max(xs) - min(xs), max(ys) - min(ys)
            sonuc.append((c, int((cx - bw / 2) * w), int((cy - bh / 2) * h),
                          int((cx + bw / 2) * w), int((cy + bh / 2) * h)))
    return sonuc


def karakterlerden_metin(karakterler):
    """[(harf, x1, y1, x2, y2)] -> plaka yazisi. Iki satirli plakada once ust satir okunur."""
    if not karakterler:
        return ""
    yukseklik = np.median([k[4] - k[2] for k in karakterler])
    merkezler = sorted(karakterler, key=lambda k: (k[2] + k[4]) / 2)
    satirlar, simdiki = [], [merkezler[0]]
    for k in merkezler[1:]:
        if (k[2] + k[4]) / 2 - (simdiki[-1][2] + simdiki[-1][4]) / 2 > yukseklik * 0.6:
            satirlar.append(simdiki)
            simdiki = [k]
        else:
            simdiki.append(k)
    satirlar.append(simdiki)
    return "".join("".join(k[0] for k in sorted(s, key=lambda k: k[1])) for s in satirlar)


def icinde(kutu, plaka, pay=0.15):
    cx, cy = (kutu[0] + kutu[2]) / 2, (kutu[1] + kutu[3]) / 2
    pw, ph = plaka[2] - plaka[0], plaka[3] - plaka[1]
    return (plaka[0] - pw * pay <= cx <= plaka[2] + pw * pay) and (plaka[1] - ph * pay <= cy <= plaka[3] + ph * pay)


def kirp(img, x1, y1, x2, y2, pay=0.06):
    h, w = img.shape[:2]
    px, py = int((x2 - x1) * pay), int((y2 - y1) * pay)
    return img[max(0, y1 - py):min(h, y2 + py), max(0, x1 - px):min(w, x2 + px)]


def main():
    ap = argparse.ArgumentParser(description="Roboflow YOLO setini egitim verisine cevir")
    ap.add_argument("set_klasoru")
    ap.add_argument("--on-etiket-yok", action="store_true", help="Sadece kes, programla on etiketleme yapma")
    a = ap.parse_args()

    yaml_yolu = os.path.join(a.set_klasoru, "data.yaml")
    if not os.path.exists(yaml_yolu):
        raise SystemExit(f"data.yaml bulunamadi: {yaml_yolu}\nRoboflow'dan 'YOLOv8' formatinda indirip acin.")
    adlar = sinif_adlari(yaml_yolu)
    kar_sinif = {i: n.upper() for i, n in enumerate(adlar) if n.upper() in KARAKTERLER}
    plaka_sinif = {i for i, n in enumerate(adlar) if any(k in n.lower() for k in PLAKA_ADLARI)}
    mod = "karakter" if len(kar_sinif) >= 20 else "plaka"
    print(f"Siniflar ({len(adlar)}): {', '.join(adlar[:40])}{' ...' if len(adlar) > 40 else ''}")
    print(f"Mod: {'KARAKTER etiketli -> plaka yazisi otomatik cikarilacak' if mod == 'karakter' else 'sadece PLAKA kutusu -> yazilar programla on etiketlenecek, sizin dogrulamaniz gerekecek'}")
    if mod == "plaka" and not plaka_sinif:
        plaka_sinif = set(range(len(adlar)))  # tek sinifli setlerde ad ne olursa olsun plaka say

    set_adi = os.path.basename(os.path.normpath(a.set_klasoru))
    cikti = os.path.join(KLASOR, "egitim_verisi", set_adi)
    plakalar_dir = os.path.join(cikti, "plakalar")
    os.makedirs(plakalar_dir, exist_ok=True)

    alpr = None
    if mod == "plaka" and not a.on_etiket_yok:
        logging.disable(logging.INFO)
        import plaka_oku as p
        alpr = p.ALPR(detector_model="yolo-v9-t-512-license-plate-end2end", ocr_model="cct-s-v2-global-model")

    satirlar, sayac = [], {"resim": 0, "plaka": 0, "bos": 0}
    for bolum in ("train", "valid", "test"):
        resim_dir = os.path.join(a.set_klasoru, bolum, "images")
        etiket_dir = os.path.join(a.set_klasoru, bolum, "labels")
        if not os.path.isdir(resim_dir):
            continue
        for ad in sorted(os.listdir(resim_dir)):
            if not ad.lower().endswith(UZANTILAR):
                continue
            img = cv2.imdecode(np.fromfile(os.path.join(resim_dir, ad), dtype=np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            sayac["resim"] += 1
            h, w = img.shape[:2]
            hepsi = kutular(os.path.join(etiket_dir, os.path.splitext(ad)[0] + ".txt"), w, h)
            plaka_kutulari = [k[1:] for k in hepsi if k[0] in plaka_sinif and k[0] not in kar_sinif]
            karakterler = [(kar_sinif[k[0]], *k[1:]) for k in hepsi if k[0] in kar_sinif]
            if mod == "karakter" and not plaka_kutulari and karakterler:
                # Plaka kutusu yok: karakterlerin kapsadigi alan tek plaka sayilir
                plaka_kutulari = [(min(k[1] for k in karakterler), min(k[2] for k in karakterler),
                                   max(k[3] for k in karakterler), max(k[4] for k in karakterler))]
            if not plaka_kutulari:
                sayac["bos"] += 1
                continue
            kok = re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(ad)[0])[:40]
            for n, pk in enumerate(plaka_kutulari):
                if pk[2] - pk[0] < 20 or pk[3] - pk[1] < 8:
                    continue
                parca = kirp(img, *pk)
                dosya = f"{bolum}_{kok}_{n}.jpg"
                ok, veri = cv2.imencode(".jpg", parca, [cv2.IMWRITE_JPEG_QUALITY, 95])
                if not ok:
                    continue
                veri.tofile(os.path.join(plakalar_dir, dosya))
                sayac["plaka"] += 1
                rel = f"plakalar/{dosya}"
                if mod == "karakter":
                    metin = karakterlerden_metin([k for k in karakterler if icinde(k[1:], pk)])
                    satirlar.append([rel, metin, "OK" if metin else "KONTROL ET (karakter yok)", "", "", bolum, "karakter_etiketi"])
                elif alpr is not None:
                    ham, guven, kompakt, ulke, _ = p.plaka_oku_parca(alpr, parca)
                    metin = kompakt or temizle(ham)
                    durum = "" if (kompakt and guven >= 0.95) else ("KONTROL ET" if metin else "KONTROL ET (okunamadi)")
                    satirlar.append([rel, tr_bicimle(metin), durum, f"{guven:.2f}", ulke or "", bolum, "program_tahmini"])
                else:
                    satirlar.append([rel, "", "KONTROL ET (etiketsiz)", "", "", bolum, "etiketsiz"])
            if sayac["resim"] % 50 == 0:
                print(f"  {sayac['resim']} resim islendi, {sayac['plaka']} plaka")

    satirlar.sort(key=lambda s: (not s[2].startswith("KONTROL"), s[0]))
    csv_yolu = os.path.join(cikti, "etiketler.csv")
    with open(csv_yolu, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(BASLIK)
        w.writerows(satirlar)
    kontrol = sum(1 for s in satirlar if s[2] != "OK")
    print(f"\n{sayac['resim']} resimden {sayac['plaka']} plaka kesildi ({sayac['bos']} resimde plaka etiketi yok).")
    print(f"Etiketler: {csv_yolu}")
    if kontrol:
        print(f"  {kontrol} satir dogrulama bekliyor (durum != OK). Excel'de acip plaka sutununu kesilmis resimle")
        print("  karsilastirin, duzeltin ve durum hucresine OK yazin.")
    print(f"Skor (egitimden ONCEKI model): .venv\\Scripts\\python.exe degerlendir.py {cikti} --kirpinti")


if __name__ == "__main__":
    main()
