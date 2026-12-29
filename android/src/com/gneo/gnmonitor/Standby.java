package com.gneo.gnmonitor;

import android.accessibilityservice.AccessibilityService;
import android.annotation.SuppressLint;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.media.AudioManager;
import android.os.Build;
import android.os.Handler;
import android.os.PowerManager;
import android.os.SystemClock;
import android.text.format.DateFormat;
import android.util.Log;
import android.view.Display;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;

import java.util.Date;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 대기 화면: PC 와 연결된 동안은 화면이 꺼지지 않으므로, 한동안 아무 일도 없으면 검은 바탕에 시계를 띄운다.
 * 손이나 PC 마우스로 만지는 것, 소리가 나는 것, 화면 그림이 움직이는 것이 모두 "쓰는 중"이다.
 * 화면 그림은 아주 작게 줄여 직전 것과 견줘 보기만 하고 어디에도 남기거나 보내지 않는다.
 */
final class Standby {
    private static final int COLUMNS = 48, ROWS = 32;

    private final AgentService service;
    private final Handler main;
    private final WindowManager wm;
    private final ExecutorService work = Executors.newSingleThreadExecutor();
    private final Runnable tick = this::tick;
    private boolean on;
    private boolean asked;              // PC 에서 미리 보기를 눌러 띄운 것. 음악이 나와도 만질 때까지 둔다
    private long wait = 300000, last;
    private View watcher, clock;        // 손이 닿는 것을 알려 주는 1픽셀 창, 시계
    private int[] before;               // 직전 화면
    private int round;                  // 그 사이 꺼졌다 켜졌으면 늦게 온 화면은 버린다

    Standby(AgentService service, Handler main) {
        this.service = service;
        this.main = main;
        wm = service.getSystemService(WindowManager.class);
    }

    void set(boolean on, long seconds) {
        stop();
        if (!on) return;
        this.on = true;
        wait = Math.max(5, seconds) * 1000;
        last = SystemClock.elapsedRealtime();
        watch();
        main.postDelayed(tick, step());
    }

    void stop() {
        on = false;
        round++;
        before = null;
        main.removeCallbacks(tick);
        hide();
        remove(watcher);
        watcher = null;
    }

    void close() {
        stop();
        work.shutdown();
    }

    void preview() {
        if (clock == null) show();
        asked = true;
    }

    /** 누가 쓰고 있다. 시계가 떠 있으면 걷는다. */
    void active() {
        last = SystemClock.elapsedRealtime();
        hide();
    }

    boolean showing() {
        return clock != null;
    }

    private long step() {
        return Math.min(20000, wait / 5);
    }

    private void tick() {
        if (!on) return;
        main.postDelayed(tick, step());
        if (!service.getSystemService(PowerManager.class).isInteractive()) {
            before = null;
            active();
            return;
        }
        if (MonitorActivity.showing() || sounding() && !(asked && clock != null)) {
            active();
            return;
        }
        if (clock != null) return;
        if (Build.VERSION.SDK_INT >= 30) look();
        else decide();
    }

    private void decide() {
        if (on && clock == null && SystemClock.elapsedRealtime() - last >= wait) show();
    }

    private boolean sounding() {
        AudioManager audio = service.getSystemService(AudioManager.class);
        return audio.isMusicActive() || audio.getMode() != AudioManager.MODE_NORMAL;
    }

    /** 화면을 작게 찍어 직전과 견준다. 못 찍는 화면(은행 앱 등)이면 손과 소리만 본다. */
    private void look() {
        int mine = round;
        service.takeScreenshot(Display.DEFAULT_DISPLAY, work, new AccessibilityService.TakeScreenshotCallback() {
            @Override
            public void onSuccess(AccessibilityService.ScreenshotResult r) {
                int[] now = null;
                try {
                    now = shrink(Bitmap.wrapHardwareBuffer(r.getHardwareBuffer(), r.getColorSpace()));
                } catch (RuntimeException | OutOfMemoryError e) {
                    Log.i("gnmonitor", "standby: " + e);
                } finally {
                    r.getHardwareBuffer().close();
                }
                int[] seen = now;
                main.post(() -> {
                    if (mine != round) return;
                    if (seen != null && before != null && moved(before, seen)) last = SystemClock.elapsedRealtime();
                    before = seen;
                    decide();
                });
            }

            @Override
            public void onFailure(int code) {
                main.post(() -> {
                    if (mine == round) decide();
                });
            }
        });
    }

    private static int[] shrink(Bitmap screen) {
        if (screen == null) return null;
        Bitmap plain = screen.copy(Bitmap.Config.ARGB_8888, false);
        // 시계와 알림이 있는 위쪽, 내비게이션이 있는 아래쪽은 빼고 본다
        int cut = plain.getHeight() / 16;
        Bitmap body = Bitmap.createBitmap(plain, 0, cut, plain.getWidth(), plain.getHeight() - cut * 2);
        Bitmap small = Bitmap.createScaledBitmap(body, COLUMNS * 4, ROWS * 4, true);
        int[] dots = new int[COLUMNS * 4 * ROWS * 4], cells = new int[COLUMNS * ROWS];
        small.getPixels(dots, 0, COLUMNS * 4, 0, 0, COLUMNS * 4, ROWS * 4);
        for (int i = 0; i < dots.length; i++) {
            int c = dots[i];
            cells[i / (COLUMNS * 4) / 4 * COLUMNS + i % (COLUMNS * 4) / 4] += Color.red(c) + Color.green(c) * 2 + Color.blue(c);
        }
        small.recycle();
        if (body != plain) body.recycle();
        plain.recycle();
        return cells;
    }

    /** 홈 화면 시계 위젯이나 깜빡이는 커서만큼 작은 변화는 움직임으로 치지 않는다. */
    private static boolean moved(int[] a, int[] b) {
        int changed = 0;
        for (int i = 0; i < a.length; i++) if (Math.abs(a[i] - b[i]) > 64 * 8) changed++;       // 칸마다 16점 x 4 → 밝기 8 단계
        return changed > a.length / 50;
    }

    // ---------------------------------------------------------------- 창
    private static WindowManager.LayoutParams layer(int w, int h, int flags, int format) {
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(w, h, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN | flags, format);
        p.gravity = Gravity.TOP | Gravity.LEFT;
        if (Build.VERSION.SDK_INT >= 30) {
            p.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
            p.setFitInsetsTypes(0);
        } else if (Build.VERSION.SDK_INT >= 28) {
            p.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        return p;
    }

    @SuppressLint("ClickableViewAccessibility")
    private void watch() {
        watcher = new View(service);
        watcher.setOnTouchListener((v, e) -> {
            active();
            return false;
        });
        wm.addView(watcher, layer(1, 1, WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                | WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH, PixelFormat.TRANSLUCENT));
    }

    private void remove(View v) {
        if (v != null && v.isAttachedToWindow()) wm.removeView(v);
    }

    private void hide() {
        View old = clock;
        clock = null;
        asked = false;
        if (old == null) return;
        before = null;
        remove(old);
    }

    @SuppressLint("ClickableViewAccessibility")
    private void show() {
        clock = new Clock(service);
        clock.setOnTouchListener((v, e) -> {
            if (e.getAction() == MotionEvent.ACTION_UP || e.getAction() == MotionEvent.ACTION_CANCEL) active();     // 뗄 때 걷어야 뒤의 앱이 눌리지 않는다
            return true;
        });
        WindowManager.LayoutParams p = layer(-1, -1, WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS, PixelFormat.TRANSLUCENT);
        p.screenBrightness = 0.12f;
        clock.setAlpha(0f);
        wm.addView(clock, p);
        clock.animate().alpha(1f).setDuration(800).start();
    }

    /** 검은 바탕의 시계. 화면에 자국이 남지 않게 1분마다 자리를 조금씩 옮긴다. */
    private static final class Clock extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Runnable next = this::next;

        Clock(Context context) {
            super(context);
            paint.setTextAlign(Paint.Align.CENTER);
            setSystemUiVisibility(SYSTEM_UI_FLAG_FULLSCREEN | SYSTEM_UI_FLAG_HIDE_NAVIGATION | SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }

        private void next() {
            invalidate();
            postDelayed(next, 60000 - System.currentTimeMillis() % 60000 + 20);
        }

        @Override
        protected void onAttachedToWindow() {
            super.onAttachedToWindow();
            next();
        }

        @Override
        protected void onDetachedFromWindow() {
            removeCallbacks(next);
            super.onDetachedFromWindow();
        }

        @Override
        protected void onDraw(Canvas c) {
            c.drawColor(Color.BLACK);
            Date now = new Date();
            long minute = now.getTime() / 60000;
            boolean full = DateFormat.is24HourFormat(getContext());
            float w = getWidth(), h = getHeight(), big = Math.min(w * 0.27f, h * 0.42f);
            float x = w / 2 + (minute % 7 - 3) * w * 0.012f, y = h / 2 + (minute / 7 % 5 - 2) * h * 0.02f;
            paint.setTypeface(Typeface.create("sans-serif-light", Typeface.NORMAL));
            paint.setColor(0xFFE4E6EB);
            paint.setTextSize(big);
            c.drawText(DateFormat.format(full ? "HH:mm" : "h:mm", now).toString(), x, y + big * 0.22f, paint);
            paint.setTypeface(Typeface.create("sans-serif", Typeface.NORMAL));
            paint.setColor(0xFF8E939C);
            paint.setTextSize(big * 0.15f);
            c.drawText(DateFormat.format(full ? "M월 d일 EEEE" : "M월 d일 EEEE  a", now).toString(), x, y + big * 0.56f, paint);
        }
    }
}
