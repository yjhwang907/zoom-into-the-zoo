"""한국어 문장 도우미: 조사 고르기, 자리 표시자 채우기, 현재형 바꾸기."""
import random
import re

JOSA = {
    '은/는': ('은', '는'), '이/가': ('이', '가'), '을/를': ('을', '를'),
    '이었/였': ('이었', '였'), '이랑/랑': ('이랑', '랑'), '이야/야': ('이야', '야'),
}


def has_batchim(word: str) -> bool:
    if not word:
        return False
    c = ord(word[-1]) - 0xAC00
    return 0 <= c <= 11171 and c % 28 != 0


def josa(word: str, with_b: str, without_b: str) -> str:
    return word + (with_b if has_batchim(word) else without_b)


_PH = re.compile(r'\{([^{}]+)\}(' + '|'.join(re.escape(k) for k in JOSA) + r')?')


def fill(text: str, rng: random.Random | None = None, **vars) -> str:
    """'{이름}은/는' 처럼 자리 표시자 뒤의 조사는 받침에 맞게 고른다. '|'로 나눈 문장은 하나를 고른다."""
    if not text:
        return ''
    if '|' in text:
        text = (rng or random).choice([t.strip() for t in text.split('|') if t.strip()])

    def rep(m):
        key, j = m.group(1), m.group(2)
        if key not in vars:
            return m.group(0)
        val = str(vars[key])
        return josa(val, *JOSA[j]) if j else val
    return _PH.sub(rep, text)


_PRESENT = [('했어?', '해'), ('있었어?', '있어'), ('이었어?', '이야'), ('였어?', '야'), ('갰어?', '개'),
            ('렸어?', '려'), ('폈어?', '펴'), ('겼어?', '겨'), ('녔어?', '녀'), ('탔어?', '타'),
            ('컸어?', '커'), ('었어?', '어'), ('았어?', '아')]


def present(text: str) -> str:
    """'꼬리가 몸통만큼 길었어?' → '꼬리가 몸통만큼 길어' (시제품 present()와 같은 규칙)."""
    for a, b in _PRESENT:
        if text.endswith(a):
            return text[: -len(a)] + b
    return text[:-1] if text.endswith('?') else text
