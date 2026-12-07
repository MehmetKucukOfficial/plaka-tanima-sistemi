# Plaka tanıma sistemi: maliyet, rakipler ve kâr-zarar

*7 Aralık 2026. Ayrıntılı hesaplar `docs/is-modeli.xlsx` dosyasında. Bu rapor o dosyanın yorumudur.*

Bütün rakamlar tahmindir. Malzeme fiyatları internetten toplandı; kaynakları Excel'in "Malzeme" ve "Rakipler" sayfalarında yazılı. Satın almadan önce en az iki satıcıdan yazılı teklif alınmalı.

**Temel varsayımlar** (Excel'in "Varsayımlar" sayfasında değiştirilebilir):

| Varsayım | Değer |
|---|---|
| Dolar kuru | 51,02 TL |
| Kurulum kâr marjı | %30 |
| Kurulum işçiliği (proje başı, götürü) | tek kapılı 17.500 TL, çift kapılı 27.000 TL, AVM 85.000 TL |
| Kurucu maaşı | 30.000 TL/ay |
| Başlangıç gideri | 100.000 TL, bir kez |
| Diğer sabit giderler | 13.500 TL/ay |
| Müşteri karışımı | %60 tek kapılı site, %30 çift kapılı site, %10 AVM |

## 1. Kısa cevap

**Bu sistem bize kaça mal olur?** KDV hariç donanım + kurulum işçiliği (proje başı götürü ücret + yol). Müşterinin bariyeri var sayılır; bariyer gerekirse kapı başına yaklaşık 27–36 bin TL eklenir.

| Senaryo | En ucuz çalışan donanım | Önerilen donanım | İşçilik ve yol | Kurulum süresi |
|---|---|---|---|---|
| Tek kapılı site | 24.438 TL | 48.941 TL | 19.000 TL | 2 gün |
| Çift kapılı site | 34.203 TL | 77.472 TL | 28.500 TL | 3 gün |
| AVM (8 şerit) | 157.079 TL | 312.066 TL | 91.000 TL | 7 gün |

**Rakipler ne kadara yapıyor?** Tek seferlik satış, KDV dahil:

| Rakip | Fiyat | Not |
|---|---|---|
| Segatürk | 68.600 TL | Site paketi; bariyer ve kontrol ünitesi ayrı |
| Nif Bilişim | 91.203 TL | Hikvision 4 kameralı set |
| ATESAVM / Perkotek | 103.000 TL | Bariyer dahil |
| AKINSOFT | 140.481 TL + KDV | Ücretli otopark için; kablo ve kurulum hariç |
| Küçük site komple kurulum | 155–230 bin TL | plakanet.net 2026 rehberi |

Türkiye'deki rakipler **aylık ücret almıyor**; tek seferlik satıyor. Aylık ücret alanlar yabancı bulut yazılımları: Plate Recognizer kamera başı $35/ay, ParkPow kamera başı $20/ay. Bunlar yalnızca yazılım satıyor; donanım ve kurulum yapmıyor.

**Bizim teklifimiz**, tek kapılı site, KDV dahil:

| Seviye | Kurulum | Aylık |
|---|---|---|
| En ucuz | 67.763 TL | $49 (≈ 3.000 TL) |
| Önerilen | 105.988 TL | $49 (≈ 3.000 TL) |

En ucuz seviyede rakiplerle aynı fiyattayız. Önerilen seviyede ortanın biraz üstündeyiz. Aylık ücret ise rakiplerde yok; bunu müşteriye neden ödemesi gerektiğiyle anlatmamız lazım (Bölüm 5).

## 2. En ucuz nasıl hallederiz: senaryolar

Bizim avantajımız şu: plakayı kendi yazılımımız okuyor. Bu yüzden 20–38 bin TL'lik özel "plaka tanıma kamerası" (LPR) şart değil. 6–8 bin TL'lik normal bir 4 MP kamera yetiyor. Bugün sahada çalışan sistem de normal bir kamerayla (OPAX, 3 MP) çalışıyor.

### Tek kapılı site
- **Girişte:**
  - 1 kamera;
  - araç gelince yazılım plakayı okur ve izinliyse röle kartı bariyeri açar.
- **Çıkışta:**
  - kamera yok, fotosel var;
  - araç yaklaşınca fotosel bariyeri kendisi açar;
  - fotoselin ikinci ucu röle kartına bağlanır, yazılım "çıkış oldu" diye kaydeder.
- **Malzeme:**
  - 1 kamera, 1 mini bilgisayar, 1 Waveshare röle kartı, 1 fotosel;
  - 4 portlu PoE switch, dış ortam kutusu, yaklaşık 60 m kablo, direk, sarf malzeme.
  - UPS isteğe bağlı, fiyata dahil değil. Elektrik kesilince bariyer zaten çalışmaz; elektrik gelince bilgisayar kendiliğinden açılır. Sık kesinti olan sitede 650 VA UPS eklenir (yaklaşık 2.250–3.050 TL).
- **En ucuz ile önerilen arasındaki fark:**
  - Kamera: normal kamera yerine Hikvision ANPR kamera. Gece ve hızlı araçta daha iyi okur.
  - Döngü dedektörü: aracın geldiğini kesin söyler ve yanlış açmayı azaltır.
  - Metal pano.

### Çift kapılı site
- İki giriş-çıkış noktası olur. **Tek bilgisayar ve tek röle kartı yeter**: kart 8 bariyer ve 8 sensörü yönetir.
- Kamera, fotosel ve kutu iki katına çıkar. Kablo daha uzun olur, yaklaşık 150 m.

### AVM otoparkı (8 şerit)
- Her şeritte kamera vardır; çıkışlar da kameralıdır, çünkü ücret plakaya göre hesaplanır.
- Malzeme:
  - daha güçlü bir bilgisayar (i5 ya da i7);
  - 16 portlu switch, 1500 VA UPS, 2 röle kartı;
  - 2 kart okuyuculu ödeme noktası.
- Plakayla biletsiz sistem kurulur; bilet makinesi gerekmez.
  - Nakit alan otomatik kiosk yaklaşık 840 bin TL tutar; müşteri isterse ayrı teklif verilir.
- **Uyarı:** AVM için ücretli otopark yazılımı gerekir (süre hesabı, ödeme, fatura). Bu yazılım henüz yok ve ilk sürüme girmez. AVM, site işi oturduktan sonraki hedeftir.

## 3. Kurulum nasıl yapılır

Tek kapılı site 2 kişiyle 2 günde biter. İşçilik proje başına götürü ücrettir; adımlar ve süreleri Excel'in "Kurulum" sayfasında yazılı:

1. **Keşif:**
   - kamera yeri;
   - kablo yolu;
   - prizin ve internetin olup olmadığı;
   - bariyerin markası ve "aç" girişi.
2. **Kablo:** kameradan güvenlik kulübesine CAT6 çekilir.
3. **Kamera:** plaka görüntüde en az 130 piksel genişlikte görünecek açıda takılır.
4. **Bilgisayar ve switch** (varsa UPS) kulübeye konur.
5. **Elektrikçi:**
   - bariyerin "aç" girişini röle kartına bağlar;
   - fotoselin ikinci ucunu kartın girişine bağlar.
6. **Yazılım:** kurulur ve kamera ayarlanır (pozlama, gece ayarı).
7. **Test:** gündüz ve gece; izinli, izinsiz, elle açma ve çıkış denenir.
8. **Eğitim:** yönetici ve güvenlik görevlisine kısa eğitim verilir.

Elektrikçi ve teknisyen dışarıdan proje başı götürü ücretle tutulur. Yazılım ve ayar işini biz yaparız.

## 4. Kâr-zarar

Aylık ücretler: tek kapılı $49, çift kapılı $79, AVM $299. Müşteriler eşit aralıklarla kazanılır: 10 müşteri 12 ayda, 25 müşteri 18 ayda, 50 müşteri 24 ayda. Önerilen seviyede 36 aylık sonuç:

| Müşteri sayısı | 36 ayda net kâr | Başabaş | Gereken sermaye |
|---|---|---|---|
| 10 | −534 bin TL (zarar) | 36 ayda yok | 534 bin TL |
| 25 | +723 bin TL | 7. ay | 107 bin TL |
| 50 | +2,43 milyon TL | 4. ay | 70 bin TL |

Ne anlama geliyor:
- **10 müşteri yetmez.** Aylık ücretler kurucu maaşını ve sabit giderleri karşılamıyor. Bu iş en az ~20–25 müşteriyle ayakta durur.
- **Para kurulumdan değil, aylık ücretten birikir.**
  - Kurulumdan müşteri başı 20–32 bin TL kâr kalır.
  - Aylık ücretten müşteri başı yaklaşık 1.400–2.400 TL kalır.
  - 3 yılda aylık ücret, kurulumdan daha çok kazandırır.
  - Müşteri kaybetmemek bu yüzden önemli.
- **"En ucuz" seviyeyle satarsak**, 25 müşteride kâr 567 bin TL'ye düşer ve başabaş 13. aya kayar. Daha ucuz satış daha az kâr demek. Ama ilk müşterileri kazanmak için kullanılabilir.

**Duyarlılık** (25 müşteri, Excel'in "Duyarlılık" sayfası):

| Durum | 36 ay net kâr |
|---|---|
| Temel | 723 bin TL |
| Kur %20 artarsa | 1,20 milyon TL |
| Donanım %20 pahalanırsa | 783 bin TL |
| Abonelik %20 düşük satılırsa | 286 bin TL |
| Müşteriler 2 kat yavaş gelirse | 236 bin TL; başabaş 29. ay |

- Kur artınca kâr artar, çünkü aylık ücret dolar bazlı.
- Donanım %20 pahalanınca kâr azalmaz, biraz artar. Kurulum fiyatı maliyete %30 eklenerek belirleniyor; donanım pahalanınca kurulum da pahalı satılıyor.
- En büyük risk **yavaş müşteri kazanımı** ve **aylık ücreti düşük satmak**.

## 5. Müşteriye yaklaşım

**Hedef müşteri.** İlk hedef 50–300 daireli, tek ya da iki girişli siteler:
- güvenlik görevlisi olan, ama görevlinin bariyeri elle açmaktan yorulduğu siteler;
- yabancı araç park sorunu yaşayanlar.

Karar verenler site yöneticisi, yönetim kurulu ve site yönetim şirketleridir.

Site yönetim şirketleri en verimli kanaldır: bir şirket onlarca site yönetir.

**Satış yolu.**
1. **Ücretsiz deneme:**
   - Bugün çalışan sistem canlı referans olarak gösterilir.
   - Yeni siteye 2–4 haftalık deneme kurulumu teklif edilir.
   - Demo seti başlangıç giderinde var.
2. **Kısa sunum:**
   - Ana fikir: "Görevli bariyer başında beklemez, yabancı araç giremez, kim ne zaman girdi kaydı tutulur."
   - Sakin, telefonun tarayıcısından misafirini kendisi tanımlar; uygulama indirmesi gerekmez.
3. **Teklif:** kurulum ücreti + aylık ücret. Rakip tek seferlik satıyor; biz aylık ücreti şunlarla gerekçelendiririz:
   - uzaktan destek ve arıza takibi;
   - güncelleme;
   - sakin, görevli ve yönetici ekranları;
   - raporlar;
   - garanti süresince parça değişimi (yedek parça rezervi modelde var).
4. **Alternatif teklif:** aylık ücret istemeyen müşteriye daha yüksek tek seferlik fiyat + yıllık bakım anlaşması.

**Sık itirazlar ve cevaplar:**

| İtiraz | Cevap |
|---|---|
| "Rakip aylık ücret almıyor." | Onlarda arıza ve güncelleme ayrı ücretli ya da hiç yok. Bizde 3 yıllık toplam maliyet açık yazılı: tek kapılı, en ucuz seviyede yaklaşık 176 bin TL, KDV dahil. |
| "Kamera plakayı okuyamazsa?" | Deneme süresinde gerçek araçlarla gösterilir. Okunamayan araçta görevli tek tuşla açar ve bu kayda geçer. |
| "İnternet giderse?" | Sistem sitenin kendi bilgisayarında çalışır; internet olmadan da bariyer açılır. |
| "Bariyerimiz var." | Mevcut bariyere bağlanırız; yeni bariyer gerekmez. |

**Sözleşme ve KVKK:**
- **Sözleşmede yazacaklar:**
  - kurulumun neleri içerdiği;
  - aylık ücretin neleri içerdiği;
  - arıza müdahale süresi;
  - garanti süresi;
  - fesih koşulu.
- **Plaka ve fotoğraf kişisel veridir:**
  - Site, veri sorumlusu olarak giriş kapısına "kamera ve plaka kaydı yapılmaktadır" levhası asar.
  - Kayıtlar belirli bir süre saklanır, sonra silinir. Sistemde saklama süresi ayarı zaten var.
  - Görüntüleri yalnızca yetkili kişiler görür.
  - Ayrıntılar bir avukata kontrol ettirilmeli.

## 6. Riskler

- **Fiyat tahmini:**
  - Mini bilgisayarın Türkiye fiyatı bulunamadı; yurt dışı fiyatı kurla çevrildi.
  - AVM bilgisayarı, büyük switch, büyük UPS, metal pano ve direk için de fiyat bulunamadı; bunlar tahmin.
- **Okuma başarısı:** normal kamera gece ve hızlı araçta zorlanabilir. Önerilen seviyede ANPR kamera ve dedektör bu riski azaltır.
- **Destek yükü:** müşteri sayısı arttıkça arıza ve telefon artar. Modelde müşteri başı ayda 750–3.000 TL destek gideri var; gerçek tutar ilk müşterilerde ölçülmeli.
- **Kur:** donanım dolara bağlı. Aylık ücret de dolar bazlı olduğu için kur artışı genelde lehimize, ama Türk müşteri dolar fiyatına itiraz edebilir. Gerekirse TL fiyatı ve yıllık kur güncellemesi önerilir.
- **AVM:** ücretli otopark yazılımı büyük bir iş; ilk yıl hedeflenmemeli.

## 7. Sonraki adım

1. Bu rakamlar netleşince yazılım planına geçilir. Fazlar 0–7 hazır bekliyor:
   - giriş-çıkış takibi;
   - blok/daire;
   - ziyaretçi ve kargo;
   - raporlar;
   - bulut.
2. Malzeme için yerel satıcılardan yazılı teklif alınır. Özellikle mini bilgisayar ve ANPR kamera.
3. İlk 2–3 site için ücretsiz deneme teklifi hazırlanır.
