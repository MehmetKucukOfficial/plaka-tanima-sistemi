# Plaka Tanima - tek tikla baslatma (masaustu kisayolu bu betigi calistirir)
#  1) Kamera ve role kartina ulasilabiliyor mu kontrol eder
#  2) Yonetim paneli zaten calisiyorsa sadece tarayicida acar
#  3) Calismiyorsa paneli kucultulmus pencerede baslatir (kayitli kamera sifresiyle plaka okuma kendiliginden baslar)
#  4) Plaka okuma hazir olunca paneli tarayicida acar
#  -Telefon: paneli evdeki aga da acar (HTTPS, 8443). Kapatmak icin: Durdur, sonra normal Baslat.
#  -Sessiz: bekci gorevi (Gorev Zamanlayici, 5 dk'da bir). Panel kapanmissa sessizce acar; tarayici
#   acmaz, soru sormaz. 'Durdur' ile bilerek kapatildiysa (data\durduruldu.txt) dokunmaz.
param([switch]$Telefon, [switch]$Sessiz)
$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Plaka Tanima - Baslatiliyor"
$proje = Split-Path -Parent $PSScriptRoot
$python = Join-Path $proje ".venv\Scripts\python.exe"
Set-Location -LiteralPath $proje   # tls modulu buradan yuklenir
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

function Bitir($kod) { if (-not $Sessiz) { Read-Host "  Kapatmak icin Enter" }; exit $kod }

$durdurIsareti = Join-Path $proje "data\durduruldu.txt"   # stop_system.ps1 yazar
if ($Sessiz) {
    if (Test-Path $durdurIsareti) { exit 0 }   # kullanici bilerek durdurdu
} else {
    Remove-Item $durdurIsareti -ErrorAction SilentlyContinue
}

Yaz ""
Yaz "  PLAKA TANIMA SISTEMI" "Cyan"
Yaz "  ---------------------" "Cyan"

# 1) Cihazlar
# Adresler panelin Ayarlar sayfasindan (data\ayarlar.json); dosya yoksa varsayilan
$ayar = $null
try { $ayar = Get-Content (Join-Path $proje "data\ayarlar.json") -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json } catch { }
$kameraIp = if ($ayar -and $ayar.kamera_ip) { $ayar.kamera_ip } else { "192.168.1.211" }
$roleIp = if ($ayar -and $ayar.role_ip) { $ayar.role_ip } else { "192.168.1.200" }
$kamera = PortAcik $kameraIp 554
$role = PortAcik $roleIp 502
Yaz ("  Kamera      : " + $(if ($kamera) { "bagli" } else { "ULASILAMIYOR (kablo / adaptor / 1-2 dk acilis suresi)" })) $(if ($kamera) { "Green" } else { "Yellow" })
Yaz ("  Role karti  : " + $(if ($role) { "bagli" } else { "ULASILAMIYOR (kablo / adaptor)" })) $(if ($role) { "Green" } else { "Yellow" })

# 2-3) Panel
$argumanlar = @("dashboard.py")
if ($Telefon) {
    $argumanlar += "--ag"
    if ((PanelCalisiyor) -and -not (PortAcik "127.0.0.1" 8443)) {
        Yaz "  Panel       : telefon erisimi icin yeniden baslatilacak (plaka okuma kisa sure durur)" "Yellow"
        & (Join-Path $PSScriptRoot "stop_system.ps1")
    }
}
if (PanelCalisiyor) {
    Yaz "  Panel       : zaten calisiyor" "Green"
} else {
    if (-not (Test-Path $python)) { Yaz "  HATA: Python ortami bulunamadi ($python)" "Red"; Bitir 1 }
    Yaz "  Panel       : baslatiliyor..."
    Start-Process -FilePath $python -ArgumentList $argumanlar -WorkingDirectory $proje -WindowStyle Minimized | Out-Null
    $bitis = (Get-Date).AddSeconds(30)
    while (-not (PanelCalisiyor) -and (Get-Date) -lt $bitis) { Start-Sleep -Milliseconds 500 }
    if (-not (PanelCalisiyor)) { Yaz "  HATA: Panel 30 sn icinde acilmadi." "Red"; Bitir 1 }
    Yaz "  Panel       : calisiyor" "Green"
}
if ($Telefon) {
    # panel 8080'i once acar; ilk seferde sertifika uretimi birkac saniye surebilir
    $bitis = (Get-Date).AddSeconds(60)
    while (-not (PortAcik "127.0.0.1" 8443) -and (PanelCalisiyor) -and (Get-Date) -lt $bitis) { Start-Sleep -Milliseconds 500 }
    if (-not (PortAcik "127.0.0.1" 8443)) {
        Yaz "  HATA: Telefon erisimi acilamadi. Once yonetici hesabi olusturulmus olmali." "Red"
        Yaz "  Sistemi normal acmak icin 'Plaka Tanima Baslat' kisayolunu kullanin." "Gray"
        Bitir 1
    }
    $telefonAdresi = "https://" + (& $python -c "from app.adapters import tls; print(tls.ag_adresi())") + ":8443"
}

if ($Sessiz) { exit 0 }   # bekci: panel acik, gerisi (tarayici, bekleme) gereksiz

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
if ($Telefon) {
    Yaz ""
    Yaz "  TELEFONDA ACILACAK ADRES: $telefonAdresi" "Green"
    Yaz "  Telefon ayni Wi-Fi agina bagli olmali. Ilk seferde sertifika uyarisi cikar." "Gray"
    Yaz "  Kapatmak icin: 'Plaka Tanima Durdur', sonra normal 'Plaka Tanima Baslat'." "Gray"
    Read-Host "  Bu pencereyi kapatmak icin Enter"
    exit
}
Start-Sleep -Seconds 6
