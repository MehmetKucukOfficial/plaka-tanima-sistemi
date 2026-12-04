"""Plaka turu: Turk plakasi mi, yabanci plaka mi?

Kullanilan ipuclari:
  1. Soldaki mavi serit (TR ve AB plakalarinda bulunur) -> goruntuden HSV renk analiziyle
  2. OCR modelinin ulke tahmini (cct-s-v2-global modeli ulke de tahmin eder)
  3. Turk plaka kurallari (il kodu 01-81, harf/rakam sayisi kombinasyonu, Q/W/X kullanilmaz)
"""
from __future__ import annotations

import re

import cv2
import numpy as np

# Turk plaka bicimleri: il kodu + (1 harf + 4-5 rakam | 2 harf + 2-4 rakam | 3 harf + 2-3 rakam)
# 2 harf + 2 rakam (34 AB 12) sahada goruldu (kullanici ruhsattan dogruladi, 2026-12-04).
_TR_DESEN = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])(?:([A-Z])(\d{4,5})|([A-Z]{2})(\d{2,4})|([A-Z]{3})(\d{2,3}))$")
_TR_YASAK_HARF = set("QWX")
RAKAMA = {"O": "0", "D": "0", "Q": "0", "U": "0", "I": "1", "L": "1", "J": "1", "Z": "2", "S": "5",
          "B": "8", "G": "6", "T": "7", "A": "4"}
# Il kodunda sadece cok sik karisan sekiller duzeltilir (A->4, T->7 gibi riskli donusumler yok)
IL_RAKAMA = {"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"}
HARFE = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B", "6": "G", "4": "A", "7": "T"}
TR_ULKE_ADLARI = {"turkey", "turkiye", "türkiye", "tr"}

MAVI_ESIK = 0.35          # sol seritteki piksellerin bu orani maviyse "mavi serit var"
YABANCI_MIN_GUVEN = 0.90  # yabanci plaka icin OCR guveni
YABANCI_ULKE_GUVEN = 0.70  # ... ve ulke tahmini guveni
YABANCI_BILINMEYEN_GUVEN = 0.97  # ulke tahmin edilemezse yabanci plaka icin cok yuksek OCR guveni gerekir


def tr_gecerli(kompakt: str) -> bool:
    return bool(kompakt) and bool(_TR_DESEN.match(kompakt)) and not (_TR_YASAK_HARF & set(kompakt))


def tr_parcala(kompakt: str):
    m = _TR_DESEN.match(kompakt or "")
    if not m:
        return None
    il = m.group(1)
    harf = m.group(2) or m.group(4) or m.group(6)
    rakam = m.group(3) or m.group(5) or m.group(7)
    return il, harf, rakam


def tr_bicimle(kompakt: str) -> str:
    p = tr_parcala(kompakt)
    return " ".join(p) if p else kompakt


def temizle(metin: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (metin or "").upper())


def tr_duzelt(metin: str) -> str | None:
    """OCR metnini Turk plaka kurallarina gore duzeltir; olmuyorsa None.

    Il kodu ve son kisim rakam, ortadaki kisim harf olmak zorunda: O/0, I/1, B/8 gibi karisikliklar
    pozisyona gore duzeltilir. Birden fazla bolme denenir, kurallara uyan ilk sonuc secilir.
    """
    t = temizle(metin)
    if not 5 <= len(t) <= 9:
        return None
    if t[0].isalpha() and t[1].isalpha():
        return None  # il kodunun iki hanesi de harf okunduysa buyuk ihtimalle yabanci plaka (ornek: SDY4989)
    il = "".join(IL_RAKAMA.get(c, c) for c in t[:2])
    govde = t[2:]
    okunan = min(3, len(re.match(r"^[A-Z]*", govde).group(0)))  # OCR'in harf olarak okudugu bas kisim
    # Once OCR'in okudugu harf sayisi (en az donusum), sonra digerleri
    sira = ([okunan] if okunan >= 1 else []) + [n for n in (2, 1, 3) if n != okunan]
    for n in sira:
        if len(govde) <= n:
            continue
        aday = (il + "".join(HARFE.get(c, c) for c in govde[:n])
                + "".join(RAKAMA.get(c, c) for c in govde[n:]))
        if tr_gecerli(aday):
            return aday
    return None


def yabanci_gecerli(kompakt: str) -> bool:
    return bool(re.match(r"^[A-Z0-9]{4,10}$", kompakt or "")) and any(c.isdigit() for c in kompakt) \
        and any(c.isalpha() for c in kompakt)


def mavi_serit_orani(parca) -> float:
    """Plakanin sol %14'luk kismindaki mavi piksel orani (TR/AB seridi)."""
    if parca is None or parca.size == 0:
        return 0.0
    h, w = parca.shape[:2]
    sol = parca[int(h * 0.1):int(h * 0.9), :max(2, int(w * 0.14))]
    hsv = cv2.cvtColor(sol, cv2.COLOR_BGR2HSV)
    mavi = (hsv[..., 0] >= 95) & (hsv[..., 0] <= 130) & (hsv[..., 1] >= 80) & (hsv[..., 2] >= 50)
    return float(mavi.mean())


def ulke_tr_mi(ulke: str | None) -> bool:
    return (ulke or "").strip().lower() in TR_ULKE_ADLARI


def sinifla(ham: str, guven: float, ulke: str | None, ulke_guven: float | None, mavi_oran: float):
    """(tur, kompakt, ulke_adi) dondurur. tur: 'TR' | 'YABANCI' | None (oylanmaz)."""
    tr = tr_duzelt(ham)
    mavi = mavi_oran >= MAVI_ESIK
    ulke_guven = ulke_guven or 0.0
    baska_ulke_kesin = ulke and not ulke_tr_mi(ulke) and ulke_guven >= YABANCI_ULKE_GUVEN

    t = temizle(ham)
    il_rakam = len(t) >= 2 and t[:2].isdigit()  # 01-81 il koduyla baslayan plaka yabanci olarak nadir
    if tr and (il_rakam or mavi or not baska_ulke_kesin):
        return "TR", tr, "Turkiye"
    if baska_ulke_kesin and guven >= YABANCI_MIN_GUVEN and yabanci_gecerli(t):
        return "YABANCI", t, ulke
    ulke_bilinmiyor = not ulke or ulke.strip().lower() in ("unknown", "none", "") or ulke_guven < YABANCI_ULKE_GUVEN
    if not tr and ulke_bilinmiyor and guven >= YABANCI_BILINMEYEN_GUVEN and yabanci_gecerli(t):
        return "YABANCI", t, "Bilinmiyor"
    if tr:  # model baska ulke diyor ama yabanci sartlari saglanmiyor; TR kurallarina uyuyorsa TR say
        return "TR", tr, "Turkiye"
    return None, None, ulke


def gecerli(kompakt: str) -> bool:
    """Takipcinin karar dogrulamasi: TR kurallarina ya da genel yabanci plaka bicimine uyuyor mu."""
    return tr_gecerli(kompakt) or yabanci_gecerli(kompakt)


def bicimle(kompakt: str) -> str:
    return tr_bicimle(kompakt) if tr_gecerli(kompakt) else kompakt
