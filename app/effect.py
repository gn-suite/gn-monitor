"""마우스가 태블릿으로 넘어가고 돌아올 때 PC 화면에 그리는 파문. 클릭을 막지 않는 투명한 창이다."""
import ctypes
import queue
import threading
import time
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw

from common import log

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
SIZE, FRAMES, SECONDS = 260, 30, 0.45       # 96dpi 기준 크기
# LAYERED | TRANSPARENT | TOPMOST | TOOLWINDOW | NOACTIVATE
STYLE = 0x80000 | 0x20 | 0x8 | 0x80 | 0x08000000

user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetDC.argtypes, user32.GetDC.restype = [wintypes.HWND], wintypes.HDC
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC] + [ctypes.c_void_p] * 2 + [wintypes.HDC, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
user32.MonitorFromPoint.argtypes, user32.MonitorFromPoint.restype = [wintypes.POINT, wintypes.DWORD], wintypes.HMONITOR
gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]

_todo = queue.Queue()


def play(x, y, leaving):
    """leaving: 태블릿으로 넘어감(원이 퍼지며 사라짐). 아니면 돌아옴(큰 원이 커서로 모여듦)."""
    _todo.put((x, y, leaving))


def _frame(size, p, leaving):
    """진행도 p(0~1) 의 그림. 창이 쓰는 형식(투명도를 미리 곱한 BGRA)의 바이트."""
    k = 3
    big = size * k
    ease = 1 - (1 - p) ** 3
    grow = ease if leaving else 1 - ease
    strength = 1 - p if leaving else min(1, p * 4) * (1 - p * p)
    unit = big / SIZE
    image = Image.new("RGBA", (big, big), (56, 189, 248, 0))
    draw = ImageDraw.Draw(image)

    def ring(radius, width, color, alpha, fill=None):
        r, m = radius * unit, big / 2
        draw.ellipse((m - r, m - r, m + r, m + r), fill=fill, outline=color + (round(255 * alpha * strength),), width=round(width * unit))

    ring(10 + 112 * grow, 5, (56, 189, 248), 0.95, (99, 102, 241, round(80 * strength)))
    ring(6 + 70 * grow, 3, (165, 180, 252), 0.8)
    image = image.resize((size, size), Image.LANCZOS)
    r, g, b, a = image.split()
    return Image.merge("RGBA", [ImageChops.multiply(c, a) for c in (b, g, r)] + [a]).tobytes()


def _scale(x, y):
    dpi = wintypes.UINT(96)
    ctypes.windll.shcore.GetDpiForMonitor(wintypes.HMONITOR(user32.MonitorFromPoint(wintypes.POINT(x, y), 2)), 0,
                                          ctypes.byref(dpi), ctypes.byref(wintypes.UINT()))
    return dpi.value / 96


def _show(frames, size, x, y):
    dc = gdi32.CreateCompatibleDC(None)
    header = (ctypes.c_uint32 * 10)(40, size, -size & 0xFFFFFFFF, 1 | 32 << 16)
    bits = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(dc, header, 0, ctypes.byref(bits), None, 0)
    before = gdi32.SelectObject(dc, bitmap)
    window = user32.CreateWindowExW(STYLE, "STATIC", "", 0x80000000, x - size // 2, y - size // 2, size, size, None, None, None, None)
    try:
        area, origin = wintypes.SIZE(size, size), wintypes.POINT(0, 0)
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        start = time.perf_counter()
        while _todo.empty():            # 다음 효과가 오면 바로 넘긴다
            index = int((time.perf_counter() - start) / SECONDS * FRAMES)
            if index >= FRAMES:
                break
            ctypes.memmove(bits, frames[index], len(frames[index]))
            user32.UpdateLayeredWindow(window, None, None, ctypes.byref(area), dc, ctypes.byref(origin), 0, blend, 2)
            if index == 0 or not user32.IsWindowVisible(window):
                user32.ShowWindow(window, 8)
            message = wintypes.MSG()
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(message))
            time.sleep(0.008)
    finally:
        user32.DestroyWindow(window)
        gdi32.SelectObject(dc, before)
        gdi32.DeleteObject(wintypes.HGDIOBJ(bitmap))
        gdi32.DeleteDC(wintypes.HDC(dc))


def _run():
    made = {}

    def frames(size, leaving):
        key = size, leaving
        if key not in made:
            made[key] = [_frame(size, i / FRAMES, leaving) for i in range(FRAMES)]
        return made[key]

    for leaving in (True, False):       # 처음 넘어갈 때 늦지 않게 미리 그려 둔다
        frames(SIZE, leaving)
    while True:
        x, y, leaving = _todo.get()
        try:
            size = round(SIZE * _scale(x, y))
            _show(frames(size, leaving), size, x, y)
        except Exception as e:
            log.info("이동 효과 실패: %s", e)


threading.Thread(target=_run, daemon=True).start()
