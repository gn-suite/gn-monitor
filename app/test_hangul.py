from hangul import Composer


def run(keys):
    c, out = Composer(), ""
    for k in keys:
        if k == "<":
            r = c.backspace() or (1, "")
        elif k == " ":
            c.flush()
            r = (0, " ")
        else:
            r = c.press(k)
        out = out[: len(out) - r[0]] + r[1]
    return out


CASES = {"dkssudgktpdy": "안녕하세요", "gksrmf": "한글", "ekfr": "닭", "ekfrdl": "닭이", "ekfrk": "달가",
         "dhksfy": "완료", "Ekfrl": "딸기", "rk<": "ㄱ", "gks<<": "ㅎ", "dnjf dudtn": "월 영수"}
bad = {k: (run(k), v) for k, v in CASES.items() if run(k) != v}
print("OK" if not bad else bad)
