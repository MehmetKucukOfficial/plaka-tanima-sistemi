# Panel icin kendinden imzali HTTPS sertifikasi uretir (tls.py cagirir). Ek program gerektirmez.
param([string]$Crt, [string]$Key, [string]$Adlar, [string]$Ipler)
$ErrorActionPreference = "Stop"
function Pem($ad, [byte[]]$veri) {
    "-----BEGIN $ad-----`n" + ([Convert]::ToBase64String($veri, "InsertLineBreaks") -replace "`r", "") + "`n-----END $ad-----`n"
}
$p = New-Object Security.Cryptography.CngKeyCreationParameters
$p.ExportPolicy = [Security.Cryptography.CngExportPolicies]::AllowPlaintextExport
$p.Parameters.Add((New-Object Security.Cryptography.CngProperty "Length", ([BitConverter]::GetBytes(2048)), "None"))
$cng = [Security.Cryptography.CngKey]::Create([Security.Cryptography.CngAlgorithm]::Rsa, [NullString]::Value, $p)  # adsiz = gecici; $null bos ada donusup Windows deposuna kaydedilir
$rsa = New-Object Security.Cryptography.RSACng $cng
$istek = New-Object Security.Cryptography.X509Certificates.CertificateRequest "CN=Plaka Tanima Paneli", $rsa, `
    ([Security.Cryptography.HashAlgorithmName]::SHA256), ([Security.Cryptography.RSASignaturePadding]::Pkcs1)
$san = New-Object Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder
foreach ($a in $Adlar.Split(",")) { if ($a) { $san.AddDnsName($a) } }
foreach ($i in $Ipler.Split(",")) { if ($i) { $san.AddIpAddress([Net.IPAddress]::Parse($i)) } }
$istek.CertificateExtensions.Add($san.Build($false))
$istek.CertificateExtensions.Add((New-Object Security.Cryptography.X509Certificates.X509BasicConstraintsExtension $false, $false, 0, $true))
$simdi = [DateTimeOffset]::UtcNow
$s = $istek.CreateSelfSigned($simdi.AddDays(-1), $simdi.AddDays(365))
[IO.File]::WriteAllText($Key, (Pem "PRIVATE KEY" $cng.Export([Security.Cryptography.CngKeyBlobFormat]::Pkcs8PrivateBlob)))
[IO.File]::WriteAllText($Crt, (Pem "CERTIFICATE" $s.RawData))
