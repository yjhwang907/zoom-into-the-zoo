"""동물 스무고개 추론 엔진 v2.

v1(웹 시제품 v5)에서 바뀐 점
  1) 성급한 추측 막기: 최소 질문 수, 1등과 2등의 차이(margin), 아이의 '예' 쏠림(yes_bias)을 확률에 반영
  2) 같은 질문·같은 주제 반복 막기: 주제(꼬리·귀·코…) 단위로 연속 금지, '모르겠어요' 한 주제는 잠시 쉬기,
     모순이 생겨도 똑같은 질문을 다시 묻지 않고 "아까 ○○라고 했지?" 확인 질문으로
  3) 나이대별 질문 문장(쉬운 말 / 보통 말 / 자세한 말) + 어떤 문장이 잘 통하는지 배우기(톰슨 샘플링)
  4) 학습 스크립트(train.py)가 만든 learned.json(아이 답 신뢰도·예 쏠림·추측 기준)을 읽어서 씀

UI와 완전히 분리되어 있다. 난수 생성기(rng)를 넣어 주면 같은 결과를 재현할 수 있다.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from itertools import combinations

from .data_loader import GameData, Question

UNKNOWN = 4

# 같은 주제로 보는 묶음 (엑셀 '같은 특징 묶음' → 아이가 느끼는 주제)
TOPIC = {
    '꼬리': '꼬리', '꼬리털': '꼬리', '꼬리 끝': '꼬리',
    '귀': '귀',
    '코': '코', '코 쓰기': '코',
    '털': '몸 겉', '깃털': '몸 겉', '껍데기': '몸 겉', '가시': '몸 겉', '맨살': '몸 겉', '비늘': '몸 겉',
    '다리': '다리', '긴 다리': '다리', '걷기': '다리', '발굽': '다리', '발톱': '다리', '깡충': '다리',
    '서기': '다리', '한 발': '다리', '다리 색': '다리',
    '얼굴': '얼굴', '생김새': '얼굴', '주둥이': '얼굴', '수염': '얼굴', '앞니': '얼굴', '빨간 얼굴': '얼굴',
    '볼 털': '얼굴',
    '크기': '크기',
    '색': '색·무늬', '무늬': '색·무늬', '검은 등': '색·무늬', '빨간 머리': '색·무늬', '반달 무늬': '색·무늬',
    '몸 모양': '몸 모양', '목': '몸 모양', '갈기': '몸 모양', '등': '몸 모양', '주머니': '몸 모양',
    '날개': '날개', '날기': '날개',
    '소리': '소리',
    '물': '있던 곳', '나무': '있던 곳', '바위': '있던 곳', '굴': '있던 곳', '실내': '있던 곳',
}

DEFAULTS = {
    # v2에서 새로 생긴 설정 (엑셀 '엔진 설정값'에 같은 키가 있으면 그 값을 씀)
    'guess_margin': 0.45,          # 1등 확률 − 2등 확률이 이만큼 이상일 때만 추측
    'early_guess_margin': 0.3,
    'yes_bias': 0.08,              # 사실은 '아니요'인데 아이가 '예'라고 할 확률을 이만큼 더함
    'topic_recent_penalty': 0.6,   # 바로 앞 2개 질문과 같은 주제면 점수 × 이 값
    'topic_repeat_penalty': 0.85,  # 이미 물은 주제 한 번마다 점수 × 이 값
    'unknown_topic_rest': 3,       # '모르겠어요' 한 주제는 다음 질문 3개 동안 쉼
    'wording_explore': True,       # 문장 고르기 학습(톰슨 샘플링) 켜기
    'lost_page': 4,                # AI가 졌을 때 한 화면에 보여 줄 동물 수
}


def H(p):
    return -sum(x * math.log2(x) for x in p if x > 1e-12)


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


@dataclass
class Answer:
    q: str
    ans: int
    rt: float
    shown: tuple | None = None
    valid: bool = True
    reask: bool = False
    concept: bool = False
    v: int = 2                 # 쓴 문장 (1 쉬운 말 · 2 보통 말 · 3 자세한 말)
    band: int = 2              # 그때의 아이 수준
    confirm: bool = False      # "아까 ○○라고 했지?" 확인 질문의 답


@dataclass
class State:
    mode: str
    L: float
    answers: list[Answer] = field(default_factory=list)
    asked: set = field(default_factory=set)
    block_grp: set = field(default_factory=set)
    out: set = field(default_factory=set)
    q_count: int = 0
    guesses: int = 0
    early: bool = False
    reasks: int = 0
    reasked: set = field(default_factory=set)
    checks: set = field(default_factory=set)
    unk: int = 0
    prev_min: int = 0
    learn: bool = True
    topics: list = field(default_factory=list)       # 물어본 주제 순서
    rest: dict = field(default_factory=dict)          # 쉬는 주제 → 남은 질문 수
    train: bool = False                               # 학습 모드: 끝까지 묻고 추측하지 않음


class Engine:
    def __init__(self, data: GameData, learn_table: dict | None = None, rng: random.Random | None = None,
                 learned: dict | None = None):
        self.d = data
        self.c = dict(DEFAULTS, **data.cfg)
        self.G = data.groups
        self.Q1 = data.q1
        self.QI = data.qi
        self.learn_table = learn_table if learn_table is not None else {}
        self.rng = rng or random.Random()
        self.learned = learned or {}
        for k in ('guess_threshold', 'guess_margin', 'yes_bias', 'guess_min_q'):
            if k in self.learned:
                self.c[k] = self.learned[k]

    # ------------------------------------------------------------------ 기본
    def lvl(self, S: State) -> int:
        return max(1, min(3, round_half_up(S.L)))

    def new_state(self, L: float = 2, mode: str = 'game') -> State:
        return State(mode=mode, L=L)

    def topic(self, q) -> str:
        return TOPIC.get(q.grp, q.grp)

    def k_of(self, q: Question, shown=None) -> int:
        if q.t == 'dyn':
            return len(shown)
        return 2 if q.t == 'yn' else len(q.opts)

    def tset(self, q: Question, gi: int, shown=None):
        """정답 보기 번호들. None = 정보 없음, () = 보여 준 보기 중 정답 없음."""
        if q.t == 'dyn':
            s = q.sets[gi]
            return tuple(i for i, l in enumerate(shown) if l in s)
        return q.truth[gi]

    def pc(self, q: Question, L: float) -> float:
        """아이가 사실대로 답할 확률. 학습한 값(learned.json)이 있으면 관찰 난이도 × 나이대별 값을 씀."""
        c = self.c
        band = max(1, min(3, round_half_up(L)))
        lr = self.learned.get('rel_pc', {}).get(q.rel, {})
        base = lr.get(str(band), lr.get(band)) if lr else None
        if base is None:
            base = c['rel_pc'].get(q.rel, 0.85)
        return max(c['pc_min'], base - c['level_gap_penalty'] * max(0.0, q.lv - L))

    def yes_bias(self, L: float) -> float:
        band = max(1, min(3, round_half_up(L)))
        yb = self.learned.get('yes_bias_band', {})
        v = yb.get(str(band), yb.get(band)) if yb else None
        return float(self.c['yes_bias'] if v is None else v)

    def ans_prob(self, q: Question, gi: int, a: int, L: float, use_learn=True, shown=None) -> float:
        k = self.k_of(q, shown)
        ts = self.tset(q, gi, shown)
        if not ts:
            prior = 1 / k
        else:
            m = len(ts)
            if m >= k:
                prior = 1 / k
            else:
                pc = self.pc(q, L)
                if q.t == 'yn' and ts == (1,):          # 사실은 '아니요' → 아이가 '예'라고 할 확률을 조금 더
                    p_yes = min(0.5, (1 - pc) + self.yes_bias(L))
                    prior = p_yes if a == 0 else 1 - p_yes
                else:
                    prior = pc / m if a in ts else (1 - pc) / (k - m)
        if not use_learn or q.t == 'dyn':
            return prior
        cc = self.learn_table.get(self.G[gi].name, {}).get(q.id)
        if not cc:
            return prior
        n = sum(cc)
        alpha = self.c['learn_alpha']
        return (alpha * prior + (cc[a] if a < len(cc) else 0)) / (alpha + n)

    def posterior(self, S: State) -> list[float]:
        w = []
        for gi in range(len(self.G)):
            p = self.c['out_penalty'] if gi in S.out else 1.0
            for r in S.answers:
                if not r.valid or r.ans == UNKNOWN or r.confirm:
                    continue
                p *= self.ans_prob(self.QI[r.q], gi, r.ans, S.L, S.learn, r.shown)
            w.append(p)
        z = sum(w) or 1
        return [x / z for x in w]

    # ------------------------------------------------------------------ 문장 고르기 (나이대별 + 학습)
    def _wording_stats(self, qid, band, v):
        return self.learn_table.get('_wording', {}).get(qid, {}).get(f'{band}:{v}', [0, 0])

    def pick_variant(self, texts: dict, qid: str, band: int) -> int:
        """기본은 수준과 같은 문장. 학습 켜짐이면 '한 단계 쉬운 문장'과 톰슨 샘플링으로 겨룬다."""
        base = band if texts.get(band) else 2
        arms = [base]
        if self.c.get('wording_explore', True) and base > 1 and texts.get(base - 1):
            arms.append(base - 1)
        if len(arms) == 1:
            return base
        best, bv = None, -1
        for v in arms:
            s, f = self._wording_stats(qid, band, v)
            a0, b0 = (2, 1) if v == base else (1, 1)            # 기본 문장을 조금 더 믿고 시작
            x = self.rng.betavariate(a0 + s, b0 + f)
            if x > bv:
                best, bv = v, x
        return best

    def text_for(self, q: Question, S: State):
        """(질문 문장, 보기 목록 또는 None, 쓴 문장 번호)"""
        band = self.lvl(S)
        texts = getattr(q, 'texts', None) or {2: q.text}
        v = self.pick_variant(texts, q.id, band)
        opts = None
        if q.t == 'mc':
            ol = getattr(q, 'opts_lv', {}) or {}
            opts = ol.get(v) or q.opts
        return texts.get(v) or q.text, opts, v

    def text2_for(self, q, L: float):
        band = max(1, min(3, round_half_up(L)))
        texts = getattr(q, 'texts', None) or {2: q.text}
        v = self.pick_variant(texts, q.id, band)
        return texts.get(v) or q.text, v

    # ------------------------------------------------------------------ 질문 고르기
    def gain(self, S: State, q: Question, p, shown=None) -> float:
        eh = 0.0
        n = len(self.G)
        for a in range(self.k_of(q, shown)):
            pa = [p[gi] * self.ans_prob(q, gi, a, S.L, S.learn, shown) for gi in range(n)]
            s = sum(pa)
            if s > 1e-9:
                eh += s * H([x / s for x in pa])
        return H(p) - eh

    def best_shown(self, S: State, q: Question, p):
        live = set()
        for gi, g in enumerate(self.G):
            if p[gi] > 0.01:
                live |= q.sets[gi]
        uni = [l for l in q.opts if l in live]
        if len(uni) < 2:
            return None
        best = None
        for c in combinations(uni, min(4, len(uni))):
            sh = tuple(l for l in q.opts if l in c)
            g = self.gain(S, q, p, sh)
            if best is None or g > best[1]:
                best = (sh, g)
        return best

    def topic_factor(self, S: State, q) -> float:
        t = self.topic(q)
        if S.rest.get(t, 0) > 0:
            return 0.0
        f = self.c['topic_repeat_penalty'] ** S.topics.count(t)
        if t in S.topics[-2:]:
            f *= self.c['topic_recent_penalty']
        return f

    def choose_q(self, S: State, p, gain_min=None):
        if gain_min is None:
            gain_min = self.c['gain_min_stage1']
        L = self.lvl(S)
        cand, resting = [], []
        for q in self.Q1:
            if q.id in S.asked or q.grp in S.block_grp or q.lv > L + 1:
                continue
            if L == 1 and q.t == 'mc' and len(q.opts) > 3:
                continue
            shown = None
            if q.t == 'dyn':
                b = self.best_shown(S, q, p)
                if not b:
                    continue
                shown, raw = b
            else:
                raw = self.gain(S, q, p)
            if raw <= gain_min:
                continue
            tf = self.topic_factor(S, q)
            item = dict(q=q, g=raw * self.c['rel_w'].get(q.rel, 0.85) * max(tf, 1e-6), raw=raw, shown=shown)
            (cand if tf > 0 else resting).append(item)
        if not cand:
            cand = resting                  # 쉬는 주제밖에 없으면 그래도 묻는다
        if not cand and S.train and gain_min > 0:
            # 학습 모드: 이미 확신해도 끝까지 묻는다 → 확률을 평평하게 펴서 상위 후보끼리 가르는 질문 (학습 자료 모으기)
            z = [x ** 0.25 for x in p]
            t = sum(z) or 1
            return self.choose_q(S, [x / t for x in z], 0.0)
        if not cand:
            return None
        cand.sort(key=lambda c: -c['g'])
        top = cand[: self.c['modes'][S.mode]['top_n']]
        if len(top) == 1:
            return top[0]
        tot = sum(c['g'] for c in top)
        r = self.rng.random() * tot
        for c in top:
            r -= c['g']
            if r <= 0:
                return c
        return top[0]

    # ------------------------------------------------------------------ 모순 찾기
    def def_mis(self, S: State, gi: int, skip=-1) -> int:
        m = 0
        for i, r in enumerate(S.answers):
            if i == skip or not r.valid or r.ans == UNKNOWN or r.confirm:
                continue
            ts = self.tset(self.QI[r.q], gi, r.shown)
            if ts is not None and r.ans not in ts:
                m += 1
        return m

    def min_mis(self, S: State, skip=-1) -> int:
        b = 99
        for gi in range(len(self.G)):
            if gi not in S.out:
                b = min(b, self.def_mis(S, gi, skip))
        return b

    # ------------------------------------------------------------------ 다음 행동
    def next_action(self, S: State) -> dict:
        p = self.posterior(S)
        order = sorted(range(len(p)), key=lambda i: -p[i])
        ti = order[0]
        top = p[ti]
        second = p[order[1]] if len(order) > 1 else 0.0
        margin = top - second
        c = self.c
        M = c['modes'][S.mode]
        valid = [r for r in S.answers if r.valid and r.ans != UNKNOWN and not r.reask and not r.confirm]
        if S.q_count in c['summary_at'] and S.q_count not in S.checks and len(valid) >= 3:
            S.checks.add(S.q_count)
            return dict(type='summary', items=valid[-4:], p=p)
        if not S.train:
            if top >= c['guess_threshold'] and S.q_count >= c['guess_min_q'] and margin >= c['guess_margin']:
                return dict(type='guess', gi=ti, early=False, last=False, p=p)
            if (c['early_guess_low'] <= top < c['guess_threshold'] and not S.early
                    and S.q_count >= c['early_guess_min_q'] and margin >= c['early_guess_margin']):
                S.early = True
                return dict(type='guess', gi=ti, early=True, last=False, p=p)
        if S.q_count >= M['max_q']:
            if S.train:
                return dict(type='train_done', p=p)
            return dict(type='guess', gi=ti, early=False, last=True, p=p)
        ch = self.choose_q(S, p)
        if not ch:
            if S.train:
                return dict(type='train_done', p=p)
            return dict(type='guess', gi=ti, early=False, last=True, p=p)
        return dict(type='ask', q=ch['q'], gain=ch['raw'], shown=ch['shown'], p=p)

    def guess_result(self, S: State, gi: int, correct: bool, last: bool) -> str:
        """추측 결과 반영. 'won' | 'lost' | 'continue'"""
        S.guesses += 1
        if correct:
            return 'won'
        S.out.add(gi)
        if S.guesses >= self.c['modes'][S.mode]['max_guess'] or last or S.q_count >= self.c['modes'][S.mode]['max_q']:
            return 'lost'
        return 'continue'

    def lost_order(self, S: State) -> list[int]:
        """AI가 졌을 때 아이에게 보여 줄 동물 순서 (확률 높은 순, 이미 틀린 동물은 맨 뒤)."""
        p = self.posterior(S)
        return sorted(range(len(self.G)), key=lambda gi: (gi in S.out, -p[gi]))

    # ------------------------------------------------------------------ 대답 기록
    def _tick_rest(self, S: State):
        for t in list(S.rest):
            S.rest[t] -= 1
            if S.rest[t] <= 0:
                del S.rest[t]

    def record(self, S: State, q: Question, a: int, rt: float, reask_of: int | None = None, shown=None,
               variant: int = 2) -> dict:
        c = self.c
        ev = {}
        S.q_count += 1
        S.asked.add(q.id)
        self._tick_rest(S)
        S.topics.append(self.topic(q))
        S.answers.append(Answer(q.id, a, rt, tuple(shown) if shown else None, reask=reask_of is not None,
                                v=variant, band=self.lvl(S)))
        if a == UNKNOWN:
            S.unk += 1
            S.L = max(1.0, S.L - c['unknown_level_down'])
            S.rest[self.topic(q)] = int(c['unknown_topic_rest'])
            ev['unknown'] = S.unk
            if S.unk >= 2:
                S.L = max(1.0, math.floor(S.L - 0.01))
                ev['level_down'] = True
                S.unk = 0
            return ev
        S.unk = 0
        S.block_grp.add(q.grp)
        if rt > c['slow_sec']:
            S.L = max(1.0, S.L - c['slow_level_down'])
            ev['slow'] = True
        elif rt < c['fast_sec'] and q.lv >= self.lvl(S) and reask_of is None:
            b = self.lvl(S)
            S.L = min(3.0, S.L + c['fast_level_up'])
            if self.lvl(S) > b:
                ev['level_up'] = True
        if reask_of is not None:
            return self._resolve(S, reask_of, ev)
        mm = self.min_mis(S)
        if mm > S.prev_min and S.reasks < c['reask_max'] and len([r for r in S.answers if r.valid and r.ans != UNKNOWN]) >= 2:
            bi, bv = -1, 99
            for i, r in enumerate(S.answers):
                if not r.valid or r.ans == UNKNOWN or r.reask or r.confirm or i in S.reasked:
                    continue
                v = self.min_mis(S, i)
                if v < bv or (v == bv and i > bi):
                    bv, bi = v, i
            if bi >= 0:
                S.reasks += 1
                S.reasked.add(bi)
                S.L = max(1.0, S.L - 1)
                oq = self.QI[S.answers[bi].q]
                fq = self.QI.get(c['reask_fallback'].get(oq.id, ''), None)
                if fq and fq.id in S.asked:
                    fq = None
                if not fq:
                    fq = next((x for x in self.Q1 if x.grp == oq.grp and x.id != oq.id and x.id not in S.asked
                               and x.t == 'yn'), None)
                # 같은 질문은 다시 묻지 않는다 → 대신 "아까 ○○라고 했지?" 확인
                ev['contradiction'] = dict(idx=bi, q=oq, reask=fq, confirm=fq is None, shown=None)
        S.prev_min = mm
        return ev

    def record_confirm(self, S: State, idx: int, agree: bool, rt: float) -> dict:
        """확인 질문의 답. agree=False면 아까 답을 지우고, True면 그대로 믿는다 (오개념 후보로 표시)."""
        S.q_count += 1
        self._tick_rest(S)
        S.answers.append(Answer(S.answers[idx].q, 0 if agree else 1, rt, confirm=True, reask=True, band=self.lvl(S)))
        ev = {}
        if agree:
            S.answers[idx].concept = True
            ev['concept'] = idx
        else:
            S.answers[idx].valid = False
            S.block_grp.discard(self.QI[S.answers[idx].q].grp)
            ev['invalidated'] = idx
        S.prev_min = self.min_mis(S)
        return ev

    def _resolve(self, S: State, reask_of: int, ev: dict) -> dict:
        with_o, without = self.min_mis(S), self.min_mis(S, reask_of)
        if without < with_o:
            S.answers[reask_of].valid = False
            ev['invalidated'] = reask_of
        else:
            S.answers[reask_of].concept = True
            ev['concept'] = reask_of
        S.prev_min = self.min_mis(S)
        return ev

    def invalidate(self, S: State, ans: Answer):
        """요약 점검에서 아이가 틀렸다고 고른 답."""
        ans.valid = False
        S.block_grp.discard(self.QI[ans.q].grp)
        S.L = max(1.0, S.L - self.c['unknown_level_down'])
        S.prev_min = self.min_mis(S)

    # ------------------------------------------------------------------ 2단계
    def sp2_post(self, group: str, ans2: list):
        g = self.G[self.d.gi[group]]
        qs = {q.id: q for q in self.d.q2.get(group, [])}
        w = []
        for si in range(len(g.species)):
            p = 1.0
            for item in ans2:
                qid, a = item[0], item[1]
                if a == UNKNOWN:
                    continue
                q = qs[qid]
                ts = q.truth[si]
                pc = self.c['rel_pc'].get(q.rel, 0.85)
                p *= (pc if a in ts else 1 - pc) if ts else 0.5
            w.append(p)
        z = sum(w) or 1
        return [x / z for x in w]

    def sp2_choose(self, group: str, ans2, mode: str):
        done = {item[0] for item in ans2}
        qs = [q for q in self.d.q2.get(group, []) if q.id not in done]
        p = self.sp2_post(group, ans2)
        sc = []
        for q in qs:
            pc = self.c['rel_pc'].get(q.rel, 0.85)
            eh = 0.0
            for a in (0, 1):
                pa = [x * ((pc if a in q.truth[si] else 1 - pc) if q.truth[si] else 0.5) for si, x in enumerate(p)]
                s = sum(pa)
                if s > 1e-9:
                    eh += s * H([x / s for x in pa])
            g = (H(p) - eh) * self.c['rel_w'].get(q.rel, 0.85)
            if g > self.c['gain_min_stage2']:
                sc.append((g, q))
        if not sc:
            return None
        sc.sort(key=lambda x: -x[0])
        return self.rng.choice(sc[:2])[1] if mode == 'game' else sc[0][1]

    # ------------------------------------------------------------------ 학습 · 오답노트
    def learn(self, S: State, gi: int) -> int:
        """정답을 알게 된 판: 대표 동물별 답 횟수표 + 문장별 성공·실패를 더한다."""
        name = self.G[gi].name
        n = 0
        wt = self.learn_table.setdefault('_wording', {})
        for r in S.answers:
            if r.confirm:
                continue
            q = self.QI[r.q]
            ts = self.tset(q, gi, r.shown)
            ok = r.ans != UNKNOWN and r.rt <= self.c['slow_sec'] and (ts is None or r.ans in ts)
            cell = wt.setdefault(q.id, {}).setdefault(f'{r.band}:{r.v}', [0, 0])
            cell[0 if ok else 1] += 1
            if r.ans == UNKNOWN or q.t == 'dyn':
                continue
            arr = self.learn_table.setdefault(name, {}).setdefault(q.id, [0] * self.k_of(q))
            arr[r.ans] += 1
            n += 1
        self.learn_table['_games'] = self.learn_table.get('_games', 0) + 1
        return n

    def wrong_answers(self, S: State, gi: int, limit=2):
        out = []
        for r in S.answers:
            if r.ans == UNKNOWN or r.confirm:
                continue
            q = self.QI[r.q]
            ts = self.tset(q, gi, r.shown)
            if ts is not None and r.ans not in ts and not any(w[0].grp == q.grp for w in out):
                out.append((q, r))
            if len(out) >= limit:
                break
        return out
