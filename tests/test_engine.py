import random
from driver import data
from animal20q.engine import Engine, UNKNOWN
from animal20q.sim import truthful_all, simulate


def eng(seed=1):
    return Engine(data(), {}, random.Random(seed))


def test_probability_never_zero():
    E = eng()
    S = E.new_state(2, 'eval')
    for q in E.Q1[:12]:
        if q.t == 'dyn':
            continue
        E.record(S, q, 0, 5)
    p = E.posterior(S)
    assert min(p) > 0


def test_no_repeat_after_unknown_and_level_down():
    E = eng()
    S = E.new_state(2, 'game')
    asked = []
    for _ in range(2):
        act = E.next_action(S)
        assert act['type'] == 'ask'
        assert act['q'].id not in asked
        asked.append(act['q'].id)
        ev = E.record(S, act['q'], UNKNOWN, 5, None, act['shown'])
    assert ev.get('level_down') and E.lvl(S) == 1
    act = E.next_action(S)
    assert act['q'].id not in asked


def test_contradiction_reask_and_invalidate():
    E = eng()
    d = data()
    S = E.new_state(2, 'eval')
    gi = d.gi['곰']
    # 곰에 맞게 몇 개 답하고, 하나를 일부러 틀리게
    qa = d.qi['A01']               # 다리 개수 (곰 = 4개)
    E.record(S, qa, qa.truth[gi][0], 5)
    q16 = d.qi['A16']
    E.record(S, q16, q16.truth[gi][0], 5)
    wrong = d.qi['A23'] if 'A23' in d.qi else d.q1[5]
    seen = None
    for q in d.q1:
        if q.t != 'yn' or q.truth[gi] is None or q.id in S.asked:
            continue
        ev = E.record(S, q, 1 - q.truth[gi][0], 5)     # 틀린 답
        if 'contradiction' in ev:
            seen = ev['contradiction']
            break
    assert seen is not None   # 모순을 잡아야 함
    # v2: 같은 질문을 다시 묻지 않는다. 다른 말(같은 묶음의 다른 질문)로 묻거나, 없으면 "아까 ~라고 했지?" 확인
    assert seen['reask'] is None or seen['reask'].id != S.answers[seen['idx']].q
    if seen['reask'] is not None:
        rq = seen['reask']
        ts = E.tset(rq, gi, seen['shown'])
        ev2 = E.record(S, rq, ts[0] if ts else 0, 4, seen['idx'], seen['shown'])
    else:
        assert seen['confirm']
        ev2 = E.record_confirm(S, seen['idx'], False, 4)      # "아니야, 잘못 눌렀어"
    assert ('invalidated' in ev2) or ('concept' in ev2)
    assert E.lvl(S) <= 2


def test_truthful_37_both_modes():
    E = eng()
    for mode, sp2_min in (('game', 18), ('eval', 20)):
        r = truthful_all(E, mode)
        assert r['win'] == 37, (mode, r)
        assert r['sp2'] >= sp2_min, (mode, r)
        assert 3.5 <= r['avg_q'] <= 6.5


def test_simulation_win_rates_quick():
    """10% 틀린 답: 게임 모드 약 92%, 평가 모드 약 98% (±7%p, 1회만 돌려서 넉넉히)."""
    E = eng()
    g = simulate(E, 'game', 0.1, 3, random.Random(11))
    e = simulate(E, 'eval', 0.1, 3, random.Random(12))
    gw, ew = g['win'] / g['games'], e['win'] / e['games']
    assert 0.85 <= gw <= 0.99, gw
    assert 0.91 <= ew <= 1.0, ew


def test_choose_speed():
    import time
    E = eng()
    S = E.new_state(2, 'eval')
    t = time.time()
    for _ in range(5):
        E.next_action(S)
    assert (time.time() - t) / 5 < 0.3
