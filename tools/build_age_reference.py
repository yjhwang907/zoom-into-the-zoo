"""나이 추정 기준표 만들기 (v2: 3~14세)

  python3 tools/build_age_reference.py

입력
  data/src/2017_소아청소년_성장도표.xlsx  (질병관리청·대한소아과학회 2017 소아청소년 성장도표, '연령별 신장' LMS 표)
  data/age_reference_2023.csv            (2023 한국인 인체치수조사: 얼굴너비·눈동자사이너비 5~13세)
출력
  data/growth_height_lms_2017.csv   성별·개월(24~216)별 L, M, S  — 키 분포를 그대로 쓰는 원자료
  data/age_reference_v2.csv         나이(3~14세)·성별·항목별 평균·표준편차 — 게임의 나이 모델이 읽는 표
  data/age_synth_v2.npz             기준 가상 아이 2만 명 (키 LMS + 얼굴 2023 + 카메라 측정오차) — 로지스틱 회귀 학습용
  data/age_lr_default.json          기준 가상 아이로만 학습한 로지스틱 회귀 (진짜 자료가 모이기 전 기본값)
    · 키: 그 나이 12개월(만 a세 0~11개월) LMS 분포를 섞은 분포의 평균·표준편차 (수치 계산)
    · 얼굴너비·눈동자: 2023 자료. 3·4·14세는 5~13세 직선 추세로 늘려 잡음 (실측 아님, 표준편차 ×1.25)
"""
import csv
import os

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, 'data', 'src', '2017_소아청소년_성장도표.xlsx')
LMS_OUT = os.path.join(BASE, 'data', 'growth_height_lms_2017.csv')
REF23 = os.path.join(BASE, 'data', 'age_reference_2023.csv')
REF_OUT = os.path.join(BASE, 'data', 'age_reference_v2.csv')
AGES = range(3, 15)
SEX = {1: '남', 2: '여'}


def read_lms():
    import openpyxl
    ws = openpyxl.load_workbook(SRC, read_only=True, data_only=True)['연령별 신장']
    rows, sex = [], None
    for r in ws.iter_rows(min_row=3, values_only=True):
        if r[0] is not None:
            sex = int(r[0])
        if r[2] is None or r[3] is None:
            continue
        rows.append((SEX[sex], int(r[2]), float(r[3]), float(r[4]), float(r[5])))
    return rows


def lms_quantile(L, M, S, z):
    z = np.asarray(z, float)
    return M * np.exp(S * z) if abs(L) < 1e-6 else M * (1 + L * S * z) ** (1 / L)


def main():
    lms = [r for r in read_lms() if 24 <= r[1] <= 216]
    with open(LMS_OUT, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['성별', '개월', 'L', 'M', 'S', '출처'])
        for r in lms:
            w.writerow([*r, '2017 소아청소년 성장도표 (질병관리청·대한소아과학회) 연령별 신장'])
    table = {(s, m): (L, M, S) for s, m, L, M, S in lms}
    z = np.linspace(-4, 4, 801)
    wz = np.exp(-z ** 2 / 2)
    wz /= wz.sum()
    out = []
    for a in AGES:
        for s in ('남', '여'):
            xs = np.concatenate([lms_quantile(*table[(s, a * 12 + k)], z) for k in range(12)])
            ws = np.concatenate([wz] * 12) / 12
            mu = float((xs * ws).sum())
            sd = float(np.sqrt(((xs - mu) ** 2 * ws).sum()))
            out.append([a, s, 'height', 0, round(mu, 2), round(sd, 2),
                        f'2017 소아청소년 성장도표 LMS (만 {a}세 0~11개월 섞음)'])
    ref = {}
    for row in csv.DictReader(open(REF23, encoding='utf-8-sig')):
        ref[(int(row['나이']), row['성별'], row['항목'])] = row
    for f in ('face_w', 'ipd'):
        for s in ('남', '여'):
            ages = list(range(5, 14))
            mus = np.array([float(ref[(a, s, f)]['평균(cm)']) for a in ages])
            sds = np.array([float(ref[(a, s, f)]['표준편차(cm)']) for a in ages])
            k, b = np.polyfit(ages, mus, 1)
            for a in AGES:
                if (a, s, f) in ref:
                    r = ref[(a, s, f)]
                    out.append([a, s, f, r['측정수'], r['평균(cm)'], r['표준편차(cm)'], r['출처']])
                else:
                    near = sds[0] if a < 5 else sds[-1]
                    out.append([a, s, f, 0, round(k * a + b, 2), round(float(near) * 1.25, 3),
                                '외삽: 2023 자료 5~13세 직선 추세 (실측 아님, SD×1.25)'])
    out.sort(key=lambda r: (r[0], r[1], r[2]))
    with open(REF_OUT, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['나이', '성별', '항목', '측정수', '평균(cm)', '표준편차(cm)', '출처'])
        w.writerows(out)
    print(f'{LMS_OUT}: {len(lms)}줄\n{REF_OUT}: {len(out)}줄')
    # 기준 가상 아이 + 기본 로지스틱 회귀
    import sys
    sys.path.insert(0, BASE)
    sys.path.insert(0, os.path.join(BASE, 'tools'))
    from age_ml import Population
    from animal20q.age_lr import AgeLR
    from animal20q import age_model as AM
    X, age = Population().sample(20000, np.random.default_rng(0))
    np.savez_compressed(os.path.join(BASE, 'data', 'age_synth_v2.npz'), X=X.astype(np.float32),
                        age=np.clip(np.floor(age), 3, 14).astype(np.int8))
    m = AgeLR(AM.load_reference(REF_OUT), None, os.path.join(BASE, 'data', 'age_synth_v2.npz'))
    m.save(os.path.join(BASE, 'data', 'age_lr_default.json'))
    print('기준 가상 아이 2만 명 + 기본 로지스틱 회귀 저장')
    for a in AGES:
        h = [r for r in out if r[0] == a and r[2] == 'height']
        print(a, '세 키', ' / '.join(f'{r[1]} {r[4]}±{r[5]}' for r in h))


if __name__ == '__main__':
    main()
