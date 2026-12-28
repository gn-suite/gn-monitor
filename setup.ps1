# 새 PC 에서 개발/빌드할 준비: 필요한 도구를 받아 저장소 폴더에 둔다. (관리자 권한 불필요)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = "Tls12"
$r = Split-Path -Parent $MyInvocation.MyCommand.Path
New-Item -ItemType Directory -Force "$r\dl\sdk", "$r\bin", "$r\scrcpy" | Out-Null

function Get-Verified($url, $file, $algorithm, $hash) {
    if (-not ((Test-Path $file) -and (Get-FileHash $file -Algorithm $algorithm).Hash -eq $hash)) {
        Write-Host "받는 중: $url"
        Invoke-WebRequest -UseBasicParsing $url -OutFile $file
        if ((Get-FileHash $file -Algorithm $algorithm).Hash -ne $hash) { throw "체크섬이 다릅니다: $file" }
    }
}

# scrcpy 5.2 (adb 와 scrcpy-server 를 쓴다)
if (-not (Test-Path "$r\scrcpy\scrcpy-server")) {
    $base = "https://github.com/Genymobile/scrcpy/releases/download/v5.2"
    Invoke-WebRequest -UseBasicParsing "$base/SHA256SUMS.txt" -OutFile "$r\dl\scrcpy-sums.txt"
    $line = Get-Content "$r\dl\scrcpy-sums.txt" | Where-Object { $_ -match "scrcpy-win64-v5\.2\.zip" } | Select-Object -First 1
    Get-Verified "$base/scrcpy-win64-v5.2.zip" "$r\dl\scrcpy.zip" SHA256 (($line -split "\s+")[0])
    Expand-Archive "$r\dl\scrcpy.zip" "$r\dl\scrcpy-x" -Force
    Copy-Item "$r\dl\scrcpy-x\*\*" "$r\scrcpy\" -Force
}

# FFmpeg
if (-not (Test-Path "$r\bin\ffmpeg.exe")) {
    $url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
    $hash = (Invoke-WebRequest -UseBasicParsing "$url.sha256").Content
    if ($hash -is [byte[]]) { $hash = [Text.Encoding]::ASCII.GetString($hash) }
    Get-Verified $url "$r\dl\ffmpeg.zip" SHA256 $hash.Trim()
    Expand-Archive "$r\dl\ffmpeg.zip" "$r\dl\ffmpeg-x" -Force
    Copy-Item (Get-ChildItem "$r\dl\ffmpeg-x" -Recurse -Filter ffmpeg.exe | Select-Object -First 1).FullName "$r\bin\"
}

# Android SDK (platform 33, build-tools 34). 사용에는 Android SDK 라이선스가 적용된다.
$sdk = "https://dl.google.com/android/repository"
if (-not (Test-Path "$r\dl\sdk\platforms_android-33\android-13\android.jar")) {
    Get-Verified "$sdk/platform-33-ext3_r03.zip" "$r\dl\platform.zip" SHA1 "394bc86d8d3452aa4d419b67743025a6fb2cd9d0"
    Expand-Archive "$r\dl\platform.zip" "$r\dl\sdk\platforms_android-33" -Force
}
if (-not (Test-Path "$r\dl\sdk\build-tools_34.0.0\android-14\aapt2.exe")) {
    Get-Verified "$sdk/build-tools_r34-windows.zip" "$r\dl\build-tools.zip" SHA1 "62cfde1b6fcc3ad12a4d2ba1b537e752768bfd47"
    Expand-Archive "$r\dl\build-tools.zip" "$r\dl\sdk\build-tools_34.0.0" -Force
}

# JDK, Python
if (-not ($env:JAVA_HOME -or (Get-Command javac -ErrorAction SilentlyContinue) -or (Test-Path "$env:ProgramFiles\Microsoft\jdk-*") -or (Test-Path "$env:USERPROFILE\.antigravity*\extensions\redhat.java-*"))) {
    winget install --id Microsoft.OpenJDK.21 --accept-package-agreements --accept-source-agreements
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    winget install --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    Write-Host "Python 을 설치했습니다. 새 터미널에서 setup.ps1 을 한 번 더 실행하세요."
}
Write-Host "준비 완료. android\build.ps1 (태블릿 앱) -> build_release.ps1 (PC 실행 파일)"
