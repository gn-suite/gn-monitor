"""두벌식 한글 조합기 (접근성 방식용).

press(영문 키) / backspace() 는 (태블릿에서 지울 글자 수, 새로 넣을 문자열)을 돌려준다.
"""
CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = [""] + list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")
KEYS = dict(zip("qwertyuiopasdfghjklzxcvbnm", "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ"))
KEYS.update({"Q": "ㅃ", "W": "ㅉ", "E": "ㄸ", "R": "ㄲ", "T": "ㅆ", "O": "ㅒ", "P": "ㅖ"})
VOWEL_PAIR = {("ㅗ", "ㅏ"): "ㅘ", ("ㅗ", "ㅐ"): "ㅙ", ("ㅗ", "ㅣ"): "ㅚ", ("ㅜ", "ㅓ"): "ㅝ",
              ("ㅜ", "ㅔ"): "ㅞ", ("ㅜ", "ㅣ"): "ㅟ", ("ㅡ", "ㅣ"): "ㅢ"}
FINAL_PAIR = {("ㄱ", "ㅅ"): "ㄳ", ("ㄴ", "ㅈ"): "ㄵ", ("ㄴ", "ㅎ"): "ㄶ", ("ㄹ", "ㄱ"): "ㄺ", ("ㄹ", "ㅁ"): "ㄻ",
              ("ㄹ", "ㅂ"): "ㄼ", ("ㄹ", "ㅅ"): "ㄽ", ("ㄹ", "ㅌ"): "ㄾ", ("ㄹ", "ㅍ"): "ㄿ", ("ㄹ", "ㅎ"): "ㅀ",
              ("ㅂ", "ㅅ"): "ㅄ"}
SPLIT_VOWEL = {v: k for k, v in VOWEL_PAIR.items()}
SPLIT_FINAL = {v: k for k, v in FINAL_PAIR.items()}


def jamo_of(ch):
    """영문 키 글자 -> 자모. 한글 키가 아니면 None."""
    return KEYS.get(ch) or KEYS.get(ch.lower())


class Composer:
    def __init__(self):
        self.flush()

    def flush(self):
        """조합 중인 글자를 확정한다 (태블릿에는 이미 들어가 있다)."""
        self.cho = self.jung = self.jong = ""

    def text(self):
        if self.cho and self.jung:
            return chr(0xAC00 + (CHO.index(self.cho) * 21 + JUNG.index(self.jung)) * 28 + JONG.index(self.jong))
        return self.cho or self.jung

    def press(self, ch):
        j = jamo_of(ch)
        old = len(self.text())
        if j in JUNG:
            if self.jong:  # 받침이 다음 글자의 초성으로 넘어간다
                if self.jong in SPLIT_FINAL:
                    self.jong, moved = SPLIT_FINAL[self.jong]
                else:
                    moved, self.jong = self.jong, ""
                done = self.text()
                self.cho, self.jung, self.jong = moved, j, ""
                return old, done + self.text()
            if self.jung:
                pair = VOWEL_PAIR.get((self.jung, j))
                if pair:
                    self.jung = pair
                    return old, self.text()
                self.flush()
                self.jung = j
                return 0, j
            self.jung = j
            return old, self.text()
        # 자음
        if self.cho and self.jung:
            if not self.jong and j in JONG:
                self.jong = j
                return old, self.text()
            if (self.jong, j) in FINAL_PAIR:
                self.jong = FINAL_PAIR[(self.jong, j)]
                return old, self.text()
        self.flush()
        self.cho = j
        return 0, j

    def backspace(self):
        """조합 중이 아니면 None (태블릿에 일반 지우기 키를 보내야 한다)."""
        old = len(self.text())
        if not old:
            return None
        if self.jong:
            self.jong = SPLIT_FINAL[self.jong][0] if self.jong in SPLIT_FINAL else ""
        elif self.jung:
            self.jung = SPLIT_VOWEL[self.jung][0] if self.jung in SPLIT_VOWEL else ""
        else:
            self.cho = ""
        return old, self.text()
