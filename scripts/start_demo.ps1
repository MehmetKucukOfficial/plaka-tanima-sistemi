# Plaka Tanima - demo (simulasyon) kipi: kamera ve role olmadan musteriye gostermek icin
#  Ayri veri klasoru (simulasyon\) kullanir; gercek kayitlara ve cihazlara dokunmaz. Adres: http://localhost:8090
#  Gercek sistemle (8080) ayni anda calisabilir. Kapatmak icin acilan kucuk pencereyi kapatin.
$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Plaka Tanima - Demo"
$proje = Split-Path -Parent $PSScriptRoot
$python = Join-Path $proje ".venv\Scripts\python.exe"
$api = "http://127.0.0.1:8090"
function Calisiyor { try { (Invoke-WebRequest "$api/api/saglik" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }

if (-not (Calisiyor)) {
    if (-not (Test-Path $python)) { Write-Host "  HATA: Python ortami bulunamadi ($python)" -ForegroundColor Red; Read-Host "  Kapatmak icin Enter"; exit 1 }
    Start-Process -FilePath $python -ArgumentList "dashboard.py", "--simulasyon" -WorkingDirectory $proje -WindowStyle Minimized | Out-Null
    $bitis = (Get-Date).AddSeconds(30)
    while (-not (Calisiyor) -and (Get-Date) -lt $bitis) { Start-Sleep -Milliseconds 500 }
    if (-not (Calisiyor)) { Write-Host "  HATA: Demo 30 sn icinde acilmadi." -ForegroundColor Red; Read-Host "  Kapatmak icin Enter"; exit 1 }
}
Start-Process "http://localhost:8090"
