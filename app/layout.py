"""기기 배치: 모니터 그림에서 태블릿을 끌어다 원하는 모니터의 원하는 변에 붙인다.

결과는 태블릿마다 dev["side"] 와 dev["edge"] = {"monitor": [l,t,r,b], "side": 방향, "range": [시작, 끝]} 로 저장한다.
range 는 그 변에서 태블릿이 맞닿은 구간이며, 그 구간에서 밀어야 넘어간다.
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
    """보조 모니터로 켰을 때의 크기. 그림도 이 크기로 그려야 윈도우 설정과 똑같이 맞는다."""
    size, tablet = dev["monitor_size"], dev["tablet_size"]
    if size not in ("auto", "auto_half"):
        w, h = map(int, size.split("x"))
    elif tablet:
        w, h = tablet if size == "auto" else display.half(tablet)
    else:
        w, h = TABLET_W, TABLET_H
    return (h, w) if dev["portrait"] else (w, h)


def inside(mons, x, y):
    return any(l <= x < r and t <= y < b for l, t, r, b in mons)


def snap(mons, x, y, w, h, others=()):
    """(x, y) 에 놓은 w x h 태블릿을 가장 가까운 빈 변에 붙인다. (모니터, 방향, x, y, 구간) 또는 None

    others 는 다른 태블릿들의 (l, t, r, b). 겹치지 않게 옆으로 비켜 놓는다."""
    best = None
    blocks = [*mons, *others]
    for m in mons:
        l, t, r, b = m
        for side in ("bottom", "top", "left", "right"):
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
                distance = math.hypot(nx - x, ny - y) + (0 if s in spots else MAGNET)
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


class Layout(tk.Canvas):
    def __init__(self, parent, on_change, on_select, colors, font=("맑은 고딕", 9, "bold"), width=380, height=210):
        super().__init__(parent, width=width, height=height, bg=colors["bg"], highlightthickness=0, cursor="hand2")
        self.on_change, self.on_select, self.colors = on_change, on_select, colors
        self.size, self.font = (width, height), font
        self.drag = None
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<B1-Motion>", self.move)
        self.bind("<ButtonRelease-1>", self.release)
        self.reload()

    def reload(self):
        """모니터 구성을 다시 읽고 저장된 자리를 되살린다."""
        self.names = named_monitors()
        self.mons = list(self.names.values())
        self.spots = {}             # 태블릿 id -> 왼쪽 위 좌표
        self.known = {}             # 태블릿 id -> 그림에 반영한 (자리, 크기)
        self.pending = None
        if not self.mons:
            return
        left = min(m[0] for m in self.mons) - TABLET_W
        top = min(m[1] for m in self.mons) - TABLET_H
        right = max(m[2] for m in self.mons) + TABLET_W
        bottom = max(m[3] for m in self.mons) + TABLET_H
        w, h = self.size
        self.scale = min(w / (right - left), h / (bottom - top))
        self.origin = (left - (w / self.scale - (right - left)) / 2, top - (h / self.scale - (bottom - top)) / 2)
        for dev in CFG["devices"]:
            self.spots[dev["id"]] = tuple(dev["monitor_pos"] or self.saved_position(dev))
        for dev in CFG["devices"]:
            if not dev["monitor_pos"]:
                self.settle(dev)
            self.known[dev["id"]] = self.state(dev)
        self.paint()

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
        changed = False
        for dev in CFG["devices"]:
            state = self.state(dev)
            if not self.mons or not state[0] or self.known.get(dev["id"]) == state:
                continue
            if dev["id"] in self.known and self.known[dev["id"]][0] == state[0]:
                self.settle(dev)            # 크기만 바뀌었다
            else:
                self.adopt(dev)
            self.known[dev["id"]] = self.state(dev)
            changed = True
        if changed:
            self.paint()
        return changed

    def adopt(self, dev):
        """윈도우에서 옮긴 자리를 그대로 받아들인다."""
        x, y = self.spots[dev["id"]] = tuple(dev["monitor_pos"])
        found = contact(self.mons, x, y, *size_of(dev))
        if found:
            monitor, side, span = found
            dev["side"] = side
            dev["edge"] = {"monitor": list(monitor), "side": side, "range": list(span)}

    def follow(self, names):
        """모니터를 옮기면 거기 붙여 둔 태블릿도 따라간다. 켜져 있는 보조 모니터는 윈도우가 정한 자리를 쓴다."""
        moved = {old: names[n] for n, old in self.names.items() if n in names and names[n] != old}
        mons = list(names.values())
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
                dev["monitor_pos"] = [x, y]
            found = contact(mons, x, y, w, h)
            if found:
                dev["side"] = found[1]
                dev["edge"] = {"monitor": list(found[0]), "side": found[1], "range": list(found[2])}

    def place_new(self, dev):
        """새 태블릿을 다른 태블릿과 겹치지 않는 자리에 놓는다."""
        if self.mons:
            self.spots[dev["id"]] = self.saved_position(dev)
            self.settle(dev)

    def settle(self, dev):
        others = []
        for d in CFG["devices"]:
            if d is not dev and d["id"] in self.spots:
                (x, y), (w, h) = self.spots[d["id"]], size_of(d)
                others.append((x, y, x + w, y + h))
        found = snap(self.mons, *self.spots[dev["id"]], *size_of(dev), others)
        if not found:
            return False
        monitor, side, x, y, span = found
        self.spots[dev["id"]] = (x, y)
        dev["monitor_pos"] = [x, y]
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
        # 고른 태블릿을 맨 위에 그린다
        for dev in sorted(CFG["devices"], key=lambda d: d["id"] == CFG["selected"]):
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
                (x1, y1), (x2, y2) = self.to_canvas(*p), self.to_canvas(*q)
                flat = edge["side"] in ("bottom", "top")
                gap, half = 8, 2        # 양 끝은 모서리만큼 들여서
                line = (x1 + gap, y1 - half, x2 - gap, y2 + half) if flat else (x1 - half, y1 + gap, x2 + half, y2 - gap)
                if line[0] < line[2] and line[1] < line[3]:
                    draw.rounded_rectangle([v * k for v in line], half * k, fill=self.colors["ok"])
        self.picture = ImageTk.PhotoImage(image.resize((w, h), Image.LANCZOS), master=self)
        self.delete("all")
        self.create_image(0, 0, image=self.picture, anchor="nw")
        for x, y, text, color in texts:
            self.create_text(x, y, text=text, fill=color, font=self.font)

    def press(self, event):
        for dev in sorted(CFG["devices"], key=lambda d: d["id"] != CFG["selected"]):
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
            if self.settle(dev):
                self.known[dev["id"]] = self.state(dev)
                self.on_change(dev)
            else:
                self.spots[dev["id"]] = before
        self.paint()
