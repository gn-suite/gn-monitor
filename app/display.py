"""가상 모니터 켜기/끄기 (설치 뒤에는 관리자 권한이 필요 없다)."""
import ctypes
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes

from common import NO_WINDOW, ROOT, log

DRIVER_NAME = "Virtual Display Driver"
INSTALLER = os.path.join(ROOT, "driver", "install_driver.ps1")
SETTINGS = r"C:\VirtualDisplayDriver\vdd_settings.xml"
PIPE = r"\\.\pipe\MTTVirtualDisplayPipe"
user32 = ctypes.WinDLL("user32")


class DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]


class DEVMODE(ctypes.Structure):
    _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                ("dmPositionX", wintypes.LONG), ("dmPositionY", wintypes.LONG), ("dmDisplayOrientation", wintypes.DWORD),
                ("dmDisplayFixedOutput", wintypes.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD),
                ("dmReserved2", wintypes.DWORD), ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]


DM_POSITION, DM_PELSWIDTH, DM_PELSHEIGHT, DM_DISPLAYFREQUENCY = 0x20, 0x80000, 0x100000, 0x400000
DM_DISPLAYORIENTATION = 0x80
CDS_UPDATEREGISTRY, CDS_NORESET = 0x01, 0x10000000


def devices():
    out = []
    i = 0
    while True:
        d = DISPLAY_DEVICE(cb=ctypes.sizeof(DISPLAY_DEVICE))
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            return out
        out.append((d.DeviceName, d.DeviceString, bool(d.StateFlags & 1)))
        i += 1


class GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


class OUTPUT(ctypes.Structure):     # DXGI_OUTPUT_DESC
    _fields_ = [("name", wintypes.WCHAR * 32), ("rect", wintypes.RECT), ("attached", wintypes.BOOL),
                ("rotation", ctypes.c_uint), ("monitor", ctypes.c_void_p)]


def outputs():
    """첫 그래픽카드에 연결된 모니터 이름들. ddagrab 의 output_idx 와 순서가 같다."""
    pointer = ctypes.POINTER(ctypes.c_void_p)

    def call(obj, index, *args, types=()):      # COM 함수표의 index 번째 함수
        table = ctypes.cast(ctypes.cast(obj, pointer)[0], pointer)
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])(obj, *args)

    def items(obj, index):                      # EnumAdapters, EnumOutputs
        i, item = 0, ctypes.c_void_p()
        while call(obj, index, i, ctypes.byref(item), types=(ctypes.c_uint, pointer)) == 0:
            yield item
            call(item, 2)                       # Release
            i, item = i + 1, ctypes.c_void_p()

    names, factory = [], ctypes.c_void_p()
    # IDXGIFactory1
    iid = GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
    if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)):
        return names
    for number, adapter in enumerate(items(factory, 7)):
        if number == 0:
            for output in items(adapter, 7):
                desc = OUTPUT()
                if call(output, 7, ctypes.byref(desc), types=(ctypes.c_void_p,)) == 0:
                    names.append(desc.name)
                else:
                    names.append("")            # 번호가 밀리지 않게 자리를 남긴다
    call(factory, 2)
    return names


def virtual_devices():
    """가상 모니터 이름들 (번호 순)."""
    names = [d[0] for d in devices() if d[1] == DRIVER_NAME]
    return sorted(names, key=lambda n: int(re.sub(r"\D", "", n) or 0))


def virtual_device():
    return next(iter(virtual_devices()), None)


LOCK = threading.RLock()
claims = {}             # 태블릿 id -> 그 태블릿이 쓰는 가상 모니터


def claim(owner):
    with LOCK:
        names = virtual_devices()
        if claims.get(owner) not in names:
            claims.pop(owner, None)
            free = [n for n in names if n not in claims.values()]
            if not free:
                return None
            claims[owner] = free[0]
        return claims[owner]


def release(owner):
    with LOCK:
        name = claims.pop(owner, None)
        if name:
            detach(name)


def installed():
    return virtual_device() is not None


def install():
    """관리자 승인 창을 띄워 드라이버를 설치한다."""
    args = f'-NoProfile -ExecutionPolicy Bypass -File "{INSTALLER}"'
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", args, None, 0)
    return result > 32


def mode(name, index):
    dm = DEVMODE(dmSize=ctypes.sizeof(DEVMODE))
    return dm if user32.EnumDisplaySettingsW(name, index, ctypes.byref(dm)) else None


def current(name):
    dm = mode(name, -1)
    return (dm.dmPositionX, dm.dmPositionY, dm.dmPelsWidth, dm.dmPelsHeight) if dm else None


def sizes(name=None):
    """드라이버가 지원하는 해상도 (가로 방향 기준, 큰 것부터)."""
    name = name or virtual_device()
    found, i = set(), 0
    while name:
        dm = mode(name, i)
        if not dm:
            break
        found.add((max(dm.dmPelsWidth, dm.dmPelsHeight), min(dm.dmPelsWidth, dm.dmPelsHeight)))
        i += 1
    return sorted(found, reverse=True)


def has_mode(width, height, fps):
    """드라이버 목록에 이 해상도와 주사율이 함께 있는지"""
    name, i = virtual_device(), 0
    while name:
        dm = mode(name, i)
        if not dm:
            break
        if (dm.dmPelsWidth, dm.dmPelsHeight) in ((width, height), (height, width)) and dm.dmDisplayFrequency == fps:
            return True
        i += 1
    return False


def rate(name):
    """켜져 있는 모니터의 주사율"""
    dm = mode(name, -1)
    return dm.dmDisplayFrequency if dm else 60


def best_size(name, want_w, want_h):
    """드라이버가 지원하는 크기 중 원하는 크기에 가장 가까운 것."""
    found = sizes(name)
    if not found:
        return None
    ratio = want_w / want_h
    return min(found, key=lambda s: (abs(s[0] / s[1] - ratio) > 0.03, abs(s[0] - want_w) + abs(s[1] - want_h)))

AUTO = {"auto": 1, "auto_half": 2, "auto_3": 3, "auto_4": 4}      # 자동 해상도: 글자가 몇 배로 커 보이는지


def scaled(size, choice):
    """태블릿 해상도를 배율만큼 줄인 것. 2배는 짧은 쪽을 600, 3배와 4배는 300 밑으로 내리지 않는다."""
    times = AUTO[choice]
    if times == 1:
        return tuple(size)
    factor = min(1, max(1 / times, (600 if times == 2 else 300) / min(size)))
    return tuple(int(v * factor) // 2 * 2 for v in size)


def custom(width, height):
    """직접 입력한 해상도 -> "가로x세로" (긴 쪽이 앞). 쓸 수 없는 값이면 ValueError."""
    try:
        long, short = sorted((int(width), int(height)), reverse=True)
    except ValueError:
        raise ValueError("가로와 세로를 숫자로 입력해 주세요") from None
    if short < 300 or long > 4096:
        raise ValueError("300 ~ 4096 사이로 입력해 주세요")
    return f"{long // 2 * 2}x{short // 2 * 2}"          # 화면 압축은 짝수만 받는다


def _edit_settings(change, done):
    """드라이버 설정 파일을 고치고 다시 읽게 한다 (관리자 권한 불필요). done() 이 참이 될 때까지 기다린다."""
    if not installed():
        return False
    detach()            # 켜진 채로 목록을 바꾸면 드라이버가 죽을 수 있다
    try:
        with open(SETTINGS, encoding="utf-8-sig") as f:
            text = f.read()
        with open(SETTINGS, "w", encoding="utf-8") as f:
            f.write(change(text))
        with open(PIPE, "r+b", buffering=0) as pipe:
            pipe.write("RELOAD_DRIVER".encode("utf-16-le"))
    except OSError as e:
        log.info("드라이버 설정 실패: %s", e)
        return False
    claims.clear()          # 다시 읽으면 가상 모니터 이름이 바뀐다
    for _ in range(30):
        time.sleep(0.5)
        if done():
            time.sleep(1)
            detach()        # 윈도우가 새 모니터를 저절로 켜 두면 마우스가 안 보이는 곳으로 간다
            return True
    log.info("드라이버가 새 설정을 받지 않아 되돌립니다")
    with open(SETTINGS, "w", encoding="utf-8") as f:
        f.write(text)
    return False


refused = set()         # 드라이버가 받지 않은 해상도. 다시 시도하면 화면만 계속 깜빡인다


def ensure_size(width, height, fps=60):
    """드라이버 목록에 없는 해상도와 주사율을 추가한다."""
    size = (max(width, height), min(width, height))
    line = f"<resolution><width>{size[0]}</width><height>{size[1]}</height><refresh_rate>{fps}</refresh_rate></resolution>"

    def change(text):
        return text if line in text else text.replace("</resolutions>", f"    {line}\n    </resolutions>", 1)

    with LOCK:
        if has_mode(*size, fps):
            return True
        if (*size, fps) in refused:
            return False
        done = _edit_settings(change, lambda: has_mode(*size, fps))
        if not done:
            refused.add((*size, fps))
        return done


def ensure_count(count):
    """가상 모니터가 count 개가 되게 한다."""
    with LOCK:
        return len(virtual_devices()) >= count or _edit_settings(
            lambda text: re.sub(r"<count>\d+</count>", f"<count>{count}</count>", text, count=1),
            lambda: len(virtual_devices()) >= count)


def _apply(name, dm):
    r = user32.ChangeDisplaySettingsExW(name, ctypes.byref(dm), None, CDS_UPDATEREGISTRY | CDS_NORESET, None)
    r2 = user32.ChangeDisplaySettingsExW(None, None, None, 0, None)
    log.info("display apply %s %s %s", name, r, r2)
    return r == 0 and r2 == 0


def beside(edge, w, h):
    """기기 배치에서 놓은 자리에 맞춘 왼쪽 위 좌표."""
    left, top, right, bottom = edge["monitor"]
    middle = sum(edge["range"]) // 2
    return {"bottom": (middle - w // 2, bottom), "top": (middle - w // 2, top - h),
            "left": (left - w, middle - h // 2), "right": (right, middle - h // 2)}[edge["side"]]


def attach(name, width, height, side, portrait=False, position=None, edge=None, fps=60):
    """가상 모니터 name 을 확장 모니터로 켠다. (x, y, w, h) 를 돌려준다."""
    size = best_size(name, width, height)
    if not size:
        return None
    w, h = (size[1], size[0]) if portrait else size
    others = [current(d[0]) for d in devices() if d[2] and d[0] != name]
    left = min(x for x, _, _, _ in others)
    top = min(y for _, y, _, _ in others)
    right = max(x + cw for x, _, cw, _ in others)
    bottom = max(y + ch for _, y, _, ch in others)
    # 붙이는 쪽 끝에 있는 모니터에 맞춰 놓는다
    highest = next(m for m in others if m[1] == top)
    lowest = next(m for m in others if m[1] + m[3] == bottom)
    rightmost = next(m for m in others if m[0] + m[2] == right)
    leftmost = next(m for m in others if m[0] == left)
    x, y = {"right": (right, rightmost[1]), "left": (left - w, leftmost[1]),
            "top": (highest[0] + (highest[2] - w) // 2, top - h),
            "bottom": (lowest[0] + (lowest[2] - w) // 2, bottom)}[side]
    if edge and any((ox, oy, ox + ow, oy + oh) == tuple(edge["monitor"]) for ox, oy, ow, oh in others):
        x, y = beside(edge, w, h)
    if position:  # 사용자가 직접 배치한 자리 (겹치면 윈도우가 알아서 붙인다)
        x, y = position
    if any(d[0] == name and d[2] for d in devices()) and current(name) == (x, y, w, h) and rate(name) == fps:
        return x, y, w, h       # 이미 그대로다. 다시 적용하면 다른 태블릿 화면까지 끊긴다
    dm = DEVMODE(dmSize=ctypes.sizeof(DEVMODE), dmFields=DM_POSITION | DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY | DM_DISPLAYORIENTATION,
                 dmDisplayOrientation=1 if portrait else 0,
                 dmPositionX=x, dmPositionY=y, dmPelsWidth=w, dmPelsHeight=h, dmDisplayFrequency=fps)
    if not _apply(name, dm):
        subprocess.run(["DisplaySwitch.exe", "/extend"], creationflags=NO_WINDOW, timeout=20)
        for extra in virtual_devices():     # 쓰지 않는 가상 모니터까지 켜지므로 다시 끈다
            if extra != name and extra not in claims.values():
                detach(extra)
        _apply(name, dm)
    now = current(name)
    return now if now and now[2] else None


def detach(name=None):
    """name 을 끈다. 비우면 가상 모니터를 모두 끈다."""
    for each in [name] if name else virtual_devices():
        if any(d[0] == each and d[2] for d in devices()):
            _apply(each, DEVMODE(dmSize=ctypes.sizeof(DEVMODE), dmFields=DM_POSITION | DM_PELSWIDTH | DM_PELSHEIGHT))
