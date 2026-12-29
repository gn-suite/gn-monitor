package com.gneo.gnmonitor;

import android.app.Activity;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.graphics.Rect;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Gravity;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;

import java.io.DataInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;

import javax.net.ssl.SSLSocket;

/** PC 화면(H.264)을 받아 전체 화면으로 보여 준다. 프레임 = 4바이트 길이 + Annex B 한 장. */
public class MonitorActivity extends Activity implements SurfaceHolder.Callback {
    private static final String TAG = "gnmonitor";

    /** 서비스가 인증을 마친 영상 연결을 여기에 맡긴다. */
    static final class Stream {
        final SSLSocket socket;
        final InputStream in;
        final int width, height;
        final boolean auto;             // 태블릿을 돌리면 PC 화면도 따라 돈다
        volatile boolean leaving;       // 사용자가 화면을 닫아서 PC 에 알리는 중

        Stream(SSLSocket socket, InputStream in, int width, int height, boolean auto) {
            this.auto = auto;
            this.socket = socket;
            this.in = in;
            this.width = width;
            this.height = height;
        }
    }

    private static Stream pending;
    private static MonitorActivity visible;

    static synchronized void offer(Stream s) {
        if (pending != null) close(pending);
        pending = s;
        if (visible != null) visible.runOnUiThread(visible::startIfReady);
    }

    static synchronized boolean showing() {
        return visible != null;
    }

    private static synchronized Stream take() {
        Stream s = pending;
        pending = null;
        return s;
    }

    /** 다른 PC 로 바꾸거나 연결을 끊을 때. 네트워크를 쓰므로 화면 스레드에서 부르지 않는다. */
    static void stopAll() {
        Stream waiting = take();
        if (waiting != null) close(waiting);
        MonitorActivity now;
        synchronized (MonitorActivity.class) {
            now = visible;
        }
        Stream s = now == null ? null : now.current;
        if (s != null) close(s);
    }

    private static void close(Stream s) {
        new Thread(() -> {      // 닫을 때도 네트워크를 쓰므로 화면 스레드에서 하지 않는다
            try {
                s.socket.close();
            } catch (IOException ignored) { }
        }).start();
    }

    private SurfaceView view;
    private FrameLayout root;
    private Surface surface;
    private volatile Stream current;
    private final Runnable settled = this::refolded;
    private boolean waiting;    // 접거나 돌려서 PC 가 새 크기로 다시 이어 주기를 기다리는 중
    private long shown;         // 이 영상을 받기 시작했을 때의 화면 크기

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams lp = getWindow().getAttributes();
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            getWindow().setAttributes(lp);
        }
        root = new FrameLayout(this);
        view = new SurfaceView(this);
        view.getHolder().addCallback(this);
        root.addView(view, new FrameLayout.LayoutParams(-1, -1, Gravity.CENTER));
        // 상태표시줄/내비게이션바가 숨겨진 뒤의 실제 크기에 다시 맞춘다
        root.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> {
            if (r - l != or - ol || b - t != ob - ot) refit();
        });
        setContentView(root);
    }

    @SuppressWarnings("deprecation")
    private void immersive() {
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) immersive();
    }

    @Override
    protected void onStart() {
        super.onStart();
        synchronized (MonitorActivity.class) {
            visible = this;
        }
        AgentService service = AgentService.self;
        if (service != null) service.inUse();
        // 보여 줄 영상 없이 열렸으면 까만 화면만 남으므로 닫는다
        root.postDelayed(this::closeIfIdle, 3000);
    }

    private void closeIfIdle() {
        if (current == null && !waiting) finish();
    }

    @Override
    protected void onStop() {
        synchronized (MonitorActivity.class) {
            if (visible == this) visible = null;
        }
        leaveStream();
        closeIfIdle();      // 남겨 두면 다음에 앱을 열 때 까만 화면이 나온다
        super.onStop();
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        surface = holder.getSurface();
        startIfReady();
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) { }

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        surface = null;
        leaveStream();      // 홈을 누르면 onStop 보다 이것이 먼저 온다
    }

    /** 지금 화면 {가로, 세로} */
    private int[] screen() {
        int w, h;
        if (Build.VERSION.SDK_INT >= 30) {
            Rect r = getWindowManager().getMaximumWindowMetrics().getBounds();
            w = r.width();
            h = r.height();
        } else {
            DisplayMetrics m = new DisplayMetrics();
            getWindowManager().getDefaultDisplay().getRealMetrics(m);
            w = m.widthPixels;
            h = m.heightPixels;
        }
        return new int[]{w, h};
    }

    /** 접거나 펴면 바뀌고, 돌리기만 하면 그대로인 값 */
    private long folded() {
        int[] s = screen();
        return Math.max(s[0], s[1]) * 100000L + Math.min(s[0], s[1]);
    }

    /** 접거나 폈으면, 자동일 때는 돌렸어도 영상만 끊는다. PC 가 새 화면에 맞춰 바로 다시 이어 준다. */
    private boolean refolded() {
        Stream s = current;
        if (s == null) return false;
        int[] now = screen();
        if (folded() == shown && !(s.auto && now[0] >= now[1] != s.width >= s.height)) return false;
        end('R');
        waiting = true;
        root.postDelayed(() -> {
            waiting = false;
            closeIfIdle();
        }, 20000);
        return true;
    }

    @Override
    public void onConfigurationChanged(Configuration c) {
        super.onConfigurationChanged(c);
        root.removeCallbacks(settled);
        root.postDelayed(settled, 500);     // 돌아가는 도중에 여러 번 온다
    }

    /** 사용자가 화면을 벗어났다고 PC 에 알려서, 다시 띄우지 않게 한다. */
    private void leaveStream() {
        if (!refolded()) end('Q');
    }

    private void end(int why) {
        Stream s = current;
        current = null;
        if (s == null) return;
        s.leaving = true;
        new Thread(() -> {
            try {
                s.socket.getOutputStream().write(why);
                s.socket.getOutputStream().flush();
                Thread.sleep(700);      // 바로 닫으면 PC 가 읽기 전에 사라질 수 있다
            } catch (IOException | InterruptedException ignored) { }
            close(s);
        }).start();
    }

    private void stopStream() {
        Stream s = current;
        current = null;
        if (s != null) close(s);
    }

    private void startIfReady() {
        if (surface == null) return;
        Stream s = take();
        if (s == null) return;
        stopStream();
        current = s;
        waiting = false;
        shown = folded();
        // PC 가 고른 가로/세로에 맞춰 화면을 돌린다
        setRequestedOrientation(s.auto ? ActivityInfo.SCREEN_ORIENTATION_FULL_USER : s.width >= s.height
                ? ActivityInfo.SCREEN_ORIENTATION_USER_LANDSCAPE
                : ActivityInfo.SCREEN_ORIENTATION_USER_PORTRAIT);
        fit(s.width, s.height);
        root.removeCallbacks(settled);
        root.postDelayed(settled, 1500);    // 홈 화면은 가로인데 태블릿은 세로로 들고 있었을 수 있다
        Surface target = surface;
        new Thread(() -> decode(s, target), "gnmonitor-video").start();
    }

    /** 화면 비율이 다른 기기에서도 찌그러지지 않게 맞춘다. */
    private int videoWidth, videoHeight;

    private void fit(int w, int h) {
        videoWidth = w;
        videoHeight = h;
        root.post(this::refit);
    }

    private void refit() {
        if (videoWidth == 0) return;
        float scale = Math.min(root.getWidth() / (float) videoWidth, root.getHeight() / (float) videoHeight);
        if (scale <= 0) return;
        int w = Math.round(videoWidth * scale), h = Math.round(videoHeight * scale);
        root.post(() -> view.setLayoutParams(new FrameLayout.LayoutParams(w, h, Gravity.CENTER)));
    }

    /** 이 기기의 디코더가 재생할 수 있는, 비율이 같은 가장 큰 크기 {가로, 세로}. 알 수 없으면 그대로 돌려준다. */
    static int[] playable(int w, int h) {
        MediaCodec codec = null;
        try {
            codec = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
            MediaCodecInfo.VideoCapabilities can = codec.getCodecInfo()
                    .getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).getVideoCapabilities();
            if (can.isSizeSupported(w, h)) return new int[]{w, h};
            float ratio = Math.max(w, h) / (float) Math.min(w, h);
            for (int small = (Math.min(w, h) - 1) / 8 * 8; small >= 240; small -= 8) {
                int big = Math.round(small * ratio / 8) * 8;
                if (w >= h ? can.isSizeSupported(big, small) : can.isSizeSupported(small, big)) {
                    return w >= h ? new int[]{big, small} : new int[]{small, big};
                }
            }
        } catch (Exception e) {
            Log.i(TAG, "decoder: " + e);
        } finally {
            if (codec != null) codec.release();
        }
        return new int[]{w, h};
    }

    private void decode(Stream s, Surface target) {
        MediaCodec codec = null;
        boolean played = false;
        try {
            MediaFormat format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, s.width, s.height);
            format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 4 << 20);
            if (Build.VERSION.SDK_INT >= 30) format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1);
            codec = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
            codec.configure(format, target, null, 0);
            codec.start();
            // 알려 주지 않으면 90Hz 화면에서 45fps 로 나올 수 있다
            if (Build.VERSION.SDK_INT >= 30) target.setFrameRate(60, Surface.FRAME_RATE_COMPATIBILITY_FIXED_SOURCE);
            DataInputStream in = new DataInputStream(s.in);
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            byte[] frame = new byte[1 << 20];
            long pts = 0, begun = 0;
            while (current == s) {
                int length = in.readInt();
                if (length <= 0 || length > (4 << 20)) throw new IOException("bad frame " + length);
                if (length > frame.length) frame = new byte[length];
                in.readFully(frame, 0, length);
                int index;
                while ((index = codec.dequeueInputBuffer(10000)) < 0) {
                    if (current != s) return;
                    played |= drain(codec, info);
                    if (!played) stalled(begun);
                }
                ByteBuffer buffer = codec.getInputBuffer(index);
                buffer.clear();
                buffer.put(frame, 0, length);
                codec.queueInputBuffer(index, 0, length, pts += 16666, 0);
                played |= drain(codec, info);
                if (begun == 0) begun = SystemClock.elapsedRealtime();
                if (!played) stalled(begun);
            }
        } catch (Exception e) {
            Log.i(TAG, "video: " + e);
            if (!played && !(e instanceof IOException) && current == s) {
                end('X');       // 한 장면도 못 보여 줬다. PC 가 같은 크기로 계속 다시 잇지 않게 알린다
                runOnUiThread(this::closeIfIdle);
            }
        } finally {
            if (codec != null) codec.release();
            if (!s.leaving) close(s);
            runOnUiThread(() -> {
                // 새 연결이 오지 않았으면 화면을 닫는다
                if (current == s) {
                    current = null;
                    finish();
                }
            });
        }
    }

    /** 오류도 없이 아무것도 내보내지 않는 디코더가 있다. */
    private static void stalled(long begun) {
        if (begun != 0 && SystemClock.elapsedRealtime() - begun > 8000) throw new IllegalStateException("no picture");
    }

    /** 보여 준 장면이 있으면 true */
    private static boolean drain(MediaCodec codec, MediaCodec.BufferInfo info) {
        boolean any = false;
        int out;
        while ((out = codec.dequeueOutputBuffer(info, 0)) >= 0) {
            codec.releaseOutputBuffer(out, true);
            any = true;
        }
        return any;
    }
}
