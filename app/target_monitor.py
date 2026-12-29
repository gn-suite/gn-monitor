"""보조 모니터 방식: 가상 모니터를 만들고, 그 화면을 H.264 로 태블릿에 보낸다."""
import json
import os
import re
import select
import struct
import subprocess
import threading
import time

import display
from updater import version_tuple
from common import CFG, NO_WINDOW, ROOT, log, save_config, set_screen
from layout import resized_spot, size_of
from target_access import CLOSED_TEXT, AccessTarget, Busy, Closed, Refused, _hello, busy_text, connect

FFMPEG = os.path.join(ROOT, "bin", "ffmpeg.exe")
AUD = b"\x00\x00\x00\x01\x09"
ENCODERS = {
    "h264_nvenc": ["-preset", "p1", "-tune", "ull", "-rc", "cbr", "-zerolatency", "1", "-delay", "0"],
    "h264_qsv": ["-preset", "veryfast", "-async_depth", "1"],
    # 기본 비트레이트 조절은 2분쯤 지나면 바뀐 부분을 뭉갠 채로 보낸다
    "h264_amf": ["-usage", "ultralowlatency", "-quality", "speed", "-rc", "vbr_latency"],
    "libx264": ["-preset", "ultrafast", "-tune", "zerolatency"],
}


def run_ffmpeg(args, timeout=20):
    return subprocess.run([FFMPEG, "-hide_banner"] + args, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)


def pick_encoder():
    """이 PC 에서 실제로 동작하는 첫 번째 인코더."""
    for name in ENCODERS:
        r = run_ffmpeg(["-f", "lavfi", "-i", "color=s=1280x720:r=30", "-frames:v", "5", "-pix_fmt", "nv12",
                        "-c:v", name, "-f", "null", "-"])
        if r.returncode == 0:
            return name
    raise RuntimeError("쓸 수 있는 영상 인코더가 없음")


def ddagrab_index(name, width, height):
    """모니터의 ddagrab 번호. 빠른 캡처를 쓸 수 있다. 이름으로 못 찾으면 크기가 일치하는 화면이 하나뿐일 때만 쓴다."""
    names = display.outputs()
    if name in names:
        return names.index(name)
    sizes = [display.current(d[0]) for d in display.devices() if d[2]]
    if sum(1 for s in sizes if s and s[2:] == (width, height)) != 1:
        return None
    for index in range(len(sizes) + 2):
        r = run_ffmpeg(["-f", "lavfi", "-i", f"ddagrab=output_idx={index}", "-frames:v", "1", "-f", "null", "-"])
        m = re.search(r"Video: wrapped_avframe[^\n]*?, (\d+)x(\d+)", r.stderr.decode("utf-8", "replace"))
        if r.returncode == 0 and m and (int(m.group(1)), int(m.group(2))) == (width, height):
            return index
    return None


def auto_mbps(width, height, fps):
    return max(12, min(40, width * height // 100000)) * max(fps, 60) // 60


def capture_command(rect, encoder, index, fps=60, mbps=0):
    x, y, w, h = rect
    # 그냥 바꾸면 BT.601 이 되는데 태블릿은 BT.709 로 풀어서 색이 틀어진다
    bt709 = "scale=out_color_matrix=bt709:out_range=tv"
    marks = "aud=insert:colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1"
    if index is not None:
        source = ["-f", "lavfi", "-i", f"ddagrab=output_idx={index}:framerate={fps}"]
        if encoder == "h264_nvenc":     # 인코더가 직접 색을 바꾼다
            convert, marks = [], "aud=insert"
        else:
            convert = ["-vf", f"hwdownload,format=bgra,{bt709},format=nv12"]
    else:
        source = ["-f", "gdigrab", "-framerate", str(fps), "-offset_x", str(x), "-offset_y", str(y),
                  "-video_size", f"{w}x{h}", "-draw_mouse", "1", "-i", "desktop"]
        convert = ["-vf", f"{bt709},format={'nv12' if encoder != 'libx264' else 'yuv420p'}", "-r", str(fps)]      # 정해 주지 않으면 같은 장면을 여러 번 보내기도 한다
    mbps = mbps or auto_mbps(w, h, fps)
    rate, room = f"{mbps}M", f"{max(2, mbps // 20)}M"
    return ([FFMPEG, "-hide_banner", "-loglevel", "warning", "-fflags", "nobuffer"] + source + convert +
            ["-c:v", encoder] + ENCODERS[encoder] +
            ["-bf", "0", "-g", str(fps * 2), "-b:v", rate, "-maxrate", rate, "-bufsize", room,
             "-bsf:v", f"h264_metadata={marks}", "-flush_packets", "1", "-f", "h264", "pipe:1"])


class MonitorTarget:
    def __init__(self, dev, on_state, on_edge, code=None):
        self.dev = dev
        self.owner = (dev["id"], id(self))      # 늦게 끝난 옛 연결이 새 연결의 모니터를 끄지 않게 구별한다
        self.on_state = on_state
        self.ready = threading.Event()      # 마우스 넘김은 쓰지 않으므로 켜지지 않는다
        self.stopping = threading.Event()
        self.status = "보조 모니터 준비 중"
        self.busy = False
        self.code = code
        self.process = None
        self.encoder = None
        self.name = None            # 이 태블릿이 쓰는 가상 모니터
        self.placed = None          # 마지막으로 확인한 위치
        self.around = None          # 그때 켜져 있던 모니터들
        self.wants = None           # 연결한 채로 바꿔 달라는 것: "fps" 또는 "mbps"
        self.sent = 0               # 보낸 장면 수
        self.failed = []            # 태블릿이 영상을 재생하지 못했다고 알린 때
        self.side_link = None       # 글자·캡처를 나누는 연결 (화면 연결과 따로)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def capture(self):
        if self.side_link:
            self.side_link.capture()

    def stop(self):
        self.stopping.set()
        if self.side_link:
            self.side_link.stop()
        if self.process:
            self.process.kill()
        self.thread.join(timeout=8)

    def leave(self):
        pass

    def retune(self, what):
        """초당 장면 수(fps)나 비트레이트(mbps)를 바꿨다. 모니터를 껐다 켜지 않고 영상만 다시 만든다."""
        if self.wants != "fps":     # fps 를 바꾸면 비트레이트도 함께 반영된다
            self.wants = what

    def _run(self):
        try:
            while not self.stopping.is_set():
                try:
                    ended = self._session()
                    if ended in ("turned", "retuned"):      # 돌리거나 접고 폈다. 새 화면에 맞춰 바로 다시 켠다
                        self._remember()
                        continue
                    if ended == "unplayable":
                        now = time.monotonic()
                        self.failed = [t for t in self.failed if now - t < 60] + [now]
                        size = "{}x{}".format(*size_of(self.dev))
                        if len(self.failed) >= 3:       # 계속 다시 이으면 화면만 깜빡인다
                            log.info("태블릿이 %s 를 재생하지 못해 멈춤", size)
                            self._detach()
                            self.status = f"이 태블릿에서 재생할 수 없는 해상도입니다 ({size}). 더 작은 해상도를 고르세요"
                            return
                        self.status = "태블릿이 영상을 재생하지 못함, 다시 시도 중"
                    if ended == "closed":
                        self._detach()
                        self.status = "태블릿에서 화면을 닫았습니다"
                        self.dev["off"] = True
                        save_config()
                        return
                except Exception as e:
                    log.info("보조 모니터: %s", e)
                    self.status = f"보조 모니터 끊김, 다시 연결 중 ({e})"
                self.stopping.wait(3)
                self._remember()        # 윈도우에서 옮기면 화면이 끊긴다. 옛 자리로 되돌리지 않게 먼저 읽는다
        finally:
            if self.side_link:          # 화면을 닫았으면 글자와 캡처도 그만 나눈다
                self.side_link.stop()
            self._remember()
            self._detach()

    def _check(self):
        if self.stopping.is_set():
            raise ConnectionError("중지")

    def _detach(self):
        display.release(self.owner)
        self.name = None

    def _remember(self):
        """윈도우 디스플레이 설정에서 옮긴 자리를 기억한다. 그림(기기 배치)도 이 값을 따라간다."""
        attached = [d[0] for d in display.devices() if d[2]]
        if not self.placed or self.name not in attached:
            return
        now = display.current(self.name)
        if not now or list(now[:2]) == self.placed:
            self.around = attached
            return
        self.placed = list(now[:2])
        if attached == self.around:     # 다른 모니터가 켜지거나 꺼져서 밀린 것은 사용자가 옮긴 게 아니다
            self.dev["monitor_pos"] = list(self.placed)
            save_config()
        self.around = attached

    def _playable(self, sock, answer, width, height):
        """고른 해상도와 초당 장면 수가 태블릿의 한도를 넘으면 태블릿이 알려 준 값으로 줄인다. (가로, 세로, 장면 수)"""
        if not answer.get("fit"):       # 1.1.12 이하 앱은 묻지 못한다
            return width, height, min(60, self.dev["fps"])
        upright = self.dev["portrait"]
        reply = _hello(sock, {"fit": [height, width] if upright else [width, height], "fps": self.dev["fps"]})
        fps = max(10, min(self.dev["fps"], int(reply.get("fps", 60))))       # 1.1.14 이하 앱은 60 만 안다
        w, h = (int(reply["h"]), int(reply["w"])) if upright else (int(reply["w"]), int(reply["h"]))
        if (w, h) == (width, height) or not (64 <= w <= width and 64 <= h <= height):
            return width, height, fps
        log.info("태블릿이 %sx%s 를 재생하지 못해 %sx%s 로 줄임", width, height, w, h)
        return w, h, fps

    def _session(self):
        if not display.installed():
            self.status = "보조 모니터 드라이버가 없습니다. '드라이버 설치'를 눌러 주세요 (PC마다 한 번)"
            return
        dev = self.dev
        if not dev["token"] and not self.code:
            self._detach()
            if self.status != CLOSED_TEXT:
                self.status = "태블릿 GN Monitor 앱의 6자리 코드를 입력하세요"
            return
        try:
            found = connect(dev, self.code, video=True)
        except Refused:
            self.code = None
            self.status = "코드가 맞지 않습니다. 다시 입력하세요"
            return
        except Closed:
            self.code, self.status = None, CLOSED_TEXT
            return
        except Busy as e:
            self._detach()
            self.busy, self.status = True, busy_text(str(e))
            return
        if not found:
            self._detach()
            if self.busy:
                return
            self.status = "태블릿 앱을 찾지 못함 (GN Monitor 접근성이 켜져 있나요?)"
            return
        self.busy = False
        self.code = None
        ip, sock, answer = found
        connected = False
        try:
            self._check()
            self.status = "가상 모니터 켜는 중"
            tablet = max(answer["w"], answer["h"]), min(answer["w"], answer["h"])
            display.ensure_count(sum(d["mode"] == "monitor" and not d["off"] for d in CFG["devices"]))
            full = display.best_size(display.virtual_device(), *tablet) or tablet
            if abs(full[0] / full[1] - tablet[0] / tablet[1]) > 0.03 and display.ensure_size(*tablet):
                full = tablet       # 폴드처럼 흔치 않은 비율은 목록에 더해서 꽉 차게 한다
            before = size_of(dev)
            dev["tablet_size"] = list(full)
            if "sw" in answer:
                set_screen(dev, int(answer["sw"]), int(answer["sh"]))
                if dev["turn"] == "auto":
                    dev["portrait"] = answer["sw"] < answer["sh"]
            want_w, want_h = (display.scaled(full, dev["monitor_size"]) if dev["monitor_size"] in display.AUTO
                              else map(int, dev["monitor_size"].split("x")))
            *can, fps = self._playable(sock, answer, want_w, want_h)
            dev["shrunk"] = [want_w, want_h, *can] if can != [want_w, want_h] else None
            want_w, want_h = can
            if dev["monitor_pos"] and size_of(dev) != before:
                dev["monitor_pos"] = list(resized_spot(dev, before))
            save_config()
            hertz = 60 if fps <= 60 else 90 if fps <= 90 else 120       # 막대를 움직일 때마다 드라이버 목록을 늘리지 않게
            if fps > 60 and not display.ensure_size(want_w, want_h, hertz):
                log.info("%sx%s %sfps 를 드라이버에 추가하지 못해 60fps 로 켭니다", want_w, want_h, fps)
                fps = hertz = 60
            if fps <= 60 and (dev["monitor_size"] != "auto" or dev["shrunk"]) and not display.ensure_size(want_w, want_h):
                log.info("해상도 %sx%s 를 드라이버에 추가하지 못해 가장 가까운 것으로 켭니다", want_w, want_h)
            with display.LOCK:
                self._check()
                self.name = display.claim(self.owner)
                rect = self.name and display.attach(self.name, want_w, want_h, dev["side"], dev["portrait"],
                                                    dev["monitor_pos"], dev["edge"], hertz)
            if not rect:
                raise RuntimeError("가상 모니터를 켜지 못함")
            self.placed = dev["monitor_pos"] = list(rect[:2])
            self.around = [d[0] for d in display.devices() if d[2]]
            time.sleep(1.5)
            self._check()
            self.encoder = self.encoder or pick_encoder()
            self._check()
            # ddagrab 은 회전 전 화면을 주므로 세로 모드는 gdigrab 을 쓴다
            index = None if dev["portrait"] else ddagrab_index(self.name, rect[2], rect[3])
            sock.sendall((json.dumps({"w": rect[2], "h": rect[3], "fps": fps, "auto": dev["turn"] == "auto"}) + "\n").encode())
            log.info("보조 모니터 %s %sfps 인코더=%s ddagrab=%s", rect, fps, self.encoder, index)

            def drain_errors(p):
                for text in p.stderr:
                    log.info("ffmpeg: %s", text.decode("utf-8", "replace").rstrip()[:300])

            def film():
                """화면을 찍어 압축하는 프로그램을 (다시) 켠다."""
                if self.process:
                    self.process.kill()
                self.process = subprocess.Popen(capture_command(rect, self.encoder, index, fps, dev["mbps"]), stdin=subprocess.DEVNULL,
                                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
                threading.Thread(target=drain_errors, args=(self.process,), daemon=True).start()

            def describe():
                self.status = f"보조 모니터 켜짐 {rect[2]}x{rect[3]} {fps}fps {dev['mbps'] or auto_mbps(rect[2], rect[3], fps)}Mbps" + (
                    f" (이 태블릿은 {fps}fps 까지 됩니다)" if fps < dev["fps"] else "")

            self.wants = None
            film()
            buffer = bytearray()
            checked = time.monotonic()
            while not self.stopping.is_set():
                if time.monotonic() - checked > 1:
                    checked = time.monotonic()
                    self._remember()
                wants, self.wants = self.wants, None
                if wants == "fps":
                    if version_tuple(dev["app"]) >= (1, 1, 15):
                        sock.sendall(struct.pack(">i", -1))      # 곧 다시 이으니 화면을 닫지 말라고 알린다
                    return "retuned"
                if wants == "mbps":
                    film()
                    buffer.clear()
                    if connected:
                        describe()
                chunk = self.process.stdout.read1(1 << 16)
                if not chunk:
                    raise RuntimeError("화면 캡처가 멈춤")
                buffer += chunk
                if sock.pending() or select.select([sock], [], [], 0)[0]:
                    reply = sock.recv(64)
                    if b"Q" in reply:
                        return "closed"
                    if b"R" in reply:
                        return "turned"
                    if b"X" in reply:
                        return "unplayable"
                    if not reply:
                        raise ConnectionError("태블릿이 연결을 닫음")
                while True:
                    end = buffer.find(AUD, len(AUD))
                    if end < 0:
                        break
                    frame = bytes(buffer[:end])
                    del buffer[:end]
                    sock.sendall(struct.pack(">I", len(frame)) + frame)
                    self.sent += 1
                    if not connected:
                        connected = True
                        describe()
                        self.on_state(True)
                        if not self.side_link and not self.stopping.is_set():
                            self.side_link = AccessTarget(self.dev, lambda ok: None, lambda f: None)
        finally:
            if self.process:
                self.process.kill()
                self.process = None
            sock.close()
            if connected:
                self.on_state(False)
