# Waveshare Modbus POE ETH Relay (B) - basit Modbus TCP test araci
# Kullanim:
#   .\scripts\relay_test.ps1 durum          -> role ve giris durumlarini okur
#   .\scripts\relay_test.ps1 ac 1           -> CH1 rolesini acar
#   .\scripts\relay_test.ps1 kapat 1        -> CH1 rolesini kapatir
#   .\scripts\relay_test.ps1 darbe 1 1000   -> CH1'i 1000 ms acip kapatir
param(
    [string]$Komut = "durum",
    [int]$Kanal = 1,
    [int]$SureMs = 1000,
    [string]$IP = "192.168.1.200",
    [int]$Port = 502
)

$script:tid = 0
function Send-Modbus([byte[]]$pdu) {
    $script:tid++
    $len = $pdu.Length + 1
    $hdr = [byte[]]@((($script:tid -shr 8) -band 0xFF), ($script:tid -band 0xFF), 0, 0, (($len -shr 8) -band 0xFF), ($len -band 0xFF), 1)
    $c = New-Object Net.Sockets.TcpClient
    if (-not $c.ConnectAsync($IP, $Port).Wait(2000)) { throw "Karta baglanilamadi ($IP`:$Port)" }
    $s = $c.GetStream(); $s.ReadTimeout = 2000
    [byte[]]$msg = $hdr + $pdu
    $s.Write($msg, 0, $msg.Length)
    $buf = New-Object byte[] 260
    $n = $s.Read($buf, 0, 260)
    $c.Close()
    if ($n -lt 9) { throw "Kart cevap vermedi" }
    $resp = $buf[7..($n - 1)]
    if ($resp[0] -band 0x80) { throw "Kart hata kodu dondu: $($resp[1])" }
    return ,$resp
}

function Get-Bits([byte]$fc) {
    $r = Send-Modbus ([byte[]]@($fc, 0, 0, 0, 8))
    $b = $r[2]
    return (0..7 | ForEach-Object { if ($b -band (1 -shl $_)) { "ACIK" } else { "kapali" } })
}

function Set-Relay([int]$ch, [bool]$on) {
    $v = if ($on) { 0xFF } else { 0x00 }
    Send-Modbus ([byte[]]@(5, 0, ($ch - 1), $v, 0)) | Out-Null
}

switch ($Komut) {
    "durum" {
        $r = Get-Bits 1; $d = Get-Bits 2
        "Roleler : " + ((1..8 | ForEach-Object { "CH$_=$($r[$_-1])" }) -join "  ")
        "Girisler: " + ((1..8 | ForEach-Object { "DI$_=$($d[$_-1])" }) -join "  ")
    }
    "ac"    { Set-Relay $Kanal $true;  "CH$Kanal acildi" }
    "kapat" { Set-Relay $Kanal $false; "CH$Kanal kapatildi" }
    "darbe" { Set-Relay $Kanal $true; Start-Sleep -Milliseconds $SureMs; Set-Relay $Kanal $false; "CH$Kanal $SureMs ms darbe verildi" }
    default { "Bilinmeyen komut: $Komut (durum | ac | kapat | darbe)" }
}
