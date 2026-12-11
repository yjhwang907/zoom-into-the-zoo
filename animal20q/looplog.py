"""닫힌 고리(loop) 기록 — 버튼 한 번 누를 때마다 CSV 한 줄.

~/.animal20q/loop_log.csv 에 쌓인다. 사진·이름·나이 같은 개인정보는 쓰지 않는다.
보고서의 지연 시간·오류·실시간 성능 표는 이 파일에서 계산한다 (tools/loop_report.py).
"""
from __future__ import annotations

import csv
import os
import time

from .engine import UNKNOWN

COLS = ['time', 'session', 'event', 'q_no', 'question_id', 'answer', 'rt_s',
        'top_animal', 'top_p', 'margin', 'b2_alive', 'b2_guess',
        'next_screen', 'engine_ms', 'view_ms', 'publish_ms', 'outcome', 'truth']

DEFS = {
    'time': '기록 시각 (Pi 로컬 시간, ISO 8601)',
    'session': '한 판의 아이디 (판 시작 시각). 같은 아이디 = 같은 판',
    'event': 'answer = 질문에 답함, guess = 기린이 추측한 동물에 맞아/아니야, back = 뒤로가기, session_end = 판 끝',
    'q_no': '지금까지 한 질문 수 (답한 뒤 기준)',
    'question_id': '질문표(엑셀)의 질문 아이디',
    'answer': '누른 버튼 0~3 = 보기 순서, unknown = 모르겠어요. guess 줄에서는 yes/no',
    'rt_s': '화면이 뜬 뒤 버튼을 누를 때까지 걸린 시간 (초, 아이 반응 시간)',
    'top_animal': '답을 반영한 뒤 확률이 가장 높은 동물 (ML 모델)',
    'top_p': '그 동물의 확률 0~1 (모델 확신도)',
    'margin': '1위 확률 − 2위 확률. 추측 조건: top_p ≥ 0.85 그리고 margin ≥ 0.45',
    'b2_alive': '그림자 기준선 B2(엄격 필터): 지금까지 답과 하나도 안 어긋난 동물 수',
    'b2_guess': 'B2 라면 지금 추측할 동물 (b2_alive = 1 일 때만, 0 이면 B2는 이미 정답을 잃음)',
    'next_screen': '버튼을 누른 뒤 나온 다음 화면 종류 (q = 다음 질문, guess = 추측, say = 말풍선 등)',
    'engine_ms': '답 반영 + 확률 갱신 + 다음 행동 고르기 계산 시간 (ms)',
    'view_ms': '버튼 신호(GPIO 인터럽트 시각)부터 다음 화면 내용이 정해질 때까지 (ms)',
    'publish_ms': '버튼 신호부터 그 화면이 태블릿으로 보내질 때까지 (ms, 태블릿 연결 시). 눈에 보이는 반응 지연',
    'outcome': 'guess 줄: correct / wrong. session_end 줄: won / lost / quit',
    'truth': '아이가 정답이라고 알려 준 동물 (맞힘 또는 정답 고르기 화면에서). 모르면 빈칸',
}


class LoopLog:
    def __init__(self, folder: str | None, enabled: bool = True):
        self.path = os.path.join(folder, 'loop_log.csv') if folder else None
        self.enabled = enabled and self.path is not None
        self.pending: dict | None = None
        self.session = ''
        if self.enabled:
            try:
                os.makedirs(folder, exist_ok=True)
                if not os.path.exists(self.path) or os.path.getsize(self.path) == 0:
                    with open(self.path, 'w', newline='', encoding='utf-8') as f:
                        csv.writer(f).writerow(COLS)
            except OSError:
                self.enabled = False

    def new_session(self):
        self.session = time.strftime('%Y%m%d-%H%M%S')

    def write(self, row: dict):
        if not self.enabled:
            return
        row = dict(row)
        row.setdefault('time', time.strftime('%Y-%m-%dT%H:%M:%S'))
        row.setdefault('session', self.session)
        try:
            with open(self.path, 'a', newline='', encoding='utf-8') as f:
                csv.writer(f).writerow([_fmt(c, row.get(c, '')) for c in COLS])
        except OSError:
            pass

    # 버튼 → 다음 화면 사이를 재는 줄 하나를 잠시 들고 있다가, 화면이 나가면 쓴다.
    def hold(self, row: dict, t_press: float | None):
        self.flush()
        row['_t'] = t_press if t_press is not None else time.perf_counter()
        self.pending = row

    def view_ready(self, screen: str, wait_publish: bool):
        r = self.pending
        if r is None or 'view_ms' in r:
            return
        r['view_ms'] = (time.perf_counter() - r['_t']) * 1000
        r['next_screen'] = screen
        if not wait_publish:
            self.flush()

    def published(self):
        r = self.pending
        if r is None or 'view_ms' not in r:
            return
        r['publish_ms'] = (time.perf_counter() - r['_t']) * 1000
        self.flush()

    def flush(self):
        r, self.pending = self.pending, None
        if r is not None:
            r.pop('_t', None)
            self.write(r)


def _fmt(col, v):
    if isinstance(v, float):
        if col.endswith('_ms'):
            return f'{v:.2f}'
        if col == 'rt_s':
            return f'{v:.2f}'
        return f'{v:.4f}'
    return v


def strict_b2(E, S):
    """B2 엄격 필터: 답과 한 번이라도 어긋난 동물은 탈락. (남은 수, 하나만 남았으면 그 이름)"""
    alive = []
    for gi in range(len(E.G)):
        ok = True
        for r in S.answers:
            if not r.valid or r.ans == UNKNOWN or r.confirm:
                continue
            q = E.QI[r.q]
            k = E.k_of(q, r.shown)
            ts = E.tset(q, gi, r.shown)
            if ts and len(ts) < k and r.ans not in ts:
                ok = False
                break
        if ok and gi not in S.out:
            alive.append(gi)
    return len(alive), (E.G[alive[0]].name if len(alive) == 1 else '')
