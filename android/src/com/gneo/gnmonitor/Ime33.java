package com.gneo.gnmonitor;

import android.accessibilityservice.InputMethod;
import android.os.SystemClock;
import android.text.InputType;
import android.view.KeyEvent;
import android.view.inputmethod.EditorInfo;

/** Android 13 이상의 접근성 입력기. 13 미만에서는 이 클래스를 건드리지 않는다. */
final class Ime33 {
    private static InputMethod.AccessibilityInputConnection connection(AgentService service) {
        InputMethod im = service.getInputMethod();
        return im == null ? null : im.getCurrentInputConnection();
    }

    static void text(AgentService service, int delete, String s) {
        InputMethod.AccessibilityInputConnection ic = connection(service);
        if (ic == null) return;
        if (delete > 0) ic.deleteSurroundingText(delete, 0);
        if (!s.isEmpty()) ic.commitText(s, 1, null);
    }

    static boolean menu(AgentService service, int id) {
        InputMethod.AccessibilityInputConnection ic = connection(service);
        if (ic == null) return false;
        ic.performContextMenuAction(id);
        return true;
    }

    static void key(AgentService service, int code, int meta) {
        InputMethod.AccessibilityInputConnection ic = connection(service);
        if (ic == null) return;
        if (code == KeyEvent.KEYCODE_ENTER && meta == 0) {
            EditorInfo info = service.getInputMethod().getCurrentInputEditorInfo();
            if (info != null) {
                int action = info.imeOptions & EditorInfo.IME_MASK_ACTION;
                boolean multi = (info.inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0;
                if (!multi && action != EditorInfo.IME_ACTION_NONE && action != EditorInfo.IME_ACTION_UNSPECIFIED) {
                    ic.performEditorAction(action);
                    return;
                }
            }
        }
        long now = SystemClock.uptimeMillis();
        ic.sendKeyEvent(new KeyEvent(now, now, KeyEvent.ACTION_DOWN, code, 0, meta));
        ic.sendKeyEvent(new KeyEvent(now, now, KeyEvent.ACTION_UP, code, 0, meta));
    }
}