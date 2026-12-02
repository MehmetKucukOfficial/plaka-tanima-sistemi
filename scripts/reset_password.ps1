# Panel sifresi sifirlama (masaustu kisayolu bu betigi calistirir). Yalnizca bu bilgisayarda calisir.
$Host.UI.RawUI.WindowTitle = "Plaka Tanima - Sifre Sifirla"
$proje = Split-Path -Parent $PSScriptRoot
$python = Join-Path $proje ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {  # calisma kopyasi (.claude\worktrees\ad): ana klasorun ortami kullanilir
    $python = Join-Path $proje "..\..\..\.venv\Scripts\python.exe"
}
if (Test-Path $python) { & $python (Join-Path $proje "auth.py") } else { Write-Host "Python ortami bulunamadi." -ForegroundColor Red }
Read-Host "`nKapatmak icin Enter"
