"""녹음한 어린이 목소리(wav·mp3·m4a) 폴더 → assets/voice/<열쇠>.<확장자> 로 넣기.

  python3 tools/import_voices.py ~/Downloads/동물스무고개_수정문장_TTS
  python3 tools/import_voices.py <폴더> --dry-run      # 어떤 문장에 붙는지만 보기

파일 이름 규칙 (폴더 안 어디에 있어도 됨)
  1단계/B02_보통.wav       1단계 질문 B02 의 보통 말   (쉬운 = 5~6세, 보통 = 7~9세, 자세한 = 10세 이상: '질문 말투' 시트)
  2단계/<ID>_쉬운.wav      2단계 질문
  나이화면_네나이버튼.wav   아래 NAMED 표 또는 폴더 안 voice_map.csv(파일,문장) 에 적힌 문장
  <문장 그대로>.wav         파일 이름이 문장과 똑같으면 그 문장 (물음표 등은 빼도 됨)

폴더에 목록.csv (단계,ID,…,버전,문장,파일) 가 있으면 그 표의 '문장'을 믿는다.
  지금 프로그램의 문장과 글자가 다르면(예: 옛 '나랑' 문장) 넣지 않고 '옛 문장'으로 알려 준다.
이미 assets/voice 에 같은 문장 녹음이 있으면 건드리지 않는다 (--replace 로 덮어쓰기).
assets/voice/_speed.txt 에 1.2 처럼 적혀 있으면 넣을 때 그 배속으로 바꾼다 (ffmpeg 필요, 음 높이는 그대로).

질문 녹음은 "그 동물은" 없이 질문만 녹음하면 된다. 게임이 "그 동물은 …"을 말할 때 그 질문 녹음을 튼다.
녹음이 없는 문장은 지금처럼 탭 크롬 TTS가 읽는다. 결과 목록: assets/voice/_index.csv
"""
import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import unicodedata

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from animal20q.audio import VOICE_EXTS, voice_key       # noqa: E402
from animal20q.data_loader import load                  # noqa: E402

LEVEL = {'쉬운': 1, '쉬움': 1, '보통': 2, '자세한': 3, '자세히': 3}
NAMED = {                                              # 이름으로 정한 녹음 → 문장 (대사 시트의 그 줄)
    '나이화면_네나이버튼': ('나이', '실제 나이', 0),     # (단계, 상황, 0=대사 / 1=큰 글씨)
    '나이화면_실제나이': ('나이', '실제 나이', 1),
}


def nfc(t):
    return unicodedata.normalize('NFC', str(t))     # 맥 파일 이름(자모 분리) → 보통 한글


def norm(t):
    return re.sub(r'[\s?!.,~…]', '', str(t))


def build_targets(data):
    """(규칙, 키) → 문장"""
    q1 = {q.id: q for q in data.q1}
    q2 = {q.id: q for qs in data.q2.values() for q in qs}
    every = {}
    for (st, sit), (ln, q, _b) in data.lines.items():
        for col in (ln, q):
            for v in str(col or '').split('|'):
                if v.strip() and '{' not in v:
                    every[norm(v)] = v.strip()
    for q in list(q1.values()) + list(q2.values()):
        for t in (q.texts or {2: q.text}).values():
            every[norm(t)] = t
    try:                                              # 이름·나이 등이 채워진 대사까지 (make_voices 목록과 같음)
        sys.path.insert(0, os.path.join(BASE, 'tools'))
        import tempfile
        import make_voices
        for t, _ in make_voices.collect(data, tempfile.mkdtemp()).values():
            every.setdefault(norm(t), t)
    except Exception:
        pass
    return q1, q2, every


def resolve(path, rel, data, q1, q2, every, extra, listed=None):
    stem = os.path.splitext(os.path.basename(path))[0]
    parts = rel.replace('\\', '/').split('/')
    if listed is not None and rel.replace('\\', '/') in listed:
        t = listed[rel.replace('\\', '/')]
        if norm(t) in every and every[norm(t)] == t.strip():
            return t.strip(), '목록.csv'
        return None, f'옛 문장 (지금 프로그램과 다름): "{t}"'
    m = re.fullmatch(r'([A-Za-z]+\d+)_(\S+)', stem)
    if m and m.group(2) in LEVEL:
        qid, lv = m.group(1), LEVEL[m.group(2)]
        table = q2 if any(p.startswith('2단계') for p in parts) else q1
        q = table.get(qid) or (q1 | q2).get(qid)
        if q is None:
            return None, f'질문 {qid} 없음'
        t = (q.texts or {}).get(lv)
        if not t:
            return None, f'{qid} 의 {m.group(2)} 말이 질문 말투 시트에 없음'
        return t, f'{qid} {m.group(2)} 말'
    if stem in extra:
        return extra[stem], 'voice_map.csv'
    if stem in NAMED:
        st, sit, col = NAMED[stem]
        v = data.line(st, sit)[col]
        return str(v).split('|')[0].strip(), f'대사 {st}/{sit}'
    if norm(stem) in every:
        return every[norm(stem)], '파일 이름 = 문장'
    return None, '어느 문장인지 모름 (voice_map.csv 에 "파일,문장" 으로 적어 주세요)'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('folder')
    ap.add_argument('--out', default=os.path.join(BASE, 'assets', 'voice'))
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--replace', action='store_true', help='같은 문장 녹음이 이미 있어도 덮어쓰기')
    ap.add_argument('--by-order', metavar='CSV',
                    help='Narakeet "장면마다 파일 하나" ZIP처럼 파일 이름이 번호뿐일 때: 번호 순서대로 이 목록(녹음할_문장_목록.csv)의 문장에 붙임')
    a = ap.parse_args()
    data = load(os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    q1, q2, every = build_targets(data)
    extra = {}
    mp = os.path.join(a.folder, 'voice_map.csv')
    if os.path.exists(mp):
        for row in csv.reader(open(mp, encoding='utf-8-sig')):
            if len(row) >= 2 and row[0].strip() and row[0] != '파일':
                extra[os.path.splitext(row[0].strip())[0]] = row[1].strip()
    listed = None
    if a.by_order:                                     # 번호 순서 = 목록 순서
        order = [nfc(r.get('문장', '')) for r in csv.DictReader(open(a.by_order, encoding='utf-8-sig'))]
        files = []
        for root, _, fs in os.walk(a.folder):
            for f in fs:
                if f.rsplit('.', 1)[-1].lower() in VOICE_EXTS:
                    files.append(nfc(os.path.relpath(os.path.join(root, f), a.folder)))
        num = lambda f: [int(x) for x in re.findall(r'\d+', os.path.basename(f))] or [0]
        files.sort(key=num)
        if len(files) != len(order):
            print(f'  ! 파일 {len(files)}개 / 목록 {len(order)}줄 — 개수가 달라요. 앞에서부터 맞는 만큼만 붙여요.')
        listed = {f: t for f, t in zip(files, order)}
    for f in ([] if listed is not None else os.listdir(a.folder)):
        if nfc(f) == '목록.csv':
            listed = {}
            for row in csv.DictReader(open(os.path.join(a.folder, f), encoding='utf-8-sig')):
                row = {nfc(k): nfc(v or '') for k, v in row.items() if k}
                if row.get('파일') and row.get('문장'):
                    listed[row['파일'].strip()] = row['문장']
    os.makedirs(a.out, exist_ok=True)
    idx_path = os.path.join(a.out, '_index.csv')
    index = {}
    if os.path.exists(idx_path):
        for r in csv.DictReader(open(idx_path, encoding='utf-8-sig')):
            index[r['열쇠']] = r
    ok = bad = skip = 0
    tempo = 1.0
    try:
        tempo = float(open(os.path.join(a.out, '_speed.txt')).read().split()[0])
    except Exception:
        pass
    if tempo != 1.0 and not shutil.which('ffmpeg'):
        print(f'  ! ffmpeg 이 없어서 {tempo}배속으로 바꾸지 못해요 (원래 빠르기로 넣음)')
        tempo = 1.0
    done = set()
    for root, _, files in sorted(os.walk(a.folder)):
        for f in sorted(files):
            ext = f.rsplit('.', 1)[-1].lower()
            if ext not in VOICE_EXTS:
                continue
            p = os.path.join(root, f)
            rel = nfc(os.path.relpath(p, a.folder))
            text, why = resolve(nfc(p), rel, data, q1, q2, every, extra, listed)
            if text is None:
                bad += 1
                print(f'  ✗ {rel}: {why}')
                continue
            k = voice_key(text)
            have = [e for e in VOICE_EXTS if os.path.exists(os.path.join(a.out, f'{k}.{e}'))]
            if have and not a.replace and (k in done or have != ['mp3']):
                skip += 1
                print(f'  = {rel}: "{text}" 녹음이 이미 있어서 그대로 둠')
                continue
            done.add(k)
            print(f'  ✓ {rel} → "{text}"  ({why}) → {k}.{ext}')
            ok += 1
            if a.dry_run:
                continue
            for e in VOICE_EXTS:                      # 같은 문장의 옛 파일(예: edge-tts mp3)은 치움
                old = os.path.join(a.out, f'{k}.{e}')
                if e != ext and os.path.exists(old):
                    os.replace(old, old + '.old')
            dst = os.path.join(a.out, f'{k}.{ext}')
            shutil.copyfile(p, dst)
            if tempo != 1.0:                              # assets/voice/_speed.txt 와 같은 빠르기로
                tmp = dst + '.tmp.' + ext
                r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', dst, '-filter:a', f'atempo={tempo}', tmp])
                if r.returncode == 0:
                    os.replace(tmp, dst)
            index[k] = {'열쇠': k, '형식': ext, '문장': text, '원본 파일': rel}
    if not a.dry_run:
        with open(idx_path, 'w', encoding='utf-8-sig', newline='') as fh:
            w = csv.DictWriter(fh, ['열쇠', '형식', '문장', '원본 파일'])
            w.writeheader()
            for r in sorted(index.values(), key=lambda r: r['원본 파일']):
                w.writerow(r)
    print(f'넣음 {ok}개, 이미 있음 {skip}개, 못 넣음 {bad}개 → {a.out}')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
