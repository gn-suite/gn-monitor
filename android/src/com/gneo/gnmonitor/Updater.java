package com.gneo.gnmonitor;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

/** 앱 업데이트: 공개 저장소의 릴리스에서 새 APK 를 찾아 받고, 안드로이드의 설치 창을 띄운다. */
final class Updater {
    private static final String REPO = "gn-suite/gn-monitor", ACTION = "com.gneo.gnmonitor.INSTALLED";
    private static final long EVERY = 10 * 60 * 1000;       // 토큰 없이는 한 인터넷 주소에서 1시간에 60번까지
    private static final int LIMIT = 50 << 20;

    private final Activity activity;
    private final Handler main = new Handler(Looper.getMainLooper());
    private boolean checking, failed, busy, waitingAllow, asked;
    private static long installing;         // 설치를 허락한 때. 화면을 닫았다 다시 열어도 알아야 한다
    private String message = "";

    private final BroadcastReceiver result = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            int code = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (code == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent ask = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                asked = true;
                if (ask != null) activity.startActivity(ask);
                return;
            }
            asked = false;          // 취소 결과가 화면 복귀보다 먼저 오기도 한다
            busy = false;
            installing = 0;
            Log.i("GNMonitor", "update: " + code + " " + intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
            message = code == PackageInstaller.STATUS_SUCCESS || code == PackageInstaller.STATUS_FAILURE_ABORTED ? "" : "설치하지 못했습니다. 다시 누르세요";
        }
    };

    Updater(Activity activity) {
        this.activity = activity;
        IntentFilter filter = new IntentFilter(ACTION);
        if (Build.VERSION.SDK_INT >= 33) activity.registerReceiver(result, filter, Context.RECEIVER_NOT_EXPORTED);
        else activity.registerReceiver(result, filter, "com.gneo.gnmonitor.permission.SELF", null);
    }

    void close() {
        activity.unregisterReceiver(result);
    }

    static String installed(Context c) {
        try {
            return c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return "0";
        }
    }

    static boolean newer(String a, String b) {
        String[] x = a.split("\\."), y = b.split("\\.");
        for (int i = 0; i < Math.max(x.length, y.length); i++) {
            int d = number(x, i) - number(y, i);
            if (d != 0) return d > 0;
        }
        return false;
    }

    private static int number(String[] parts, int i) {
        try {
            return i < parts.length ? Integer.parseInt(parts[i]) : 0;
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    private SharedPreferences prefs() {
        return activity.getSharedPreferences("update", Context.MODE_PRIVATE);
    }

    /** 지금 앱보다 새 버전을 찾아 두었는지 */
    boolean available() {
        return newer(prefs().getString("version", ""), installed(activity));
    }

    /** 버튼에 쓸 글자 */
    String label() {
        String found = prefs().getString("version", "");
        if (!available()) return checking ? "확인하는 중…" : failed ? "확인하지 못했습니다  ·  다시 확인"
                : found.isEmpty() ? "업데이트 확인" : "최신 버전입니다  ·  업데이트 확인";
        return installing() ? "설치 중… 잠시 기다려 주세요" : busy ? "받는 중…" : !message.isEmpty() ? message : "새 버전 v" + found + "  ·  업데이트";
    }

    /** 구글의 설치 검사 때문에 1분 넘게 걸리기도 한다. 결과를 알 수 없으므로 3분이 지나면 다시 누를 수 있게 한다. */
    private static boolean installing() {
        return installing != 0 && SystemClock.elapsedRealtime() - installing < 180000;
    }

    /** 앱 화면이 열린 채로 앱이 바뀌면 접근성이 켜지다 멈추는 기기가 있다 (갤럭시 폴드7). 그래서 설치하는 동안 화면을 닫아 둔다. */
    private void closeScreen() {
        if (activity.isFinishing() || !installing()) return;
        Toast.makeText(activity.getApplicationContext(), "업데이트를 설치하고 있습니다. 1분쯤 걸리고, 끝나면 저절로 다시 연결됩니다", Toast.LENGTH_LONG).show();
        activity.finishAndRemoveTask();
    }

    /** 화면을 열 때 부른다. */
    void resume() {
        if (asked) {
            asked = busy = false;
            installing = SystemClock.elapsedRealtime();
        }
        if (installing()) main.postDelayed(this::closeScreen, 1500);        // 취소했으면 그 사이에 결과가 온다
        if (waitingAllow) {
            waitingAllow = false;
            if (activity.getPackageManager().canRequestPackageInstalls()) install();
        }
        long now = System.currentTimeMillis(), last = prefs().getLong("checked", 0);
        if (now < last || now - last >= EVERY) check();
    }

    /** 버튼을 눌렀을 때: 새 버전이 있으면 설치하고, 없으면 바로 확인한다. */
    void press() {
        if (available()) install();
        else check();
    }

    private void check() {
        if (checking) return;
        checking = true;
        new Thread(() -> {
            boolean ok = false;
            try {
                find();
                ok = true;
            } catch (Exception e) {
                Log.i("GNMonitor", "update check: " + e);
            }
            boolean done = ok;
            main.post(() -> {
                checking = false;
                failed = !done;
            });
        }).start();
    }

    /** APK 는 태블릿 앱이 바뀐 릴리스에만 붙으므로 목록에서 가장 높은 것을 찾는다. */
    private void find() throws Exception {
        JSONArray list = new JSONArray(new String(get("https://api.github.com/repos/" + REPO + "/releases?per_page=50", "application/vnd.github+json"), "UTF-8"));
        String version = "", url = "", digest = "";
        for (int i = 0; i < list.length(); i++) {
            JSONObject release = list.getJSONObject(i);
            if (release.optBoolean("draft") || release.optBoolean("prerelease")) continue;
            String v = release.getString("tag_name").replaceFirst("^v", "");
            JSONArray assets = release.getJSONArray("assets");
            for (int j = 0; j < assets.length(); j++) {
                JSONObject a = assets.getJSONObject(j);
                if (a.getString("name").equals("GNMonitor-" + v + ".apk") && newer(v, version)) {
                    version = v;
                    url = a.getString("browser_download_url");
                    digest = a.optString("digest", "");
                }
            }
        }
        prefs().edit().putString("version", version).putString("url", url).putString("digest", digest)
                .putLong("checked", System.currentTimeMillis()).apply();
    }

    private static byte[] get(String address, String accept) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(address).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        c.setRequestProperty("Accept", accept);
        c.setRequestProperty("User-Agent", "GNMonitor-app");
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] part = new byte[1 << 16];
            for (int n; (n = in.read(part)) > 0; ) {
                out.write(part, 0, n);
                if (out.size() > LIMIT) throw new IOException("too large");
            }
            return out.toByteArray();
        } finally {
            c.disconnect();
        }
    }

    void install() {
        if (busy || installing()) return;
        if (!activity.getPackageManager().canRequestPackageInstalls()) {
            waitingAllow = true;        // 허용하고 돌아오면 이어서 설치한다
            activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + activity.getPackageName())));
            return;
        }
        busy = true;
        message = "";
        String url = prefs().getString("url", ""), digest = prefs().getString("digest", "");
        new Thread(() -> {
            try {
                byte[] apk = get(url, "application/octet-stream");
                StringBuilder sum = new StringBuilder("sha256:");
                for (byte b : MessageDigest.getInstance("SHA-256").digest(apk)) sum.append(String.format("%02x", b & 0xff));
                if (!sum.toString().equals(digest)) throw new IOException("digest");
                commit(apk);
            } catch (Exception e) {
                Log.i("GNMonitor", "update: " + e);
                main.post(() -> {
                    busy = false;
                    message = "받지 못했습니다. 다시 누르세요";
                });
            }
        }).start();
    }

    /** 서명 키가 지금 앱과 다르면 안드로이드가 설치를 거절한다. */
    private void commit(byte[] apk) throws IOException {
        PackageInstaller installer = activity.getPackageManager().getPackageInstaller();
        for (PackageInstaller.SessionInfo old : installer.getMySessions()) installer.abandonSession(old.getSessionId());
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(activity.getPackageName());
        int id = installer.createSession(params);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (OutputStream out = session.openWrite("app", 0, apk.length)) {
                out.write(apk);
                session.fsync(out);
            }
            Intent done = new Intent(ACTION).setPackage(activity.getPackageName());
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
            session.commit(PendingIntent.getBroadcast(activity, id, done, flags).getIntentSender());
        }
    }
}
