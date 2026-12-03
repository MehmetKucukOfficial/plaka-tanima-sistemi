"""Bina agindan erisim icin yerel HTTPS sertifikasi (data/tls). Windows'un kendi araclariyla uretilir."""
from __future__ import annotations

import ipaddress
import os
import socket
import ssl
import subprocess
import time

BETIK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts", "create_cert.ps1")


def sadece_bu_kullanici(yol: str):
    """Dosyayi yalnizca bu Windows kullanicisi okuyabilsin."""
    if os.name != "nt":
        os.chmod(yol, 0o600)
        return
    kim = f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
    subprocess.run(["icacls", yol, "/inheritance:r", "/grant:r", f"{kim}:F"], check=True, capture_output=True)


def bu_bilgisayarin_adresleri() -> list[str]:
    adlar = ["localhost", "127.0.0.1", socket.gethostname()]
    try:
        adlar += sorted({a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    except OSError:
        pass
    return list(dict.fromkeys(adlar))


def ag_adresi() -> str:
    """Telefonlarin kullanacagi adres: varsayilan ag kartinin IP'si (disari veri gonderilmez)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return socket.gethostname()


def hazirla(klasor: str, adlar: list[str] | None = None) -> tuple[str, str]:
    """(sertifika, anahtar) yollari. Adresler degistiyse ya da sure doluyorsa yeniden uretir."""
    adlar = adlar or bu_bilgisayarin_adresleri()
    os.makedirs(klasor, exist_ok=True)
    crt, key, liste = (os.path.join(klasor, a) for a in ("panel.crt", "panel.key", "adlar.txt"))
    try:
        with open(liste, encoding="utf-8") as f:
            ayni = set(adlar) <= set(f.read().split("\n"))
        if ayni and os.path.getsize(key) and time.time() - os.path.getmtime(crt) < 330 * 86400:
            return crt, key
    except OSError:
        pass
    open(key, "wb").close()
    sadece_bu_kullanici(key)  # icerik yazilmadan once
    ipler = [a for a in adlar if _ip_mi(a)]
    c = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", BETIK, "-Crt", crt, "-Key", key,
                        "-Adlar", ",".join(a for a in adlar if a not in ipler), "-Ipler", ",".join(ipler) or "127.0.0.1"],
                       capture_output=True, text=True, errors="replace", timeout=60)
    if c.returncode != 0:
        raise OSError(f"HTTPS sertifikasi uretilemedi: {c.stderr.strip()[-500:]}")
    with open(liste, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(adlar))
    return crt, key


def _ip_mi(a: str) -> bool:
    try:
        ipaddress.ip_address(a)
        return True
    except ValueError:
        return False


def sar(sunucu, crt: str, key: str):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(crt, key)
    # el sikisma baglantinin kendi is parcaciginda: yavas bir istemci herkesi bekletmesin
    sunucu.socket = ctx.wrap_socket(sunucu.socket, server_side=True, do_handshake_on_connect=False)
