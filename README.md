# GN Monitor (지엔 모니터)

PC의 마우스·키보드를 안드로이드 태블릿/폰에서도 쓰고, 그 기기를 보조 모니터로도 쓰는 프로그램입니다.

## 연결 방식

| 방식 | 태블릿 앱 | 설명 |
|---|---|---|
| 무선 디버깅 | 불필요 | scrcpy 서버의 UHID 기능으로 가상 USB 마우스/키보드를 만든다 |
| 접근성 | 필요 | TLS 접속 + 6자리 코드 페어링. 커서 오버레이, 제스처, 입력 |
| 보조 모니터 | 필요 | 가상 모니터를 H.264로 전송. 해상도, 가로/세로 선택 |

화면 끝을 마우스로 밀면 넘어가고, 태블릿에서 반대쪽 끝을 밀면 돌아옵니다.
`Ctrl+Alt+F12` 강제 전환, `Ctrl+Alt+End` 종료.

## 폴더

| 경로 | 내용 |
|---|---|
| `app/` | PC 프로그램 (Python, CustomTkinter, Pillow) |
| `android/` | 태블릿 앱 (Java, Android 8.0+) |
| `driver/` | 보조 모니터 드라이버 설치 스크립트 |
| `design/` | 아이콘 생성 스크립트 |
| `docs/` | 사용 설명서 |

## 배포와 업데이트

`main` 에 푸시하면 GitHub Actions 가 빌드해서 릴리스(`v1.1.N`)를 올린다.

- 태블릿 앱: 지엔 런처에서 설치·업데이트 (`GNMonitor-<버전>.apk`)
- PC 프로그램: 처음에는 릴리스의 `GNMonitor-<버전>.zip` 을 풀어 실행하고, 그 뒤로는 프로그램의 「업데이트」에서 받는다.
  공개 저장소라 토큰은 필요 없다.

## 빌드

새 PC에서는 `setup.ps1` 을 실행하면 아래 도구를 받아 같은 위치에 둡니다. 드라이버 파일(`driver/`)은 저장소에 들어 있습니다.

| 위치 | 내용 |
|---|---|
| `scrcpy/` | [scrcpy](https://github.com/Genymobile/scrcpy/releases) 5.2 win64 압축 내용 |
| `bin/ffmpeg.exe` | [FFmpeg](https://www.gyan.dev/ffmpeg/builds) full build |
| `driver/` | [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)의 `MttVDD.inf/.dll/.cat`, `devcon.exe` |
| `dl/sdk/` | Android `platform-33`, `build-tools 34.0.0` |

```powershell
powershell -ExecutionPolicy Bypass -File android\build.ps1   # 태블릿 앱 (JDK 17 이상)
powershell -ExecutionPolicy Bypass -File build_release.ps1   # PC 실행 파일 묶음
```

### 앱 서명 키

서명 키는 이 저장소에 없습니다. 비공개 저장소 `gn-suite/gn-monitor-key` 에 원본이 있습니다. **절대 이 저장소에 올리지 마세요.** (`.gitignore` 로 막아 두었습니다)

- 자동 배포: 이 저장소의 Actions 비밀값 `KEYSTORE_B64`, `KEYSTORE_PASS_B64` 를 씁니다. 코드를 고쳐 `main` 에 올리기만 하면 되고 키를 받을 필요가 없습니다.
- 내 PC 에서 태블릿 앱을 직접 빌드할 때만: 권한이 있는 계정으로 `gn-suite/gn-monitor-key` 의 `gnmonitor.keystore`, `gnmonitor.keystore.pass` 를 `android/` 폴더에 복사합니다.
- **키를 바꾸거나 새로 만들지 마세요.** 키가 달라지면 설치된 앱 위에 업데이트할 수 없습니다. 빌드가 키의 지문을 검사합니다.

## 알려진 한계

- 관리자 권한 창이 선택돼 있으면 마우스/키보드 넘김이 동작하지 않는다.
- 접근성 방식의 Android 12 이하는 글자 입력이 일부 앱에서 안 될 수 있다.
