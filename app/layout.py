"""기기 배치: 모니터 그림에서 태블릿을 끌어다 원하는 모니터의 원하는 변에 붙인다.

결과는 태블릿마다 dev["side"] 와 dev["edge"] = {"monitor": [l,t,r,b], "side": 방향, "range": [시작, 끝]} 로 저장한다.
range 는 그 변에서 태블릿이 맞닿은 구간이며, 그 구간에서 밀어야 넘어간다.
모니터에 닿지 않고 다른 태블릿 옆에만 붙이면 dev["on"] 이 그 태블릿이고, 그 태블릿을 거쳐서만 드나든다 (접근성 방식끼리).
왼쪽 위 좌표는 dev["monitor_pos"] 이고, 보조 모니터를 켜면 윈도우에도 그 자리에 그 크기로 붙는다.
"""
import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

import display
from common import CFG, title

SIDE_NAMES = {"bottom": "아래", "top": "위", "left": "왼쪽", "right": "오른쪽"}
TABLET_W, TABLET_H = 1280, 800      # 아직 해상도를 모르는 태블릿의 크기
MAGNET = 120                        # 이만큼 가까우면 모니터 모서리나 가운데에 딱 맞춘다


def named_monitors():
    """실제 모니터 {이름: (l, t, r, b)} (가상 모니터 제외)."""
    out = {}
    for name, text, attached in display.devices():
        if attached and text != display.DRIVER_NAME:
            now = display.current(name)
            if now:
                x, y, w, h = now
                out[name] = (x, y, x + w, y + h)
    return out


def size_of(dev):
    """고른 해상도로 본 태블릿의 크기. 보조 모니터는 윈도우 설정과 똑같이 맞고, 마우스만 넘기는 기기는 지금 화면(돌림, 접힘)을 따른다."""
    size, tablet, upright = dev["monitor_size"], dev["tablet_size"], dev["portrait"]
    if dev["mode"] != "monitor" and dev["screen"]:
        w, h = dev["screen"]
        tablet, upright = (max(w, h), min(w, h)), h > w
    if size not in display.AUTO:
        w, h = map(int, size.split("x"))
    elif tablet:
        w, h = display.scaled(tablet, size)
    else:
        w, h = TABLET_W, TABLET_H
    if dev["mode"] == "monitor" and dev["shrunk"] and list(dev["shrunk"][:2]) == [w, h]:
        w, h = dev["shrunk"][2:]
    return (h, w) if upright else (w, h)


def pace(dev):
    """PC 에서 마우스 1칸이 태블릿 화면 몇 화소인지. 고른 해상도의 모니터처럼 움직이고, 거기에 마우스 속도를 곱한다."""
    if dev["mode"] == "monitor" or not dev["screen"]:
        return dev["speed"] / 100
    return dev["speed"] / 100 * max(dev["screen"]) / max(size_of(dev))


def inside(mons, x, y):
    return any(l <= x < r and t <= y < b for l, t, r, b in mons)


def host_of(dev):
    """dev 를 붙여 둔 태블릿. 모니터에 붙어 있거나 그 태블릿을 쓸 수 없게 됐으면 None"""
    if not dev["on"] or dev["mode"] != "access":
        return None
    return next((d for d in CFG["devices"] if d["id"] == dev["on"] and d is not dev and d["mode"] == "access"), None)


def family(dev):
    """dev 에 붙어 있는 태블릿들과, 또 거기에 붙어 있는 태블릿들의 id"""
    found, look = set(), [dev["id"]]
    while look:
        ident = look.pop()
        more = [d["id"] for d in CFG["devices"] if d["on"] == ident and d["id"] not in found and d is not dev]
        found.update(more)
        look += more
    return found


def snap(mons, x, y, w, h, others=(), magnet=MAGNET, hosts=()):
    """(x, y) 에 놓은 w x h 태블릿을 가장 가까운 빈 변에 붙인다. (모니터, 방향, x, y, 구간) 또는 None

    others 는 다른 태블릿들의 (l, t, r, b). 겹치지 않게 옆으로 비켜 놓는다.
    hosts 는 옆에 붙여도 되는 태블릿들 [((l, t, r, b), 붙일 수 없는 쪽)]. 모니터 자리에 그 태블릿의 사각형이 나온다."""
    best = None
    blocks = [*mons, *others]
    for m, closed in [*((m, None) for m in mons), *hosts]:
        l, t, r, b = m
        for side in ("bottom", "top", "left", "right"):
            if side == closed:
                continue
            flat = side in ("bottom", "top")
            size, first, last = (w, l, r) if flat else (h, t, b)
            keep = int(min(size, last - first) * 0.3)           # 최소한 이만큼은 맞닿게
            low, high = first - size + keep, last - keep
            fixed = {"bottom": b, "top": t - h, "left": l - w, "right": r}[side]
            free = max(low, min(high, x if flat else y))
            spots = [first, last - size, (first + last - size) // 2]            # 모서리 맞춤, 가운데
            for n in blocks:                                    # 옆 모니터나 태블릿에 딱 붙거나 나란한 자리
                near, far = (n[0], n[2]) if flat else (n[1], n[3])
                spots += [near - size, far, near, far - size]
            for s in [free] + [s for s in spots if low <= s <= high]:
                nx, ny = (s, fixed) if flat else (fixed, s)
                if any(nx < br and nx + w > bl and ny < bb and ny + h > bt for bl, bt, br, bb in blocks):
                    continue
                a, z = max(first, s), min(last, s + size)
                middle = (a + z) // 2
                beyond = {"bottom": (middle, b + 2), "top": (middle, t - 2), "left": (l - 2, middle), "right": (r + 2, middle)}[side]
                if inside(mons, *beyond):
                    continue                                    # 그 쪽에는 다른 모니터가 있다
                distance = math.hypot(nx - x, ny - y) + (0 if s in spots else magnet)
                if best is None or distance < best[0]:
                    best = (distance, m, side, nx, ny, (a, z - 1))
    return best[1:] if best else None


def contact(mons, x, y, w, h):
    """그 자리에서 가장 길게 맞닿은 모니터 변. (모니터, 방향, 구간) 또는 None"""
    best = None
    for m in mons:
        l, t, r, b = m
        for side, touching in (("bottom", y == b), ("top", y + h == t), ("right", x == r), ("left", x + w == l)):
            flat = side in ("bottom", "top")
            a, z = (max(l, x), min(r, x + w)) if flat else (max(t, y), min(b, y + h))
            if touching and z > a and (best is None or z - a > best[0]):
                best = (z - a, m, side, (a, z - 1))
    return best[1:] if best else None


HOME = {"bottom": "top", "top": "bottom", "left": "right", "right": "left"}     # PC 의 어느 쪽에 있는지 -> PC 와 맞닿은 태블릿의 변


def doors(dev, mons):
    """붙여 둔 변(dev["edge"]) 말고도 맞닿은 모니터 변들 [(모니터, 방향, 구간 시작, 끝)]. 모서리에 놓으면 두 모니터에 닿는다."""
    edge, out = dev["edge"], []
    if dev["mode"] == "debug" or not dev["monitor_pos"] or not edge:        # 무선 디버깅은 붙여 둔 변으로만 드나든다
        return out
    (x, y), (w, h) = dev["monitor_pos"], size_of(dev)
    for m in mons:
        l, t, r, b = m
        for side, gap in (("bottom", y - b), ("top", t - y - h), ("right", x - r), ("left", l - x - w)):
            a, z = (max(l, x), min(r, x + w)) if side in ("bottom", "top") else (max(t, y), min(b, y + h))
            if gap == 0 and z - a >= 40 and (list(m), side) != (list(edge["monitor"]), edge["side"]):
                out.append((tuple(m), side, a, z - 1))
    return out


def place_on(dev, side, along):
    """PC 의 side 쪽에 놓인 dev 에서, 화면 좌표 along 이 맞닿은 변의 어디인지 0~1"""
    axis = 0 if side in ("bottom", "top") else 1
    return max(0, min(1, (along - dev["monitor_pos"][axis]) / size_of(dev)[axis]))


def beside(dev, devices):
    """그림에서 dev 와 맞닿은 태블릿들 [(내 변, 태블릿, 그쪽 변, 구간 시작, 끝)]. PC 쪽 변은 PC 로 돌아오는 데 쓰므로 뺀다."""
    def home(d):
        return None if d["on"] else HOME[d["side"]]

    out = []
    if dev["mode"] != "access" or not dev["monitor_pos"]:
        return out
    (x, y), (w, h) = dev["monitor_pos"], size_of(dev)
    for d in devices:
        if d is dev or d["mode"] != "access" or not d["monitor_pos"]:
            continue
        (dx, dy), (dw, dh) = d["monitor_pos"], size_of(d)
        for edge, gap in (("right", dx - x - w), ("left", x - dx - dw), ("bottom", dy - y - h), ("top", y - dy - dh)):
            flat = edge in ("bottom", "top")
            a, z = (max(x, dx), min(x + w, dx + dw)) if flat else (max(y, dy), min(y + h, dy + dh))
            if abs(gap) <= 2 and z > a and edge != home(dev) and HOME[edge] != home(d):
                out.append((edge, d, HOME[edge], a, z))
    return out


def across(dev, edge, fraction, neighbors):
    """dev 의 edge 변 fraction(0~1) 자리에서 넘어갈 곳 (태블릿, 들어갈 변, 그 변의 자리 0~1), 없으면 None"""
    flat = edge in ("bottom", "top")
    axis = 0 if flat else 1
    at = dev["monitor_pos"][axis] + fraction * size_of(dev)[axis]
    found = [n for n in neighbors if n[0] == edge]
    if not found:
        return None
    # 그림에서 어긋나게 붙어 있어도 막히는 자리가 없게 가장 가까운 쪽으로 보낸다
    _, other, into, a, z = min(found, key=lambda n: max(n[3] - at, at - n[4], 0))
    at = max(a, min(z, at))
    return other, into, max(0, min(1, (at - other["monitor_pos"][axis]) / size_of(other)[axis]))


def resized_spot(dev, old):
    """크기가 old 에서 바뀌었을 때, 붙어 있던 변에 그대로 붙은 자리"""
    (x, y), (w, h) = dev["monitor_pos"], size_of(dev)
    return x + (old[0] - w if dev["side"] == "left" else 0), y + (old[1] - h if dev["side"] == "top" else 0)


class Layout(tk.Canvas):
    def __init__(self, parent, on_change, on_select, shown, colors, font=("맑은 고딕", 9, "bold"), width=380, height=210):
        super().__init__(parent, width=width, height=height, bg=colors["bg"], highlightthickness=0, cursor="hand2")
        self.on_change, self.on_select, self.shown, self.colors = on_change, on_select, shown, colors
        self.size, self.font = (width, height), font
        self.drag = None
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.move)
        self.bind("<ButtonRelease-1>", self.release)
        self.reload()

    def devices(self):
        """그림에 나오는 태블릿들. 연결을 끊은 것은 뺀다."""
        return [d for d in CFG["devices"] if self.shown(d)]

    def reload(self):
        """모니터 구성을 다시 읽고 저장된 자리를 되살린다."""
        self.names = named_monitors()
        self.mons = list(self.names.values())
        self.spots = {}             # 태블릿 id -> 왼쪽 위 좌표
        self.known = {}             # 태블릿 id -> 그림에 반영한 (자리, 크기)
        self.pending = None
        self.drawn = None           # 마지막으로 그린 태블릿들의 자리와 크기
        if not self.mons:
            return
        for dev in self.devices():
            self.spots[dev["id"]] = tuple(dev["monitor_pos"] or self.saved_position(dev))
        for dev in self.devices():
            if not dev["monitor_pos"]:
                self.settle(dev, tablets=False)
            self.known[dev["id"]] = self.state(dev)
        self.rescue()
        self.fit()
        self.paint()

    def fit(self):
        """모니터와 태블릿이 모두 들어오게 축척을 정한다."""
        cards = [(*self.spots[d["id"]], *size_of(d)) for d in self.devices() if d["id"] in self.spots]
        left = min([m[0] - TABLET_W for m in self.mons] + [c[0] - 100 for c in cards])
        top = min([m[1] - TABLET_H for m in self.mons] + [c[1] - 100 for c in cards])
        right = max([m[2] + TABLET_W for m in self.mons] + [c[0] + c[2] + 100 for c in cards])
        bottom = max([m[3] + TABLET_H for m in self.mons] + [c[1] + c[3] + 100 for c in cards])
        w, h = self.size
        self.scale = min(w / (right - left), h / (bottom - top))
        self.origin = (left - (w / self.scale - (right - left)) / 2, top - (h / self.scale - (bottom - top)) / 2)

    @staticmethod
    def state(dev):
        return tuple(dev["monitor_pos"] or ()), size_of(dev)

    def sync(self):
        """윈도우 디스플레이 설정에서 바뀐 것을 그림에 반영한다. 바뀐 게 있으면 True"""
        if self.drag:
            return False
        names = named_monitors()
        if names != self.names:
            if names != self.pending:       # 바뀌는 도중일 수 있으니 두 번 같을 때 받아들인다
                self.pending = names
                return False
            self.follow(names)
            self.reload()
            return True
        self.pending = None
        changed = self.recall()
        changed = self.rescue() or changed         # 옛 자리를 적어 둔 뒤에 옮긴다
        for dev in self.devices():
            state = self.state(dev)
            if not self.mons or not state[0] or self.known.get(dev["id"]) == state:
                continue
            before = self.known.get(dev["id"])
            if before and before[0] == state[0]:        # 크기만 바뀌었다. 전에 이 크기로 있던 자리가 있으면 거기로
                self.resize(dev, before[1])
            else:
                self.adopt(dev)
            self.known[dev["id"]] = self.state(dev)
            changed = True
        if changed or self.drawn != self.look():     # 잠깐 바뀌었다 돌아온 사이에 그렸어도 그림이 옛 크기로 남지 않게
            self.fit()
            self.paint()
        return changed

    def look(self):
        return [(d["id"], self.spots[d["id"]], size_of(d)) for d in self.devices() if d["id"] in self.spots]

    def recall(self):
        """크기나 연결된 태블릿이 바뀌었을 때, 전에 똑같은 구성이던 때의 배치가 있으면 그대로 되돌린다. 바꾼 게 있으면 True"""
        devices = [d for d in self.devices() if d["monitor_pos"]]
        others = {d["id"] for d in devices} != set(self.known)
        if not self.mons or not (others or any(self.known[d["id"]][1] != size_of(d) for d in devices)):
            return False
        if not others and any(self.known[d["id"]][0] != tuple(d["monitor_pos"]) for d in devices):
            return False            # 윈도우에서 옮기기도 했다

        def key(sizes):
            return " ".join(sorted("%s:%dx%d" % (ident, *size) for ident, size in sizes))
        before = key((ident, size) for ident, (_, size) in self.known.items())
        now = key((d["id"], size_of(d)) for d in devices)
        for d in CFG["devices"]:
            if d["id"] in self.known and self.known[d["id"]][0]:
                d["spots"].pop(before, None)
                d["spots"][before] = list(self.known[d["id"]][0])
                for old in list(d["spots"])[:-30]:
                    del d["spots"][old]
        for ident in set(self.known) - {d["id"] for d in devices}:
            self.known.pop(ident)
            self.spots.pop(ident, None)
        # 보조 모니터의 자리는 윈도우가 정하므로 되돌리지 않는다
        if all(now in d["spots"] and (d["mode"] != "monitor" or d["spots"][now] == list(d["monitor_pos"])) for d in devices):
            for d in devices:
                d["monitor_pos"] = list(d["spots"][now])
                self.spots[d["id"]] = tuple(d["monitor_pos"])
            for d in sorted(devices, key=lambda d: bool(d["on"])):      # 붙일 태블릿이 먼저 자리를 잡아야 한다
                self.adopt(d)
                self.known[d["id"]] = self.state(d)
            return True
        for d in devices:
            if d["id"] not in self.known:       # 다시 연결됐다. 그 사이에 크기나 주변이 바뀌어 겹치거나 떨어졌으면 다시 붙인다
                self.spots[d["id"]] = tuple(d["monitor_pos"])
                l, t, r, b = self.rect(d)
                rects = self.mons + [self.rect(o) for o in devices if o is not d and o["id"] in self.spots]
                apart = d["mode"] != "monitor" and not d["on"] and not contact(self.mons, l, t, r - l, b - t)
                if apart or any(l < br and r > bl and t < bb and b > bt for bl, bt, br, bb in rects):
                    self.settle(d, (), 0)
                self.known[d["id"]] = self.state(d)
        return others

    def adopt(self, dev):
        """윈도우에서 옮긴 자리를 그대로 받아들이고, 어디에 붙어 있는지 다시 찾는다."""
        x, y = self.spots[dev["id"]] = tuple(dev["monitor_pos"])
        w, h = size_of(dev)
        found = contact(self.mons, x, y, w, h)
        if not found or found[2][1] - found[2][0] < 39:     # 모니터에는 모서리만 스치면 옆 태블릿을 따른다
            near = [(d["id"] == dev["on"], hit[2][1] - hit[2][0], d["id"], hit[1]) for d, rect, closed in self.hosts(dev)
                    for hit in [contact([rect], x, y, w, h)] if hit and hit[1] != closed]
            if near:
                _, _, dev["on"], dev["side"] = max(near)
                dev["edge"] = None
                return
        if found:
            monitor, side, span = found
            dev["on"] = None
            dev["side"] = side
            dev["edge"] = {"monitor": list(monitor), "side": side, "range": list(span)}

    def rect(self, dev):
        (x, y), (w, h) = self.spots[dev["id"]], size_of(dev)
        return x, y, x + w, y + h

    def hosts(self, dev):
        """dev 를 옆에 붙일 수 있는 태블릿들 [(태블릿, 사각형, 붙일 수 없는 쪽)]. PC 로 돌아오는 변에는 붙이지 않는다."""
        if dev["mode"] != "access":
            return []
        mine = family(dev)
        return [(d, self.rect(d), None if d["on"] else HOME[d["side"]]) for d in self.devices()
                if d is not dev and d["mode"] == "access" and d["id"] in self.spots and d["id"] not in mine]

    def rescue(self):
        """붙어 있던 태블릿이 지워지거나 다른 방식으로 바뀐 태블릿을 가까운 모니터로 옮긴다. 옮겼으면 True"""
        lost = [d for d in self.devices() if d["on"] and d["id"] in self.spots and (not host_of(d) or d["on"] not in self.spots)] if self.mons else []
        for dev in lost:
            before = self.spots[dev["id"]]
            dev["on"] = None
            self.settle(dev, tablets=False)
            self.known[dev["id"]] = self.state(dev)
            self.carry(dev, before)
        return bool(lost)

    def carry(self, dev, before):
        """before 에 있던 dev 가 옮겨졌거나 크기가 바뀌었다. 거기 붙여 둔 태블릿들도 데려간다."""
        for d in self.devices():
            if d["on"] != dev["id"] or d["id"] not in self.spots:
                continue
            (x, y), old, (w, h) = self.spots[dev["id"]], self.spots[d["id"]], size_of(d)
            l, t, r, b = self.rect(dev)
            nx, ny = old[0] + x - before[0], old[1] + y - before[1]
            self.spots[d["id"]] = {"right": (r, ny), "left": (l - w, ny), "bottom": (nx, b), "top": (nx, t - h)}[d["side"]]
            self.settle(d, (), 0)
            self.known[d["id"]] = self.state(d)
            self.carry(d, old)

    def follow(self, names):
        """모니터를 옮기면 거기 붙여 둔 태블릿도 따라간다. 켜져 있는 보조 모니터는 윈도우가 정한 자리를 쓴다."""
        moved = {old: names[n] for n, old in self.names.items() if n in names and names[n] != old}
        mons = list(names.values())

        def shift(host, dx, dy):
            for d in CFG["devices"]:
                if d["on"] == host["id"] and d["monitor_pos"]:
                    d["monitor_pos"] = [d["monitor_pos"][0] + dx, d["monitor_pos"][1] + dy]
                    shift(d, dx, dy)

        for dev in CFG["devices"]:
            edge = dev["edge"]
            new = moved.get(tuple(edge["monitor"])) if edge else None
            if not new or not dev["monitor_pos"]:
                continue
            w, h = size_of(dev)
            x, y = dev["monitor_pos"]
            if not any(owner[0] == dev["id"] for owner in display.claims):
                old, side = edge["monitor"], edge["side"]
                x, y = x + new[0] - old[0], y + new[1] - old[1]
                x, y = {"bottom": (x, new[3]), "top": (x, new[1] - h), "right": (new[2], y), "left": (new[0] - w, y)}[side]
                shift(dev, x - dev["monitor_pos"][0], y - dev["monitor_pos"][1])
                dev["monitor_pos"] = [x, y]
            found = contact(mons, x, y, w, h)
            if found:
                dev["side"] = found[1]
                dev["edge"] = {"monitor": list(found[0]), "side": found[1], "range": list(found[2])}

    def place_new(self, dev):
        """새 태블릿을 다른 태블릿과 겹치지 않는 자리에 놓는다."""
        if self.mons:
            self.spots[dev["id"]] = self.saved_position(dev)
            self.settle(dev, tablets=False)

    def resize(self, dev, old):
        """dev 의 크기가 old 에서 바뀌었다. 맞닿아 있던 다른 태블릿도 틈이 생기거나 겹치지 않게 따라 움직인다."""
        x, y = dev["monitor_pos"]
        touching = []
        for d in self.devices():
            if d is dev or d["mode"] == "monitor" or not d["monitor_pos"] or d["on"] or d["id"] == dev["on"]:
                continue
            (dx, dy), (dw, dh) = d["monitor_pos"], size_of(d)
            if dy < y + old[1] and dy + dh > y and dx in (x + old[0], x - dw):
                touching.append((d, "right" if dx > x else "left"))
            elif dx < x + old[0] and dx + dw > x and dy in (y + old[1], y - dh):
                touching.append((d, "bottom" if dy > y else "top"))
        now, was = size_of(dev), (x, y)
        self.spots[dev["id"]] = resized_spot(dev, old)
        self.settle(dev, [d["id"] for d, _ in touching], 0)
        x, y = dev["monitor_pos"]
        for d, edge in touching:
            (dx, dy), (dw, dh) = d["monitor_pos"], size_of(d)
            self.spots[d["id"]] = {"right": (x + now[0], dy), "left": (x - dw, dy), "bottom": (dx, y + now[1]), "top": (dx, y - dh)}[edge]
            self.settle(d, (), 0)
            self.known[d["id"]] = self.state(d)
            self.carry(d, (dx, dy))
        self.carry(dev, was)

    def settle(self, dev, skip=(), magnet=MAGNET, tablets=None):
        """가까운 자리에 붙인다. tablets 면 다른 태블릿 옆에도 붙인다 (정하지 않으면 지금 그렇게 붙어 있을 때만)."""
        if tablets is None:
            tablets = bool(dev["on"])
        mine = family(dev)          # 붙어 있는 태블릿들은 따라 움직이므로 막지 않는다
        others = [self.rect(d) for d in self.devices()
                  if d is not dev and d["id"] in self.spots and d["id"] not in skip and d["id"] not in mine]
        hosts = [(rect, closed) for d, rect, closed in self.hosts(dev) if d["id"] not in skip] if tablets else []
        found = snap(self.mons, *self.spots[dev["id"]], *size_of(dev), others, magnet, hosts)
        if not found:
            return False
        monitor, side, x, y, span = found
        self.spots[dev["id"]] = (x, y)
        dev["monitor_pos"] = [x, y]
        if monitor not in self.mons:
            self.adopt(dev)
            return True
        dev["on"] = None
        dev["side"] = side
        dev["edge"] = {"monitor": list(monitor), "side": side, "range": list(span)}
        return True

    def saved_position(self, dev):
        """좌표를 저장하지 않던 때의 배치나 새 태블릿의 자리."""
        edge, side = dev["edge"], dev["side"]
        if edge and tuple(edge["monitor"]) in self.mons:
            l, t, r, b = edge["monitor"]
            a, z = edge["range"]
            z += 1
            side = edge["side"]
            if side in ("bottom", "top"):
                x = a if a > l else z - TABLET_W
                return x, b if side == "bottom" else t - TABLET_H
            y = a if a > t else z - TABLET_H
            return r if side == "right" else l - TABLET_W, y
        # 저장된 배치가 없으면 그 방향의 가장 바깥 모니터 가운데
        m = {"bottom": max(self.mons, key=lambda m: m[3]), "top": min(self.mons, key=lambda m: m[1]),
             "left": min(self.mons, key=lambda m: m[0]), "right": max(self.mons, key=lambda m: m[2])}[side]
        l, t, r, b = m
        cx, cy = (l + r - TABLET_W) // 2, (t + b - TABLET_H) // 2
        return {"bottom": (cx, b), "top": (cx, t - TABLET_H), "left": (l - TABLET_W, cy), "right": (r, cy)}[side]

    def to_canvas(self, x, y):
        return (x - self.origin[0]) * self.scale, (y - self.origin[1]) * self.scale

    def paint(self):
        """세 배로 그려 줄여서 둥근 모서리를 매끈하게 만든다."""
        self.drawn = self.look()
        k = 3
        w, h = self.size
        image = Image.new("RGB", (w * k, h * k), self.colors["bg"])
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((0, 0, w * k - 1, h * k - 1), 16 * k, fill=self.colors["field"])
        texts = []

        def card(x, y, width, height, fill, line, text, color):
            (x1, y1), (x2, y2) = self.to_canvas(x, y), self.to_canvas(x + width, y + height)
            draw.rounded_rectangle([v * k for v in (x1 + 2, y1 + 2, x2 - 2, y2 - 2)], 9 * k, fill=fill, outline=line, width=k)
            texts.append(((x1 + x2) / 2, (y1 + y2) / 2, text, color))

        for i, (l, t, r, b) in enumerate(sorted(self.mons, key=lambda m: (m[1], m[0])), 1):
            card(l, t, r - l, b - t, self.colors["monitor"], self.colors["line"], f"모니터 {i}", self.colors["text"])
        def green(p, q, flat):
            (x1, y1), (x2, y2) = self.to_canvas(*p), self.to_canvas(*q)
            gap, half = 8, 2        # 양 끝은 모서리만큼 들여서
            line = (x1 + gap, y1 - half, x2 - gap, y2 + half) if flat else (x1 - half, y1 + gap, x2 + half, y2 - gap)
            if line[0] < line[2] and line[1] < line[3]:
                draw.rounded_rectangle([v * k for v in line], half * k, fill=self.colors["ok"])

        # 고른 태블릿을 맨 위에 그린다
        for dev in sorted(self.devices(), key=lambda d: d["id"] == CFG["selected"]):
            if dev["id"] not in self.spots:
                continue
            chosen = dev["id"] == CFG["selected"]
            fill = self.colors["accent" if chosen else "other"]
            card(*self.spots[dev["id"]], *size_of(dev), fill, fill, title(dev)[:9], "white")
            edge = dev["edge"]
            if edge and tuple(edge["monitor"]) in self.mons and not (self.drag and chosen):
                l, t, r, b = edge["monitor"]
                a, z = edge["range"]
                p, q = {"bottom": ((a, b), (z, b)), "top": ((a, t), (z, t)),
                        "left": ((l, a), (l, z)), "right": ((r, a), (r, z))}[edge["side"]]
                green(p, q, edge["side"] in ("bottom", "top"))
                for (l, t, r, b), side, a, z in doors(dev, self.mons):
                    p, q = {"bottom": ((a, b), (z, b)), "top": ((a, t), (z, t)),
                            "left": ((l, a), (l, z)), "right": ((r, a), (r, z))}[side]
                    green(p, q, side in ("bottom", "top"))
        for dev in self.devices() if not self.drag else ():     # 태블릿끼리 바로 넘어가는 곳
            for edge, _, _, a, z in beside(dev, self.devices()):
                (x, y), (wide, high) = dev["monitor_pos"], size_of(dev)
                if edge == "right":
                    green((x + wide, a), (x + wide, z), False)
                elif edge == "bottom":
                    green((a, y + high), (z, y + high), True)
        self.picture = ImageTk.PhotoImage(image.resize((w, h), Image.LANCZOS), master=self)
        self.delete("all")
        self.create_image(0, 0, image=self.picture, anchor="nw")
        for x, y, text, color in texts:
            self.create_text(x, y, text=text, fill=color, font=self.font)

    def press(self, event):
        for dev in sorted(self.devices(), key=lambda d: d["id"] != CFG["selected"]):
            if dev["id"] not in self.spots:
                continue
            tx, ty = self.spots[dev["id"]]
            x, y = self.to_canvas(tx, ty)
            w, h = size_of(dev)
            x2, y2 = self.to_canvas(tx + w, ty + h)
            if x <= event.x <= x2 and y <= event.y <= y2:
                self.drag = (dev, event.x - x, event.y - y, (tx, ty))
                if dev["id"] != CFG["selected"]:
                    self.on_select(dev["id"])
                return

    def move(self, event):
        if not self.drag:
            return
        dev, dx, dy, _ = self.drag
        self.spots[dev["id"]] = (int((event.x - dx) / self.scale + self.origin[0]),
                                 int((event.y - dy) / self.scale + self.origin[1]))
        self.paint()

    def release(self, _event):
        if not self.drag:
            return
        dev, _, _, before = self.drag
        self.drag = None
        if self.spots[dev["id"]] != before:     # 누르기만 한 것은 고르기
            if self.settle(dev, tablets=True):
                self.carry(dev, before)
                for d in CFG["devices"]:        # 새로 놓았으니 다른 크기일 때의 옛 자리는 잊는다
                    d["spots"] = {}
                self.known[dev["id"]] = self.state(dev)
                self.fit()
                self.on_change(dev)
            else:
                self.spots[dev["id"]] = before
        self.paint()
