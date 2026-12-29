"""GN Monitor - PC의 마우스/키보드를 안드로이드 기기에서도 쓰고, 보조 모니터로도 쓰기.

방식: 무선 디버깅 / 접근성 / 보조 모니터 중 선택.
단축키
  Ctrl+Alt+F12  : PC <-> 태블릿 강제 전환 (막혔을 때 탈출)
  Ctrl+Alt+End  : 프로그램 종료
"""
import ctypes
import queue
import sys
import threading
import time
from ctypes import wintypes

import display
import effect
import share
import ui
from common import CFG, VERSION, log, save_config, title
from keymap import VK_END, VK_F12
from layout import HOME, across, beside, doors, host_of, pace, place_on, size_of
from target_access import AccessTarget, ask_off, taking
from target_debug import DebugTarget
from target_monitor import MonitorTarget
from updater import version_tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR


class MSLL(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class KBLL(ctypes.Structure):
    _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


def monitor_rects():
    rects = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(_m, _dc, r, _l):
        c = r.contents
        rects.append((c.left, c.top, c.right, c.bottom))
        return True

    user32.EnumDisplayMonitors(None, None, proc(cb), 0)
    return rects


class Controller:
    def __init__(self, ui_q):
        self.ui_q = ui_q
        self.targets = {}          # 태블릿 id -> 연결
        self.active = None         # 지금 조작 중인 태블릿 id
        self.last = None           # 마지막으로 조작한 태블릿 id
        self.pushing = None        # 지금 밀고 있는 가장자리의 태블릿 id
        self.remote = False
        self.park = (960, 540)
        self.ret = (0, 0)
        self.push = 0
        self.push_time = 0.0
        self.buttons = 0
        self.wheel = self.pan = 0
        self.residual = [0.0, 0.0]
        self.pc_down = set()       # 누름이 PC에 전달된 키 (뗄 때도 PC에 전달해야 안 눌린 채로 안 남음)
        self.remote_down = set()
        self.lock = threading.RLock()
        self.starting = threading.RLock()
        self.parted = threading.Event()     # 방금 연결을 끊었다

    # ---- 태블릿 연결
    def device(self, ident):
        return next((d for d in CFG["devices"] if d["id"] == ident), None)

    def start(self, ident, code=None):
        """태블릿 하나를 (다시) 연결한다. 다른 태블릿은 건드리지 않는다."""
        with self.starting:         # 버튼을 연달아 눌러도 연결이 둘 생기지 않게
            self._start(ident, code)

    def _start(self, ident, code):
        self.stop(ident)
        dev = self.device(ident)
        if not dev or dev["off"]:
            return
        dev["told"] = False
        cls = {"access": AccessTarget, "monitor": MonitorTarget}.get(dev["mode"], DebugTarget)
        mine = []       # 이미 바꿔치운 연결이 뒤늦게 보내는 소식은 무시한다

        def current():
            return bool(mine) and self.targets.get(ident) is mine[0]

        target = cls(dev, lambda ok: current() and self.on_state(ident, ok),
                     lambda fraction: current() and self.back(ident, fraction), code)
        if cls is AccessTarget:
            target.on_hop = lambda edge, fraction: current() and self.hop(ident, edge, fraction)
        mine.append(target)
        self.targets[ident] = target

    def take(self, ident):
        """사용자가 직접 연결을 눌렀다. 다른 PC 가 쓰고 있어도 이 PC 로 가져온다."""
        with self.starting:
            taking.add(ident)
            self._start(ident, None)

    def disconnect(self, ident):
        """사용자가 연결을 끊었다."""
        with self.starting:
            taking.discard(ident)
            self.stop(ident)
        self.parted.set()

    def watch_off(self):
        """끊어 둔 태블릿의 앱에도 끊겼다고 알리고, 앱에서 연결을 누르면 다시 잇는다."""
        asking = set()

        def ask(dev):
            try:
                if ask_off(dev):
                    with self.starting:
                        if dev["off"] and self.device(dev["id"]) is dev:
                            log.info("%s: 태블릿 앱에서 연결을 누름", title(dev))
                            dev["off"] = False
                            save_config()
                            self._start(dev["id"], None)
            except (OSError, ValueError) as e:
                log.info("%s 에 끊김을 알리지 못함: %s", title(dev), e)
            finally:
                asking.discard(dev["id"])

        while True:
            self.parted.wait(3)
            self.parted.clear()
            for dev in list(CFG["devices"]):
                # 1.1.15 보다 오래된 앱은 이 물음을 연결로 알아듣는다
                if dev["off"] and dev["token"] and dev["id"] not in asking and version_tuple(dev["app"]) >= (1, 1, 15):
                    asking.add(dev["id"])
                    threading.Thread(target=ask, args=(dev,), daemon=True).start()

    def stop(self, ident):
        self.leave(ident)
        target = self.targets.pop(ident, None)
        if target:
            target.stop()

    def stop_all(self):
        for ident in list(self.targets):
            self.stop(ident)

    def pair(self, ident, code):
        dev = self.device(ident)
        with self.starting:
            self.stop(ident)
            dev["token"] = dev["fp"] = dev["ip"] = ""
            dev["off"] = False
            self._start(ident, code.strip())

    # ---- 전환
    def on_state(self, ident, ok):
        if not ok:
            self.leave(ident)
        name = title(self.device(ident))
        self.ui_q.put(("toast", f"{name} 연결됨" if ok else f"{name} 연결 끊김"))

    def ready(self, ident):
        target = self.targets.get(ident)
        return target is not None and target.ready.is_set() and not target.busy

    @property
    def target(self):
        """지금 조작 중인 태블릿의 연결"""
        return self.targets.get(self.active)

    def enter(self, ident, edge_point, fraction=0.5, into=None):
        with self.lock:
            if self.remote or not self.ready(ident):
                return
            dev = self.device(ident)
            self.ret = edge_point
            # PC 커서는 넘어간 자리(화면 끝)에 그대로 세워 둔다. 훅은 화면 밖으로 민 거리도 알려 준다
            at = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(at))
            self.park = (at.x, at.y)
            self.active = self.last = ident
            self.remote = True
            self.buttons = 0
            self._enter_target(dev, fraction, into)
            effect.play(*edge_point, True)
            self.ui_q.put(("remote", title(dev)))
            log.info("-> %s", title(dev))

    def neighbors(self, dev):
        """dev 에서 바로 넘어갈 수 있는 태블릿들. 앱이 1.1.8 보다 오래됐으면 PC 를 거친다."""
        def able(d):
            return version_tuple(d["app"]) >= (1, 1, 8)
        return [n for n in beside(dev, list(CFG["devices"])) if able(dev) and able(n[1]) and self.ready(n[1]["id"])]

    def doors(self, dev, rects):
        """dev 가 붙여 둔 변 말고도 PC 와 드나들 수 있는 곳들. 1.1.8 보다 오래된 앱은 한 변으로만 드나든다."""
        return doors(dev, rects) if dev["mode"] == "access" and version_tuple(dev["app"]) >= (1, 1, 8) else []

    def _enter_target(self, dev, fraction, at=None):
        if isinstance(self.target, AccessTarget):
            exits = {n[0] for n in self.neighbors(dev)} | {HOME[d[1]] for d in self.doors(dev, monitor_rects())}
            self.target.enter(dev["side"], fraction, at, sorted(exits - {HOME[dev["side"]]}))
        else:
            self.target.enter(dev["side"], fraction)

    def back(self, ident, fraction):
        """태블릿에서 들어온 쪽 변을 밀었다. 다른 태블릿 옆에 붙어 있으면 그 태블릿으로, 아니면 PC 로 돌아온다."""
        with self.lock:
            dev = self.device(ident)
            if not host_of(dev):
                return self.leave(ident, fraction)
            if not self.buttons:
                self.hop(ident, HOME[dev["side"]], fraction)
                self.leave(ident)       # 그 태블릿의 연결이 끊겨 못 넘어갔으면 PC 로. 넘어갔으면 아무 일도 없다

    def hop(self, ident, edge, fraction):
        """태블릿에서 PC 쪽이 아닌 변을 밀었다. 거기 맞닿은 옆 태블릿이나 모니터로 넘어간다."""
        with self.lock:
            if not self.remote or ident != self.active or self.buttons:
                return
            dev = self.device(ident)
            tablets = self.neighbors(dev)
            axis = 0 if edge in ("bottom", "top") else 1
            along = dev["monitor_pos"][axis] + fraction * size_of(dev)[axis]
            gates = [d for d in self.doors(dev, monitor_rects()) if HOME[d[1]] == edge]
            if gates:
                gate = min(gates, key=lambda d: max(d[2] - along, along - d[3], 0))
                away = max(gate[2] - along, along - gate[3], 0)
                if all(max(n[3] - along, along - n[4], 0) >= away for n in tablets if n[0] == edge):
                    self.leave(ident, point=self.inner(gate, along))
                    return
            to = across(dev, edge, fraction, tablets)
            if not to:
                return
            other, into, place = to
            self.target.leave()
            self.active = self.last = other["id"]
            self.ret = self.exit_point(other, 0.5)
            self.residual = [0.0, 0.0]
            self._enter_target(other, place, into)
            self.ui_q.put(("remote", title(other)))
            log.info("-> %s (%s 에서)", title(other), title(dev))

    @staticmethod
    def inner(gate, along):
        """맞닿은 곳 gate 에서 along 자리의 바로 안쪽 PC 좌표"""
        (left, top, right, bottom), side, first, last = gate
        along = round(max(first, min(last, along)))
        return {"bottom": (along, bottom - 8), "top": (along, top + 8),
                "right": (right - 8, along), "left": (left + 8, along)}[side]

    def twins(self, dev, rects):
        """붙여 둔 변과 같은 쪽에서 모니터 여러 개에 걸쳐 있으면 그 모두, 아니면 빈 목록"""
        edge = dev["edge"]
        more = [d for d in self.doors(dev, rects) if d[1] == dev["side"]]
        return [(tuple(edge["monitor"]), edge["side"], *edge["range"]), *more] if more and edge["side"] == dev["side"] else []

    def exit_point(self, dev, fraction):
        """태블릿 가장자리의 fraction(0~1) 자리로 나왔을 때 PC 커서가 나타날 자리. 들어갈 때의 반대 계산이다."""
        if host_of(dev):            # PC 와 맞닿은 곳이 없다. 거쳐 온 태블릿의 자리를 그대로 쓴다
            return self.ret
        side, edge = dev["side"], dev["edge"]
        rects = monitor_rects()
        gates = [g for g in self.twins(dev, rects) if g[0] in rects]
        if gates:
            axis = 0 if side in ("bottom", "top") else 1
            along = dev["monitor_pos"][axis] + fraction * size_of(dev)[axis]
            return self.inner(min(gates, key=lambda g: max(g[2] - along, along - g[3], 0)), along)
        if edge and edge["side"] == side and tuple(edge["monitor"]) in rects:
            left, top, right, bottom = edge["monitor"]
            first, last = edge["range"]
        else:
            x, y = self.ret
            left, top, right, bottom = next((r for r in rects if r[0] <= x < r[2] and r[1] <= y < r[3]), rects[0])
            first, last = (left, right - 1) if side in ("bottom", "top") else (top, bottom - 1)
        along = first + round(max(0, min(1, fraction)) * (last - first))
        return {"bottom": (along, bottom - 8), "top": (along, top + 8),
                "right": (right - 8, along), "left": (left + 8, along)}[side]

    def leave(self, ident=None, fraction=None, point=None):
        """PC 로 돌아온다. ident 를 주면 그 태블릿을 조작 중일 때만. fraction 은 태블릿에서 나온 자리, point 는 나타날 PC 좌표."""
        with self.lock:
            if not self.remote or (ident and ident != self.active):
                return
            self.remote = False
            if fraction is not None:
                self.ret = self.exit_point(self.device(self.active), fraction)
            self.ret = point or self.ret
            if self.target:
                self.target.leave()
            self.active = None
            self.buttons, self.push = 0, 0
            user32.SetCursorPos(*self.ret)
            effect.play(*self.ret, False)
            self.ui_q.put(("remote", None))
            log.info("-> PC")

    def edge_at(self, dev, x, y, monitor):
        """(x, y) 가 dev 와 맞닿은 가장자리면 (바깥으로 민 양, 돌아올 자리, 들어갈 자리 0~1, 들어갈 변), 아니면 None"""
        hit = self.main_edge(dev, x, y, monitor)
        if hit:
            over, inward, fraction = hit
            if self.twins(dev, monitor_rects()):    # 여러 모니터에 걸쳐 있으면 그림에 놓인 자리 그대로 들어간다
                fraction = place_on(dev, dev["side"], inward[0 if dev["side"] in ("bottom", "top") else 1])
            return over, inward, fraction, None
        for _, side, first, last in self.doors(dev, [monitor]):
            over, inward = self.pushed(side, x, y, monitor)
            along = inward and inward[0 if side in ("bottom", "top") else 1]
            if inward and first <= along <= last:
                return max(0, over), inward, place_on(dev, side, along), HOME[side]
        return None

    @staticmethod
    def pushed(side, x, y, monitor):
        """monitor 의 side 쪽 끝이면 (바깥으로 민 양, 안쪽 자리), 아니면 (0, None)"""
        left, top, right, bottom = monitor
        cx, cy = max(left, min(right - 1, x)), max(top, min(bottom - 1, y))
        over, beyond, inward = {
            "bottom": (y - (bottom - 1), (cx, bottom), (cx, bottom - 8)),
            "top": (top - y, (cx, top - 1), (cx, top + 8)),
            "right": (x - (right - 1), (right, cy), (right - 8, cy)),
            "left": (left - x, (left - 1, cy), (left + 8, cy)),
        }[side]
        if over < -3 or user32.MonitorFromPoint(wintypes.POINT(*beyond), 0):
            return 0, None
        return over, inward

    def main_edge(self, dev, x, y, monitor):
        """(x, y) 가 dev 를 붙여 둔 가장자리면 (바깥으로 민 양, 돌아올 자리, 가장자리에서의 위치 0~1), 아니면 None"""
        left, top, right, bottom = monitor
        side = dev["side"]
        over, inward = self.pushed(side, x, y, monitor)
        if not inward:
            return None
        along = inward[0 if side in ("bottom", "top") else 1]
        edge = dev["edge"]
        if edge and edge["side"] == side:
            # 기기 배치에서 정한 모니터의 맞닿은 구간에서만 넘어간다
            if list(monitor) == list(edge["monitor"]):
                first, last = edge["range"]
                return (max(0, over), inward, (along - first) / max(1, last - first)) if first <= along <= last else None
            if any(list(m) == list(edge["monitor"]) for m in monitor_rects()):
                return None             # 다른 모니터에 붙여 둔 상태
        first, length = (left, right - left) if side in ("bottom", "top") else (top, bottom - top)
        return max(0, over), inward, (along - first) / max(1, length - 1)

    def push_edge(self, x, y, now):
        """PC 에서의 이동 (x, y 는 화면 밖일 수 있다). 윈도우에 넘기지 말아야 하면 True"""
        # 배치에서 자리를 정해 준 태블릿을 먼저 본다
        ready = sorted((d for d in list(CFG["devices"]) if self.ready(d["id"]) and not host_of(d)), key=lambda d: not d["edge"])
        hit = None
        if ready:
            mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
            at = wintypes.POINT(x, y)
            if not user32.MonitorFromPoint(at, 0):      # 화면 밖으로 밀었다. 가까운 모니터가 아니라 지금 커서가 있는 모니터에서 민 것이다
                user32.GetCursorPos(ctypes.byref(at))
            user32.GetMonitorInfoW(user32.MonitorFromPoint(at, 2), ctypes.byref(mi))
            r = mi.rcMonitor
            for dev in ready:
                hit = self.edge_at(dev, x, y, (r.left, r.top, r.right, r.bottom))
                if hit:
                    break
        if not hit:
            self.push = 0
            return False
        over, inward, fraction, into = hit
        if dev["id"] != self.pushing or now - self.push_time > 1:
            self.push = 0
        self.pushing = dev["id"]
        if over:    # 옆으로만 움직인 것은 세지 않되, 밀던 것을 지우지도 않는다
            # 한 번에 세는 양을 제한해서, 작업표시줄로 휙 내릴 때 바로 넘어가지 않게 한다
            self.push += min(over, 20)
            self.push_time = now
        if self.push < CFG["push_in"]:
            if over:
                # 아래가 빈 자리면 윈도우가 커서를 옆 모니터로 옮겨 버리므로, 넘기지 않고 가장자리에 직접 세운다
                user32.SetCursorPos(max(r.left, min(r.right - 1, x)), max(r.top, min(r.bottom - 1, y)))
            return over > 0
        self.push = 0
        self.enter(dev["id"], inward, fraction, into)
        return self.remote

    # ---- 마우스
    def mouse(self, msg, info):
        x, y = info.pt.x, info.pt.y
        if not self.remote:
            if msg == 0x200:
                if any(user32.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4)):
                    self.push = 0
                    return False
                return self.push_edge(x, y, time.monotonic())
            return False

        target = self.target
        if not target:
            return False
        if msg == 0x200:  # 이동
            # 이동량은 "지금 커서 위치" 기준. 다른 프로그램이 커서를 옮겨도 값이 튀지 않게 한다.
            cur = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(cur))
            self.move(x - cur.x, y - cur.y)
            if self.remote and (cur.x, cur.y) != self.park:
                user32.SetCursorPos(*self.park)
        elif msg in (0x201, 0x202, 0x204, 0x205, 0x207, 0x208, 0x20B, 0x20C):
            high = (info.mouseData >> 16) & 0xFFFF
            bit = {0x201: 1, 0x202: 1, 0x204: 2, 0x205: 2, 0x207: 4, 0x208: 4}.get(msg, 8 if high == 1 else 16)
            down = msg in (0x201, 0x204, 0x207, 0x20B)
            self.buttons = self.buttons | bit if down else self.buttons & ~bit
            target.button(bit, down, self.buttons)
        elif msg in (0x20A, 0x20E):  # 휠 / 가로 휠
            delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
            if msg == 0x20A:
                self.wheel += delta
                step = int(self.wheel / 120)
                self.wheel -= step * 120
                if step:
                    target.wheel(step, 0, self.buttons)
            else:
                self.pan += delta
                step = int(self.pan / 120)
                self.pan -= step * 120
                if step:
                    target.wheel(0, step, self.buttons)
        return True

    def move(self, dx, dy):
        dev = self.device(self.active)
        sp = pace(dev) if dev else 1
        fx, fy = dx * sp + self.residual[0], dy * sp + self.residual[1]
        ix, iy = int(fx), int(fy)
        self.residual = [fx - ix, fy - iy]
        if (ix or iy) and self.target:
            self.target.move(ix, iy, self.buttons)

    # ---- 키보드
    def key(self, msg, info):
        vk, scan, ext = info.vk, info.scan, bool(info.flags & 1)
        down = msg in (0x100, 0x104)
        ident = (vk, scan, ext)
        if down and vk in (VK_F12, VK_END):
            ctrl = any(user32.GetAsyncKeyState(k) & 0x8000 for k in (0x11,)) or any(i[0] in (0xA2, 0xA3) for i in self.remote_down)
            alt = user32.GetAsyncKeyState(0x12) & 0x8000 or info.flags & 0x20 or any(i[0] in (0xA4, 0xA5) for i in self.remote_down)
            if ctrl and alt:
                if ident in self.remote_down:   # 누르고 있으면 반복해서 들어온다
                    return True
                if vk == VK_END:
                    self.leave()
                    self.ui_q.put(("quit", None))
                elif self.remote:
                    self.leave()
                else:
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    ident = next((i for i in [self.last, *self.targets] if self.ready(i)), None)
                    if ident:
                        self.enter(ident, (pt.x, pt.y))
                self.remote_down.add((vk, scan, ext))   # 뗄 때 삼킨다
                return True

        if not down:
            # 넘어가는 순간 누르고 있던 키도 누른 쪽에서 떼어야 눌린 채로 남지 않는다
            was_pc, was_remote = ident in self.pc_down, ident in self.remote_down
            self.pc_down.discard(ident)
            self.remote_down.discard(ident)
            target = self.target
            if was_remote and self.remote and target:
                target.key(vk, scan, ext, False)
            return was_remote and not was_pc

        if not self.remote or not self.target:
            self.pc_down.add(ident)
            return False
        if ident in self.pc_down:       # PC 에서 누른 채 넘어왔다. 뗄 때까지는 PC 의 키다
            return False
        if vk == 0x2C:      # PrtSc: 조작 중인 태블릿을 캡처해 가져온다
            if ident not in self.remote_down:   # 누르고 있어도 한 번만
                log.info("PrtSc: %s 캡처", title(self.device(self.active)))
                self.target.capture()
            self.remote_down.add(ident)
            return True
        repeat = ident in self.remote_down
        self.remote_down.add(ident)
        # 무선 디버깅은 안드로이드가 반복 입력을 만들고, 접근성은 PC의 반복 입력을 그대로 보낸다
        if not repeat or isinstance(self.target, AccessTarget):
            self.target.key(vk, scan, ext, True)
        return True

    # ---- 훅 스레드
    def hook_thread(self):
        def mouse_proc(n, w, l):
            try:
                if n == 0 and self.mouse(w, ctypes.cast(l, ctypes.POINTER(MSLL)).contents):
                    return 1
            except Exception:
                log.exception("mouse hook")
                self.leave()
            return user32.CallNextHookEx(None, n, w, l)

        def key_proc(n, w, l):
            try:
                if n == 0 and self.key(w, ctypes.cast(l, ctypes.POINTER(KBLL)).contents):
                    return 1
            except Exception:
                log.exception("key hook")
                self.leave()
            return user32.CallNextHookEx(None, n, w, l)

        self._mp, self._kp = HOOKPROC(mouse_proc), HOOKPROC(key_proc)
        mod = kernel32.GetModuleHandleW(None)
        mh = user32.SetWindowsHookExW(14, self._mp, mod, 0)
        kh = user32.SetWindowsHookExW(13, self._kp, mod, 0)
        if not mh or not kh:
            log.info("훅 설치 실패 %s", ctypes.get_last_error())
            self.ui_q.put(("quit", None))
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass


# ---------------------------------------------------------------- 시작
def main():
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    kernel32.CreateMutexW(None, False, "gnmonitor-single-instance")
    running = ctypes.get_last_error() == 183
    kernel32.CreateEventW.restype = wintypes.HANDLE
    show = wintypes.HANDLE(kernel32.CreateEventW(None, False, False, "gnmonitor-show"))
    if running:     # 이미 켜져 있으면 그 창을 앞으로 꺼낸다
        if "--minimized" not in sys.argv:
            user32.AllowSetForegroundWindow(-1)
            kernel32.SetEvent(show)
        return
    log.info("시작 v%s %s", VERSION, [(title(d), d["mode"], d["side"]) for d in CFG["devices"]])
    try:
        display.detach()  # 지난번에 켜진 채 남은 가상 모니터가 있으면 마우스가 안 보이는 곳으로 간다
    except Exception as e:
        log.info("가상 모니터 정리 실패: %s", e)
    ui_q = queue.Queue()
    share.notify = lambda text: ui_q.put(("toast", text))
    threading.Thread(target=share.watch, daemon=True).start()

    def wait_show():
        while kernel32.WaitForSingleObject(show, -1) == 0:
            ui_q.put(("show", None))

    threading.Thread(target=wait_show, daemon=True).start()
    ui.run(Controller(ui_q), ui_q)
    log.info("종료")


if __name__ == "__main__":
    main()
