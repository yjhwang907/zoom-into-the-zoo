"""나이 추정 모델 정기 학습 + 평가 (직원·팀용). 일주일에 한 번(또는 진짜 자료 50명 늘 때마다) 돌린다.

정해 둔 방법 (docs/나이추정_머신러닝_결과.md)
  모델: 다항 로지스틱 회귀 (나이 3~14세 12반, animal20q/age_lr.py)
  학습 자료: 기준 가상 아이 2만 명 + 모인 진짜 자료 × 20 (가중치)
  평가: 아래 규칙 (날짜로 나눔). 새 모델이 지금 모델보다 나이 오차(MAE)가 0.05살 넘게 나빠지면 저장하지 않음.
게임 중에도 실제 나이를 저장할 때마다 자동으로 다시 학습하지만, 성능 확인은 이 스크립트로 한다.

    python -m animal20q.age_train                    # ~/.animal20q/age_samples.jsonl 로 평가 후 학습·저장
    python -m animal20q.age_train --simulate 300     # 가짜 아이 300명으로 흐름 시험 (실제 기록은 안 건드림)

평가 방법 (제안서와 같은 규칙)
  - 날짜로 나눔: 마지막 날짜 = 잠긴 테스트, 그 앞 = 학습. 날짜가 하나뿐이면 마지막 30%를 테스트로.
  - 비교: A0 키 고정 구간 / 기준 자료만(학습 전) / 학습 모델 (키만 · 얼굴만 · 키+얼굴)
  - 지표: 연령대 정확도, macro-F1, 실제보다 어려운 수준으로 시작한 비율
  - Δ = macro-F1(학습 모델 키+얼굴) − macro-F1(A0), 테스트 표본 부트스트랩 95% 구간
게임 중에도 보호자가 나이대를 알려 줄 때마다 자동으로 다시 학습하지만, 평가는 이 스크립트로 한다.
"""
from __future__ import annotations

import argparse
import os
import random

import numpy as np

from . import age_model as AM

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(BASE, 'data', AM.REF_FILE)
SYN = os.path.join(BASE, 'data', 'age_synth_v2.npz')
DEF = os.path.join(BASE, 'data', 'age_lr_default.json')


def lr_model(params_path=None):
    from .age_lr import AgeLR
    return AgeLR.load(REF, params_path, SYN, DEF)


def age_scores(S, model):
    """실제 나이가 있는 표본으로 나이 맞히기 성능: 정확히 / ±1살 / 평균 오차(살)"""
    S = [s for s in S if s.get('age') is not None]
    if not S:
        return None
    d = []
    for s in S:
        r = model.predict(s)
        if r.get('ok'):
            d.append(abs(min(14, max(3, round(r['age']))) - int(s['age'])))
    d = np.array(d)
    return dict(n=len(d), exact=float(np.mean(d == 0)), within1=float(np.mean(d <= 1)), mae=float(np.mean(d)))


def macro_f1(y, p):
    fs = []
    for b in AM.BANDS:
        tp = sum(1 for a, c in zip(y, p) if a == b and c == b)
        fp = sum(1 for a, c in zip(y, p) if a != b and c == b)
        fn = sum(1 for a, c in zip(y, p) if a == b and c != b)
        if tp + fp + fn == 0:
            continue
        fs.append(2 * tp / (2 * tp + fp + fn))
    return float(np.mean(fs)) if fs else 0.0


def scores(y, p):
    y, p = list(y), list(p)
    return dict(acc=float(np.mean([a == c for a, c in zip(y, p)])) if y else 0.0, f1=macro_f1(y, p),
                hard=float(np.mean([c > a for a, c in zip(y, p)])) if y else 0.0)


def split_by_date(S):
    dates = sorted({s.get('date', '') for s in S})
    if len(dates) >= 2:
        last = dates[-1]
        return [s for s in S if s.get('date') != last], [s for s in S if s.get('date') == last], f'날짜 기준 (테스트 = {last})'
    k = max(1, int(len(S) * 0.7))
    return S[:k], S[k:], '날짜가 하나뿐 → 순서대로 앞 70% 학습 / 뒤 30% 테스트'


def simulate(n, seed=1, bias=None, noise=None):
    """기준 자료에서 가짜 아이를 뽑는다. 카메라 측정은 기준 자료와 일부러 다르게(bias) + 흔들리게(noise) 만든다."""
    rng = random.Random(seed)
    ref = AM.load_reference(REF)
    bias = bias or {'height': 1.0, 'face_w': 0.9, 'ipd': -0.15}       # 예: 얼굴 윤곽점이 광대보다 9mm 바깥
    noise = noise or {'height': 1.5, 'face_w': 0.6, 'ipd': 0.35}
    weights = {a: (1.0 if 6 <= a <= 10 else 0.6) for a in AM.AGES}     # 부스에 오는 나이 분포 (가정)
    ages = rng.choices(AM.AGES, [weights[a] for a in AM.AGES], k=n)
    out = []
    for i, a in enumerate(ages):
        sex = rng.choice(['남', '여'])
        s = dict(date=f'2026-12-{1 + i * 5 // n:02d}', band=AM.band_of_age(a), age=a)
        for f in AM.FEATURES:
            mu, sd, _ = ref[(a, sex, f)]
            s[f] = rng.gauss(mu, sd) + bias[f] + rng.gauss(0, noise[f])
        if rng.random() < 0.15:                       # 얼굴이 안 잡힌 아이
            s['face_w'] = s['ipd'] = None
        out.append(s)
    return out


def evaluate(S, B=2000, seed=0, log=print):
    train, test, how = split_by_date(S)
    log(f'표본 {len(S)}명 · 학습 {len(train)} / 테스트 {len(test)} · {how}')
    if not test or not train:
        log('표본이 너무 적어서 평가를 건너뛰어요.')
        return None
    y = [s['band'] for s in test]
    rows, preds = [], {}
    preds['A0 키 고정 구간'] = [AM.band_from_height_cutoffs(s['height']) for s in test]
    ref = AM.load_reference(REF)
    for name, use, learn in [('기준 자료만 (키+얼굴, 학습 전)', AM.FEATURES, False),
                             ('학습 · 키만', ('height',), True),
                             ('학습 · 얼굴만 (얼굴너비+눈동자)', ('face_w', 'ipd'), True),
                             ('학습 · 키+얼굴', AM.FEATURES, True)]:
        m = AM.AgeModel(ref)
        m.use = use
        if learn:
            m.fit(train)
        pp = []
        for s in test:
            r = m.predict(s)
            pp.append(r['band'] if r.get('ok') else AM.band_from_height_cutoffs(s['height']))
        preds[name] = pp
    lr = lr_model(None).fit(train)                    # 정해 둔 방법
    preds['로지스틱 회귀 (기준+진짜×20)'] = [lr.predict(s)['band'] for s in test]
    log(f"\n{'방식':<30}{'정확도':>8}{'macro-F1':>10}{'어렵게 시작':>12}")
    for name, pp in preds.items():
        sc = scores(y, pp)
        rows.append((name, sc))
        log(f"{name:<30}{sc['acc']:>8.1%}{sc['f1']:>10.3f}{sc['hard']:>12.1%}")
    # Δ 부트스트랩
    rng = np.random.default_rng(seed)
    a0, mm = preds['A0 키 고정 구간'], preds['로지스틱 회귀 (기준+진짜×20)']
    d0 = scores(y, mm)['f1'] - scores(y, a0)['f1']
    ds = []
    n = len(y)
    for _ in range(B):
        idx = rng.integers(0, n, n)
        yy = [y[i] for i in idx]
        ds.append(macro_f1(yy, [mm[i] for i in idx]) - macro_f1(yy, [a0[i] for i in idx]))
    lo, hi = np.percentile(ds, [2.5, 97.5])
    sc = age_scores(test, lr)
    if sc:
        log(f"\n나이(살) 맞히기 · 로지스틱 회귀: 정확히 {sc['exact']:.1%} · ±1살 {sc['within1']:.1%} · 평균 오차 {sc['mae']:.2f}살 (테스트 {sc['n']}명)")
    log(f'\nΔ macro-F1 (로지스틱 회귀 − A0) = {d0:+.3f}  (부트스트랩 95% 구간 {lo:+.3f} ~ {hi:+.3f}, 테스트 {n}명)')
    if n < 30:
        log('※ 테스트 표본이 30명보다 적어요. 의미 있는 개선이라고 주장하지 말고 기술 통계로만 보고하세요.')
    return dict(rows=rows, delta=d0, ci=(float(lo), float(hi)), n_test=n)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='animal20q.age_train')
    ap.add_argument('--store', default=os.path.join(os.path.expanduser('~'), '.animal20q'))
    ap.add_argument('--simulate', type=int, default=0, help='가짜 아이 N명으로 시험 (저장소는 건드리지 않음)')
    ap.add_argument('--no-save', action='store_true', help='평가만 하고 age_model.json 은 그대로')
    a = ap.parse_args(argv)
    if a.simulate:
        S = simulate(a.simulate)
        print(f'[시뮬레이션] 가짜 아이 {len(S)}명 (카메라 보정 차이: 얼굴너비 +0.9cm 등을 일부러 넣음)')
    else:
        S = [s for s in AM.load_samples(os.path.join(a.store, 'age_samples.jsonl')) if s.get('height')]
    if not S:
        print('아직 학습 자료가 없어요. 게임 끝에 보호자가 나이대를 알려 주면 쌓여요.')
        return
    evaluate(S)
    path = os.path.join(a.store, 'age_model.json')
    old = lr_model(path)
    m = lr_model(None).fit(S)
    print('\n전체로 다시 학습:', m.summary())
    _, test, _ = split_by_date(S)
    so, sn = age_scores(test, old), age_scores(test, m)
    if so and sn:
        print(f"지금 모델 평균 오차 {so['mae']:.2f}살 → 새 모델 {sn['mae']:.2f}살 (최근 날짜 {sn['n']}명 기준)")
    if not a.simulate and not a.no_save:
        if so and sn and sn['mae'] > so['mae'] + 0.05:
            print('새 모델이 더 나빠서 저장하지 않았어요. 자료(실제 나이 입력)가 이상하지 않은지 확인해 주세요.')
        else:
            m.save(path)
            print('저장:', path)


if __name__ == '__main__':
    main()
