"""Kameranin goruntu ayarlarini ONVIF ile okur/degistirir (plaka okumaya uygun pozlama).

Kullanim (.venv\\Scripts\\python.exe camera_config.py <komut>):
  durum   -> mevcut ayarlari ve kameranin desteklediklerini gosterir
  plaka   -> plaka icin ayarlar: kisa deklansor (hareket bulanikligi azalir), WDR acik (parlama azalir),
             gunduz modu (isiklar kapali). Once mevcut ayarlar kamera_ayar_yedek.xml'e yedeklenir.
  geri    -> yedekteki ayarlari geri yukler
  gunduz | gece | oto -> sadece gece/gunduz modunu degistirir
Kullanici adi ve sifre calisirken sorulur; diske yazilmaz.
"""
import base64
import datetime
import getpass
import hashlib
import os
import re
import sys
import time
import urllib.error
import urllib.request

KAMERA = "http://192.168.1.211"
from app.paths import KLASOR
YEDEK = os.path.join(KLASOR, "kamera_ayar_yedek.xml")
TT = "http://www.onvif.org/ver10/schema"
HEDEF_DEKLANSOR_US = 1000  # 1/1000 sn: yavas gecen aracta harfler sunmez
SAAT_FARKI_SN = 30
IRCUT = {"gunduz": "ON", "gece": "OFF", "oto": "AUTO"}


def guvenlik(kullanici, sifre):
    nonce = os.urandom(16)
    zaman = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ozet = base64.b64encode(hashlib.sha1(nonce + zaman.encode() + sifre.encode()).digest()).decode()
    return (
        '<s:Header><Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        f"<UsernameToken><Username>{kullanici}</Username>"
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
        f"{ozet}</Password>"
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(nonce).decode()}</Nonce>"
        f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{zaman}</Created>'
        "</UsernameToken></Security></s:Header>"
    )


class Kamera:
    def __init__(self, kullanici, sifre, ip=None):
        self.k, self.s = kullanici, sifre
        self.adres = f"http://{ip}" if ip else KAMERA

    def soap(self, servis, govde, ek_ns=""):
        zarf = ('<?xml version="1.0" encoding="utf-8"?>'
                f'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="{TT}" {ek_ns}>'
                f"{guvenlik(self.k, self.s)}<s:Body>{govde}</s:Body></s:Envelope>")
        istek = urllib.request.Request(f"{self.adres}/onvif/{servis}", data=zarf.encode(),
                                       headers={"Content-Type": "application/soap+xml; charset=utf-8"})
        try:
            with urllib.request.urlopen(istek, timeout=8) as r:
                return r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.read().decode(errors="replace")

    def kaynak(self):
        c = self.soap("media_service", '<GetVideoSources xmlns="http://www.onvif.org/ver10/media/wsdl"/>')
        m = re.search(r'VideoSources[^>]*token="([^"]+)"', c)
        if not m:
            raise SystemExit("Kamera cevap vermedi ya da kullanici adi/sifre yanlis.\n" + hata_metni(c))
        return m.group(1)

    def ayarlar(self, kaynak):
        c = self.soap("imaging_service", '<GetImagingSettings xmlns="http://www.onvif.org/ver20/imaging/wsdl">'
                      f"<VideoSourceToken>{kaynak}</VideoSourceToken></GetImagingSettings>")
        m = re.search(r"<(\w+:)?ImagingSettings>(.*)</\1?ImagingSettings>", c, re.S)
        if not m:
            raise SystemExit("Ayarlar okunamadi.\n" + hata_metni(c))
        onek = (m.group(1) or "").rstrip(":")
        ns = re.search(rf'xmlns:{onek}="([^"]+)"', c) if onek else None
        return m.group(2), onek, (ns.group(1) if ns else TT)

    def secenekler(self, kaynak):
        return self.soap("imaging_service", '<GetOptions xmlns="http://www.onvif.org/ver20/imaging/wsdl">'
                         f"<VideoSourceToken>{kaynak}</VideoSourceToken></GetOptions>")

    def yaz(self, kaynak, ic_xml, onek, ns_uri):
        # Kameradan okunan ayar XML'i kendi onekiyle (ornegin tt:) geri gonderilir
        ek_ns = f'xmlns:{onek}="{ns_uri}"' if onek and onek not in ("tt", "s") else ""
        govde = ('<SetImagingSettings xmlns="http://www.onvif.org/ver20/imaging/wsdl">'
                 f"<VideoSourceToken>{kaynak}</VideoSourceToken><ImagingSettings>{ic_xml}</ImagingSettings>"
                 "<ForcePersistence>true</ForcePersistence></SetImagingSettings>")
        c = self.soap("imaging_service", govde, ek_ns)
        return "Fault" not in c, hata_metni(c)


def hata_metni(xml):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml)).strip()[:300]


def deger(xml, etiket):
    m = re.search(rf"<(?:\w+:)?{etiket}>([^<]*)</(?:\w+:)?{etiket}>", xml)
    return m.group(1) if m else None


def degistir(xml, etiket, yeni):
    """Ilk <..etiket>deger</..etiket> degerini degistirir; etiket yoksa xml'i aynen dondurur."""
    return re.sub(rf"(<(?:\w+:)?{etiket}>)[^<]*(</(?:\w+:)?{etiket}>)", rf"\g<1>{yeni}\g<2>", xml, count=1)


def blok(xml, etiket):
    m = re.search(rf"<(?:\w+:)?{etiket}>.*?</(?:\w+:)?{etiket}>", xml, re.S)
    return m.group(0) if m else ""


def ozet(ic):
    exp = blok(ic, "Exposure")
    wdr = blok(ic, "WideDynamicRange")
    blc = blok(ic, "BacklightCompensation")
    satirlar = [
        ("Parlaklik", deger(ic, "Brightness")),
        ("Kontrast", deger(ic, "Contrast")),
        ("Netlik (keskinlik)", deger(ic, "Sharpness")),
        ("Gece/gunduz (IrCut)", deger(ic, "IrCutFilter")),
        ("Pozlama modu", deger(exp, "Mode")),
        ("En uzun deklansor (us)", deger(exp, "MaxExposureTime")),
        ("Deklansor (us)", deger(exp, "ExposureTime")),
        ("WDR", deger(wdr, "Mode")),
        ("Arka isik telafisi", deger(blc, "Mode")),
    ]
    for ad, d in satirlar:
        if d is not None:
            print(f"  {ad:<24}: {d}")


def kamera_saati(kam):
    """Kameranin UTC saati; okunamazsa None."""
    c = blok(kam.soap("device_service", '<GetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl"/>'), "UTCDateTime")
    try:
        return datetime.datetime(*(int(deger(c, a)) for a in ("Year", "Month", "Day", "Hour", "Minute", "Second")),
                                 tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def saati_duzelt(kam, simdi=None):
    """Kamera saati bilgisayardan SAAT_FARKI_SN'den cok saparsa duzeltir.
    Doner: dogru | duzeltildi | kabul_edilmedi | okunamadi | bilgisayar_saati_yanlis"""
    u = simdi or datetime.datetime.now(datetime.timezone.utc)
    if u.year < 2026:
        return "bilgisayar_saati_yanlis"  # bozuk saati kameraya yazma
    eski = kamera_saati(kam)
    if eski is None:
        return "okunamadi"
    if abs((eski - u).total_seconds()) <= SAAT_FARKI_SN:
        return "dogru"
    c = kam.soap("device_service", '<SetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl">'
                 "<DateTimeType>Manual</DateTimeType><DaylightSavings>false</DaylightSavings>"
                 "<TimeZone><tt:TZ>TRT-3</tt:TZ></TimeZone><UTCDateTime>"
                 f"<tt:Time><tt:Hour>{u.hour}</tt:Hour><tt:Minute>{u.minute}</tt:Minute><tt:Second>{u.second}</tt:Second></tt:Time>"
                 f"<tt:Date><tt:Year>{u.year}</tt:Year><tt:Month>{u.month}</tt:Month><tt:Day>{u.day}</tt:Day></tt:Date>"
                 "</UTCDateTime></SetSystemDateAndTime>")
    return "duzeltildi" if "SetSystemDateAndTimeResponse" in c and "Fault" not in c else "kabul_edilmedi"


def saat_dongusu(kimlik_al, bekle=time.sleep, ip_al=None):
    """Panel acikken kamera saatini dogru tutar (kamera elektrik gidince 2018'e doner).
    Hata metni yazdirilmaz: kamera cevabi kullanici adini icerebilir."""
    onceki = None
    while True:
        try:
            kimlik = kimlik_al()
            sonuc = saati_duzelt(Kamera(*kimlik, ip=ip_al() if ip_al else None)) if kimlik else "sifre_yok"
        except Exception as e:  # kamera kapaliyken de panel calissin
            sonuc = type(e).__name__
        if sonuc == "duzeltildi" or sonuc != onceki:
            print(f"Kamera saati: {sonuc}")
        onceki = sonuc
        bekle(6 * 3600 if sonuc == "kabul_edilmedi" else 600)  # yanlis sifreyle sik deneme hesabi kilitlemesin


def main():
    komut = sys.argv[1] if len(sys.argv) > 1 else "durum"
    if komut not in ("durum", "plaka", "geri", *IRCUT):
        print(__doc__)
        return
    kam = Kamera(input("Kamera kullanici adi: ").strip(), getpass.getpass("Kamera sifresi (yazarken gorunmez): "))
    kaynak = kam.kaynak()
    ic, onek, ns = kam.ayarlar(kaynak)

    if komut == "durum":
        print("Mevcut ayarlar:")
        ozet(ic)
        sec = kam.secenekler(kaynak)
        exp = blok(sec, "Exposure")
        print("Kameranin destekledigi:")
        print("  Pozlama modlari       :", ", ".join(re.findall(r"<(?:\w+:)?Mode>([^<]+)<", exp)) or "-")
        mx = blok(exp, "MaxExposureTime")
        if mx:
            print(f"  En uzun deklansor araligi: {deger(mx, 'Min')} - {deger(mx, 'Max')} us")
        print("  WDR                   :", "var" if blok(sec, "WideDynamicRange") else "yok")
        return

    if komut == "geri":
        if not os.path.exists(YEDEK):
            raise SystemExit("Yedek bulunamadi; once 'plaka' komutu calistirilmis olmali.")
        with open(YEDEK, encoding="utf-8") as f:
            yedek = f.read()
        ok, msg = kam.yaz(kaynak, yedek, onek, ns)
        print("Yedekteki ayarlar geri yuklendi." if ok else f"Kamera kabul etmedi: {msg}")
        return

    if komut in IRCUT:
        ok, msg = kam.yaz(kaynak, degistir(ic, "IrCutFilter", IRCUT[komut]), onek, ns)
        print(f"Mod degistirildi: {komut}" if ok else f"Kamera kabul etmedi: {msg}")
        return

    # komut == "plaka"
    if not os.path.exists(YEDEK):
        with open(YEDEK, "w", encoding="utf-8") as f:
            f.write(ic)
        print(f"Mevcut ayarlar yedeklendi: {os.path.basename(YEDEK)}")
    print("Once:")
    ozet(ic)
    sec = kam.secenekler(kaynak)
    mx_blok = blok(blok(sec, "Exposure"), "MaxExposureTime")
    hedef = HEDEF_DEKLANSOR_US
    if mx_blok and deger(mx_blok, "Min"):
        hedef = max(hedef, int(float(deger(mx_blok, "Min"))))

    # Her degisikligi ayri dene: kamera birini reddederse digerleri yine uygulanir
    adimlar = [
        ("Gunduz modu (isiklar kapali)", lambda x: degistir(x, "IrCutFilter", "ON")),
        (f"En uzun deklansor {hedef} us (1/{1_000_000 // hedef} sn)",
         lambda x: degistir(x, "MaxExposureTime", hedef)),
        ("WDR acik (parlamayi azaltir)",
         lambda x: x.replace(blok(x, "WideDynamicRange"), degistir(blok(x, "WideDynamicRange"), "Mode", "ON"))
         if blok(x, "WideDynamicRange") else x),
    ]
    for ad, f in adimlar:
        yeni = f(ic)
        if yeni == ic:
            print(f"  - {ad}: kamera bu ayari sunmuyor, atlandi")
            continue
        ok, msg = kam.yaz(kaynak, yeni, onek, ns)
        if ok:
            ic = yeni
            print(f"  + {ad}: uygulandi")
        else:
            print(f"  ! {ad}: kamera kabul etmedi ({msg[:120]})")
    print("Sonra:")
    ozet(kam.ayarlar(kaynak)[0])
    print("Geri almak icin: .venv\\Scripts\\python.exe camera_config.py geri")


if __name__ == "__main__":
    main()
