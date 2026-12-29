package com.gneo.gnmonitor;

import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;

/** 페어링한 PC 들. 여러 대를 기억하되 한 번에 한 대("use")만 이 기기를 쓴다. */
final class Pcs {
    static final class Pc {
        String id, name, token;
    }

    private Pcs() { }

    static synchronized List<Pc> all(SharedPreferences p) {
        List<Pc> out = new ArrayList<>();
        String old = p.getString("token", null);
        if (old != null) {      // PC 한 대만 기억하던 때의 페어링
            Pc pc = new Pc();
            pc.id = "first";
            pc.name = "PC";
            pc.token = old;
            out.add(pc);
            p.edit().remove("token").putString("use", pc.id).apply();
            save(p, out);
            return out;
        }
        try {
            JSONArray a = new JSONArray(p.getString("pcs", "[]"));
            for (int i = 0; i < a.length(); i++) {
                JSONObject o = a.getJSONObject(i);
                Pc pc = new Pc();
                pc.id = o.getString("id");
                pc.name = o.getString("name");
                pc.token = o.getString("token");
                out.add(pc);
            }
        } catch (JSONException ignored) { }
        return out;
    }

    private static void save(SharedPreferences p, List<Pc> list) {
        JSONArray a = new JSONArray();
        try {
            for (Pc pc : list) a.put(new JSONObject().put("id", pc.id).put("name", pc.name).put("token", pc.token));
        } catch (JSONException ignored) { }
        p.edit().putString("pcs", a.toString()).apply();
    }

    /** 토큰이 맞는 PC. 이름과 번호가 달라졌으면 고쳐 둔다. */
    static synchronized Pc find(SharedPreferences p, String token, String id, String name) {
        if (token.isEmpty()) return null;
        List<Pc> list = all(p);
        for (Pc pc : list) {
            if (!MessageDigest.isEqual(pc.token.getBytes(StandardCharsets.UTF_8), token.getBytes(StandardCharsets.UTF_8))) continue;
            if (!id.isEmpty() && !name.isEmpty() && !(name.equals(pc.name) && id.equals(pc.id))) {
                if (pc.id.equals(using(p))) use(p, id);
                pc.id = id;
                pc.name = name;
                save(p, list);
            }
            return pc;
        }
        return null;
    }

    /** 코드로 새로 페어링했다. 이미 아는 PC 면 그대로 둔다. */
    static synchronized Pc add(SharedPreferences p, String id, String name, String token) {
        List<Pc> list = all(p);
        for (Pc pc : list) {
            if (pc.id.equals(id)) return pc;
        }
        Pc pc = new Pc();
        pc.id = id;
        pc.name = name.isEmpty() ? "PC" : name;
        pc.token = token;
        list.add(pc);
        save(p, list);
        return pc;
    }

    static synchronized void remove(SharedPreferences p, String id) {
        List<Pc> list = all(p);
        list.removeIf(pc -> pc.id.equals(id));
        save(p, list);
        if (id.equals(using(p))) use(p, list.isEmpty() ? "" : list.get(0).id);
    }

    static String using(SharedPreferences p) {
        return p.getString("use", "");
    }

    static void use(SharedPreferences p, String id) {
        p.edit().putString("use", id).remove("left").apply();
    }

    /** PC 쪽에서 연결을 끊었다. 앱에서 끊은 것과 달리 다른 PC 가 이어받아도 된다. */
    static void left(SharedPreferences p, String id) {
        p.edit().putString("use", "").putString("left", id).apply();
    }

    static String left(SharedPreferences p) {
        return p.getString("left", "");
    }

    static String nameOf(SharedPreferences p, String id) {
        for (Pc pc : all(p)) if (pc.id.equals(id)) return pc.name;
        return "";
    }
}
