"""GN Monitor 설정 창"""
import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
import winreg
from tkinter import colorchooser, font as tkfont, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

import display
import updater
from common import APK, APP_DIR, CFG, DEVICE, FROZEN, PACKAGE, ROOT, VERSION, adb, devices, log, new_device, save_config, title
from layout import Layout, SIDE_NAMES, doors, host_of, size_of

# 바탕 / 패널 / 패널 안의 칸 / 입력칸 / 선 / 고른 항목
BG, PANEL, FIELD, DEEP, LINE, CHOSEN = "#1e1f22", "#2b2d31", "#383a40", "#1e1f22", "#3a3c42", "#263146"
TEXT, SOFT, MUTED = "#e3e5e8", "#b5bac1", "#8a8f98"
ACCENT, ACCENT_DARK, OK, WARN, DANGER = "#4f8cff", "#3d76e0", "#4cc26b", "#f0b232", "#f2555a"
OK_BG, WARN_BG = "#22392c", "#3d3420"
ICONS = {"add": "\ue710", "delete": "\ue74d", "refresh": "\ue72c", "settings": "\ue713"}

MODES = [("access", "접근성", "GN Monitor 앱으로 연결합니다. 무선 디버깅이 필요 없습니다."),
         ("debug", "무선 디버깅", "앱 설치 없이 진짜 마우스·키보드처럼 연결합니다."),
         ("monitor", "보조 모니터", "태블릿을 화면 하나 더로 씁니다. GN Monitor 앱으로 연결합니다.")]
MODE_NAMES = {key: name for key, name, _ in MODES}
SHAPES = {"화살표": "arrow", "원": "dot", "링": "ring", "십자": "cross"}
COLORS = ("#000000", "#ffffff", "#4f8cff", "#6366f1", "#ef4444", "#22c55e", "#facc15", "#ec4899")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launch_command():
    if FROZEN:
        return f'"{sys.executable}" --minimized'
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pythonw}" "{os.path.join(APP_DIR, "gnmonitor.py")}" --minimized'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "GNMonitor")
        return True
    except OSError:
        return False


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "GNMonitor", 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, "GNMonitor")
            except OSError:
                pass


def draw_cursor(size):
    """설정한 모양의 커서 그림 (size x size). 크게 그려 줄여서 가장자리가 매끈하다."""
    k = 4
    image = Image.new("RGBA", (size * k, size * k))
    d = ImageDraw.Draw(image)
    color, shape = CFG["cursor_color"], CFG["cursor_shape"]
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    edge = "#000000" if r * 299 + g * 587 + b * 114 > 150000 else "#ffffff"
    u = 28 * CFG["cursor_size"] / 100 * 0.75 * k / 24 * size / 72
    mid = size * k / 2
    o = mid - 12 * u

    def circle(radius, fill):
        d.ellipse((mid - radius * u, mid - radius * u, mid + radius * u, mid + radius * u), fill=fill)

    def line(ax, ay, bx, by, width, fill):
        d.rounded_rectangle((o + ax * u - width * u / 2, o + ay * u - width * u / 2, o + bx * u + width * u / 2, o + by * u + width * u / 2),
                            width * u / 2, fill=fill)

    if shape == "dot":
        circle(8.8, edge)
        circle(7.2, color)
    elif shape == "ring":
        for radius, fill in ((10.7, edge), (9.7, color), (7.3, edge), (6.3, (0, 0, 0, 0)), (2.2, edge), (1.2, color)):
            circle(radius, fill)
    elif shape == "cross":
        for width, fill in ((4.6, edge), (2.4, color)):
            line(3, 12, 21, 12, width, fill)
            line(12, 3, 12, 21, width, fill)
    else:
        points = [(o + x * u, o + y * u) for x, y in ((1, 1), (1, 19), (6, 14.5), (9.5, 22), (13, 20.5), (9.5, 13), (16, 13))]
        d.polygon(points, fill=color)
        d.line([*points, points[0], points[1]], fill=edge, width=max(1, round(1.4 * u)), joint="curve")
    if CFG["cursor_alpha"] < 100:
        image.putalpha(image.getchannel("A").point(lambda v: v * CFG["cursor_alpha"] // 100))
    return image.resize((size, size), Image.LANCZOS)


def run(ctl, ui_q):
    ctk.set_appearance_mode("dark")
    root = ctk.CTk(fg_color=BG)
    root.title("GN Monitor" if FROZEN else "GN Monitor (시험판)")
    root.resizable(False, False)
    # 폰트가 깔려 있지 않은 PC 에서도 같은 모양이 나오게 이 프로그램에서만 불러 쓴다
    ctypes.windll.gdi32.AddFontResourceExW(os.path.join(ROOT if FROZEN else APP_DIR, "fonts", "PretendardVariable.ttf"), 0x10, None)
    families = set(tkfont.families(root))
    family = next((f for f in ("Pretendard Variable", "Pretendard", "맑은 고딕") if f in families), "Segoe UI")
    icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), None)
    FONT, SMALL = ctk.CTkFont(family, 13), ctk.CTkFont(family, 12)
    BOLD, HEAD = ctk.CTkFont(family, 13, "bold"), ctk.CTkFont(family, 17, "bold")
    ICON = ctk.CTkFont(icon_family or family, 13)
    icon_dir = ROOT if FROZEN else APP_DIR
    logo = None
    try:
        root.iconbitmap(os.path.join(icon_dir, "icon.ico"))
        logo = ctk.CTkImage(Image.open(os.path.join(icon_dir, "icon64.png")), size=(32, 32))
    except (tk.TclError, OSError) as e:
        log.info("아이콘 없음: %s", e)

    # ---------------------------------------------------------------- 부품
    def label(parent, text="", color=TEXT, font=FONT, **kw):
        return ctk.CTkLabel(parent, text=text, text_color=color, font=font, **{"height": 20, **kw})

    def button(parent, text, command, primary=False, **kw):
        return ctk.CTkButton(parent, text=text, command=command, **{
            "font": SMALL, "height": 32, "width": 64, "corner_radius": 16, "fg_color": ACCENT if primary else FIELD,
            "hover_color": ACCENT_DARK if primary else "#44474e", "text_color": "white" if primary else TEXT, **kw})

    def icon_button(parent, icon, text, command, **kw):
        """아이콘 글꼴이 없는 PC 에서는 글자로 보여 준다."""
        if not icon_family:
            return button(parent, text, command, **kw)
        return button(parent, ICONS[icon], command, **{"font": ICON, "width": 32, "fg_color": "transparent", "text_color": ACCENT, **kw})

    def entry(parent, width, hint="", **kw):
        return ctk.CTkEntry(parent, width=width, height=32, corner_radius=16, font=SMALL, fg_color=DEEP, text_color=TEXT,
                            border_color=LINE, border_width=1, placeholder_text=hint, placeholder_text_color=MUTED, **kw)

    def segment(parent, values, command):
        return ctk.CTkSegmentedButton(parent, values=values, command=command, font=SMALL, height=32, corner_radius=16, border_width=3,
                                      fg_color=DEEP, unselected_color=DEEP, unselected_hover_color=FIELD, selected_color=ACCENT,
                                      selected_hover_color=ACCENT_DARK, text_color=TEXT)

    def picker(parent, width, command):
        return ctk.CTkOptionMenu(parent, width=width, height=32, corner_radius=16, font=SMALL, dropdown_font=SMALL, command=command,
                                 fg_color=DEEP, button_color=DEEP, button_hover_color=FIELD, text_color=TEXT, values=[],
                                 dropdown_fg_color=PANEL, dropdown_hover_color=CHOSEN, dropdown_text_color=TEXT)

    def toggle(parent, text, command):
        return ctk.CTkSwitch(parent, text=text, command=command, font=SMALL, text_color=SOFT, progress_color=ACCENT, fg_color=FIELD,
                             button_color="white", button_hover_color="white", switch_width=34, switch_height=18)

    def box(parent, **kw):
        return ctk.CTkFrame(parent, **{"fg_color": "transparent", "corner_radius": 0, **kw})

    def field(parent, name):
        """이름이 왼쪽에 붙은 한 줄"""
        line = box(parent)
        line.pack(fill="x", pady=5)
        label(line, name, SOFT, SMALL, width=64, anchor="w").pack(side="left")
        return line

    def background(work):
        """오래 걸리는 작업은 따로 돌린다. 결과 문장은 알림으로 띄운다."""
        def go():
            try:
                message = work()
            except Exception as e:
                log.info("작업 실패: %s", e)
                message = f"실패: {e}"
            if message:
                ui_q.put(("toast", message))
        threading.Thread(target=go, daemon=True).start()

    def selected():
        return next(d for d in CFG["devices"] if d["id"] == CFG["selected"])

    # ---------------------------------------------------------------- 큰 틀
    body = box(root)
    body.pack(fill="both", expand=True, padx=12, pady=(12, 0))
    side = box(body, width=230)
    side.pack(side="left", fill="y", padx=(0, 12))
    side.pack_propagate(False)
    panel_style = {"fg_color": PANEL, "corner_radius": 16, "border_width": 1, "border_color": LINE}
    main = ctk.CTkFrame(body, width=420, height=590, **panel_style)
    main.pack(side="left", fill="y")
    main.pack_propagate(False)
    right = ctk.CTkFrame(body, **panel_style)
    right.pack(side="left", fill="y", padx=(12, 0))
    foot = box(root)
    foot.pack(fill="x", padx=16, pady=8)

    # ---------------------------------------------------------------- 왼쪽: 기기 목록
    head = box(side)
    head.pack(fill="x", pady=(6, 18), padx=6)
    if logo:
        label(head, image=logo, height=32).pack(side="left", padx=(0, 10))
    names = box(head)
    names.pack(side="left")
    label(names, "GN Monitor", font=BOLD, height=17).pack(anchor="w")
    label(names, f"v{VERSION}" if FROZEN else "시험판", MUTED, SMALL, height=15).pack(anchor="w")

    list_head = box(side)
    list_head.pack(fill="x", padx=6, pady=(0, 4))
    count = label(list_head, "", MUTED, SMALL)
    count.pack(side="left")
    rows = ctk.CTkScrollableFrame(side, fg_color="transparent", corner_radius=0, scrollbar_button_color=BG,
                                  scrollbar_button_hover_color=FIELD)
    rows.pack(fill="both", expand=True)
    row_parts = {}      # 태블릿 id -> 그 줄의 부품들
    seen = {}           # 태블릿 id -> 마지막으로 표시한 내용

    def healthy(text):
        return "연결됨" in text or "켜짐" in text

    newest_app = ["0"]          # 가장 새 태블릿 앱 버전

    def app_old(dev):
        return bool(dev["app"]) and updater.version_tuple(dev["app"]) < updater.version_tuple(newest_app[0])

    def app_notice(dev):
        if dev["app"] == "0":       # 앱에 업데이트 버튼이 없던 때
            return f"태블릿 앱 새 버전 v{newest_app[0]}: 태블릿에서 github.com/gn-suite/gn-monitor/releases 를 열어 받으세요"
        return f"태블릿 앱 새 버전 v{newest_app[0]}: 태블릿에서 GN Monitor 앱을 열고 「업데이트」를 누르세요"

    def kind_text(dev):
        return MODE_NAMES[dev["mode"]] + (f" · {dev['name']}" if dev["alias"] else "")

    def paint_rows():
        ids = [d["id"] for d in CFG["devices"]]
        if list(row_parts) != ids:
            for w in rows.winfo_children():
                w.destroy()
            row_parts.clear()
            for ident in ids:
                r = ctk.CTkFrame(rows, corner_radius=12, fg_color="transparent")
                r.pack(fill="x", pady=2)
                mark = label(r, "●", WARN, ctk.CTkFont(family, 9), width=12)
                mark.pack(side="left", padx=(12, 6), pady=9)
                texts = box(r)
                texts.pack(side="left", fill="x", expand=True, pady=7, padx=(0, 8))
                name = label(texts, "", font=BOLD, height=17, anchor="w")
                name.pack(fill="x")
                kind = label(texts, "", MUTED, SMALL, height=15, anchor="w")
                kind.pack(fill="x")
                for w in (r, mark, texts, name, kind):
                    w.bind("<Button-1>", lambda _e, i=ident: select_device(i))
                    w.configure(cursor="hand2")
                row_parts[ident] = (r, mark, name, kind)
        count.configure(text=f"기기 {len(ids)}")
        for dev in CFG["devices"]:
            r, _, name, _ = row_parts[dev["id"]]
            r.configure(fg_color=CHOSEN if dev["id"] == CFG["selected"] else "transparent")
            name.configure(text=title(dev))
        seen.clear()

    def select_device(ident):
        CFG["selected"] = ident
        save_config()
        show_device()

    def add_device():
        dev = new_device()
        layout.place_new(dev)
        CFG["devices"].append(dev)
        ctl.start(dev["id"])
        select_device(dev["id"])

    def remove_device():
        dev = selected()
        if len(CFG["devices"]) == 1:
            messagebox.showinfo("GN Monitor", "마지막 기기는 삭제할 수 없습니다.", parent=root)
        elif messagebox.askyesno("GN Monitor", f"'{title(dev)}' 을(를) 목록에서 삭제할까요?\n다시 쓰려면 새로 페어링해야 합니다.", parent=root):
            ctl.stop(dev["id"])
            CFG["devices"].remove(dev)
            layout.reload()
            select_device(CFG["devices"][0]["id"])

    icon_button(list_head, "add", "추가", add_device).pack(side="right")

    # ---------------------------------------------------------------- 가운데: 고른 기기
    inner = box(main)
    inner.pack(fill="both", expand=True, padx=20, pady=16)
    top = box(inner)
    top.pack(fill="x")
    heading = label(top, "", font=HEAD, height=28)
    heading.pack(side="left")
    pill = label(top, "", OK, SMALL, height=24, corner_radius=12, fg_color=OK_BG)
    pill.pack(side="left", padx=10)
    icon_button(top, "delete", "삭제", remove_device, text_color=MUTED).pack(side="right")

    def switch_link():
        """연결 끊기 / 다시 연결. 보조 모니터를 끄는 데 몇 초 걸려서 창이 멈추지 않게 따로 한다."""
        dev = selected()
        target = ctl.targets.get(dev["id"])
        dev["off"] = not (dev["off"] or getattr(target, "busy", False))
        save_config()
        link.configure(state="disabled")
        ident, act = dev["id"], ctl.disconnect if dev["off"] else ctl.take

        def work():
            try:
                act(ident)
            finally:
                ui_q.put(("call", lambda: (link.configure(state="normal"), seen.clear())))

        background(work)

    link = button(top, "연결 끊기", switch_link, width=84, height=30)
    link.pack(side="right", padx=(0, 6))
    detail = label(inner, "", MUTED, SMALL, wraplength=370, justify="left", anchor="w")
    detail.pack(fill="x", pady=(2, 8))
    app_line = label(inner, "", WARN, SMALL, wraplength=370, justify="left", anchor="w")

    line = field(inner, "별칭")
    alias = entry(line, 220, "이름 붙이기")
    alias.pack(side="left")

    def rename(_event=None):
        dev = selected()
        if alias.get().strip() != dev["alias"]:
            dev["alias"] = alias.get().strip()[:20]
            save_config()
            show_device()
        root.focus_set()

    def fill_entry(e, text):
        if e.get():             # 비어 있을 때 지우면 안내 글까지 지워진다
            e.delete(0, "end")
        if text:
            e.insert(0, text)

    alias.bind("<Return>", rename)
    button(line, "저장", rename).pack(side="left", padx=8)

    def pick_mode(name):
        dev = selected()
        dev["mode"] = next(key for key, text in MODE_NAMES.items() if text == name)
        if dev["mode"] == "monitor" and dev["turn"] == "auto" and dev["screen"]:
            dev["portrait"] = dev["screen"][0] < dev["screen"][1]       # 켜지기 전부터 지금 돌려 둔 방향으로 그린다
        layout.sync()           # 옆에 붙여 둔 태블릿이 있으면 모니터로 옮긴다
        save_config()
        ctl.start(dev["id"])
        show_device()

    modes = segment(inner, list(MODE_NAMES.values()), pick_mode)
    modes.pack(fill="x", pady=(10, 4))
    about = label(inner, "", MUTED, SMALL, wraplength=370, justify="left", anchor="w")
    about.pack(fill="x", pady=(0, 8))
    extra = box(inner)
    extra.pack(fill="both", expand=True)

    def slider(parent, name, low, high, value, command, step=5, text="{}%".format, room=44):
        """값을 고르는 가로 막대. 돌려주는 함수로 값만 바꿔 보여 줄 수 있다."""
        line = field(parent, name)
        number = label(line, "", MUTED, SMALL, width=room, anchor="e")

        def moved(v):
            v = int(round(v / step) * step)
            number.configure(text=text(v))
            command(v)

        bar = ctk.CTkSlider(line, from_=low, to=high, number_of_steps=(high - low) // step, width=250, height=18, command=moved,
                            fg_color=DEEP, progress_color=ACCENT, button_color="white", button_hover_color="#dbe7ff")
        bar.pack(side="left")
        number.pack(side="left")

        def show(v):
            bar.set(v)
            number.configure(text=text(v))

        show(value)
        return show

    # ---- 마우스 속도 (접근성 / 무선 디버깅)
    speed_box = box(extra)
    speed_save = [None]

    def set_speed(value):
        selected()["speed"] = value         # 넘어가 있을 때도 바로 적용된다
        if speed_save[0]:
            root.after_cancel(speed_save[0])
        speed_save[0] = root.after(500, save_config)

    show_speed = slider(speed_box, "마우스 속도", 20, 500, 100, set_speed)

    # ---- 앱 페어링 (접근성 / 보조 모니터)
    pair_box = box(extra)
    line = field(pair_box, "페어링")
    code = entry(line, 130, "6자리 코드")
    code.pack(side="left")

    def save_host(_event=None):
        dev = selected()
        if host.get().strip() != dev["host"]:
            dev["host"] = host.get().strip()
            save_config()
        root.focus_set()

    def do_pair(_event=None):
        save_host()
        if code.get().strip():
            ctl.pair(CFG["selected"], code.get())
            fill_entry(code, "")
            root.focus_set()

    code.bind("<Return>", do_pair)
    button(line, "연결", do_pair, primary=True).pack(side="left", padx=8)
    pair_hint = label(line, "", MUTED, SMALL)
    pair_hint.pack(side="left")
    line = field(pair_box, "주소")
    host = entry(line, 220, "자동 검색 (VPN이면 태블릿 IP)")
    host.pack(side="left")
    host.bind("<Return>", save_host)
    button(line, "저장", save_host).pack(side="left", padx=8)

    # ---- 해상도 (모든 방식)와 보조 모니터
    size_box = box(extra)
    line = field(size_box, "해상도")

    def size_text(value):
        if value in CFG["custom_sizes"]:
            return f"사용자 지정 해상도 {value}"
        if value not in display.AUTO:
            return value
        dev = selected()
        size = dev["tablet_size"] if dev["mode"] == "monitor" and dev["tablet_size"] else sorted(dev["screen"] or (), reverse=True)
        text = f"자동 {display.AUTO[value]}" + (" ({}x{})".format(*display.scaled(size, value)) if size else "")
        return text + (" 기본값" if value == DEVICE["monitor_size"] else "")

    def restart_monitor(**values):
        """보조 모니터 설정을 바꾸고 기기 배치의 자리에 다시 켠다."""
        dev = selected()
        target = ctl.targets.get(dev["id"])
        if target:
            target.placed = None
        dev.update(values)
        layout.sync()           # 크기가 바뀌면 자리도 다시 맞춘다
        save_config()
        ctl.start(dev["id"])

    def set_size(size):
        if selected()["mode"] == "monitor":
            restart_monitor(monitor_size=size)
        else:                       # 마우스만 넘기는 기기는 배치와 넘어가는 자리만 바뀐다
            ctl.leave()
            selected()["monitor_size"] = size
            layout.sync()
            save_config()
            describe()

    OWN = "사용자 지정 만들기"
    own_for = [None]            # 직접 입력 칸을 열어 둔 기기

    def apply_size(text):
        if text == OWN:
            own_for[0] = CFG["selected"]
            for each, value in zip((wide, high), size_of(selected())):
                fill_entry(each, str(value))
            fill_sizes()
            wide.focus_set()
            return
        own_for[0] = None
        set_size(next((v for v in [*display.AUTO, *CFG["custom_sizes"]] if size_text(v) == text), text))
        fill_sizes()

    def apply_own(_event=None):
        try:
            size = display.custom(wide.get(), high.get())
        except ValueError as e:
            return ui_q.put(("toast", str(e)))
        own_for[0] = None
        root.focus_set()
        CFG["custom_sizes"] = [size, *(s for s in CFG["custom_sizes"] if s != size)][:5]        # 목록에 남겨 다른 기기에서도 고른다
        set_size(size)
        fill_sizes()

    sizes = picker(line, 230, apply_size)
    sizes.pack(side="left")

    def remove_size():
        """고른 사용자 지정 해상도를 지운다. 쓰던 기기는 모두 기본값으로 돌아간다."""
        size = selected()["monitor_size"]
        CFG["custom_sizes"] = [s for s in CFG["custom_sizes"] if s != size]
        used = [d for d in CFG["devices"] if d["monitor_size"] == size]
        ctl.leave()
        for dev in used:
            dev["monitor_size"] = DEVICE["monitor_size"]
            if dev["mode"] == "monitor" and ctl.targets.get(dev["id"]):
                ctl.targets[dev["id"]].placed = None
        layout.sync()
        save_config()
        for dev in used:
            if dev["mode"] == "monitor":
                ctl.start(dev["id"])
        describe()
        fill_sizes()

    size_bin = icon_button(line, "delete", "삭제", remove_size, text_color=MUTED)
    own_line = field(size_box, "")
    wide, high = entry(own_line, 80, "가로"), entry(own_line, 80, "세로")
    wide.pack(side="left")
    label(own_line, "x", SOFT, SMALL).pack(side="left", padx=6)
    high.pack(side="left")
    for each in (wide, high):
        each.bind("<Return>", apply_own)
    button(own_line, "적용", apply_own, primary=True).pack(side="left", padx=8)

    def fill_sizes():
        opened = own_for[0] == CFG["selected"]
        sizes.configure(values=[size_text(v) for v in [*display.AUTO, *CFG["custom_sizes"]]] + [OWN]
                        + [s for s in (f"{w}x{h}" for w, h in display.sizes()) if s not in CFG["custom_sizes"]])
        sizes.set(OWN if opened else size_text(selected()["monitor_size"]))
        if not opened and selected()["monitor_size"] in CFG["custom_sizes"]:
            size_bin.pack(side="left", padx=4)
        else:
            size_bin.pack_forget()
        if opened:
            own_line.pack(fill="x", pady=5)
        else:
            own_line.pack_forget()

    monitor_box = box(extra)
    turns = {"auto": "자동", "portrait": "세로", "landscape": "가로"}

    def apply_turn(text):
        turn_to = next(k for k, v in turns.items() if v == text)
        fixed = {} if turn_to == "auto" else {"portrait": turn_to == "portrait"}
        restart_monitor(turn=turn_to, **fixed)

    turn = segment(field(monitor_box, "화면 방향"), list(turns.values()), apply_turn)
    turn.pack(side="left")
    tuning = {}

    def tune(key, value):
        """막대를 멈추면 그때 한 번만 적용한다."""
        dev = selected()
        if dev[key] == value:
            return
        dev[key] = value
        if key in tuning:
            root.after_cancel(tuning[key])

        def apply():
            tuning.pop(key, None)
            save_config()
            target = ctl.targets.get(dev["id"])
            if hasattr(target, "retune"):
                target.retune(key)

        tuning[key] = root.after(600, apply)

    show_fps = slider(monitor_box, "부드러움", 30, 120, 60, lambda v: tune("fps", v), 10, "{}fps".format, 62)
    show_mbps = slider(monitor_box, "화질", 0, 100, 0, lambda v: tune("mbps", v), 5, lambda v: f"{v}Mbps" if v else "자동", 62)
    line = field(monitor_box, "윈도우")
    button(line, "디스플레이 설정 열기", lambda: os.startfile("ms-settings:display")).pack(side="left")

    driver_box = box(extra)

    def do_driver():
        ok = display.install()
        ui_q.put(("toast", "설치 창에서 '예'를 눌러 주세요" if ok else "설치가 취소됐습니다"))

    label(driver_box, "보조 모니터 드라이버가 필요합니다 (PC마다 한 번)", WARN, SMALL).pack(anchor="w", pady=(8, 4))
    button(driver_box, "드라이버 설치 (관리자 승인)", do_driver, primary=True).pack(anchor="w")

    # ---- 무선 디버깅
    debug_box = box(extra)
    line = field(debug_box, "기기")
    found_devices = {}      # 메뉴 글자 -> (시리얼, 모델)
    AUTO = "자동 (연결된 첫 기기)"

    def pick_device(text):
        serial, model = found_devices.get(text, ("", ""))
        dev = selected()
        used = next((d for d in CFG["devices"] if d is not dev and serial and d["mode"] == "debug" and d["serial"] == serial), None)
        if used:
            ui_q.put(("toast", f"'{title(used)}' 이(가) 이미 쓰는 기기입니다"))
            show_device()
            return
        dev["serial"] = serial
        if serial:
            dev["name"] = model
        save_config()
        ctl.start(dev["id"])
        show_device()

    chosen = picker(line, 230, pick_device)
    chosen.pack(side="left")

    def refresh_devices():
        def fill(found):
            found_devices.clear()
            found_devices.update({f"{model} ({serial})": (serial, model) for _, model, serial in found})
            chosen.configure(values=[AUTO, *found_devices])

        def work():
            found = devices()
            ui_q.put(("call", lambda: fill(found)))

        background(work)

    icon_button(line, "refresh", "새로고침", refresh_devices).pack(side="left", padx=4)
    label(debug_box, "새 기기 페어링", font=BOLD, anchor="w").pack(fill="x", pady=(14, 0))
    label(debug_box, "태블릿의 개발자 옵션 > 무선 디버깅 > 페어링 코드로 기기 페어링", MUTED, SMALL, anchor="w").pack(fill="x", pady=(0, 4))
    address = entry(field(debug_box, "IP:포트"), 230, "192.168.0.10:37000")
    address.pack(side="left")
    line = field(debug_box, "코드")
    adb_code = entry(line, 130, "6자리 코드")
    adb_code.pack(side="left")

    def do_adb_pair():
        a, c = address.get().strip(), adb_code.get().strip()
        if a and c:
            background(lambda: "페어링 성공" if "Successfully" in adb("pair", a, c, timeout=40) else "페어링 실패: 주소와 코드를 확인하세요")

    button(line, "페어링", do_adb_pair, primary=True).pack(side="left", padx=8)

    # ---- 커서 모양 (접근성 방식: 태블릿 앱이 직접 그리는 커서)
    cursor_box = box(extra)
    cursor_head = box(cursor_box)
    cursor_head.pack(fill="x", pady=(10, 2))
    cursor_names = box(cursor_head)
    cursor_names.pack(side="left", anchor="s")
    label(cursor_names, "커서", font=BOLD).pack(anchor="w")
    label(cursor_names, "모든 기기에 똑같이 적용됩니다", MUTED, SMALL).pack(anchor="w")
    preview_card = ctk.CTkFrame(cursor_head, width=84, height=84, corner_radius=16, fg_color="#5c6370")
    preview_card.pack(side="right")
    preview_card.pack_propagate(False)
    preview = label(preview_card, height=72, width=72)
    preview.pack(expand=True)
    cursor_save = [None]
    swatches = {}

    def paint_cursor():
        image = draw_cursor(144)
        preview.configure(image=ctk.CTkImage(image, size=(72, 72)))
        for color, swatch in swatches.items():
            swatch.configure(border_color=ACCENT if color == CFG["cursor_color"] else PANEL)

    def set_cursor(key, value):
        if CFG[key] == value:
            return
        CFG[key] = value
        paint_cursor()
        if cursor_save[0]:
            root.after_cancel(cursor_save[0])
        cursor_save[0] = root.after(500, save_config)
        for target in list(ctl.targets.values()):
            if hasattr(target, "style"):
                target.style()

    shape = segment(field(cursor_box, "모양"), list(SHAPES), lambda v: set_cursor("cursor_shape", SHAPES[v]))
    shape.set(next(k for k, v in SHAPES.items() if v == CFG["cursor_shape"]))
    shape.pack(side="left")

    slider(cursor_box, "크기", 50, 300, CFG["cursor_size"], lambda v: set_cursor("cursor_size", v))
    slider(cursor_box, "투명도", 0, 80, 100 - CFG["cursor_alpha"], lambda v: set_cursor("cursor_alpha", 100 - v))
    line = field(cursor_box, "색상")
    for color in COLORS:
        swatches[color] = ctk.CTkButton(line, text="", width=26, height=26, corner_radius=13, fg_color=color, hover_color=color,
                                        border_width=3, border_color=PANEL, command=lambda c=color: set_cursor("cursor_color", c))
        swatches[color].pack(side="left", padx=1)

    def pick_color():
        picked = colorchooser.askcolor(CFG["cursor_color"], parent=root, title="커서 색상")[1]
        if picked:
            set_cursor("cursor_color", picked)

    button(line, "직접", pick_color, width=52, height=28, corner_radius=14).pack(side="left", padx=(6, 0))
    paint_cursor()

    def show_device():
        """고른 태블릿의 설정을 화면 전체에 반영한다."""
        dev = selected()
        kind = dev["mode"]
        heading.configure(text=title(dev))
        fill_entry(alias, dev["alias"])
        fill_entry(code, "")
        fill_entry(host, dev["host"])
        modes.set(MODE_NAMES[kind])
        about.configure(text=next(text for key, _, text in MODES if key == kind))
        pair_hint.configure(text="바꿀 때만 입력" if dev["token"] else "태블릿 앱에 표시됨")
        for w in (speed_box, size_box, monitor_box, pair_box, driver_box, debug_box, cursor_box):
            w.pack_forget()
        if kind != "monitor":
            show_speed(dev["speed"])
            speed_box.pack(fill="x")
            fill_sizes()
            size_box.pack(fill="x")
        if kind == "debug":
            chosen.set(f"{dev['name']} ({dev['serial']})" if dev["serial"] else AUTO)
            debug_box.pack(fill="x")
            refresh_devices()
        else:
            pair_box.pack(fill="x")
        if kind == "access":
            cursor_box.pack(fill="x")
        if kind == "monitor":
            fill_sizes()
            size_box.pack(fill="x")
            turn.set(turns[dev["turn"]])
            show_fps(dev["fps"])
            show_mbps(dev["mbps"])
            monitor_box.pack(fill="x")
            if not display.installed():
                driver_box.pack(fill="x")
        paint_rows()
        describe()
        layout.paint()

    # ---------------------------------------------------------------- 오른쪽: 기기 배치
    place = box(right)
    place.pack(fill="both", expand=True, padx=20, pady=16)
    place_head = box(place)
    place_head.pack(fill="x")
    label(place_head, "기기 배치", font=HEAD, height=28).pack(side="left")
    icon_button(place_head, "refresh", "다시 읽기", lambda: layout.reload()).pack(side="right")
    label(place, "태블릿을 끌어서 원하는 모니터 옆에 놓으세요", MUTED, SMALL, anchor="w").pack(fill="x", pady=(2, 10))

    def describe():
        dev = selected()
        if not linked(dev):
            return where.configure(text=f"{title(dev)}: 연결하면 여기에 나옵니다")
        hint = "이 자리에 보조 화면이 붙습니다" if dev["mode"] == "monitor" else "초록 선에서 마우스를 밀면 넘어갑니다"
        host = host_of(dev)
        if host:
            return where.configure(text=f"{title(dev)}: {title(host)} {SIDE_NAMES[dev['side']]}  ·  {title(host)}에서 초록 선을 밀면 넘어갑니다")
        sides = dict.fromkeys([dev["side"], *(d[1] for d in doors(dev, layout.mons))])
        where.configure(text=f"{title(dev)}: {', '.join(SIDE_NAMES[s] for s in sides)}  ·  {hint}")

    def apply_layout(dev):
        ctl.leave()
        save_config()
        describe()
        if dev["mode"] == "monitor":
            restart_monitor()

    def linked(dev):
        """연결을 끊었거나 태블릿이 이 PC 를 쓰지 않으면 배치에서 뺀다. 잠깐 안 잡히는 것은 그대로 둔다."""
        return not dev["off"] and not getattr(ctl.targets.get(dev["id"]), "busy", False)

    scale = ctk.ScalingTracker.get_window_scaling(root)
    layout = Layout(place, apply_layout, select_device, linked,
                    {"bg": PANEL, "field": DEEP, "monitor": "#3b3e45", "line": "#4a4d55", "text": SOFT, "accent": ACCENT,
                     "other": "#33507f", "ok": OK}, font=(family, -round(12 * scale), "bold"),
                    width=round(460 * scale), height=round(340 * scale))
    layout.pack()
    where = label(place, "", SOFT, SMALL, anchor="w")
    where.pack(fill="x", pady=(8, 0))

    # ---- 함께 쓰기
    share_head = box(place)
    share_head.pack(fill="x", pady=(14, 4))
    label(share_head, "함께 쓰기", font=BOLD).pack(side="left")

    def capture():
        target = ctl.targets.get(CFG["selected"])
        if not hasattr(target, "capture") or not healthy(target.status):
            ui_q.put(("toast", "먼저 태블릿을 연결해 주세요"))
            return
        target.capture()

    button(share_head, "태블릿 화면 캡처", capture).pack(side="right")

    def switch(parent, text, key, after=lambda: None):
        def changed():
            CFG[key] = bool(s.get())
            save_config()
            after()

        s = toggle(parent, text, changed)
        if CFG[key]:
            s.select()
        return s

    switch(place, "복사한 글자를 PC와 태블릿이 같이 쓰기", "share_clipboard").pack(anchor="w", pady=3)
    switch(place, "태블릿에서 캡처하면 PC로 가져오기 (조작 중 PrtSc 도 가능)", "share_captures").pack(anchor="w", pady=3)

    def tell_standby(show=False):
        found = [t for t in list(ctl.targets.values()) if hasattr(t, "standby") and t.ready.is_set()]       # 보조 모니터는 빠진다
        for target in found:
            target.standby(show)
        if show and not found:
            ui_q.put(("toast", "먼저 태블릿을 연결해 주세요"))

    line = box(place)
    line.pack(fill="x", pady=3)
    switch(line, "태블릿을 5분 동안 안 쓰면 시계 화면 띄우기", "standby", tell_standby).pack(side="left")
    button(line, "미리 보기", lambda: tell_standby(True), height=26).pack(side="right")

    # ---------------------------------------------------------------- 아래쪽 줄
    def do_install_app():
        """무선 디버깅으로 연결된 기기 중 어디에 깔지 고른다."""
        def install(name):
            if "Success" not in adb("install", "-r", APK, serial=name, timeout=120):
                return "앱 설치 실패"
            adb("shell", "am", "start", "-n", f"{PACKAGE}/.MainActivity", serial=name)
            return "설치 완료. 태블릿에서 접근성을 켜 주세요"

        def ask(found):
            menu = tk.Menu(root, tearoff=0, bg=PANEL, fg=TEXT, activebackground=CHOSEN, activeforeground=TEXT, bd=0,
                           font=(family, -round(12 * scale)))
            for serial, (name, model) in found.items():
                menu.add_command(label=f"{model} ({serial}) 에 설치", command=lambda n=name: background(lambda: install(n)))
            menu.tk_popup(app_button.winfo_rootx(), app_button.winfo_rooty())

        def work():
            found = {serial: (name, model) for name, model, serial in devices()}    # 같은 기기가 두 번 잡혀도 하나로
            if not found:
                return "무선 디버깅으로 연결된 기기가 없습니다"
            ui_q.put(("call", lambda: ask(found)))

        background(work)

    app_button = button(foot, "태블릿에 앱 설치", do_install_app, height=28, corner_radius=14)
    app_button.pack(side="left")
    auto = toggle(foot, "윈도우 시작 시 실행", lambda: set_autostart(bool(auto.get())))
    if autostart_enabled():
        auto.select()
    auto.pack(side="left", padx=14)
    label(foot, "Ctrl+Alt+F12 강제 전환   Ctrl+Alt+End 종료", MUTED, SMALL).pack(side="left")

    def quit_app(keep_adb=False):
        ctl.stop_all()
        root.destroy()

    button(foot, "종료", quit_app, height=28, corner_radius=14, width=52).pack(side="right")

    # ---- 업데이트
    found_update = {}
    update_button = button(foot, "업데이트 확인", lambda: check_update(True), height=28, corner_radius=14)
    update_button.pack(side="right", padx=8)
    install_button = button(foot, "설치하고 다시 시작", lambda: install_update(), primary=True, height=28, corner_radius=14)
    update_text = label(foot, "", MUTED, SMALL)
    update_text.pack(side="right")

    def show_update(message, color=MUTED):
        update_text.configure(text=message, text_color=color)

    def check_update(manual=False):
        def work():
            try:
                found, newest_app[0] = updater.check()
            except RuntimeError as e:
                message = str(e)
                if manual:
                    ui_q.put(("call", lambda: show_update(message[:40], WARN)))
                return
            if found:
                ui_q.put(("call", lambda: offer(found)))
            elif manual:
                ui_q.put(("call", lambda: show_update("최신 버전입니다", OK)))

        background(work)

    def offer(found):
        found_update.update(found)
        show_update(f"새 버전 v{found['version']}", OK)
        update_button.pack_forget()
        install_button.pack(side="right", padx=8, before=update_text)

    def install_update():
        show_update("받는 중…")
        install_button.pack_forget()

        def failed(message):
            show_update(message[:40], WARN)
            update_button.pack(side="right", padx=8, before=update_text)

        def work():
            try:
                folder = updater.download(found_update)
            except (RuntimeError, OSError) as e:
                message = f"받기 실패: {e}"
                ui_q.put(("call", lambda: failed(message)))
                return

            def finish():
                try:
                    updater.apply_and_restart(folder)
                except (RuntimeError, OSError) as e:
                    failed(str(e))
                    return
                quit_app(keep_adb=True)

            ui_q.put(("call", finish))

        background(work)

    def periodic():
        check_update()
        root.after(30 * 60 * 1000, periodic)

    root.protocol("WM_DELETE_WINDOW", root.iconify)

    # ---------------------------------------------------------------- 알림
    def overlay(text, w, h):
        """오른쪽 위에 잠깐 뜨는, 모서리가 둥근 알림"""
        win = tk.Toplevel(root, bg="#010203")
        win.overrideredirect(True)
        win.attributes("-topmost", True, "-transparentcolor", "#010203")
        w, h = round(w * scale), round(h * scale)
        win.geometry(f"{w}x{h}+{root.winfo_screenwidth() - w - 20}+40")
        frame = ctk.CTkFrame(win, corner_radius=16, fg_color=PANEL, border_width=1, border_color=ACCENT, bg_color="#010203")
        frame.pack(fill="both", expand=True)
        label(frame, text, font=BOLD, wraplength=340).pack(expand=True, padx=16, pady=8)
        return win

    wins = {}

    def close(name):
        win = wins.pop(name, None)
        if win and win.winfo_exists():
            win.destroy()

    def paint_status():
        for dev in CFG["devices"]:
            target = ctl.targets.get(dev["id"])
            text = target.status if target else "연결을 끊었습니다. '연결'을 누르면 다시 잇습니다" if dev["off"] else ""
            busy = getattr(target, "busy", False)
            if busy and dev["mode"] == "debug":
                text = target.fx.status
            using = ctl.remote and ctl.active == dev["id"]      # 마우스가 지금 이 태블릿에 있다
            now = (dev["name"], text, dev["tablet_size"], dev["off"], busy, using, app_old(dev))
            if dev["id"] not in row_parts or seen.get(dev["id"]) == now:
                continue
            renamed = dev["id"] in seen and seen[dev["id"]][0] != dev["name"]
            if renamed:             # 연결되면서 모델 이름을 알아냈다
                show_device()
                return
            seen[dev["id"]] = now
            good = healthy(text)
            _, mark, _, kind = row_parts[dev["id"]]
            mark.configure(text_color=MUTED if dev["off"] or busy else ACCENT if using else OK if good else WARN)
            kind.configure(text="제어 중" if using else "앱 업데이트 필요" if app_old(dev) else kind_text(dev),
                           text_color=ACCENT if using else WARN if app_old(dev) else MUTED)
            if dev["id"] == CFG["selected"]:
                link.configure(text="연결" if dev["off"] or busy else "연결 끊기")
                if dev["off"] or busy:
                    pill.configure(text="끊김", text_color=MUTED, fg_color=DEEP)
                elif using:
                    pill.configure(text="제어 중", text_color="white", fg_color=ACCENT)
                else:
                    pill.configure(text="연결됨" if good else "대기 중", text_color=OK if good else WARN, fg_color=OK_BG if good else WARN_BG)
                detail.configure(text="PC로 돌아오기: 태블릿 끝으로 밀기 또는 Ctrl+Alt+F12" if using else text)
                if app_old(dev):
                    app_line.configure(text=app_notice(dev))
                    app_line.pack(fill="x", pady=(0, 8), after=detail)
                else:
                    app_line.pack_forget()
                if dev["mode"] == "monitor":
                    fill_sizes()
                    if display.installed():
                        driver_box.pack_forget()

    ticks = [0]

    def poll():
        """한 번 잘못돼도 알림과 상태 표시가 멈추지 않게 한다."""
        again = True
        try:
            again = handle_queue()
        except tk.TclError as e:
            log.info("화면: %s", e)
        except Exception:
            log.exception("화면")
        if again is not False:
            try:
                root.after(30, poll)
            except tk.TclError:         # 창이 닫혔다
                pass

    def handle_queue():
        try:
            while True:
                kind, val = ui_q.get_nowait()
                if kind == "quit":
                    quit_app()
                    return False
                if kind == "call":
                    val()
                    if not root.winfo_exists():
                        return False
                elif kind == "remote":
                    root.title(f"{val} 제어 중 - GN Monitor" if val else "GN Monitor")     # 작업 표시줄에서도 보인다
                elif kind == "show":        # 켜져 있는데 아이콘을 또 눌렀다
                    root.deiconify()
                    root.lift()
                    root.focus_force()
                elif kind == "toast":
                    close("toast")
                    wins["toast"] = overlay(val, 380, 52)
                    root.after(3500, lambda w=wins["toast"]: w.winfo_exists() and w.destroy())
        except queue.Empty:
            pass
        paint_status()
        ticks[0] += 1
        if ticks[0] % 25 == 0 and layout.sync():
            save_config()
            describe()
            fill_sizes()            # 접고 펴면 괄호 안의 크기도 바뀐다

    for dev in list(CFG["devices"]):
        ctl.start(dev["id"])
    show_device()
    threading.Thread(target=ctl.hook_thread, daemon=True).start()
    threading.Thread(target=ctl.watch_off, daemon=True).start()
    root.after(30, poll)
    if FROZEN:
        root.after(8000, periodic)
    if "--minimized" in sys.argv:
        root.iconify()

        def lower():            # 창 도구가 시작하면서 창을 아예 숨기거나(작업표시줄에도 없음) 다시 띄우므로 자리 잡은 뒤에 한 번 더 내린다
            if root.state() != "iconic":
                root.iconify()

        for wait in (50, 600):
            root.after(wait, lower)
    root.mainloop()
