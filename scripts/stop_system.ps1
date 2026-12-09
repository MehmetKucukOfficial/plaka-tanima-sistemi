# Plaka Tanima - duzgun kapatma (masaustu kisayolu bu betigi calistirir)
#  1) Plaka okumayi panel uzerinden durdurur: acik izler kaydedilir, bariyer rolesi birakilir
#  2) Yonetim panelini kapatir
$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Plaka Tanima - Durduruluyor"
$panel = "http://127.0.0.1:8080"  # 'localhost' IPv6 denemesi yuzunden yavas; Origin de ayni adres olmali
$proje = Split-Path -Parent $PSScriptRoot
$anahtar = [string](Get-Content (Join-Path $proje "data\yerel_anahtar.txt") -ErrorAction SilentlyContinue)  # panelin yazdigi yerel anahtar
function Yaz($metin, $renk = "Gray") { Write-Host $metin -ForegroundColor $renk }

Yaz ""
Yaz "  PLAKA TANIMA SISTEMI - DURDUR" "Cyan"
try {
    Invoke-WebRequest "$panel/api/okuma/durdur" -Method Post -Body "{}" -ContentType "application/json" `
        -Headers @{ Origin = $panel; "X-Yerel-Anahtar" = $anahtar } -UseBasicParsing -TimeoutSec 20 | Out-Null
    Yaz "  Plaka okuma : durduruldu (kayitlar yazildi, role birakildi)" "Green"
} catch {
    Yaz "  Plaka okuma : panel cevap vermedi (zaten kapali olabilir)" "Yellow"
}

# Bekci gorevi (start_system.ps1 -Sessiz) bilerek kapatilan sistemi yeniden acmasin; 'Baslat' bu isareti siler
Set-Content (Join-Path $proje "data\durduruldu.txt") (Get-Date -Format s) -ErrorAction SilentlyContinue
$surecler = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "dashboard\.py|anpr_service\.py" }
foreach ($s in $surecler) { Stop-Process -Id $s.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 800
$kalan = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "dashboard\.py|anpr_service\.py" }).Count
if ($kalan -eq 0) { Yaz "  Panel       : kapatildi" "Green" } else { Yaz "  UYARI: $kalan surec kapanmadi" "Yellow" }
Yaz ""
Start-Sleep -Seconds 4
