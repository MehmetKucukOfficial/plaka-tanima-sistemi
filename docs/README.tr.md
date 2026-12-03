# Plaka Tanıma Sistemi (Ar-Ge / Fizibilite) — Türkçe kullanım kılavuzu

> İngilizce proje tanıtımı: [README.md](../README.md)

Giriş noktasında IP kamera plakayı okur; plaka izinli listedeyse Modbus röle kartı üzerinden bariyer açılır.

```
[OPAX-7003 IP Kamera] --RTSP--> [Bilgisayar: anpr_service.py] --Modbus TCP--> [Waveshare Röle Kartı] --CH1--> Bariyer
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
# fast-alpr, opencv-python-headless'i de kurar; iki OpenCV paketi ayni klasore kurulup
# python.exe'nin cokmesine yol aciyor. Sadece tam paketi birakin:
.\.venv\Scripts\python.exe -m pip uninstall -y opencv-python opencv-python-headless
.\.venv\Scripts\python.exe -m pip install --no-deps opencv-python==4.12.0.88
```

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `anpr_service.py` | Kameradan canlı ya da resimden plaka okur, Türk plaka formatına göre doğrular; araç başına tek kayıt: `kayitlar/<PLAKA>_<YYYY-AA-GG>_<SS-DD-ss>.jpg` (kırpılmış plaka) + `kayitlar/gecisler.csv` (plaka; tarih; saat; ülke; …) |
| `tracker.py` | Plaka takibi: kareler arası kutu eşleştirme, harf harf ağırlıklı oylama, tekrar kaydı önleme |
| `tests/test_tracker.py` | Takip mantığının kamerasız testleri (`.venv\Scripts\python.exe tests\test_tracker.py`) |
| `plate_rules.py` | TR / yabancı plaka ayrımı: soldaki mavi şerit (renk analizi), modelin ülke tahmini, TR kuralları (il kodu 01–81, harf/rakam sayısı, Q/W/X yok) |
| `tests/test_plate_rules.py` | Plaka türü testleri |
| `evaluate.py` | Doğruluk skoru: etiketli resim klasöründe tespit oranı, tam doğruluk, karakter doğruluğu, süre; rapor `degerlendirme/` altına |
| `roboflow_detector.py` | İsteğe bağlı bulut plaka bulucu (Roboflow `turkish-number-plates/1`). Varsayılan kapalı; canlı modda kullanılmaz. `--dedektor roboflow` ya da `ikisi` ile resim/klasör/ölçüm modlarında. Anahtar `ROBOFLOW_API_KEY` ortam değişkeninden, `Authorization: Bearer` başlığıyla |
| `tests/test_roboflow.py` | Roboflow entegrasyonu testleri (ağ isteği yapmaz) |
| `prepare_dataset.py` | Roboflow (YOLOv8 formatı) setini eğitim verisine çevirir: plakaları keser; harf harf etiketli setlerde plaka yazısını otomatik çıkarır (iki satırlı plaka dahil), sadece plaka kutulu setlerde ön etiketler → `egitim_verisi/<set>/` |
| `labeling.py` | Yarı otomatik etiketleme: fotoğrafları okuyup `etiketler.csv` taslağı yazar, düşük güvenlileri "KONTROL ET" diye başa alır |
| `synthetic_data.py` | Değerlendirme aracını denemek için etiketli sentetik plaka resimleri üretir (gerçek skor yerine geçmez) |

## Doğruluk ölçümü

**Yol A – dosya adı = plaka:** fotoğrafları `test_resimleri/` içine `34ABC123.jpg` (aynı plaka için `34ABC123_2.jpg`) adıyla koyun.

**Yol B – yarı otomatik etiketleme** (kendi fotoğraflarınız ya da Roboflow gibi indirilen, alt klasörlü veri setleri):

```powershell
# 1) Program her fotoğrafı okur, test_resimleri\etiketler.csv taslağı yazar (alt klasörler de taranır)
.\.venv\Scripts\python.exe -m tools.labeling test_resimleri
# 2) etiketler.csv'yi Excel'de açın: her plakayı fotoğrafla karşılaştırın, yanlışları düzeltin,
#    'durum' hücresine OK yazın. Plakası okunamayan/olmayan fotoğrafta plaka hücresini boş bırakın.
# 3) Skor
.\.venv\Scripts\python.exe -m tools.evaluate test_resimleri --hatalari-kaydet
```

Doğrulanmamış (durum ≠ OK) satır varken skor anlamsızdır (program kendi tahminini kendisiyle
karşılaştırır); `evaluate.py` bu durumda uyarı verir. Yeni fotoğraf eklenip `labeling.py` tekrar
çalıştırıldığında, doğrulanmış satırlar korunur.
| `camera_config.py` | Kamera görüntü ayarlarını ONVIF ile okur/değiştirir: `durum`, `plaka` (kısa deklanşör + WDR + gündüz modu, önce yedek alır), `geri`, `gunduz`/`gece`/`oto` |
| `scripts/relay_test.ps1` | Röle kartını Modbus TCP ile test eder (durum, aç, kapat, darbe) |
| `scripts/fix_routes.ps1` | Ev ağı ile cihaz ağı aynı adres aralığındayken sadece kamera ve röle trafiğini kabloya yönlendirir |
| `docs/feasibility-plan.tr.md` | Ayrıntılı sistem ve fizibilite planı |

## Kullanım

```powershell
# Kameradan canlı (kullanıcı adı/şifre çalışırken sorulur)
.\.venv\Scripts\python.exe anpr_service.py

# Tek resim ya da klasör
.\.venv\Scripts\python.exe anpr_service.py --resim ornek.jpg
.\.venv\Scripts\python.exe anpr_service.py --klasor test_resimleri

# Röle kartı
.\scripts\relay_test.ps1 durum
.\scripts\relay_test.ps1 darbe 1 1000

# Kamera ayarları (plaka için pozlama; geri almak için: geri)
.\.venv\Scripts\python.exe camera_config.py durum
.\.venv\Scripts\python.exe camera_config.py plaka
```

## Yönetim paneli

```powershell
.\.venv\Scripts\python.exe dashboard.py
```

Tarayıcıda **http://localhost:8080** açın:

- **İzinli plakalar:** ekle, düzenle, sil, tarih aralığı (plaka okuma programı değişikliği yeniden başlatmadan görür)
- **Son geçişler:** plaka fotoğrafı, bariyer sonucu, arama; listede olmayan plakayı tek tıkla "Listeye ekle"
- **Bariyeri aç:** elle açma (onay sorar, kayda "manuel" yazılır)
- **Durum:** kamera, röle kartı ve plaka okuma programı; plaka okuma çalışırken canlı görüntü (~10 kare/sn)
- **Plaka okuma:** kamera kullanıcı adı/şifresiyle panelden başlat/durdur, test modu (bariyer açılmaz),
  program mesajları. "Şifreyi hatırla" seçilirse şifre Windows DPAPI ile şifrelenip `kamera_kimlik.bin`'e
  yazılır (yalnızca bu bilgisayardaki aynı Windows kullanıcısı çözebilir) ve panel açılınca okuma
  kendiliğinden başlar (`--otomatik-baslatma-yok` ile kapatılır). Panel, programı çökerse yeniden başlatır;
  şifre yanlışsa yeniden denemez. Mesajlardaki kimlik bilgileri gizlenir.

Güvenlik: ilk açılışta http://localhost:8080 adresinde yönetici hesabı oluşturulur (yalnızca bu bilgisayardan).
Giriş yapmayan hiçbir veriye ulaşamaz; her işlem kayda geçer. Ağdaki diğer cihazlara açmak için `dashboard.py --ag`
(HTTPS, port 8443; tarayıcı ilk seferde sertifika uyarısı verir). Unutulan şifre: `scripts/reset_password.ps1`.
Değişiklik istekleri yalnızca panelin kendi sayfasından kabul edilir.

| Dosya | Ne yapar |
|---|---|
| `dashboard.py` | Panel sunucusu (Python'un kendi web sunucusu, ek kütüphane yok) |
| `auth.py`, `audit.py`, `tls.py` | Hesaplar ve yetkiler, işlem kaydı, HTTPS sertifikası |
| `static/login.html` | Giriş ve ilk kurulum sayfası |
| `static/index.html` | Panel arayüzü |
| `tests/test_dashboard.py` | Panel testleri (geçici klasör + sahte röle kartı; gerçek listeye ve karta dokunmaz) |

## Bariyer kontrolü

Okunan plaka izinli listedeyse (veritabanı: `data/anpr.db`, panelden yönetilir; aşağıdaki CSV biçimi yalnızca ilk taşıma içindir) röle kartının CH1'ine 1 sn darbe verilir (bariyer açılır).

```
plaka;ad;baslangic;bitis;not
34ABC123;Ahmet Yilmaz;;;personel
06XY4567;Misafir;2026-12-01;2026-12-03;sadece 3 gun
```

- Panelden yapılan değişiklik hemen geçerli olur. Eski CSV ilk açılışta taşınır ve `data/yedek/` altına alınır.
- Eşleşme tam olmalıdır (tek karakter farkı izin vermez). Tarihler isteğe bağlıdır (YYYY-AA-GG).
- Aynı araç için bariyer bir kez açılır; araç kameradan çıktıktan sonra verilen "az okuma" kararları bariyeri açmaz.
- Röle kartına ulaşılamazsa plaka okuma devam eder, kayda `HATA` yazılır. Programdan çıkışta röle kapatılır.
- Test modu (röle tetiklenmez, sadece kayıt): `.\.venv\Scripts\python.exe anpr_service.py --bariyer-kapali`
- Her geçişin bariyer sonucu `gecisler.csv`'nin `bariyer` sütununda: `ACILDI`, `IZINSIZ`, `IZINLI_ACILMADI`, `IZINLI_TEST`, `HATA`.

| Dosya | Ne yapar |
|---|---|
| `relay.py` | Waveshare röle kartı Modbus TCP kontrolü (darbe arka planda, süre sınırlı, her durumda kapanır) |
| `allowlist.py` | İzinli plaka listesi (tarih aralığı, çalışırken yeniden okuma) |
| `gate.py` | Bariyer açma kararı |
| `tests/test_gate.py` | Sahte Modbus röle kartıyla testler (gerçek karta dokunmaz) |

## Roboflow bulut plaka bulucu (isteğe bağlı)

```powershell
# Anahtarı bir kez, kendiniz tanımlayın (https://app.roboflow.com/settings/api), sonra yeni terminal açın
[Environment]::SetEnvironmentVariable('ROBOFLOW_API_KEY', '<anahtariniz>', 'User')

# Yerel ve Roboflow bulucuyu aynı test setinde karşılaştırma
.\.venv\Scripts\python.exe -m tools.evaluate test_resimleri --dedektor yerel
.\.venv\Scripts\python.exe -m tools.evaluate test_resimleri --dedektor roboflow
.\.venv\Scripts\python.exe -m tools.evaluate test_resimleri --dedektor ikisi
```

Roboflow modeli yalnızca plakanın yerini bulur; yazıyı yine yerel OCR okur. Görüntüler Roboflow
sunucularına gönderilir (KVKK) ve her istek API kotasından düşer; bu yüzden canlı kamera modunda kullanılmaz.

## Güvenlik ve KVKK

- Kamera şifresi koda yazılmaz; programlar çalışırken sorar.
- Kameranın fabrika şifresi değiştirilmelidir.
- Plaka fotoğrafları kişisel veridir: `kayitlar/` ve `test_resimleri/` depoya eklenmez.
