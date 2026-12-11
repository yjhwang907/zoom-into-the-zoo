"""가상 아이 시뮬레이션 (웹 시제품 simulate()와 같은 아이 모델).

python -m animal20q.sim --data data/Animal_20Q_RaspberryPi_Data.xlsx --runs 3
"""
from __future__ import annotations

import argparse
import random
import time

from .data_loader import load
from .engine import Engine, UNKNOWN

NZ = {'쉬움': 0.5, '보통': 1.0, '어려움': 1.8}
UK = {'쉬움': 0.02, '보통': 0.05, '어려움': 0.15}


def play_one(E: Engine, gi: int, si: int, mode: str, noise: float, rng: random.Random, truthful=False, start_L=None):
    """한 판. truthful=True면 모르겠어요·틀린 답 없이 사실대로만 답한다."""
    S = E.new_state(start_L if start_L is not None else 1 + rng.randrange(3), mode)
    S.learn = False
    child = {}

    def answer_of(q, shown):
        if q.id in child:
            return child[q.id]
        k = E.k_of(q, shown)
        ts = E.tset(q, gi, shown)
        if q.t == 'dyn':
            a = (ts[0] if truthful else rng.choice(ts)) if ts else UNKNOWN
        else:
            a = (ts[0] if truthful else rng.choice(ts)) if ts else (0 if truthful else rng.randrange(k))
        if a != UNKNOWN and not truthful:
            if rng.random() < UK[q.rel]:
                a = UNKNOWN
            elif rng.random() < noise * NZ[q.rel]:
                a = rng.choice([x for x in range(k) if x != a])
        child[q.id] = a
        return a

    won = False
    reask = 0
    for _ in range(60):
        act = E.next_action(S)
        if act['type'] == 'summary':
            continue
        if act['type'] == 'guess':
            res = E.guess_result(S, act['gi'], act['gi'] == gi, act['last'])
            if res == 'won':
                won = True
                break
            if res == 'lost':
                break
            continue
        q = act['q']
        rt = 4.0 if truthful else 3 + rng.random() * 4
        ev = E.record(S, q, answer_of(q, act['shown']), rt, None, act['shown'])
        if 'contradiction' in ev:
            c = ev['contradiction']
            reask += 1
            if c.get('reask') is not None:
                E.record(S, c['reask'], answer_of(c['reask'], c['shown']), 4, c['idx'], c['shown'])
            else:                         # "아까 ~라고 했지?" → 아이는 (대체로) 사실대로 맞다/아니다
                r = S.answers[c['idx']]
                ts = E.tset(E.QI[r.q], gi, r.shown)
                agree = ts is None or r.ans in ts
                if not truthful and rng.random() < noise:
                    agree = not agree
                E.record_confirm(S, c['idx'], agree, 4)
    sp2 = None
    g = E.G[gi]
    if won and len(g.species) > 1:
        ans2 = []
        for _ in range(int(E.c['stage2_max_q'])):
            p = E.sp2_post(g.name, ans2)
            if max(p) >= E.c['stage2_stop']:
                break
            q = E.sp2_choose(g.name, ans2, mode)
            if not q:
                break
            ts = q.truth[si]
            a = ts[0] if ts else (0 if truthful else rng.randrange(2))
            if not truthful and rng.random() < noise * NZ.get(q.rel, 1):
                a = 1 - a
            ans2.append((q.id, a))
        p = E.sp2_post(g.name, ans2)
        sp2 = p.index(max(p)) == si
    return dict(won=won, q=S.q_count, sp2=sp2, reask=reask)


def simulate(E: Engine, mode: str, noise: float, reps=5, rng=None):
    rng = rng or random.Random()
    E.rng = rng
    r = dict(games=0, win=0, qs=0, sp2=0, sp2n=0, reask=0)
    for gi, g in enumerate(E.G):
        for si in range(len(g.species)):
            for _ in range(reps):
                o = play_one(E, gi, si, mode, noise, rng)
                r['games'] += 1
                r['qs'] += o['q']
                r['reask'] += o['reask']
                if o['won']:
                    r['win'] += 1
                if o['sp2'] is not None:
                    r['sp2n'] += 1
                    r['sp2'] += o['sp2']
    return r


def truthful_all(E: Engine, mode: str, rng=None):
    rng = rng or random.Random(1)
    E.rng = rng
    win = sp2 = sp2n = 0
    qs = []
    for gi, g in enumerate(E.G):
        for si in range(len(g.species)):
            o = play_one(E, gi, si, mode, 0, rng, truthful=True, start_L=2)
            win += o['won']
            qs.append(o['q'])
            if o['sp2'] is not None:
                sp2n += 1
                sp2 += o['sp2']
    return dict(win=win, total=len(qs), sp2=sp2, sp2n=sp2n, avg_q=sum(qs) / len(qs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='data/Animal_20Q_RaspberryPi_Data.xlsx')
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--reps', type=int, default=5)
    a = ap.parse_args()
    data = load(a.data)
    E = Engine(data, learn_table={})
    for mode in ('game', 'eval'):
        t = truthful_all(E, mode)
        print(f"[사실대로] {mode}: 1단계 {t['win']}/{t['total']}, 2단계 {t['sp2']}/{t['sp2n']}, 평균 질문 {t['avg_q']:.1f}")
    print('| noise | 모드 | AI 승률 | 평균 질문 | 2단계 종 정답 | 재질문/판 |')
    print('|---|---|---|---|---|---|')
    for noise in (0.0, 0.1, 0.2):
        for mode in ('game', 'eval'):
            t0 = time.time()
            acc = dict(games=0, win=0, qs=0, sp2=0, sp2n=0, reask=0)
            for run in range(a.runs):
                r = simulate(E, mode, noise, a.reps, random.Random(1000 + run))
                for k in acc:
                    acc[k] += r[k]
            print(f"| {int(noise*100)}% | {mode} | {acc['win']/acc['games']*100:.0f}% | {acc['qs']/acc['games']:.1f} | "
                  f"{acc['sp2']/max(1,acc['sp2n'])*100:.0f}% | {acc['reask']/acc['games']:.2f} |  ({time.time()-t0:.0f}s)")


if __name__ == '__main__':
    main()
