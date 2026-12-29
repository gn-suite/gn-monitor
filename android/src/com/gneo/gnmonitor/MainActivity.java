package com.gneo.gnmonitor;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.PorterDuff;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.Collections;
import java.util.List;

public class MainActivity extends Activity {
    static volatile boolean visible;        // 앱 화면이 열려 있을 때만 새 PC 를 받는다
    private static final int BG = Color.rgb(30, 31, 34), CARD = Color.rgb(43, 45, 49), TEXT = Color.rgb(227, 229, 232),
            MUTED = Color.rgb(138, 143, 152), ACCENT = Color.rgb(79, 140, 255), OK = Color.rgb(76, 194, 107),
            WARN = Color.rgb(240, 178, 50);
    private final Handler handler = new Handler(Looper.getMainLooper());
    private TextView dot, status, code, hint, address;
    private Button open, update;
    private Updater updater;
    private LinearLayout pcs, pcCard, options;
    private String shown = "";

    private int dp(float v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable round(int color, float radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radius));
        return d;
    }

    private TextView text(float size, int color, boolean bold) {
        TextView v = new TextView(this);
        v.setTextSize(size);
        v.setTextColor(color);
        v.setGravity(Gravity.CENTER);
        if (bold) v.setTypeface(Typeface.DEFAULT_BOLD);
        return v;
    }

    private LinearLayout.LayoutParams spaced(int width, int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(width, LinearLayout.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(top);
        p.gravity = Gravity.CENTER_HORIZONTAL;
        return p;
    }

    private LinearLayout card(int side) {
        LinearLayout v = new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        v.setBackground(round(CARD, 28));
        v.setPadding(dp(24), dp(side), dp(24), dp(side));
        return v;
    }

    private void option(String key, String name) {
        SharedPreferences p = getSharedPreferences("agent", MODE_PRIVATE);
        Switch s = new Switch(this);
        s.setText(name);
        s.setTextSize(15);
        s.setTextColor(TEXT);
        s.setChecked(p.getBoolean(key, true));
        s.setPadding(0, dp(9), 0, dp(9));
        int[][] states = {{android.R.attr.state_checked}, {}};
        s.setThumbTintList(new ColorStateList(states, new int[]{Color.WHITE, Color.rgb(190, 193, 199)}));
        s.setTrackTintList(new ColorStateList(states, new int[]{ACCENT, Color.rgb(90, 94, 102)}));
        s.setTrackTintMode(PorterDuff.Mode.SRC_IN);
        s.setOnCheckedChangeListener((v, on) -> {
            p.edit().putBoolean(key, on).apply();
            if (AgentService.self != null) AgentService.self.settingsChanged();
        });
        options.addView(s, new LinearLayout.LayoutParams(-1, -2));
    }

    private Button small(String name, int color, int textColor, View.OnClickListener click) {
        Button b = new Button(this);
        b.setText(name);
        b.setAllCaps(false);
        b.setTextSize(14);
        b.setTextColor(textColor);
        b.setBackground(round(color, 18));
        b.setStateListAnimator(null);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setPadding(dp(16), 0, dp(16), 0);
        b.setOnClickListener(click);
        return b;
    }

    /** 페어링한 PC 목록. 달라졌을 때만 다시 그린다. */
    private void showPcs() {
        AgentService service = AgentService.self;
        SharedPreferences p = getSharedPreferences("agent", MODE_PRIVATE);
        List<Pcs.Pc> list = Pcs.all(p);
        String using = Pcs.using(p);
        pcCard.setVisibility(service == null || list.isEmpty() ? View.GONE : View.VISIBLE);
        String left = Pcs.left(p);
        StringBuilder now = new StringBuilder(using).append('|').append(left);
        for (Pcs.Pc pc : list) now.append('|').append(pc.id).append(pc.name).append(service != null && service.connected(pc.id));
        if (service == null || now.toString().equals(shown)) return;
        shown = now.toString();
        pcs.removeAllViews();
        for (Pcs.Pc pc : list) {
            boolean chosen = pc.id.equals(using), connected = service.connected(pc.id);
            LinearLayout row = new LinearLayout(this);
            row.setGravity(Gravity.CENTER_VERTICAL);
            TextView mark = text(12, connected ? OK : chosen ? WARN : MUTED, true);
            mark.setText("●");
            row.addView(mark);
            LinearLayout names = new LinearLayout(this);
            names.setOrientation(LinearLayout.VERTICAL);
            names.setPadding(dp(12), 0, dp(8), 0);
            TextView name = text(16, TEXT, true);
            name.setText(pc.name);
            name.setGravity(Gravity.START);
            name.setSingleLine(true);
            TextView state = text(13, MUTED, false);
            state.setText(connected ? "연결됨" : chosen ? "PC를 기다리는 중" : pc.id.equals(left) ? "PC에서 연결을 끊었습니다" : "연결 끊김");
            state.setGravity(Gravity.START);
            names.addView(name);
            names.addView(state);
            row.addView(names, new LinearLayout.LayoutParams(0, -2, 1));
            row.addView(small(chosen ? "끊기" : "연결", chosen ? Color.rgb(58, 61, 67) : ACCENT, Color.WHITE,
                    v -> { if (AgentService.self != null) AgentService.self.choose(chosen ? "" : pc.id); showPcs(); }), new LinearLayout.LayoutParams(-2, dp(38)));
            row.addView(small("삭제", Color.TRANSPARENT, MUTED, v -> new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                    .setMessage("'" + pc.name + "' 을(를) 목록에서 지울까요?\n다시 쓰려면 코드를 새로 넣어야 합니다.")
                    .setPositiveButton("삭제", (d, w) -> { if (AgentService.self != null) AgentService.self.forget(pc.id); showPcs(); })
                    .setNegativeButton("취소", null).show()), new LinearLayout.LayoutParams(-2, dp(38)));
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(-1, -2);
            at.topMargin = dp(12);
            pcs.addView(row, at);
        }
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER);
        page.setPadding(dp(24), dp(24), dp(24), dp(24));

        ImageView logo = new ImageView(this);
        logo.setImageDrawable(getApplicationInfo().loadIcon(getPackageManager()));
        page.addView(logo, new LinearLayout.LayoutParams(dp(84), dp(84)));
        TextView title = text(26, TEXT, true);
        title.setText("GN Monitor");
        page.addView(title, spaced(-2, 12));
        TextView version = text(13, MUTED, false);
        version.setText("지엔 모니터  ·  v" + Updater.installed(this));
        page.addView(version, spaced(-2, 2));
        updater = new Updater(this);
        update = small("", ACCENT, Color.WHITE, v -> { updater.press(); showUpdate(); });
        LinearLayout.LayoutParams at = spaced(-2, 14);
        at.height = dp(42);
        page.addView(update, at);
        showUpdate();

        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setGravity(Gravity.CENTER_HORIZONTAL);
        card.setBackground(round(CARD, 28));
        card.setPadding(dp(28), dp(22), dp(28), dp(22));
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER);
        dot = text(14, WARN, true);
        dot.setText("●");
        status = text(16, TEXT, true);
        status.setPadding(dp(8), 0, 0, 0);
        row.addView(dot);
        row.addView(status);
        card.addView(row, spaced(-2, 0));
        code = text(40, TEXT, true);
        code.setLetterSpacing(0.18f);
        card.addView(code, spaced(-2, 8));
        hint = text(14, MUTED, false);
        card.addView(hint, spaced(-2, 4));
        address = text(14, MUTED, false);
        card.addView(address, spaced(-2, 4));
        int wide = Math.min(dp(440), getResources().getDisplayMetrics().widthPixels - dp(48));
        pcCard = card(18);
        TextView pcTitle = text(16, TEXT, true);
        pcTitle.setText("연결할 PC");
        pcTitle.setGravity(Gravity.START);
        pcCard.addView(pcTitle, new LinearLayout.LayoutParams(-1, -2));
        pcs = new LinearLayout(this);
        pcs.setOrientation(LinearLayout.VERTICAL);
        pcCard.addView(pcs, new LinearLayout.LayoutParams(-1, -2));
        page.addView(pcCard, spaced(wide, 20));
        page.addView(card, spaced(wide, 14));
        options = card(12);
        option("keepAwake", "연결된 동안 화면 켜 두기");
        option("shareClip", "복사한 글자를 PC와 같이 쓰기");
        option("shareShots", "캡처하면 PC로 보내기");
        page.addView(options, spaced(wide, 14));

        open = new Button(this);
        open.setText("접근성 설정 열기");
        open.setAllCaps(false);
        open.setTextSize(15);
        open.setTextColor(Color.WHITE);
        open.setBackground(round(ACCENT, 24));
        open.setPadding(dp(28), 0, dp(28), 0);
        open.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        page.addView(open, spaced(-2, 20));

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BG);
        scroll.addView(page);
        setContentView(scroll);
    }

    /** PC 프로그램의 "주소" 칸에 적을 이 기기의 주소. VPN 이 켜져 있으면 함께 보여 준다. */
    private static String addresses() {
        String near = "", vpn = "";
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                String name = n.getName();
                boolean tunnel = name.startsWith("tun") || name.startsWith("ppp") || name.startsWith("wg") || name.startsWith("tailscale");
                if (!tunnel && !name.startsWith("wlan") && !name.startsWith("eth")) continue;       // 통신사 주소로는 연결할 수 없다
                if (!n.isUp()) continue;
                for (InetAddress a : Collections.list(n.getInetAddresses())) {
                    if (!(a instanceof Inet4Address)) continue;
                    if (tunnel) vpn = a.getHostAddress();
                    else if (near.isEmpty()) near = a.getHostAddress();
                }
            }
        } catch (Exception ignored) { }
        return near.isEmpty() && vpn.isEmpty() ? "" : near.isEmpty() ? "VPN 주소 " + vpn
                : "주소 " + near + (vpn.isEmpty() ? "" : "  ·  VPN " + vpn);
    }

    private void showUpdate() {
        String now = updater.label();
        if (now.contentEquals(update.getText())) return;
        update.setText(now);
        update.setBackground(round(updater.available() ? ACCENT : Color.rgb(58, 61, 67), 18));
    }

    private final Runnable refresh = new Runnable() {
        @Override
        public void run() {
            SharedPreferences p = getSharedPreferences("agent", MODE_PRIVATE);
            boolean on = AgentService.running;
            dot.setTextColor(on ? OK : WARN);
            status.setText(on ? "실행 중" : "접근성이 꺼져 있습니다");
            code.setVisibility(on ? View.VISIBLE : View.GONE);
            code.setText(p.getString("code", "------"));
            hint.setText(on ? "새 PC는 이 화면을 열어 둔 채로 이 코드를 넣으세요" : "접근성 > 설치된 앱 > GN Monitor 를 켜 주세요");
            String where = on ? addresses() : "";
            address.setVisibility(where.isEmpty() ? View.GONE : View.VISIBLE);
            address.setText(where);
            open.setVisibility(on ? View.GONE : View.VISIBLE);
            options.setVisibility(on ? View.VISIBLE : View.GONE);
            showPcs();
            showUpdate();
            handler.postDelayed(this, 1000);
        }
    };

    @Override
    protected void onResume() {
        super.onResume();
        visible = true;
        updater.resume();
        handler.post(refresh);
        // 캡처를 PC 로 보내려면 사진 권한이 필요하다. 한 번만 묻는다.
        String photos = Build.VERSION.SDK_INT >= 33 ? "android.permission.READ_MEDIA_IMAGES" : "android.permission.READ_EXTERNAL_STORAGE";
        SharedPreferences p = getSharedPreferences("agent", MODE_PRIVATE);
        if (AgentService.running && checkSelfPermission(photos) != PackageManager.PERMISSION_GRANTED && !p.getBoolean("askedPhotos", false)) {
            p.edit().putBoolean("askedPhotos", true).apply();
            requestPermissions(new String[]{photos}, 1);
        }
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] names, int[] results) {
        super.onRequestPermissionsResult(request, names, results);
        if (AgentService.self != null) AgentService.self.photosAllowed();
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        updater.close();
    }

    @Override
    protected void onPause() {
        super.onPause();
        visible = false;
        handler.removeCallbacks(refresh);
    }
}
