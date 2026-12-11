# Üçüncü taraf bileşenler

Plaka Tanıma Sistemi kendi lisansıyla korunur (`LICENSE`). Aşağıdaki açık kaynak bileşenleri kullanır.
Hepsi serbest lisanslıdır (MIT, BSD, Apache, PSF, MPL) ve kapalı kaynak ticari kullanıma izin verir.
Bu bileşenlerin hakları kendi sahiplerine aittir; lisans metinleri kurulumdan sonra
`.venv\Lib\site-packages\<paket>-<sürüm>.dist-info\` klasörlerinde durur.

Liste `requirements-lock.txt` ile aynıdır. Bir paket eklenip çıkarılınca bu liste de güncellenir.

## Program ve modeller

| Bileşen | Lisans | Not |
|---|---|---|
| Python 3.11.9 | PSF License | Internetsiz pakette resmi kurucu olarak bulunur |
| fast-alpr, open-image-models, fast-plate-ocr | MIT | Plaka bulma ve okuma; pakette gelen modeller de bunlardandır |
| onnxruntime | MIT | Model çalıştırma |
| opencv-python | Apache-2.0 | Görüntü işleme |
| av (PyAV) | BSD-3-Clause | İçinde FFmpeg kütüphaneleri gelir (LGPL); değiştirilmeden kullanılır |

## Bütün paketler (requirements-lock.txt)

| Paket | Sürüm | Lisans |
|---|---|---|
| aiohappyeyeballs | 2.7.1 | PSF-2.0 |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT |
| aiosignal | 1.4.0 | Apache-2.0 |
| attrs | 26.1.0 | MIT |
| av | 18.1.1 | BSD-3-Clause |
| backoff | 2.2.1 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| charset-normalizer | 3.5.3 | MIT |
| colorama | 0.4.6 | BSD |
| contourpy | 1.3.3 | BSD |
| cycler | 0.12.1 | BSD |
| dataclasses-json | 0.6.7 | MIT |
| defusedxml | 0.7.1 | PSF-2.0 |
| fast-alpr | 0.4.0 | MIT |
| fast-plate-ocr | 1.1.0 | MIT |
| filelock | 4.3.1 | MIT |
| flatbuffers | 25.12.19 | Apache-2.0 |
| fonttools | 4.68.0 | MIT |
| frozenlist | 1.8.0 | Apache-2.0 |
| idna | 3.20 | BSD-3-Clause |
| inference-sdk | 1.8.6 | Apache-2.0 |
| kiwisolver | 1.5.1 | BSD |
| markdown-it-py | 4.3.0 | MIT |
| marshmallow | 3.26.2 | MIT |
| matplotlib | 3.11.2 | PSF tabanlı (Matplotlib License) |
| mdurl | 0.1.2 | MIT |
| multidict | 7.2.1 | Apache-2.0 |
| mypy_extensions | 1.2.0 | MIT |
| numpy | 2.2.6 | BSD |
| onnxruntime | 1.32.0 | MIT |
| open-image-models | 0.6.0 | MIT |
| opencv-python | 4.12.0.88 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pillow | 13.0.0 | MIT-CMU |
| propcache | 0.5.4 | Apache-2.0 |
| protobuf | 7.36.2 | BSD-3-Clause |
| py-cpuinfo | 9.0.0 | MIT |
| pyDeprecate | 0.13.0 | Apache-2.0 |
| Pygments | 2.21.0 | BSD-2-Clause |
| pyparsing | 3.3.3 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| PyYAML | 6.0.4 | MIT |
| requests | 2.34.2 | Apache-2.0 |
| requests-file | 3.0.1 | Apache-2.0 |
| rich | 15.0.0 | MIT |
| scipy | 1.17.1 | BSD |
| supervision | 0.30.9 | MIT |
| tldextract | 5.1.3 | BSD |
| tqdm | 4.70.1 | MPL-2.0 AND MIT |
| typing-inspect | 0.9.0 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| tzdata | 2026.6 | Apache-2.0 |
| urllib3 | 2.8.0 | MIT |
| yarl | 1.25.1 | Apache-2.0 |
