# Plaka Tanıma (ANPR) Sistemi – Ar-Ge ve Fizibilite Planı

## 1. Amaç ve Senaryo

Araç giriş/çıkış noktasında kamera plakayı okur; plaka **yetkili listesinde** ise
Modbus röle kartı üzerinden **bariyer/kapı açma sinyali** verilir. Tüm geçişler
fotoğraf ve zaman bilgisiyle kayıt altına alınır.

```
 Araç ──► [Döngü dedektörü / fotosel] ──► DI1 (Röle kartı)
                                              │  Modbus TCP
 [OPAX-7003 IP Kamera] ──RTSP──► [Edge PC / ANPR Yazılımı] ──Modbus TCP──► [Waveshare Röle] ──CH1──► Bariyer
                                     │
                                     └──► Veritabanı + Web Panel (beyaz liste, log, fotoğraf)
```

## 2. Mevcut Donanım (klasördeki görsellerden)

| Bileşen | Model / Özellik | Not |
|---|---|---|
| IP Kamera | **OPAX-7003**, 3 MP, H.265, PAL, Starlight + Warm Light, **DC 12V** | Varsayılan IP `192.168.1.168`, kullanıcı `admin`. Etikette PoE yazmıyor → 12V adaptör veya PoE splitter gerekir. |
| Röle Kartı | **Waveshare Modbus POE ETH Relay (B)** | 8 röle (CH1–CH8), 8 dijital giriş (DI1–DI8, COM/DGND), Ethernet + PoE veya 7–36V DC besleme, RUN/STA/TXD/RXD LED'leri. Modbus TCP / Modbus RTU over TCP. |

> ⚠️ Kameranın varsayılan şifresi etiket üzerinde açıkça yazılı. Sahaya kurulmadan önce **mutlaka değiştirilmeli**.

## 3. Sistem Mimarisi

### 3.1 Katmanlar
1. **Görüntü Alma** – Kameradan RTSP akışı (ana akış: plaka okuma, alt akış: canlı izleme).
2. **Tetikleme** – Döngü dedektörü/fotosel DI1'e bağlanır; araç gelince okuma başlar
   (alternatif: yazılımsal hareket algılama ile sürekli okuma).
3. **Plaka Tespiti** – Görüntüde plaka bölgesinin bulunması (YOLO tabanlı model).
4. **OCR** – Plaka bölgesindeki karakterlerin okunması.
5. **Doğrulama** – Türk plaka formatı kontrolü + çoklu kare oylaması (ör. 5 karede en sık okunan sonuç).
6. **Karar** – Veritabanındaki beyaz liste / zaman kısıtları ile karşılaştırma.
7. **Aksiyon** – Modbus ile CH1 rölesine ~1 sn darbe → bariyer açılır.
8. **Kayıt & Arayüz** – Geçiş logu, plaka fotoğrafı, web panelden liste yönetimi, manuel açma.

### 3.2 Ağ Planı (öneri)

| Cihaz | IP | Port |
|---|---|---|
| Edge PC | 192.168.1.10 | Web panel: 8000 |
| OPAX Kamera | 192.168.1.168 (sabit) | RTSP 554, Web 80 |
| Waveshare Röle | 192.168.1.200 (varsayılan; Vircom aracıyla doğrulanmalı) | Modbus TCP 502 / 4196 |

- PoE switch kullanılırsa röle kartı doğrudan beslenir; kamera için 12V adaptör ya da PoE→12V splitter.
- Sistem internetten izole bir VLAN'da tutulmalı.

### 3.3 Röle / Giriş Atamaları (öneri)

| Kanal | Görev |
|---|---|
| CH1 | Bariyer AÇ (darbe) |
| CH2 | Bariyer KAPAT (bariyer destekliyorsa) |
| CH3 | Uyarı lambası / ışıklı tabela (yetkisiz araç) |
| CH4 | Kamera IR / ek aydınlatma kontrolü (opsiyonel) |
| DI1 | Döngü dedektörü – araç var |
| DI2 | Bariyer açık limit anahtarı |
| DI3 | Manuel açma butonu |
| DI4 | Bariyer arıza / acil durum |

## 4. Yazılım Planı

### 4.1 Teknoloji Seçenekleri

| Katman | Açık kaynak (önerilen başlangıç) | Ticari alternatif |
|---|---|---|
| Görüntü alma | OpenCV / FFmpeg (RTSP) | – |
| Plaka tespiti | YOLOv8 / YOLO11 (Türk plaka verisiyle ince ayar) | Plate Recognizer, Rekor (OpenALPR) |
| OCR | PaddleOCR, fast-plate-ocr veya özel CRNN | Aynı SDK içinde |
| Modbus | `pymodbus` (Python) | – |
| Backend | Python + FastAPI | – |
| Veritabanı | SQLite (PoC) → PostgreSQL (saha) | – |
| Panel | Basit web arayüzü (FastAPI + HTML/React) | – |

Fizibilite için: açık kaynak çözüm ile bir ticari SDK aynı test veri setinde karşılaştırılmalı
(doğruluk, gecikme, lisans maliyeti).

### 4.2 Türk Plaka Doğrulaması
- İl kodu `01–81`, ardından 1–3 harf, ardından 2–5 rakam.
- Örnek regex: `^(0[1-9]|[1-7][0-9]|8[01])[A-Z]{1,3}[0-9]{2,5}$`
- Harf/rakam kombinasyon kuralları (ör. 1 harf → 4–5 rakam, 3 harf → 2–3 rakam) ile ek filtre.
- Q, W, X gibi plakada kullanılmayan harfler ve O/0, I/1, B/8 karışıklıkları pozisyon kuralıyla düzeltilir.

### 4.3 Modbus Komutları (Waveshare – dokümanla doğrulanmalı)
- **Röle aç/kapa:** Function Code `05` (Write Single Coil), adres `0x0000` = CH1, değer `0xFF00` açık / `0x0000` kapalı.
- **Röle durumunu oku:** Function Code `01`.
- **Dijital girişleri oku:** Function Code `02` (DI1–DI8).
- Kartın "flash on" (süreli darbe) özelliği varsa yazılım bağımsız darbe süresi kullanılır → yazılım çökse bile röle açık kalmaz.

### 4.4 Akış (pseudo)
```
DI1 = araç var?  ──hayır──► bekle
      │evet
      ▼
Son N kareyi al → plaka tespit → OCR → format doğrula → oylama
      ▼
Beyaz listede mi? ──evet──► CH1 darbe (1 sn) + log(GEÇTİ)
      │hayır
      └──► CH3 uyarı + log(RED) + panele bildirim
```

## 5. Kamera Kurulum ve Ayar Kriterleri
- **Mesafe:** 3–8 m, yatay/dikey açı ≤ 30°.
- **Plaka genişliği görüntüde ≥ 130 piksel** olmalı (3 MP çözünürlükte lens ve mesafe buna göre seçilmeli; geniş açılı 2.8/3.6 mm lens ise mesafe kısa tutulmalı).
- **Pozlama (shutter):** 1/500 – 1/1000 s → hareket bulanıklığını önler.
- **WDR / BLC** açık; gece **far parlaması** ve reflektif plaka yansıması test edilmeli.
- Gece için IR modu vs. "warm light" modu karşılaştırılmalı.
- Kodek: H.264'e almak işlem yükünü azaltabilir (H.265 çözme CPU/GPU'ya bağlı).

## 6. Fazlar ve Takvim (tahmini)

| Faz | İçerik | Süre | Çıktı |
|---|---|---|---|
| 0 – Tezgâh testi | Kamera RTSP bağlantısı, röle kartına Modbus ile CH1 tetikleme, DI okuma | 1 hafta | Çalışan donanım bağlantı scriptleri |
| 1 – Veri toplama | Gündüz/gece, yağmur, farklı açı ve hızlarda görüntü kaydı (≥ 1000 plaka) | 1–2 hafta | Etiketli test veri seti |
| 2 – PoC Yazılım | Tespit + OCR + doğrulama; açık kaynak vs ticari SDK karşılaştırması | 2–3 hafta | Doğruluk/gecikme raporu |
| 3 – Entegrasyon | Beyaz liste DB, karar mantığı, röle kontrolü, web panel, log | 2 hafta | Uçtan uca çalışan sistem |
| 4 – Saha Pilotu | Gerçek kapıda 2–4 hafta deneme, ince ayar | 2–4 hafta | Pilot sonuç raporu |
| 5 – Fizibilite Kararı | Maliyet, performans, ölçeklenebilirlik değerlendirmesi | 1 hafta | Fizibilite raporu |

## 7. Başarı Kriterleri (KPI)
- Plaka okuma doğruluğu: **gündüz ≥ %97, gece ≥ %93**
- Tetiklemeden bariyer açılmasına süre: **< 1 sn**
- Yetkisiz araca açma (false accept): **%0'a yakın**
- Sistem çalışma süresi: **≥ %99**

## 8. Güvenlik, Yasal ve Fail-safe
- **KVKK:** Plaka ve araç görüntüsü kişisel veridir → aydınlatma metni, saklama süresi (ör. 30–90 gün), erişim yetkilendirmesi.
- Varsayılan kamera/röle şifreleri değiştirilmeli; cihazlar izole ağda.
- **Watchdog:** Yazılım çökerse otomatik yeniden başlatma; röle süreli darbe modunda.
- Manuel açma butonu (DI3) her zaman yazılımdan bağımsız çalışmalı (bariyer kontrol kartına paralel).
- Elektrik kesintisinde bariyerin davranışı (açık mı kalır, kapalı mı) bariyer üreticisine göre belirlenmeli.

## 9. Riskler

| Risk | Etki | Önlem |
|---|---|---|
| Gece far parlaması / IR yansıması | Okuma hatası | Shutter/IR ayarı, açı, gerekirse harici IR aydınlatıcı |
| Kirli, eğik, hasarlı plakalar | Okuma hatası | Çoklu kare oylama, manuel onay paneli |
| Lens çok geniş açılı | Plaka küçük kalır | Kamera konumu yakınlaştırma veya varifokal kamera |
| Edge PC işlem gücü yetersiz | Gecikme | GPU'lu mini PC / Jetson, alt çözünürlükte tespit |
| Ağ kesintisi | Bariyer açılmaz | Manuel açma, yerel beyaz liste önbelleği |

## 10. Ek Malzeme İhtiyacı (tahmini)
- Edge PC (Intel i5 + 16 GB RAM, tercihen NVIDIA GPU veya Jetson Orin Nano)
- PoE switch (en az 4 port) veya kamera için 12V adaptör / PoE splitter
- Döngü dedektörü veya fotosel
- Bariyer (kuru kontak "aç" girişi olan)
- Gerekirse harici IR aydınlatıcı, kamera montaj ayağı, dış ortam kutusu

## 11. Netleştirilmesi Gereken Sorular
1. Tek şerit mi, giriş + çıkış (2 kamera) mı?
2. Mevcut bariyer/kapı modeli ve kontak tipi (kuru kontak, darbe mi sürekli mi)?
3. Edge PC olarak hangi donanım kullanılacak / mevcut mu?
4. Günlük araç sayısı ve araç hızı (giriş noktasında duruyor mu)?
5. Kameranın lens odak uzaklığı (sabit 2.8/3.6 mm mi, varifokal mı)?
6. Ziyaretçi/geçici izin, zaman kısıtlı erişim gibi iş kuralları gerekli mi?
7. Mevcut bir yazılımla (personel/otopark sistemi) entegrasyon beklentisi var mı?
