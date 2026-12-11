"""기린 목소리 파일 만들기 (TTS).

게임이 말하는 문장마다 assets/voice/<열쇠>.mp3 를 만들어 두면, 탭이 크롬 기본 목소리 대신 그 파일을 튼다.
파일이 없는 문장은 지금처럼 탭 크롬 TTS가 읽으니까, 일부만 만들어도 괜찮다.

1) 문장 목록 만들기 (인터넷 필요 없음)
     python3 tools/make_voices.py --list          → voice_lines.csv  (열쇠, 문장)
   - 엑셀 '대사' 시트의 모든 문장('|'로 나눈 것 각각, {이름}·{종}은 동물 이름을 다 넣어 봄)
   - 질문 문장 (쉬운 말·보통 말·자세한 말 전부, '질문 형식'에 넣은 모양 그대로)
   - 게임 중 파일이 없어서 TTS로 읽은 문장 (~/.animal20q/voice_needed.txt)
2) 파일 만들기 (방법 하나 고르기)
   a. edge-tts (무료, 인터넷 필요, 목소리 자연스러움)  pip install edge-tts
        python3 tools/make_voices.py --make            (기본 = 어린이 느낌: SunHi 목소리 + 높이 +40Hz, 빠르기 +8%)
        python3 tools/make_voices.py --make --pitch +55Hz        (더 어리게)
        (Azure 유료 계정이 있으면 진짜 어린이 목소리 ko-KR-SeoHyeonNeural 로 만든 mp3를 같은 이름으로 넣어도 됨)
   b. gTTS (구글 번역 목소리, 인터넷 필요)            pip install gTTS
        python3 tools/make_voices.py --make --engine gtts
   c. 우리가 직접 녹음 / TTSMaker·클로바더빙 같은 사이트: voice_lines.csv 를 보고 문장마다 mp3를 만들어
      assets/voice/<열쇠>.mp3 로 저장 (열쇠는 csv 첫 칸)
3) 라즈베리파이의 ~/animal20q/assets/voice/ 로 복사 → 서비스 다시 시작
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from animal20q.audio import voice_key            # noqa: E402
from animal20q.data_loader import load            # noqa: E402
from animal20q.audio import find_voice, strip_prefix  # noqa: E402
from animal20q.textutil import fill               # noqa: E402

PH = re.compile(r'\{([^{}]+)\}')


def variants(text):
    if not text:
        return []
    return [t.strip() for t in str(text).split('|') if t.strip()]


# 화면에 글자로만 나오고 말하지 않는 줄 (보호자 상자·사진 제목 등) → 녹음 필요 없음
NOT_SPOKEN = {('보호자', '동의 안내 상자'), ('키 재기', '성공 보호자 상자'), ('나이', '안내 상자'), ('나이', '안내 상자 저장 없음'),
              ('마무리', '사진 제목'), ('마무리', '사진 부제'), ('마무리', '안내 문구'), ('마무리', '비밀 동물'),
              ('2단계', '재미있는 사실 제목'), ('오답노트', '제목')}


def collect(data, store):
    names = [g.name for g in data.groups]
    species = sorted({s for g in data.groups for s in g.species})
    q_texts = sorted({t for q in data.q1 for t in (getattr(q, 'texts', {}) or {2: q.text}).values()})
    q2_texts = sorted({t for qs in data.q2.values() for q in qs for t in (getattr(q, 'texts', {}) or {2: q.text}).values()})
    out = {}

    def add(t, why):
        t = ' '.join(str(t).split())
        if t and '{' not in t:
            out.setdefault(voice_key(t), (t, why))

    for (stage, sit), (line, q, _b) in data.lines.items():
        if (stage, sit) in NOT_SPOKEN:
            continue
        for col in (line, q):
            for v in variants(col):
                keys = set(PH.findall(v))
                keys = {k.split('}')[0] for k in keys}
                if not keys:
                    add(v, f'{stage}/{sit}')
                elif keys <= {'이름'}:
                    for n in names:
                        add(fill(v, None, 이름=n), f'{stage}/{sit}')
                elif keys <= {'이름', '종'}:
                    for g in data.groups:
                        for sp in g.species:
                            add(fill(v, None, 이름=g.name, 종=sp), f'{stage}/{sit}')
                elif keys == {'질문'} and (stage, sit) == ('질문', '질문 형식'):
                    for t in q_texts:
                        add(fill(v, None, 질문=t), '질문')
                elif keys <= {'이름', '질문'} and stage == '2단계':
                    for g in data.groups:
                        for q in data.q2.get(g.name, []):
                            for t in (getattr(q, 'texts', {}) or {2: q.text}).values():
                                add(fill(v, None, 이름=g.name, 질문=t), f'{stage}/{sit}')
                elif keys <= {'예측나이', '나이'}:             # 나이 화면: 3~14세 전부
                    for n in range(3, 15):
                        add(fill(v, None, 예측나이=n, 나이=n), f'{stage}/{sit}')
                elif keys <= {'마리'}:
                    for n in range(3, 7):
                        add(fill(v, None, 마리=n), f'{stage}/{sit}')
                elif keys <= {'수준'}:
                    for n in (1, 2, 3):
                        add(fill(v, None, 수준=n), f'{stage}/{sit}')
                elif keys <= {'고른종'}:
                    for sp in species:
                        add(fill(v, None, 고른종=sp), f'{stage}/{sit}')
    from animal20q.app import POSES
    for pose in POSES:                                  # 사진 찍을 때 포즈 이름 (큰 글씨로 말함)
        add(pose, '사진/포즈')
    need = os.path.join(store, 'voice_needed.txt')
    if os.path.exists(need):
        for ln in open(need, encoding='utf-8'):
            if '\t' in ln:
                add(ln.split('\t', 1)[1].strip(), '게임 중 필요했던 문장')
    return out


def voice_for(outdir, k, t):
    """게임과 같은 규칙: 그 문장 파일, 없으면 '그 동물은' 을 뗀 질문 녹음."""
    hit = find_voice(outdir, k)
    rest = strip_prefix(t)
    if hit is None and rest:
        hit = find_voice(outdir, voice_key(rest))
    return hit


async def make_edge(items, outdir, voice, rate, pitch):
    import edge_tts
    for i, (k, (t, _)) in enumerate(items):
        p = os.path.join(outdir, k + '.mp3')
        if voice_for(outdir, k, t):                  # 이미 있음 (어린이 녹음 wav 포함) → 건드리지 않음
            continue
        await edge_tts.Communicate(t, voice, rate=rate, pitch=pitch).save(p)
        print(f'[{i + 1}/{len(items)}] {t}')


def make_gtts(items, outdir):
    from gtts import gTTS
    for i, (k, (t, _)) in enumerate(items):
        p = os.path.join(outdir, k + '.mp3')
        if voice_for(outdir, k, t):                  # 이미 있음 (어린이 녹음 wav 포함) → 건드리지 않음
            continue
        gTTS(t, lang='ko').save(p)
        print(f'[{i + 1}/{len(items)}] {t}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default=os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    ap.add_argument('--store', default=os.path.join(os.path.expanduser('~'), '.animal20q'))
    ap.add_argument('--out', default=os.path.join(BASE, 'assets', 'voice'))
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--make', action='store_true')
    ap.add_argument('--engine', choices=['edge', 'gtts'], default='edge')
    ap.add_argument('--voice', default='ko-KR-SunHiNeural',
                    help='edge-tts 목소리 (ko-KR-SunHiNeural 여자 → pitch로 어린이처럼, ko-KR-InJoonNeural 남자)')
    ap.add_argument('--rate', default='+8%')
    ap.add_argument('--pitch', default='+40Hz', help='높을수록 어린이 같은 목소리 (+30Hz ~ +60Hz 추천)')
    ap.add_argument('--only', default='', help='이 글자가 들어간 문장만 (예: --only 질문)')
    a = ap.parse_args()
    data = load(a.data)
    lines = collect(data, a.store)
    items = sorted(lines.items(), key=lambda kv: (kv[1][1], kv[1][0]))
    if a.only:
        items = [x for x in items if a.only in x[1][0] or a.only in x[1][1]]
    os.makedirs(a.out, exist_ok=True)
    csv_path = os.path.join(BASE, 'voice_lines.csv')
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['열쇠(파일 이름)', '문장', '어디서', '파일 있음'])
        for k, (t, why) in items:
            hit = voice_for(a.out, k, t)
            w.writerow([os.path.basename(hit[1]) if hit else k + '.mp3', t, why, ('녹음' if hit[0] != 'mp3' else 'O') if hit else ''])
    have = sum(bool(voice_for(a.out, k, t)) for k, (t, _) in items)
    print(f'문장 {len(items)}개 (파일 있음 {have}개) → {csv_path}')
    if a.make:
        if a.engine == 'edge':
            asyncio.run(make_edge(items, a.out, a.voice, a.rate, a.pitch))
        else:
            make_gtts(items, a.out)
        print('완료! assets/voice 폴더를 라즈베리파이에 복사하세요.')


if __name__ == '__main__':
    main()
