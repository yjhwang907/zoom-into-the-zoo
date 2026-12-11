"""loop_log.csv → 보고서 표 6.2 · 부록 B 숫자.

    python3 tools/loop_report.py ~/.animal20q/loop_log.csv [다른 파일 ...] [--since 2026-12-12] [--out 결과폴더]

만드는 것:
  loop_summary.md          지연 시간(중앙값·95%), 판 수, 맞힘·놓침·틀린 추측, B2 그림자 비교
  loop_sample_25rows.csv   부록 B 에 붙일 25줄 (실제 기록에서 그대로)
"""
from __future__ import annotations

import argparse
import csv
import os
import statistics as st


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return float('nan')
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def num(r, k):
    try:
        return float(r[k])
    except (KeyError, ValueError, TypeError):
        return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+')
    ap.add_argument('--since', default='', help='이 날짜(YYYY-MM-DD) 이후 기록만')
    ap.add_argument('--out', default='.')
    a = ap.parse_args(argv)
    rows = []
    for f in a.files:
        with open(f, encoding='utf-8') as fh:
            rows += [r for r in csv.DictReader(fh) if r.get('time', '') >= a.since]
    os.makedirs(a.out, exist_ok=True)

    ans = [r for r in rows if r['event'] == 'answer']
    view = [v for v in (num(r, 'view_ms') for r in ans) if v is not None]
    pub = [v for v in (num(r, 'publish_ms') for r in ans) if v is not None]
    eng = [v for v in (num(r, 'engine_ms') for r in ans) if v is not None]
    sessions = {}
    for r in rows:
        sessions.setdefault(r['session'], []).append(r)
    ends = [r for r in rows if r['event'] == 'session_end']
    won = sum(r['outcome'] == 'won' for r in ends)
    lost = sum(r['outcome'] == 'lost' for r in ends)
    quit_ = sum(r['outcome'] == 'quit' for r in ends)
    guesses = [r for r in rows if r['event'] == 'guess']
    wrong = sum(r['outcome'] == 'wrong' for r in guesses)

    # B2 그림자: 정답을 아는 판에서, B2(엄격 필터)가 판 끝까지 정답을 살려 두었나
    b2_keep = b2_n = 0
    for sid, rs in sessions.items():
        truth = next((r['truth'] for r in rs if r.get('truth')), '')
        last = [r for r in rs if r['event'] == 'answer']
        if not truth or not last:
            continue
        b2_n += 1
        lr = last[-1]
        alive = int(lr['b2_alive'] or 0)
        b2_keep += int(alive >= 1 and lr['b2_guess'] in ('', truth))

    def ms(xs):
        return (f'중앙값 {st.median(xs):.1f} ms · 95% {pct(xs, 0.95):.1f} ms · 최대 {max(xs):.1f} ms (n={len(xs)})'
                if xs else '기록 없음')

    t0 = min((r['time'] for r in rows), default='')
    t1 = max((r['time'] for r in rows), default='')
    lines = [
        '# Loop log 요약', '',
        f'- 파일: {", ".join(a.files)}',
        f'- 기간: {t0} ~ {t1}',
        f'- 기록 줄 수: {len(rows)} (답 {len(ans)}, 추측 {len(guesses)}, 뒤로가기 {sum(r["event"] == "back" for r in rows)})',
        f'- 판: 끝까지 간 판 {len(ends)} = 맞힘 {won} · 놓침(못 맞힘) {lost} · 중간에 끝 {quit_}',
        f'- 맞힘 비율 (끝까지 간 판 중, 중간에 끝 제외): '
        + (f'{won / (won + lost) * 100:.1f}%' if won + lost else '—'),
        f'- 틀린 추측: {wrong} / 추측 {len(guesses)}',
        '',
        '## 지연 시간 (버튼 신호 → 다음 화면)',
        f'- 계산만 (engine_ms): {ms(eng)}',
        f'- 화면 내용 결정까지 (view_ms): {ms(view)}',
        f'- 태블릿으로 보내기까지 (publish_ms): {ms(pub)}',
        '',
        '## B2 그림자 기준선 (같은 답으로 엄격 필터를 함께 계산)',
        (f'- 정답을 아는 판 {b2_n}판 중 B2가 마지막 답까지 정답을 남겨 둔 판: {b2_keep}판 ({b2_keep / b2_n * 100:.1f}%)'
         if b2_n else '- 정답을 아는 판이 없음'),
        '',
        '※ publish_ms 는 파이가 태블릿으로 화면을 보낸 시점까지예요. 태블릿 크롬이 그리는 시간(보통 수십 ms)은 들어 있지 않아요.',
    ]
    open(os.path.join(a.out, 'loop_summary.md'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    sample = [r for r in rows][:25]
    if sample:
        with open(os.path.join(a.out, 'loop_sample_25rows.csv'), 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(sample[0].keys()))
            w.writeheader()
            w.writerows(sample)
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
