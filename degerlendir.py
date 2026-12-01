"""Plaka okuma dogruluk olcumu.

Etiketli bir resim klasorundeki her resmi okur, dogru plakayla karsilastirir ve skor raporu uretir.

Etiketleme (ikisinden biri):
  1) Dosya adi = dogru plaka:   34ABC123.jpg, 34ABC123_2.jpg, 34 ABC 123 (gece).jpg
  2) Klasorde etiketler.csv:     dosya;plaka   (ornek satir: train/IMG_001.jpg;34ABC123)
     Taslagini etiketle.py olusturur; varsa SADECE bu dosya kullanilir.

Kullanim:
  .venv\\Scripts\\python.exe degerlendir.py test_resimleri
  .venv\\Scripts\\python.exe degerlendir.py test_resimleri --hatalari-kaydet

Olculen skorlar:
  - Tespit orani      : resimlerin kacinda plaka bulundu
  - Tam dogruluk      : plakanin tum karakterleri dogru okunan resimlerin orani (asil skor)
  - Karakter dogrulugu: 1 - (duzeltme mesafesi / plaka uzunlugu); kismen dogru okumalari da olcer
  - Ortalama sure     : resim basina isleme suresi
Sonuclar: degerlendirme/rapor_<tarih>.md ve degerlendirme/sonuclar_<tarih>.csv
"""
import argparse
import csv
import logging
import os
import re
import time
from collections import defaultdict
from datetime import datetime

import cv2
import numpy as np

from plaka_turu import temizle, tr_bicimle, tr_gecerli, yabanci_gecerli

KLASOR = os.path.dirname(os.path.abspath(__file__))
UZANTILAR = (".jpg", ".jpeg", ".png", ".bmp")


def mesafe(a: str, b: str) -> int:
    """Levenshtein duzeltme mesafesi."""
    onceki = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        simdiki = [i]
        for j, cb in enumerate(b, 1):
            simdiki.append(min(onceki[j] + 1, simdiki[j - 1] + 1, onceki[j - 1] + (ca != cb)))
        onceki = simdiki
    return onceki[-1]


def karakter_dogrulugu(tahmin: str, dogru: str) -> float:
    if not dogru:
        return 0.0
    return max(0.0, 1.0 - mesafe(tahmin, dogru) / len(dogru))


def etiketleri_oku(klasor: str) -> dict:
    """{goreli_dosya_yolu: dogru_plaka}.

    etiketler.csv varsa SADECE o kullanilir (alt klasor yollari olabilir; plaka hucresi bos olanlar
    atlanir). Yoksa ust klasordeki dosya adlari etiket sayilir, ama sadece gercekten plakaya
    benziyorsa (Roboflow'un 'img_12_jpg.rf.ab.jpg' gibi adlari etiket sanilmasin).
    """
    etiketler = {}
    yol = os.path.join(klasor, "etiketler.csv")
    if os.path.exists(yol):
        with open(yol, encoding="utf-8-sig") as f:
            for satir in csv.reader(f, delimiter=";"):
                if len(satir) < 2 or satir[0].strip().lower() == "dosya":
                    continue
                plaka = temizle(satir[1])
                if plaka:
                    etiketler[satir[0].strip()] = plaka
        return etiketler
    for ad in os.listdir(klasor):
        if ad.lower().endswith(UZANTILAR) and "_sonuc" not in ad:
            kok = re.split(r"[_(]", os.path.splitext(ad)[0])[0]
            etiket = temizle(kok)
            if tr_gecerli(etiket) or yabanci_gecerli(etiket):
                etiketler[ad] = etiket
    return etiketler


def dogrulanmamis_etiketler(klasor: str) -> int:
    """etiketler.csv'de 'durum' sutunu OK olmayan (etiketle.py taslagi) satir sayisi."""
    yol = os.path.join(klasor, "etiketler.csv")
    if not os.path.exists(yol):
        return 0
    with open(yol, encoding="utf-8-sig") as f:
        satirlar = list(csv.DictReader(f, delimiter=";"))
    if not satirlar or "durum" not in satirlar[0]:
        return 0  # elle hazirlanmis basit dosya (dosya;plaka): dogrulanmis kabul edilir
    return sum(1 for s in satirlar if (s.get("durum") or "").strip().upper() != "OK")


def en_iyi_tahmin(tespitler):
    """Bir resimdeki tespitlerden en guvenilir okumayi secer: (metin, guven, ulke) ya da None."""
    adaylar = [(k is not None, g, k or temizle(h), u) for h, g, k, _, _, u, *_ in tespitler if h or k]
    if not adaylar:
        return None
    _, g, metin, ulke = max(adaylar)
    return metin, g, ulke


def main():
    ap = argparse.ArgumentParser(description="Plaka okuma dogruluk olcumu")
    ap.add_argument("klasor", nargs="?", default=os.path.join(KLASOR, "test_resimleri"))
    ap.add_argument("--hatalari-kaydet", action="store_true", help="Yanlis okunan resimleri isaretleyip kaydet")
    ap.add_argument("--dedektor", choices=["yerel", "roboflow", "ikisi"], default="yerel",
                    help="Plaka bulucu: yerel | roboflow (bulut) | ikisi (birlesim)")
    ap.add_argument("--kirpinti", action="store_true",
                    help="Resimler zaten kesilmis plaka (veri_hazirla.py ciktisi): plaka bulma atlanir, sadece okuma olculur")
    a = ap.parse_args()

    etiketler = etiketleri_oku(a.klasor)
    dogrulanmamis = dogrulanmamis_etiketler(a.klasor)
    if dogrulanmamis:
        print(f"UYARI: etiketler.csv'de {dogrulanmamis} satir henuz dogrulanmadi ('durum' sutunu OK degil).\n"
              "  Bu satirlardaki plaka programin kendi tahmini; skor GERCEKTEN YUKSEK cikar ve anlamsizdir.\n"
              "  Her satiri fotografla karsilastirip durum hucresine OK yazin.\n")
    if not etiketler:
        print(f"'{a.klasor}' icinde etiketli resim yok. Dosya adini dogru plaka yapin (34ABC123.jpg) "
              "ya da etiketler.csv ekleyin.")
        return

    logging.disable(logging.INFO)
    import plaka_oku as p  # model yukleme burada (yardim mesaji hizli acilsin diye)
    p.DEDEKTOR = a.dedektor
    if a.dedektor != "yerel":
        import roboflow_dedektor
        try:
            roboflow_dedektor._istemci_al()  # anahtar yoksa hemen, anlasilir bir mesajla dur
        except roboflow_dedektor.RoboflowHatasi as e:
            raise SystemExit(str(e))
        print(f"Plaka bulucu: {a.dedektor} (goruntuler Roboflow bulutuna gonderilir)")

    print(f"{len(etiketler)} etiketli resim bulundu. Model yukleniyor...")
    alpr = p.ALPR(detector_model="yolo-v9-t-512-license-plate-end2end", ocr_model="cct-s-v2-global-model")
    # Olcum: canli sistemdeki kalite filtreleri resimlerde de aynen uygulansin
    cikti_klasoru = os.path.join(KLASOR, "degerlendirme")
    os.makedirs(cikti_klasoru, exist_ok=True)
    damga = f"{datetime.now():%Y%m%d_%H%M%S}"

    satirlar, gruplar = [], defaultdict(lambda: {"n": 0, "tespit": 0, "tam": 0, "kar": 0.0})
    toplam_sure = 0.0
    for ad, dogru in sorted(etiketler.items()):
        yol = os.path.join(a.klasor, ad)
        kare = cv2.imdecode(np.fromfile(yol, dtype=np.uint8), cv2.IMREAD_COLOR)
        if kare is None:
            print(f"  ! acilamadi: {ad}")
            continue
        t0 = time.time()
        if a.kirpinti:
            ham, g, kom, ul, kes = p.plaka_oku_parca(alpr, kare)
            tespitler = [(ham, g, kom, (0, 0, kare.shape[1], kare.shape[0]), 0.0, ul, kes)] if (ham or kom) else []
        else:
            tespitler = p.tespit_et(alpr, kare)
        sure = time.time() - t0
        toplam_sure += sure
        sonuc = en_iyi_tahmin(tespitler)
        tahmin, guven, ulke = sonuc if sonuc else ("", 0.0, None)
        tam = tahmin == dogru
        kar = karakter_dogrulugu(tahmin, dogru)
        grup = "TR" if tr_gecerli(dogru) else "Yabanci"
        for g in (grup, "Toplam"):
            gruplar[g]["n"] += 1
            gruplar[g]["tespit"] += bool(tespitler)
            gruplar[g]["tam"] += tam
            gruplar[g]["kar"] += kar
        isaret = "OK " if tam else "XX "
        print(f"  {isaret} {ad:<32} dogru: {tr_bicimle(dogru):<12} okunan: {tr_bicimle(tahmin) or '-':<12} "
              f"%{guven*100:3.0f}  {ulke or ''}")
        satirlar.append([ad, dogru, tahmin, int(tam), f"{kar:.3f}", f"{guven:.3f}", ulke or "",
                         int(bool(tespitler)), f"{sure*1000:.0f}"])
        if a.hatalari_kaydet and not tam:
            for _, _, k, (x1, y1, x2, y2), *_ in tespitler:
                cv2.rectangle(kare, (x1, y1), (x2, y2), (0, 0, 255), 3)
            p.resim_yaz(os.path.join(cikti_klasoru, "hata_" + re.sub(r"[\\/:]", "_", os.path.splitext(ad)[0]) + ".jpg"), kare)

    n = gruplar["Toplam"]["n"]
    if not n:
        return
    with open(os.path.join(cikti_klasoru, f"sonuclar_{damga}.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["dosya", "dogru", "okunan", "tam_dogru", "karakter_dogrulugu", "guven", "ulke", "tespit", "sure_ms"])
        w.writerows(satirlar)

    rapor = [f"# Plaka okuma dogruluk raporu ({datetime.now():%Y-%m-%d %H:%M})", "",
             f"Veri: `{a.klasor}` ({n} resim). Ortalama sure: {toplam_sure / n * 1000:.0f} ms/resim.", "",
             "| Grup | Resim | Tespit orani | Tam dogruluk | Karakter dogrulugu |", "|---|---|---|---|---|"]
    print("\n=== SKOR ===")
    for g in ("Toplam", "TR", "Yabanci"):
        s = gruplar.get(g)
        if not s or not s["n"]:
            continue
        satir = (f"| {g} | {s['n']} | %{s['tespit']/s['n']*100:.1f} | %{s['tam']/s['n']*100:.1f} | "
                 f"%{s['kar']/s['n']*100:.1f} |")
        rapor.append(satir)
        print(f"{g:<8} resim: {s['n']:<4} tespit: %{s['tespit']/s['n']*100:5.1f}   "
              f"TAM DOGRULUK: %{s['tam']/s['n']*100:5.1f}   karakter: %{s['kar']/s['n']*100:5.1f}")
    hatalar = [s for s in satirlar if s[3] == 0]
    if hatalar:
        rapor += ["", "## Yanlis okunanlar", "", "| Dosya | Dogru | Okunan | Guven |", "|---|---|---|---|"]
        rapor += [f"| {s[0]} | {tr_bicimle(s[1])} | {tr_bicimle(s[2]) or '-'} | {float(s[5])*100:.0f}% |" for s in hatalar]
    rapor_yolu = os.path.join(cikti_klasoru, f"rapor_{damga}.md")
    with open(rapor_yolu, "w", encoding="utf-8") as f:
        f.write("\n".join(rapor) + "\n")
    print(f"\nRapor: {rapor_yolu}")
    print(f"Ortalama sure: {toplam_sure / n * 1000:.0f} ms/resim")


if __name__ == "__main__":
    main()
