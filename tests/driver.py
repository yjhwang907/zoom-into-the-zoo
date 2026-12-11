"""헤드리스로 앱을 끝까지 플레이하는 도우미 (테스트·시연용)."""
import os
os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
import tempfile
import pygame
from animal20q.__main__ import parse, BASE
from animal20q.app import App
from animal20q.data_loader import load
from animal20q.engine import UNKNOWN
from animal20q.age_model import band_of_age


def finish(app):
    """마무리 화면에서 [끝내기] (사진이 있으면 0 = 출력하기, 1 = 끝내기)."""
    app.press(1 if app.ctx and app.ctx[0] == 'finale' and app.ctx[2] else 0)

_DATA = None


def data():
    global _DATA
    if _DATA is None:
        _DATA = load(os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    return _DATA


def make_app(extra=(), size=(1024, 600), store=None):
    pygame.init()
    screen = pygame.Surface(size)
    args = parse(['--camera', 'virtual', '--no-serial', '--store', store or tempfile.mkdtemp(), '--seed', '7', *extra])
    return App(data(), args, screen, BASE)


def play(app, group, species=None, draw_every=1, max_steps=4000, shots=None, label_band=None):
    """사실대로 답하는 아이. 결과 dict를 돌려준다."""
    E = app.E
    gi = E.d.gi[group]
    g = E.G[gi]
    si = g.species.index(species) if species else 0
    out = dict(target=group, guesses=[], sp2=None, stuck=False, questions=None, ctxs=[])
    steps = 0
    while steps < max_steps:
        steps += 1
        app.advance(60)
        if steps % draw_every == 0:
            app.draw()
        if not app.waiting:
            continue
        ctx = app.ctx or ('?',)
        k = ctx[0]
        out['ctxs'].append(k)
        if shots is not None and k not in shots:
            app.advance(2500); app.draw(); shots[k] = app.ui.screen.copy()
        if k in ('start', 'train_start', 'confirm', 'guardian', 'height', 'height_ok', 'adult', 'photo_done', 'challenge', 'summary', 'fact', 'note', 'age_pred', 'photo_ready', 'bonus_offer', 'photo_review'):
            a = 0
        elif k == 'age':                                   # 실제 나이 버튼 (ctx = ('age', 쪽, 나이들, 저장 가능))
            ages, can_save = ctx[2], ctx[3]
            if label_band:
                hit = [i for i, x in enumerate(ages) if band_of_age(x) == label_band]
                a = hit[0] if hit else UNKNOWN
            elif can_save:                                 # 저장 안 함: 마지막 쪽 회색 버튼까지 넘김
                a = UNKNOWN
            else:
                a = [i for i, x in enumerate(ages) if band_of_age(x) == 2][0] if any(band_of_age(x) == 2 for x in ages) else 0
        elif k == 'q':
            q, shown = ctx[1], ctx[2]
            ts = E.tset(q, gi, shown)
            a = ts[0] if ts else (UNKNOWN if q.t == 'dyn' else 0)
        elif k in ('lost_pick', 'train_pick'):
            chunk = ctx[1]
            a = chunk.index(gi) if gi in chunk else UNKNOWN
        elif k == 'train_saved':
            out['questions'] = app.S.q_count if app.S else None
            out['train_saved'] = True
            return out
        elif k == 'summary_pick':
            a = UNKNOWN
        elif k in ('guess', 'lost_ask'):
            if k == 'guess':
                out['guesses'].append(E.G[ctx[1]].name)
            a = 0 if ctx[1] == gi else 1
        elif k == 'sp2q':
            ts = ctx[2].truth[si]
            a = ts[0] if ts else 0
        elif k == 'sp2reveal':
            shown = ctx[2]
            a = shown.index(g.species[si]) if g.species[si] in shown else UNKNOWN
            out['sp2'] = (app.view['lines'].find(g.species[si] + '일') >= 0)
        elif k == 'finale':
            out['questions'] = app.S.q_count
            out['won'] = app.sess.get('won')
            return out
        else:
            raise RuntimeError(f'모르는 화면 {ctx}')
        app.press(a)
    out['stuck'] = True
    out['last_ctx'] = app.ctx
    return out
