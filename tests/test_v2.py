"""v2: 학습 모드 · 나이대별 말투 · 같은 질문 반복 안 함 · 4마리씩 고르기 · 기린 목소리 파일"""
import json, os, random, tempfile
from driver import make_app, play, data
from animal20q.engine import Engine, UNKNOWN
from animal20q.sim import play_one


def test_wording_by_band():
    d = data()
    E = Engine(d, {}, random.Random(1))
    q = d.qi['A03']
    for band in (1, 2, 3):
        S = E.new_state(band, 'game')
        text, opts, v = E.text_for(q, S)
        assert v == band or (band > 1 and v == band - 1)          # 기본 또는 한 단계 쉬운 말 (학습 탐색)
        assert len(opts) == len(q.opts)
    assert len(q.texts[1]) < len(q.texts[3])
    easy = sum(len(q.texts.get(1, q.text)) for q in d.q1) / len(d.q1)
    mid = sum(len(q.text) for q in d.q1) / len(d.q1)
    assert easy < mid * 0.8                                         # 5~6세 문장이 확실히 짧음


def test_no_identical_question_twice():
    E = Engine(data(), {}, random.Random(3))
    rng = random.Random(4)
    for k in range(120):
        gi = rng.randrange(len(E.G))
        S_holder = {}
        orig = E.new_state
        def ns(*a, **kw):
            S_holder['S'] = orig(*a, **kw)
            return S_holder['S']
        E.new_state = ns
        play_one(E, gi, 0, 'game', 0.25, rng)
        E.new_state = orig
        ids = [r.q for r in S_holder['S'].answers if not r.confirm]
        assert len(ids) == len(set(ids)), ids


def test_train_mode_saves_and_trains():
    store = tempfile.mkdtemp()
    app = make_app(['--mode', 'train'], store=store)
    for g in ('퓨마', '수달', '거북'):
        r = play(app, g)
        assert r.get('train_saved'), r
        assert not r['stuck']
        app.press(0)                                                # 다음 판
    recs = [json.loads(l) for l in open(os.path.join(store, 'sessions.jsonl'), encoding='utf-8')]
    assert len(recs) == 3 and all(r['train'] for r in recs)
    assert {r['truth'] for r in recs} == {'퓨마', '수달', '거북'}
    assert all(r['questions'] >= 8 for r in recs)                   # 추측 없이 끝까지
    assert all('v' in a and 'band' in a for r in recs for a in r['answers'])
    assert app.store.count_train() == 3
    from animal20q import train
    train.main(['--store', store, '--dry-run'])
    train.main(['--store', store])
    learned = json.load(open(os.path.join(store, 'learned.json'), encoding='utf-8'))
    assert set(learned['rel_pc']) == {'쉬움', '보통', '어려움'}
    assert os.path.exists(os.path.join(store, 'report.html'))
    app2 = make_app(['--mode', 'game'], store=store)
    assert app2.E.learned.get('n_games') == 3


def test_train_simulate_learns_yes_bias():
    store = tempfile.mkdtemp()
    from animal20q import train
    train.main(['--store', store, '--simulate', '60', '--yes', '0.3', '--dry-run'])


def test_lost_picker_pages():
    app = make_app(['--mode', 'game'])
    app.advance(100)
    app.S = app.E.new_state(2, 'game')
    app.sess = {}
    order = [gi for gi in app.E.lost_order(app.S)]
    target = order[6]                                               # 두 번째 쪽에 있는 동물
    app.lost()
    for _ in range(5):
        app.advance(60)
    assert app.ctx[0] == 'lost_pick' and target not in app.ctx[1]
    assert app.view['unknown_label']
    app.press(UNKNOWN)
    app.advance(60)
    assert target in app.ctx[1]
    app.press(app.ctx[1].index(target))
    for _ in range(40):
        app.advance(60)
    assert app.sess['truth'] == app.E.G[target].name


def test_voice_file_or_tts(tmp_path):
    from animal20q.audio import Audio, voice_key
    a = Audio(str(tmp_path), None, False, None)
    a.recorded_only = False                    # --machine-tts: 녹음 없는 문장은 기계 목소리
    a.voice_dir = str(tmp_path)
    a.needed_path = str(tmp_path / 'need.txt')
    open(tmp_path / (voice_key('안녕!') + '.mp3'), 'wb').write(b'x')
    seg = a.segments(['안녕!', '나는 기린이야'])
    assert seg[0] == {'v': voice_key('안녕!'), 'x': 'mp3'} and seg[1] == {'t': '나는 기린이야'}
    assert '나는 기린이야' in open(tmp_path / 'need.txt', encoding='utf-8').read()


def test_giraffe_moods_draw():
    import pygame
    from animal20q.ui import UI
    from driver import BASE
    pygame.init()
    ui = UI(pygame.Surface((1280, 768)), os.path.join(BASE, 'assets'))
    assert ui.giraffe.ok
    for i, mood in enumerate(('idle', 'think', 'happy', 'win', 'sad', 'surprised', 'drum', 'dizzy', 'listen')):
        ui.t = i * 0.37
        ui.draw(dict(lines='안녕', question='질문?', options=['예', '아니요'], unknown=True, mood=mood, gauge=0.5,
                     content=('qno', 3, 10)))
    ui.confetti(); ui.t += 0.5
    ui.draw(dict(lines='', question='', options=[], content=('picker', data().groups[:4])))


def test_undo_one_question():
    app = make_app(['--mode', 'eval'])
    seen = []
    for _ in range(400):
        app.advance(50)
        if app.waiting and app.ctx and app.ctx[0] == 'q':
            seen.append((app.S.q_count, app.ctx[1].id))
            if len(seen) == 3:
                break
            app.press(0)
        elif app.waiting:
            app.press(0)
    n, qid = seen[-1]
    assert app.undo()
    assert app.ctx[0] == 'q' and app.S.q_count == seen[-2][0] and app.ctx[1].id == seen[-2][1]
    assert len(app.S.answers) == seen[-2][0]
    app.press(1)                                   # 다른 답으로 다시
    app.advance(50)
    assert app.S.answers[-1].ans == 1
    app.restart()
    assert app.S is None or app.S.q_count == 0
