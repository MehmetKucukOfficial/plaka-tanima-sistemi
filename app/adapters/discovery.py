"""Yerel agdaki kamerayi ve role kartini bulur; adresi degisen cihazi donanim numarasindan (MAC) tanir.

Kamera adresini cogu zaman kendisi alir (DHCP); fisi cekilip takilinca ya da modem degisince adres degisir.
Bu modul cihazlarin AYARINA DOKUNMAZ, yalnizca sorar:
  - Kamera: ONVIF WS-Discovery yayini (UDP 3702, sifre gerekmez) + 554 (RTSP) portu acik cihazlar.
  - Role: 502 (Modbus TCP) portu acik cihazlara "role durumunu oku" istegi (fonksiyon 01; hicbir role degismez).
  - MAC: Windows'un ARP tablosu ('arp -a'). Tarama sirasinda cihazlarla konusuldugu icin tablo tazedir.
Taranan aglar: bilgisayarin gercek (kablolu/Wi-Fi) girislerindeki /24 aglar. Sanal girisler (VirtualBox,
Hyper-V, Tailscale, VPN) ve 169.254 adresleri atlanir.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

ONVIF_GRUP = ("239.255.255.250", 3702)
KAMERA_PORTU, ROLE_PORTU = 554, 502
_SANAL = re.compile(r"virtual|vmware|hyper-v|vethernet|tailscale|wintun|tap-|wireguard|vpn|loopback|zerotier|docker|wsl",
                    re.IGNORECASE)
_MAC = re.compile(r"^(?:[0-9a-f]{2}[-:]){5}[0-9a-f]{2}$", re.IGNORECASE)
_PENCERESIZ = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def mac_duzelt(mac: str) -> str:
    """'E0-19-54-3B-1C-A0' / 'e0:19:...' -> 'e0-19-54-3b-1c-a0'. Gecersizse ''."""
    mac = (mac or "").strip().lower().replace(":", "-")
    return mac if _MAC.match(mac) and mac not in ("ff-ff-ff-ff-ff-ff", "00-00-00-00-00-00") else ""


# --- yerel aglar ---
def girisleri_oku() -> list[dict]:
    """Bilgisayarin IPv4 girisleri: [{ad, aciklama, ip, onek}]. Okunamazsa bos liste."""
    komut = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; "  # Turkce Windows'ta giris adlari bozulmasin
             "Get-NetIPAddress -AddressFamily IPv4 | ForEach-Object { $a = Get-NetAdapter -InterfaceIndex "
             "$_.InterfaceIndex -ErrorAction SilentlyContinue; [pscustomobject]@{ad=$_.InterfaceAlias; "
             "aciklama=\"$($a.InterfaceDescription)\"; ip=$_.IPAddress; onek=$_.PrefixLength; "
             "durum=\"$($a.Status)\"} } | ConvertTo-Json -Compress")
    try:
        cikti = (subprocess.run(["powershell", "-NoProfile", "-Command", komut], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=15,
                                creationflags=_PENCERESIZ).stdout or "").strip()
        veri = json.loads(cikti) if cikti else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return [veri] if isinstance(veri, dict) else veri


def taranacak_aglar(girisler: list[dict]) -> list[tuple[ipaddress.IPv4Network, str]]:
    """Gercek girislerdeki aglar ve o girisin kendi adresi. Buyuk aglar /24'e daraltilir (taranan: kendi /24'u)."""
    sonuc, gorulen = [], set()
    for g in girisler:
        try:
            ip = ipaddress.IPv4Address(str(g.get("ip", "")))
            onek = int(g.get("onek", 24))
        except ValueError:
            continue
        if (not ip.is_private or ip.is_loopback or ip.is_link_local
                or _SANAL.search(f"{g.get('ad', '')} {g.get('aciklama', '')}")
                or str(g.get("durum", "Up")) not in ("Up", "")):
            continue
        ag = ipaddress.IPv4Network(f"{ip}/{max(onek, 24)}", strict=False)
        if ag not in gorulen:
            gorulen.add(ag)
            sonuc.append((ag, str(ip)))
    return sonuc


# --- ARP (MAC) ---
def arp_coz(metin: str) -> dict[str, str]:
    """'arp -a' ciktisindan ip -> mac. Dil bagimsiz: satirda bir IP ve bir MAC aranir."""
    tablo = {}
    for satir in metin.splitlines():
        p = satir.split()
        if len(p) >= 2:
            mac = mac_duzelt(p[1])
            try:
                ipaddress.IPv4Address(p[0])
            except ValueError:
                continue
            if mac and not mac.startswith("01-00-5e"):  # cok noktaya yayin adresi cihaz degildir
                tablo[p[0]] = mac
    return tablo


def arp_tablosu() -> dict[str, str]:
    try:
        # yalnizca IP ve MAC okunur (ASCII); Turkce basliklar bozuk gelse de zarari yok
        return arp_coz(subprocess.run(["arp", "-a"], capture_output=True, text=True, encoding="ascii", errors="replace",
                                      timeout=10, creationflags=_PENCERESIZ).stdout or "")
    except (OSError, subprocess.SubprocessError):
        return {}


def mac_bul(ip: str, port: int) -> str:
    """Calisan cihazin MAC'i: once kisa bir baglanti (ARP tablosu tazelensin), sonra tablodan okunur."""
    port_acik(ip, port)
    return arp_tablosu().get(ip, "")


# --- port taramasi ---
def port_acik(ip: str, port: int, zaman_asimi: float = 0.8) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=zaman_asimi):
            return True
    except OSError:
        return False


def port_tara(adresler: list[str], port: int, zaman_asimi: float = 0.6) -> list[str]:
    adresler = list(adresler)
    if not adresler:
        return []
    with ThreadPoolExecutor(max_workers=min(128, len(adresler))) as havuz:
        acik = list(havuz.map(lambda a: port_acik(a, port, zaman_asimi), adresler))
    return [a for a, ok in zip(adresler, acik) if ok]


def ag_adresleri(aglar) -> list[str]:
    """Taranacak aglardaki adresler; bilgisayarin kendi adresleri haric."""
    kendi = {k for _, k in aglar}
    return [str(h) for ag, _ in aglar for h in ag.hosts() if str(h) not in kendi]


# --- ONVIF WS-Discovery ---
def _probe_mesaji() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
        f'<e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID>'
        '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
        '<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>'
        '</e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>'
    ).encode()


def probe_cevabi_coz(xml: str, gonderen: str) -> dict | None:
    """ProbeMatch cevabindan {ip, ad}. Ad: ONVIF 'scope' icindeki name/hardware (marka-model)."""
    if "ProbeMatch" not in xml:
        return None
    ip = gonderen
    adres = re.search(r"XAddrs>\s*([^<]+)<", xml)
    if adres:  # cihaz kendi adresini soyler; birden fazla varsa gonderenle ayni olani, yoksa ilkini al
        adaylar = re.findall(r"https?://([\d.]+)", adres.group(1))
        ip = gonderen if gonderen in adaylar else (adaylar[0] if adaylar else gonderen)
    kapsam = re.search(r"Scopes>\s*([^<]+)<", xml)
    parcalar = {}
    for s in (kapsam.group(1).split() if kapsam else []):
        m = re.match(r"onvif://www\.onvif\.org/(name|hardware)/(.+)", s)
        if m:
            parcalar[m.group(1)] = re.sub(r"%20|_", " ", m.group(2))[:40]
    ad = " ".join(dict.fromkeys(v for v in (parcalar.get("name"), parcalar.get("hardware")) if v))
    return {"ip": ip, "ad": ad}


def onvif_ara(arayuzler: list[str], hedef=ONVIF_GRUP, bekle: float = 2.0) -> dict[str, dict]:
    """Her yerel arayuzden bir Probe gonderir, 'bekle' sn cevap toplar. ip -> {ip, ad}."""
    bulunan: dict[str, dict] = {}
    soketler = []
    for yerel in arayuzler or ["0.0.0.0"]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            s.bind((yerel, 0))
            if yerel != "0.0.0.0":
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(yerel))
            s.settimeout(0.2)
            s.sendto(_probe_mesaji(), hedef)
            soketler.append(s)
        except OSError:
            continue
    son = time.time() + bekle
    try:
        while time.time() < son and soketler:
            for s in soketler:
                try:
                    veri, (gonderen, _) = s.recvfrom(65535)
                except OSError:
                    continue
                c = probe_cevabi_coz(veri.decode("utf-8", "replace"), gonderen)
                if c:
                    bulunan[c["ip"]] = c
    finally:
        for s in soketler:
            s.close()
    return bulunan


# --- hepsi bir arada ---
def role_mu(ip: str, port: int = ROLE_PORTU) -> bool:
    """Zararsiz okuma: role durumlarini okur (fonksiyon 01). Hicbir role acilip kapanmaz."""
    from app.adapters.relay import RoleHatasi, RoleKarti

    try:
        RoleKarti(ip, port=port, zaman_asimi=1.0).roleler()
        return True
    except (OSError, RoleHatasi, IndexError):
        return False


def cihazlari_bul(girisler: list[dict] | None = None) -> dict:
    """{"kameralar": [{ip, mac, ad}], "roleler": [{ip, mac, ad}], "aglar": [...]}. Birkac saniye surer."""
    aglar = taranacak_aglar(girisleri_oku() if girisler is None else girisler)
    adresler = ag_adresleri(aglar)
    sonuc_onvif: dict[str, dict] = {}
    t = threading.Thread(target=lambda: sonuc_onvif.update(onvif_ara([k for _, k in aglar])), daemon=True)
    t.start()
    rtsp = port_tara(adresler, KAMERA_PORTU)
    modbus = port_tara(adresler, ROLE_PORTU)
    t.join()
    arp = arp_tablosu()
    kameralar = {ip: {"ip": ip, "ad": ""} for ip in rtsp} | {ip: c for ip, c in sonuc_onvif.items()}
    roleler = [ip for ip in modbus if role_mu(ip)]
    sirala = lambda ip: ipaddress.IPv4Address(ip)  # noqa: E731
    return {
        "kameralar": [kameralar[ip] | {"mac": arp.get(ip, "")} for ip in sorted(kameralar, key=sirala)],
        "roleler": [{"ip": ip, "mac": arp.get(ip, ""), "ad": "Modbus röle kartı"} for ip in sorted(roleler, key=sirala)],
        "aglar": [str(ag) for ag, _ in aglar],
    }


def yeni_adres_sec(kayitli_mac: str, bulunanlar: list[dict]) -> dict | None:
    """Kayitli MAC varsa yalnizca o cihaz (adresi ne olursa olsun); yoksa agda TEK cihaz varsa o.
    Birden fazla aday varken tahmin yapilmaz: yanlis kameraya/role kartina baglanmak daha kotudur."""
    mac = mac_duzelt(kayitli_mac)
    if mac:
        return next((c for c in bulunanlar if mac_duzelt(c.get("mac", "")) == mac), None)
    return bulunanlar[0] if len(bulunanlar) == 1 else None


class AdresTakibi:
    """Kamera/role uzun sure cevap vermezse cihazi agda arar ve ayardaki adresi duzeltir.

    adim(durum) panelin 30 sn'lik baglanti denetiminden cagrilir. Ayni cihaz icin taramalar arasi en az
    TARAMA_ARALIGI_SN beklenir. Calisan cihazin MAC'i ilk firsatta ayara yazilir (sonra tanimak icin).
    """
    ESIK = 3                 # ust uste bu kadar basarisiz denetimden sonra aranir (~1,5 dk)
    TARAMA_ARALIGI_SN = 300
    CIHAZLAR = {"kamera": ("kamera_ip", "kamera_mac", "kameralar", "Kamera", KAMERA_PORTU),
                "role": ("role_ip", "role_mac", "roleler", "Röle kartı", ROLE_PORTU)}

    def __init__(self, ayarlar, bildir, bul=cihazlari_bul, mac_al=mac_bul, saat=time.time):
        self.ayarlar, self.bildir, self.bul, self.mac_al, self.saat = ayarlar, bildir, bul, mac_al, saat
        self.hata = {c: 0 for c in self.CIHAZLAR}
        self.son_tarama = {c: 0.0 for c in self.CIHAZLAR}
        self.son_olay: dict | None = None  # panelde gosterilen son "adres degisti" / "secin" bilgisi
        self._mac_denendi: set[tuple[str, str]] = set()  # MAC okunamayan adres her 30 sn'de yeniden denenmesin
        self._kilit = threading.Lock()

    def adim(self, durum: dict) -> list[str]:
        """durum: {"kamera": bool, "role": bool}. Aranmasi gereken cihazlari dondurur (tarama ayri yapilir)."""
        ayar = self.ayarlar.hepsi()
        aranacak = []
        for cihaz, (ip_ad, mac_ad, _, _, port) in self.CIHAZLAR.items():
            if durum.get(cihaz):
                self.hata[cihaz] = 0
                if not ayar.get(mac_ad) and (cihaz, ayar[ip_ad]) not in self._mac_denendi:
                    self._mac_denendi.add((cihaz, ayar[ip_ad]))
                    mac = self.mac_al(ayar[ip_ad], port)
                    if mac:
                        self.ayarlar.degistir({mac_ad: mac})
                continue
            self.hata[cihaz] += 1
            if (ayar.get("otomatik_bul") and self.hata[cihaz] >= self.ESIK
                    and self.saat() - self.son_tarama[cihaz] >= self.TARAMA_ARALIGI_SN):
                aranacak.append(cihaz)
        return aranacak

    def ara(self, cihazlar: list[str]) -> list[str]:
        """Agi bir kez tarar, bulunan cihazin adresini ayara yazar. Yapilan degisikliklerin yazisini dondurur."""
        if not cihazlar or not self._kilit.acquire(blocking=False):
            return []
        try:
            for c in cihazlar:
                self.son_tarama[c] = self.saat()
            bulunan = self.bul()
            ayar = self.ayarlar.hepsi()
            yazilar = []
            for cihaz in cihazlar:
                ip_ad, mac_ad, liste_ad, ad, _ = self.CIHAZLAR[cihaz]
                secilen = yeni_adres_sec(ayar.get(mac_ad, ""), bulunan.get(liste_ad, []))
                if secilen and secilen["ip"] != ayar[ip_ad]:
                    degisiklik = {ip_ad: secilen["ip"]}
                    if secilen.get("mac") and not ayar.get(mac_ad):
                        degisiklik[mac_ad] = secilen["mac"]
                    self.ayarlar.degistir(degisiklik)
                    self.hata[cihaz] = 0
                    yazi = f"{ad} adresi değişti: {ayar[ip_ad]} → {secilen['ip']} (otomatik bulundu)"
                elif not secilen and not ayar.get(mac_ad) and len(bulunan.get(liste_ad, [])) > 1:
                    yazi = f"{ad} bulunamadı: ağda birden fazla aday var. Ayarlar > Cihaz adresleri'nden seçin."
                else:
                    continue
                yazilar.append(yazi)
                self.son_olay = {"zaman": time.strftime("%d.%m.%Y %H:%M"), "yazi": yazi}
                self.bildir(yazi)
            return yazilar
        finally:
            self._kilit.release()
