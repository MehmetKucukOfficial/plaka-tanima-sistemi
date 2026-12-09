# Plaka Tanima - cihaz agi (kamera ve role kartinin bagli oldugu 2. Ethernet girisi)
#  Kamera ve role, sitenin internet agindan ayri bir girise (PoE switch) baglanir. Bu betik o girise
#  sabit adres verir (varsayilan 10.77.0.1/24, ag gecidi YOK). Boylece sitenin modemi hangi adresi
#  kullanirsa kullansin cakisma olmaz.
#  GUVENLIK: Ag gecidi (internet) olan girise ASLA dokunulmaz; uzaktan baglanti ve internet kopmaz.
#  Cikis kodu: 0 adres verildi, 2 atlandi (giris yok ya da secilmedi), 1 hata.
#  Yonetici izni ister (Windows onay penceresi). -Deneme: yalnizca uygun girisleri listeler, degistirmez.
param(
    [string]$Ip = "10.77.0.1",
    [string]$Giris = "",       # degistirilecek girisin adi (bos: sorulur)
    [switch]$Deneme
)
$ErrorActionPreference = "Stop"
function Yaz($metin, $renk = "Gray") { Write-Host $metin -ForegroundColor $renk }

function InternetGirisleri {
    # Varsayilan yolu (0.0.0.0/0) olan girisler internete cikar; bunlara dokunulmaz
    @(Get-NetRoute -AddressFamily IPv4 -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue |
        ForEach-Object { $_.InterfaceIndex }) | Sort-Object -Unique
}
function Adaylar {
    $internet = InternetGirisleri
    # Yalnizca fiziksel kablolu girisler (Wi-Fi, sanal ve VPN girisleri haric)
    @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object {
        $_.MediaType -eq "802.3" -and $_.ifIndex -notin $internet -and $_.InterfaceDescription -notmatch "Wi-?Fi|Wireless|Virtual|VPN|Bluetooth"
    })
}

try { $adres = [ipaddress]$Ip } catch { Yaz "  HATA: gecersiz adres: $Ip" "Red"; exit 1 }
if (-not ($Ip -match "^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)")) { Yaz "  HATA: yerel ag adresi olmali: $Ip" "Red"; exit 1 }

$adaylar = @(Adaylar)   # tek giris varsa da dizi kalsin (PowerShell tek ogeyi diziden cikarir)
if (-not $Giris) {
    if ($adaylar.Count -eq 0) {
        Yaz "  Cihaz agi   : ikinci bir Ethernet girisi bulunamadi; kamera ve role internet agiyla ayni agda kalir." "Yellow"
        exit 2
    }
    Yaz "  Kamera/role icin kullanilabilecek Ethernet girisleri (internet girisi listede yok):"
    for ($i = 0; $i -lt $adaylar.Count; $i++) {
        $a = $adaylar[$i]
        Yaz ("   {0}) {1}  [{2}]  durum: {3}" -f ($i + 1), $a.Name, $a.InterfaceDescription, $a.Status)
    }
    if ($Deneme) { Yaz "  (deneme kipi: degisiklik yapilmadi)" "Yellow"; exit 0 }
    $secim = Read-Host "  Kamera ve role hangi girise bagli? Numara yazin (bos: atla)"
    if (-not $secim) { Yaz "  Cihaz agi   : atlandi" "Yellow"; exit 2 }
    $no = 0
    if (-not [int]::TryParse($secim, [ref]$no) -or $no -lt 1 -or $no -gt $adaylar.Count) { Yaz "  HATA: gecersiz secim" "Red"; exit 1 }
    $Giris = $adaylar[$no - 1].Name
}

# Adres degistirmek yonetici izni ister: gerekirse ayni betigi yonetici olarak yeniden calistir
$yonetici = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $yonetici) {
    Yaz "  Windows yonetici izni soracak: 'Evet' deyin."
    $p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Ip", $Ip, "-Giris", "`"$Giris`"")
    exit $p.ExitCode
}

# Son kontrol (yonetici olarak): secilen giris hala internet girisi degil mi?
$hedef = Adaylar | Where-Object { $_.Name -eq $Giris }
if (-not $hedef) { Yaz "  HATA: '$Giris' uygun degil (internet girisi ya da kablolu giris degil); dokunulmadi." "Red"; Start-Sleep 5; exit 1 }
Set-NetIPInterface -InterfaceIndex $hedef.ifIndex -AddressFamily IPv4 -Dhcp Disabled
Get-NetIPAddress -InterfaceIndex $hedef.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue
New-NetIPAddress -InterfaceIndex $hedef.ifIndex -IPAddress $Ip -PrefixLength 24 | Out-Null   # ag gecidi verilmez
Yaz "  Cihaz agi   : '$Giris' girisine $Ip/24 verildi (internet girisine dokunulmadi)" "Green"
Start-Sleep 3
exit 0
