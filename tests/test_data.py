from collections import Counter
from driver import data
from animal20q.textutil import fill, present, josa


def test_counts():
    d = data()
    assert len(d.groups) == 23
    assert sum(len(g.species) for g in d.groups) == 37
    assert len(d.q1) == 71
    assert Counter(q.rel for q in d.q1) == {'쉬움': 21, '보통': 37, '어려움': 13}
    assert sorted(q.id for q in d.q1 if q.t == 'dyn') == ['C10', 'C11']
    assert sum(len(v) for v in d.q2.values()) == 43
    assert len([g for g in d.groups if len(g.species) > 1]) == 8
    assert set(d.q2) == {g.name for g in d.groups if len(g.species) > 1}


def test_dyn_sets_match_color_sheet():
    """1단계 C10·C11 칸 = 색·무늬 시트에서 그 대표 동물에 속한 종들의 합집합."""
    d = data()
    for q in d.q1:
        if q.t != 'dyn':
            continue
        for g in d.groups:
            union = set()
            for sp in g.species:
                union |= d.color_check[sp] & set(q.opts)
            assert union == set(q.sets[g.idx]), (q.id, g.name)


def test_truth_parsing():
    d = data()
    b02 = d.qi['B02']           # 크기 3지선다
    assert b02.t == 'mc' and len(b02.opts) == 3
    for g, ts in zip(d.groups, b02.truth):
        raw = b02.raw[g.idx]
        if raw.startswith('애매:'):
            assert ts and len(ts) >= 1
        elif raw.startswith('종마다') or raw == '애매':
            assert ts is None
    assert all(t in ((0,), (1,), None) for q in d.q1 if q.t == 'yn' for t in q.truth)


def test_lines_exist():
    d = data()
    need = [('시작', '첫 화면'), ('보호자', '동의'), ('키 재기', '안내'), ('질문', '질문 형식'), ('추측', '추측'),
            ('2단계', '공개'), ('오답노트', '색·무늬'), ('마무리', '사진 있음')]
    for k in need:
        d.line(*k)


def test_korean_helpers():
    assert josa('원숭이', '은', '는') == '원숭이는'
    assert josa('곰', '은', '는') == '곰은'
    assert fill('{이름}은/는 어떤 {이름}이었/였을까?', 이름='곰') == '곰은 어떤 곰이었을까?'
    assert fill('{이름}이랑/랑', 이름='여우') == '여우랑'
    assert present('꼬리가 몸통만큼 길었어?') == '꼬리가 몸통만큼 길어'
    assert present('나무 위에 있었어?') == '나무 위에 있어'
