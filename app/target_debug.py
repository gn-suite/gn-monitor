"""무선 디버깅 방식: scrcpy 서버의 UHID 기능으로 가상 USB 마우스/키보드를 만든다."""
import os
import queue
import random
import re
import socket
import struct
import subprocess
import threading
import time

import share
from common import ADB, CFG, NO_WINDOW, ROOT, adb, find_serial, log, set_screen
from layout import pace
from keymap import HID, HID_EXT, MODS, VK_HANGUL, VK_HANJA
from target_access import AccessTarget

JAR = os.path.join(ROOT, "scrcpy", "scrcpy-server")
SERVER_VERSION = "5.2"
REMOTE_JAR = "/data/local/tmp/tabmouse-server.jar"
MOUSE_ID, KEYBOARD_ID = 1, 2
MOUSE_DESC = bytes([
    0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x09, 0x01, 0xA1, 0x00,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x05, 0x15, 0x00, 0x25, 0x01, 0x95, 0x05, 0x75, 0x01, 0x81, 0x02,
    0x95, 0x01, 0x75, 0x03, 0x81, 0x01,
    0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03, 0x81, 0x06,
    0x05, 0x0C, 0x0A, 0x38, 0x02, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,
    0xC0, 0xC0,
])
KEYBOARD_DESC = bytes([
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,
    0x75, 0x08, 0x95, 0x01, 0x81, 0x01,
    0x05, 0x08, 0x19, 0x01, 0x29, 0x05, 0x75, 0x01, 0x95, 0x05, 0x91, 0x02, 0x75, 0x03, 0x95, 0x01, 0x91, 0x01,
    0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x15, 0x00, 0x25, 0x65, 0x75, 0x08, 0x95, 0x06, 0x81, 0x00,
    0xC0,
])


def msg_uhid_create(dev_id, name, desc):
    n = name.encode()
    return struct.pack(">BHHHB", 12, dev_id, 0x18D1, 0x4E00 + dev_id, len(n)) + n + struct.pack(">H", len(desc)) + desc


def msg_uhid_destroy(dev_id):
    return struct.pack(">BH", 14, dev_id)


def msg_uhid_input(dev_id, data):
    return struct.pack(">BHH", 13, dev_id, len(data)) + data


def msg_set_clipboard(text):
    data = text.encode("utf-8", "replace")[:200_000]
    return struct.pack(">BQBI", 9, 0, 0, len(data)) + data


class DebugTarget:
    def __init__(self, dev, on_state, on_edge, code=None):
        self.dev = dev
        self.on_state, self.on_edge = on_state, on_edge
        self.q = queue.Queue()
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.status = "태블릿 찾는 중 (무선 디버깅을 켜 주세요)"
        self.serial = None
        self.size = (2000, 1200)
        self.pos = [0, 0]
        self.back = 0
        self.side = "bottom"
        self.inside = False
        self.visit = None
        self.keyboard_lock = threading.Lock()
        self.mods = 0
        self.keys = []
        # GN Monitor 앱을 페어링해 뒀으면 커서가 드나들 때 효과를 그려 달라고 부탁한다
        self.fx = AccessTarget(dev, lambda ok: None, lambda f: None) if dev["token"] else None
        threading.Thread(target=self._run, daemon=True).start()

    @property
    def busy(self):
        """태블릿 앱에서 다른 PC 를 골랐거나 연결을 꺼 두었다."""
        return bool(self.fx and self.fx.busy)

    # ---- 컨트롤러가 부르는 함수
    def stop(self):
        self.stopping.set()
        self.ready.clear()
        if self.fx:
            self.fx.stop()

    def standby(self, show=False):
        if self.fx:
            self.fx.standby(show)

    def send_clip(self, text):
        self._send(("clip", text))

    def capture(self):
        def work():
            def screencap(*display):
                return subprocess.run([ADB, "-s", self.serial, "exec-out", "screencap", "-p", *display], capture_output=True, timeout=20,
                                      creationflags=NO_WINDOW).stdout

            try:
                shot = screencap()
                if not shot.startswith(b"\x89PNG"):     # 폴드처럼 화면이 둘이면 지금 쓰는 화면을 짚어 줘야 한다
                    m = re.search(r"isActive=true, displayId=0, uniqueId='local:(\d+)'", adb("shell", "dumpsys", "display", serial=self.serial))
                    shot = screencap(*(["-d", m.group(1)] if m else []))
                    shot = shot[max(0, shot.find(b"\x89PNG")):]
                share.image_from(self, shot, asked=True)
                if self.fx:
                    self.fx._send({"t": "flash"})
            except Exception as e:
                log.info("캡처 실패: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def enter(self, side, fraction):
        self.side, self.mods, self.keys, self.back = side, 0, [], 0
        threading.Thread(target=self._wake, daemon=True).start()
        w, h = self.size
        self._send(("plug",))   # 가상 마우스를 꽂으면 커서가 화면 가운데에 나타난다
        # 태블릿 커서를 들어오는 쪽 가장자리에 붙인다
        dx, dy = {"bottom": (0, -127), "top": (0, 127), "right": (-127, 0), "left": (127, 0)}[side]
        for _ in range(24):
            self._send(("move", 0, dx, dy))
            self._send(("mouse", 0, 0, 0))
        self.pos = {"bottom": [w / 2, 0], "top": [w / 2, h], "right": [0, h / 2], "left": [w, h / 2]}[side]
        self._effect(True)
        self._keyboard(True)

    def leave(self):
        self.mods, self.keys = 0, []
        self._send(("mouse", 0, 0, 0))
        self._send(("keys", bytes(8)))
        self._effect(False)
        self._keyboard(False)
        self._send(("unplug",))  # 뽑아야 태블릿에 커서가 남지 않는다

    def move(self, dx, dy, buttons):
        self._send(("move", buttons, dx, dy))
        w, h = self.size
        side = self.side
        nx, ny = self.pos[0] + dx, self.pos[1] + dy
        over, inward = {"bottom": (-ny, dy > 0), "top": (ny - h, dy < 0),
                        "right": (-nx, dx > 0), "left": (nx - w, dx < 0)}[side]
        self.pos = [max(0, min(w, nx)), max(0, min(h, ny))]
        if over > 0 and not buttons:
            self.back += min(over, abs(dy) if side in ("bottom", "top") else abs(dx))
            if self.back >= CFG["push_out"] * pace(self.dev):
                self.back = 0
                # 나가는 자리 (0~1)
                self.on_edge(self.pos[0] / w if side in ("bottom", "top") else self.pos[1] / h)
        elif inward:
            self.back = 0

    def button(self, bit, down, buttons):
        self._send(("mouse", buttons, 0, 0))

    def wheel(self, v, h, buttons):
        self._send(("mouse", buttons, max(-127, min(127, v)), max(-127, min(127, h))))

    def key(self, vk, scan, ext, down):
        if vk == VK_HANGUL:  # 한/영 -> 삼성 물리 키보드 언어 전환(Shift+Space)
            if down:
                self._report(self.mods | 0x02, self.keys)
                self._report(self.mods | 0x02, self.keys + [0x2C])
                self._report(self.mods, self.keys)
            return
        if vk == VK_HANJA:
            return
        if vk in MODS:
            self.mods = (self.mods | MODS[vk]) if down else (self.mods & ~MODS[vk])
        else:
            usage = (HID_EXT if ext else HID).get(scan)
            if not usage:
                return
            if down and usage not in self.keys:
                self.keys.append(usage)
            elif not down and usage in self.keys:
                self.keys.remove(usage)
        self._report(self.mods, self.keys)

    # ---- 내부
    def _effect(self, entering):
        if self.fx:
            w, h = self.size
            self.fx._send({"t": "fx", "in": entering, "x": self.pos[0] / w, "y": self.pos[1] / h})

    def _keyboard(self, inside):
        """마우스가 태블릿에 있는 동안 화면 키보드를 막는다. 앱을 페어링했으면 앱이 대신 한다."""
        self.inside = inside
        if self.fx:
            return

        def work():
            with self.keyboard_lock:
                try:
                    adb("shell", "settings", "put", "secure", "show_ime_with_hard_keyboard", "0" if self.inside else "1",
                        serial=self.serial)
                except Exception as e:
                    log.info("화면 키보드 설정 실패: %s", e)
        threading.Thread(target=work, daemon=True).start()

    def _read_messages(self, buf):
        """scrcpy 가 보내는 소식. 태블릿에서 복사한 글자(0)만 쓴다."""
        while buf:
            if buf[0] == 0 and len(buf) >= 5:
                size = 5 + int.from_bytes(buf[1:5], "big")
            elif buf[0] == 1:
                size = 9
            elif buf[0] == 2 and len(buf) >= 5:
                size = 5 + int.from_bytes(buf[3:5], "big")
            elif buf[0] in (0, 2):
                return
            else:               # 모르는 소식이면 어디서 끝나는지 알 수 없다
                buf.clear()
                return
            if len(buf) < size:
                return
            if buf[0] == 0:
                share.receive(self, {"t": "clip", "s": bytes(buf[5:size]).decode("utf-8", "replace")})
            del buf[:size]

    def _report(self, mods, keys):
        self._send(("keys", bytes([mods, 0] + keys[:6] + [0] * (6 - len(keys[:6])))))

    def _send(self, item):
        if self.ready.is_set():
            self.q.put(item)

    def _wake(self):
        try:
            adb("shell", "input", "keyevent", "KEYCODE_WAKEUP", serial=self.serial)
            self._read_size()
            mine = self.visit = object()
            while not self.stopping.wait(2) and self.inside and self.visit is mine:     # 쓰는 동안 돌리거나 접고 펼 수 있다
                self._read_size()
        except Exception as e:
            log.info("wake failed: %s", e)

    def _read_size(self):
        text = adb("shell", "dumpsys", "window", "displays", serial=self.serial)
        # 폴드는 화면이 둘이고 순서도 정해져 있지 않다. 지금 쓰는 화면은 늘 0번이다
        m = re.search(r"Display: mDisplayId=0\b.*?cur=(\d+)x(\d+)", text, re.S)
        if m:
            self.size = (int(m.group(1)), int(m.group(2)))
            set_screen(self.dev, *self.size)

    def _run(self):
        while not self.stopping.is_set():
            try:
                self._session()
            except Exception as e:
                log.info("디버깅 연결 끊김: %s", e)
                self.status = "연결 끊김, 다시 연결 중"
            if self.ready.is_set():
                self.ready.clear()
                self.on_state(False)
            self.stopping.wait(3)

    def _session(self):
        serial = find_serial(self.dev)
        if not serial:
            self.status = "태블릿 찾는 중 (무선 디버깅을 켜 주세요)"
            return
        self.serial = serial
        scid = random.randint(1, 0x7FFFFFFF)
        adb("push", JAR, REMOTE_JAR, serial=serial, timeout=60)
        port = int(adb("forward", "tcp:0", f"localabstract:scrcpy_{scid:08x}", serial=serial))
        server = subprocess.Popen(
            [ADB, "-s", serial, "shell", f"CLASSPATH={REMOTE_JAR}", "app_process", "/",
             "com.genymobile.scrcpy.Server", SERVER_VERSION, f"scid={scid:08x}", "log_level=info",
             "video=false", "audio=false", "control=true", "tunnel_forward=true",
             "send_device_meta=false", "send_dummy_byte=true", "clipboard_autosync=true"]
            # 연결된 동안 화면이 꺼지지 않게 한다. 앱이 있으면 앱이 하고, 없으면 서버가 끝날 때 원래 값으로 돌려놓는다
            + ([] if self.fx else ["screen_off_timeout=86400000"]),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)

        def drain_server():
            for line in server.stdout:
                log.info("server: %s", line.decode("utf-8", "replace").rstrip())

        threading.Thread(target=drain_server, daemon=True).start()
        sock = None
        dead = threading.Event()
        try:
            for _ in range(50):
                try:
                    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                    if sock.recv(1) == b"\x00":
                        break
                    sock.close()
                except OSError:
                    pass
                sock = None
                time.sleep(0.2)
            if not sock:
                raise RuntimeError("scrcpy 서버에 연결하지 못함")
            sock.settimeout(5)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            def drain_socket():
                buf = bytearray()
                while not dead.is_set():
                    try:
                        data = sock.recv(65536)
                        if not data:
                            break
                        buf += data
                        self._read_messages(buf)
                    except socket.timeout:
                        continue
                    except OSError:
                        break
                dead.set()

            threading.Thread(target=drain_socket, daemon=True).start()
            # 가상 키보드가 붙어 있어도 손으로 만질 때 화면 키보드가 뜨도록
            adb("shell", "settings", "put", "secure", "show_ime_with_hard_keyboard", "1", serial=serial)
            sock.sendall(msg_uhid_create(KEYBOARD_ID, "gnmonitor keyboard", KEYBOARD_DESC))
            self._read_size()
            while not self.q.empty():
                self.q.get_nowait()
            if self.stopping.is_set():
                return
            self.ready.set()
            self.status = "연결됨 (무선 디버깅)"
            self.on_state(True)
            log.info("연결됨: %s %s", serial, self.size)
            share.links.add(self)
            self._pump(sock, dead, server)
        finally:
            share.links.discard(self)
            dead.set()
            if sock:
                sock.close()
            server.kill()
            try:
                adb("forward", "--remove", f"tcp:{port}", serial=serial)
            except Exception:
                pass

    def _pump(self, sock, dead, server):
        """큐의 입력을 태블릿으로 보낸다. 밀린 마우스 이동은 합쳐서 보낸다."""
        pending = None
        plugged = False
        while not self.stopping.is_set():
            if dead.is_set() or server.poll() is not None:
                raise RuntimeError("서버 종료")
            if pending is None:
                try:
                    item = self.q.get(timeout=0.5)
                except queue.Empty:
                    continue
            else:
                item, pending = pending, None
            kind = item[0]
            if kind == "plug":
                if not plugged:
                    sock.sendall(msg_uhid_create(MOUSE_ID, "gnmonitor mouse", MOUSE_DESC))
                    plugged = True
                    time.sleep(0.25)   # 안드로이드가 새 마우스를 알아볼 때까지
            elif kind == "unplug":
                if plugged:
                    sock.sendall(msg_uhid_destroy(MOUSE_ID))
                    plugged = False
            elif kind in ("move", "mouse") and not plugged:
                continue
            elif kind == "move":
                _, buttons, dx, dy = item
                while True:
                    try:
                        nxt = self.q.get_nowait()
                    except queue.Empty:
                        break
                    if nxt[0] == "move" and nxt[1] == buttons:
                        dx += nxt[2]
                        dy += nxt[3]
                    else:
                        pending = nxt
                        break
                while dx or dy:
                    sx, sy = max(-127, min(127, dx)), max(-127, min(127, dy))
                    sock.sendall(msg_uhid_input(MOUSE_ID, struct.pack("Bbbbb", buttons, sx, sy, 0, 0)))
                    dx -= sx
                    dy -= sy
            elif kind == "mouse":
                _, buttons, wheel, pan = item
                sock.sendall(msg_uhid_input(MOUSE_ID, struct.pack("Bbbbb", buttons, 0, 0, wheel, pan)))
            elif kind == "clip":
                sock.sendall(msg_set_clipboard(item[1]))
            elif kind == "keys":
                sock.sendall(msg_uhid_input(KEYBOARD_ID, item[1]))
