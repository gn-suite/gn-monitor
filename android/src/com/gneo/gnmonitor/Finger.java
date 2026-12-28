package com.gneo.gnmonitor;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.os.Handler;
import android.os.SystemClock;
import android.view.ViewConfiguration;

import java.util.ArrayDeque;

/**
 * 가상 손가락 하나. 클릭·끌기와 휠을 이어지는 짧은 제스처로 바꾼다.
 * 움직임이 없는 제스처는 안드로이드가 취소해 버린다. 가만히 누르고 있을 때는 아무것도 보내지 않고 닿은 채로 둔다.
 * 제스처는 한 번에 하나만 보낼 수 있으므로, 보내는 중에 들어온 누름과 뗌은 줄을 세워 하나도 잃지 않는다.
 */
final class Finger {
    private static final int STEP_MS = 12;
    private static final float NOTCH = 170;         // 휠 한 칸에 움직이는 거리
    private static final int REST_MS = 70;          // 마지막으로 움직인 뒤 손가락을 떼기까지. 멈췄다 떼야 관성으로 더 밀리지 않는다

    private final AccessibilityService service;
    private final Handler main;
    private final ArrayDeque<float[]> buttons = new ArrayDeque<>();     // {누름 1 / 뗌 0, x, y}
    private GestureDescription.StrokeDescription stroke;                // 화면에 닿아 있는 획. 없으면 null
    private boolean busy, wheeling, fresh;
    private float atX, atY;             // 손가락이 있는 자리
    private float toX, toY;             // 끌기의 목적지
    private float leftV, leftH;         // 휠로 더 밀어야 할 거리
    private float cursorX, cursorY, startX, startY;
    private int width, height;
    private long lastMove;
    private final Runnable tick = this::tick;

    Finger(AccessibilityService service, Handler main) {
        this.service = service;
        this.main = main;
    }

    void down(float x, float y) {
        buttons.add(new float[]{1, x, y});
        tick();
    }

    void up(float x, float y) {
        buttons.add(new float[]{0, x, y});
        tick();
    }

    void move(float x, float y) {
        toX = x;
        toY = y;
        tick();
    }

    void wheel(float x, float y, float v, float h, int width, int height) {
        // 방향을 바꾸면 남은 거리는 버리고 바로 따라간다
        if (v * leftV < 0) leftV = 0;
        if (h * leftH < 0) leftH = 0;
        leftV += v * NOTCH;
        leftH -= h * NOTCH;
        cursorX = x;
        cursorY = y;
        this.width = width;
        this.height = height;
        tick();
    }

    private void tick() {
        if (busy) return;
        float[] next = buttons.peek();
        if (stroke == null) {
            if (next != null) {
                buttons.poll();
                if (next[0] == 0) {         // 짝이 없는 뗌
                    tick();
                    return;
                }
                wheeling = false;
                toX = next[1];
                toY = next[2];
                touch(next[1], next[2]);
            } else if (leftV != 0 || leftH != 0) {
                wheeling = true;
                // 화면 끝에서는 밀 자리가 없으므로 시작점을 안쪽으로 옮긴다
                float room = Math.min(height, width) * 0.3f;
                float x = cursorX, y = cursorY;
                if (leftV > 0) y = Math.min(y, height - room);
                if (leftV < 0) y = Math.max(y, room);
                if (leftH > 0) x = Math.min(x, width - room);
                if (leftH < 0) x = Math.max(x, room);
                fresh = true;
                startX = cursorX;
                startY = cursorY;
                touch(x, y);
            }
            return;
        }
        if (!wheeling) {
            if (next != null && next[0] == 0) {
                buttons.poll();
                go(next[1], next[2], false);
            } else if (toX != atX || toY != atY) {
                go(toX, toY, true);
            }
            return;
        }
        boolean moved = Math.hypot(cursorX - startX, cursorY - startY) > 60;
        if (next != null || moved) {        // 클릭이 들어왔거나 커서가 다른 곳으로 갔다
            if (next != null) leftV = leftH = 0;
            rest();
            return;
        }
        if (leftV == 0 && leftH == 0) {
            rest();
            return;
        }
        if (fresh) {        // 앱은 처음 조금 움직인 만큼을 버린다. 그만큼 먼저 밀어 두어야 한 칸이 제대로 넘어간다
            fresh = false;
            float slop = ViewConfiguration.get(service).getScaledTouchSlop() + 2;
            go(atX + Math.signum(leftH) * slop, atY + Math.signum(leftV) * slop, true);
            return;
        }
        float dx = part(leftH), dy = part(leftV);
        float nx = atX + dx, ny = atY + dy;
        if (nx < 2 || ny < 2 || nx > width - 3 || ny > height - 3) {    // 끝에 닿았으면 떼고 다시 민다
            go(atX, atY, false);
            return;
        }
        leftH -= dx;
        leftV -= dy;
        go(nx, ny, true);
    }

    /** 완전히 멈춘 뒤에 뗀다. 그전에 할 일이 생기면 tick 이 다시 판단한다. */
    private void rest() {
        long left = lastMove + REST_MS - SystemClock.uptimeMillis();
        main.removeCallbacks(tick);
        if (left > 0) main.postDelayed(tick, left);
        else go(atX, atY, false);
    }

    /** 남은 거리의 일부씩 움직여 부드럽게 멈춘다. */
    private static float part(float left) {
        return Math.abs(left) < 12 ? left : left * 0.4f;
    }

    private void touch(float x, float y) {
        atX = x;
        atY = y;
        Path p = new Path();
        p.moveTo(x, y);
        send(new GestureDescription.StrokeDescription(p, 0, STEP_MS, true));
    }

    private void go(float x, float y, boolean more) {
        Path p = new Path();
        p.moveTo(atX, atY);
        if (x != atX || y != atY) {
            p.lineTo(x, y);
            lastMove = SystemClock.uptimeMillis() + STEP_MS;
        }
        atX = x;
        atY = y;
        send(stroke.continueStroke(p, 0, STEP_MS, more));
    }

    private void send(GestureDescription.StrokeDescription s) {
        busy = true;
        stroke = s;
        boolean sent = service.dispatchGesture(new GestureDescription.Builder().addStroke(s).build(),
                new AccessibilityService.GestureResultCallback() {
                    @Override
                    public void onCompleted(GestureDescription d) {
                        busy = false;
                        if (!s.willContinue()) stroke = null;
                        tick();
                    }

                    @Override
                    public void onCancelled(GestureDescription d) {
                        lost();
                    }
                }, main);
        if (!sent) lost();
    }

    /** 손으로 화면을 만지는 등으로 끊겼다. 다음 클릭부터 새로 시작한다. */
    private void lost() {
        busy = false;
        stroke = null;
        leftV = leftH = 0;
        while (!buttons.isEmpty() && buttons.peek()[0] == 0) buttons.poll();
        if (!buttons.isEmpty()) main.post(this::tick);
    }
}
