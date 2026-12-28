# GN Monitor 보조 모니터 드라이버 설치 (관리자 권한 필요, PC마다 한 번)
# 드라이버: Virtual Display Driver (MikeTheTech, SignPath 서명) https://github.com/VirtualDrivers/Virtual-Display-Driver
param([switch]$Uninstall)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $env:TEMP "gnmonitor_driver.log"
Start-Transcript -Path $log -Force | Out-Null
try {
    if ($Uninstall) {
        & "$here\devcon.exe" remove "Root\MttVDD"
        Write-Host "제거 완료"
        return
    }
    $dir = "C:\VirtualDisplayDriver"
    New-Item -ItemType Directory -Force $dir | Out-Null
    $sizes = "1280x800","1366x768","1600x900","1920x1080","1920x1200","2000x1200","2048x1536","2176x1812",
             "2184x1968","2208x1768","2316x1904","2340x1080","2400x1080","2560x1440","2560x1600","2732x2048",
             "2800x1752","2880x1800","2960x1848","3120x1440"
    # 절반 해상도 (짧은 쪽은 600 밑으로 내리지 않는다)
    $sizes += $sizes | ForEach-Object {
        $w, $h = [int[]]($_ -split "x"); $f = [Math]::Max(0.5, 600 / $h)
        "{0}x{1}" -f ([int][Math]::Floor($w * $f / 2) * 2), ([int][Math]::Floor($h * $f / 2) * 2)
    }
    $sizes = $sizes | Select-Object -Unique
    $res = ($sizes | ForEach-Object { $w, $h = $_ -split "x"; "        <resolution><width>$w</width><height>$h</height><refresh_rate>60</refresh_rate></resolution>" }) -join "`r`n"
    $xml = @"
<?xml version='1.0' encoding='utf-8'?>
<vdd_settings>
    <monitors><count>1</count></monitors>
    <gpu><friendlyname>default</friendlyname></gpu>
    <global><g_refresh_rate>60</g_refresh_rate></global>
    <resolutions>
$res
    </resolutions>
    <options>
        <CustomEdid>false</CustomEdid><PreventSpoof>false</PreventSpoof><EdidCeaOverride>false</EdidCeaOverride>
        <HardwareCursor>true</HardwareCursor><SDR10bit>false</SDR10bit><HDRPlus>false</HDRPlus>
        <logging>false</logging><debuglogging>false</debuglogging>
    </options>
</vdd_settings>
"@
    [IO.File]::WriteAllText("$dir\vdd_settings.xml", $xml, (New-Object Text.UTF8Encoding($false)))

    if (Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.FriendlyName -eq "Virtual Display Driver" }) {
        & "$here\devcon.exe" restart "Root\MttVDD"
        Write-Host "이미 설치되어 있음"
        return
    }
    & "$here\devcon.exe" install "$here\MttVDD.inf" "Root\MttVDD"
    if ($LASTEXITCODE -gt 1) { throw "devcon 실패: $LASTEXITCODE" }
    Write-Host "설치 완료"
}
finally { Stop-Transcript | Out-Null }
