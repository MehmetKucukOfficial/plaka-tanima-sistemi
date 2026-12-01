"""Plaka okuma (takipli surum).

Kullanim:
  Kameradan canli:   .venv\\Scripts\\python.exe plaka_oku.py
  Bir resimden:      .venv\\Scripts\\python.exe plaka_oku.py --resim ornek.jpg
  Bir klasorden:     .venv\\Scripts\\python.exe plaka_oku.py --klasor test_resimleri

Canli modda kullanici adi ve sifre calisirken sorulur; koda yazilmaz.
Her plaka kameranin onunde kaldigi surece takip edilir (takip.py); o surede gelen tum okumalar
harf harf oylanir ve arac basina TEK kayit yapilir:
  - kayitlar/<tarih>_<plaka>.jpg : plakanin en net okunan anindaki kirpilmis goruntusu
  - kayitlar/gecisler.csv        : zaman, plaka, okuma sayisi, uyum orani, guven, dosya
Pencerede q = cikis.
"""
import argparse
import csv
import getpass
import logging
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from urllib.parse import quote

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fast_alpr import ALPR  # noqa: E402

from bariyer import Bariyer  # noqa: E402
from izinli import IzinliListe  # noqa: E402
from plaka_turu import bicimle, gecerli, mavi_serit_orani, sinifla, tr_duzelt  # noqa: E402
from role import RoleKarti  # noqa: E402
from canli_yayin import CanliYayin  # noqa: E402
from takip import Takipci  # noqa: E402

KAMERA_IP = "192.168.1.211"
AKIS = "stream0"  # stream0 = ana akis (3 MP), stream1 = dusuk cozunurluk
KLASOR = os.path.dirname(os.path.abspath(__file__))
KAYIT_KLASORU = os.path.join(KLASOR, "kayitlar")
CSV_DOSYASI = os.path.join(KAYIT_KLASORU, "gecisler.csv")
ONIZLEME_KLASORU = os.path.join(KLASOR, "onizleme")  # son isaretli kare (Claude'un yorumlamasi icin)
ONIZLEME_ARALIGI = 3.0  # sn
CANLI_YAYIN_PORTU = 8081  # panelin canli goruntusu (sadece bu bilgisayar)
CANLI_YAYIN_FPS = 10

# Bariyer (role karti): izinli plaka okununca CH1'e darbe
ROLE_IP = "192.168.1.200"
BARIYER_KANAL = 1
BARIYER_DARBE_MS = 1000
IZINLI_DOSYASI = os.path.join(KLASOR, "izinli_plakalar.csv")

ISLEM_ARALIGI = 0.08   # sn: en fazla ~12 kare/sn islenir (islemciyi bosuna yormaz)
MIN_OKUMA_GUVENI = 0.6  # bu guvenin altindaki OCR okumalari oylamaya katilmaz (kutu yine takip edilir)
KESIN_OKUMA_GUVENI = 0.97  # iki bagimsiz okuma bu guvenle ayni sonucu verirse tek karede karar verilir
DEDEKTOR = "yerel"  # plaka bulucu: yerel | roboflow (bulut, istege bagli) | ikisi. Canli modda daima yerel.
PARCA_IZGARA = 2       # plaka bulma: tum kare + 2x2 parca (uzaktaki kucuk plakalar icin). 0 = kapali
MIN_PLAKA_GENISLIK = 60  # px: daha kucuk gorunen plaka okunmaz (harfler secilemez), sadece takip edilir
# Laplace varyansi (64 px'e olcekli): sadece asiri bulaniklari eler. Olcumde netlik iyi/kotu okumayi
# ayirt etmedi (hafif bulanik 180-460 dogru okundu, gercek copler 68-807); asil eleme guven esigiyle yapilir.
MIN_NETLIK = 100.0

# TR / yabanci plaka kurallari, mavi serit ve ulke tahmini: plaka_turu.py
kompakt_duzelt = tr_duzelt  # geriye donuk uyumluluk (eski testler/simulasyon)


def resim_yaz(yol: str, resim, kalite: int = 90) -> bool:
    """cv2.imwrite Turkce karakterli yollarda calismadigi icin imencode + tofile."""
    ok, veri = cv2.imencode(os.path.splitext(yol)[1] or ".jpg", resim, [cv2.IMWRITE_JPEG_QUALITY, kalite])
    if ok:
        veri.tofile(yol)
    return ok


def plaka_kirp(kare, kutu, pay=0.15):
    """Plaka bolgesini kenarlarda biraz pay birakarak kirpar (kopya dondurur)."""
    x1, y1, x2, y2 = kutu
    px, py = int((x2 - x1) * pay), int((y2 - y1) * pay)
    h, w = kare.shape[:2]
    return kare[max(0, y1 - py):min(h, y2 + py), max(0, x1 - px):min(w, x2 + px)].copy()


_CLAHE = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 8))


def netlik(parca) -> float:
    """Laplace varyansi (64 px yukseklige olceklenmis): dusukse goruntu bulanik."""
    gri = cv2.cvtColor(parca, cv2.COLOR_BGR2GRAY)
    olcek = 64.0 / max(1, gri.shape[0])
    gri = cv2.resize(gri, None, fx=olcek, fy=olcek, interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(gri, cv2.CV_64F).var())


def iyilestir(parca):
    """Parlamayi bastirir ve yerel kontrasti artirir (CLAHE). Renkli BGR dondurur."""
    gri = cv2.cvtColor(parca, cv2.COLOR_BGR2GRAY)
    patlamis = float((gri >= 245).mean())
    if patlamis > 0.15 or gri.mean() > 185:
        # Asiri pozlanmis: gamma ile parlak bolgeleri koyulastir
        tablo = (np.linspace(0, 1, 256) ** 2.2 * 255).astype(np.uint8)
        gri = cv2.LUT(gri, tablo)
    elif gri.mean() < 70:
        tablo = (np.linspace(0, 1, 256) ** 0.6 * 255).astype(np.uint8)
        gri = cv2.LUT(gri, tablo)
    gri = _CLAHE.apply(gri)
    return cv2.cvtColor(gri, cv2.COLOR_GRAY2BGR)


def _ocr(alpr: ALPR, parca):
    """(metin, ortalama_guven, ulke, ulke_guveni) dondurur."""
    r = alpr.ocr.predict(parca)
    if r is None or not r.text:
        return "", 0.0, None, None
    g = r.confidence
    if isinstance(g, (list, tuple)):
        g = sum(g) / len(g) if g else 0.0
    return r.text, float(g or 0.0), r.region, r.region_confidence


def plaka_oku_parca(alpr: ALPR, parca):
    """Kirpilmis plakayi orijinal + iyilestirilmis haliyle okur, TR/yabanci olarak siniflar.

    (ham, guven, kompakt|None, ulke|None) dondurur. Ulke tahmini ve mavi serit renkli orijinalden alinir
    (iyilestirilmis goruntu gri oldugu icin renk bilgisi tasimaz).
    """
    mavi = mavi_serit_orani(parca)
    ham0, g0, ulke, ulke_g = _ocr(alpr, parca)
    ham1, g1, _, _ = _ocr(alpr, iyilestir(parca))
    adaylar = []
    for ham, g in ((ham0, g0), (ham1, g1)):
        tur, kompakt, ulke_adi = sinifla(ham, g, ulke, ulke_g, mavi)
        adaylar.append((tur is not None, g, ham, kompakt, ulke_adi if tur else ulke))
    _, guven, ham, kompakt, ulke_adi = max(adaylar)  # once sinifa giren, sonra en guvenli
    # Kesin okuma: orijinal ve iyilestirilmis goruntu (iki bagimsiz okuma) ayni plakayi cok yuksek
    # guvenle veriyorsa, takipci baska kare beklemeden hemen karar verir.
    kesin = (kompakt is not None and adaylar[0][3] == adaylar[1][3] == kompakt
             and min(g0, g1) >= KESIN_OKUMA_GUVENI)
    return ham, guven, kompakt, ulke_adi, kesin


def _iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    k = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - k
    return k / u if u > 0 else 0.0


def plaka_kutulari(alpr: ALPR, kare, parca=None, ilgi=()):
    """Plaka kutularini bulur: tum kare + parca(lar) + ilgi alanlari.

    Plaka bulucu goruntuyu kucultup (512 px) baktigi icin uzaktaki kucuk plakalar kaybolur; parcalar
    ayri ayri tarandiginda ayni plaka bulucuya kat kat buyuk gorunur.
      parca=None -> tum parcalar taranir (resim/olcum modu; yavas ama eksiksiz)
      parca=i    -> sadece i. parca (canli mod: her karede bir parca, sirayla; hizli)
      ilgi       -> onceki karede bulunan plakalarin cevresi buyutulerek taranir (bulunan uzak plaka
                    her karede okunmaya devam eder)
    Ayni plakanin birden fazla taramadan gelen kutulari birlestirilir (en guvenlisi kalir).
    """
    h, w = kare.shape[:2]
    adaylar = []
    if DEDEKTOR in ("roboflow", "ikisi"):
        import roboflow_dedektor  # bulut: goruntu Roboflow'a gider (bkz. roboflow_dedektor.py)
        adaylar += [(1.0, k) for k in roboflow_dedektor.plaka_kutulari(kare)]
        if DEDEKTOR == "roboflow":
            return [k for _, k in adaylar]

    def ekle(x0, y0, x1, y1):
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(w, int(x1)), min(h, int(y1))
        if x1 - x0 < 32 or y1 - y0 < 32:
            return
        for d in alpr.detector.predict(kare[y0:y1, x0:x1]):
            b = d.bounding_box
            adaylar.append((float(d.confidence), (max(0, int(b.x1) + x0), max(0, int(b.y1) + y0),
                                                   min(w, int(b.x2) + x0), min(h, int(b.y2) + y0))))

    ekle(0, 0, w, h)
    n = PARCA_IZGARA
    if n >= 2:
        pw, ph = w / n * 1.25, h / n * 1.25  # %25 ortusme: sinirdaki plaka bolunmesin
        parcalar = [(min(max(0, i * w / n - (pw - w / n) / 2), w - pw), min(max(0, j * h / n - (ph - h / n) / 2), h - ph))
                    for j in range(n) for i in range(n)]
        for x0, y0 in (parcalar if parca is None else [parcalar[parca % len(parcalar)]]):
            ekle(x0, y0, x0 + pw, y0 + ph)
    for x1, y1, x2, y2 in ilgi:
        # Plakanin ~4 kati genislikte, 16:9 bir cevre (en az 480x270): bulucuya buyuk gorunur
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        gw = max(480, (x2 - x1) * 4)
        gh = gw * 9 / 16
        ekle(cx - gw / 2, cy - gh / 2, cx + gw / 2, cy + gh / 2)
    secilen = []
    for guven, kutu in sorted(adaylar, reverse=True):
        if all(_iou(kutu, k) < 0.3 for k in secilen):
            secilen.append(kutu)
    return secilen


def tespit_et(alpr: ALPR, kare, parca=None, ilgi=()):
    """[(ham_metin, guven, kompakt|None, kutu, netlik, ulke, kesin)] dondurur.

    Plaka kutulari her zaman doner (takip icin); OCR yalnizca yeterince buyuk ve net plakalarda yapilir.
    parca/ilgi: bkz. plaka_kutulari.
    """
    cikti = []
    for kutu in plaka_kutulari(alpr, kare, parca, ilgi):
        x1, y1, x2, y2 = kutu
        if x2 - x1 < 4 or y2 - y1 < 4:
            continue
        parca = kare[y1:y2, x1:x2]
        net = netlik(parca)
        if (x2 - x1) < MIN_PLAKA_GENISLIK or net < MIN_NETLIK:
            cikti.append(("", 0.0, None, kutu, net, None, False))  # takip edilir ama oylanmaz
            continue
        ham, guven, kompakt, ulke, kesin = plaka_oku_parca(alpr, parca)
        cikti.append((ham, guven, kompakt, kutu, net, ulke, kesin))
    return cikti


class SonKare:
    """Kameradan surekli okuyup sadece en son kareyi tutar; baglanti koparsa yeniden baglanir."""

    def __init__(self, url: str):
        self.url = url
        self.cap = self._ac()
        self.kare = None
        self.zaman = 0.0
        self.calisiyor = self.cap.isOpened()
        self.kilit = threading.Lock()
        threading.Thread(target=self._dongu, daemon=True).start()

    def _ac(self):
        cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _yeniden_baglan(self):
        print(f"[{datetime.now():%H:%M:%S}] Kamera baglantisi koptu, yeniden baglaniliyor...")
        try:
            self.cap.release()
        except Exception:
            pass
        while self.calisiyor:
            time.sleep(1)
            self.cap = self._ac()
            if self.cap.isOpened():
                print(f"[{datetime.now():%H:%M:%S}] Kamera yeniden baglandi.")
                return

    def _dongu(self):
        hata = 0
        while self.calisiyor:
            try:
                ok, kare = self.cap.read()
            except cv2.error:
                ok, kare = False, None
            if not ok:
                hata += 1
                if hata >= 20:  # ~1 sn boyunca goruntu gelmezse yeniden baglan
                    self._yeniden_baglan()
                    hata = 0
                else:
                    time.sleep(0.05)
                continue
            hata = 0
            with self.kilit:
                self.kare, self.zaman = kare, time.time()

    def al(self):
        with self.kilit:
            return self.kare, self.zaman

    def kapat(self):
        self.calisiyor = False
        self.cap.release()


CSV_BASLIK = ["plaka", "tarih", "saat", "ulke", "bariyer", "okuma_sayisi", "uyum_orani", "ortalama_guven", "olay", "dosya"]


def kayit_dosya_adi(kompakt: str, zaman: datetime) -> str:
    """Kayit adi: plaka + tarih + saat (ornek: 34ABC123_2026-11-25_16-10-05.jpg)."""
    return f"{kompakt}_{zaman:%Y-%m-%d_%H-%M-%S}.jpg"


_ESKI_AD = re.compile(r"^(\d{8})_(\d{6})_([A-Z0-9]+)\.jpg$")  # 20261125_160322_34ABC123.jpg


def kayitlari_yeni_duzene_cevir():
    """Eski duzendeki kayitlari (tarih_plaka.jpg, eski CSV basliklari) plaka + tarih duzenine cevirir.

    Tekrar calistirilmasi zararsizdir: yeni duzendeki dosyalara dokunmaz.
    """
    if not os.path.isdir(KAYIT_KLASORU):
        return
    ad_haritasi = {}
    for ad in os.listdir(KAYIT_KLASORU):
        m = _ESKI_AD.match(ad)
        if not m:
            continue
        zaman = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        yeni = kayit_dosya_adi(m.group(3), zaman)
        hedef = os.path.join(KAYIT_KLASORU, yeni)
        if not os.path.exists(hedef):
            os.replace(os.path.join(KAYIT_KLASORU, ad), hedef)
            ad_haritasi[ad] = yeni

    # Tum CSV'leri (eski bicimler dahil) tek, yeni bicimli gecisler.csv'de birlestir
    csvler = sorted(f for f in os.listdir(KAYIT_KLASORU) if f.startswith("gecisler") and f.endswith(".csv"))
    satirlar, degisti = {}, False
    for ad in csvler:
        yol = os.path.join(KAYIT_KLASORU, ad)
        with open(yol, encoding="utf-8-sig") as f:
            okuyucu = list(csv.reader(f, delimiter=";"))
        if not okuyucu:
            continue
        baslik, veri = okuyucu[0], okuyucu[1:]
        if baslik == CSV_BASLIK and ad == "gecisler.csv" and not ad_haritasi:
            for s in veri:
                satirlar[(s[0], s[1], s[2])] = s
            continue
        degisti = True
        for s in veri:
            d = dict(zip(baslik, s))
            if "zaman" in d:
                tarih, _, saat = d["zaman"].partition(" ")
            else:
                tarih, saat = d.get("tarih", ""), d.get("saat", "")
            dosya = ad_haritasi.get(d.get("dosya", ""), d.get("dosya", ""))
            degerler = dict(d, tarih=tarih, saat=saat, dosya=dosya)
            yeni = [degerler.get(sutun, "") for sutun in CSV_BASLIK]  # eksik sutunlar bos kalir
            satirlar[(yeni[0], yeni[1], yeni[2])] = yeni
    if not degisti:
        return
    gecici = CSV_DOSYASI + ".yeni"
    with open(gecici, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(CSV_BASLIK)
        w.writerows(sorted(satirlar.values(), key=lambda s: (s[1], s[2])))
    for ad in csvler:
        os.remove(os.path.join(KAYIT_KLASORU, ad))
    os.replace(gecici, CSV_DOSYASI)
    print(f"Kayitlar plaka + tarih duzenine cevrildi ({len(ad_haritasi)} resim, {len(satirlar)} gecis).")


def csv_yaz(satir):
    if os.path.exists(CSV_DOSYASI):
        with open(CSV_DOSYASI, encoding="utf-8-sig") as f:
            baslik = f.readline().strip().split(";")
        if baslik != CSV_BASLIK:  # eski bicimdeki dosyayi kenara al
            os.replace(CSV_DOSYASI, CSV_DOSYASI.replace(".csv", f"_eski_{datetime.now():%Y%m%d%H%M%S}.csv"))
    yeni = not os.path.exists(CSV_DOSYASI)
    with open(CSV_DOSYASI, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if yeni:
            w.writerow(CSV_BASLIK)
        w.writerow(satir)


BARIYER_YAZI = {"ACILDI": ">> BARIYER ACILDI", "IZINLI_TEST": ">> izinli (test modu, acilmadi)",
                "IZINLI_ACILMADI": ">> izinli", "IZINSIZ": "XX IZINSIZ", "HATA": "!! BARIYER HATASI"}


def olay_isle(tur, iz, kompakt, bilgi, bariyer=None):
    adet, uyum, ort = bilgi
    # Once bariyer (gecikme olmasin), sonra kayit
    durum, aciklama = bariyer.karar(tur, iz.id, kompakt) if bariyer else ("", "")
    iz.bariyer = durum
    plaka = bicimle(kompakt)
    simdi = datetime.now()
    dosya = ""
    parca = iz.en_iyi_parca(kompakt)
    if parca is not None and parca.size:
        dosya = kayit_dosya_adi(kompakt, simdi)
        resim_yaz(os.path.join(KAYIT_KLASORU, dosya), parca)
    ulke = iz.ulke() or ""
    ek = {"karar": "", "duzeltme": "  (duzeltildi)", "kapanis": "  (az okuma)"}[tur]
    ulke_ek = "" if ulke in ("", "Turkiye") else f"  [{ulke}]"
    bariyer_ek = f"   {BARIYER_YAZI.get(durum, durum)}: {aciklama}" if durum else ""
    print(f"[{simdi:%H:%M:%S}] PLAKA: {plaka}{ulke_ek}{ek}{bariyer_ek}")
    csv_yaz([plaka, f"{simdi:%Y-%m-%d}", f"{simdi:%H:%M:%S}", ulke, durum, adet, f"{uyum:.2f}", f"{ort:.2f}", tur, dosya])


def _yazi(img, metin, org, renk, boyut=0.7):
    cv2.putText(img, metin, org, cv2.FONT_HERSHEY_SIMPLEX, boyut, (0, 0, 0), 4)
    cv2.putText(img, metin, org, cv2.FONT_HERSHEY_SIMPLEX, boyut, renk, 2)


def ciz(kare, izler, tespitler, islem_ms, gecikme_ms, genislik=1280):
    """Kareyi ekran boyutuna kucultup uzerine izleri ve son tespitlerin kalite bilgisini cizer."""
    h, w = kare.shape[:2]
    o = min(1.0, genislik / w)
    img = cv2.resize(kare, (int(w * o), int(h * o))) if o < 1.0 else kare.copy()
    for iz in izler:
        x1, y1, x2, y2 = (int(v * o) for v in iz.kutu)
        renk = (0, 200, 0) if iz.karar else (0, 200, 255)
        if getattr(iz, "bariyer", "") in ("IZINSIZ", "HATA"):
            renk = (0, 0, 255)
        cv2.rectangle(img, (x1, y1), (x2, y2), renk, 2)
        sonuc = iz.oyla(gecerli)
        etiket = bicimle(iz.karar) if iz.karar else (f"{bicimle(sonuc[0])}?" if sonuc else "...")
        _yazi(img, f"{etiket}  ({len(iz.okumalar)})", (x1, max(20, y1 - 8)), renk)
    for ham, guven, kompakt, kutu, net, _ulke, _kesin in tespitler:
        x1, y1, x2, y2 = (int(v * o) for v in kutu)
        gen = kutu[2] - kutu[0]
        iyi = gen >= MIN_PLAKA_GENISLIK and net >= MIN_NETLIK
        _yazi(img, f"{gen}px net:{net:.0f} %{guven*100:.0f}", (x1, y2 + 20),
              (0, 255, 0) if iyi else (0, 0, 255), 0.55)
    _yazi(img, f"islem: {islem_ms:.0f} ms  gecikme: {gecikme_ms:.0f} ms", (15, 30), (0, 255, 255))
    return img


def onizleme_kaydet(img):
    """Claude'un yorumlayabilmesi icin son isaretli kareyi diske yazar (sadece yerel, git'e girmez)."""
    os.makedirs(ONIZLEME_KLASORU, exist_ok=True)
    gecici = os.path.join(ONIZLEME_KLASORU, "son_kare_yaziliyor.jpg")
    hedef = os.path.join(ONIZLEME_KLASORU, "son_kare.jpg")
    if resim_yaz(gecici, img, 85):
        os.replace(gecici, hedef)


ENV_KULLANICI, ENV_SIFRE = "PLAKA_KAMERA_KULLANICI", "PLAKA_KAMERA_SIFRE"
ENV_BARIYER_KAPALI = "PLAKA_BARIYER_KAPALI"
ENV_DURDUR_STDIN = "PLAKA_DURDUR_STDIN"
CIKIS_NORMAL, CIKIS_BAGLANAMADI = 0, 3


def bekci():
    """Sifreyi bir kez sorar, okuma programini alt surec olarak calistirir; cokerse yeniden baslatir.

    Sifre diske yazilmaz; sadece alt surecin ortam degiskeninde (bellekte) tutulur.
    """
    kullanici = input("Kamera kullanici adi: ").strip()
    sifre = getpass.getpass("Kamera sifresi (yazarken gorunmez): ")
    ortam = dict(os.environ, **{ENV_KULLANICI: kullanici, ENV_SIFRE: sifre})
    komut = [sys.executable, os.path.abspath(__file__), "--alt-surec"]
    yeniden = 0
    while True:
        try:
            kod = subprocess.call(komut, env=ortam, cwd=KLASOR)
        except KeyboardInterrupt:
            break
        if kod in (CIKIS_NORMAL, CIKIS_BAGLANAMADI):
            break
        yeniden += 1
        print(f"[{datetime.now():%H:%M:%S}] Program beklenmedik sekilde kapandi (kod {kod}). "
              f"Yeniden baslatiliyor... ({yeniden}. kez)")
        time.sleep(2)


def son_kayitlari_yukle(takipci: Takipci):
    """Yeniden baslatmada ayni plakanin tekrar kaydedilmemesi icin CSV'deki son gecisleri yukler."""
    if not os.path.exists(CSV_DOSYASI):
        return
    try:
        with open(CSV_DOSYASI, encoding="utf-8-sig") as f:
            satirlar = list(csv.reader(f, delimiter=";"))[1:][-50:]
    except OSError:
        return
    for satir in satirlar:  # takipcinin zamani da time.time() (duvar saati) oldugu icin dogrudan kullanilir
        try:
            t = datetime.strptime(f"{satir[1]} {satir[2]}", "%Y-%m-%d %H:%M:%S").timestamp()
        except (ValueError, IndexError):
            continue
        takipci.son_kayit[satir[0].replace(" ", "")] = t


def bariyer_kur(aktif: bool = True):
    """Izinli listeyi ve role kartini hazirlar; durumu ekrana yazar."""
    liste = IzinliListe(IZINLI_DOSYASI)
    role = RoleKarti(ROLE_IP)
    if not aktif:
        print(f"Bariyer: TEST MODU (role tetiklenmez). Izinli plaka: {len(liste)}")
        return Bariyer(None, liste, BARIYER_KANAL, BARIYER_DARBE_MS, aktif=False)
    if role.baglanti_var_mi():
        print(f"Bariyer: role karti {ROLE_IP} bagli, CH{BARIYER_KANAL} {BARIYER_DARBE_MS} ms. Izinli plaka: {len(liste)}")
    else:
        print(f"UYARI: role kartina ({ROLE_IP}) ulasilamadi: {role.son_hata}. Plaka okuma devam eder; "
              "bariyer acilamazsa kayda HATA yazilir.")
    if not len(liste):
        print(f"  Not: izinli liste bos. Plakalari {os.path.basename(IZINLI_DOSYASI)} dosyasina ekleyin "
              "(Excel'de acilir; program calisirken degisiklik otomatik okunur).")
    return Bariyer(role, liste, BARIYER_KANAL, BARIYER_DARBE_MS, aktif=True)


def canli(alpr: ALPR, pencere: bool = True):
    """Canli okuma. pencere=False: ekran penceresi acilmaz (yonetim paneli calistirir, goruntu panelde).

    PLAKA_DURDUR_STDIN=1 ise standart giris kapaninca (panelin 'Durdur' dugmesi ya da panel kapanmasi)
    dongu duzgunce biter: acik izler kaydedilir, role kapatilir.
    """
    durdur = threading.Event()
    if os.environ.get(ENV_DURDUR_STDIN):
        def _stdin_bekle():
            try:
                sys.stdin.read()
            finally:
                durdur.set()
        threading.Thread(target=_stdin_bekle, daemon=True).start()

    def cikis_istendi(bekle_ms: int) -> bool:
        if pencere:
            return (cv2.waitKey(bekle_ms) & 0xFF) == ord("q") or durdur.is_set()
        time.sleep(bekle_ms / 1000)
        return durdur.is_set()

    kullanici, sifre = os.environ.get(ENV_KULLANICI, ""), os.environ.get(ENV_SIFRE, "")
    url = f"rtsp://{quote(kullanici, safe='')}:{quote(sifre, safe='')}@{KAMERA_IP}:554/{AKIS}"
    print("Kameraya baglaniliyor...")
    kamera = SonKare(url)
    if not kamera.calisiyor:
        print("Kameraya baglanilamadi. Kullanici adi/sifre veya kablo baglantisini kontrol edin.")
        sys.exit(CIKIS_BAGLANAMADI)
    os.makedirs(KAYIT_KLASORU, exist_ok=True)
    kayitlari_yeni_duzene_cevir()
    takipci = Takipci(gecerli)
    son_kayitlari_yukle(takipci)
    bariyer = bariyer_kur(aktif=not os.environ.get(ENV_BARIYER_KAPALI))
    yayin = CanliYayin(CANLI_YAYIN_PORTU, CANLI_YAYIN_FPS)
    if yayin.baslat():
        print(f"Canli goruntu: http://127.0.0.1:{CANLI_YAYIN_PORTU}/canli.mjpg (yonetim panelinde gorunur)")
    son_gosterilen, son_islem_zamani, son_onizleme, islem_ms = 0.0, 0.0, 0.0, 0.0
    parca_sirasi = 0  # canli modda her karede bir parca, sirayla
    tespitler = []
    pencere_adi = "Plaka okuma - q: cikis"
    print("Hazir. Okunan plakalar asagida listelenir; kayitlar/ klasorune ve gecisler.csv'ye yazilir. Cikis: pencerede q")
    try:
        while True:
            kare, zaman = kamera.al()
            if kare is None or zaman == son_gosterilen:
                if cikis_istendi(5):
                    break
                continue
            son_gosterilen = zaman
            simdi = time.time()

            # Plaka okuma belirli araliklarla yapilir; goruntu ise her yeni karede guncellenir (akici)
            if simdi - son_islem_zamani >= ISLEM_ARALIGI:
                son_islem_zamani = simdi
                kare = kare.copy()
                t0 = time.time()
                ilgi = [iz.kutu for iz in takipci.izler]  # bulunan plakalarin cevresi her karede
                tespitler = tespit_et(alpr, kare, parca=parca_sirasi, ilgi=ilgi)
                parca_sirasi += 1
                islem_ms = (time.time() - t0) * 1000
                girdi = []
                for ham, guven, kompakt, kutu, net, ulke, kesin in tespitler:
                    oy = kompakt if (kompakt and guven >= MIN_OKUMA_GUVENI) else None
                    girdi.append((oy, guven, kutu, plaka_kirp(kare, kutu) if oy else None, ulke, kesin and bool(oy)))
                for olay in takipci.guncelle(girdi, zaman):
                    olay_isle(*olay, bariyer=bariyer)

            goster = ciz(kare, takipci.izler, tespitler, islem_ms, (time.time() - zaman) * 1000)
            if pencere:
                cv2.imshow(pencere_adi, goster)
            if yayin.gerekli_mi():  # panel icin canli goruntu (~10 kare/sn)
                ok, jpg = cv2.imencode(".jpg", goster, [cv2.IMWRITE_JPEG_QUALITY, 75])
                if ok:
                    yayin.guncelle(jpg.tobytes())
            if simdi - son_onizleme >= ONIZLEME_ARALIGI:
                son_onizleme = simdi
                onizleme_kaydet(goster)
            if cikis_istendi(1):
                break
    except KeyboardInterrupt:
        pass
    finally:
        # Kapanirken acik izleri de degerlendir
        for olay in takipci.guncelle([], time.time() + 3600):
            olay_isle(*olay, bariyer=bariyer)
        if bariyer.role is not None:
            bariyer.role.kapat(BARIYER_KANAL)  # cikista bariyer rolesi acik kalmasin
        yayin.durdur()
        kamera.kapat()
        if pencere:
            cv2.destroyAllWindows()
        print("Plaka okuma durduruldu.")


def resimden(alpr: ALPR, yol: str):
    kare = cv2.imdecode(np.fromfile(yol, dtype=np.uint8), cv2.IMREAD_COLOR)
    if kare is None:
        print(f"Resim acilamadi: {yol}")
        return
    t0 = time.time()
    tespitler = tespit_et(alpr, kare)
    sure = (time.time() - t0) * 1000
    if not tespitler:
        print(f"Plaka bulunamadi ({sure:.0f} ms)")
    for ham, guven, kompakt, kutu, net, ulke, kesin in tespitler:
        print(f"  plaka genisligi: {kutu[2]-kutu[0]} px, netlik: {net:.0f}")
        print(f"Okunan: {ham or '-':<12} guven: %{guven*100:.0f}  plaka: {bicimle(kompakt) if kompakt else 'gecersiz'}  ulke: {ulke or '-'}  ({sure:.0f} ms)")
        x1, y1, x2, y2 = kutu
        cv2.rectangle(kare, (x1, y1), (x2, y2), (0, 200, 0), 3)
        cv2.putText(kare, bicimle(kompakt) if kompakt else ham, (x1, max(30, y1 - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 0), 2)
    cikis = os.path.splitext(yol)[0] + "_sonuc.jpg"
    resim_yaz(cikis, kare)
    print(f"Isaretli resim kaydedildi: {cikis}")


def main():
    p = argparse.ArgumentParser(description="Plaka okuma")
    p.add_argument("--resim", help="Kamera yerine bu resimden oku")
    p.add_argument("--klasor", help="Bu klasordeki tum resimleri oku (ornek: test_resimleri)")
    p.add_argument("--alt-surec", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--pencere-yok", action="store_true", help="Ekran penceresi acma (goruntu yonetim panelinde)")
    p.add_argument("--bariyer-kapali", action="store_true",
                   help="Test modu: izinli plaka okununca da role tetiklenmez (sadece kayit)")
    p.add_argument("--dedektor", choices=["yerel", "roboflow", "ikisi"], default="yerel",
                   help="Plaka bulucu (sadece --resim/--klasor). roboflow/ikisi goruntuyu Roboflow bulutuna gonderir.")
    a = p.parse_args()
    if a.bariyer_kapali:
        os.environ[ENV_BARIYER_KAPALI] = "1"  # bekci -> alt surec
    if not (a.resim or a.klasor or a.alt_surec):
        if a.dedektor != "yerel":
            print("Not: canli modda goruntuler buluta gonderilmez; yerel plaka bulucu kullanilir.")
        bekci()
        return
    global DEDEKTOR
    if a.resim or a.klasor:
        DEDEKTOR = a.dedektor
        if DEDEKTOR != "yerel":
            import roboflow_dedektor
            try:
                roboflow_dedektor._istemci_al()
            except roboflow_dedektor.RoboflowHatasi as e:
                raise SystemExit(str(e))
    logging.disable(logging.INFO)  # kutuphanelerin bilgi mesajlarini gizle
    print("Modeller yukleniyor...")
    alpr = ALPR(detector_model="yolo-v9-t-512-license-plate-end2end", ocr_model="cct-s-v2-global-model")
    if a.klasor:
        for ad in sorted(os.listdir(a.klasor)):
            if ad.lower().endswith((".jpg", ".jpeg", ".png")) and "_sonuc" not in ad:
                print(f"\n--- {ad}")
                resimden(alpr, os.path.join(a.klasor, ad))
    elif a.resim:
        resimden(alpr, a.resim)
    else:
        canli(alpr, pencere=not a.pencere_yok)


if __name__ == "__main__":
    main()
