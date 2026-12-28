package com.gneo.gnmonitor;

import android.accessibilityservice.AccessibilityService;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentUris;
import android.database.ContentObserver;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.util.Base64;
import android.util.Log;
import android.view.Display;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** 복사한 글자와 캡처한 그림을 PC 와 주고받는다. */
final class Share {
    private static final String TAG = "gnmonitor";
    private final AgentService service;
    private final Handler main;
    private final ExecutorService work = Executors.newSingleThreadExecutor();
    private final ContentObserver images;
    private final Runnable read = this::read;
    private String last = "";           // 마지막으로 주고받은 글자 (되돌려 보내지 않기 위해)
    private long lastImage = -1;
    private boolean waiting;
    private View reader;
    private long quietUntil;            // PC 에서 받은 글을 넣으면 뜨는 "복사됨" 안내를 새 복사로 착각하지 않게

    Share(AgentService service, Handler main) {
        this.service = service;
        this.main = main;
        images = new ContentObserver(main) {
            @Override
            public void onChange(boolean self) {
                main.removeCallbacks(look);
                main.postDelayed(look, 400);
            }
        };
        service.getContentResolver().registerContentObserver(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, true, images);
        baseline();
    }

    /** 이미 있던 캡처는 보내지 않도록 지금 가장 새것을 기억한다. */
    void baseline() {
        work.execute(() -> lastImage = newest(false));
    }

    void stop() {
        service.getContentResolver().unregisterContentObserver(images);
        main.removeCallbacks(read);
        main.removeCallbacks(look);
        closeReader();
        work.shutdown();
    }

    // ---------------------------------------------------------------- 글자
    private boolean on(String name) {
        return service.getSharedPreferences("agent", 0).getBoolean(name, true);
    }

    void receive(String text) {
        if (!on("shareClip")) return;
        last = text;
        quietUntil = SystemClock.uptimeMillis() + 1500;
        main.removeCallbacks(read);
        service.getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("GN Monitor", text));
    }

    void readSoon() {
        if (!on("shareClip")) return;
        waiting = true;
        main.removeCallbacks(read);
        main.postDelayed(read, 250);
    }

    /** 읽는 창이 초점을 가진 동안에는 글자를 넣을 수 없다. */
    boolean reading() {
        return reader != null;
    }

    /** 붙여넣기가 끝날 때까지 읽기를 미룬다. */
    void putOff() {
        if (!waiting) return;
        main.removeCallbacks(read);
        main.postDelayed(read, 600);
    }

    /** 뒤에 있는 앱은 "복사됨" 소식을 받지 못한다. 복사 버튼이나 복사 안내가 보이면 그때 확인한다. */
    void event(AccessibilityEvent e) {
        if (SystemClock.uptimeMillis() < quietUntil) return;
        if (service.getPackageName().contentEquals(e.getPackageName() == null ? "" : e.getPackageName())) return;
        // 길게 누르면 뜨는 "복사" 메뉴에 반응해 초점을 가져가면 그 메뉴가 닫혀 버린다. 시스템의 복사 안내 창만 본다
        if (e.getEventType() == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED
                && !"com.android.systemui".contentEquals(e.getPackageName() == null ? "" : e.getPackageName())) return;
        String said = (e.getText() + " " + e.getContentDescription() + " " + e.getClassName()).toLowerCase(Locale.ROOT);
        if (said.contains("복사") || said.contains("잘라내기") || said.contains("클립보드") || said.contains("copy")
                || said.contains("copied") || said.contains("clipboard")) readSoon();
    }

    /** 클립보드는 초점을 가진 창만 읽을 수 있어서, 보이지 않는 창이 잠깐 초점을 받아 읽고 사라진다. */
    private void read() {
        waiting = false;
        if (reader != null) return;
        reader = new View(service) {
            @Override
            public void onWindowFocusChanged(boolean focused) {
                if (focused) main.post(() -> {
                    take();
                    closeReader();
                });
            }
        };
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(1, 1, WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                        | WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM, PixelFormat.TRANSLUCENT);
        service.getSystemService(WindowManager.class).addView(reader, p);
        main.postDelayed(this::closeReader, 700);
    }

    private void take() {
        if (reader == null) return;
        try {
            ClipData clip = service.getSystemService(ClipboardManager.class).getPrimaryClip();
            if (clip == null || clip.getItemCount() == 0) return;
            android.os.PersistableBundle extra = clip.getDescription().getExtras();
            if (extra != null && extra.getBoolean("android.content.extra.IS_SENSITIVE")) return;    // 비밀번호 등
            CharSequence c = clip.getItemAt(0).getText();
            String text = c == null ? "" : c.toString();
            if (text.isEmpty() || text.equals(last) || text.length() > 500000) return;
            last = text;
            service.reply(new JSONObject().put("t", "clip").put("s", text).toString());
        } catch (JSONException | SecurityException e) {
            Log.w(TAG, "clip: " + e);
        }
    }

    private void closeReader() {
        if (reader == null) return;
        View old = reader;
        reader = null;
        if (old.isAttachedToWindow()) service.getSystemService(WindowManager.class).removeViewImmediate(old);
        main.postDelayed(service::typeHeld, 80);
    }

    // ---------------------------------------------------------------- 그림
    private final Runnable look = () -> work.execute(() -> newest(true));

    /** 가장 새 캡처의 번호. send 면 아직 보내지 않은 캡처를 보낸다. */
    private long newest(boolean send) {
        String path = Build.VERSION.SDK_INT >= 29 ? MediaStore.Images.Media.RELATIVE_PATH : MediaStore.Images.Media.DATA;
        String[] columns = {MediaStore.Images.Media._ID, MediaStore.Images.Media.DISPLAY_NAME, MediaStore.Images.Media.MIME_TYPE};
        String where = "(" + path + " LIKE '%creenshot%' OR " + MediaStore.Images.Media.DISPLAY_NAME + " LIKE '%creenshot%')"
                + (Build.VERSION.SDK_INT >= 29 ? " AND is_pending=0" : "");
        try (Cursor c = service.getContentResolver().query(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, columns, where, null,
                MediaStore.Images.Media._ID + " DESC")) {
            if (c == null || !c.moveToFirst()) return Math.max(lastImage, 0);
            long id = c.getLong(0);
            if (send && lastImage < 0) lastImage = id;      // 권한이 막 생겼다. 예전 캡처를 보내지 않는다
            if (send && lastImage >= 0 && id > lastImage) {
                lastImage = id;
                if (!on("shareShots")) return id;
                Uri uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id);
                try (InputStream in = service.getContentResolver().openInputStream(uri)) {
                    ByteArrayOutputStream b = new ByteArrayOutputStream();
                    byte[] part = new byte[65536];
                    int n;
                    while (in != null && (n = in.read(part)) > 0 && b.size() < 40000000) b.write(part, 0, n);
                    send(b.toByteArray(), c.getString(1));
                }
            }
            return id;
        } catch (Exception e) {     // 사진 권한이 없음
            Log.i(TAG, "images: " + e);
            return -1;
        }
    }

    private void send(byte[] data, String name) throws JSONException {
        if (data.length == 0) return;
        service.reply(new JSONObject().put("t", "image").put("name", name)
                .put("data", Base64.encodeToString(data, Base64.NO_WRAP)).toString());
    }

    void capture() {
        if (Build.VERSION.SDK_INT < 30) {
            service.reply("{\"t\":\"noshot\"}");
            return;
        }
        service.takeScreenshot(Display.DEFAULT_DISPLAY, work, new AccessibilityService.TakeScreenshotCallback() {
            @Override
            public void onSuccess(AccessibilityService.ScreenshotResult r) {
                main.post(service::flash);      // 찍은 다음이라 그림에는 안 나온다
                try {
                    Bitmap bitmap = Bitmap.wrapHardwareBuffer(r.getHardwareBuffer(), r.getColorSpace());
                    ByteArrayOutputStream b = new ByteArrayOutputStream();
                    if (bitmap != null) bitmap.compress(Bitmap.CompressFormat.PNG, 100, b);
                    r.getHardwareBuffer().close();
                    send(b.toByteArray(), "capture.png");
                } catch (Exception e) {
                    Log.w(TAG, "capture: " + e);
                }
            }

            @Override
            public void onFailure(int code) {
                service.reply("{\"t\":\"noshot\"}");
            }
        });
    }
}
