"""연속 구동 시험 (보고서 6.1 'unattended run') — 라즈베리파이에서 실제 시간으로 N분 동안 게임을 계속 돌린다.

가상 아이가 버튼 대신 답을 누른다 (1.5~4초 뒤, 10% 틀린 답, 5% 모르겠어요).
실제 앱 코드(App)를 그대로 쓰고, 화면은 그리지 않는다. 학습 저장소는 따로 써서 진짜 학습 자료를 건드리지 않는다.

    sudo systemctl stop animal20q          # 서비스와 동시에 돌리지 않기
    cd ~/animal20q && .venv/bin/python tools/soak.py --minutes 60
    sudo systemctl start animal20q

결과 (기본 ~/soak_결과/날짜시각/):
  loop_log.csv       버튼 한 번마다 한 줄 (지연 시간 포함, 열 설명은 animal20q/looplog.py)
  soak_minutes.csv   1분마다: 끝난 판, 맞힌 판, 오류, 메모리, CPU 온도
  soak_errors.txt    오류가 나면 그 내용 (없으면 빈 파일)
  soak_summary.txt   요약 (보고서 표 6.2 에 그대로)
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
import traceback

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pygame  # noqa: E402

from animal20q.__main__ import BASE, parse  # noqa: E402
from animal20q.age_model import band_of_age  # noqa: E402
from animal20q.app import App  # noqa: E402
from animal20q.data_loader import load  # noqa: E402
from animal20q.engine import UNKNOWN  # noqa: E402

ALWAYS_FIRST = ('start', 'train_start', 'confirm', 'guardian', 'height', 'height_ok', 'adult', 'photo_done',
                'challenge', 'summary', 'fact', 'note', 'age_pred', 'photo_ready', 'bonus_offer', 'photo_review',
                'print_ask', 'print_done')


class Child:
    """사실대로 답하되 가끔 틀리거나 모르겠다고 하는 가상 아이."""

    def __init__(self, rng: random.Random, noise=0.10, unknown=0.05):
        self.rng, self.noise, self.unknown = rng, noise, unknown
        self.gi = self.si = 0

    def new_game(self, E):
        self.gi = self.rng.randrange(len(E.G))
        self.si = self.rng.randrange(len(E.G[self.gi].species))

    def choose(self, app):
        E, ctx = app.E, app.ctx or ('?',)
        k = ctx[0]
        n_opt = len(app.view.get('options') or [])
        if k == 'start':
            self.new_game(E)
            return 0
        if k in ALWAYS_FIRST:
            return 0
        if k == 'age':
            return UNKNOWN if ctx[3] else 0          # 실제 나이는 저장하지 않음
        if k == 'q':
            q, shown = ctx[1], ctx[2]
            ts = E.tset(q, self.gi, shown)
            if self.rng.random() < self.unknown:
                return UNKNOWN
            a = ts[0] if ts else (UNKNOWN if q.t == 'dyn' else 0)
            if a != UNKNOWN and n_opt > 1 and self.rng.random() < self.noise:
                a = self.rng.choice([x for x in range(n_opt) if x != a])
            return a
        if k in ('lost_pick', 'train_pick'):
            return ctx[1].index(self.gi) if self.gi in ctx[1] else UNKNOWN
        if k == 'summary_pick':
            return UNKNOWN
        if k in ('guess', 'lost_ask'):
            return 0 if ctx[1] == self.gi else 1
        if k == 'sp2q':
            ts = ctx[2].truth[self.si]
            return ts[0] if ts else 0
        if k == 'sp2reveal':
            sp = E.G[self.gi].species[self.si]
            return ctx[2].index(sp) if sp in ctx[2] else UNKNOWN
        if k == 'finale':
            return 1 if ctx[2] else 0                # 사진이 있으면 [끝내기] (인쇄는 하지 않음)
        return 0                                     # 처음 보는 화면: 첫 버튼


def rss_mb():
    try:
        for line in open('/proc/self/status'):
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return float('nan')


def cpu_temp():
    try:
        return int(open('/sys/class/thermal/thermal_zone0/temp').read()) / 1000
    except (OSError, ValueError):
        return float('nan')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=60)
    ap.add_argument('--out', default=os.path.join(os.path.expanduser('~'), 'soak_결과', time.strftime('%Y%m%d-%H%M')))
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--noise', type=float, default=0.10)
    ap.add_argument('--app-args', default='', help='App 에 그대로 넘길 인자 (예: "--tab" 로 태블릿에도 화면)')
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)

    pygame.init()
    data = load(os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    args = parse(['--camera', 'virtual', '--no-serial', '--store', a.out, '--seed', str(a.seed), *a.app_args.split()])
    app = App(data, args, pygame.Surface((1024, 600)), BASE)
    app._print_log = False
    child = Child(random.Random(a.seed), noise=a.noise)

    errf = open(os.path.join(a.out, 'soak_errors.txt'), 'w', encoding='utf-8')
    minf = open(os.path.join(a.out, 'soak_minutes.csv'), 'w', encoding='utf-8')
    minf.write('minute,games_done,games_won,errors,frames,rss_mb,cpu_temp_c\n')

    clock = pygame.time.Clock()
    t_start = time.monotonic()
    t_end = t_start + a.minutes * 60
    next_min = t_start + 60
    due = None
    games = won = errors = frames = 0
    seen_finale = None
    while time.monotonic() < t_end:
        dt = clock.tick(30)
        frames += 1
        try:
            app.poll_hw()
            app.run_commands()
            app.advance(dt)
            app.tab_update()
            if app.waiting and app.staff is None:
                key = (app.ask_id,)
                if due is None or due[0] != key:
                    due = (key, time.monotonic() + child.rng.uniform(1.5, 4.0))
                elif time.monotonic() >= due[1]:
                    ctx = app.ctx[0] if app.ctx else ''
                    if ctx == 'finale' and seen_finale != app.ask_id:
                        seen_finale = app.ask_id
                        games += 1
                        won += bool(app.sess.get('won'))
                    choice = child.choose(app)
                    active = app.waiting[0]
                    app.press(choice if choice in active else active[0])
                    due = None
        except Exception:
            errors += 1
            errf.write(f'--- {time.strftime("%H:%M:%S")} (판 {games + 1})\n{traceback.format_exc()}\n')
            errf.flush()
            try:
                app.restart()
            except Exception:
                app.end_session()
                app.start()
            due = None
        if time.monotonic() >= next_min:
            m = round((next_min - t_start) / 60)
            minf.write(f'{m},{games},{won},{errors},{frames},{rss_mb():.1f},{cpu_temp():.1f}\n')
            minf.flush()
            print(f'{m}분: {games}판 (맞힘 {won}) · 오류 {errors} · 메모리 {rss_mb():.0f}MB · CPU {cpu_temp():.0f}°C', flush=True)
            frames = 0
            next_min += 60
    app.end_session()
    if app.tab is not None:
        app.tab.close()
    dur = (time.monotonic() - t_start) / 60
    summary = (f'연속 구동: {dur:.1f}분 (목표 {a.minutes:g}분)\n'
               f'끝까지 간 판: {games}판, 그중 맞힘 {won}판 ({(won / games * 100 if games else 0):.1f}%)\n'
               f'오류(예외): {errors}번\n'
               f'가상 아이: 1.5~4초 뒤 답, 틀린 답 {a.noise:.0%}, 모르겠어요 5%, 인쇄 없음, 버튼 대신 소프트웨어 입력\n'
               f'지연 시간: python3 tools/loop_report.py {os.path.join(a.out, "loop_log.csv")}\n')
    open(os.path.join(a.out, 'soak_summary.txt'), 'w', encoding='utf-8').write(summary)
    print(summary)


if __name__ == '__main__':
    main()
