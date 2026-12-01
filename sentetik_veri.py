"""Etiketli sentetik plaka resimleri uretir (degerlendirme aracinin denemesi icin).

UYARI: Yazi tipi gercek plaka yazi tipi degildir; buradan cikan skor gercek dunya dogrulugu DEGILDIR.
Gercek skor icin gercek arac fotograflari kullanin (bkz. degerlendir.py).

Kullanim: .venv\\Scripts\\python.exe sentetik_veri.py sentetik_test 60
"""
import os
import random
import sys

import cv2
import numpy as np

HARFLER = "ABCDEFGHIJKLMNOPRSTUVYZ"  # TR plakalarinda Q, W, X yok


def tr_plaka(r: random.Random) -> str:
    il = f"{r.randint(1, 81):02d}"
    n = r.choice([1, 2, 3])
    harf = "".join(r.choice(HARFLER) for _ in range(n))
    rakam_sayisi = {1: r.choice([4, 5]), 2: r.choice([3, 4]), 3: r.choice([2, 3])}[n]
    rakam = str(r.randint(10 ** (rakam_sayisi - 1), 10 ** rakam_sayisi - 1))
    return il + harf + rakam


def yabanci_plaka(r: random.Random):
    tur = r.choice(["DE", "UK"])
    if tur == "DE":
        return tur, r.choice("BMKHS") + "".join(r.choice("ABCDEFGHKLMNPRSTUVWXYZ") for _ in range(2)) + str(r.randint(100, 9999))
    return tur, "".join(r.choice("ABCDEFGHKLMNPRSTVWXY") for _ in range(2)) + f"{r.randint(10, 99)}" + \
        "".join(r.choice("ABCDEFGHJKLMNPRSTVWXYZ") for _ in range(3))


def bicim(k: str, tur: str) -> str:
    if tur == "TR":
        import re
        m = re.match(r"^(\d\d)([A-Z]+)(\d+)$", k)
        return f"{m.group(1)} {m.group(2)} {m.group(3)}"
    if tur == "DE":
        return f"{k[0]} {k[1:3]} {k[3:]}"
    return f"{k[:4]} {k[4:]}"


def plaka_ciz(metin: str, tur: str):
    w, h = 520, 112
    zemin = (0, 210, 245) if tur == "UK" else (245, 245, 245)
    img = np.full((h, w, 3), zemin, np.uint8)
    cv2.rectangle(img, (2, 2), (w - 3, h - 3), (20, 20, 20), 4)
    sol = 8
    if tur in ("TR", "DE"):
        cv2.rectangle(img, (6, 6), (52, h - 7), (150, 55, 0), -1)
        cv2.putText(img, "TR" if tur == "TR" else "D", (10, h - 18), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        sol = 60
    olcek = 2.1
    (tw, th), _ = cv2.getTextSize(metin, cv2.FONT_HERSHEY_DUPLEX, olcek, 5)
    olcek *= min(1.0, (w - sol - 16) / tw)
    (tw, th), _ = cv2.getTextSize(metin, cv2.FONT_HERSHEY_DUPLEX, olcek, 5)
    x = sol + (w - sol - tw) // 2
    cv2.putText(img, metin, (x, (h + th) // 2), cv2.FONT_HERSHEY_DUPLEX, olcek, (15, 15, 15), 5)
    return img


def sahne(plaka, r: random.Random):
    H, W = 720, 1280
    img = np.full((H, W, 3), (r.randint(60, 130),) * 3, np.uint8)
    cv2.rectangle(img, (280, 180), (1000, 640), (r.randint(20, 200), r.randint(20, 200), r.randint(20, 200)), -1)
    olcek = r.uniform(0.45, 1.0)
    p = cv2.resize(plaka, None, fx=olcek, fy=olcek)
    aci = r.uniform(-6, 6)
    M = cv2.getRotationMatrix2D((p.shape[1] / 2, p.shape[0] / 2), aci, 1.0)
    p = cv2.warpAffine(p, M, (p.shape[1], p.shape[0]), borderMode=cv2.BORDER_REPLICATE)
    y, x = r.randint(400, H - p.shape[0] - 20), r.randint(300, 980 - p.shape[1])
    img[y:y + p.shape[0], x:x + p.shape[1]] = p
    parlaklik = r.uniform(0.6, 1.35)
    img = np.clip(img.astype(np.float32) * parlaklik, 0, 255).astype(np.uint8)
    if r.random() < 0.4:
        k = r.choice([3, 5, 7])
        img = cv2.GaussianBlur(img, (k, k), 0)
    gurultu = np.random.default_rng(r.randint(0, 10 ** 6)).normal(0, r.uniform(0, 8), img.shape)
    return np.clip(img + gurultu, 0, 255).astype(np.uint8)


def main():
    hedef = sys.argv[1] if len(sys.argv) > 1 else "sentetik_test"
    adet = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    os.makedirs(hedef, exist_ok=True)
    r = random.Random(42)
    for i in range(adet):
        if i % 4 == 3:
            tur, k = yabanci_plaka(r)
        else:
            tur, k = "TR", tr_plaka(r)
        resim = sahne(plaka_ciz(bicim(k, tur), tur), r)
        ok, veri = cv2.imencode(".jpg", resim, [cv2.IMWRITE_JPEG_QUALITY, 90])
        veri.tofile(os.path.join(hedef, f"{k}_{i:03d}.jpg"))
    print(f"{adet} resim uretildi: {hedef}")


if __name__ == "__main__":
    main()
