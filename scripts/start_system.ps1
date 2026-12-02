# Plaka Tanima - tek tikla baslatma (masaustu kisayolu bu betigi calistirir)
#  1) Kamera ve role kartina ulasilabiliyor mu kontrol eder
#  2) Yonetim paneli zaten calisiyorsa sadece tarayicida acar
#  3) Calismiyorsa paneli kucultulmus pencerede baslatir (kayitli kamera sifresiyle plaka okuma kendiliginden baslar)
#  4) Plaka okuma hazir olunca paneli tarayicida acar
$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Plaka Tanima - Baslatiliyor"
$proje = Split-Path -Parent $PSScriptRoot
$python = Join-Path $proje ".venv\Scripts\python.exe"
$panel = "http://localhost:8080"   # tarayici icin
# Kontroller icin 127.0.0.1: Windows 'localhost'u once IPv6 (::1) ile dener; panel yalnizca IPv4
# dinledigi icin her istek ~2 sn gecikir ve kontrol zaman asimina dusuyordu.
$api = "http://127.0.0.1:8080"

function Yaz($metin, $renk = "Gray") { Write-Host $metin -ForegroundColor $renk }
function PortAcik($ip, $port, $ms = 1500) {
    $c = New-Object Net.Sockets.TcpClient
    try { return $c.ConnectAsync($ip, $port).Wait($ms) } catch { return $false } finally { $c.Close() }
}
# Panelin her acilista yazdigi, yalnizca bu Windows kullanicisinin okuyabildigi anahtar (giris yerine gecer)
function YerelBaslik { @{ "X-Yerel-Anahtar" = [string](Get-Content (Join-Path $proje "data\yerel_anahtar.txt") -ErrorAction SilentlyContinue) } }
# /api/saglik giris istemez ve veri vermez
function PanelCalisiyor { try { (Invoke-WebRequest "$api/api/saglik" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200 } catch { $false } }

Yaz ""
Yaz "  PLAKA TANIMA SISTEMI" "Cyan"
Yaz "  ---------------------" "Cyan"

# 1) Cihazlar
$kamera = PortAcik "192.168.1.211" 554
$role = PortAcik "192.168.1.200" 502
Yaz ("  Kamera      : " + $(if ($kamera) { "bagli" } else { "ULASILAMIYOR (kablo / adaptor / 1-2 dk acilis suresi)" })) $(if ($kamera) { "Green" } else { "Yellow" })
Yaz ("  Role karti  : " + $(if ($role) { "bagli" } else { "ULASILAMIYOR (kablo / adaptor)" })) $(if ($role) { "Green" } else { "Yellow" })

# 2-3) Panel
if (PanelCalisiyor) {
    Yaz "  Panel       : zaten calisiyor" "Green"
} else {
    if (-not (Test-Path $python)) { Yaz "  HATA: Python ortami bulunamadi ($python)" "Red"; Read-Host "  Kapatmak icin Enter"; exit 1 }
    Yaz "  Panel       : baslatiliyor..."
    Start-Process -FilePath $python -ArgumentList "dashboard.py" -WorkingDirectory $proje -WindowStyle Minimized | Out-Null
    $bitis = (Get-Date).AddSeconds(30)
    while (-not (PanelCalisiyor) -and (Get-Date) -lt $bitis) { Start-Sleep -Milliseconds 500 }
    if (-not (PanelCalisiyor)) { Yaz "  HATA: Panel 30 sn icinde acilmadi." "Red"; Read-Host "  Kapatmak icin Enter"; exit 1 }
    Yaz "  Panel       : calisiyor" "Green"
}

# 4) Plaka okuma
Yaz "  Plaka okuma : bekleniyor..."
$durum = ""
$bitis = (Get-Date).AddSeconds(45)
while ((Get-Date) -lt $bitis) {
    try { $durum = ((Invoke-WebRequest "$api/api/okuma" -Headers (YerelBaslik) -UseBasicParsing -TimeoutSec 3).Content | ConvertFrom-Json).durum } catch {}
    if ($durum -in @("calisiyor", "baglanamadi", "durduruldu")) { break }
    Start-Sleep -Milliseconds 500
}
switch ($durum) {
    "calisiyor"   { Yaz "  Plaka okuma : calisiyor" "Green" }
    "baglanamadi" { Yaz "  Plaka okuma : kameraya baglanamadi - paneldeki 'Baglan ve baslat' ile tekrar deneyin" "Yellow" }
    default       { Yaz "  Plaka okuma : baslamadi - panelden kamera kullanici adi/sifresiyle baslatin" "Yellow" }
}

Start-Process $panel
Yaz ""
Yaz "  Panel tarayicida acildi: $panel" "Cyan"
Yaz "  Sistem kucultulmus 'python' penceresinde calisiyor; o pencereyi KAPATMAYIN." "Gray"
Yaz "  Durdurmak icin masaustundeki 'Plaka Tanima Durdur' kisayolunu kullanin." "Gray"
Start-Sleep -Seconds 6
