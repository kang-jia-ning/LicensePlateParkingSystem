$ports = Get-CimInstance Win32_PnPEntity | Where-Object {
    $_.Name -match '\(COM\d+\)' -and
    $_.PNPDeviceID -like 'USB*' -and
    $_.Status -eq 'OK'
} | Sort-Object { if ($_.Name -match 'CH340') { 0 } else { 1 } }

foreach ($p in $ports) {
    if ($p.Name -match '\((COM\d+)\)') {
        Write-Output $Matches[1]
        break
    }
}
