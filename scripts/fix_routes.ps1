# Ag cakismasi duzeltmesi (yonetici olarak calistirilir)
# - 192.168.1.x trafigi Wi-Fi (ev modemi) uzerinden gitsin
# - Sadece kamera (.211) ve role karti (.200) Ethernet kablosundan gitsin
# Geri almak icin: .\scripts\fix_routes.ps1 -GeriAl
param([switch]$GeriAl)
$log = Join-Path $PSScriptRoot "fix_routes.log"
$cihazlar = "192.168.1.200/32", "192.168.1.211/32"
try {
    if ($GeriAl) {
        foreach ($h in $cihazlar) { Remove-NetRoute -DestinationPrefix $h -InterfaceAlias Ethernet -Confirm:$false -ErrorAction SilentlyContinue }
        Set-NetIPInterface -InterfaceAlias Ethernet -AddressFamily IPv4 -AutomaticMetric Enabled
        "GERI ALINDI $(Get-Date)" | Out-File $log -Encoding utf8
    } else {
        Set-NetIPInterface -InterfaceAlias Ethernet -AddressFamily IPv4 -InterfaceMetric 500 -ErrorAction Stop
        foreach ($h in $cihazlar) {
            Remove-NetRoute -DestinationPrefix $h -Confirm:$false -ErrorAction SilentlyContinue
            New-NetRoute -DestinationPrefix $h -InterfaceAlias Ethernet -NextHop 0.0.0.0 -RouteMetric 1 -ErrorAction Stop | Out-Null
        }
        "OK $(Get-Date)" | Out-File $log -Encoding utf8
    }
} catch {
    "HATA: $($_.Exception.Message)" | Out-File $log -Encoding utf8
}
