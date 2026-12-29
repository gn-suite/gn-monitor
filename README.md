<p align="center"><img src="design/icon.png" width="112" alt=""></p>
<h1 align="center">GN Monitor (지엔 모니터)</h1>
<p align="center">PC의 마우스와 키보드를 안드로이드 태블릿·폰에서 그대로 쓰고, 태블릿을 보조 모니터로도 씁니다.</p>
<p align="center"><a href="https://github.com/gn-suite/gn-monitor/releases/latest"><b>최신 버전 받기</b></a></p>

![PC 프로그램 화면](design/screenshot.png)

## 할 수 있는 일

- **마우스·키보드 넘기기**: 모니터 끝으로 마우스를 밀면 태블릿으로 넘어가고, 반대쪽 끝을 밀면 돌아옵니다.
- **기기마다 다른 마우스 속도**: 태블릿마다 20~500%로 따로 정합니다.
- **보조 모니터**: 태블릿을 윈도우의 모니터 하나로 씁니다. 태블릿을 돌리거나 접고 펴면 PC 화면도 따라 바뀝니다(자동). 방향(자동/세로/가로)을 고를 수 있습니다. 부드러움(30~120fps)과 화질(비트레이트)은 막대로 조절합니다.
- **복사·붙여넣기 공유**: 한쪽에서 복사한 글자를 다른 쪽에 붙여넣습니다.
- **캡처 가져오기**: 태블릿을 조작하는 중에 `PrtSc` 를 누르거나 태블릿에서 캡처하면, PC에 저장되고 바로 붙여넣을 수 있습니다.
- **여러 대 연결**: 태블릿 여러 대를 한꺼번에 쓰고, 기기마다 다른 방식을 고를 수 있습니다.
- **PC 여러 대**: 태블릿 앱에서 쓸 PC를 골라 바꿉니다. 한 번에 한 대만 연결됩니다.

## 필요한 것

- Windows 10/11 64비트 PC
- Android 8.0 이상 태블릿이나 폰
- 둘 다 같은 공유기(와이파이)에 연결. 다른 네트워크라면 Tailscale 같은 VPN으로 잇고, 페어링 전에 "주소"에 태블릿의 VPN 주소를 적습니다(접근성, 보조 모니터). 주소는 태블릿 앱의 코드 아래에 나옵니다

## 설치

**1. PC**

[최신 릴리스](https://github.com/gn-suite/gn-monitor/releases/latest)에서 `GNMonitor-<버전>.zip` 을 받아 압축을 풀고 `GNMonitor.exe` 를 실행합니다.
윈도우가 "PC 보호" 창을 띄우면 `추가 정보` > `실행` 을 누르세요. 코드 서명 인증서가 없는 프로그램이라 나올 수 있습니다.

**2. 태블릿**

[릴리스 목록](https://github.com/gn-suite/gn-monitor/releases)에서 가장 최근의 `GNMonitor-<버전>.apk` 를 받아 설치합니다. 태블릿 앱이 바뀌지 않은 버전에는 APK가 없습니다. PC용 zip 안의 `apk` 폴더에도 같은 앱이 들어 있습니다.

**3. 접근성 켜기**

태블릿의 `설정` > `접근성` > `설치된 앱` > `GN Monitor` 를 켭니다. "제한된 설정"이라고 막히면 `설정` > `애플리케이션` > `GN Monitor` 오른쪽 위 `⋮` > `제한된 설정 허용` 을 먼저 누르세요.

**4. 연결**

태블릿에서 GN Monitor 앱을 **열어 둔 채로**, 화면에 보이는 6자리 코드를 PC 프로그램에 넣습니다. 처음 한 번만 하면 됩니다.

**5. 배치**

PC 프로그램의 "기기 배치"에서 태블릿을 끌어 실제 놓인 자리에 둡니다. 초록 선이 마우스가 넘어가는 곳입니다. 모서리에 놓아 모니터 두 개에 닿으면 양쪽으로 다 넘어갑니다(접근성, 보조 모니터). "해상도"는 PC가 그 태블릿을 어떤 크기로 보는지입니다. 태블릿마다 하나를 고르면(기본값 자동 2, 사용자 지정 가능) 배치와 마우스 이동, 보조 모니터에 똑같이 쓰입니다. 접근성 방식의 태블릿끼리 붙여 두면 PC를 거치지 않고 바로 넘어갑니다. 모니터에 닿지 않게 다른 태블릿 옆에만 붙여도 되고, 그때는 그 태블릿을 거쳐서 드나듭니다.

## 연결 방식

| 방식 | 태블릿 앱 | 이런 때 |
|---|---|---|
| 접근성 | 필요 | 기본. 한 번 켜 두면 태블릿을 다시 켜도 이어집니다 |
| 무선 디버깅 | 없어도 됨 | 앱을 깔 수 없을 때. 진짜 USB 마우스·키보드처럼 동작합니다. 태블릿을 재부팅하면 다시 켜야 합니다 |
| 보조 모니터 | 필요 | 화면을 넓혀 쓸 때. 처음 한 번 PC에 드라이버를 설치합니다(관리자 승인) |

## 단축키

| 키 | 동작 |
|---|---|
| `Ctrl+Alt+F12` | PC ↔ 태블릿 강제 전환 |
| `Ctrl+Alt+End` | 프로그램 종료 |
| `PrtSc` (태블릿 조작 중) | 태블릿 화면을 캡처해 PC로 가져오기 |

## 업데이트

- **PC**: 프로그램이 새 버전을 알려 주면 「설치하고 다시 시작」을 누릅니다. 로그인이나 토큰은 필요 없습니다.
- **태블릿**: GN Monitor 앱 화면의 「업데이트 확인」을 누릅니다. 새 버전이 있으면 버튼이 파란 「업데이트」로 바뀌고, 누르면 받아서 설치 창을 띄웁니다. 처음 한 번은 안드로이드가 이 앱의 설치를 허용할지 묻습니다. PC 프로그램에도 "앱 업데이트 필요"라고 나옵니다.
  1.1.4 이하에서는 이 버튼이 없으니 [릴리스 목록](https://github.com/gn-suite/gn-monitor/releases)에서 새 APK를 받아 덮어 설치하세요.

## 보안과 개인정보

- PC와 태블릿은 같은 네트워크 안에서 직접 연결합니다. 중간 서버가 없고, 밖으로 나가는 통신은 GitHub 업데이트 확인과 내려받기뿐입니다.
- 접근성·보조 모니터 방식은 TLS로 암호화하고, 처음 페어링한 태블릿의 인증서만 믿습니다.
- 6자리 코드는 네트워크로 보내지 않습니다(SPAKE2). 새 PC는 앱 화면을 열어 둔 동안만 받고, 5번 틀리면 코드가 바뀌고 1분 동안 잠깁니다.
- 접근성 권한은 마우스·키보드 동작을 태블릿에 전하고, 커서를 그리고, 복사한 글자를 나누고, 화면을 캡처하는 데 씁니다. 사진 권한은 태블릿에서 찍은 캡처를 PC로 보낼 때만 씁니다.
- 복사·캡처 공유는 프로그램이나 앱에서 끌 수 있습니다.

## 알려진 한계

- 관리자 권한으로 실행한 창이 선택돼 있으면 마우스·키보드가 넘어가지 않습니다.
- 접근성 방식의 Android 12 이하 기기는 일부 앱에서 글자 입력이 안 될 수 있습니다.

---

## 개발

### 폴더

| 경로 | 내용 |
|---|---|
| `app/` | PC 프로그램 (Python, CustomTkinter) |
| `android/` | 태블릿 앱 (Java) |
| `driver/` | 보조 모니터 드라이버와 설치 스크립트 |
| `design/` | 아이콘과 그림 |
| `docs/` | PC 프로그램에 함께 넣는 설명서와 구성요소 라이선스 |

### 배포

`main` 에 올리면 GitHub Actions 가 빌드해서 릴리스를 올립니다. 버전은 `VERSION` 의 앞 두 자리에 다음 번호를 붙입니다. `.md` 와 `docs/` 만 바뀌면 릴리스하지 않고, 그 밖의 파일이라도 배포하지 않으려면 커밋 메시지에 `[skip ci]` 를 넣습니다.
APK는 `android/` 가 바뀐 릴리스에만 붙습니다.

### 직접 빌드

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1            # 도구 받기 (scrcpy, FFmpeg, Android SDK)
powershell -ExecutionPolicy Bypass -File android\build.ps1    # 태블릿 앱 (JDK 17 이상, 서명 키 필요)
powershell -ExecutionPolicy Bypass -File build_release.ps1    # PC 실행 파일 묶음
```

### 앱 서명 키

서명 키는 이 저장소에 없습니다. 원본은 관리자만 볼 수 있는 비공개 저장소 `gn-suite/gn-monitor-key` 에 있습니다.

- **이 저장소에 키를 올리지 마세요.** `.gitignore` 로 막아 두었습니다.
- **자동 배포**는 Actions 비밀값 `KEYSTORE_B64`, `KEYSTORE_PASS_B64` 를 씁니다. 코드를 고쳐 `main` 에 올리는 데는 키가 필요 없습니다.
- **직접 빌드**할 때만 `gnmonitor.keystore`, `gnmonitor.keystore.pass` 를 `gn-monitor-key` 에서 `android/` 로 복사합니다.
- **키를 바꾸거나 새로 만들지 마세요.** 키가 달라지면 설치된 앱을 업데이트할 수 없습니다. 빌드가 키의 지문을 확인합니다.

## 함께 쓰는 프로그램

[scrcpy](https://github.com/Genymobile/scrcpy) (Apache-2.0), Android platform-tools, [FFmpeg](https://ffmpeg.org) (GPL-3.0), [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) (MIT), [Pretendard](https://github.com/orioncactus/pretendard) (OFL-1.1), [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) (MIT). 자세한 내용은 [`docs/THIRD_PARTY.txt`](docs/THIRD_PARTY.txt)에 있습니다.
