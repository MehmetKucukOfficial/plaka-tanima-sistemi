"""Kameranin gece/gunduz modunu (isiklarini) ONVIF ile degistirir.

Kullanim:
  .venv\\Scripts\\python.exe kamera_isik.py gunduz   -> isiklar kapali (gunduz modu)
  .venv\\Scripts\\python.exe kamera_isik.py gece     -> gece modu (isiklar acik)
  .venv\\Scripts\\python.exe kamera_isik.py oto      -> otomatik (fabrika ayari)
  .venv\\Scripts\\python.exe kamera_isik.py durum    -> mevcut ayari goster
Kullanici adi ve sifre calisirken sorulur.
"""
import base64
import datetime
import getpass
import hashlib
import os
import re
import sys
import urllib.request

KAMERA = "http://192.168.1.211"
MOD = {"gunduz": "ON", "gece": "OFF", "oto": "AUTO"}


def guvenlik_basligi(kullanici, sifre):
    nonce = os.urandom(16)
    zaman = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ozet = base64.b64encode(hashlib.sha1(nonce + zaman.encode() + sifre.encode()).digest()).decode()
    return (
        '<s:Header><Security xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
        f"<UsernameToken><Username>{kullanici}</Username>"
        '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
        f"{ozet}</Password>"
        '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">'
        f"{base64.b64encode(nonce).decode()}</Nonce>"
        f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{zaman}</Created>'
        "</UsernameToken></Security></s:Header>"
    )


def soap(servis, govde, kullanici, sifre):
    zarf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="http://www.onvif.org/ver10/schema">'
        f"{guvenlik_basligi(kullanici, sifre)}<s:Body>{govde}</s:Body></s:Envelope>"
    )
    istek = urllib.request.Request(f"{KAMERA}/onvif/{servis}", data=zarf.encode(),
                                   headers={"Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        with urllib.request.urlopen(istek, timeout=8) as r:
            return r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.read().decode(errors="replace")


def main():
    komut = sys.argv[1] if len(sys.argv) > 1 else "durum"
    if komut not in MOD and komut != "durum":
        print(__doc__)
        return
    kullanici = input("Kamera kullanici adi: ").strip()
    sifre = getpass.getpass("Kamera sifresi (yazarken gorunmez): ")

    kaynaklar = soap("media_service", '<GetVideoSources xmlns="http://www.onvif.org/ver10/media/wsdl"/>', kullanici, sifre)
    m = re.search(r'VideoSources[^>]*token="([^"]+)"', kaynaklar)
    if not m:
        print("Kamera cevabi beklenmedik (sifre yanlis olabilir):")
        print(kaynaklar[:500])
        return
    kaynak = m.group(1)

    if komut != "durum":
        govde = (
            '<SetImagingSettings xmlns="http://www.onvif.org/ver20/imaging/wsdl">'
            f"<VideoSourceToken>{kaynak}</VideoSourceToken>"
            f"<ImagingSettings><tt:IrCutFilter>{MOD[komut]}</tt:IrCutFilter></ImagingSettings>"
            "<ForcePersistence>true</ForcePersistence></SetImagingSettings>"
        )
        cevap = soap("imaging_service", govde, kullanici, sifre)
        if "Fault" in cevap:
            print("Kamera ayari kabul etmedi:")
            print(re.sub(r"<[^>]+>", " ", cevap)[:500])
            return
        print(f"Mod degistirildi: {komut}")

    ayar = soap("imaging_service",
                f'<GetImagingSettings xmlns="http://www.onvif.org/ver20/imaging/wsdl"><VideoSourceToken>{kaynak}</VideoSourceToken></GetImagingSettings>',
                kullanici, sifre)
    ir = re.search(r"IrCutFilter>([^<]+)<", ayar)
    ters = {v: k for k, v in MOD.items()}
    print("Mevcut mod:", ters.get(ir.group(1), ir.group(1)) if ir else "okunamadi")


if __name__ == "__main__":
    main()
