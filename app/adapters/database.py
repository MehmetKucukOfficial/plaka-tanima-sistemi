"""SQLite veritabani: sema surumleri ve eski izinli_plakalar.csv dosyasinin tasinmasi.

- Sema surumu PRAGMA user_version'da tutulur; SEMALAR listesine eklenen her adim bir kez calisir.
- Calisirken baglanti 'rw' kipinde acilir: dosya silinirse sessizce BOS veritabani olusmaz, hata verir.
- CSV tasima tek islemdir (ya hepsi ya hic) ve bir kez yapilir. Asil CSV silinmez, yedek klasorune alinir.
"""
from __future__ import annotations

import csv
import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app.adapters.file_lock import kilitli
from app.domain.plate_rules import temizle

SEMALAR = [
    # 1: daireler + araclar (izinli liste). Arac silinince satir kalir, 'silinme' dolar: plaka el degistirirse
    #    kimin hangi tarihler arasinda kullandigi bilinir. Ayni anda bir plakadan yalnizca bir gecerli kayit olur.
    """
    CREATE TABLE meta (anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
    CREATE TABLE daireler (id INTEGER PRIMARY KEY, ad TEXT NOT NULL UNIQUE);
    CREATE TABLE araclar (
        id INTEGER PRIMARY KEY,
        plaka TEXT NOT NULL,
        ad TEXT NOT NULL DEFAULT '',
        baslangic TEXT NOT NULL DEFAULT '',
        bitis TEXT NOT NULL DEFAULT '',
        notu TEXT NOT NULL DEFAULT '',
        daire_id INTEGER REFERENCES daireler(id),
        eklenme TEXT NOT NULL,
        silinme TEXT
    );
    CREATE UNIQUE INDEX araclar_gecerli_plaka ON araclar(plaka) WHERE silinme IS NULL;
    """,
    # 2: hesaplar, oturumlar, islem kaydi. Oturumun kendisi degil ozeti saklanir: dosya calinsa da oturum acilamaz.
    """
    CREATE TABLE kisiler (
        id INTEGER PRIMARY KEY,
        kullanici TEXT NOT NULL UNIQUE,
        ad TEXT NOT NULL DEFAULT '',
        rol TEXT NOT NULL CHECK (rol IN ('yonetici', 'gorevli', 'sakin')),
        sifre TEXT NOT NULL,
        daire_id INTEGER REFERENCES daireler(id),
        aktif INTEGER NOT NULL DEFAULT 1,
        eklenme TEXT NOT NULL
    );
    CREATE TABLE oturumlar (
        ozet TEXT PRIMARY KEY,
        kisi_id INTEGER NOT NULL REFERENCES kisiler(id) ON DELETE CASCADE,
        bitis REAL NOT NULL
    );
    CREATE TABLE islemler (
        id INTEGER PRIMARY KEY,
        zaman TEXT NOT NULL,
        kullanici TEXT NOT NULL,
        rol TEXT NOT NULL,
        ip TEXT NOT NULL,
        islem TEXT NOT NULL,
        ayrinti TEXT NOT NULL DEFAULT '',
        sonuc TEXT NOT NULL
    );
    CREATE INDEX islemler_zaman ON islemler(zaman);
    """,
    # 3: kayit ol ekrani. onay = 0: yonetici onayi bekliyor. daire_notu: kisinin kendi yazdigi, dogrulanmamis daire
    """
    ALTER TABLE kisiler ADD COLUMN onay INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE kisiler ADD COLUMN daire_notu TEXT NOT NULL DEFAULT '';
    """,
    # 4: e-posta bildirimi. postalar = gonderilecekler kuyrugu, sifre_kodlari = tek kullanimlik sifre yenileme kodu
    """
    ALTER TABLE kisiler ADD COLUMN eposta TEXT NOT NULL DEFAULT '';
    ALTER TABLE kisiler ADD COLUMN son_uyari REAL NOT NULL DEFAULT 0;
    CREATE TABLE sifre_kodlari (
        kisi_id INTEGER PRIMARY KEY REFERENCES kisiler(id) ON DELETE CASCADE,
        ozet TEXT NOT NULL,
        bitis REAL NOT NULL,
        deneme INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE postalar (
        id INTEGER PRIMARY KEY,
        kime TEXT NOT NULL,
        konu TEXT NOT NULL,
        metin TEXT NOT NULL,
        son REAL NOT NULL,
        sonraki REAL NOT NULL,
        deneme INTEGER NOT NULL DEFAULT 0
    );
    """,
    # 5: bulutun aldigini onayladigi gecis satirlari (bkz. door_sync.py)
    """
    CREATE TABLE buluta_giden (ozet TEXT PRIMARY KEY);
    """,
    # 6: kurtarma kodunun ozeti (bos: kod yok). Kodun kendisi saklanmaz.
    """
    ALTER TABLE kisiler ADD COLUMN kurtarma TEXT NOT NULL DEFAULT '';
    """,
    # 7: sakin ekrani. istekler = arac/misafir istekleri (onaylanmadan kapiyi acmaz), acmalar = sakinin telefondan actiklari
    #    daire_zamani: kisi daireye ne zaman yerlesti, onceki oturanin gecmisini gormesin
    """
    ALTER TABLE kisiler ADD COLUMN daire_zamani TEXT NOT NULL DEFAULT '';
    UPDATE kisiler SET daire_zamani = datetime('now', 'localtime') WHERE daire_id IS NOT NULL;
    CREATE TABLE istekler (
        id INTEGER PRIMARY KEY,
        kisi_id INTEGER NOT NULL REFERENCES kisiler(id) ON DELETE CASCADE,
        daire_id INTEGER NOT NULL REFERENCES daireler(id),
        tur TEXT NOT NULL CHECK (tur IN ('arac', 'misafir')),
        plaka TEXT NOT NULL,
        ad TEXT NOT NULL,
        baslangic TEXT NOT NULL DEFAULT '',
        bitis TEXT NOT NULL DEFAULT '',
        durum TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor', 'onaylandi', 'reddedildi', 'iptal')),
        zaman TEXT NOT NULL,
        arac_id INTEGER REFERENCES araclar(id) ON DELETE SET NULL
    );
    CREATE INDEX istekler_durum ON istekler(durum);
    CREATE TABLE acmalar (
        id INTEGER PRIMARY KEY,
        kisi_id INTEGER NOT NULL REFERENCES kisiler(id) ON DELETE CASCADE,
        zaman TEXT NOT NULL
    );
    CREATE INDEX acmalar_kisi ON acmalar(kisi_id, zaman);
    """,
    # 8: site yapisi ve gorevli islemleri.
    #    daireler: blok/kat/durum ve daireye ozel arac hakki (NULL = ayarlardaki varsayilan). Daire adi tekil kalir.
    #    araclar: marka/model/renk/tip; aktif = 0 kaydi silmeden gecici olarak kapatir (pasif arac kapiyi acmaz).
    #    daire_kisileri: malik/kiraci/sakin bilgisi; kisi cikinca silinmez, 'bitis' dolar (kim ne zaman oturdu belli).
    #    ziyaretciler / kargolar: gorevlinin elle tuttugu kayitlar; kaydi kimin actigi 'gorevli' alaninda.
    """
    ALTER TABLE daireler ADD COLUMN blok TEXT NOT NULL DEFAULT '';
    ALTER TABLE daireler ADD COLUMN kat TEXT NOT NULL DEFAULT '';
    ALTER TABLE daireler ADD COLUMN durum TEXT NOT NULL DEFAULT 'dolu';
    ALTER TABLE daireler ADD COLUMN arac_hakki INTEGER;
    ALTER TABLE araclar ADD COLUMN marka TEXT NOT NULL DEFAULT '';
    ALTER TABLE araclar ADD COLUMN model TEXT NOT NULL DEFAULT '';
    ALTER TABLE araclar ADD COLUMN renk TEXT NOT NULL DEFAULT '';
    ALTER TABLE araclar ADD COLUMN tip TEXT NOT NULL DEFAULT '';
    ALTER TABLE araclar ADD COLUMN aktif INTEGER NOT NULL DEFAULT 1;
    CREATE TABLE daire_kisileri (
        id INTEGER PRIMARY KEY,
        daire_id INTEGER NOT NULL REFERENCES daireler(id),
        tur TEXT NOT NULL CHECK (tur IN ('malik', 'kiraci', 'sakin')),
        ad TEXT NOT NULL,
        telefon TEXT NOT NULL DEFAULT '',
        eposta TEXT NOT NULL DEFAULT '',
        baslangic TEXT NOT NULL DEFAULT '',
        bitis TEXT NOT NULL DEFAULT '',
        eklenme TEXT NOT NULL
    );
    CREATE INDEX daire_kisileri_daire ON daire_kisileri(daire_id);
    CREATE TABLE ziyaretciler (
        id INTEGER PRIMARY KEY,
        ad TEXT NOT NULL,
        daire_id INTEGER REFERENCES daireler(id) ON DELETE SET NULL,
        plaka TEXT NOT NULL DEFAULT '',
        telefon TEXT NOT NULL DEFAULT '',
        neden TEXT NOT NULL DEFAULT '',
        giris TEXT NOT NULL,
        cikis TEXT NOT NULL DEFAULT '',
        gorevli TEXT NOT NULL
    );
    CREATE INDEX ziyaretciler_giris ON ziyaretciler(giris);
    CREATE TABLE kargolar (
        id INTEGER PRIMARY KEY,
        daire_id INTEGER REFERENCES daireler(id) ON DELETE SET NULL,
        alici TEXT NOT NULL DEFAULT '',
        firma TEXT NOT NULL DEFAULT '',
        tur TEXT NOT NULL DEFAULT 'kargo' CHECK (tur IN ('kargo', 'kurye', 'yemek', 'diger')),
        gelis TEXT NOT NULL,
        durum TEXT NOT NULL DEFAULT 'bekliyor' CHECK (durum IN ('bekliyor', 'teslim', 'iade')),
        teslim TEXT NOT NULL DEFAULT '',
        teslim_alan TEXT NOT NULL DEFAULT '',
        aciklama TEXT NOT NULL DEFAULT '',
        gorevli TEXT NOT NULL,
        teslim_eden TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX kargolar_durum ON kargolar(durum, gelis);
    """,
]


def simdi() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def baglan(yol: str, olustur: bool = False, yaz: bool = False):
    """Tek islemlik baglanti: hata olursa geri alinir, her durumda kapatilir."""
    adres = Path(os.path.abspath(yol)).as_uri() + ("?mode=rwc" if olustur else "?mode=rw")
    b = sqlite3.connect(adres, uri=True, timeout=10, isolation_level=None)
    try:
        b.row_factory = sqlite3.Row
        b.execute("PRAGMA foreign_keys = ON")
        b.execute("BEGIN IMMEDIATE" if olustur or yaz else "BEGIN")
        try:
            yield b
        except BaseException:
            b.execute("ROLLBACK")
            raise
        b.execute("COMMIT")
    finally:
        b.close()


def _calistir(b, metin: str):
    # executescript acik islemi kendisi bitirdigi icin kullanilmaz; adimlar ayni islem icinde kalmali
    for komut in metin.split(";"):
        if komut.strip():
            b.execute(komut)


def hazirla(yol: str, csv_yolu: str | None = None) -> int:
    """Veritabanini olusturur/gunceller; csv_yolu verilirse bir kez tasir. Tasinan plaka sayisini dondurur."""
    os.makedirs(os.path.dirname(os.path.abspath(yol)), exist_ok=True)
    with kilitli(yol, zaman_asimi=30):  # panel ve plaka okuma ayni anda acilabilir
        tasinan, tasindi = 0, False
        with baglan(yol, olustur=True) as b:
            surum = b.execute("PRAGMA user_version").fetchone()[0]
            if surum > len(SEMALAR):
                raise sqlite3.DatabaseError(f"veritabani daha yeni bir surumle olusturulmus (surum {surum})")
            for i in range(surum, len(SEMALAR)):
                _calistir(b, SEMALAR[i])
                b.execute(f"PRAGMA user_version = {i + 1}")
            tasinmis = b.execute("SELECT 1 FROM meta WHERE anahtar = 'csv_tasindi'").fetchone()
            if csv_yolu and os.path.exists(csv_yolu) and not tasinmis:
                kayitlar = _csv_oku(csv_yolu)
                for k in kayitlar:
                    b.execute("INSERT INTO araclar (plaka, ad, baslangic, bitis, notu, eklenme) VALUES (?,?,?,?,?,?)",
                              (k["plaka"], k["ad"], k["baslangic"], k["bitis"], k["not"], simdi()))
                b.execute("INSERT INTO meta VALUES ('csv_tasindi', ?)", (simdi(),))
                tasinan, tasindi = len(kayitlar), True
        if tasindi:  # yalnizca kayit kesinlestikten sonra
            _yedege_al(csv_yolu, os.path.join(os.path.dirname(os.path.abspath(yol)), "yedek"))
        elif csv_yolu and os.path.exists(csv_yolu):
            print(f"UYARI: {os.path.basename(csv_yolu)} artik kullanilmiyor; plakalari panelden yonetin.")
        return tasinan


def _csv_oku(csv_yolu: str) -> list[dict]:
    kayitlar: dict[str, dict] = {}
    with open(csv_yolu, encoding="utf-8-sig", newline="") as f:
        okuyucu = csv.DictReader(f, delimiter=";")
        if "plaka" not in (okuyucu.fieldnames or []):
            raise ValueError(f"{os.path.basename(csv_yolu)}: 'plaka' sutunu yok, tasinmadi")
        for s in okuyucu:
            p = temizle(s.get("plaka") or "")
            if p:  # ayni plaka iki kez varsa sonuncusu gecerli (eski davranis)
                kayitlar[p] = {"plaka": p, **{a: (s.get(a) or "").strip() for a in ("ad", "baslangic", "bitis", "not")}}
    return list(kayitlar.values())


def _yedege_al(csv_yolu: str, klasor: str):
    os.makedirs(klasor, exist_ok=True)
    hedef = os.path.join(klasor, f"izinli_plakalar_{datetime.now():%Y%m%d_%H%M%S}.csv")
    shutil.copy2(csv_yolu, hedef)
    try:
        os.remove(csv_yolu)
    except OSError:
        print(f"UYARI: {os.path.basename(csv_yolu)} acik oldugu icin yerinde kaldi; artik kullanilmiyor. Yedek: {hedef}")
