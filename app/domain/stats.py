"""Panel ozeti: gecis satirlarindan bugunun sayilari, saatlik ve gunluk dagilim.

Saf hesap: dosya ya da ag bilmez; satirlar (gecisler.csv sozlukleri) disaridan verilir.
Elle acmalar (plaka '-') arac sayilmaz, ayri gosterilir. Fotoselin yazdigi cikislar (olay 'cikis ...')
plakasizdir; 'cikis' olarak sayilir.
"""
from __future__ import annotations

from datetime import datetime, timedelta


def _sayi(deger, varsayilan=0.0) -> float:
    try:
        return float(deger)
    except (TypeError, ValueError):
        return varsayilan


def iceride(satirlar: list[dict], simdi: datetime, saat: int = 24) -> dict:
    """Site icindeki araclar: son `saat` icinde kapisi acilarak giren ve cikisi gorulmeyen plakalar.

    Cikista kamera olmadigindan fotosel cikislari plakasizdir: hangi aracin ciktigi bilinmez, sayi
    bunlar kadar dusurulur ve 'tahmini' isaretlenir. Son 7 gundeki daha eski girisler 'cikisi bilinmiyor' sayilir.
    """
    sinir = f"{simdi - timedelta(hours=saat):%Y-%m-%d %H:%M:%S}"
    hafta = f"{simdi - timedelta(days=7):%Y-%m-%d %H:%M:%S}"  # daha eskisi artik ilgilendirmez
    son_giris: dict[str, str] = {}
    plakasiz = 0
    for s in sorted(satirlar, key=lambda s: f"{s.get('tarih', '')} {s.get('saat', '')}"):
        zaman, plaka, olay = f"{s.get('tarih', '')} {s.get('saat', '')}", s.get("plaka", ""), s.get("olay") or ""
        if olay.startswith("cikis"):
            if plaka in ("", "-"):
                plakasiz += zaman >= sinir
            else:
                son_giris.pop(plaka, None)
        elif plaka not in ("", "-") and s.get("bariyer") == "ACILDI":
            son_giris[plaka] = zaman
    yeni = sorted((p for p, z in son_giris.items() if z >= sinir), key=lambda p: son_giris[p], reverse=True)
    return {"sayi": max(0, len(yeni) - plakasiz), "tahmini": plakasiz > 0, "plakalar": yeni,
            "cikisi_bilinmiyor": sum(hafta <= z < sinir for z in son_giris.values())}


def ozet(satirlar: list[dict], simdi: datetime, gun_sayisi: int = 7) -> dict:
    bugun, dun = f"{simdi:%Y-%m-%d}", f"{simdi - timedelta(days=1):%Y-%m-%d}"
    gunler = [f"{simdi - timedelta(days=i):%Y-%m-%d}" for i in range(gun_sayisi - 1, -1, -1)]
    saatlik = {bugun: [0] * 24, dun: [0] * 24}
    gunluk = {g: {"tarih": g, "toplam": 0, "izinsiz": 0} for g in gunler}
    b = {"toplam": 0, "acilan": 0, "izinsiz": 0, "elle": 0, "hata": 0, "cikis": 0}
    plakalar, guvenler, okumalar = set(), [], []
    for s in satirlar:
        tarih, bariyer = s.get("tarih", ""), s.get("bariyer", "")
        if (s.get("olay") or "").startswith("cikis"):
            b["cikis"] += tarih == bugun
            continue
        elle = s.get("plaka", "") in ("", "-")
        if tarih == bugun:
            if elle:
                b["elle"] += 1
            else:
                b["toplam"] += 1
                plakalar.add(s.get("plaka"))
                if "elle" not in (s.get("olay") or ""):  # elle girilen plakanin okuma guveni yok
                    guvenler.append(_sayi(s.get("ortalama_guven")))
                    okumalar.append(_sayi(s.get("okuma_sayisi")))
                if bariyer == "ACILDI":
                    b["acilan"] += 1
                elif bariyer == "IZINSIZ":
                    b["izinsiz"] += 1
            if bariyer == "HATA":
                b["hata"] += 1
        if elle:
            continue
        if tarih in saatlik:
            saat = int(_sayi((s.get("saat") or "0")[:2]))
            if 0 <= saat < 24:
                saatlik[tarih][saat] += 1
        if tarih in gunluk:
            gunluk[tarih]["toplam"] += 1
            gunluk[tarih]["izinsiz"] += bariyer == "IZINSIZ"
    return {
        "bugun": b | {"tekil_plaka": len(plakalar)},
        "saatlik": {"bugun": saatlik[bugun], "dun": saatlik[dun]},
        "gunluk": list(gunluk.values()),
        "kalite": {"ortalama_guven": round(sum(guvenler) / len(guvenler), 2) if guvenler else None,
                   "ortalama_okuma": round(sum(okumalar) / len(okumalar), 1) if okumalar else None},
        "iceride": iceride(satirlar, simdi),
        "saat": f"{simdi:%H:%M:%S}",
    }
