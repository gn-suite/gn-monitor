package com.gneo.gnmonitor;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.util.DisplayMetrics;
import android.view.accessibility.AccessibilityNodeInfo;
import android.content.Context;
import android.content.SharedPreferences;
import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Log;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.nio.charset.StandardCharsets;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.spec.ECGenParameterSpec;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLServerSocket;
import javax.net.ssl.SSLSocket;

public class AgentService extends AccessibilityService {
    static volatile boolean running;
    static volatile AgentService self;
    private static final long IDLE_MS = 20000;      // 쓰던 PC 가 이만큼 안 보이면 기다리던 다른 PC 가 쓸 수 있다
    private static final String TAG = "gnmonitor";
    private static final int PORT = 47800;
    private static final int DISCOVERY_PORT = 47801;
    private static final String KEY_ALIAS = "gnmonitor-tls";

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService writer = Executors.newSingleThreadExecutor();
    private final SecureRandom random = new SecureRandom();
    private SSLServerSocket server;
    private DatagramSocket discovery;
    private volatile SSLSocket client;
    private volatile String clientPc = "";     // 지금 연결된 PC
    private volatile long lastSeen = SystemClock.uptimeMillis();
    private int failures;

    // 커서
    private WindowManager wm;
    private View cursor;
    private WindowManager.LayoutParams lp;
    private float x, y;
    private int width = 2000, height = 1200;
    private String home = "top";                                    // PC 와 맞닿은 변. 여기를 밀면 PC 로 돌아간다
    private final java.util.List<String> exits = new java.util.ArrayList<>();       // home 과, 밀면 다른 태블릿으로 넘어가는 변들
    private String pushing = "";
    // 커서 모양 (PC 에서 정해 보낸다)
    private String shape = "arrow";
    private int color = Color.BLACK;
    private float size = 1f, opacity = 1f;
    private float hot;              // 커서 창 왼쪽 위에서 가리키는 점까지
    private boolean previewing;
    private final Runnable previewEnd = () -> {
        previewing = false;
        hideCursor();
    };
    private float pushed;
    private float leavePush = 120;

    private boolean pressed;            // 마우스 왼쪽 버튼을 누르고 있는지
    private Finger finger;
    private Share share;
    private Standby standby;
    private final java.util.ArrayDeque<JSONObject> held = new java.util.ArrayDeque<>();     // 클립보드를 읽는 동안 들어온 글쇠
    private View awake;                 // 연결된 동안 화면이 저절로 꺼지지 않게 하는 보이지 않는 창

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        int type = event.getEventType();
        boolean typed = type == AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED || type == AccessibilityEvent.TYPE_VIEW_SCROLLED;
        if (share != null && client != null && !typed) share.event(event);
        String from = event.getPackageName() == null ? "" : event.getPackageName().toString();
        if (standby != null && (typed || type == AccessibilityEvent.TYPE_VIEW_CLICKED || type == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED)
                && !from.equals(getPackageName()) && !from.equals("com.android.systemui")) standby.active();    // 알람이나 전화 화면이 떠도 시계를 걷는다
    }

    @Override
    public void onInterrupt() { }

    @Override
    protected void onServiceConnected() {
        running = true;
        self = this;
        wm = getSystemService(WindowManager.class);
        finger = new Finger(this, main);
        share = new Share(this, main);
        standby = new Standby(this, main);
        SharedPreferences p = prefs();
        if (!p.contains("code")) newCode();
        new Thread(this::serve, "gnmonitor-server").start();
        new Thread(this::answerDiscovery, "gnmonitor-discovery").start();
    }

    @Override
    public void onDestroy() {
        running = false;
        self = null;
        if (share != null) share.stop();
        if (standby != null) standby.close();
        hideCursor();
        keepAwake(false);
        SSLServerSocket oldServer = server;
        SSLSocket oldClient = client;
        new Thread(() -> {          // 닫을 때도 네트워크를 쓰므로 화면 스레드에서 하지 않는다
            close(oldServer);
            if (discovery != null) discovery.close();
            close(oldClient);
        }).start();
        writer.shutdown();
        timer.shutdown();
        super.onDestroy();
    }

    private static void close(java.io.Closeable c) {
        try {
            if (c != null) c.close();
        } catch (IOException ignored) { }
    }

    private SharedPreferences prefs() {
        return getSharedPreferences("agent", Context.MODE_PRIVATE);
    }

    private void newCode() {
        prefs().edit().putString("code", String.format("%06d", random.nextInt(1000000))).apply();
    }

    // ---------------------------------------------------------------- 네트워크
    private SSLContext tlsContext() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (!ks.containsAlias(KEY_ALIAS)) {
            KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
            g.initialize(new KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_SIGN | KeyProperties.PURPOSE_VERIFY)
                    .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_NONE, KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA384)
                    .build());
            g.generateKeyPair();
        }
        KeyManagerFactory kmf = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        kmf.init(ks, null);
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(kmf.getKeyManagers(), null, null);
        return ctx;
    }

    private final java.util.concurrent.ScheduledExecutorService timer = Executors.newSingleThreadScheduledExecutor();
    private final java.util.Map<String, Integer> waiting = new java.util.HashMap<>();   // 아직 인증하지 않은 접속 (IP 별)
    private volatile byte[] fingerprint = new byte[0];

    private void serve() {
        while (running) {
            try {
                SSLContext tls = tlsContext();
                KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
                ks.load(null);
                fingerprint = MessageDigest.getInstance("SHA-256").digest(ks.getCertificate(KEY_ALIAS).getEncoded());
                server = (SSLServerSocket) tls.getServerSocketFactory().createServerSocket(PORT);
                while (running) {
                    SSLSocket s = (SSLSocket) server.accept();
                    if (enterWaiting(s)) new Thread(() -> session(s), "gnmonitor-session").start();
                    else close(s);
                }
            } catch (Exception e) {
                if (running) Log.e(TAG, "server", e);
            }
            close(server);
            if (running) SystemClock.sleep(1000);       // 와이파이가 바뀌는 등으로 끊겨도 다시 연다
        }
    }

    /** 인증하지 않은 접속이 쌓여 서비스가 멈추지 않게 수를 제한한다. */
    private boolean enterWaiting(SSLSocket s) {
        String ip = s.getInetAddress().getHostAddress();
        synchronized (waiting) {
            int all = 0;
            for (int n : waiting.values()) all += n;
            int mine = waiting.containsKey(ip) ? waiting.get(ip) : 0;
            if (all >= 24 || mine >= 6) return false;
            waiting.put(ip, mine + 1);
            return true;
        }
    }

    private void leaveWaiting(String ip) {
        synchronized (waiting) {
            Integer n = waiting.get(ip);
            if (n == null) return;
            if (n <= 1) waiting.remove(ip);
            else waiting.put(ip, n - 1);
        }
    }

    private void session(SSLSocket s) {
        boolean owner = false;
        boolean video = false;
        String ip = s.getInetAddress().getHostAddress();
        java.util.concurrent.atomic.AtomicBoolean pending = new java.util.concurrent.atomic.AtomicBoolean(true);
        try {
            timer.schedule(() -> {
                if (pending.get()) close(s);
            }, 15, java.util.concurrent.TimeUnit.SECONDS);
            s.setTcpNoDelay(true);
            s.setSoTimeout(15000);
            String first = readRawLine(s.getInputStream());
            if (first == null) return;
            JSONObject hello = new JSONObject(first);
            String[] proof = {null};
            Pcs.Pc pc = hello.has("pair") ? pair(s, hello, proof)
                    : Pcs.find(prefs(), hello.optString("token", ""), hello.optString("pcid", ""), hello.optString("pc", ""));
            if (pc == null) {
                if (hello.has("pair") && !MainActivity.visible) {
                    write(s, "{\"ok\":false,\"closed\":true}");
                    return;
                }
                write(s, "{\"ok\":false}");
                return;
            }
            if (hello.has("off")) {         // PC 에서 연결을 끊어 두었다. true 면 방금 끊었고, false 면 앱에서 다시 연결을 눌렀는지 묻는 것이다
                if (hello.optBoolean("off") && (pc.id.equals(Pcs.using(prefs())) || connected(pc.id))) {
                    choose("");
                    Pcs.left(prefs(), pc.id);
                }
                write(s, new JSONObject().put("ok", false).put("want", pc.id.equals(Pcs.using(prefs()))).toString());
                return;
            }
            if (!allowed(pc, hello.optBoolean("take") || hello.has("pair"))) {
                // 이 답을 모르는 옛 PC 프로그램은 페어링이 풀린 줄 알게 되므로 그냥 끊는다
                if (hello.has("pc")) {
                    write(s, new JSONObject().put("ok", false).put("busy", Pcs.nameOf(prefs(), Pcs.using(prefs()))).toString());
                }
                return;
            }
            pending.set(false);
            leaveWaiting(ip);
            lastSeen = SystemClock.uptimeMillis();
            String token = pc.token;
            if (hello.optBoolean("video")) {
                video(s, token, proof[0]);
                video = true;
                return;
            }
            BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
            close(client);
            client = s;
            clientPc = pc.id;
            owner = true;
            main.post(() -> {
                leave();        // 앞 연결이 남긴 커서나 눌린 버튼을 정리한다
                standby.stop(); // 켤지는 PC 가 바로 알려 준다
                keepAwake(client != null);
            });
            measure();
            write(s, new JSONObject().put("ok", true).put("ver", Updater.installed(this)).put("token", token).put("c", proof[0])
                    .put("sw", width).put("sh", height).toString());
            String line;
            while ((line = readLine(in)) != null) {
                JSONObject msg = new JSONObject(line);
                main.post(() -> handle(msg));
            }
        } catch (Exception | OutOfMemoryError e) {
            Log.i(TAG, "session: " + e);
        } finally {
            if (pending.getAndSet(false)) leaveWaiting(ip);
            if (!video) close(s);
            if (owner && client == s) {
                client = null;
                clientPc = "";
                lastSeen = SystemClock.uptimeMillis();
                main.post(() -> {
                    leave();
                    keepAwake(client != null);
                    if (client == null) standby.stop();
                });
            }
        }
    }

    /** 영상 연결: 내 화면 크기를 알려주고, PC 가 고른 영상 크기를 받은 뒤 화면을 띄운다. */
    private void video(SSLSocket s, String token, String proof) throws Exception {
        s.setSoTimeout(30000);
        measure();
        write(s, new JSONObject().put("ok", true).put("ver", Updater.installed(this)).put("token", token).put("c", proof)
                .put("w", Math.max(width, height)).put("h", Math.min(width, height)).put("sw", width).put("sh", height).put("fit", true).toString());
        JSONObject size;
        while (true) {
            String line = readRawLine(s.getInputStream());
            if (line == null) throw new IOException("closed");
            size = new JSONObject(line);
            if (!size.has("fit")) break;
            // PC 가 모니터를 켜기 전에 이 크기를 재생할 수 있는지 물어본다
            int[] can = MonitorActivity.playable(size.getJSONArray("fit").getInt(0), size.getJSONArray("fit").getInt(1));
            write(s, new JSONObject().put("w", can[0]).put("h", can[1])
                    .put("fps", MonitorActivity.fluent(this, can[0], can[1], size.optInt("fps", 60))).toString());
        }
        int w = size.getInt("w"), h = size.getInt("h");
        if (w < 64 || h < 64 || w > 7680 || h > 4320) throw new IOException("bad size");
        s.setSoTimeout(10000);
        MonitorActivity.offer(new MonitorActivity.Stream(s, s.getInputStream(), w, h, Math.max(10, Math.min(240, size.optInt("fps", 60))), size.optBoolean("auto")));
        main.post(() -> {
            wake();
            startActivity(new Intent(this, MonitorActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        });
    }
    /** 버퍼를 쓰지 않고 첫 줄만 읽는다 (뒤에 오는 영상 데이터를 삼키지 않도록). */
    private static String readRawLine(java.io.InputStream in) throws IOException {
        java.io.ByteArrayOutputStream b = new java.io.ByteArrayOutputStream();
        int c;
        while ((c = in.read()) != -1) {
            if (c == 10) return new String(b.toByteArray(), StandardCharsets.UTF_8);
            b.write(c);
            if (b.size() > 8192) throw new IOException("line too long");
        }
        return null;
    }

    /** 인증한 뒤의 명령 한 줄. 복사한 긴 글도 들어온다. */
    private static String readLine(BufferedReader in) throws IOException {
        StringBuilder b = new StringBuilder();
        int c;
        while ((c = in.read()) != -1) {
            if (c == '\n') return b.toString();
            b.append((char) c);
            if (b.length() > 4000000) throw new IOException("line too long");
        }
        return null;
    }

    private long pairLockedUntil;

    /** 새 PC 를 6자리 코드로 받아들인다. 앱 화면을 열어 둔 동안만 되고, 코드 자체는 주고받지 않는다. */
    private Pcs.Pc pair(SSLSocket s, JSONObject hello, String[] proof) throws Exception {
        if (!MainActivity.visible) return null;
        synchronized (this) {
            if (SystemClock.uptimeMillis() < pairLockedUntil) return null;
        }
        String id = hello.optString("pcid", ""), name = hello.optString("pc", "");
        if (id.isEmpty() || id.length() > 64 || name.length() > 64) return null;
        Pairing p = new Pairing(prefs().getString("code", ""), new java.math.BigInteger(hello.getString("pair"), 16), fingerprint, id, random);
        write(s, new JSONObject().put("b", p.b.toString(16)).toString());
        String line = readRawLine(s.getInputStream());
        if (line == null) return null;
        boolean right = same(p.fromPc, new JSONObject(line).optString("c", ""));
        synchronized (this) {
            // 기다리는 사이에 잠겼을 수 있다. 여러 접속으로 한꺼번에 찍어 보는 것을 막는다
            if (SystemClock.uptimeMillis() < pairLockedUntil) return null;
            if (!right) {
                if (++failures >= 5) {
                    failures = 0;
                    newCode();
                    pairLockedUntil = SystemClock.uptimeMillis() + 60000;
                }
                return null;
            }
            failures = 0;
            newCode();
        }
        byte[] raw = new byte[32];
        random.nextBytes(raw);
        StringBuilder hex = new StringBuilder();
        for (byte v : raw) hex.append(String.format("%02x", v & 0xff));
        proof[0] = p.toPc;
        return Pcs.add(prefs(), id, name, hex.toString());
    }

    /** 이 PC 가 지금 이 기기를 써도 되는지. take 는 사용자가 PC 에서 직접 연결을 눌렀거나 새로 페어링했다는 뜻이다. */
    private synchronized boolean allowed(Pcs.Pc pc, boolean take) {
        String using = Pcs.using(prefs());
        if (pc.id.equals(using)) return true;
        boolean idle = !using.isEmpty() && client == null && SystemClock.uptimeMillis() - lastSeen > IDLE_MS;
        if (!take && !idle && Pcs.left(prefs()).isEmpty()) return false;
        choose(pc.id);
        return true;
    }

    // ---- 앱 화면이 부르는 함수
    boolean connected(String id) {
        return client != null && clientPc.equals(id);
    }

    /** 이 PC 와 쓴다. 빈 값이면 아무 PC 도 쓰지 못하게 끊어 둔다. */
    void choose(String id) {
        Pcs.use(prefs(), id);
        lastSeen = SystemClock.uptimeMillis();
        if (!connected(id)) {
            SSLSocket old = client;
            String now = Pcs.nameOf(prefs(), id);
            new Thread(() -> {
                try {       // 끊긴 까닭을 알려 줘야 PC 도 바로 끊김으로 보여 준다
                    if (old != null) write(old, new JSONObject().put("t", "off").put("to", now).toString());
                } catch (Exception ignored) { }
                close(old);
                MonitorActivity.stopAll();
            }).start();
        }
    }

    void forget(String id) {
        boolean now = connected(id) || id.equals(Pcs.using(prefs()));
        Pcs.remove(prefs(), id);
        if (now) choose(Pcs.using(prefs()));
    }

    void photosAllowed() {
        share.baseline();
    }

    void inUse() {
        if (standby != null) standby.active();
    }

    void settingsChanged() {
        keepAwake(client != null);
    }

    private static boolean same(String a, String b) {
        return MessageDigest.isEqual(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8));
    }

    private void write(SSLSocket s, String line) throws IOException {
        OutputStream out = s.getOutputStream();
        synchronized (s) {
            out.write((line + "\n").getBytes(StandardCharsets.UTF_8));
            out.flush();
        }
    }

    void reply(String line) {
        SSLSocket s = client;
        if (s == null || writer.isShutdown()) return;
        writer.execute(() -> {
            try {
                write(s, line);
            } catch (IOException e) {
                close(s);
            }
        });
    }

    private void answerDiscovery() {
        while (running) {
            try {
                discovery = new DatagramSocket(DISCOVERY_PORT);
                byte[] buf = new byte[64];
                while (running) {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    discovery.receive(p);
                    if (new String(p.getData(), 0, p.getLength(), StandardCharsets.UTF_8).equals("TABMOUSE?")) {
                        byte[] ans = ("TABMOUSE!" + Build.MODEL).getBytes(StandardCharsets.UTF_8);
                        discovery.send(new DatagramPacket(ans, ans.length, p.getAddress(), p.getPort()));
                    }
                }
            } catch (IOException e) {
                if (running) Log.i(TAG, "discovery: " + e);
            }
            if (discovery != null) discovery.close();
            if (running) SystemClock.sleep(1000);
        }
    }

    /** 태블릿을 돌리면 화면 크기가 바뀐다. */
    @Override
    public void onConfigurationChanged(android.content.res.Configuration c) {
        super.onConfigurationChanged(c);
        measure();
        reply("{\"t\":\"screen\",\"w\":" + width + ",\"h\":" + height + "}");      // PC 의 배치 그림도 따라 바뀐다
        if (cursor == null) return;
        clamp();
        place();
    }

    // ---------------------------------------------------------------- 명령
    private void handle(JSONObject m) {
        try {
            String kind = m.getString("t");
            if (!kind.equals("ping") && !kind.equals("standby") && !kind.equals("clip") && !kind.equals("leave")) {
                boolean covered = standby.showing();
                standby.active();
                if (covered && kind.equals("shot")) {       // 시계가 걷힌 다음에 찍는다
                    main.postDelayed(share::capture, 300);
                    return;
                }
            }
            switch (kind) {
                case "standby":     // 한동안 안 쓰면 시계를 띄울지
                    if (m.optBoolean("show")) standby.preview();
                    else standby.set(m.optBoolean("on"), m.optLong("sec", 300));
                    break;
                case "enter":
                    enter(m.getString("side"), (float) m.optDouble("f", 0.5), (float) m.optDouble("push", 120),
                            m.optString("at", ""), m.optJSONArray("exits"));
                    break;
                case "leave":
                    leave();
                    break;
                case "cursor":
                    style(m);
                    break;
                case "fx":  // 무선 디버깅 방식: 커서가 드나드는 자리에 파문만 그린다
                    hideKeyboard(m.optBoolean("in"));
                    measure();
                    ripple((float) m.getDouble("x") * width, (float) m.getDouble("y") * height, m.optBoolean("in"));
                    break;
                case "m":
                    move((float) m.getDouble("x"), (float) m.getDouble("y"));
                    break;
                case "b":
                    button(m.getInt("b"), m.getBoolean("d"));
                    break;
                case "w":
                    if (cursor != null) finger.wheel(x, y, (float) m.optDouble("v", 0), (float) m.optDouble("h", 0), width, height);
                    break;
                case "clip":    // PC 에서 복사한 글자
                    share.receive(m.optString("s", ""));
                    break;
                case "shot":    // 지금 화면을 PC 로
                    share.capture();
                    break;
                case "flash":
                    flash();
                    break;
                case "text":
                    if (hold(m)) break;
                    text(m.optInt("del", 0), m.optString("s", ""));
                    break;
                case "key":
                    if (hold(m)) break;
                    key(m.getInt("code"), m.optInt("meta", 0));
                    break;
                case "ping":
                    reply("{\"t\":\"pong\"}");
                    break;
                default:
                    break;
            }
        } catch (Exception e) {
            Log.w(TAG, "handle: " + e);
        }
    }

    private boolean typing;

    private boolean hold(JSONObject m) {
        if (typing || (held.isEmpty() && !share.reading())) return false;
        held.add(m);
        return true;
    }

    /** 미뤄 둔 글쇠를 들어온 순서대로 넣는다. */
    void typeHeld() {
        if (share.reading()) return;
        typing = true;
        while (!held.isEmpty()) handle(held.poll());
        typing = false;
    }

    private void measure() {
        if (Build.VERSION.SDK_INT >= 30) {
            Rect r = wm.getMaximumWindowMetrics().getBounds();
            width = r.width();
            height = r.height();
        } else {
            DisplayMetrics m = new DisplayMetrics();
            wm.getDefaultDisplay().getRealMetrics(m);
            width = m.widthPixels;
            height = m.heightPixels;
        }
    }

    @SuppressWarnings("deprecation")
    private void wake() {
        PowerManager pm = getSystemService(PowerManager.class);
        pm.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK | PowerManager.ACQUIRE_CAUSES_WAKEUP, "gnmonitor:wake")
                .acquire(3000);
    }

    private void enter(String side, float fraction, float push, String at, org.json.JSONArray others) {
        measure();
        wake();
        hideKeyboard(true);
        home = side.equals("top") ? "bottom" : side.equals("left") ? "right" : side.equals("right") ? "left" : "top";
        exits.clear();
        exits.add(home);
        for (int i = 0; others != null && i < others.length(); i++) exits.add(others.optString(i));
        leavePush = push;
        pushed = 0;
        switch (at.isEmpty() ? home : at) {
            case "bottom": x = fraction * width; y = height - 2; break;
            case "right": x = width - 2; y = fraction * height; break;
            case "left": x = 1; y = fraction * height; break;
            default: x = fraction * width; y = 1; break;
        }
        clamp();
        main.removeCallbacks(previewEnd);
        previewing = false;
        showCursor();
    }

    /** 마우스가 이 화면에 있는 동안은 PC 키보드로 치므로 화면 키보드를 띄우지 않는다. */
    private void hideKeyboard(boolean hide) {
        getSoftKeyboardController().setShowMode(hide ? SHOW_MODE_HIDDEN : SHOW_MODE_AUTO);
    }

    private void keepAwake(boolean on) {
        on = on && prefs().getBoolean("keepAwake", true);
        if (on == (awake != null)) return;
        if (!on) {
            wm.removeView(awake);
            awake = null;
            return;
        }
        awake = new View(this);
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(1, 1,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON, PixelFormat.TRANSLUCENT);
        p.gravity = Gravity.TOP | Gravity.LEFT;
        wm.addView(awake, p);
    }

    private void leave() {
        hideKeyboard(false);
        if (pressed) finger.up(x, y);
        pressed = false;
        main.removeCallbacks(previewEnd);
        previewing = false;
        hideCursor();
    }

    private void clamp() {
        x = Math.max(0, Math.min(width - 1, x));
        y = Math.max(0, Math.min(height - 1, y));
    }

    /** (x, y) 가 그 변 바깥으로 나간 거리 */
    private float beyond(String edge, float x, float y) {
        switch (edge) {
            case "top": return -y;
            case "bottom": return y - (height - 1);
            case "left": return -x;
            case "right": return x - (width - 1);
            default: return 0;
        }
    }

    private void move(float dx, float dy) {
        if (cursor == null) return;
        float nx = x + dx, ny = y + dy;
        float over = 0;
        for (String edge : exits) {
            float o = beyond(edge, nx, ny);
            if (o <= over) continue;
            over = o;
            if (!edge.equals(pushing)) pushed = 0;
            pushing = edge;
        }
        boolean inward = pushing.equals("top") ? dy > 0 : pushing.equals("bottom") ? dy < 0 : pushing.equals("left") ? dx > 0 : dx < 0;
        x = nx;
        y = ny;
        clamp();
        place();
        if (pressed) finger.move(x, y);
        wm.updateViewLayout(cursor, lp);
        if (over > 0 && !pressed) {
            pushed += over;
            if (pushed >= leavePush) {
                pushed = 0;
                float f = pushing.equals("left") || pushing.equals("right") ? y / height : x / width;
                reply("{\"t\":\"edge\",\"f\":" + f + (pushing.equals(home) ? "}" : ",\"to\":\"" + pushing + "\"}"));
            }
        } else if (inward) {
            pushed = 0;
        }
    }

    private void button(int b, boolean down) {
        if (b == 2) {
            if (down) performGlobalAction(GLOBAL_ACTION_BACK);
        } else if (b == 4) {
            if (down) performGlobalAction(GLOBAL_ACTION_HOME);
        } else if (b == 1) {
            pressed = down;
            if (down) finger.down(x, y);
            else finger.up(x, y);
        }
    }

    private void text(int delete, String s) {
        if (Build.VERSION.SDK_INT >= 33) Ime33.text(this, delete, s);
        else editFocused(delete, s);
    }

    private void key(int code, int meta) {
        if ((meta & KeyEvent.META_CTRL_ON) != 0 && (meta & (KeyEvent.META_ALT_ON | KeyEvent.META_SHIFT_ON)) == 0 && edit(code)) return;
        if (code == KeyEvent.KEYCODE_ESCAPE) {
            performGlobalAction(GLOBAL_ACTION_BACK);
        } else if (Build.VERSION.SDK_INT >= 33) {
            Ime33.key(this, code, meta);
        } else if (code == KeyEvent.KEYCODE_DEL) {
            editFocused(1, "");
        } else if (code == KeyEvent.KEYCODE_ENTER) {
            AccessibilityNodeInfo node = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (node == null) return;
            if (Build.VERSION.SDK_INT >= 30 && node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId())) return;
            editFocused(0, "\n");
        }
    }

    /** Ctrl+C / X / V / A */
    private boolean edit(int code) {
        int menu, action;
        switch (code) {
            case KeyEvent.KEYCODE_C: menu = android.R.id.copy; action = AccessibilityNodeInfo.ACTION_COPY; break;
            case KeyEvent.KEYCODE_X: menu = android.R.id.cut; action = AccessibilityNodeInfo.ACTION_CUT; break;
            case KeyEvent.KEYCODE_V: menu = android.R.id.paste; action = AccessibilityNodeInfo.ACTION_PASTE; break;
            case KeyEvent.KEYCODE_A: menu = android.R.id.selectAll; action = 0; break;
            default: return false;
        }
        if (code == KeyEvent.KEYCODE_V) share.putOff();
        boolean done = false;
        if (Build.VERSION.SDK_INT >= 33) {
            done = Ime33.menu(this, menu);
        } else {
            AccessibilityNodeInfo node = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (node != null && action != 0) {
                done = node.performAction(action);
            } else if (node != null && node.getText() != null) {
                Bundle all = new Bundle();
                all.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, 0);
                all.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, node.getText().length());
                done = node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, all);
            }
        }
        if (code == KeyEvent.KEYCODE_C || code == KeyEvent.KEYCODE_X) share.readSoon();
        return done;
    }

    /** Android 12 이하: 입력창의 글자를 직접 바꿔 넣는다. */
    private void editFocused(int delete, String s) {
        AccessibilityNodeInfo node = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (node == null || !node.isEditable()) return;
        CharSequence now = node.isShowingHintText() ? "" : node.getText();
        String value = now == null ? "" : now.toString();
        int start = node.getTextSelectionStart(), end = node.getTextSelectionEnd();
        if (start < 0 || end < 0 || start > value.length() || end > value.length()) start = end = value.length();
        int from = Math.min(start, end), to = Math.max(start, end);
        if (from == to) from = Math.max(0, from - delete);
        String next = value.substring(0, from) + s + value.substring(to);
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, next);
        node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
        Bundle selection = new Bundle();
        selection.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, from + s.length());
        selection.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, from + s.length());
        node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, selection);
    }
    // ---------------------------------------------------------------- 커서
    private void style(JSONObject m) {
        shape = m.optString("shape", "arrow");
        try {
            color = Color.parseColor(m.optString("color", "#000000"));
        } catch (IllegalArgumentException ignored) { }
        size = (float) Math.max(0.5, Math.min(3, m.optDouble("size", 100) / 100));
        opacity = (float) Math.max(0.1, Math.min(1, m.optDouble("alpha", 100) / 100));
        boolean showing = cursor != null;
        if (showing) {
            cursor.animate().cancel();
            cursor.setAlpha(opacity);
            cursor.setScaleX(1f);
            cursor.setScaleY(1f);
            measureCursor();
            place();
            cursor.invalidate();
        }
        // 설정을 만지는 동안 커서가 태블릿에 없으면 가운데에 잠깐 보여 준다
        if (m.optBoolean("preview") && (!showing || previewing)) {
            main.removeCallbacks(previewEnd);
            if (!showing) {
                measure();
                wake();
                x = width / 2f;
                y = height / 2f;
                showCursor();
                previewing = true;
            }
            main.postDelayed(previewEnd, 2000);
        }
    }

    private void measureCursor() {
        int px = (int) (28 * getResources().getDisplayMetrics().density * size);
        lp.width = lp.height = px;
        hot = shape.equals("arrow") ? px / 24f : px / 2f;
    }

    private void place() {
        lp.x = Math.round(x - hot);
        lp.y = Math.round(y - hot);
        wm.updateViewLayout(cursor, lp);
    }

    private void drawCursor(Canvas c, Paint paint, float u) {
        boolean light = Color.red(color) * 299 + Color.green(color) * 587 + Color.blue(color) * 114 > 150000;
        int edge = light ? Color.BLACK : Color.WHITE;
        float mid = 12 * u;
        paint.setStrokeCap(Paint.Cap.ROUND);
        paint.setStrokeJoin(Paint.Join.ROUND);
        switch (shape) {
            case "dot":
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(color);
                c.drawCircle(mid, mid, 8 * u, paint);
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(1.6f * u);
                paint.setColor(edge);
                c.drawCircle(mid, mid, 8 * u, paint);
                break;
            case "ring":
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(4.4f * u);
                paint.setColor(edge);
                c.drawCircle(mid, mid, 8.5f * u, paint);
                c.drawPoint(mid, mid, paint);
                paint.setStrokeWidth(2.4f * u);
                paint.setColor(color);
                c.drawCircle(mid, mid, 8.5f * u, paint);
                c.drawPoint(mid, mid, paint);
                break;
            case "cross":
                paint.setStyle(Paint.Style.STROKE);
                for (int pass = 0; pass < 2; pass++) {
                    paint.setStrokeWidth((pass == 0 ? 4.6f : 2.4f) * u);
                    paint.setColor(pass == 0 ? edge : color);
                    c.drawLine(3 * u, mid, 21 * u, mid, paint);
                    c.drawLine(mid, 3 * u, mid, 21 * u, paint);
                }
                break;
            default:
                Path p = new Path();
                p.moveTo(u, u);
                p.lineTo(u, 19 * u);
                p.lineTo(6 * u, 14.5f * u);
                p.lineTo(9.5f * u, 22 * u);
                p.lineTo(13 * u, 20.5f * u);
                p.lineTo(9.5f * u, 13 * u);
                p.lineTo(16 * u, 13 * u);
                p.close();
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(color);
                c.drawPath(p, paint);
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(1.4f * u);
                paint.setColor(edge);
                c.drawPath(p, paint);
        }
    }

    private void showCursor() {
        if (cursor != null) hideCursor();
        cursor = new View(this) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

            @Override
            protected void onDraw(Canvas c) {
                drawCursor(c, paint, getWidth() / 24f);
            }
        };
        lp = new WindowManager.LayoutParams(1, 1,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.LEFT;
        if (Build.VERSION.SDK_INT >= 30) {
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
            lp.setFitInsetsTypes(0);
        } else if (Build.VERSION.SDK_INT >= 28) {
            lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        }
        measureCursor();
        lp.x = Math.round(x - hot);
        lp.y = Math.round(y - hot);
        cursor.setPivotX(hot);
        cursor.setPivotY(hot);
        cursor.setAlpha(0f);
        cursor.setScaleX(2.2f);
        cursor.setScaleY(2.2f);
        wm.addView(cursor, lp);
        cursor.animate().alpha(opacity).scaleX(1f).scaleY(1f).setDuration(200).start();
        ripple(x, y, true);
    }

    /** 캡처했다는 표시: 화면이 살짝 번쩍이고 안내가 뜬다. */
    void flash() {
        View white = new View(this);
        white.setBackgroundColor(Color.WHITE);
        white.setAlpha(0.65f);
        WindowManager.LayoutParams p = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        wm.addView(white, p);
        white.animate().alpha(0f).setDuration(320).withEndAction(() -> {
            if (white.isAttachedToWindow()) wm.removeView(white);
        }).start();
        // 기본 안내(Toast)는 알림 권한이 없으면 뜨지 않아서 직접 그린다
        float d = getResources().getDisplayMetrics().density;
        android.widget.TextView note = new android.widget.TextView(this);
        note.setText("캡처해서 PC로 보냈어요");
        note.setTextColor(Color.WHITE);
        note.setTextSize(15);
        note.setPadding((int) (22 * d), (int) (12 * d), (int) (22 * d), (int) (12 * d));
        android.graphics.drawable.GradientDrawable round = new android.graphics.drawable.GradientDrawable();
        round.setColor(Color.argb(235, 43, 45, 48));
        round.setCornerRadius(24 * d);
        note.setBackground(round);
        note.setAlpha(0f);
        WindowManager.LayoutParams at = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
                PixelFormat.TRANSLUCENT);
        at.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
        at.y = (int) (72 * d);
        wm.addView(note, at);
        note.animate().alpha(1f).setDuration(150).start();
        main.postDelayed(() -> note.animate().alpha(0f).setDuration(250).withEndAction(() -> {
            if (note.isAttachedToWindow()) wm.removeView(note);
        }).start(), 1600);
    }

    /** 들어올 때는 큰 원이 모여들고, 나갈 때는 작은 원이 퍼지며 사라진다. */
    private void ripple(float cx, float cy, boolean in) {
        float d = getResources().getDisplayMetrics().density;
        int size = (int) (150 * d);
        final float[] t = {0f};
        final View ring = new View(this) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

            @Override
            protected void onDraw(Canvas c) {
                float p = t[0], grow = in ? 1f - p : p;
                float radius = (6 + 62 * grow) * d;
                float strength = in ? Math.min(1f, p * 3f) * (1f - p * p) : 1f - p;
                float mid = getWidth() / 2f;
                paint.setStyle(Paint.Style.FILL);
                paint.setColor(Color.argb((int) (60 * strength), 99, 102, 241));
                c.drawCircle(mid, mid, radius, paint);
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(3.5f * d);
                paint.setColor(Color.argb((int) (230 * strength), 56, 189, 248));
                c.drawCircle(mid, mid, radius, paint);
            }
        };
        WindowManager.LayoutParams at = new WindowManager.LayoutParams(size, size,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        at.gravity = Gravity.TOP | Gravity.LEFT;
        if (Build.VERSION.SDK_INT >= 30) {
            at.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS;
            at.setFitInsetsTypes(0);
        }
        at.x = (int) cx - size / 2;
        at.y = (int) cy - size / 2;
        wm.addView(ring, at);
        ValueAnimator anim = ValueAnimator.ofFloat(0f, 1f);
        anim.setDuration(380);
        anim.addUpdateListener(a -> {
            t[0] = (float) a.getAnimatedValue();
            ring.invalidate();
        });
        anim.addListener(new AnimatorListenerAdapter() {
            @Override
            public void onAnimationEnd(Animator a) {
                if (ring.isAttachedToWindow()) wm.removeView(ring);
            }
        });
        anim.start();
    }

    private void hideCursor() {
        if (cursor == null) return;
        final View old = cursor;
        cursor = null;
        if (!running) {
            wm.removeView(old);
            return;
        }
        ripple(x, y, false);
        old.animate().alpha(0f).scaleX(0.2f).scaleY(0.2f).setDuration(180)
                .withEndAction(() -> {
                    if (old.isAttachedToWindow()) wm.removeView(old);
                }).start();
    }
}
