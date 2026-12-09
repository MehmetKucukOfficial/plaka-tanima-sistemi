"""Kamera saati testleri (sahte kamera; aga cikilmaz).   Calistir: python tests/test_camera_clock.py"""
import contextlib
import datetime
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.adapters import camera_config as c

SIMDI = datetime.datetime(2026, 12, 3, 9, 5, 7, tzinfo=datetime.timezone.utc)


class Sahte:
    def __init__(self, saat, cevap="<SetSystemDateAndTimeResponse/>"):
        self.saat, self.cevap, self.yazilan = saat, cevap, []

    def soap(self, servis, govde):
        assert servis == "device_service"
        if "GetSystem" in govde:
            s = self.saat
            return s and (f"<tt:LocalDateTime><tt:Hour>0</tt:Hour></tt:LocalDateTime><tt:UTCDateTime><tt:Time><tt:Hour>{s.hour}</tt:Hour>"
                          f"<tt:Minute>{s.minute}</tt:Minute><tt:Second>{s.second}</tt:Second></tt:Time><tt:Date><tt:Year>{s.year}</tt:Year>"
                          f"<tt:Month>{s.month}</tt:Month><tt:Day>{s.day}</tt:Day></tt:Date></tt:UTCDateTime>") or "<Fault/>"
        self.yazilan.append(govde)
        return self.cevap


def test_dogru_saate_dokunulmaz():
    k = Sahte(SIMDI - datetime.timedelta(seconds=20))
    assert c.saati_duzelt(k, SIMDI) == "dogru" and not k.yazilan


def test_bozuk_saat_duzeltilir():
    k = Sahte(datetime.datetime(2018, 1, 1))
    k.saat = k.saat.replace(tzinfo=datetime.timezone.utc)
    assert c.saati_duzelt(k, SIMDI) == "duzeltildi"
    g = k.yazilan[0]
    assert "<tt:Year>2026<" in g and "<tt:Hour>9<" in g and "<tt:Day>3<" in g and "TRT-3" in g


def test_okunamazsa_ve_bilgisayar_bozuksa_yazilmaz():
    k = Sahte(None)
    assert c.saati_duzelt(k, SIMDI) == "okunamadi" and not k.yazilan
    k = Sahte(SIMDI)
    assert c.saati_duzelt(k, SIMDI.replace(year=2018)) == "bilgisayar_saati_yanlis" and not k.yazilan


def test_dongu_hatada_durmaz_ve_kimlik_yazdirmaz():
    class Bitti(BaseException):
        pass
    sureler, eski = [], c.Kamera
    sirali = [Sahte(SIMDI.replace(year=2018), "<Fault>gizliAd</Fault>"), None]

    def kamera(*_, **__):
        k = sirali.pop(0)
        if k is None:
            raise OSError("gizliAd")
        return k

    def bekle(sn):
        sureler.append(sn)
        if len(sureler) == 2:
            raise Bitti
    c.Kamera = kamera
    cikti = io.StringIO()
    try:
        with contextlib.redirect_stdout(cikti):
            c.saat_dongusu(lambda: ("gizliAd", "x"), bekle)
    except Bitti:
        pass
    finally:
        c.Kamera = eski
    assert sureler == [6 * 3600, 600] and "gizliAd" not in cikti.getvalue() and "kabul_edilmedi" in cikti.getvalue()


if __name__ == "__main__":
    for ad, f in list(globals().items()):
        if ad.startswith("test_"):
            f()
            print("  tamam:", ad)
