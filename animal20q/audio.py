"""소리: assets/sounds/<이름>.wav|ogg|mp3 가 있으면 재생, 없으면 조용히 넘어간다.

- 효과음 이름: start, think, drum, correct, wrong, shutter, tick, bonus, finale
- --dfplayer 를 켜면 파이 대신 아두이노 DFPlayer로 같은 이름의 트랙 번호(TRACKS)를 재생한다.
- --tts espeak 를 켜면 espeak-ng 한국어 음성으로 말풍선을 읽는다(음질은 낮음, 선택 사항).
- --tts say 를 켜면 macOS 기본 한국어 음성(Yuna)으로 읽는다 (맥북 시험용).
- 기린 목소리 파일: assets/voice/<열쇠>.mp3 가 있으면 탭이 그 파일을 틀고, 없으면 탭 크롬 TTS가 읽는다.
  열쇠 = voice_key(문장). 어떤 문장이 파일이 없었는지는 ~/.animal20q/voice_needed.txt 에 쌓인다
  → python3 tools/make_voices.py 로 한꺼번에 만들거나, 직접 녹음해서 같은 이름으로 넣으면 된다.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess


def voice_key(text: str) -> str:
    """문장 → 목소리 파일 이름 (앞뒤 공백 무시). tools/make_voices.py 와 같은 규칙."""
    return hashlib.sha1(' '.join(str(text).split()).encode('utf-8')).hexdigest()[:12]

VOICE_EXTS = ('wav', 'm4a', 'mp3', 'ogg')     # 목소리 파일 형식: 녹음(wav·m4a)이 만든 mp3보다 먼저
VOICE_CT = {'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'm4a': 'audio/mp4', 'ogg': 'audio/ogg'}
# 화면 대사 앞에 붙는 말: '그 동물은 …'(1단계), '그 곰은 …'(2단계 보너스).
# 녹음 파일이 이 말 없이 질문만 있으면, 소리는 질문 녹음만 튼다 (말풍선 글자는 그대로).
SPOKEN_PREFIX = re.compile(r'^그 \S+?[은는] ')


def strip_prefix(t: str):
    m = SPOKEN_PREFIX.match(t)
    return t[m.end():] if m else None


def find_voice(voice_dir, key):
    """열쇠 → (확장자, 파일 경로) 또는 None."""
    if not voice_dir:
        return None
    for ext in VOICE_EXTS:
        p = os.path.join(voice_dir, f'{key}.{ext}')
        if os.path.exists(p):
            return ext, p
    return None


TRACKS = {'start': 1, 'think': 2, 'drum': 3, 'correct': 4, 'wrong': 5, 'shutter': 6, 'tick': 7, 'bonus': 8, 'finale': 9}


class Audio:
    def __init__(self, sound_dir: str, buttons=None, use_dfplayer=False, tts: str | None = None):
        self.dir = sound_dir
        self.buttons = buttons
        self.use_df = use_dfplayer
        exe = {'espeak': 'espeak-ng', 'say': 'say'}.get(tts or '', '')
        self.tts = tts if tts and shutil.which(exe) else None
        self.cache = {}
        self.ok = False
        self._proc = None
        if not use_dfplayer:
            try:
                import pygame
                pygame.mixer.init()
                self.ok = True
            except Exception:
                self.ok = False

    tab = None            # 갤탭 화면(TabScreen)이 있으면 효과음·말하기를 탭에서도
    tab_voice = True
    muted = False         # 음소거: 켜 두면 말하기·효과음을 보내지 않음 (App.set_mute)
    recorded_only = True  # 팀이 녹음한 어린이 목소리만 튼다. 녹음 없는 문장은 소리 없이 글자만 (--machine-tts 로 기계 목소리 채우기)
    voice_dir = None      # assets/voice (미리 만든 기린 목소리)
    needed_path = None    # 파일이 없던 문장 목록 (개인정보 없음: 화면 대사뿐)
    _needed = None

    def _lookup(self, t):
        """문장 → (열쇠, (확장자, 경로)) 또는 (열쇠, None). '그 동물은 …' 은 질문 녹음으로."""
        k = voice_key(t)
        hit = find_voice(self.voice_dir, k)
        if hit is None and (rest := strip_prefix(t)):
            if (h2 := find_voice(self.voice_dir, voice_key(rest))):
                return voice_key(rest), h2
        return k, hit

    def _pieces(self, t):
        """여러 대사를 이어 붙인 말(예: 마무리 인사)은 녹음이 있는 조각들로 나눈다.
        문장 끝(. ! ? ~)마다 자른 뒤, 앞에서부터 녹음이 있는 가장 긴 묶음을 고른다."""
        toks = [x for x in re.split(r'(?<=[.!?~])\s+', t) if x]
        if len(toks) < 2:
            return [t]
        out, i = [], 0
        while i < len(toks):
            for j in range(len(toks), i, -1):
                piece = ' '.join(toks[i:j])
                if self._lookup(piece)[1] is not None or j == i + 1:
                    out.append(piece)
                    i = j
                    break
        return out

    def segments(self, texts):
        """말할 문장들 → [{'v': 열쇠} 또는 {'t': 문장}] (파일이 있으면 파일, 없으면 TTS)"""
        out = []
        for t0 in texts:
            t0 = ' '.join(str(t0).split())
            if not t0:
                continue
            k, hit = self._lookup(t0)
            parts = [t0] if hit is not None else self._pieces(t0)
            for t in parts:
                k, hit = self._lookup(t)
                self._seg(out, t, k, hit)
        return out

    def _seg(self, out, t, k, hit):
        if hit is not None:
            out.append({'v': k, 'x': hit[0]})
        else:
            if not self.recorded_only:
                out.append({'t': t})
            self._remember(k, t)                              # 녹음이 필요한 문장 목록에 남김

    def _remember(self, k, t):
        if not self.needed_path:
            return
        if self._needed is None:
            self._needed = set()
            try:
                for ln in open(self.needed_path, encoding='utf-8'):
                    self._needed.add(ln.split('\t', 1)[0])
            except Exception:
                pass
        if k in self._needed:
            return
        self._needed.add(k)
        try:
            with open(self.needed_path, 'a', encoding='utf-8') as f:
                f.write(f'{k}\t{t}\n')
        except Exception:
            pass

    def play(self, name: str):
        if self.muted:
            return
        if self.tab is not None:
            self.tab.event({'sound': name})
        if self.use_df and self.buttons is not None:
            if name in TRACKS:
                self.buttons.play_track(TRACKS[name])
            return
        if not self.ok:
            return
        import pygame
        if name not in self.cache:
            self.cache[name] = None
            for ext in ('wav', 'ogg', 'mp3'):
                p = os.path.join(self.dir, f'{name}.{ext}')
                if os.path.exists(p):
                    try:
                        self.cache[name] = pygame.mixer.Sound(p)
                    except Exception:
                        pass
                    break
        s = self.cache[name]
        if s is not None:
            s.play()

    def say(self, text):
        """text: 문장 하나 또는 문장 목록 (대사, 질문 순서로 이어서 말함)"""
        texts = [text] if isinstance(text, str) else list(text or [])
        if self.muted:
            return
        if self.tab is not None and self.tab_voice:
            self.tab.event({'seq': self.segments(texts)})
            if not self.tts:
                return
        self.stop_say()
        if self.tab is None or not self.tab_voice:            # 탭 없이(맥북 창만): 녹음 + 컴퓨터 TTS 를 여기서 차례로
            segs = self.segments(texts)
            if segs and ((any('v' in x for x in segs) and self.ok) or self.tts):
                return self._play_local(segs)
            return
        text = ' '.join(t for t in texts if t)
        if not self.tts or not text:
            return
        try:
            cmd = self.tts_cmd(text)
            self._proc = subprocess.Popen(cmd,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            self._proc = None

    _tok = 0
    _say_voice = None

    def tts_cmd(self, text):
        """컴퓨터 TTS 명령. 맥: 한국어 목소리(Yuna 등)가 있으면 그것, 없으면 기본 목소리."""
        if self.tts == 'say':
            if Audio._say_voice is None:
                Audio._say_voice = ''
                try:
                    out = subprocess.run(['say', '-v', '?'], capture_output=True, text=True, timeout=5).stdout
                    ko = [ln.split()[0] for ln in out.splitlines() if 'ko_KR' in ln or 'ko-KR' in ln]
                    Audio._say_voice = 'Yuna' if 'Yuna' in ko else (ko[0] if ko else '')
                except Exception:
                    pass
            v = ['-v', Audio._say_voice] if Audio._say_voice else []
            return ['say', *v, '-r', '190', text]
        return ['espeak-ng', '-v', 'ko', '-s', '150', '-p', '70', text]

    def _play_local(self, segs):
        """녹음 파일 + (없는 문장은) 컴퓨터 TTS 를 차례로. 새 대사가 오면 앞 것은 멈춘다."""
        import threading
        import time
        Audio._tok += 1
        my = Audio._tok

        def run():
            import pygame
            for sg in segs:
                if my != Audio._tok or self.muted:
                    return
                if 'v' in sg:
                    hit = find_voice(self.voice_dir, sg['v'])
                    try:
                        snd = pygame.mixer.Sound(hit[1])
                        ch = snd.play()
                        end = time.time() + snd.get_length()
                        while time.time() < end and my == Audio._tok and not self.muted:
                            time.sleep(0.03)
                        if ch and (my != Audio._tok or self.muted):
                            ch.stop()
                    except Exception:
                        pass
                elif self.tts:
                    try:
                        cmd = self.tts_cmd(sg['t'])
                        self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        while self._proc.poll() is None and my == Audio._tok and not self.muted:
                            time.sleep(0.03)
                    except Exception:
                        pass
        threading.Thread(target=run, daemon=True).start()

    def stop_say(self):
        Audio._tok += 1
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:
                pass
