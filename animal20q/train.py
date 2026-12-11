"""우리가 직접 하는 머신러닝: 기록된 게임으로 엔진을 학습하고, 학습 전후를 비교한다.

  python -m animal20q.train                         # ~/.animal20q 의 기록으로 학습 + 리포트
  python -m animal20q.train --simulate 300          # (시험용) 가상 아이 300판을 만들어서 학습해 보기
  python -m animal20q.train --dry-run               # 저장하지 않고 결과만 보기

학습 자료: sessions.jsonl 중 정답(대표 동물)을 아는 판 — 학습 모드 판, AI가 맞힌 판, 진 뒤 정답을 알려 준 판.
배우는 것
  1) 답 횟수표 (대표 동물 × 질문 × 답)       → learn.json         "이 동물을 본 아이들은 실제로 이렇게 답하더라"
  2) 아이 답 신뢰도 (관찰 난이도 × 나이대)    → learned.json rel_pc  "쉬운 관찰도 5~6세는 이만큼 틀리더라"
  3) '예' 쏠림 (나이대별)                      → learned.json yes_bias_band
  4) 추측 기준 (확률·1·2등 차이·최소 질문 수) → learned.json guess_*  기록을 다시 돌려 보며 가장 좋은 값
  5) 문장별 성공률 (쉬운 말·보통 말·자세한 말) → learn.json _wording   다음 게임에서 톰슨 샘플링으로 고름
평가: 5겹 교차검증(학습에 안 쓴 판으로 시험)으로 '학습 전(기본값)'과 '학습 후'를 비교한다.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import random
import time
from collections import defaultdict

from .data_loader import load
from .engine import Answer, Engine, UNKNOWN

BANDS = (1, 2, 3)
TIERS = ('쉬움', '보통', '어려움')


# ---------------------------------------------------------------------- 자료 읽기
def load_games(store: str, data, include_sim=False) -> list[dict]:
    files = ['sessions.jsonl'] + (['sim_sessions.jsonl'] if include_sim else [])
    games = []
    for fn in files:
        p = os.path.join(store, fn)
        if not os.path.exists(p):
            continue
        for ln in open(p, encoding='utf-8'):
            try:
                g = json.loads(ln)
            except Exception:
                continue
            if g.get('truth') not in data.gi or not g.get('answers'):
                continue
            ans = [a for a in g['answers'] if a.get('q') in data.qi]
            if ans:
                g['answers'] = ans
                g['gi'] = data.gi[g['truth']]
                g['src'] = fn
                games.append(g)
    return games


def to_state(E: Engine, g: dict, upto: int | None = None):
    S = E.new_state(float(g.get('start_band') or 2), 'eval')
    S.learn = True
    for r in g['answers'][:upto]:
        a = Answer(r['q'], int(r['a']), float(r.get('rt', 4)), tuple(r['shown']) if r.get('shown') else None,
                   valid=bool(r.get('valid', True)), confirm=bool(r.get('confirm', False)),
                   band=int(r.get('band', 2)), v=int(r.get('v', 2)))
        S.answers.append(a)
        if not a.confirm:
            S.q_count += 1
    if g['answers']:
        S.L = float(g['answers'][min(len(g['answers']), upto or len(g['answers'])) - 1].get('band', S.L))
    return S


# ---------------------------------------------------------------------- 학습
def fit(E0: Engine, games: list[dict], m=15.0) -> tuple[dict, dict]:
    """→ (learned 파라미터, 답 횟수표)"""
    c = E0.c
    corr = defaultdict(lambda: [0, 0])          # (tier, band) → [맞음, 전체]
    noq = defaultdict(lambda: [0.0, 0])         # band → [Σ(예 − (1−pc)), 개수]
    table: dict = {'_games': 0, '_wording': {}}
    for g in games:
        gi = g['gi']
        name = E0.G[gi].name
        table['_games'] += 1
        for r in g['answers']:
            if r.get('confirm'):
                continue
            q = E0.QI[r['q']]
            a = int(r['a'])
            band = int(r.get('band', 2))
            shown = tuple(r['shown']) if r.get('shown') else None
            ts = E0.tset(q, gi, shown)
            ok = a != UNKNOWN and float(r.get('rt', 4)) <= c['slow_sec'] and (ts is None or a in ts)
            cell = table['_wording'].setdefault(q.id, {}).setdefault(f"{band}:{int(r.get('v', 2))}", [0, 0])
            cell[0 if ok else 1] += 1
            if a == UNKNOWN:
                continue
            if q.t != 'dyn':
                arr = table.setdefault(name, {}).setdefault(q.id, [0] * E0.k_of(q))
                if a < len(arr):
                    arr[a] += 1
            if not ts:
                continue
            if q.t == 'yn' and ts == (1,):
                pc0 = c['rel_pc'].get(q.rel, 0.85)
                noq[band][0] += (1.0 if a == 0 else 0.0) - (1 - pc0)
                noq[band][1] += 1
            else:
                corr[(q.rel, band)][0] += a in ts
                corr[(q.rel, band)][1] += 1
    rel_pc = {}
    for t in TIERS:
        rel_pc[t] = {}
        for b in BANDS:
            k, n = corr[(t, b)]
            prior = c['rel_pc'].get(t, 0.85)
            rel_pc[t][str(b)] = round(max(c['pc_min'], min(0.99, (prior * m + k) / (m + n))), 4)
    yb = {}
    for b in BANDS:
        s, n = noq[b]
        yb[str(b)] = round(max(0.0, min(0.4, (c['yes_bias'] * m + s) / (m + n))), 4)
    learned = dict(rel_pc=rel_pc, yes_bias_band=yb,
                   counts={'reliability': {f'{t}:{b}': corr[(t, b)] for t in TIERS for b in BANDS},
                           'no_questions': {str(b): noq[b][1] for b in BANDS}})
    return learned, table


def replay_policy(E: Engine, games: list[dict], thr, margin, min_q, table_minus=None):
    """기록된 답 순서를 다시 돌리며 '이 기준이면 언제 무엇을 찍었을까?'"""
    res = []
    for g in games:
        if table_minus:
            table_minus(g, -1)
        n = len([r for r in g['answers'] if not r.get('confirm')])
        guess, at = None, n
        k_valid = 0
        for k in range(1, len(g['answers']) + 1):
            if g['answers'][k - 1].get('confirm'):
                continue
            k_valid += 1
            S = to_state(E, g, k)
            p = E.posterior(S)
            o = sorted(range(len(p)), key=lambda i: -p[i])
            if k_valid >= min_q and p[o[0]] >= thr and p[o[0]] - p[o[1]] >= margin:
                guess, at = o[0], k_valid
                break
        if guess is None:
            S = to_state(E, g)
            p = E.posterior(S)
            guess = max(range(len(p)), key=lambda i: p[i])
        if table_minus:
            table_minus(g, +1)
        res.append((guess == g['gi'], at))
    acc = sum(r[0] for r in res) / max(1, len(res))
    mq = sum(r[1] for r in res) / max(1, len(res))
    early_wrong = sum(1 for ok, at in res if not ok and at <= 5) / max(1, len(res))
    return acc, mq, early_wrong


def final_metrics(E: Engine, games: list[dict]):
    top1 = 0
    ll = 0.0
    for g in games:
        p = E.posterior(to_state(E, g))
        top1 += max(range(len(p)), key=lambda i: p[i]) == g['gi']
        ll += math.log(max(p[g['gi']], 1e-9))
    n = max(1, len(games))
    return top1 / n, ll / n


def make_minus(table: dict, E: Engine):
    def f(g, sign):
        name = E.G[g['gi']].name
        for r in g['answers']:
            if r.get('confirm') or int(r['a']) == UNKNOWN:
                continue
            q = E.QI[r['q']]
            if q.t == 'dyn':
                continue
            arr = table.get(name, {}).get(q.id)
            if arr and int(r['a']) < len(arr):
                arr[int(r['a'])] = max(0, arr[int(r['a'])] + sign)
    return f


def tune(E: Engine, games, cost_per_q=0.015):
    """한 판씩 빼고(그 판의 답은 횟수표에서 잠시 지우고) 다시 돌려 보며 기준값을 고른다."""
    best = None
    minus = make_minus(E.learn_table, E)
    for thr in (0.8, 0.85, 0.9, 0.95):             # 성급한 추측이 문제였으니 최소 질문 4개·확률 0.8 아래로는 내려가지 않게
        for margin in (0.3, 0.45, 0.6):
            for mq in (4, 5, 6):
                acc, q, ew = replay_policy(E, games, thr, margin, mq, minus)
                score = acc - cost_per_q * q
                if best is None or score > best[0]:
                    best = (score, thr, margin, mq, acc, q, ew)
    return best


def crossval(data, games, folds=5, seed=0):
    rng = random.Random(seed)
    idx = list(range(len(games)))
    rng.shuffle(idx)
    parts = [idx[i::folds] for i in range(folds)]
    base_E = Engine(data, {})
    out = defaultdict(list)
    for f in range(folds):
        test = [games[i] for i in parts[f]]
        trn = [games[i] for j in range(folds) if j != f for i in parts[j]]
        if not test or not trn:
            continue
        learned, table = fit(base_E, trn)
        E_tr = Engine(data, table, learned=learned)
        b = final_metrics(base_E, test)
        t = final_metrics(E_tr, test)
        c = base_E.c
        pb = replay_policy(base_E, test, c['guess_threshold'], c['guess_margin'], c['guess_min_q'])
        pt = replay_policy(E_tr, test, c['guess_threshold'], c['guess_margin'], c['guess_min_q'])
        for k, v in (('base_top1', b[0]), ('base_ll', b[1]), ('tr_top1', t[0]), ('tr_ll', t[1]),
                     ('base_guess', pb[0]), ('base_q', pb[1]), ('base_early', pb[2]),
                     ('tr_guess', pt[0]), ('tr_q', pt[1]), ('tr_early', pt[2])):
            out[k].append(v)
    return {k: sum(v) / len(v) for k, v in out.items()}


# ---------------------------------------------------------------------- 가상 자료 (시험용)
def simulate(data, n, noise=0.2, yes=0.25, seed=1, perturb=0.0):
    """perturb: 예/아니요 정답표 칸 중 이 비율을 '아이들이 다르게 알고 있는' 칸으로 뒤집음
    (엑셀 정답표와 아이들의 실제 생각이 다를 때 → 답 횟수표 학습이 도움이 되는지 보기)"""
    from .sim import NZ, UK
    rng = random.Random(seed)
    E = Engine(data, {}, rng)
    flip = {(gi, q.id) for q in E.Q1 if q.t == 'yn' for gi in range(len(E.G))
            if q.truth[gi] is not None and rng.random() < perturb}
    games = []
    for k in range(n):
        gi = rng.randrange(len(E.G))
        band = 1 + rng.randrange(3)
        S = E.new_state(float(band), 'train')
        S.train, S.learn = True, False
        child, recs = {}, []
        for _ in range(40):
            act = E.next_action(S)
            if act['type'] == 'summary':
                continue
            if act['type'] != 'ask':
                break
            q, sh = act['q'], act['shown']
            if q.id not in child:
                kk = E.k_of(q, sh)
                ts = E.tset(q, gi, sh)
                if (gi, q.id) in flip:
                    ts = (1 - ts[0],)
                a = (rng.choice(ts) if ts else UNKNOWN) if q.t == 'dyn' else (rng.choice(ts) if ts else rng.randrange(kk))
                nz = noise * NZ[q.rel] * (1.4 if band == 1 else 1.0 if band == 2 else 0.7)
                if a != UNKNOWN:
                    if rng.random() < UK[q.rel]:
                        a = UNKNOWN
                    elif rng.random() < nz:
                        a = rng.choice([x for x in range(kk) if x != a])
                    elif q.t == 'yn' and a == 1 and rng.random() < yes * (1.5 if band == 1 else 1.0 if band == 2 else 0.5):
                        a = 0
                child[q.id] = a
            text, opts, v = E.text_for(q, S)
            rt = 3 + rng.random() * 4
            bnd = E.lvl(S)
            E.record(S, q, child[q.id], rt, None, sh, v)
            recs.append(dict(q=q.id, a=child[q.id], rt=round(rt, 1), shown=list(sh) if sh else None, v=v, band=bnd))
        games.append(dict(time='sim', mode='train', truth=E.G[gi].name, start_band=band, answers=recs))
    return games


# ---------------------------------------------------------------------- 리포트
def report_html(path, summary, cv, learned, best, wording_rows, n_games, srcs):
    def tr(cells, th=False):
        tag = 'th' if th else 'td'
        return '<tr>' + ''.join(f'<{tag}>{html.escape(str(x))}</{tag}>' for x in cells) + '</tr>'
    rel = learned['rel_pc']
    rows_rel = ''.join(tr([t] + [f"{rel[t][str(b)]:.2f}" for b in BANDS]) for t in TIERS)
    yb = learned['yes_bias_band']
    cvrows = ''
    if cv:
        cvrows = ''.join([
            tr(['질문을 다 했을 때 1등이 정답', f"{cv['base_top1']:.0%}", f"{cv['tr_top1']:.0%}"]),
            tr(['정답 동물의 평균 로그확률 (높을수록 좋음)', f"{cv['base_ll']:.2f}", f"{cv['tr_ll']:.2f}"]),
            tr(['추측 규칙대로 찍었을 때 맞힘', f"{cv['base_guess']:.0%}", f"{cv['tr_guess']:.0%}"]),
            tr(['찍을 때까지 질문 수', f"{cv['base_q']:.1f}", f"{cv['tr_q']:.1f}"]),
            tr(['5문제 안에 찍었다가 틀림', f"{cv['base_early']:.0%}", f"{cv['tr_early']:.0%}"]),
        ])
    best_html = ''
    if best:
        best_html = (f"<p>추측 기준: 1등 확률 ≥ <b>{best[1]}</b>, 1·2등 차이 ≥ <b>{best[2]}</b>, "
                     f"최소 질문 <b>{best[3]}</b>개 → 다시 돌려 본 결과 맞힘 {best[4]:.0%}, 평균 {best[5]:.1f}문제</p>")
    wr = ''.join(tr(r) for r in wording_rows[:40])
    doc = f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>동물 스무고개 학습 리포트</title>
<style>body{{font-family:'Malgun Gothic','Noto Sans KR',sans-serif;max-width:900px;margin:24px auto;padding:0 16px;color:#23252b}}
h1{{background:#f2b705;padding:14px 18px;border-radius:8px}}table{{border-collapse:collapse;width:100%;margin:8px 0 18px}}
th,td{{border:1px solid #ddd;padding:6px 10px;text-align:left}}th{{background:#fff4cc}}.n{{color:#666;font-size:.9em}}</style>
<h1>🦒 동물 스무고개 학습 리포트</h1>
<p class="n">{time.strftime('%Y-%m-%d %H:%M')} · 학습 자료 {n_games}판 ({html.escape(srcs)})</p>
<h2>1. 학습 전후 비교 (5겹 교차검증: 학습에 안 쓴 판으로 시험)</h2>
<table>{tr(['지표', '학습 전 (기본값)', '학습 후'], True)}{cvrows or tr(['자료가 10판 미만이라 비교를 건너뛰었어요', '', ''])}</table>
<h2>2. 아이 답 신뢰도 (사실대로 답할 확률)</h2>
<table>{tr(['관찰 난이도', '5~6세', '7~9세', '10세 이상'], True)}{rows_rel}</table>
<p>'예' 쏠림 (사실은 아니요인데 예라고 답하는 정도): 5~6세 {yb['1']:.2f} · 7~9세 {yb['2']:.2f} · 10세 이상 {yb['3']:.2f}</p>
<h2>3. 추측 기준</h2>{best_html or '<p>자료가 30판 미만이라 기본값을 그대로 써요.</p>'}
<h2>4. 문장별 성공률 (모르겠어요 없이, 9초 안에, 사실대로 답한 비율)</h2>
<table>{tr(['질문', '나이대', '쉬운 말', '보통 말', '자세한 말', '판단'], True)}{wr or tr(['아직 자료가 없어요', '', '', '', '', ''])}</table>
<p class="n">{html.escape(summary)}</p></html>"""
    open(path, 'w', encoding='utf-8').write(doc)


def wording_table(table, data):
    rows = []
    for qid, cells in table.get('_wording', {}).items():
        for b in BANDS:
            rates = {}
            for v in (1, 2, 3):
                s, f = cells.get(f'{b}:{v}', [0, 0])
                rates[v] = (s, s + f)
            tot = sum(n for _, n in rates.values())
            if tot < 5:
                continue
            fmt = lambda v: f"{rates[v][0] / rates[v][1]:.0%} ({rates[v][1]})" if rates[v][1] else '-'
            verdict = ''
            if b > 1 and rates[b][1] >= 15 and rates[b - 1][1] >= 15:      # 판수가 적으면 판단하지 않음
                n1, n2 = rates[b][1], rates[b - 1][1]
                rb, re_ = rates[b][0] / n1, rates[b - 1][0] / n2
                pp = (rates[b][0] + rates[b - 1][0]) / (n1 + n2)
                se = math.sqrt(max(pp * (1 - pp), 1e-6) * (1 / n1 + 1 / n2))
                verdict = ('쉬운 말이 더 잘 통함' if re_ - rb > 2 * se else
                           '지금 말이 더 좋음' if rb - re_ > 2 * se else '차이 없음 (더 모아 보기)')
            rows.append([qid, {1: '5~6세', 2: '7~9세', 3: '10세 이상'}[b], fmt(1), fmt(2), fmt(3), verdict])
    rows.sort(key=lambda r: r[0])
    return rows


def main(argv=None):
    from .__main__ import BASE
    ap = argparse.ArgumentParser(prog='animal20q.train')
    ap.add_argument('--data', default=os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    ap.add_argument('--store', default=os.path.join(os.path.expanduser('~'), '.animal20q'))
    ap.add_argument('--simulate', type=int, default=0, help='(시험용) 가상 아이 N판을 sim_sessions.jsonl에 만들고 그것으로 학습')
    ap.add_argument('--noise', type=float, default=0.2)
    ap.add_argument('--yes', type=float, default=0.25, help='가상 아이의 예 쏠림')
    ap.add_argument('--perturb', type=float, default=0.08, help='가상 아이가 엑셀 정답표와 다르게 아는 예/아니요 칸 비율')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args(argv)
    data = load(a.data)
    os.makedirs(a.store, exist_ok=True)
    if a.simulate:
        sim = simulate(data, a.simulate, a.noise, a.yes, perturb=a.perturb)
        with open(os.path.join(a.store, 'sim_sessions.jsonl'), 'w', encoding='utf-8') as f:
            for g in sim:
                f.write(json.dumps(g, ensure_ascii=False) + '\n')
        print(f'가상 아이 {len(sim)}판을 만들었어요 (sim_sessions.jsonl, 실제 아이 자료와 섞지 않음)')
    games = load_games(a.store, data, include_sim=bool(a.simulate))
    srcs = ', '.join(f"{k} {v}판" for k, v in sorted({g['src']: sum(1 for x in games if x['src'] == g['src']) for g in games}.items()))
    print(f'학습 자료: 정답을 아는 판 {len(games)}개 ({srcs or "없음"})')
    if not games:
        print('아직 학습할 자료가 없어요. 학습 모드(--mode train)로 몇 판 해 보세요.')
        return
    E0 = Engine(data, {})
    learned, table = fit(E0, games)
    cv = crossval(data, games) if len(games) >= 10 else None
    best = None
    if len(games) >= 30:
        E_tr = Engine(data, table, learned=learned)
        best = tune(E_tr, games)
        learned.update(guess_threshold=best[1], guess_margin=best[2], guess_min_q=best[3])
    learned['trained_at'] = time.strftime('%Y-%m-%d %H:%M')
    learned['n_games'] = len(games)
    rel = learned['rel_pc']
    print('아이 답 신뢰도 (5~6세 / 7~9세 / 10세+):')
    for t in TIERS:
        print(f"  {t:4s} " + ' / '.join(f"{rel[t][str(b)]:.2f}" for b in BANDS))
    print('예 쏠림:', ' / '.join(f"{learned['yes_bias_band'][str(b)]:.2f}" for b in BANDS))
    if cv:
        print(f"교차검증  1등 정답 {cv['base_top1']:.0%} → {cv['tr_top1']:.0%} · 찍어서 맞힘 {cv['base_guess']:.0%} → {cv['tr_guess']:.0%}"
              f" · 5문제 안에 틀린 추측 {cv['base_early']:.0%} → {cv['tr_early']:.0%}")
    if best:
        print(f"추측 기준: 확률 ≥ {best[1]}, 차이 ≥ {best[2]}, 최소 {best[3]}문제 (다시 돌려 보면 맞힘 {best[4]:.0%}, 평균 {best[5]:.1f}문제)")
    rpt = os.path.join(a.store, 'report.html')
    report_html(rpt, f'learned.json · learn.json · 답 {sum(len(g["answers"]) for g in games)}개',
                cv, learned, best, wording_table(table, data), len(games), srcs)
    print(f'리포트: {rpt}')
    if a.dry_run:
        print('(--dry-run: 저장하지 않음)')
        return
    json.dump(learned, open(os.path.join(a.store, 'learned.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(table, open(os.path.join(a.store, 'learn.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    print('저장했어요: learned.json, learn.json → 프로그램을 다시 켜면 학습한 값으로 게임해요.')


if __name__ == '__main__':
    main()
