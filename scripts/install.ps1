# Plaka Tanima - tek tikla kurulum (paketteki KURULUM.bat bu betigi calistirir)
#  1) Dosyalari hedef klasore kopyalar. Guncellemede data, kayitlar ve .venv korunur; calisan sistem once durdurulur.
#  2) Python 3.11 yoksa paketteki resmi kurucuyu (yoksa sorarak python.org'dan) imzasini kontrol edip bu kullaniciya kurar.
#  3) .venv ortamini kurar, paketleri requirements-lock.txt'deki surumlerle yukler. Pakette kurulum_dosyalari\paketler
#     varsa internet gerekmez.
#  4) Plaka okuma modellerini paketten kopyalar (ilk acilista model indirmesi gerekmez).
#  4b) Kamera/role icin 2. Ethernet girisine sabit adres verir (setup_device_network.ps1; internet girisine dokunmaz).
#  5) Masaustu kisayollarini, oturum acilinca baslatmayi ve 5 dk'lik bekci gorevini kurar.
#  -Deneme: Python ve paket kurulumunu atlar; kisayollari verilen klasorlere yazar (betigi denemek icin).
param(
    [string]$Hedef = "C:\PlakaTanima",
    [switch]$OtomatikBaslatmaYok,
    [switch]$Deneme,
    [string]$KisayolKlasoru = [Environment]::GetFolderPath("Desktop"),
    [string]$BaslangicKlasoru = [Environment]::GetFolderPath("Startup")
)
$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "Plaka Tanima - Kurulum"
$paket = Split-Path -Parent $PSScriptRoot
$PYTHON_SURUM = "3.11.9"   # gelistirmede kullanilan 3.11 serisi; paket surumleri buna gore sabit
$PYTHON_ADRES = "https://www.python.org/ftp/python/$PYTHON_SURUM/python-$PYTHON_SURUM-amd64.exe"
$ekler = Join-Path $paket "kurulum_dosyalari"   # internetsiz paket: Python kurucusu + paketler (build_package.ps1 koyar)

function Yaz($metin, $renk = "Gray") { Write-Host $metin -ForegroundColor $renk }
function Dur($mesaj) {
    Yaz "  HATA: $mesaj" "Red"
    if (-not $Deneme) { Read-Host "  Kapatmak icin Enter" }
    exit 1
}
function Kopyala($kaynak, $hedef, [string[]]$haric = @()) {
    # robocopy: yeni/degisen dosyalari kopyalar; 8 ve ustu hata kodudur
    $arg = @($kaynak, $hedef, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
    if ($haric.Count) { $arg += "/XD"; $arg += $haric }
    & robocopy @arg | Out-Null
    if ($LASTEXITCODE -ge 8) { Dur "Dosyalar kopyalanamadi: $kaynak (robocopy $LASTEXITCODE)" }
}
function Python311 {
    # Once bilinen kullanici kurulum yeri, sonra Windows'un 'py' baslaticisi
    $yol = Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"
    if (Test-Path $yol) { return $yol }
    try { $yol = (& py -3.11 -c "import sys; print(sys.executable)" 2>$null) } catch { $yol = $null }
    if ($yol -and (Test-Path $yol)) { return $yol }
    return $null
}

Yaz ""
Yaz "  PLAKA TANIMA SISTEMI - KURULUM" "Cyan"
Yaz "  ------------------------------" "Cyan"
Yaz "  Kurulacak klasor: $Hedef"

# 1) Dosyalar
$Hedef = [IO.Path]::GetFullPath($Hedef)
$guncelleme = Test-Path (Join-Path $Hedef "dashboard.py")
if ($guncelleme -and -not $Deneme) {
    try {
        $calisiyor = (Invoke-WebRequest "http://127.0.0.1:8080/api/saglik" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200
    } catch { $calisiyor = $false }
    if ($calisiyor) {
        Yaz "  Calisan sistem guncelleme icin durduruluyor..." "Yellow"
        & (Join-Path $Hedef "scripts\stop_system.ps1")
    }
}
if ($paket -ne $Hedef) {
    New-Item -ItemType Directory -Force $Hedef | Out-Null
    # Veri klasorleri pakette yoktur; hedefte varsa robocopy onlara dokunmaz (yine de acikca haric tutulur)
    # kurulum_dosyalari (Python, paketler) yalnizca kurulumda kullanilir; hedefe kopyalanmaz
    $haric = @("data", "kayitlar", "simulasyon", ".venv", "onizleme", "modeller", "kurulum_dosyalari") | ForEach-Object { Join-Path $paket $_ }
    Kopyala $paket $Hedef $haric
}
Yaz ("  Dosyalar    : " + $(if ($guncelleme) { "guncellendi (veriler korundu)" } else { "kopyalandi" })) "Green"

# 2-3) Python ve paketler
$venvPython = Join-Path $Hedef ".venv\Scripts\python.exe"
if ($Deneme) {
    Yaz "  Python      : deneme kipinde atlandi" "Yellow"
} else {
    $python = Python311
    if (-not $python) {
        Yaz "  Python 3.11 bu bilgisayarda yok." "Yellow"
        # Internetsiz paket: kurucu pakette (kurulum_dosyalari\python). Yoksa sorarak python.org'dan indirilir.
        $kurucu = Join-Path $ekler "python\python-$PYTHON_SURUM-amd64.exe"
        $indirildi = $false
        if (-not (Test-Path $kurucu)) {
            Yaz "  Resmi kurucu indirilecek: $PYTHON_ADRES (yaklasik 25 MB)"
            if ((Read-Host "  Indirip kurayim mi? (E/H)") -notmatch "^[EeYy]") { Dur "Python olmadan kurulum yapilamaz." }
            $kurucu = Join-Path $env:TEMP "python-$PYTHON_SURUM-amd64.exe"
            try { Invoke-WebRequest $PYTHON_ADRES -OutFile $kurucu -UseBasicParsing } catch { Dur "Python indirilemedi: $($_.Exception.Message)" }
            $indirildi = $true
        }
        # Yalnizca Python Software Foundation imzali gecerli dosya calistirilir (paketteki de kontrol edilir)
        $imza = Get-AuthenticodeSignature $kurucu
        if ($imza.Status -ne "Valid" -or $imza.SignerCertificate.Subject -notmatch "Python Software Foundation") {
            if ($indirildi) { Remove-Item $kurucu -Force }
            Dur "Python kurucusunun imzasi gecersiz; calistirilmadi."
        }
        Yaz "  Python kuruluyor (bu kullanici icin, 1-2 dk)..."
        $p = Start-Process $kurucu -ArgumentList "/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_test=0", "Include_launcher=1" -Wait -PassThru
        if ($indirildi) { Remove-Item $kurucu -Force -ErrorAction SilentlyContinue }
        $python = Python311
        if ($p.ExitCode -ne 0 -or -not $python) { Dur "Python kurulamadi (kod $($p.ExitCode))." }
    }
    Yaz "  Python      : $python" "Green"
    if (-not (Test-Path $venvPython)) {
        & $python -m venv (Join-Path $Hedef ".venv")
        if ($LASTEXITCODE -ne 0) { Dur "Python ortami (.venv) kurulamadi." }
    }
    $gereksinim = Join-Path $Hedef "requirements-lock.txt"
    if (-not (Test-Path $gereksinim)) { $gereksinim = Join-Path $Hedef "requirements.txt" }
    # --no-deps: kilit dosyasi calisan ortamin tam listesidir. Bagimliliklari pip'e cozdurmek fazladan
    # opencv-python-headless getiriyor; iki ayri cv2 ayni ortamda cakisabilir.
    $paketler = Join-Path $ekler "paketler"
    if (Test-Path $paketler) {
        Yaz "  Paketler yukleniyor (paketten, internet gerekmez, 2-5 dk)..."
        & $venvPython -m pip install --disable-pip-version-check --no-index --find-links $paketler --no-deps -r $gereksinim
        if ($LASTEXITCODE -ne 0) { Dur "Paketler yuklenemedi (paketteki dosyalar eksik ya da bozuk olabilir)." }
    } else {
        Yaz "  Paketler yukleniyor (internet gerekir, ilk kurulumda 5-10 dk)..."
        & $venvPython -m pip install --disable-pip-version-check --no-deps -r $gereksinim
        if ($LASTEXITCODE -ne 0) { Dur "Paketler yuklenemedi. Internet baglantisini kontrol edip KURULUM'u tekrar calistirin." }
    }
    Yaz "  Paketler    : yuklendi" "Green"
}

# 4) Plaka okuma modelleri (kullanicinin .cache klasorune; program oradan okur)
$modeller = Join-Path $paket "modeller"
if (Test-Path $modeller) {
    foreach ($m in Get-ChildItem $modeller -Directory) {
        Kopyala $m.FullName (Join-Path $env:USERPROFILE ".cache\$($m.Name)")
    }
    Yaz "  Modeller    : kopyalandi" "Green"
} else {
    Yaz "  Modeller    : pakette yok, ilk acilista internetten indirilecek" "Yellow"
}

# 4b) Cihaz agi: kamera/role icin 2. Ethernet girisine sabit adres (internet girisine dokunmaz)
$agBetigi = Join-Path $Hedef "scripts\setup_device_network.ps1"
if ($Deneme) {
    & $agBetigi -Deneme
} else {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $agBetigi
    if ($LASTEXITCODE -eq 0 -and (Read-Host "  Kamera 10.77.0.11, role 10.77.0.12 adresine ayarlandi mi? Ayarlara yazayim mi? (E/H)") -match "^[EeYy]") {
        New-Item -ItemType Directory -Force (Join-Path $Hedef "data") | Out-Null
        Push-Location $Hedef   # 'app' paketi bu klasorden yuklenir
        & $venvPython -c "from app.adapters import settings; settings.Ayarlar('data/ayarlar.json').degistir({'kamera_ip': '10.77.0.11', 'role_ip': '10.77.0.12'})"
        Pop-Location
        if ($LASTEXITCODE -eq 0) { Yaz "  Ayarlar     : kamera 10.77.0.11, role 10.77.0.12" "Green" }
    }
}

# 5) Kisayollar
$kabuk = New-Object -ComObject WScript.Shell
function Kisayol($klasor, $ad, $betik, $ek = "") {
    New-Item -ItemType Directory -Force $klasor | Out-Null
    $k = $kabuk.CreateShortcut((Join-Path $klasor "$ad.lnk"))
    $k.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $k.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Hedef "scripts\$betik")`" $ek".Trim()
    $k.WorkingDirectory = $Hedef
    $k.Save()
}
Kisayol $KisayolKlasoru "Plaka Tanıma Başlat" "start_system.ps1"
Kisayol $KisayolKlasoru "Plaka Tanıma Durdur" "stop_system.ps1"
Kisayol $KisayolKlasoru "Plaka Tanıma Telefonla Aç" "start_system.ps1" "-Telefon"
Kisayol $KisayolKlasoru "Plaka Tanıma E-posta Kur" "setup_email.ps1"
Kisayol $KisayolKlasoru "Plaka Tanıma Şifre Sıfırla" "reset_password.ps1"
Kisayol $KisayolKlasoru "Plaka Tanıma Demo (Simülasyon)" "start_demo.ps1"
Yaz "  Kisayollar  : masaustune eklendi" "Green"
# Otomatik baslatma iki parcadir:
#  - Baslangic klasorundeki kisayol: oturum acilinca sistemi baslatir ve paneli tarayicida acar.
#  - Bekci gorevi (Gorev Zamanlayici): oturumdan 3 dk sonra baslar, 5 dk'da bir panel kapanmis mi bakar,
#    kapanmissa sessizce acar. Bu kullanicinin oturumunda calisir: kamera sifresi bu Windows
#    kullanicisina gore sifreli (credentials.py, DPAPI), baska hesap ya da SYSTEM onu cozemez.
$otomatik = Join-Path $BaslangicKlasoru "Plaka Tanıma Başlat.lnk"
$gorevAdi = if ($Deneme) { "Plaka Tanima Bekci (deneme)" } else { "Plaka Tanima Bekci" }
function BekciKur {
    $kullanici = "$env:USERDOMAIN\$env:USERNAME"
    $eylem = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe") `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $Hedef "scripts\start_system.ps1")`" -Sessiz" `
        -WorkingDirectory $Hedef
    $tetik = New-ScheduledTaskTrigger -AtLogOn -User $kullanici
    $tetik.Delay = "PT3M"   # oturum acilisindaki 'Baslat' kisayoluyla yarismasin
    $tetik.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)).Repetition
    $ayar = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -MultipleInstances IgnoreNew
    $kim = New-ScheduledTaskPrincipal -UserId $kullanici -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $gorevAdi -Action $eylem -Trigger $tetik -Settings $ayar -Principal $kim -Force | Out-Null
}
if ($OtomatikBaslatmaYok) {
    Remove-Item $otomatik -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $gorevAdi -Confirm:$false -ErrorAction SilentlyContinue
    Yaz "  Otomatik    : kapali (oturum acilinca baslamaz)" "Yellow"
} else {
    Kisayol $BaslangicKlasoru "Plaka Tanıma Başlat" "start_system.ps1"
    try {
        BekciKur
        Yaz "  Otomatik    : oturum acilinca baslar; kapanirsa 5 dk icinde kendiliginden yeniden acilir" "Green"
    } catch {
        Yaz "  Otomatik    : oturum acilinca baslar (bekci gorevi kurulamadi: $($_.Exception.Message))" "Yellow"
    }
    if ($Deneme) { Unregister-ScheduledTask -TaskName $gorevAdi -Confirm:$false -ErrorAction SilentlyContinue }
}
# Guncelleme icin durdurulan sistem 'bilerek durduruldu' sayilmasin: bekci 5 dk icinde yeniden acar
if (-not $Deneme) { Remove-Item (Join-Path $Hedef "data\durduruldu.txt") -ErrorAction SilentlyContinue }

Yaz ""
Yaz "  KURULUM BITTI." "Cyan"
Yaz "  - Masaustundeki 'Plaka Tanima Baslat' kisayoluyla acin; ilk giriste yonetici hesabini olusturun."
Yaz "  - Elektrik gidip gelince kendiliginden acilmasi icin (bir kez, elle):"
Yaz "      1) BIOS: 'Restore on AC Power Loss' = 'Power On'"
Yaz "      2) Windows otomatik oturum acma: Sysinternals Autologon ya da 'netplwiz' (sifreyi siz girin)"
Yaz "  - Kamera ve role adresleri panelde Ayarlar > Cihaz adresleri bolumundedir."
Yaz "  - Telefondan erisimde Windows bir kez guvenlik duvari izni sorar: 'Ozel ag' icin izin verin."
if (-not $Deneme) { Read-Host "  Kapatmak icin Enter" }
