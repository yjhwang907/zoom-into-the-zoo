"""loop_log.csv: 버튼 한 번마다 한 줄, 지연 시간·B2 그림자·판 끝 기록."""
import csv
import os
import tempfile

from driver import make_app, play, finish


def test_loop_log_rows():
    st = tempfile.mkdtemp()
    app = make_app(store=st)
    app._print_log = False
    out = play(app, '거북')
    assert out.get('won')
    finish(app)
    for _ in range(50):
        app.advance(100)
    rows = list(csv.DictReader(open(os.path.join(st, 'loop_log.csv'), encoding='utf-8')))
    ev = [r['event'] for r in rows]
    assert ev.count('answer') == out['questions'] and 'guess' in ev and ev[-1] == 'session_end'
    ans = [r for r in rows if r['event'] == 'answer']
    assert all(float(r['view_ms']) >= float(r['engine_ms']) >= 0 for r in ans)
    assert all(0 <= float(r['top_p']) <= 1 and int(r['b2_alive']) >= 0 for r in ans)
    g = [r for r in rows if r['event'] == 'guess'][-1]
    assert g['outcome'] == 'correct' and g['truth'] == '거북'
    assert rows[-1]['outcome'] == 'won' and len({r['session'] for r in rows}) == 1


def test_loop_log_can_be_turned_off():
    st = tempfile.mkdtemp()
    app = make_app(extra=('--no-loop-log',), store=st)
    app._print_log = False
    play(app, '곰')
    assert not os.path.exists(os.path.join(st, 'loop_log.csv'))
