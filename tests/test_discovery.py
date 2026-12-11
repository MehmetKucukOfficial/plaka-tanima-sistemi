"""Cihaz bulma (discovery.py) testleri. Gercek aga ve cihaza dokunmaz: 127.0.0.1'de sahte ONVIF ve Modbus.
Calistir: .venv\\Scripts\\python.exe tests\\test_discovery.py
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # proje koku
import ipaddress
import json
import os
import socket
import tempfile
import threading

from app.adapters import discovery, settings
from tests.test_gate import sahte_kart

ONVIF_CEVABI = (
    '<e:Envelope><e:Body><d:ProbeMatches><d:ProbeMatch>'
    '<d:Scopes>onvif://www.onvif.org/type/video_encoder onvif://www.onvif.org/name/OPAX '
    'onvif://www.onvif.org/hardware/IPC-B2</d:Scopes>'
    '<d:XAddrs>http://192.168.5.194/onvif/device_service http://[fe80::1]/onvif/device_service</d:XAddrs>'
    '</d:ProbeMatch></d:ProbeMatches></e:Body></e:Envelope>')


def ayar_dosyasi(icerik=None):
    yol = os.path.join(tempfile.mkdtemp(), "ayarlar.json")
    if icerik is not None:
        with open(yol, "w", encoding="utf-8") as f:
            json.dump(icerik, f)
    return settings.Ayarlar(yol)


def test_sanal_girisler_ve_169_atlanir():
    girisler = [
        {"ad": "Ethernet", "aciklama": "Realtek PCIe GbE", "ip": "192.168.1.50", "onek": 24, "durum": "Up"},
        {"ad": "Ethernet", "aciklama": "Realtek PCIe GbE", "ip": "192.168.5.1", "onek": 24, "durum": "Up"},
        {"ad": "Wi-Fi", "aciklama": "Intel Wi-Fi 6", "ip": "192.168.1.102", "onek": 24, "durum": "Up"},  # ayni ag: bir kez
        {"ad": "Ethernet 2", "aciklama": "VirtualBox Host-Only Ethernet Adapter", "ip": "192.168.56.1", "onek": 24},
        {"ad": "Tailscale", "aciklama": "Tailscale Tunnel", "ip": "100.72.170.121", "onek": 32},
        {"ad": "vEthernet (WSL)", "aciklama": "Hyper-V Virtual Ethernet Adapter", "ip": "172.20.0.1", "onek": 20},
        {"ad": "Ethernet 3", "aciklama": "USB LAN", "ip": "169.254.10.2", "onek": 16},
        {"ad": "Ethernet 4", "aciklama": "USB LAN", "ip": "10.0.0.5", "onek": 8, "durum": "Up"},  # /8 -> kendi /24'u
        {"ad": "Loopback", "aciklama": "", "ip": "127.0.0.1", "onek": 8},
    ]
    aglar = discovery.taranacak_aglar(girisler)
    assert [str(a) for a, _ in aglar] == ["192.168.1.0/24", "192.168.5.0/24", "10.0.0.0/24"], aglar
    adresler = discovery.ag_adresleri(aglar)
    assert "192.168.1.50" not in adresler and "192.168.5.1" not in adresler  # kendi adresi taranmaz
    assert "192.168.5.194" in adresler and len(adresler) == 3 * 254 - 3


def test_arp_tablosu_dil_bagimsiz_okunur():
    metin = ("\nArabirim: 192.168.1.50 --- 0x5\n  Internet Adresi      Fiziksel Adres        Tür\n"
             "  192.168.1.200         04-ee-e8-1d-58-43     dinamik\n"
             "  192.168.5.194         F0-00-00-C5-DA-C0     dynamic\n"
             "  192.168.1.255         ff-ff-ff-ff-ff-ff     statik\n"
             "  224.0.0.22            01-00-5e-00-00-16     static\n")
    t = discovery.arp_coz(metin)
    assert t == {"192.168.1.200": "04-ee-e8-1d-58-43", "192.168.5.194": "f0-00-00-c5-da-c0"}, t


def test_onvif_cevabi_okunur():
    c = discovery.probe_cevabi_coz(ONVIF_CEVABI, "192.168.5.194")
    assert c == {"ip": "192.168.5.194", "ad": "OPAX IPC-B2"}, c
    assert discovery.probe_cevabi_coz("<baska/>", "1.2.3.4") is None


def test_onvif_probe_sahte_kameraya_gider():
    sunucu = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sunucu.bind(("127.0.0.1", 0))
    gelen = []

    def cevapla():
        veri, adres = sunucu.recvfrom(65535)
        gelen.append(veri)
        sunucu.sendto(ONVIF_CEVABI.encode(), adres)

    threading.Thread(target=cevapla, daemon=True).start()
    bulunan = discovery.onvif_ara(["127.0.0.1"], hedef=sunucu.getsockname(), bekle=1.0)
    sunucu.close()
    assert b"Probe" in gelen[0] and b"NetworkVideoTransmitter" in gelen[0]
    assert list(bulunan) == ["192.168.5.194"], bulunan


def test_role_yalnizca_okunarak_dogrulanir():
    sunucu, _ = sahte_kart()
    port = sunucu.server_address[1]
    assert discovery.role_mu("127.0.0.1", port)
    assert sunucu.kart["istekler"] == [1], "yalnizca 'oku' (fonksiyon 01) gitmeli, hicbir role degismemeli"
    assert not any(sunucu.kart["roleler"])
    sunucu.shutdown()
    bos = socket.socket()
    bos.bind(("127.0.0.1", 0))
    bos.listen(1)  # baglanti kabul eden ama Modbus konusmayan cihaz role sayilmaz
    threading.Thread(target=lambda: bos.accept()[0].close(), daemon=True).start()
    assert not discovery.role_mu("127.0.0.1", bos.getsockname()[1])
    bos.close()


def test_port_tara():
    dinleyen = socket.socket()
    dinleyen.bind(("127.0.0.1", 0))
    dinleyen.listen(5)
    port = dinleyen.getsockname()[1]
    assert discovery.port_tara(["127.0.0.1", "127.0.0.2"], port, 0.3) == ["127.0.0.1"]
    dinleyen.close()


def test_yeni_adres_mac_ile_secilir():
    kam = [{"ip": "192.168.5.194", "mac": "f0-00-00-c5-da-c0"}, {"ip": "192.168.1.30", "mac": "aa-bb-cc-dd-ee-ff"}]
    assert discovery.yeni_adres_sec("F0:00:00:C5:DA:C0", kam)["ip"] == "192.168.5.194"
    assert discovery.yeni_adres_sec("11-22-33-44-55-66", kam) is None  # baska cihaz: degistirilmez
    assert discovery.yeni_adres_sec("", kam) is None                    # iki aday, MAC yok: tahmin yok
    assert discovery.yeni_adres_sec("", kam[:1])["ip"] == "192.168.5.194"  # tek aday
    assert discovery.yeni_adres_sec("", []) is None


def takip(ayar, bulunan, saat=None):
    bildirimler = []
    t = discovery.AdresTakibi(ayar, bildirimler.append, bul=lambda: bulunan, mac_al=lambda ip, port: "",
                              saat=saat or (lambda: 1000.0))
    return t, bildirimler


def test_adres_degisince_kendiliginden_duzelir():
    ayar = ayar_dosyasi({"kamera_ip": "192.168.1.211", "kamera_mac": "f0-00-00-c5-da-c0"})
    t, bildirim = takip(ayar, {"kameralar": [{"ip": "192.168.5.194", "mac": "f0-00-00-c5-da-c0", "ad": "OPAX"}],
                               "roleler": []})
    durum = {"kamera": False, "role": True}
    assert t.adim(durum) == [] and t.adim(durum) == []   # ilk iki kopukluk: henuz aranmaz
    assert t.adim(durum) == ["kamera"]                   # ucuncu: aranir
    assert t.ara(["kamera"]) and ayar.al("kamera_ip") == "192.168.5.194"
    assert "192.168.1.211 → 192.168.5.194" in bildirim[0] and t.son_olay["yazi"] == bildirim[0]
    assert ayar.al("role_ip") == "192.168.1.200"           # calisan cihaza dokunulmaz


def test_baska_cihaz_ya_da_kapali_ayar_adresi_degistirmez():
    ayar = ayar_dosyasi({"kamera_ip": "192.168.1.211", "kamera_mac": "11-22-33-44-55-66"})
    t, bildirim = takip(ayar, {"kameralar": [{"ip": "192.168.5.194", "mac": "f0-00-00-c5-da-c0"}], "roleler": []})
    assert t.ara(["kamera"]) == [] and ayar.al("kamera_ip") == "192.168.1.211" and not bildirim
    ayar2 = ayar_dosyasi({"otomatik_bul": False})
    t2, _ = takip(ayar2, {})
    for _ in range(5):
        assert t2.adim({"kamera": False, "role": False}) == []


def test_mac_yokken_iki_kamera_varsa_secim_istenir():
    ayar = ayar_dosyasi({"kamera_ip": "192.168.1.211"})
    t, bildirim = takip(ayar, {"kameralar": [{"ip": "192.168.5.194", "mac": "f0-00-00-c5-da-c0"},
                                             {"ip": "192.168.1.30", "mac": "aa-bb-cc-dd-ee-ff"}], "roleler": []})
    t.ara(["kamera"])
    assert ayar.al("kamera_ip") == "192.168.1.211" and "birden fazla" in bildirim[0]


def test_mac_yokken_tek_kamera_secilir_ve_mac_kaydedilir():
    ayar = ayar_dosyasi({"kamera_ip": "192.168.1.168"})
    t, _ = takip(ayar, {"kameralar": [{"ip": "192.168.5.194", "mac": "f0-00-00-c5-da-c0"}], "roleler": []})
    t.ara(["kamera"])
    assert ayar.al("kamera_ip") == "192.168.5.194" and ayar.al("kamera_mac") == "f0-00-00-c5-da-c0"


def test_taramalar_arasi_beklenir():
    zaman = [1000.0]
    ayar = ayar_dosyasi({})
    t, _ = takip(ayar, {"kameralar": [], "roleler": []}, saat=lambda: zaman[0])
    kopuk = {"kamera": False, "role": True}
    for _ in range(3):
        t.adim(kopuk)
    t.ara(["kamera"])
    zaman[0] += 60
    assert t.adim(kopuk) == []          # 5 dk dolmadan yeniden taranmaz
    zaman[0] += 300
    assert t.adim(kopuk) == ["kamera"]


def test_calisan_cihazin_mac_i_bir_kez_kaydedilir():
    ayar = ayar_dosyasi({})
    sorgu = []
    t = discovery.AdresTakibi(ayar, print, bul=dict, mac_al=lambda ip, port: sorgu.append(ip) or "04-ee-e8-1d-58-43")
    t.adim({"kamera": False, "role": True})
    t.adim({"kamera": False, "role": True})
    assert ayar.al("role_mac") == "04-ee-e8-1d-58-43" and sorgu == ["192.168.1.200"]


def test_mac_ayari_denetlenir():
    assert settings.denetle({"kamera_mac": "F0:00:00:C5:DA:C0"}) == {"kamera_mac": "f0-00-00-c5-da-c0"}
    assert settings.denetle({"role_mac": ""}) == {"role_mac": ""}
    for kotu in ("f0-00-00", "zz-00-00-c5-da-c0", 5):
        try:
            settings.denetle({"kamera_mac": kotu})
            raise AssertionError(f"kabul edilmemeliydi: {kotu}")
        except ValueError:
            pass
    eski = ayar_dosyasi({"kamera_ip": "192.168.1.211", "role_ip": "192.168.1.200"})  # MAC alanlari olmayan dosya
    h = eski.hepsi()
    assert h["kamera_mac"] == "" and h["otomatik_bul"] is True and h["kamera_ip"] == "192.168.1.211"


def test_role_adresi_her_istekte_ayardan_okunur():
    from app.adapters.relay import RoleKarti

    adres = ["192.168.1.200"]
    k = RoleKarti(ip_al=lambda: adres[0])
    assert k.ip == "192.168.1.200"
    adres[0] = "192.168.5.20"
    assert k.ip == "192.168.5.20"
    assert RoleKarti("10.0.0.9").ip == "10.0.0.9"


def test_ipaddress_kullanimi():  # taranan adres sayisi sinirli kalmali (buyuk aglar /24'e indirilir)
    aglar = discovery.taranacak_aglar([{"ad": "Ethernet", "aciklama": "x", "ip": "172.16.4.9", "onek": 12}])
    assert aglar[0][0] == ipaddress.IPv4Network("172.16.4.0/24")


if __name__ == "__main__":
    testler = [(ad, f) for ad, f in globals().items() if ad.startswith("test_")]
    hata = 0
    for ad, f in testler:
        try:
            f()
            print(f"GECTI  {ad}")
        except AssertionError as e:
            hata += 1
            print(f"KALDI  {ad}: {e}")
    print(f"\n{len(testler) - hata}/{len(testler)} test gecti")
    raise SystemExit(1 if hata else 0)
