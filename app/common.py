"""설정, 로그, adb 도우미"""
import hashlib
import winreg
import json
import logging
import os
import subprocess
import sys
import threading
import uuid
from logging.handlers import RotatingFileHandler

FROZEN = getattr(sys, "frozen", False)      # exe 로 묶어서 실행 중
if FROZEN:
    ROOT = APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    ROOT = os.path.dirname(APP_DIR)
APK = os.path.join(ROOT, "apk" if FROZEN else os.path.join("android", "out"), "GNMonitor.apk")
PACKAGE = "com.gneo.gnmonitor"
try:
    with open(os.path.join(ROOT, "VERSION"), encoding="utf-8-sig") as _v:
        VERSION = _v.read().strip()
except OSError:
    VERSION = "0.0.0"
ADB = os.path.join(ROOT, "scrcpy", "adb.exe")
NO_WINDOW = 0x08000000
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

DEFAULTS = {
    "devices": [],                    # 연결할 태블릿들 (DEVICE 참고)
    "selected": "",                   # 설정 창에서 고른 태블릿의 id
    "push_in": 60,                    # 가장자리를 이만큼 밀면 태블릿으로 넘어감
    "custom_sizes": [],               # 사용자 지정 해상도 ("1280x800"), 최근 것부터 5개
    "push_out": 50,                   # 태블릿에서 PC 로 돌아올 때
    "cursor_shape": "arrow",          # 접근성 방식 커서: arrow / dot / ring / cross
    "cursor_color": "#000000",
    "cursor_size": 100,               # %
    "cursor_alpha": 100,              # 불투명도 %
    "share_clipboard": True,          # 복사한 글자를 PC 와 태블릿이 함께 쓴다
    "pc_id": "",                      # 태블릿이 PC 를 구별하는 번호 (처음 켤 때 정한다)
    "standby": True,                  # 5분 동안 안 쓰는 태블릿에 시계 화면을 띄운다 (보조 모니터는 빼고)
    "share_captures": True,           # 태블릿에서 캡처하면 PC 로 가져온다
}
DEVICE = {
    "id": "",
    "name": "새 태블릿",              # 기기 모델 이름 (연결하면 채워진다)
    "alias": "",                      # 사용자가 붙인 이름
    "mode": "access",                 # debug(무선 디버깅) / access(접근성) / monitor(보조 모니터)
    "off": False,                     # 사용자가 연결을 끊어 둔 기기. 다시 연결을 누를 때까지 잇지 않는다
    "told": False,                    # 끊었다는 것을 태블릿 앱에 알렸는지
    "app": "",                        # 태블릿에 깔린 GN Monitor 앱 버전 (연결하면 알려 준다. "0" 은 알려 주지 않는 1.1.3 이하)
    "serial": "",                     # 무선 디버깅으로 쓸 기기 (비우면 다른 태블릿이 쓰지 않는 첫 기기)
    "ip": "", "token": "", "fp": "",  # GN Monitor 앱 페어링
    "host": "",                       # 사용자가 적은 태블릿 주소. 자동 검색이 닿지 않는 네트워크(Tailscale 같은 VPN)에서 쓴다
    "speed": 100,                     # 이 태블릿에서 마우스가 움직이는 속도 % (보조 모니터는 윈도우 속도를 따른다)
    "side": "bottom",                 # 태블릿이 PC 화면의 어느 쪽에 있는지: bottom / top / left / right
    "edge": None,                     # 기기 배치: {"monitor": [l,t,r,b], "side": 방향, "range": [시작, 끝]}
    "on": None,                       # 모니터가 아니라 다른 태블릿 옆에 붙여 두었으면 그 태블릿의 id (그때 edge 는 None, side 는 그 태블릿의 어느 쪽인지)
    "monitor_size": "auto_half",      # 해상도 (배치와 보조 모니터에 함께 쓴다). auto = 태블릿 화면, auto_half / auto_3 / auto_4 = 글자가 2~4배, 또는 "1920x1080"
    "screen": None,                   # 태블릿의 지금 화면 [w, h]. 돌리거나 접고 펴면 바뀐다 (배치 그림용)
    "spots": {},                      # 모든 태블릿의 크기 조합마다 있던 자리. 접었다 펴거나 해상도를 되돌리면 제자리로 온다
    "shrunk": None,                   # 태블릿이 고른 해상도를 재생하지 못해 줄였을 때 [고른 w, h, 줄인 w, h]
    "tablet_size": None,              # 태블릿에 맞는 해상도 [w, h] (메뉴 표시용)
    "fps": 60,                        # 보조 모니터의 초당 장면 수 (30 ~ 120). 태블릿이 못 따라오면 낮춘다
    "mbps": 0,                        # 보조 모니터 영상의 비트레이트 (Mbps). 0 이면 해상도와 장면 수에 맞춘다
    "turn": "auto",                   # 보조 모니터 방향: auto(태블릿을 돌리는 대로) / portrait / landscape
    "portrait": False,                # 보조 모니터가 지금 세로인지 (auto 면 태블릿이 정한다)
    "monitor_pos": None,              # 윈도우 설정에서 옮긴 보조 모니터 위치 [x, y]
}
# 한 대만 쓰던 때의 설정 이름
LEGACY = {"name": "device_name", "mode": "mode", "serial": "device_serial", "ip": "access_ip", "token": "access_token",
          "fp": "access_fp", "side": "side", "edge": "edge", "monitor_size": "monitor_size",
          "tablet_size": "tablet_size", "portrait": "portrait", "monitor_pos": "monitor_pos"}


def new_device(**values):
    return {**DEVICE, "spots": {}, "id": uuid.uuid4().hex[:8], **values}


def set_screen(dev, w, h):
    """태블릿이 알려 준 지금 화면 크기"""
    if 100 <= w <= 20000 and 100 <= h <= 20000 and dev["screen"] != [w, h]:
        dev["screen"] = [w, h]
        save_config()


def title(dev):
    return dev["alias"] or dev["name"]


def machine_id():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            name = winreg.QueryValueEx(k, "MachineGuid")[0]
    except OSError:
        name = os.environ.get("COMPUTERNAME", "")
    return "m" + hashlib.sha256(f"gnmonitor {name}".encode()).hexdigest()[:16]


def migrate(cfg):
    """예전 설정을 읽어도 페어링과 배치가 그대로 남게 한다."""
    if not cfg.get("devices"):
        cfg["devices"] = [new_device(**{"mode": "debug", **{k: cfg[old] for k, old in LEGACY.items() if old in cfg}})]
    for old in (*LEGACY.values(), "enter_push", "leave_push", "monitor_scale", "mouse_speed"):
        cfg.pop(old, None)
    for d in cfg["devices"]:            # 1.1.7 까지 해상도는 보조 모니터에만 쓰였다. 마우스만 넘기던 기기가 갑자기 커지지 않게
        if "screen" not in d and d.get("mode") != "monitor" and d.get("monitor_size") == "auto":
            d["monitor_size"] = "auto_half"
    # 방향이 가로/세로뿐이던 때에 세로를 골라 둔 것은 그대로 둔다
    cfg["devices"] = [{**DEVICE, "spots": {}, "turn": "portrait" if d.get("portrait") else "auto", **d} for d in cfg["devices"]]
    if cfg.get("selected") not in [d["id"] for d in cfg["devices"]]:
        cfg["selected"] = cfg["devices"][0]["id"]
    # 프로그램 폴더를 다른 PC 로 복사하면 그 PC 는 새로 페어링해야 한다. 같은 PC 인 척하면 서로 연결을 끊는다
    mine, before = machine_id(), cfg.get("pc_id") or ""
    if before.startswith("m") and before != mine:
        for d in cfg["devices"]:
            d["token"] = d["fp"] = d["ip"] = ""
    cfg["pc_id"] = mine
    return cfg


CFG = dict(DEFAULTS)
if os.path.exists(CONFIG_PATH):
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            CFG.update(json.load(f))
    except ValueError:      # 저장하다 정전되는 등으로 깨졌다. 따로 두고 처음 설정으로 켠다
        os.replace(CONFIG_PATH, CONFIG_PATH + ".bad")
migrate(CFG)
_save_lock = threading.Lock()


def save_config():
    with _save_lock:    # 태블릿마다 스레드가 있으므로 한 번에 하나씩, 다 쓴 뒤에 바꿔 넣는다
        text = json.dumps(CFG, ensure_ascii=False, indent=2)
        with open(CONFIG_PATH + ".new", "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(CONFIG_PATH + ".new", CONFIG_PATH)


log = logging.getLogger("gnmonitor")
log.setLevel(logging.INFO)
_h = RotatingFileHandler(os.path.join(APP_DIR, "gnmonitor.log"), maxBytes=300_000, backupCount=1, encoding="utf-8")
_h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
log.addHandler(_h)


def adb(*args, serial=None, timeout=20):
    cmd = [ADB] + (["-s", serial] if serial else []) + list(args)
    p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    return p.stdout.decode("utf-8", "replace").strip()


def devices():
    """연결된 안드로이드 기기 [(adb 이름, 모델, 시리얼)]"""
    out = []
    for line in adb("devices", "-l").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            model = next((p[6:] for p in parts if p.startswith("model:")), parts[0])
            out.append((parts[0], model, adb("shell", "getprop", "ro.serialno", serial=parts[0]) or parts[0]))
    return out


_serial_lock = threading.Lock()


def find_serial(dev):
    """dev 로 쓸 기기의 adb 이름. 처음이면 다른 태블릿이 쓰지 않는 기기를 골라 기억한다."""
    with _serial_lock:
        want = dev["serial"]
        taken = {d["serial"] for d in CFG["devices"] if d is not dev}
        for name, model, serial in devices():
            if serial == want or (not want and serial not in taken):
                if (dev["serial"], dev["name"]) != (serial, model):
                    dev["serial"], dev["name"] = serial, model
                    save_config()
                return name
    # 페어링해 둔 기기가 같은 와이파이에 있으면 붙인다
    for line in adb("mdns", "services").splitlines():
        if (not want or want in line) and "_adb-tls-connect" in line:
            adb("connect", line.split()[-1])
    return None
