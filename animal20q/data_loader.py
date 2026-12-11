"""엑셀(Animal_20Q_RaspberryPi_Data.xlsx) → 게임 데이터.

시트 이름·열 순서는 고정. 검사에 실패하면 DataError로 어떤 시트·행이 잘못됐는지 알려 준다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from openpyxl import load_workbook


class DataError(Exception):
    pass


@dataclass
class Group:
    idx: int
    name: str
    species: list[str]
    alias: str
    fact: str
    emoji: str = ''


@dataclass
class Question:
    id: str
    grp: str
    cat: str
    lv: int
    rel: str
    fmt: str
    text: str
    opts: list[str]
    t: str                                   # 'yn' | 'mc' | 'dyn'
    raw: list[str] = field(default_factory=list)        # 엑셀 칸 원문 (대표 동물 순서)
    truth: list = field(default_factory=list)            # yn/mc: 대표 동물별 정답 보기 번호 tuple 또는 None
    sets: list = field(default_factory=list)             # dyn: 대표 동물별 해당 보기 집합(frozenset)
    texts: dict = field(default_factory=dict)            # 나이대별 문장 {1: 쉬운 말, 2: 보통 말, 3: 자세한 말}
    opts_lv: dict = field(default_factory=dict)          # 나이대별 보기 {1: [...], 3: [...]} (개수·순서 같음)


@dataclass
class Question2:
    id: str
    group: str
    rel: str
    text: str
    raw: list[str]
    truth: list                              # 종별 (0,) (1,) 또는 None
    texts: dict = field(default_factory=dict)


@dataclass
class GameData:
    groups: list[Group]
    q1: list[Question]
    q2: dict[str, list[Question2]]
    cfg: dict
    med: list[tuple[float, float]]           # (나이, 평균 키)
    lines: dict[tuple[str, str], tuple[str, str, list[str]]]
    color_check: dict = field(default_factory=dict)      # 종 → (색 집합, 무늬 집합)  · 검사용

    def __post_init__(self):
        self.qi = {q.id: q for q in self.q1}
        self.gi = {g.name: g.idx for g in self.groups}

    def line(self, stage: str, situation: str):
        try:
            return self.lines[(stage, situation)]
        except KeyError:
            raise DataError(f"'대사' 시트에 ({stage}, {situation}) 줄이 없어요")


def parse_truth(t: str, opts: list[str], s) -> tuple | None:
    """엑셀 칸 값 → 정답 보기 번호 tuple. None = 정보 없음(점수에 반영 안 함)."""
    if s is None:
        return None
    s = str(s).strip()
    if not s or s.startswith('종마다'):
        return None
    if t == 'yn':
        return (0,) if s == '예' else (1,) if s == '아니요' else None
    if s.startswith('애매'):
        parts = [p.strip() for p in s.split(':', 1)[1].split('/')] if ':' in s else []
        idx = tuple(opts.index(p) for p in parts if p in opts)
        return idx or None
    return (opts.index(s),) if s in opts else None


def _num(v):
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    try:
        return int(s)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            return s


def load(path: str) -> GameData:
    try:
        wb = load_workbook(path, data_only=True, read_only=False)
    except FileNotFoundError:
        raise DataError(f'데이터 파일이 없어요: {path}')
    need = ['엔진 설정값', '키 기준표', '대사', '대표 동물 23', '1단계 질문표', '2단계 질문표', '색·무늬 (자동 보기)']
    for n in need:
        if n not in wb.sheetnames:
            raise DataError(f"'{n}' 시트가 없어요")

    # ---- 엔진 설정값
    cfg = {}
    for r, row in enumerate(wb['엔진 설정값'].iter_rows(min_row=5, values_only=True), 5):
        if not row[0]:
            continue
        cfg[str(row[0]).strip()] = _num(row[1])
    cfg = _expand_cfg(cfg)

    # ---- 대표 동물
    groups = []
    ws = wb['대표 동물 23']
    for r, row in enumerate(ws.iter_rows(min_row=5, values_only=True), 5):
        if not row[0]:
            break
        sp = [s.strip() for s in str(row[2]).split(',') if s.strip()]
        if len(sp) != int(row[1]):
            raise DataError(f"'대표 동물 23' {r}행: 종 수({row[1]})와 종 목록({len(sp)}개)이 달라요")
        groups.append(Group(len(groups), str(row[0]).strip(), sp, row[3] or '', row[5] or '', (row[7] or '') if len(row) > 7 else ''))
    names = [g.name for g in groups]

    # ---- 1단계
    ws = wb['1단계 질문표']
    hdr = [c.value for c in ws[4]]
    gcols = hdr[8:8 + len(groups)]
    if gcols != names:
        raise DataError("'1단계 질문표' 4행의 대표 동물 열 순서가 '대표 동물 23'과 달라요")
    q1 = []
    for r, row in enumerate(ws.iter_rows(min_row=5, values_only=True), 5):
        if not row[0]:
            break
        qid, grp, cat, lv, rel, fmt, text, opts = row[:8]
        raw = [('' if v is None else str(v)) for v in row[8:8 + len(groups)]]
        t = 'dyn' if fmt == '자동 4지선다' else 'yn' if fmt == '예/아니요' else 'mc' if fmt in ('3지선다', '4지선다') else None
        if t is None:
            raise DataError(f"'1단계 질문표' {r}행: 형식 '{fmt}'을 모르겠어요")
        if rel not in ('쉬움', '보통', '어려움'):
            raise DataError(f"'1단계 질문표' {r}행: 관찰 난이도 '{rel}'은 쉬움·보통·어려움 중 하나여야 해요")
        ol = [o.strip() for o in str(opts).split(' / ')] if t != 'yn' else ['예', '아니요']
        q = Question(str(qid), str(grp), str(cat or ''), int(lv), rel, fmt, str(text), ol, t, raw)
        if t == 'dyn':
            q.sets = [frozenset(s.strip() for s in v.split(',') if s.strip()) for v in raw]
            for gi, s in enumerate(q.sets):
                bad = s - set(ol)
                if bad:
                    raise DataError(f"'1단계 질문표' {r}행 {names[gi]}: 보기 목록에 없는 값 {sorted(bad)}")
        else:
            q.truth = [parse_truth(t, ol, v) for v in raw]
        q1.append(q)

    # ---- 2단계
    ws = wb['2단계 질문표']
    q2: dict[str, list[Question2]] = {}
    sp_rows: dict[str, list[str]] = {}
    for r, row in enumerate(ws.iter_rows(min_row=5, values_only=True), 5):
        if not row[0]:
            continue
        g = str(row[0]).strip()
        if not row[1]:
            sp_rows[g] = [str(v) for v in row[4:11] if v]
            continue
        n = len(sp_rows.get(g, []))
        raw = [('' if v is None else str(v)) for v in row[4:4 + n]]
        q2.setdefault(g, []).append(Question2(str(row[1]), g, str(row[2]), str(row[3]), raw,
                                              [parse_truth('yn', ['예', '아니요'], v) for v in raw]))
    for g, sps in sp_rows.items():
        if g not in names:
            raise DataError(f"'2단계 질문표': 모르는 대표 동물 '{g}'")
        if sps != groups[names.index(g)].species:
            raise DataError(f"'2단계 질문표': {g}의 종 순서가 '대표 동물 23'과 달라요")

    # ---- 나이대별 질문 말투 (있으면)
    qi = {q.id: q for q in q1}
    for q in q1:
        q.texts = {2: q.text}
    if '질문 말투' in wb.sheetnames:
        for r, row in enumerate(wb['질문 말투'].iter_rows(min_row=5, values_only=True), 5):
            if not row[0] or row[0] not in qi:
                continue
            q = qi[row[0]]
            for lv, col in ((1, 1), (3, 3)):
                if row[col]:
                    q.texts[lv] = str(row[col]).strip()
            for lv, col in ((1, 4), (3, 5)):
                if len(row) > col and row[col] and q.t == 'mc':
                    ol = [o.strip() for o in str(row[col]).split(' / ')]
                    if len(ol) != len(q.opts):
                        raise DataError(f"'질문 말투' {r}행 {q.id}: 보기 개수가 질문표({len(q.opts)}개)와 달라요")
                    q.opts_lv[lv] = ol
    q2i = {q.id: q for qs in q2.values() for q in qs}
    for q in q2i.values():
        q.texts = {2: q.text}
    if '2단계 말투' in wb.sheetnames:
        for row in wb['2단계 말투'].iter_rows(min_row=5, values_only=True):
            if not row[0] or row[0] not in q2i:
                continue
            for lv, col in ((1, 2), (3, 4)):
                if row[col]:
                    q2i[row[0]].texts[lv] = str(row[col]).strip()

    # ---- 키 기준표
    med = []
    for row in wb['키 기준표'].iter_rows(min_row=5, max_row=14, values_only=True):
        if row[0] is not None:
            med.append((float(row[0]), float(row[1])))

    # ---- 대사
    lines = {}
    for row in wb['대사'].iter_rows(min_row=5, values_only=True):
        if not row[0]:
            continue
        btns = [b.strip() for b in str(row[4] or '').split(' / ') if b.strip()]
        lines[(str(row[0]).strip(), str(row[1]).strip())] = (row[2] or '', row[3] or '', btns)

    # ---- 색·무늬 (검사용)
    wc = wb['색·무늬 (자동 보기)']
    labels = [c.value for c in wc[4]][2:]
    color_check = {}
    for row in wc.iter_rows(min_row=5, values_only=True):
        if not row[0] or row[0] == '해당 종 수':
            break
        on = {labels[i] for i, v in enumerate(row[2:2 + len(labels)]) if v == '●'}
        color_check[str(row[0])] = on

    return GameData(groups, q1, q2, cfg, med, lines, color_check)


def _expand_cfg(c: dict) -> dict:
    """문자열 설정값을 쓰기 좋은 모양으로 바꾼다."""
    out = dict(c)
    out['rel_pc'] = {k: c[f'rel_pc.{k}'] for k in ('쉬움', '보통', '어려움')}
    out['rel_w'] = {k: c[f'rel_w.{k}'] for k in ('쉬움', '보통', '어려움')}
    out['modes'] = {m: dict(max_q=int(c[f'{m}.max_q']), top_n=int(c[f'{m}.top_n']), max_guess=int(c[f'{m}.max_guess']))
                    for m in ('game', 'eval')}
    out['modes']['train'] = dict(max_q=int(c.get('train.max_q', 10)), top_n=int(c.get('game.top_n', 3)), max_guess=0)
    out['summary_at'] = [int(x) for x in str(c['summary_at']).split(',')]
    out['reask_fallback'] = dict(p.split('>') for p in str(c['reask_fallback']).split(','))
    out['height.calib'] = [(float(a), float(b)) for a, b in (p.split('=') for p in str(c['height.calib']).split(','))]
    out['height.head_cm'] = float(c.get('height.head_cm', 10))
    out['height.head_ratio'] = float(c.get('height.head_ratio', 0.6))
    for k, dv in (('height.hair_luma', 120), ('height.hair_contrast', 30), ('height.hair_row_need', 0.03), ('height.hair_gap_fill', 0.7), ('height.hair_max_cm', 22)):
        out[k] = float(c.get(k, dv))
    out['height.crop'] = str(c.get('height.crop', 'square')).strip()
    out['height.zone'] = tuple(float(x) for x in str(c['height.zone']).split(','))
    out['height.run'] = tuple(int(x) for x in str(c['height.run']).split(','))
    w, h = str(c['height.work_size']).lower().split('x')
    out['height.work_size'] = (int(w), int(h))
    return out
