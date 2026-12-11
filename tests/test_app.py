import json, os, tempfile
import pytest
from driver import make_app, play, data, finish


def test_full_play_all_species_eval():
    store = tempfile.mkdtemp()
    app = make_app(['--mode', 'eval'], store=store)
    wins = stuck = 0
    for g in data().groups:
        for sp in g.species:
            r = play(app, g.name, sp, draw_every=7)
            stuck += r['stuck']
            wins += bool(r.get('won'))
            finish(app)         # 끝내기
    assert stuck == 0
    assert wins == 37
    # 세션 기록에 개인정보가 없는지
    lines = open(os.path.join(store, 'sessions.jsonl'), encoding='utf-8').read().splitlines()
    assert len(lines) == 37
    for ln in lines:
        rec = json.loads(ln)
        assert 'cm' not in ln and 'height' not in rec and 'age' not in rec
        assert rec['level_source'] in ('height', 'age')
        assert 'face' not in ln and 'ipd' not in ln


def test_game_mode_some_species_and_screens():
    app = make_app(['--mode', 'game'])
    for g in ('곰', '두루미', '도마뱀', '원숭이'):
        r = play(app, g)
        assert not r['stuck']
        finish(app)


def test_adult_then_age_buttons():
    app = make_app(['--virtual-kid', '172'])
    seen = []
    for _ in range(400):
        app.advance(60); app.draw()
        if not app.waiting:
            continue
        k = app.ctx[0]
        seen.append(k)
        if k == 'adult':
            app.press(1)          # 나이로 할게요
        elif k == 'age':
            break
        else:
            app.press(0)
    assert 'adult' in seen and seen[-1] == 'age'


def test_no_camera_goes_to_age():
    app = make_app(['--camera', 'none'])
    app.advance(100); app.press(0); app.advance(100)
    assert app.ctx[0] == 'age'


def test_staff_screen_draws():
    app = make_app()
    app.advance(1000)
    app.enter_staff(); app.draw()
    y0 = app.meter.y_at(100)
    app.press(2); app.draw()                      # 전체 위로
    assert app.meter.y_at(100) < y0
    g0 = app.meter.y_at(50) - app.meter.y_at(170)
    app.press(0); app.press(2); app.draw()        # 간격 넓히기
    assert app.meter.y_at(50) - app.meter.y_at(170) > g0
    app.press(1)                  # 저장하고 나가기
    assert app.staff is None and os.path.exists(app.store.calib_path)
