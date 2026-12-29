"""접근성 방식: 태블릿의 'GN Monitor' 앱에 TLS 로 접속해 명령을 보낸다. 무선 디버깅이 필요 없다."""
import hashlib
import hmac
import json
import queue
import socket
import ssl
import threading
import time

import share
from pairing import Pairing
from common import CFG, log, save_config, set_screen
from hangul import Composer, jamo_of
from layout import pace
from keymap import ANDROID, CHARS, META, MODS, NUMPAD, VK_CAPITAL, VK_HANGUL

PORT, DISCOVERY_PORT = 47800, 47801


def discover(timeout=1.2, host=""):
    """같은 와이파이에서 GN Monitor 앱이 켜진 기기들 {IP: 모델 이름}. host 가 있으면 그 주소에도 직접 물어본다."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    targets = {"255.255.255.255"}
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            targets.add(ip.rsplit(".", 1)[0] + ".255")
    except OSError:
        pass
    if host:
        targets.add(host)
    found = {}
    try:
        for t in targets:
            try:
                s.sendto(b"TABMOUSE?", (t, DISCOVERY_PORT))
            except (OSError, TypeError, UnicodeError):      # 뒤의 둘은 주소를 잘못 적었을 때 난다
                pass
        while True:
            data, addr = s.recvfrom(128)
            if data.startswith(b"TABMOUSE!") and addr[0] not in found:
                found[addr[0]] = data[9:].decode("utf-8", "replace")
    except OSError:
        return found
    finally:
        s.close()


class Refused(Exception):
    """태블릿이 코드나 저장된 페어링을 받아 주지 않음"""


class Busy(Exception):
    """페어링은 맞지만 태블릿이 지금 다른 PC 를 쓰거나 연결을 꺼 두었음. 내용은 쓰고 있는 PC 이름"""


taking = set()          # 사용자가 직접 연결을 누른 기기 id. 다른 PC 가 쓰고 있어도 가져온다


CLOSED_TEXT = "태블릿에서 GN Monitor 앱 화면을 열어 둔 채로 코드를 다시 넣어 주세요"


def busy_text(name):
    return f"다른 PC({name})가 쓰는 중입니다. '연결'을 누르면 이 PC로 가져옵니다" if name else "태블릿에서 연결을 끊었습니다. '연결'을 누르면 다시 잇습니다"


def _open(ip, want):
    """(지문, 소켓). want 가 있으면 그 지문의 태블릿일 때만."""
    try:
        raw = socket.create_connection((ip, PORT), timeout=4)
    except OSError:
        return None
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # 인증서는 지문으로 직접 확인한다
    try:
        sock = ctx.wrap_socket(raw)
    except OSError:
        raw.close()
        return None
    fp = hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()
    if want and fp != want:
        sock.close()
        return None
    return fp, sock


class Closed(Exception):
    """태블릿 앱 화면이 닫혀 있어 새 PC 를 받지 않음"""


def _pair(sock, fp, code, extra):
    """코드로 처음 페어링. 태블릿도 같은 코드를 안다는 확인까지 받아야 믿는다."""
    mine = Pairing(code)
    answer = _hello(sock, {"pair": f"{mine.a:x}", **extra})
    if "b" not in answer:
        if answer.get("closed"):
            raise Closed
        return {}
    proof, want = mine.finish(int(answer["b"], 16), fp, extra["pcid"])
    answer = _hello(sock, {"c": proof})
    if answer.get("ok") and not hmac.compare_digest(str(answer.get("c", "")), want):
        raise ValueError("태블릿이 코드를 증명하지 못함")
    return answer


def _hello(sock, message):
    sock.settimeout(15)
    sock.sendall((json.dumps(message) + "\n").encode())
    line = b""
    while not line.endswith(b"\n"):    # 뒤에 오는 데이터를 삼키지 않게 한 글자씩
        byte = sock.recv(1)
        if not byte or len(line) > 8192:
            raise ConnectionError("태블릿이 답하지 않고 연결을 닫음")
        line += byte
    return json.loads(line)


def connect(dev, code=None, **extra):
    """dev 의 태블릿에 접속해 인사까지 마친다. (ip, 소켓, 답), 못 찾으면 None, 거절당하면 Refused.

    처음 페어링할 때는 어느 태블릿의 코드인지 모르므로, 아직 추가하지 않은 태블릿에 차례로 물어본다."""
    extra.update(pc=socket.gethostname(), pcid=CFG["pc_id"])
    if dev["id"] in taking:
        extra["take"] = True
    others = {d["fp"] for d in CFG["devices"] if d is not dev and d["fp"]}
    refused = closed = False

    def candidates():
        if dev["ip"]:
            yield dev["ip"], ""
        for ip, model in list(discover(host=dev["host"]).items())[:12]:
            if ip != dev["ip"]:
                yield ip, model

    for ip, model in candidates():
        found = _open(ip, dev["fp"])
        if not found:
            continue
        fp, sock = found
        try:
            if fp not in others:
                answer = _hello(sock, {"token": dev["token"], **extra}) if dev["token"] else _pair(sock, fp, code, extra)
                if "busy" in answer:
                    sock.close()
                    raise Busy(answer["busy"])
                if answer.get("ok"):
                    taking.discard(dev["id"])
                    dev["ip"], dev["fp"], dev["token"] = ip, fp, answer["token"]
                    dev["app"] = str(answer.get("ver") or "0")[:20]
                    if model:
                        dev["name"] = model
                    save_config()
                    return ip, sock, answer
                refused = True
        except Closed:
            closed = True
        except (OSError, ValueError) as e:
            log.info("%s 인사 실패: %s", ip, e)
        sock.close()
    if refused:       # 코드를 틀린 쪽이 먼저다. 옆에 있는 다른 태블릿은 앱이 닫혀 있을 수 있다
        dev["token"] = dev["fp"] = ""
        save_config()
        raise Refused
    if closed:
        raise Closed
    return None


def ask_off(dev):
    """연결을 끊어 둔 태블릿의 앱에 그렇다고 알린다. 알린 뒤에 앱에서 다시 연결을 눌렀으면 True"""
    def candidates():
        if dev["ip"]:
            yield dev["ip"]
        yield from (ip for ip in list(discover(host=dev["host"]))[:12] if ip != dev["ip"])

    for ip in candidates():
        found = _open(ip, dev["fp"])
        if not found:
            continue
        sock = found[1]
        try:
            if not dev["off"]:
                return False
            answer = _hello(sock, {"token": dev["token"], "off": not dev["told"], "pc": socket.gethostname(), "pcid": CFG["pc_id"]})
            if not dev["told"] and "want" in answer and dev["off"]:
                dev["told"] = True
                save_config()
            return bool(answer.get("want"))
        finally:
            sock.close()
    return False


def cursor_style(preview=False):
    return {"t": "cursor", "shape": CFG["cursor_shape"], "color": CFG["cursor_color"],
            "size": CFG["cursor_size"], "alpha": CFG["cursor_alpha"], "preview": preview}


def standby_state(dev):
    """한동안 안 쓰면 시계를 띄울지. 보조 모니터로 쓰는 기기에는 띄우지 않는다. 모르는 옛 앱은 무시한다."""
    return {"t": "standby", "on": CFG["standby"] and dev["mode"] != "monitor", "sec": 300}


class AccessTarget:
    def __init__(self, dev, on_state, on_edge, code=None):
        self.dev = dev
        self.on_state, self.on_edge = on_state, on_edge
        self.q = queue.Queue()
        self.ready = threading.Event()
        self.stopping = threading.Event()
        self.code = code
        self.status = "태블릿 앱 찾는 중"
        self.busy = False           # 태블릿이 지금 이 PC 를 받아 주지 않음
        self.composer = Composer()
        self.korean = False
        self.caps = False
        self.mods = 0
        self.asked = 0              # 캡처를 달라고 한 때
        self.on_hop = lambda edge, fraction: None       # PC 쪽이 아닌 변을 밀었다
        threading.Thread(target=self._run, daemon=True).start()

    # ---- 컨트롤러가 부르는 함수
    def stop(self):
        self.stopping.set()
        self.ready.clear()

    def style(self):
        """커서 설정이 바뀌면 바로 보낸다 (태블릿에 잠깐 보여 준다)."""
        self._send(cursor_style(preview=True))

    def standby(self, show=False):
        """시계 화면 설정이 바뀌었다. show 면 지금 바로 띄워 보여 준다."""
        self._send({"t": "standby", "show": True} if show else standby_state(self.dev))

    def send_clip(self, text):
        self._send({"t": "clip", "s": text})

    def capture(self):
        """지금 태블릿 화면을 달라고 한다."""
        self.asked = time.monotonic()
        self._send({"t": "shot"})

    def enter(self, side, fraction, at=None, exits=()):
        """at 은 들어갈 변(없으면 PC 쪽), exits 는 다른 태블릿으로 넘어갈 수 있는 변들"""
        self.mods = 0
        self.composer.flush()
        msg = {"t": "enter", "side": side, "f": fraction, "push": CFG["push_out"] * pace(self.dev)}
        if at:
            msg["at"] = at
        if exits:
            msg["exits"] = list(exits)
        self._send(msg)

    def leave(self):
        self.mods = 0
        self.composer.flush()
        self._send({"t": "leave"})

    def move(self, dx, dy, buttons):
        self._send({"t": "m", "x": dx, "y": dy})

    def button(self, bit, down, buttons):
        if down:
            self.composer.flush()
        self._send({"t": "b", "b": bit, "d": down})

    def wheel(self, v, h, buttons):
        self._send({"t": "w", "v": v, "h": h})

    def key(self, vk, scan, ext, down):
        if vk in MODS:
            self.mods = (self.mods | MODS[vk]) if down else (self.mods & ~MODS[vk])
            return
        if not down:
            return
        if vk == VK_HANGUL:
            self.korean = not self.korean
            self.composer.flush()
            return
        if vk == VK_CAPITAL:
            self.caps = not self.caps
            return
        shift = bool(self.mods & 0x22)
        command = bool(self.mods & (0x01 | 0x04 | 0x08 | 0x10 | 0x80))  # Ctrl / Alt / Win
        char = None
        if not command:
            if not ext and scan in CHARS:
                char = CHARS[scan][1 if shift else 0]
            elif not ext and scan in NUMPAD and 0x60 <= vk <= 0x6F:
                char = NUMPAD[scan]
            elif ext and vk == 0x6F:
                char = "/"
        if char is not None:
            if self.korean and jamo_of(char):
                delete, text = self.composer.press(char)
                self._send({"t": "text", "del": delete, "s": text})
                return
            self.composer.flush()
            if self.caps and char.isalpha():
                char = char.swapcase()
            self._send({"t": "text", "s": char})
            return
        if vk == 0x08 and not command:
            result = self.composer.backspace()
            if result:
                self._send({"t": "text", "del": result[0], "s": result[1]})
                return
        code = ANDROID.get(vk)
        if code is None:
            return
        self.composer.flush()
        meta = 0
        for bit, value in META.items():
            if self.mods & bit:
                meta |= value
        self._send({"t": "key", "code": code, "meta": meta})

    # ---- 내부
    def _send(self, msg):
        if self.ready.is_set():
            self.q.put(msg)

    def _run(self):
        while not self.stopping.is_set():
            try:
                self._session()
            except Exception as e:
                log.info("접근성 연결 끊김: %s", e)
                self.status = "연결 끊김, 다시 연결 중"
            if self.ready.is_set():
                self.ready.clear()
                self.on_state(False)
            self.stopping.wait(3)

    def _session(self):
        if not self.dev["token"] and not self.code:
            if self.status != CLOSED_TEXT:
                self.status = "태블릿 GN Monitor 앱의 6자리 코드를 입력하세요"
            return
        try:
            found = connect(self.dev, self.code)
        except Refused:
            self.code = None
            self.status = "코드가 맞지 않습니다. 다시 입력하세요"
            return
        except Closed:
            self.code, self.status = None, CLOSED_TEXT
            return
        except Busy as e:
            self.busy, self.status = True, busy_text(str(e))
            return
        if not found:
            if self.busy:           # 끊어 둔 채로 꺼진 태블릿이다
                return
            self.status = "태블릿 앱을 찾지 못함 (GN Monitor 접근성이 켜져 있나요?)"
            return
        self.busy = False
        self.code = None
        ip, sock, answer = found
        try:
            if "sw" in answer:
                set_screen(self.dev, int(answer["sw"]), int(answer["sh"]))
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            while not self.q.empty():
                self.q.get_nowait()

            self.q.put(cursor_style())
            self.q.put(standby_state(self.dev))

            # TLS 소켓을 두 스레드가 동시에 쓰지 않도록 한 스레드에서 번갈아 처리한다
            if self.stopping.is_set():
                return
            self.ready.set()
            self.status = "연결됨 (접근성)"
            self.on_state(True)
            log.info("접근성 연결됨: %s %s", self.dev["name"], ip)
            share.links.add(self)
            self._pump(sock)
        finally:
            share.links.discard(self)
            sock.close()

    def _pump(self, sock):
        import select

        buf = bytearray()
        last_ping = last_pong = time.monotonic()
        while not self.stopping.is_set():
            try:
                msg = self.q.get(timeout=0.02)
            except queue.Empty:
                msg = None
            if msg:
                batch = [msg]
                while True:
                    try:
                        nxt = self.q.get_nowait()
                    except queue.Empty:
                        break
                    if nxt["t"] == "m" and batch[-1]["t"] == "m":
                        batch[-1] = {"t": "m", "x": batch[-1]["x"] + nxt["x"], "y": batch[-1]["y"] + nxt["y"]}
                    else:
                        batch.append(nxt)
                sock.sendall("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in batch).encode("utf-8", "replace"))
            now = time.monotonic()
            if now - last_ping > 4:
                sock.sendall(b'{"t":"ping"}\n')
                last_ping = now
            # 캡처처럼 큰 것을 받는 중에도 마우스가 멈추지 않게 조금씩 받는다
            closed = False
            for _ in range(16):
                if not (sock.pending() or select.select([sock], [], [], 0)[0]):
                    break
                data = sock.recv(65536)
                if not data:
                    closed = True       # 끊기 직전에 보낸 말이 있으면 그것부터 읽는다
                    break
                buf += data
                last_pong = now
            if len(buf) > 80_000_000:
                raise ConnectionError("너무 큰 메시지")
            while (end := buf.find(b"\n")) >= 0:
                reply = json.loads(bytes(buf[:end]))
                del buf[:end + 1]
                if reply.get("t") in ("clip", "image", "noshot"):
                    share.receive(self, reply)
                if reply.get("t") == "screen":
                    set_screen(self.dev, int(reply["w"]), int(reply["h"]))
                if reply.get("t") == "off":     # 태블릿 앱에서 끊거나 다른 PC 를 골랐다
                    log.info("태블릿 앱에서 연결을 끊음")
                    self.busy, self.status = True, busy_text(str(reply.get("to") or ""))
                    return
                if reply.get("t") == "edge":
                    if reply.get("to"):
                        self.on_hop(str(reply["to"]), float(reply.get("f", 0.5)))
                    else:
                        self.on_edge(float(reply.get("f", 0.5)))
            if closed:
                raise ConnectionError("태블릿이 연결을 닫음")
            if now - last_pong > 12:
                raise ConnectionError("응답 없음")
