"""복사한 글자와 태블릿 캡처를 PC 와 태블릿들 사이에서 나눈다."""
import base64
import ctypes
import io
import os
import queue
import re
import threading
import time
import winreg
from ctypes import wintypes

from PIL import Image

from common import CFG, log, title

CF_DIB, CF_UNICODETEXT, GMEM_MOVEABLE = 8, 13, 2
LIMIT = 500_000         # 글자 수
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.argtypes, user32.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
CF_PNG = user32.RegisterClipboardFormatW("PNG")
# 비밀번호 관리 프로그램이 "다른 곳에 남기지 말라"고 붙이는 표시
PRIVATE = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")

links = set()           # 글자를 주고받을 수 있는 연결들 (send_clip 을 가진 것)
notify = print          # 알림 띄우기 (gnmonitor 가 바꿔 넣는다)
_lock = threading.RLock()
_current = None         # 마지막으로 나눈 글자


class _Clipboard:
    """다른 프로그램이 쓰는 중이면 잠깐 기다렸다가 연다."""

    def __enter__(self):
        for _ in range(20):
            if user32.OpenClipboard(None):
                return self
            time.sleep(0.02)
        raise OSError("클립보드를 다른 프로그램이 쓰는 중")

    def __exit__(self, *_):
        user32.CloseClipboard()


def get_text():
    with _Clipboard():
        if user32.IsClipboardFormatAvailable(PRIVATE):
            return ""
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        pointer = kernel32.GlobalLock(handle) if handle else None
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)


def put(items):
    """[(형식, 바이트)] 를 클립보드에 넣는다."""
    with _Clipboard():
        user32.EmptyClipboard()
        for kind, data in items:
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(kind, handle):
                kernel32.GlobalFree(handle)
                raise OSError("클립보드에 넣지 못함")


def _spread(text, skip=None):
    for link in list(links):
        if link is not skip:
            link.send_clip(text)


def text_from(link, text):
    """태블릿에서 복사했다: PC 와 다른 태블릿에도 넣는다."""
    global _current
    text = text.replace("\r\n", "\n")
    if not CFG["share_clipboard"] or not text or len(text) > LIMIT:
        return
    with _lock:
        if text == _current:
            return
        _current = text
        try:
            # 윈도우 프로그램은 줄바꿈이 \r\n 이어야 한다
            put([(CF_UNICODETEXT, (text.replace("\n", "\r\n") + "\0").encode("utf-16-le", "replace"))])
        except OSError as e:
            log.info("%s", e)
        _spread(text, link)
        log.info("복사한 글자 %d자: %s -> PC", len(text), title(link.dev))


def folder():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        path = os.path.join(os.path.expandvars(winreg.QueryValueEx(k, "My Pictures")[0]), "GN Monitor")
    os.makedirs(path, exist_ok=True)
    return path


def image_from(link, data, asked=False):
    """태블릿 캡처: 사진 폴더에 저장하고, 바로 붙여넣을 수 있게 복사해 둔다."""
    if not asked and not CFG["share_captures"]:
        return
    image = Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP"))
    kind = "jpg" if image.format == "JPEG" else (image.format or "PNG").lower()
    name = re.sub(r'[\\/:*?"<>|]', "_", title(link.dev))
    path = os.path.join(folder(), f"{name} {time.strftime('%Y%m%d_%H%M%S')}.{kind}")
    with open(path, "wb") as f:
        f.write(data)
    image = image.convert("RGB")
    bmp, png = io.BytesIO(), io.BytesIO()
    image.save(bmp, "BMP")
    image.save(png, "PNG", compress_level=1)
    put([(CF_DIB, bmp.getvalue()[14:]), (CF_PNG, png.getvalue())])
    log.info("캡처 %s: %s", image.size, path)
    notify(f"{title(link.dev)} 캡처를 가져왔습니다. 바로 붙여넣으세요")


_inbox = queue.Queue(maxsize=8)


def receive(link, message):
    """태블릿 앱이 보낸 글자나 그림. 연결 스레드를 붙잡지 않게 따로 처리한다."""
    try:
        _inbox.put_nowait((link, message))
    except queue.Full:
        log.info("받을 것이 밀려서 버림")


def _worker():
    while True:
        link, message = _inbox.get()
        try:
            if message["t"] == "clip":
                text_from(link, message["s"])
            elif message["t"] == "image":
                image_from(link, base64.b64decode(message["data"]), time.monotonic() - getattr(link, "asked", 0) < 20 and message.get("name") == "capture.png")
            else:
                notify("이 화면은 캡처할 수 없습니다")
        except Exception as e:
            log.info("공유 실패: %s", e)


threading.Thread(target=_worker, daemon=True).start()


def watch():
    """PC 에서 복사하는 것을 지켜보다가 태블릿들에 보낸다."""
    global _current
    seen = user32.GetClipboardSequenceNumber()
    while True:
        time.sleep(0.25)
        now = user32.GetClipboardSequenceNumber()
        if now == seen:
            continue
        seen = now
        if not CFG["share_clipboard"] or not links:
            continue
        try:
            with _lock:
                text = get_text().replace("\r\n", "\n")
                if not text:
                    _current = None     # 그림 등을 복사했다. 앞의 글자를 다시 복사하면 또 나눈다
                elif text != _current and len(text) <= LIMIT:
                    _current = text
                    _spread(text)
        except OSError as e:
            log.info("%s", e)
