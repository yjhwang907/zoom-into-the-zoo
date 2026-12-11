"""나이 추정 머신러닝 실험: 어떤 방법을 쓸지 정하고, 앞으로 모이는 자료로 계속 돌릴 방법을 시험한다.

  python3 tools/age_ml.py                 # 전체 실험 (몇 분) → docs/나이추정_머신러닝_결과.md + 그림 + CSV
  python3 tools/age_ml.py --quick         # 표본을 줄여서 빠르게

가상 아이 만들기 (진짜 아이 자료가 아직 없으므로)
  - 나이: 3.0~14.99세를 개월 단위로, 부스에 오는 분포를 가정 (5~10세가 많음), 성별 반반
  - 키: 2017 소아청소년 성장도표 LMS 그대로 (그 개월·성별의 진짜 분포에서 뽑음) + 카메라 측정오차
  - 얼굴너비·눈동자사이너비: 2023 인체치수조사 (나이 사이는 직선으로 이음) + 카메라 측정오차, 15%는 얼굴 못 잼
  - 같은 나이 안에서 키와 얼굴 크기는 상관 ρ=0.3 (가정: 큰 아이가 얼굴도 조금 큼)

실험 A (지금 쓸 모델 고르기): 기준 자료만으로 만든 가상 아이 6만 명으로 학습, 다른 2만 명으로 평가
실험 B (앞으로 모일 자료로 계속 학습): '진짜 부스'는 기준 자료와 다르게 만든다
  (신발 때문에 키 +1.5cm, 얼굴 윤곽점이 바깥이라 얼굴너비 +0.9cm, 측정이 더 흔들림, 나이 분포도 다름)
  → 진짜 자료 n명(0~800)이 모였을 때 각 방법의 성능을 진짜 부스 아이 5천 명으로 평가 (3번 반복 평균)
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import sys
import time

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from animal20q import age_model as AM  # noqa: E402

OUT_MD = os.path.join(BASE, 'docs', '나이추정_머신러닝_결과.md')
OUT_CSV = os.path.join(BASE, 'docs', '나이추정_머신러닝_결과.csv')
OUT_PNG = os.path.join(BASE, 'docs', '나이추정_학습곡선.png')
LMS = os.path.join(BASE, 'data', 'growth_height_lms_2017.csv')
REF = os.path.join(BASE, 'data', AM.REF_FILE)
FEATS = AM.FEATURES
BOOTH_W = {3: .4, 4: .7, 5: 1, 6: 1.2, 7: 1.2, 8: 1.2, 9: 1.1, 10: 1, 11: .7, 12: .5, 13: .3, 14: .2}


# ---------------------------------------------------------------------------- 가상 아이
class Population:
    def __init__(self):
        self.lms = {}
        for r in csv.DictReader(open(LMS, encoding='utf-8-sig')):
            self.lms[(r['성별'], int(r['개월']))] = (float(r['L']), float(r['M']), float(r['S']))
        self.ref = AM.load_reference(REF)

    def face(self, f, sex, age_f):
        a0 = int(min(13, max(3, math.floor(age_f - 0.5))))
        t = min(1.0, max(0.0, age_f - 0.5 - a0))
        m0, s0, _ = self.ref[(a0, sex, f)]
        m1, s1, _ = self.ref[(a0 + 1, sex, f)]
        return m0 + (m1 - m0) * t, s0 + (s1 - s0) * t

    def sample(self, n, rng, weights=BOOTH_W, shift=None, noise=None, rho=0.3, missing=0.15):
        shift = shift or {}
        noise = noise or AM.MEAS_SD
        ages = np.array(sorted(weights))
        p = np.array([weights[a] for a in ages], float)
        a_int = rng.choice(ages, size=n, p=p / p.sum())
        month = a_int * 12 + rng.integers(0, 12, n)
        sex = np.where(rng.random(n) < 0.5, '남', '여')
        z = rng.standard_normal(n)
        zf = rho * z + math.sqrt(1 - rho ** 2) * rng.standard_normal(n)
        zi = rho * z + math.sqrt(1 - rho ** 2) * rng.standard_normal(n)
        X = np.zeros((n, 3))
        for i in range(n):
            L, M, S = self.lms[(sex[i], int(month[i]))]
            X[i, 0] = M * math.exp(S * z[i]) if abs(L) < 1e-6 else M * (1 + L * S * z[i]) ** (1 / L)
            af = month[i] / 12
            mu, sd = self.face('face_w', sex[i], af)
            X[i, 1] = mu + sd * zf[i]
            mu, sd = self.face('ipd', sex[i], af)
            X[i, 2] = mu + sd * zi[i]
        for j, f in enumerate(FEATS):
            X[:, j] += shift.get(f, 0.0) + rng.normal(0, noise[f], n)
        X[rng.random(n) < missing, 1:] = np.nan
        return X, month / 12.0


# ---------------------------------------------------------------------------- 방법들
def to_dicts(X):
    return [{f: (None if np.isnan(v) else float(v)) for f, v in zip(FEATS, row)} for row in X]


class NB:
    """지금 게임에 들어 있는 모델 (기준 자료 생성 모델 = 나이브 베이즈) + 모인 자료로 보정 학습"""
    name = '생성 모델(나이브 베이즈)+보정'

    def __init__(self, use=FEATS):
        self.m = AM.AgeModel(AM.load_reference(REF))
        self.m.use = tuple(use)

    def fit(self, X=None, y=None, real=None):
        if real is not None:
            Xr, yr = real
            S = [dict(d, band=AM.band_of_age(int(a)), age=int(a)) for d, a in zip(to_dicts(Xr), yr)]
            self.m.fit(S)
        return self

    def predict_age(self, X):
        out = []
        for d in to_dicts(X):
            r = self.m.predict(d)
            out.append(r['age'] if r.get('ok') else 8.0)
        return np.array(out)


def design(X, cols):
    """결측 얼굴 → 평균으로 채우고 '없음' 표시 + 키², 키×얼굴"""
    Z = X[:, cols].copy()
    if 1 in cols:
        miss = np.isnan(X[:, 1]).astype(float)
        mean = np.array([140.0, 11.8, 5.8])[cols]
        Z = np.where(np.isnan(Z), mean, Z)
        h = Z[:, 0]
        return np.column_stack([Z, (h - 130) ** 2 / 100, miss])
    return np.column_stack([Z, (Z[:, 0] - 130) ** 2 / 100])


class SK:
    """사이킷런 모델: 기준 자료 가상 아이 + 모인 진짜 자료(가중치 w배)로 학습"""

    def __init__(self, kind, cols=(0, 1, 2), w_real=20.0, real_only=False):
        self.kind, self.cols, self.w_real, self.real_only = kind, list(cols), w_real, real_only
        self.name = {'lr': '로지스틱 회귀(나이 12반)', 'hgb': '그래디언트 부스팅', 'knn': 'k-최근접 이웃(k=50)',
                     'lin': '선형 회귀(나이 숫자)'}[kind] + (' · 진짜 자료만' if real_only else '')

    def _model(self):
        from sklearn.ensemble import HistGradientBoostingClassifier
        from sklearn.linear_model import LinearRegression, LogisticRegression
        from sklearn.neighbors import KNeighborsRegressor
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        return {'lr': lambda: make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=600)),
                'hgb': lambda: HistGradientBoostingClassifier(max_iter=150, learning_rate=0.08, max_leaf_nodes=15),
                'knn': lambda: make_pipeline(StandardScaler(), KNeighborsRegressor(n_neighbors=50)),
                'lin': lambda: make_pipeline(StandardScaler(), LinearRegression())}[self.kind]()

    def fit(self, X, y, real=None):
        Xs, ys, ws = [], [], []
        if not self.real_only:
            Xs.append(X); ys.append(y); ws.append(np.ones(len(y)))
        if real is not None and len(real[1]):
            Xs.append(real[0]); ys.append(real[1]); ws.append(np.full(len(real[1]), self.w_real))
        Xa, ya, wa = np.vstack(Xs), np.concatenate(ys), np.concatenate(ws)
        D = design(Xa, self.cols) if self.kind != 'hgb' else Xa[:, self.cols]
        self.model = self._model()
        if self.kind in ('lr', 'hgb'):
            yc = np.clip(np.floor(ya), 3, 14).astype(int)
            kw = {('logisticregression__sample_weight' if self.kind == 'lr' else 'sample_weight'): wa}
            self.model.fit(D, yc, **kw)
        elif self.kind == 'knn':
            self.model.fit(D, ya)                     # kNN은 가중치 없음
        else:
            self.model.fit(D, ya, linearregression__sample_weight=wa)
        return self

    def predict_age(self, X):
        D = design(X, self.cols) if self.kind != 'hgb' else X[:, self.cols]
        if self.kind in ('lr', 'hgb'):
            P = self.model.predict_proba(D)
            return P @ self.model.classes_.astype(float)
        return self.model.predict(D) - 0.5          # 숫자 회귀는 '만 나이 + 0.5' 근처를 맞히므로 정수 나이와 맞춤


def metrics(age_true, age_hat):
    yt = np.clip(np.floor(age_true), 3, 14).astype(int)
    yp = np.clip(np.round(age_hat), 3, 14).astype(int)
    bt = np.array([AM.band_of_age(a) for a in yt])
    bp = np.array([AM.band_of_age(a) for a in yp])
    d = np.abs(yp - yt)
    return dict(exact=float(np.mean(d == 0)), within1=float(np.mean(d <= 1)), mae=float(np.mean(d)),
                band=float(np.mean(bt == bp)), harder=float(np.mean(bp > bt)))


# ---------------------------------------------------------------------------- 실험
def experiment_a(pop, n_train, n_test, seed=0, log=print):
    rng = np.random.default_rng(seed)
    Xtr, ytr = pop.sample(n_train, rng)
    Xte, yte = pop.sample(n_test, rng)
    rows = []
    cands = [('키만', NB(('height',))), ('키+얼굴', NB())]
    for kind in ('lr', 'hgb', 'knn', 'lin'):
        cands.append(('키만', SK(kind, cols=(0,))))
        cands.append(('키+얼굴', SK(kind)))
    rows.append(dict(exp='A', method='A0 키 고정 구간(옛 방식)', feats='키만',
                     **metrics(yte, np.array([{1: 5, 2: 8, 3: 11}[AM.band_from_height_cutoffs(h)] for h in Xte[:, 0]]))))
    for feats, m in cands:
        t = time.time()
        m.fit(Xtr, ytr)
        r = dict(exp='A', method=m.name.replace('+보정', ''), feats=feats, **metrics(yte, m.predict_age(Xte)))
        r['sec'] = round(time.time() - t, 1)
        rows.append(r)
        log(f"  A {r['method']:<24}{feats:<6} 정확 {r['exact']:.1%} ±1살 {r['within1']:.1%} MAE {r['mae']:.2f} "
            f"연령대 {r['band']:.1%}")
    return rows


REAL_SHIFT = {'height': 1.5, 'face_w': 0.9, 'ipd': -0.15}
REAL_NOISE = {'height': 2.2, 'face_w': 0.8, 'ipd': 0.35}
REAL_W = {3: .2, 4: .5, 5: 1, 6: 1.5, 7: 1.6, 8: 1.4, 9: 1.1, 10: .8, 11: .5, 12: .3, 13: .2, 14: .1}


def experiment_b(pop, ns, n_syn, n_test, reps, log=print):
    rows = []
    for rep in range(reps):
        rng = np.random.default_rng(100 + rep)
        Xs, ys = pop.sample(n_syn, rng)
        Xte, yte = pop.sample(n_test, rng, weights=REAL_W, shift=REAL_SHIFT, noise=REAL_NOISE)
        Xpool, ypool = pop.sample(max(ns), rng, weights=REAL_W, shift=REAL_SHIFT, noise=REAL_NOISE)
        for n in ns:
            real = (Xpool[:n], ypool[:n]) if n else None
            ms = [NB(), SK('lr'), SK('hgb')]
            if n >= 100:
                ms += [SK('lr', real_only=True, w_real=1), SK('hgb', real_only=True, w_real=1)]
            for m in ms:
                m.fit(Xs, ys, real=real)
                rows.append(dict(exp='B', rep=rep, n_real=n, method=m.name, feats='키+얼굴',
                                 **metrics(yte, m.predict_age(Xte))))
        log(f'  B 반복 {rep + 1}/{reps} 끝')
    # 평균
    out = {}
    for r in rows:
        k = (r['method'], r['n_real'])
        out.setdefault(k, []).append(r)
    avg = []
    for (meth, n), rs in sorted(out.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        a = dict(exp='B', method=meth, feats='키+얼굴', n_real=n)
        for key in ('exact', 'within1', 'mae', 'band', 'harder'):
            a[key] = float(np.mean([r[key] for r in rs]))
        avg.append(a)
    return avg


def plot(avg, ns, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for fp in ('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc', '/usr/share/fonts/truetype/nanum/NanumGothic.ttf'):
        if os.path.exists(fp):
            font_manager.fontManager.addfont(fp)
            plt.rcParams['font.family'] = font_manager.FontProperties(fname=fp).get_name()
            break
    meths = sorted({a['method'] for a in avg}, key=lambda m: (('진짜' in m), m))
    fig, axs = plt.subplots(1, 2, figsize=(11, 4.2))
    for meth in meths:
        pts = [(a['n_real'], a) for a in avg if a['method'] == meth]
        xs = [p[0] for p in pts]
        axs[0].plot(xs, [p[1]['mae'] for p in pts], marker='o', label=meth)
        axs[1].plot(xs, [p[1]['within1'] * 100 for p in pts], marker='o', label=meth)
    axs[0].set_title('나이 오차 (MAE, 살) — 낮을수록 좋음')
    axs[1].set_title('±1살 안에 맞힌 비율 (%) — 높을수록 좋음')
    for ax in axs:
        ax.set_xlabel('모인 진짜 부스 자료 (명)')
        ax.set_xscale('symlog', linthresh=25)
        ax.set_xticks(ns)
        ax.set_xticklabels([str(n) for n in ns])
        ax.grid(alpha=.3)
    axs[1].legend(fontsize=8, loc='lower right')
    fig.tight_layout()
    fig.savefig(path, dpi=150)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quick', action='store_true')
    a = ap.parse_args()
    pop = Population()
    nA, nT = (8000, 4000) if a.quick else (60000, 20000)
    ns = [0, 25, 50, 100, 200, 400, 800]
    print('실험 A: 기준 자료만으로 모델 비교')
    A = experiment_a(pop, nA, nT)
    print('실험 B: 진짜 자료가 모일 때')
    B = experiment_b(pop, ns, 6000 if a.quick else 20000, 2000 if a.quick else 5000, 1 if a.quick else 3)
    keys = ['exp', 'method', 'feats', 'n_real', 'exact', 'within1', 'mae', 'band', 'harder']
    with open(OUT_CSV, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, keys, extrasaction='ignore')
        w.writeheader()
        for r in A + B:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    plot(B, ns, OUT_PNG)
    print('→', OUT_CSV, OUT_PNG)
    return A, B


if __name__ == '__main__':
    main()
