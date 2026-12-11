"""한글 파일 이름 찾기: 맥에서 옮긴 파일은 자모가 나뉜 이름(NFD)이라 리눅스(라즈베리파이)에서
'포큐파인.png'(NFC)로 찾으면 안 보인다 → 두 형태 모두로 찾고, 그래도 없으면 폴더를 훑어 맞춘다."""
import os
import unicodedata

_cache: dict = {}


def find(folder: str, filename: str) -> str | None:
    for form in ('NFC', 'NFD'):
        p = os.path.join(folder, unicodedata.normalize(form, filename))
        if os.path.exists(p):
            return p
    key = os.path.abspath(folder)
    if key not in _cache:
        try:
            _cache[key] = {unicodedata.normalize('NFC', n): n for n in os.listdir(folder)}
        except OSError:
            _cache[key] = {}
    real = _cache[key].get(unicodedata.normalize('NFC', filename))
    return os.path.join(folder, real) if real else None
