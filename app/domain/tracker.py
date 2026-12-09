"""Plaka takibi (tracking) ve zaman icinde oylama.

Mantik:
- Her karedeki plaka kutulari, onceki karelerdeki "izlere" konum benzerligiyle (IoU / merkez mesafesi) eslenir.
- Bir iz, plaka kameranin onunde kaldigi surece yasar; birkac kare kacirilsa bile (IZ_OMRU sn) kopmaz.
- Izin tum okumalari harf harf, guvenle agirliklandirilarak oylanir; tek bir bulanik kare sonucu bozmaz.
- Yeterli okuma ve uyum olunca iz icin TEK karar verilir; ayni plaka TEKRAR_SN icinde yeniden kaydedilmez.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

# --- Ayarlar ---
IZ_OMRU = 1.5         # sn: bu kadar gorulmeyen iz kapanir (birkac kare kacirmayi tolere eder)
MIN_ESLESME_IOU = 0.2  # kutularin ortusme orani bu kadarsa ayni plaka sayilir
MIN_OKUMA = 3          # karar icin gereken en az gecerli okuma
MIN_UYUM = 0.7         # karar icin oylarin en az bu orani sonuca uymali
HIZLI_KESIN_SAYISI = 2  # hizli karar icin ayni plakanin 'kesin' okundugu en az kare sayisi
MIN_ORT_GUVEN = 0.85  # karar icin sonuca uyan okumalarin ortalama OCR guveni (olcumde dogrular 0.94+, copler <0.82)
DUZELTME_OKUMA = 8     # karardan sonra sonucu degistirmek icin gereken okuma
DUZELTME_UYUM = 0.75   # ... ve uyum orani
KAPANIS_MIN_OKUMA = 2  # iz kararsiz kapanirsa, en az bu kadar okuma + MIN_UYUM varsa yine kaydet
TEKRAR_SN = 30.0       # ayni plaka bu sure icinde tekrar kaydedilmez
ADAY_BEKLE_SN = 2.0    # arac bu kadar sn kapida kalip karar cikmazsa gorevliye 'dogrula' diye sorulur


def iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1, ix2, iy2 = max(ax1, bx1), max(ay1, by1), min(ax2, bx2), min(ay2, by2)
    kesisim = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    birlesim = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - kesisim
    return kesisim / birlesim if birlesim > 0 else 0.0


def benzer(a: str, b: str) -> bool:
    """Tek karakter farkli mi (bir harf degismis, eklenmis ya da dusmus)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    kisa, uzun = (a, b) if len(a) < len(b) else (b, a)
    return any(uzun[:i] + uzun[i + 1:] == kisa for i in range(len(uzun)))


def merkez_yakin(a, b) -> bool:
    """Hizli hareket eden plaka icin: merkezler arasi mesafe kutu genisliginden kucukse ayni say."""
    acx, acy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    bcx, bcy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    genislik = max(a[2] - a[0], b[2] - b[0])
    return abs(acx - bcx) < genislik and abs(acy - bcy) < genislik * 0.6


@dataclass
class Iz:
    id: int
    kutu: tuple
    ilk: float
    son: float
    okumalar: list = field(default_factory=list)   # [(plaka_kompakt, guven)]
    en_iyi: dict = field(default_factory=dict)      # plaka_kompakt -> (guven, parca)
    karar: str | None = None                        # kompakt (bosluksuz) plaka
    karar_bilgi: tuple | None = None                 # (adet, uyum, ort_guven)
    ulkeler: Counter = field(default_factory=Counter)  # ulke tahminleri (TR / yabanci plaka)
    kesin_sayac: Counter = field(default_factory=Counter)  # plaka -> kac karede 'kesin' okundu
    kutular: list = field(default_factory=list)      # [(zaman, kutu)]: aracin yonu icin (direction.py)
    aday: str | None = None                          # gorevliye 'dogrula' diye sorulan plaka (bir kez)

    def ekle(self, kompakt: str, guven: float, parca=None, ulke: str | None = None):
        self.okumalar.append((kompakt, guven))
        if ulke:
            self.ulkeler[ulke] += guven
        if parca is not None and guven > self.en_iyi.get(kompakt, (-1, None))[0]:
            self.en_iyi[kompakt] = (guven, parca)

    def oyla(self, dogrula):
        """Harf harf agirlikli oylama. (sonuc, adet, uyum, ort_guven) dondurur ya da None."""
        if not self.okumalar:
            return None
        # En sik gorulen uzunluktaki okumalar uzerinden pozisyon bazli oylama
        uzunluk = Counter(len(p) for p, _ in self.okumalar).most_common(1)[0][0]
        ayni_boy = [(p, g) for p, g in self.okumalar if len(p) == uzunluk]
        toplam = sum(g for _, g in self.okumalar)
        boy_agirlik = sum(g for _, g in ayni_boy)
        harfler, harf_uyum = [], []
        for i in range(uzunluk):
            oy = defaultdict(float)
            for p, g in ayni_boy:
                oy[p[i]] += g
            kazanan = max(oy, key=oy.get)
            harfler.append(kazanan)
            harf_uyum.append(oy[kazanan] / boy_agirlik if boy_agirlik else 0.0)
        aday = "".join(harfler)
        if dogrula(aday):
            # Uyum: okumalarin ne kadari bu uzunlukta x her harfte kazanan harfin ortalama payi
            uyum = (boy_agirlik / toplam if toplam else 0.0) * (sum(harf_uyum) / len(harf_uyum))
            ort = boy_agirlik / len(ayni_boy)
        else:
            # Harf oylamasi gecersiz formata dustuyse butun okumalarin agirlikli cogunluguna don
            agirlik = defaultdict(float)
            for p, g in self.okumalar:
                agirlik[p] += g
            aday = max(agirlik, key=agirlik.get)
            uyum = agirlik[aday] / toplam if toplam else 0.0
            uyanlar = [g for p, g in self.okumalar if p == aday]
            ort = sum(uyanlar) / len(uyanlar)
        return aday, len(self.okumalar), uyum, ort

    def ulke(self) -> str | None:
        return self.ulkeler.most_common(1)[0][0] if self.ulkeler else None

    def en_iyi_parca(self, kompakt: str):
        if kompakt in self.en_iyi:
            return self.en_iyi[kompakt][1]
        if self.en_iyi:
            return max(self.en_iyi.values(), key=lambda x: x[0])[1]
        return None


class Takipci:
    """Kare kare tespitleri alir, olaylari dondurur.

    Olaylar: ("karar", iz, plaka, bilgi) | ("duzeltme", iz, plaka, bilgi) | ("kapanis", iz, plaka, bilgi)
    bilgi = (adet, uyum, ort_guven)
    """

    def __init__(self, dogrula):
        self.dogrula = dogrula            # kompakt plaka -> bool (Turk formatina uyuyor mu)
        self.izler: list[Iz] = []
        self._sonraki_id = 1
        self.son_kayit: dict[str, float] = {}

    def _esle(self, kutu):
        en_iyi, en_iyi_skor = None, 0.0
        for iz in self.izler:
            skor = iou(iz.kutu, kutu)
            if skor < MIN_ESLESME_IOU and merkez_yakin(iz.kutu, kutu):
                skor = MIN_ESLESME_IOU  # yakin ama ortusmuyor: hizli hareket
            if skor >= MIN_ESLESME_IOU and skor > en_iyi_skor:
                en_iyi, en_iyi_skor = iz, skor
        return en_iyi

    def _kaydedilebilir(self, plaka, zaman):
        """Ayni ya da tek karakter farkli bir plaka TEKRAR_SN icinde gorulduyse tekrar kaydetme.

        son_kayit plakanin son GORULDUGU ani tutar (son kayit anini degil): arac onde durdukca
        tekrar kaydedilmez; ayrilip TEKRAR_SN sonra donerse yeniden kaydedilir.
        """
        for onceki, t in self.son_kayit.items():
            if zaman - t < TEKRAR_SN and (onceki == plaka or benzer(onceki, plaka)):
                return False
        return True

    def guncelle(self, tespitler, zaman):
        """tespitler: [(kompakt_plaka_veya_None, guven, kutu, parca[, ulke[, kesin]])]

        kesin=True: ayni karede iki bagimsiz okuma (orijinal + iyilestirilmis goruntu) ayni plakayi cok
        yuksek guvenle verdi. Net kare yakalandigi an, baska kare beklemeden karar verilir.
        """
        olaylar = self._kapat(zaman)  # suresi dolan izleri eslestirmeden once kapat
        kullanilan, kesinler = set(), {}
        for tespit in tespitler:
            kompakt, guven, kutu, parca = tespit[:4]
            ulke = tespit[4] if len(tespit) > 4 else None
            kesin = bool(tespit[5]) if len(tespit) > 5 else False
            iz = self._esle(kutu)
            if iz is None or id(iz) in kullanilan:
                iz = Iz(self._sonraki_id, kutu, zaman, zaman)
                self._sonraki_id += 1
                self.izler.append(iz)
            kullanilan.add(id(iz))
            iz.kutu, iz.son = kutu, zaman
            iz.kutular.append((zaman, kutu))
            if len(iz.kutular) > 60:  # uzun duran aracta liste sismesin; ilk kutular yon icin kalir
                del iz.kutular[2:32]
            if kompakt:
                iz.ekle(kompakt, guven, parca, ulke)
                if kesin:
                    iz.kesin_sayac[kompakt] += 1
                    kesinler[id(iz)] = (kompakt, guven)

        for iz in self.izler:
            if id(iz) not in kullanilan:
                continue
            sonuc = iz.oyla(self.dogrula)
            if not sonuc:
                continue
            plaka, adet, uyum, ort = sonuc
            kesin = kesinler.get(id(iz))
            if (iz.karar is None and kesin and self.dogrula(kesin[0])
                    and iz.kesin_sayac[kesin[0]] >= HIZLI_KESIN_SAYISI
                    and (adet < MIN_OKUMA or plaka == kesin[0])):
                # Hizli yol: ayni plaka HIZLI_KESIN_SAYISI karede kesin okundu; onceki okumalarin cogunlugu
                # baska bir plaka demiyorsa hemen karar. (Tek kare yetmez: sahada kadraja tam girmemis plaka
                # '06 EUB 31' diye iki okumada da %97+ guvenle kesik okunup kaydedilmisti.)
                plaka, uyum, ort = kesin[0], max(uyum, 1.0 if adet == 1 else uyum), kesin[1]
                iz.karar, iz.karar_bilgi = plaka, (adet, uyum, ort)
                if self._kaydedilebilir(plaka, zaman):
                    self.son_kayit[plaka] = zaman
                    olaylar.append(("karar", iz, plaka, iz.karar_bilgi))
            elif (iz.karar is None and adet >= MIN_OKUMA and uyum >= MIN_UYUM and ort >= MIN_ORT_GUVEN
                    and self.dogrula(plaka)):
                iz.karar, iz.karar_bilgi = plaka, (adet, uyum, ort)
                if self._kaydedilebilir(plaka, zaman):
                    self.son_kayit[plaka] = zaman
                    olaylar.append(("karar", iz, plaka, iz.karar_bilgi))
            elif (iz.karar and plaka != iz.karar and adet >= DUZELTME_OKUMA
                  and uyum >= DUZELTME_UYUM and ort >= MIN_ORT_GUVEN and self.dogrula(plaka)):
                iz.karar, iz.karar_bilgi = plaka, (adet, uyum, ort)
                self.son_kayit[plaka] = zaman
                olaylar.append(("duzeltme", iz, plaka, iz.karar_bilgi))
            if iz.karar:
                self.son_kayit[iz.karar] = zaman  # plaka hala goruluyor
        return olaylar

    def adaylar(self, zaman, bekle_sn=ADAY_BEKLE_SN):
        """Kapinin onunde bekleyip karara varamayan izler: [(iz, plaka, (adet, uyum, ort))].

        Okumalar tutarli ama guven esigin altinda kaldiysa kapi otomatik acilmaz; gorevli fotografa bakip
        karar versin diye her iz icin en fazla bir kez dondurulur. Az once kaydedilmis plaka sorulmaz.
        """
        cikan = []
        for iz in self.izler:
            if iz.karar or iz.aday or zaman - iz.ilk < bekle_sn:
                continue
            sonuc = iz.oyla(self.dogrula)
            if not sonuc:
                continue
            plaka, adet, uyum, ort = sonuc
            if adet >= KAPANIS_MIN_OKUMA and self.dogrula(plaka) and self._kaydedilebilir(plaka, zaman):
                iz.aday = plaka
                cikan.append((iz, plaka, (adet, uyum, ort)))
        return cikan

    def _kapat(self, zaman):
        olaylar = []
        kalan = []
        for iz in self.izler:
            if zaman - iz.son <= IZ_OMRU:
                kalan.append(iz)
                continue
            # Iz kapandi: hic karar verilmediyse ama az da olsa tutarli okuma varsa kaydet
            if iz.karar is None:
                sonuc = iz.oyla(self.dogrula)
                if sonuc:
                    plaka, adet, uyum, ort = sonuc
                    if (adet >= KAPANIS_MIN_OKUMA and uyum >= MIN_UYUM and ort >= MIN_ORT_GUVEN and self.dogrula(plaka)
                            and self._kaydedilebilir(plaka, zaman)):
                        self.son_kayit[plaka] = zaman
                        olaylar.append(("kapanis", iz, plaka, (adet, uyum, ort)))
        self.izler = kalan
        return olaylar
