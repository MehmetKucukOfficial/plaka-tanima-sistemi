# Plaka Tanıma Sistemi (Ar-Ge / Fizibilite)

Giriş noktasında IP kamera plakayı okur; plaka izinli listedeyse Modbus röle kartı üzerinden bariyer açılır.

```
[OPAX-7003 IP Kamera] --RTSP--> [Bilgisayar: plaka_oku.py] --Modbus TCP--> [Waveshare Röle Kartı] --CH1--> Bariyer
```

## Durum

| Parça | Durum |
|---|---|
| Röle kartı (Waveshare Modbus POE ETH Relay B) | Çalışıyor – CH1 bilgisayardan açılıp kapanıyor |
| IP kamera (OPAX-7003, 3 MP) | Görüntü alınıyor (RTSP) |
| Plaka okuma | İlk sürüm çalışıyor – gerçek plakalarla test sürüyor |
| İzinli liste + web paneli | Planlanıyor |

## Donanım ve ağ

| Cihaz | IP | Port |
|---|---|---|
| Röle kartı | 192.168.1.200 | Modbus TCP 502 |
| IP kamera | 192.168.1.211 | RTSP 554 (`/stream0` ana, `/stream1` alt akış), ONVIF 80 |
| Bilgisayar (Ethernet) | 192.168.1.50 | – |

## Kurulum

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `plaka_oku.py` | Kameradan canlı ya da resimden plaka okur, Türk plaka formatına göre doğrular, çoklu kare oylaması yapar |
| `kamera_isik.py` | Kameranın gece/gündüz modunu (ışıklarını) ONVIF ile değiştirir |
| `role_test.ps1` | Röle kartını Modbus TCP ile test eder (durum, aç, kapat, darbe) |
| `ag_duzelt.ps1` | Ev ağı ile cihaz ağı aynı adres aralığındayken sadece kamera ve röle trafiğini kabloya yönlendirir |
| `Plaka_Tanima_Sistemi_Plani.md` | Ayrıntılı sistem ve fizibilite planı |

## Kullanım

```powershell
# Kameradan canlı (kullanıcı adı/şifre çalışırken sorulur)
.\.venv\Scripts\python.exe plaka_oku.py

# Tek resim ya da klasör
.\.venv\Scripts\python.exe plaka_oku.py --resim ornek.jpg
.\.venv\Scripts\python.exe plaka_oku.py --klasor test_resimleri

# Röle kartı
.\role_test.ps1 durum
.\role_test.ps1 darbe 1 1000

# Kamera ışıkları
.\.venv\Scripts\python.exe kamera_isik.py gunduz
```

## Güvenlik ve KVKK

- Kamera şifresi koda yazılmaz; programlar çalışırken sorar.
- Kameranın fabrika şifresi değiştirilmelidir.
- Plaka fotoğrafları kişisel veridir: `kayitlar/` ve `test_resimleri/` depoya eklenmez.
