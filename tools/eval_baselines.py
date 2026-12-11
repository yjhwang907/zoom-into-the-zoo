"""동물 모델 vs B1 고정 순서 · B2 엄격 필터 — 가상 아이 시뮬레이션 (보고서 표 2 · 5.3).

    python3 tools/eval_baselines.py [--out docs/평가결과] [--reps 20] [--seed 7]

평가 모드(최대 20문제, 추측 3번), 학습표 비움(학습 전 상태), 37종 × reps 판.
발표(12/8) 숫자와 똑같이 나오도록 방법마다 난수 하나(seed 7)를 처음부터 이어 쓴다.
그래서 세 방법의 판은 짝이 아니다 → 차이 검정은 짝 없는(독립) 두 비율 비교로 한다.
결과:
  baseline_games.csv     판마다 한 줄 (원자료)
  baseline_summary.csv   방법·노이즈별 성공률 + 부트스트랩 95% CI
  baseline_tests.csv     우리 − B1/B2 차이, 독립 부트스트랩 95% CI, 한쪽 p값(부트스트랩·두 비율 z검정)
  baseline_per_animal.csv  동물(23종류)별 성공률 (노이즈 10%)
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from animal20q import sim  # noqa: E402
from animal20q.data_loader import load  # noqa: E402
from animal20q.engine import Engine  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FixedOrder(Engine):
    """B1: 질문을 정보량으로 고르지 않고 질문표 순서대로 (확률 계산·추측 규칙은 같음)."""

    def choose_q(self, S, p, gain_min=None):
        L = self.lvl(S)
        for q in self.Q1:
            if q.id in S.asked or q.grp in S.block_grp or q.lv > L + 1:
                continue
            if L == 1 and q.t == 'mc' and len(q.opts) > 3:
                continue
            shown = None
            if q.t == 'dyn':
                shown = tuple(q.opts[:4])
                if len(shown) < 2:
                    continue
            return dict(q=q, g=1.0, raw=1.0, shown=shown)
        return None


class Strict(Engine):
    """B2: 처음 설계(엄격 필터). 답과 안 맞는 동물은 바로 탈락 — 아이 실수를 확률로 봐주지 않음.
    질문 고르기(정보량)·추측 규칙은 우리 모델과 같다."""

    def ans_prob(self, q, gi, a, L, use_learn=True, shown=None):
        k = self.k_of(q, shown)
        ts = self.tset(q, gi, shown)
        if not ts or len(ts) >= k:
            return 1.0 / k
        return 1.0 / len(ts) if a in ts else 1e-12


METHODS = (('ours', Engine), ('B1', FixedOrder), ('B2', Strict))


def run(data, cls, noise, reps, seed):
    E = cls(data, learn_table={})
    rng = random.Random(seed)
    E.rng = rng
    out = []
    for gi, g in enumerate(E.G):
        for si in range(len(g.species)):
            for rep in range(reps):
                o = sim.play_one(E, gi, si, 'eval', noise, rng)
                out.append(dict(group=g.name, species=g.species[si], rep=rep, won=int(o['won']), questions=o['q']))
    return out


def boot_ci(x, B, rng):
    n = len(x)
    b = x[rng.integers(0, n, (B, n))].mean(axis=1)
    return np.percentile(b, [2.5, 97.5])


def ztest_one_sided(x, y):
    """두 비율 z검정 (합동 분산), H1: p_x > p_y. (z, p)"""
    n1, n2 = len(x), len(y)
    p1, p2 = x.mean(), y.mean()
    pp = (x.sum() + y.sum()) / (n1 + n2)
    se = math.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n2))
    if se == 0:
        return float('nan'), float('nan')
    z = (p1 - p2) / se
    return z, 0.5 * math.erfc(z / math.sqrt(2))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(BASE, 'docs', '평가결과'))
    ap.add_argument('--reps', type=int, default=20)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--noises', default='0,0.1,0.2')
    ap.add_argument('--B', type=int, default=10000)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    data = load(os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    games, summ, tests = [], [], []
    per_animal = {}
    for noise in (float(x) for x in a.noises.split(',')):
        res = {}
        for name, cls in METHODS:
            rows = run(data, cls, noise, a.reps, a.seed)
            for r in rows:
                games.append(dict(method=name, noise=noise, **r))
            w = np.array([r['won'] for r in rows])
            q = np.array([r['questions'] for r in rows])
            res[name] = w
            lo, hi = boot_ci(w, a.B, np.random.default_rng(0))
            summ.append(dict(method=name, noise=noise, n=len(w), success=round(w.mean(), 4), ci_lo=round(lo, 4),
                             ci_hi=round(hi, 4), mean_questions=round(q.mean(), 2),
                             mean_questions_when_won=round(q[w == 1].mean(), 2) if w.any() else ''))
            print(f'노이즈 {noise:.0%} {name:4s} 성공 {w.mean():.1%} [{lo:.1%}, {hi:.1%}] n={len(w)} 평균 질문 {q.mean():.1f}',
                  flush=True)
            if abs(noise - 0.1) < 1e-9:
                for r in rows:
                    per_animal.setdefault(r['group'], {}).setdefault(name, []).append(r['won'])
        for b in ('B1', 'B2'):
            x, y = res['ours'], res[b]
            d = x.mean() - y.mean()
            rng = np.random.default_rng(1)
            n = len(x)
            bd = x[rng.integers(0, n, (a.B, n))].mean(axis=1) - y[rng.integers(0, n, (a.B, n))].mean(axis=1)
            lo, hi = np.percentile(bd, [2.5, 97.5])
            p_boot = float((bd <= 0).mean())                     # H1: Δ > 0 (한쪽)
            z, p_z = ztest_one_sided(x, y)
            tests.append(dict(noise=noise, comparison=f'ours - {b}', n_each=n, delta=round(d, 4),
                              ci_lo=round(lo, 4), ci_hi=round(hi, 4), bootstrap_B=a.B,
                              p_one_sided_bootstrap=('<%g' % (1 / a.B)) if p_boot == 0 else p_boot,
                              z=round(z, 2), p_one_sided_z=f'{p_z:.2e}'))
            print(f'   Δ ours−{b} = {d * 100:+.1f}%p [{lo * 100:+.1f}, {hi * 100:+.1f}]  '
                  f'한쪽 p: 부트스트랩 {"<%g" % (1 / a.B) if p_boot == 0 else f"{p_boot:.4f}"}, z={z:.2f} p={p_z:.2e}',
                  flush=True)

    def dump(name, rows):
        with open(os.path.join(a.out, name), 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    dump('baseline_games.csv', games)
    dump('baseline_summary.csv', summ)
    dump('baseline_tests.csv', tests)
    dump('baseline_per_animal.csv', [dict(group=g, n=len(v['ours']), **{m: round(sum(v[m]) / len(v[m]), 3) for m in v})
                                     for g, v in per_animal.items()])
    print('저장:', a.out)


if __name__ == '__main__':
    main()
