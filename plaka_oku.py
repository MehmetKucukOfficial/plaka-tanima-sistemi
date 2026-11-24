"""Plaka okuma denemesi (ilk surum).

Kullanim:
  Kameradan canli:   .venv\\Scripts\\python.exe plaka_oku.py
  Bir resimden:      .venv\\Scripts\\python.exe plaka_oku.py --resim ornek.jpg

Canli modda kullanici adi ve sifre calisirken sorulur; koda yazilmaz.
Pencerede: q = cikis, s = anlik goruntuyu kaydet.
"""
import argparse
import getpass
import os
import re
import threading
import time
from collections import Counter, deque
from datetime import datetime
from urllib.parse import quote

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fast_alpr import ALPR  # noqa: E402

KAMERA_IP = "192.168.1.211"
AKIS = "stream0"  # stream0 = ana akis (3 MP), stream1 = dusuk cozunurluk
KAYIT_KLASORU = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kayitlar")

# Turk plakasi: il kodu 01-81, 1-3 harf, 2-5 rakam
TR_PLAKA = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])([A-Z]{1,3})([0-9]{2,5})$")
RAKAMA = {"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "T": "7"}
HARFE = {v: k for k, v in {"O": "0", "I": "1", "Z": "2", "S": "5", "B": "8", "G": "6"}.items()}


def duzelt(metin: str) -> str | None:
    """OCR metnini Turk plaka formatina uydurmaya calisir; uymuyorsa None."""
    t = re.sub(r"[^A-Z0-9]", "", metin.upper())
    if len(t) < 5:
        return None
    m = re.match(r"^(.{2})([A-Z0-9]*?)([A-Z0-9]{2,5})$", t)
    if not m:
        return None
    il = "".join(RAKAMA.get(c, c) for c in t[:2])
    govde = t[2:]
    # Harf kismi: bastaki rakam olmayan karakterler; karisik karakterleri pozisyona gore duzelt
    i = 0
    harfler = ""
    while i < len(govde) and i < 3 and (govde[i].isalpha() or (govde[i] in HARFE and i == 0)):
        harfler += HARFE.get(govde[i], govde[i])
        i += 1
    rakamlar = "".join(RAKAMA.get(c, c) for c in govde[i:])
    aday = il + harfler + rakamlar
    m = TR_PLAKA.match(aday)
    if not m:
        return None
    return f"{m.group(1)} {m.group(2)} {m.group(3)}"


def resim_yaz(yol: str, resim) -> bool:
    """cv2.imwrite Turkce karakterli yollarda calismadigi icin imencode + tofile."""
    ok, veri = cv2.imencode(os.path.splitext(yol)[1] or ".jpg", resim)
    if ok:
        veri.tofile(yol)
    return ok


def tahmin(alpr: ALPR, kare):
    """Tek seferde hem okur hem cizer. (isaretli_resim, [(ham, guven, tr_plaka)]) dondurur."""
    d = alpr.draw_predictions(kare)
    return d.image, donustur(d.results)


def donustur(sonuclar):
    cikti = []
    for r in sonuclar:
        if r.ocr is None or not r.ocr.text:
            continue
        guven = r.ocr.confidence
        if isinstance(guven, (list, tuple)):
            guven = sum(guven) / len(guven) if guven else 0.0
        cikti.append((r.ocr.text, float(guven or 0.0), duzelt(r.ocr.text)))
    return cikti


class SonKare:
    """Kameradan surekli okuyup sadece en son kareyi tutar (gecikme birikmesin)."""

    def __init__(self, url: str):
        self.cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.kare = None
        self.zaman = 0.0
        self.calisiyor = self.cap.isOpened()
        self.kilit = threading.Lock()
        threading.Thread(target=self._dongu, daemon=True).start()

    def _dongu(self):
        while self.calisiyor:
            ok, kare = self.cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            with self.kilit:
                self.kare, self.zaman = kare, time.time()

    def al(self):
        with self.kilit:
            return (None if self.kare is None else self.kare.copy()), self.zaman

    def kapat(self):
        self.calisiyor = False
        self.cap.release()


def resimden(alpr: ALPR, yol: str):
    kare = cv2.imdecode(np.fromfile(yol, dtype=np.uint8), cv2.IMREAD_COLOR)
    if kare is None:
        print(f"Resim acilamadi: {yol}")
        return
    t0 = time.time()
    cizili, sonuc = tahmin(alpr, kare)
    sure = (time.time() - t0) * 1000
    if not sonuc:
        print(f"Plaka bulunamadi ({sure:.0f} ms)")
    for ham, guven, tr in sonuc:
        print(f"Okunan: {ham:<12} guven: %{guven*100:.0f}  TR format: {tr or 'uymuyor'}  ({sure:.0f} ms)")
    cikis = os.path.splitext(yol)[0] + "_sonuc.jpg"
    resim_yaz(cikis, cizili)
    print(f"Isaretli resim kaydedildi: {cikis}")


def canli(alpr: ALPR):
    kullanici = input("Kamera kullanici adi: ").strip()
    sifre = getpass.getpass("Kamera sifresi (yazarken gorunmez): ")
    url = f"rtsp://{quote(kullanici, safe='')}:{quote(sifre, safe='')}@{KAMERA_IP}:554/{AKIS}"
    print("Kameraya baglaniliyor...")
    kamera = SonKare(url)
    if not kamera.calisiyor:
        print("Kameraya baglanilamadi. Kullanici adi/sifre veya kablo baglantisini kontrol edin.")
        return
    os.makedirs(KAYIT_KLASORU, exist_ok=True)
    oylar = deque(maxlen=7)  # son 7 gecerli okuma
    son_karar, son_karar_zamani = None, 0.0
    print("Hazir. Kameranin onune bir plaka tutun. Cikis icin pencerede q, kayit icin s.")
    while True:
        kare, zaman = kamera.al()
        if kare is None:
            time.sleep(0.05)
            continue
        t0 = time.time()
        cizili, sonuc = tahmin(alpr, kare)
        islem_ms = (time.time() - t0) * 1000
        for ham, guven, tr in sonuc:
            if tr and guven >= 0.5:
                oylar.append(tr)
        if oylar:
            plaka, adet = Counter(oylar).most_common(1)[0]
            if adet >= 3 and (plaka != son_karar or time.time() - son_karar_zamani > 10):
                son_karar, son_karar_zamani = plaka, time.time()
                print(f"[{datetime.now():%H:%M:%S}] PLAKA: {plaka}  ({adet}/{len(oylar)} okuma ayni, islem {islem_ms:.0f} ms)")
                resim_yaz(os.path.join(KAYIT_KLASORU, f"{datetime.now():%Y%m%d_%H%M%S}_{plaka.replace(' ', '')}.jpg"), kare)
        gecikme = (time.time() - zaman) * 1000
        cv2.putText(cizili, f"islem: {islem_ms:.0f} ms  toplam gecikme: {gecikme:.0f} ms", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)
        if son_karar:
            cv2.putText(cizili, f"Son plaka: {son_karar}", (20, 85), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
        h, w = cizili.shape[:2]
        olcek = min(1.0, 1280 / w)
        cv2.imshow("Plaka okuma - q: cikis, s: kaydet", cv2.resize(cizili, (int(w * olcek), int(h * olcek))))
        tus = cv2.waitKey(1) & 0xFF
        if tus == ord("q"):
            break
        if tus == ord("s"):
            yol = os.path.join(KAYIT_KLASORU, f"{datetime.now():%Y%m%d_%H%M%S}_anlik.jpg")
            resim_yaz(yol, kare)
            print(f"Kaydedildi: {yol}")
    kamera.kapat()
    cv2.destroyAllWindows()


def main():
    p = argparse.ArgumentParser(description="Plaka okuma denemesi")
    p.add_argument("--resim", help="Kamera yerine bu resimden oku")
    p.add_argument("--klasor", help="Bu klasordeki tum resimleri oku (ornek: test_resimleri)")
    a = p.parse_args()
    print("Modeller yukleniyor (ilk calistirmada indirilir)...")
    alpr = ALPR(detector_model="yolo-v9-t-512-license-plate-end2end", ocr_model="cct-s-v2-global-model")
    if a.klasor:
        for ad in sorted(os.listdir(a.klasor)):
            if ad.lower().endswith((".jpg", ".jpeg", ".png")) and "_sonuc" not in ad:
                print(f"\n--- {ad}")
                resimden(alpr, os.path.join(a.klasor, ad))
    elif a.resim:
        resimden(alpr, a.resim)
    else:
        canli(alpr)


if __name__ == "__main__":
    main()
