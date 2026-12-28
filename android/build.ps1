$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$bt = "$root\dl\sdk\build-tools_34.0.0\android-14"
$jar = "$root\dl\sdk\platforms_android-33\android-13\android.jar"
if (-not (Test-Path "$bt\aapt2.exe")) { throw "Android 도구가 없습니다. 먼저 setup.ps1 을 실행하세요" }

# javac: JAVA_HOME, PATH, 흔한 설치 위치 순으로 찾는다
$candidates = @()
if ($env:JAVA_HOME) { $candidates += "$env:JAVA_HOME\bin\javac.exe" }
$found = Get-Command javac -ErrorAction SilentlyContinue
if ($found) { $candidates += $found.Source }
foreach ($pattern in "$env:ProgramFiles\Microsoft\jdk-*\bin\javac.exe", "$env:ProgramFiles\Eclipse Adoptium\*\bin\javac.exe",
        "$env:ProgramFiles\Java\*\bin\javac.exe", "$env:ProgramFiles\Android\Android Studio\jbr\bin\javac.exe",
        "$env:USERPROFILE\.antigravity*\extensions\redhat.java-*\jre\*\bin\javac.exe") {
    $candidates += (Get-ChildItem $pattern -ErrorAction SilentlyContinue).FullName
}
$javac = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $javac) { throw "JDK 가 없습니다. setup.ps1 을 실행하세요" }
$jbin = Split-Path $javac

# 서명 키는 비공개 저장소 gn-suite/gn-monitor-key 에 있는 것만 쓴다. 새로 만들면 설치된 앱을 업데이트할 수 없게 된다.
$ks = "$root\android\gnmonitor.keystore"
$pwfile = "$root\android\gnmonitor.keystore.pass"
if (-not ((Test-Path $ks) -and (Test-Path $pwfile))) { throw "서명 키가 없습니다: $ks (비공개 저장소 gn-suite/gn-monitor-key 에서 복사하세요. 새로 만들지 마세요)" }
$out = "$root\android\out"
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory "$out\classes", "$out\dex" | Out-Null

function Invoke-Step($name) { if ($LASTEXITCODE -ne 0) { throw "$name failed" } }

& "$bt\aapt2.exe" compile --dir "$root\android\res" -o "$out\res.zip"; Invoke-Step aapt2-compile
# APK_VERSION: 앱이 바뀌지 않은 릴리스에서는 지난 APK 의 버전을 그대로 쓴다 (런처와 어긋나지 않게)
$version = if ($env:APK_VERSION) { $env:APK_VERSION } else { (Get-Content "$root\VERSION" -Raw).Trim() }
$parts = $version.Split(".")
$code = [int]$parts[0] * 1000000 + [int]$parts[1] * 10000 + [int]$parts[2]
& "$bt\aapt2.exe" link -I $jar --manifest "$root\android\AndroidManifest.xml" -o "$out\base.apk" --replace-version --version-name $version --version-code $code "$out\res.zip"; Invoke-Step aapt2-link
& $javac -parameters -encoding utf-8 -source 11 -target 11 -classpath $jar -d "$out\classes" (Get-ChildItem "$root\android\src" -Recurse -Filter *.java).FullName; Invoke-Step javac
$classes = (Get-ChildItem "$out\classes" -Recurse -Filter *.class).FullName
& "$jbin\java.exe" -cp "$bt\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $jar --output "$out\dex" $classes; Invoke-Step d8

Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::Open("$out\base.apk", "Update")
[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, "$out\dex\classes.dex", "classes.dex") | Out-Null
# 지엔 런처는 설치된 APK 와 릴리스 파일의 크기가 같으면 "같은 앱"으로 본다. 정렬·서명 여백 때문에 버전이 달라도
# 크기가 같아질 수 있으므로, 이름 길이가 버전마다 다른 파일을 하나 넣어 크기를 다르게 만든다.
$mark = $zip.CreateEntry("assets/build/" + ("v" * (1 + $code % 200)))
$writer = New-Object IO.StreamWriter($mark.Open()); $writer.Write($version); $writer.Dispose()
$zip.Dispose()
& "$bt\zipalign.exe" -f 4 "$out\base.apk" "$out\aligned.apk"; Invoke-Step zipalign

& "$jbin\java.exe" -jar "$bt\lib\apksigner.jar" sign --ks $ks --ks-pass "file:$pwfile" --out "$out\GNMonitor.apk" "$out\aligned.apk"; Invoke-Step apksigner
# 서명 키가 바뀌지 않았는지 확인한다. 바뀌면 이미 설치한 앱을 업데이트할 수 없다.
$expected = "cb5d30697f11fba453d17f330c4b9fe6aca3ebfae451a869a4bc086811f4a78f"
$cert = & "$jbin\java.exe" -jar "$bt\lib\apksigner.jar" verify --print-certs "$out\GNMonitor.apk" | Out-String
if ($cert -notmatch $expected) { Remove-Item "$out\GNMonitor.apk"; throw "서명 키가 원래 키와 다릅니다. gn-suite/gn-monitor-key 의 키를 쓰세요" }
Get-Item "$out\GNMonitor.apk" | Select-Object Name, Length
