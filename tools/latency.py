"""버튼을 누른 뒤 다음 질문·추측이 정해지기까지 걸리는 계산 시간 (Pi에서 실측용).

    cd ~/animal20q && .venv/bin/python tools/latency.py

가상 아이로 평가 모드 게임을 돌리면서, 답 하나를 받은 뒤 engine.record + engine.next_action 에 걸린 시간을 잰다.
(화면 그리기·소리 재생 시간은 빠짐 → 영상에서 버튼 누른 순간 ~ 화면 바뀐 순간으로 따로 확인)
"""
import os
import random
import statistics
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from animal20q.data_loader import load          # noqa: E402
from animal20q.engine import Engine, UNKNOWN     # noqa: E402


def main(games=60, seed=3):
    E = Engine(load(os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx')), learn_table={})
    rng = random.Random(seed)
    E.rng = rng
    ms = []
    for n in range(games):
        gi = rng.randrange(len(E.G))
        S = E.new_state(2, 'game')
        S.learn = False
        act = E.next_action(S)
        for _ in range(30):
            if act['type'] == 'summary':
                act = E.next_action(S)
                continue
            if act['type'] != 'ask':
                break
            q, sh = act['q'], act['shown']
            ts = E.tset(q, gi, sh)
            a = ts[0] if ts else UNKNOWN
            t0 = time.perf_counter()
            E.record(S, q, a, 4.0, None, sh)
            act = E.next_action(S)
            ms.append((time.perf_counter() - t0) * 1000)
    ms.sort()
    p95 = ms[int(len(ms) * 0.95) - 1]
    print(f'답 {len(ms)}개 · 중앙값 {statistics.median(ms):.0f} ms · 평균 {statistics.mean(ms):.0f} ms · 95% {p95:.0f} ms · 최대 {ms[-1]:.0f} ms')


if __name__ == '__main__':
    main()
