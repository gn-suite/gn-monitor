"""PC 프로그램 자동 업데이트: 공개 저장소 gn-suite/gn-monitor 의 GitHub 릴리스."""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile

from common import FROZEN, NO_WINDOW, ROOT, VERSION, adb, log

REPO = "gn-suite/gn-monitor"


def _open(url, accept, timeout):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "GNMonitor-updater"}), timeout=timeout)


def version_tuple(text):
    return tuple(int(p) for p in text.split(".") if p.isdigit())


def check():
    """(PC 프로그램의 새 버전 {"version", "url", "digest"} 또는 최신이면 None, 가장 새 태블릿 앱 버전). 문제가 있으면 RuntimeError."""
    try:
        with _open(f"https://api.github.com/repos/{REPO}/releases?per_page=50", "application/vnd.github+json", 20) as r:
            releases = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):        # 토큰 없이는 한 인터넷 주소에서 1시간에 60번까지
            raise RuntimeError("확인을 너무 자주 했습니다. 잠시 뒤에 다시 하세요")
        raise RuntimeError(f"GitHub 오류 {e.code}")
    except OSError as e:
        raise RuntimeError(f"연결 실패: {e}")
    program, app = None, "0"
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        version = release.get("tag_name", "").lstrip("v")
        for asset in release.get("assets", []):
            if asset["name"] == f"GNMonitor-{version}.zip" and version_tuple(version) > version_tuple(program["version"] if program else VERSION):
                program = {"version": version, "url": asset["url"], "digest": asset.get("digest") or ""}
            # 앱은 바뀐 릴리스에만 붙는다
            if asset["name"] == f"GNMonitor-{version}.apk" and version_tuple(version) > version_tuple(app):
                app = version
    return program, app


def download(update):
    """받아서 검증하고 풀어 둔다. 풀린 폴더를 돌려준다."""
    work = os.path.join(tempfile.gettempdir(), "gnmonitor_update")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    archive = os.path.join(work, "update.zip")
    try:
        response = _open(update["url"], "application/octet-stream", 60)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"받기 실패 {e.code}")
    digest = hashlib.sha256()
    with response, open(archive, "wb") as f:
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
            f.write(chunk)
    if update["digest"] != "sha256:" + digest.hexdigest():
        raise RuntimeError("받은 파일이 손상됐습니다")
    with zipfile.ZipFile(archive) as z:
        z.extractall(work)
    new = os.path.join(work, "GNMonitor")
    if not os.path.exists(os.path.join(new, "GNMonitor.exe")):
        raise RuntimeError("업데이트 파일이 올바르지 않습니다")
    return new


def apply_and_restart(new):
    """프로그램이 끝나길 기다렸다가 파일을 덮어쓰고 다시 켠다. 호출한 뒤 바로 종료해야 한다."""
    if not FROZEN:
        raise RuntimeError("개발판은 업데이트를 설치하지 않습니다")
    try:
        adb("kill-server")   # adb 서버가 남아 있으면 scrcpy\adb.exe 를 덮어쓸 수 없다
    except Exception as e:
        log.info("adb 종료 실패: %s", e)
    script = os.path.join(os.path.dirname(new), "apply.ps1")
    exe = os.path.join(ROOT, "GNMonitor.exe")

    def quote(path):
        return "'" + path.replace("'", "''") + "'"

    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(f"Wait-Process -Id {os.getpid()} -Timeout 60 -ErrorAction SilentlyContinue\n"
                "Start-Sleep -Seconds 1\n"
                f"robocopy {quote(new)} {quote(ROOT)} /E /R:10 /W:1 /XF config.json *.log | Out-Null\n"
                f"Start-Process {quote(exe)}\n")
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
                     creationflags=NO_WINDOW, cwd=tempfile.gettempdir(), close_fds=True)
