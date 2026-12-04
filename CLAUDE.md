# Proje kuralları (kısa tut: en fazla 40 satır)

Plaka okuyup bariyer açan site sistemi. Python + SQLite, ek sunucu yok. Kullanıcıyla Türkçe ve basit konuş.

## Klasörler
- `app/domain/` iş kuralları (bariyer kararı, takip, plaka). Yalnızca `app.ports` ve `app.domain` import eder.
- `app/ports.py` sözleşmeler (Protocol). `app/paths.py` proje klasörü; `__file__` ile yol hesaplama.
- `app/adapters/` kamera, röle, veritabanı, dosya, e-posta, bulut eşitleme.
- `app/edge/` plaka okuma. `app/web/` panel, giriş, bulut paneli. `static/` sayfalar.
- `tools/` deneme araçları: `python -m tools.evaluate`.
- Ana klasördeki `.py` dosyaları yalnızca başlatıcıdır; adları değişmez (`scripts/*.ps1` kullanır).

## Kurallar
- Her adım küçük commit. Push, merge ve canlıya kurulum yalnızca kullanıcı isteyince.
- Çalışan sistem ana klasördedir; değişiklik worktree'de yapılır.
- Gerçek kamera ve röleye test için dokunma. Plaka, şifre ve kamera cevabını ekrana yazdırma.
- Ağı, interneti ya da elektriği otomatik kesme (kullanıcının uzaktan bağlantısı kopar).
- Yorumlar Türkçe; dosya ve sınıf başına ne işe yaradığı, zor yerde neden. Her satıra yorum yok.
- Veri dosyası biçimi, adresler ve `auth.YETKILER` sebepsiz değişmez.

## Test
Worktree'de: `PYTHONUTF8=1 ../../../.venv/Scripts/python.exe tests/test_X.py` (her dosya ayrı). Commit öncesi hepsi.

## Temizlik planı: kaldığımız yer
- [x] 1 CLAUDE.md  [x] 2 klasörler
- [x] 3 `GecisDeposu` (`app/adapters/pass_store.py`)
- [x] 4 panel adres tablosu (`GET_YOLLARI`, `POST_YOLLARI`)
- [x] 5 `cloud.Bulut` paneli kalıtımsız, parçaları dışarıdan vererek kurar
- [ ] 6 anpr_service bölünür (önce/sonra okuma sonuçları karşılaştırılır)
- [x] 7 index.html CSS/JS ayrı dosya (`static/ui/`: panel.css, ortak.js, panel.js)
