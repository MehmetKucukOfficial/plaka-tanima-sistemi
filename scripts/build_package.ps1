# Plaka Tanima - kurulum paketini hazirlar (gelistirme bilgisayarinda calistirilir)
#  Cikti: dist\PlakaTanima-<tarih>-<surum>.zip . Icinde: son commit'teki kod (git archive), plaka okuma
#  modelleri (modeller\) ve KURULUM.bat. Musteriye gitmemesi gerekenler pakete girmez:
#  docs\ (is plani, fiyatlar, plakali ekran goruntuleri), CLAUDE.md, veri klasorleri (zaten depoda yok).
#  Commit edilmemis degisiklikler pakete girmez: once commit edin.
#  Internetsiz paket: -Ekler klasorunde (varsayilan: proje\kurulum_dosyalari, depoda yok) python\ (resmi
#  Python kurucusu) ve paketler\ (requirements-lock.txt'deki surumler, "pip download" ile) varsa pakete eklenir;
#  sahada kurulum internetsiz yapilir. Yoksa paket kucuk kalir, kurulum interneti kullanir.
param(
    [string]$Cikti = (Join-Path (Split-Path -Parent $PSScriptRoot) "dist"),
    [string]$Ekler = (Join-Path (Split-Path -Parent $PSScriptRoot) "kurulum_dosyalari")
)
$ErrorActionPreference = "Stop"
$proje = Split-Path -Parent $PSScriptRoot
$surum = "$(Get-Date -Format yyyyMMdd)-$((git -C $proje rev-parse --short HEAD).Trim())"
$gecici = Join-Path $env:TEMP "plaka-paket-$surum"
$kok = Join-Path $gecici "PlakaTanima"
if (Test-Path $gecici) { Remove-Item -Recurse -Force $gecici }
New-Item -ItemType Directory -Force $kok | Out-Null

git -C $proje archive --format=zip -o (Join-Path $gecici "kod.zip") HEAD
if ($LASTEXITCODE -ne 0) { throw "git archive basarisiz" }
Expand-Archive (Join-Path $gecici "kod.zip") $kok
Remove-Item (Join-Path $gecici "kod.zip")
foreach ($ic in "docs", "CLAUDE.md") { Remove-Item -Recurse -Force (Join-Path $kok $ic) -ErrorAction SilentlyContinue }

# Modeller: fast-alpr bunlari kullanicinin .cache klasorune indirir; pakete konunca sahada indirme gerekmez
$modeller = Join-Path $kok "modeller"
foreach ($m in "open-image-models", "fast-plate-ocr") {
    $kaynak = Join-Path $env:USERPROFILE ".cache\$m"
    if (Test-Path $kaynak) { Copy-Item -Recurse $kaynak (Join-Path $modeller $m) }
    else { Write-Host "UYARI: model klasoru yok ($kaynak); sahada ilk acilista indirilecek" -ForegroundColor Yellow }
}

# Internetsiz kurulum dosyalari
$internetsiz = (Test-Path (Join-Path $Ekler "python\*.exe")) -and (Test-Path (Join-Path $Ekler "paketler\*.whl"))
if ($internetsiz) {
    $hedefEk = Join-Path $kok "kurulum_dosyalari"
    New-Item -ItemType Directory -Force $hedefEk | Out-Null
    Copy-Item -Recurse (Join-Path $Ekler "python") $hedefEk
    Copy-Item -Recurse (Join-Path $Ekler "paketler") $hedefEk
} else {
    Write-Host "UYARI: $Ekler icinde python\ ve paketler\ yok; paket kurulumda internet ister" -ForegroundColor Yellow
}

$bat = "@echo off`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0scripts\install.ps1`" %*`r`n"
[IO.File]::WriteAllText((Join-Path $kok "KURULUM.bat"), $bat, [Text.Encoding]::ASCII)
$internetSatiri = if ($internetsiz) {
    "2. KURULUM.bat dosyasina cift tiklayin. Internet GEREKMEZ: Python ve tum paketler bu klasorde (2-5 dk)."
} else {
    "2. KURULUM.bat dosyasina cift tiklayin. Internet bagli olmali (paketler indirilir, 5-10 dk).`n   Python yoksa kurulum sorar ve python.org'dan resmi surumu kurar."
}
$oku = @"
PLAKA TANIMA SISTEMI - KURULUM

Gerekli: Windows 10 ya da 11 (64 bit) kurulu bir bilgisayar.

1. Zip dosyasini acin (sag tik > Tumunu ayikla) ve klasoru kapidaki mini bilgisayara kopyalayin.
$internetSatiri
3. Sistem C:\PlakaTanima klasorune kurulur, masaustune kisayollar eklenir ve
   Windows acilinca kendiliginden baslar.
4. Masaustundeki "Plaka Tanima Baslat" ile acin, ilk giriste yonetici hesabini olusturun.

Guncelleme: yeni paketin KURULUM.bat dosyasini calistirin. Kayitlar ve ayarlar korunur.
Demo: "Plaka Tanima Demo (Simulasyon)" kisayolu kamera olmadan gosterim yapar.
Paket surumu: $surum
"@
[IO.File]::WriteAllText((Join-Path $kok "OKU-BENI.txt"), $oku.Replace("`r`n", "`n").Replace("`n", "`r`n"), (New-Object Text.UTF8Encoding $true))

New-Item -ItemType Directory -Force $Cikti | Out-Null
$ek = if ($internetsiz) { "-internetsiz" } else { "" }
$zip = Join-Path $Cikti "PlakaTanima-$surum$ek.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $kok -DestinationPath $zip
Remove-Item -Recurse -Force $gecici
"{0}  ({1:N1} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)
