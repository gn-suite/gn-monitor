# PC 실행 파일 묶음(release\GNMonitor, release\GNMonitor.zip)을 만든다.
$ErrorActionPreference = "Stop"
$r = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not (Test-Path "$r\venv")) { python -m venv "$r\venv" }
& "$r\venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check pyinstaller pillow customtkinter==5.2.2
if ($LASTEXITCODE -ne 0) { throw "pip failed" }
if (Test-Path "$r\release") { Remove-Item "$r\release" -Recurse -Force }

$prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"   # pyinstaller 는 진행 상황을 stderr 로 쓴다
& "$r\venv\Scripts\pyinstaller.exe" --noconfirm --noconsole --collect-data customtkinter --log-level WARN --name GNMonitor --icon "$r\app\icon.ico" `
    --paths "$r\app" --distpath "$r\release" --workpath "$r\venv\work" --specpath "$r\venv" "$r\app\gnmonitor.py"
$ErrorActionPreference = $prev
if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed" }

$out = "$r\release\GNMonitor"
New-Item -ItemType Directory -Force "$out\scrcpy", "$out\bin", "$out\driver", "$out\apk" | Out-Null
foreach ($f in "adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "libusb-1.0.dll", "scrcpy-server", "LICENSE.txt") {
    Copy-Item "$r\scrcpy\$f" "$out\scrcpy\"
}
Copy-Item "$r\bin\ffmpeg.exe" "$out\bin\"
Copy-Item "$r\driver\*" "$out\driver\"
Copy-Item "$r\android\out\GNMonitor.apk" "$out\apk\"
Copy-Item "$r\app\icon.ico", "$r\app\icon64.png", "$r\VERSION" $out
Copy-Item "$r\docs\*" $out
Copy-Item "$r\app\fonts" $out -Recurse
$version = (Get-Content "$r\VERSION" -Raw).Trim()
Compress-Archive -Path $out -DestinationPath "$r\release\GNMonitor-$version.zip" -Force
Copy-Item "$r\android\out\GNMonitor.apk" "$r\release\GNMonitor-$version.apk"
Get-ChildItem "$r\release" -File | Select-Object Name, Length
