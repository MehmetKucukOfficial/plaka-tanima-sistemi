"""Raporlar: gecis satirlarini tarihe, plakaya, daireye ve ture gore suzer; daire ozetini cikarir.

Saf hesap: dosya, veritabani ya da ag bilmez. Satirlar (gecisler.csv sozlukleri) ve plaka -> daire
eslemesi disaridan verilir. Dosyaya (Excel/CSV) yazmak panelin isidir.
"""
from __future__ import annotations

from datetime import date

# rapor turu -> o turde hangi gecis satirlari var
TURLER = {
    "gecis": "Tüm geçişler",
    "giris": "Kameradan girişler (bariyer açıldı)",
    "izinsiz": "İzinsiz araç denemeleri",
    "elle": "Elle yapılan işlemler",
    "cikis": "Çıkışlar",
}
GECIS_SUTUNLARI = [("tarih", "Tarih"), ("saat", "Saat"), ("plaka", "Plaka"), ("daire", "Daire"), ("tur", "Tür"),
                   ("bariyer", "Kapı"), ("olay", "Kaynak"), ("ortalama_guven", "Okuma güveni")]


def tur_bul(s: dict) -> str:
    """Bir gecis satirinin turu: cikis | elle | izinsiz | giris | diger."""
    olay, plaka, bariyer = s.get("olay") or "", s.get("plaka") or "", s.get("bariyer") or ""
    if olay.startswith("cikis"):
        return "cikis"
    if plaka in ("", "-") or "elle" in olay or olay.startswith("manuel"):
        return "elle"
    if bariyer == "IZINSIZ":
        return "izinsiz"
    if bariyer in ("ACILDI", "IZINLI_TEST", "IZINLI_ACILMADI"):
        return "giris"
    return "diger"


def _kompakt(p: str) -> str:
    return "".join((p or "").split()).upper()


def gecisler(satirlar: list[dict], tur: str = "gecis", bas: str = "", bit: str = "", plaka: str = "",
             daire: str = "", daireler: dict[str, str] | None = None) -> list[dict]:
    """Suzulmus satirlar (en yeni ustte). daireler: kompakt plaka -> daire adi (bugunku liste)."""
    if tur not in TURLER:
        raise ValueError("Bilinmeyen rapor türü")
    for t in (bas, bit):
        if t:
            date.fromisoformat(t)  # bicim hatasi ValueError
    daireler = daireler or {}
    aranan = _kompakt(plaka)
    sonuc = []
    for s in satirlar:
        t = s.get("tarih") or ""
        if (bas and t < bas) or (bit and t > bit):
            continue
        s_tur = tur_bul(s)
        if tur != "gecis" and s_tur != tur:
            continue
        p = _kompakt(s.get("plaka"))
        if aranan and aranan not in p:
            continue
        d = daireler.get(p, "")
        if daire and d != daire:
            continue
        sonuc.append(s | {"daire": d, "tur": s_tur})
    sonuc.reverse()
    return sonuc


def daire_ozeti(satirlar: list[dict]) -> list[dict]:
    """gecisler() ciktisindan daire basina giris ve izinsiz sayisi (dairesi olmayanlar 'Dairesiz')."""
    ozet: dict[str, dict] = {}
    for s in satirlar:
        if s["tur"] not in ("giris", "izinsiz"):
            continue
        d = s.get("daire") or "Dairesiz"
        o = ozet.setdefault(d, {"daire": d, "giris": 0, "izinsiz": 0, "plaka": set()})
        o[s["tur"]] += 1
        o["plaka"].add(_kompakt(s.get("plaka")))
    return [o | {"plaka": len(o["plaka"])} for o in sorted(ozet.values(), key=lambda o: (-o["giris"], o["daire"]))]
