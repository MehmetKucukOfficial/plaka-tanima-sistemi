# ANPR Gate Control — Automatic Number Plate Recognition & Barrier Automation

![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)
![Inference](https://img.shields.io/badge/inference-ONNX%20Runtime-005CED)
![Status](https://img.shields.io/badge/status-R%26D%20%2F%20pilot-orange)

An edge ANPR (Automatic Number Plate Recognition) system that reads vehicle plates from an IP camera,
checks them against an allow-list and opens a gate barrier through a Modbus TCP relay board — with a
local web dashboard for operations. Built and validated as an R&D / feasibility study on commodity
hardware (3 MP IP camera + Waveshare Modbus PoE ETH relay), with a focus on Turkish plates.

### In the browser

![Admin screen in a desktop browser: live camera, pending approvals and recent passes](docs/images/dashboard.png)

![Records tab: pass log with plate crops and barrier outcome](docs/images/dashboard-log.png)

### On the phone

![Phone screens: admin home, vehicles, records, guard and resident](docs/images/mobile.png)

*Everything runs in the web browser; there is no app to install. The admin screen has five tabs, and guards
and residents have their own simple screens. All names, plates and camera images above are sample data.*

---

## Table of contents

- [Features](#features)
- [Architecture](#architecture)
- [Hardware & network](#hardware--network)
- [Quick start](#quick-start)
- [Usage](#usage)
- [Configuration](#configuration)
- [Accuracy evaluation](#accuracy-evaluation)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Security & privacy](#security--privacy)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)

## Features

**Recognition pipeline**
- Two-stage pipeline: YOLOv9 plate detector + CCT OCR (via [`fast-alpr`](https://github.com/ankandrew/fast-alpr), ONNX Runtime, CPU-only).
- **Tiled detection** for small/distant plates: full frame + round-robin 2×2 tiles + region-of-interest
  re-scan around tracked plates (a ~80 px plate at 5–6 m goes from *not detected* to read at 100 % confidence).
- **Dual-read OCR**: every crop is read raw and after contrast enhancement (gamma + CLAHE for blown-out
  plates); the more confident, rule-conformant result wins.
- **Multi-object tracking** (IoU + centroid association) with **per-character, confidence-weighted voting**
  across frames — a single blurry frame no longer flips the result.
- **Fast path**: when the raw and enhanced reads agree at ≥ 97 % confidence, the decision is made on the
  first frame.
- **Turkish plate rules** (province code 01–81, letter/digit groups, no Q/W/X, position-aware O/0, I/1,
  B/8 correction), **blue EU/TR band detection** (HSV) and the OCR model's **country prediction** to tell
  domestic from foreign plates.
- De-duplication: one event per vehicle; "last seen" debounce (30 s) and 1-character fuzzy matching
  suppress repeated logs of the same car.

**Gate control**
- Allow-list (SQLite, `data/anpr.db`) with optional validity window; **exact match** only; changes apply immediately. If the database is unreadable the last known list is used; with no list, nobody is admitted.
- Modbus TCP relay driver (no third-party dependency): non-blocking pulse, hard cap on pulse length,
  guaranteed release (`finally` + retries), relay released on shutdown.
- Barrier opens once per tracked vehicle; late decisions (vehicle already gone) are logged, not actuated.
- Dry-run mode (`--bariyer-kapali` / dashboard "Test modu") for commissioning.

**Operations**
- Web dashboard (stdlib `http.server`, zero extra dependencies): allow-list CRUD, searchable pass log
  with plate crops, one-click "add to allow-list", manual barrier override, service health, **live MJPEG
  feed** (~10 fps), start/stop of the recognition service, service logs.
- Process supervision: the recognition service runs headless as a child process, is restarted with
  back-off on crashes, and is **not** retried on authentication failure (with a clear reason in the UI).
- Camera credentials stored with **Windows DPAPI** (per-user, per-machine encryption); auto-start on
  dashboard launch.
- Pass log as CSV (`plate; date; time; country; barrier; reads; agreement; confidence; event; file`) plus
  one cropped JPEG per vehicle named `<PLATE>_<YYYY-MM-DD>_<HH-MM-SS>.jpg`.

**Tooling**
- Accuracy evaluation (exact-match, character accuracy via Levenshtein, detection rate, latency; TR vs.
  foreign breakdown; Markdown/CSV reports).
- Semi-automatic labeling, Roboflow (YOLO export) → OCR training-set conversion (supports plate-box and
  per-character annotations, incl. two-row plates), synthetic data generator.
- Optional Roboflow hosted detector (`turkish-number-plates/1`) for offline benchmarking — never used on
  the live feed.
- ONVIF camera tuning (shutter cap, WDR, IR-cut) with automatic backup/restore.

## Architecture

```mermaid
flowchart LR
    CAM["IP camera<br/>OPAX-7003 · RTSP H.265"] -->|RTSP / TCP| CAP["Frame grabber<br/>latest-frame buffer,<br/>auto-reconnect"]
    subgraph SVC["Recognition service · anpr_service.py (headless)"]
        CAP --> DET["Plate detection<br/>YOLOv9 · tiled + ROI"]
        DET --> OCR["OCR ×2<br/>raw + enhanced"]
        OCR --> CLS["Plate rules<br/>TR / foreign"]
        CLS --> TRK["Tracker &<br/>per-char voting"]
        TRK --> EVT["Event"]
    end
    EVT --> ACL{"Allow-list"}
    ACL -->|allowed| RLY["Modbus TCP relay<br/>CH1 pulse"] --> GATE["Barrier"]
    EVT --> LOG["Pass log CSV<br/>+ plate crops"]
    SVC -->|MJPEG :8081| DASH["Web dashboard :8080"]
    DASH -->|start / stop · DPAPI creds| SVC
    DASH --> ACL
    DASH --> LOG
    DASH -->|manual override| RLY
```

| Component | Module |
|---|---|
| Recognition service (capture, detection, OCR, events) | `anpr_service.py` |
| Multi-object tracker & voting | `tracker.py` |
| Plate rules, blue-band detection, TR/foreign classifier | `plate_rules.py` |
| Live MJPEG stream | `live_stream.py` |
| Relay driver (Modbus TCP) | `relay.py` |
| Allow-list | `allowlist.py` |
| Gate decision policy | `gate.py` |
| Web dashboard (API + static UI) | `dashboard.py`, `static/index.html` |
| Service supervisor | `service_manager.py` |
| DPAPI credential store | `credentials.py` |

> Identifiers and user-facing strings are in Turkish (the deployment language); documentation is in English.

## Hardware & network

| Device | Model | Address | Interface |
|---|---|---|---|
| IP camera | OPAX-7003, 3 MP (2304×1296), H.265, 12 V DC | `192.168.1.211` | RTSP `:554/stream0` (main) · `/stream1` (sub) · ONVIF |
| Relay board | Waveshare Modbus PoE ETH Relay (B), 8 relays / 8 DI | `192.168.1.200` | Modbus TCP `:502` (FC01/02/05) |
| Edge PC | Windows 11, 16-thread CPU (no GPU required) | `192.168.1.50` (secondary IP) | Ethernet to devices, Wi-Fi to Internet |

Wiring: relay **CH1** → barrier dry-contact "open" input. Recommended for production: vehicle loop
detector / photocell → **DI1**, plate distance 3–5 m, plate width ≥ 130 px in frame, IP65 enclosure, UPS.

> If the office/home LAN uses the same `192.168.1.0/24` subnet as the devices, run
> `scripts/fix_routes.ps1` (elevated) to pin host routes for the camera and relay to the Ethernet NIC.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# fast-alpr pulls opencv-python-headless; two OpenCV builds in one site-packages corrupt each other
# (heap corruption / random crashes). Keep exactly one:
.\.venv\Scripts\python.exe -m pip uninstall -y opencv-python opencv-python-headless
.\.venv\Scripts\python.exe -m pip install --no-deps opencv-python==4.12.0.88

# Start the dashboard, then open http://localhost:8080
.\.venv\Scripts\python.exe dashboard.py
```

In the dashboard enter the camera credentials, optionally tick *remember password*, and press
**Bağlan ve başlat** (connect & start). Model weights (~13 MB) are downloaded on first run.

## Usage

### One-click start / stop (Windows)

`scripts/start_system.ps1` checks the camera and relay, starts the dashboard minimised (the recognition
service auto-starts with the stored credentials), waits until recognition is running and opens the dashboard
in the browser; if the system is already running it only opens the browser. `scripts/stop_system.ps1` stops
recognition gracefully (open tracks logged, relay released) and closes the dashboard. Desktop shortcuts:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_system.ps1   # "Plaka Tanıma Başlat"
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_system.ps1 -Telefon   # + phone access on the LAN (HTTPS :8443)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop_system.ps1    # "Plaka Tanıma Durdur"
```

Cold start to a running system takes ~11 s on the bench.

### Dashboard

```powershell
.\.venv\Scripts\python.exe dashboard.py                         # localhost only
.\.venv\Scripts\python.exe dashboard.py --otomatik-baslatma-yok # don't auto-start with stored credentials
.\.venv\Scripts\python.exe dashboard.py --ag                    # also serve the LAN over HTTPS (:8443)
python cloud.py --kapi-anahtari                                     # cloud side: create the door key, then run "python cloud.py"
python door_sync.py                                                 # door side: enter the cloud address and key (on the door PC)
.\scripts\setup_email.ps1                                        # e-mail notifications: enter the sender Gmail and app password (on this PC)
.\scripts\reset_password.ps1                                     # list accounts and reset a forgotten password (on this PC)
```

On first launch, open http://localhost:8080 and create the administrator account (possible only from this PC).
`--ag` refuses to start before that. The LAN certificate is self-signed (`data/tls/`), so browsers warn once.

### Recognition service (CLI)

```powershell
.\.venv\Scripts\python.exe anpr_service.py                     # interactive: prompts for credentials, opens a window
.\.venv\Scripts\python.exe anpr_service.py --bariyer-kapali    # dry run: never actuates the relay
.\.venv\Scripts\python.exe anpr_service.py --resim car.jpg     # single image
.\.venv\Scripts\python.exe anpr_service.py --klasor photos\    # batch
```

### Utilities

```powershell
.\.venv\Scripts\python.exe camera_config.py durum|plaka|geri  # ONVIF imaging: inspect / tune for ANPR / restore backup
.\.venv\Scripts\python.exe relay.py darbe 1 1000             # pulse relay CH1 for 1 s
.\scripts\relay_test.ps1 durum                               # relay smoke test without Python
```

## Configuration

| Setting | Location | Default | Notes |
|---|---|---|---|
| Camera IP / stream | `anpr_service.py` `KAMERA_IP`, `AKIS` | `192.168.1.211`, `stream0` | |
| Relay IP / channel / pulse | `anpr_service.py` `ROLE_IP`, `BARIYER_KANAL`, `BARIYER_DARBE_MS` | `192.168.1.200`, `1`, `1000` | pulse capped at 5 s in `relay.py` |
| Processing rate | `ISLEM_ARALIGI` | 0.08 s | ≈ 12 recognitions/s max; display is decoupled |
| Processing gate | `HAREKET_KAPISI`, `HAREKET_BEKLEME_SN`, `BOS_TARAMA_ARALIGI` | on, 3 s, 2 s | recognition runs only on motion / tracked plates, plus a periodic safety scan |
| Vehicle sensor | `ARAC_SENSORU_DI` | `None` | e.g. `1`: relay-board DI1 (loop detector) replaces motion detection |
| Region of interest | `ILGI_ALANI` or env `PLAKA_ILGI_ALANI="x1,y1,x2,y2"` | full frame | normalised lane rectangle; only this area is scanned |
| ONNX threads | `MODEL_IS_PARCACIGI` | 2 | default (all cores) was slower *and* burned ~9 cores |
| Tiling | `PARCA_IZGARA` | `2` | `0` disables tiled detection |
| Min. plate width / sharpness | `MIN_PLAKA_GENISLIK`, `MIN_NETLIK` | 60 px, 100 | |
| Fast-path threshold | `KESIN_OKUMA_GUVENI` | 0.97 | |
| Tracker thresholds | `tracker.py` | min. 3 reads, 0.70 agreement, 0.85 mean confidence | calibrated on field captures |
| Re-log debounce | `takip.TEKRAR_SN` | 30 s | measured from *last seen* |
| Who may call what | `auth.YETKILER` | — | anything not listed is denied |
| Roboflow API key | env `ROBOFLOW_API_KEY` | — | benchmarking only; sent as `Authorization: Bearer` |

Thresholds were calibrated on real captures: correct reads scored ≥ 0.94 mean OCR confidence while
motion-blurred false reads scored ≤ 0.82; Laplacian sharpness did **not** separate them, so confidence
is the primary gate.

## Performance

Measured on the bench (16-thread CPU, 3 MP H.265 stream at ~20 fps), recognition service only:

| Scenario | Before | After |
|---|---|---|
| Idle scene, no vehicle | **37 %** of total CPU (~6 cores) | **0.7 %** |
| Detector latency (single call) | 93 ms (ONNX default threads) | 61 ms (2 threads) |

What changed: ONNX Runtime thread cap (oversubscription removed), motion/sensor-gated recognition with
a periodic safety scan, drawing/JPEG encoding only when a viewer, window or preview needs it, and an
optional lane ROI. The dashboard shows live service CPU, processed/incoming fps, latency and gate state.

## Data retention

Tiered storage, run automatically by the dashboard (1 min after start, then every 6 h) or manually
(`python retention.py`, dashboard *Bakımı şimdi çalıştır*):

| Age | Location | Format |
|---|---|---|
| 0 – 30 days | `kayitlar/` | full-quality plate crops, `gecisler.csv`, daily service logs `kayitlar/gunluk/servis_YYYY-MM-DD.log` |
| 30 – 365 days | `kayitlar/arsiv/` | monthly ZIPs: `gecisler_YYYY-MM.zip` (per-day CSV parts, deflated + crops downscaled to ≤ 240 px, JPEG q60 — **−83 %** measured) and `gunluk_YYYY-MM.zip` (deflated logs); downloadable from the dashboard |
| > 365 days | — | deleted (personal-data retention limit) |

`ARSIV_GUN`, `SAKLAMA_GUN`, `FOTO_GENISLIK`, `FOTO_KALITE`, `DISK_UYARI_GB` are configurable in `retention.py`.
Integrity: the pass log is rewritten under an inter-process file lock shared with the recognition service,
ZIPs are written to a temp copy and swapped atomically, sources are deleted only after archiving, and CSV
parts are content-addressed (re-running after a crash never duplicates; late rows for an archived day are
appended as a new part, never dropped). The dashboard warns when free disk space drops below 5 GB.

## Accuracy evaluation

```powershell
# 1) pre-label: writes <dir>\etiketler.csv with the model's guesses (low-confidence rows first)
.\.venv\Scripts\python.exe labeling.py test_resimleri
# 2) verify every row in Excel, set durum = OK (unverified rows trigger a warning: self-comparison inflates scores)
# 3) score
.\.venv\Scripts\python.exe evaluate.py test_resimleri --hatalari-kaydet
```

Alternatively name files after the plate (`34ABC123.jpg`). Roboflow datasets (YOLOv8 export) can be
converted with `prepare_dataset.py <dataset>`; plate text is reconstructed automatically from per-character
annotations, and `evaluate.py --kirpinti` scores OCR on crops. `--dedektor roboflow|ikisi` benchmarks the
hosted detector against the local one.

## Testing

100 hardware-free tests (fake Modbus TCP server, fake recognition process, temporary file system — the real
allow-list, credentials and relay are never touched):

```powershell
foreach ($t in Get-ChildItem tests\test_*.py) { .\.venv\Scripts\python.exe $t.FullName }
# or, with pytest installed:
.\.venv\Scripts\python.exe -m pytest
```

| Suite | Tests | Covers |
|---|---|---|
| `test_tracker.py` | 16 | tracking, voting, debounce, fast path, regression cases from field logs |
| `test_plate_rules.py` | 11 | TR rules, character correction, blue band, TR/foreign classification |
| `test_gate.py` | 11 | Modbus framing, non-blocking pulse, pulse cap, allow-list, gate policy |
| `test_auth.py` | 18 | every endpoint × every role, first-run setup, sessions, lock-out, audit log, HTTPS |
| `test_dashboard.py` | 14 | REST API, CSRF/origin checks, path traversal, MJPEG relay, port exclusivity |
| `test_service_manager.py` | 7 | supervision, restart back-off, auth-failure handling, credential masking, DPAPI |
| `test_roboflow.py` | 5 | response parsing, header auth, key redaction (no network) |
| `test_performance.py` | 13 | motion gate, vehicle sensor + fallback, viewer-aware MJPEG, metrics, ROI parsing |
| `test_database.py` | 11 | schema, one-time CSV migration, concurrent start-up, corrupt/missing database, plate history |
| `test_retention.py` | 8 | tiered archiving, idempotency, crash recovery, late rows, retention, concurrent writers, archive download |

## Project structure

```
├── anpr_service.py          # recognition service (entry point / CLI)
├── tracker.py              # tracker + voting
├── plate_rules.py         # plate rules, TR/foreign classification
├── live_stream.py        # MJPEG live stream
├── relay.py               # Modbus TCP relay driver
├── allowlist.py             # allow-list
├── gate.py            # gate policy
├── dashboard.py              # web dashboard (API)
├── static/index.html      # web dashboard (UI, administrator)
├── static/login.html      # sign-in and first-run setup
├── auth.py                # accounts, sessions, permission table
├── audit.py               # audit log
├── tls.py                 # local HTTPS certificate
├── service_manager.py     # service supervisor
├── credentials.py             # DPAPI credential store
├── camera_config.py        # ONVIF imaging tuning
├── evaluate.py        # accuracy evaluation
├── labeling.py           # semi-automatic labeling
├── prepare_dataset.py       # Roboflow → OCR dataset
├── roboflow_detector.py  # optional hosted detector
├── synthetic_data.py      # synthetic plates
├── scripts/              # PowerShell helpers (relay smoke test, route pinning)
├── tests/                # hardware-free test suites
└── docs/                 # feasibility plan (TR), Turkish manual, images
```

Runtime data (git-ignored): `kayitlar/` (pass log + crops), `data/` (database + migration backup), `kamera_kimlik.bin`,
`onizleme/`, `degerlendirme/`, `veri/`, `egitim_verisi/`.

## Security & privacy

- Plates and images are **personal data** (KVKK / GDPR). Only plate crops are stored, not full frames; runtime
  data never enters the repository. Define a retention period and a privacy notice before deployment.
- Every endpoint is denied unless the permission table grants it to the signed-in role. Passwords are hashed with
  scrypt; sessions are stored hashed; repeated failures are locked out. State changes are written to the audit log
  *before* they run — if the log cannot be written, the barrier does not open from the dashboard.
- Dashboard binds to `127.0.0.1` by default; the LAN is served over HTTPS only. State-changing requests are
  accepted only from the dashboard's own origin; file serving is restricted to `.jpg` crops.
- Camera credentials never appear on command lines, logs or the API; stored only via DPAPI.
- The camera ships with a default password and exposes credential hashes over unauthenticated ONVIF —
  **change the camera password** and keep devices on an isolated VLAN.
- The relay can never be left energised: bounded pulses, release in `finally`, release on shutdown.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Random `python.exe` crashes (`0xc0000374`) | Both `opencv-python` and `opencv-python-headless` installed — keep one (see Quick start). |
| Camera not found at the label IP | Discovered via ONVIF WS-Discovery at `192.168.1.211`. |
| Internet drops when the device cable is plugged in | Same subnet on Wi-Fi and Ethernet — run `scripts/fix_routes.ps1`. |
| Plates missed at distance | Plate < 60 px; move the camera closer (3–5 m) or narrow the field of view. |
| Glare / motion blur | `camera_config.py plaka` (shutter ≤ 1/1000 s, WDR, IR-cut day mode). |
| Dashboard: *"Kullanıcı adı veya şifre yanlış"* | Camera rejected the credentials (RTSP 401); the service is not retried. |

## Roadmap

- [ ] Field accuracy benchmark on a verified, held-out set of real plates
- [ ] OCR fine-tuning on Turkish plates (`fast-plate-ocr[train]`, data via `prepare_dataset.py`)
- [ ] Vehicle-presence gating from loop detector (DI1) and barrier state feedback (DI2)
- [ ] Windows service / auto-start on boot, log rotation and retention policy
- [ ] Varifocal ANPR camera + IR illuminator for night operation
- [x] Role-based access and audit log for the dashboard (guard and resident screens pending)

## Documentation

- [Feasibility & system plan (TR)](docs/feasibility-plan.tr.md)
- [Turkish user manual](docs/README.tr.md)
