"""나이 추정 v2: 다항 로지스틱 회귀 (나이 3~14세 12반) — numpy만으로 학습·예측 (라즈베리파이에 sklearn 필요 없음).

왜 이 방법인가 (tools/age_ml.py 실험, docs/나이추정_머신러닝_결과.md)
  - 기준 자료로 만든 가상 아이로 비교했을 때 생성 모델(나이브 베이즈)·그래디언트 부스팅·k-최근접·선형 회귀보다
    조금씩 낫거나 같고, 진짜 부스 자료가 섞여 들어올 때 가장 안정적으로 좋아졌다.
  - 확률(나이별·연령대별)을 바로 주므로 게임의 '첫 질문 난이도'·'예측 나이' 화면에 그대로 쓸 수 있다.

학습 자료 = 기준 가상 아이 (data/age_synth_v2.npz, 2만 명) + 모인 진짜 자료 × 가중치
  - 기준 가상 아이: 2017 성장도표 키 LMS + 2023 인체치수조사 얼굴 + 카메라 측정오차 (tools/build_age_reference.py)
  - 진짜 자료: 보호자 동의 후 아이가 누른 '실제 나이' + 그때 잰 숫자 (~/.animal20q/age_samples.jsonl)
  - 진짜 자료 가중치 w = 20 (실험에서 고름). 진짜 자료가 많아질수록 기준 자료의 영향이 자연히 줄어든다.
특징(입력): 키, 얼굴너비, 눈동자사이너비, (키−130)²/100, 얼굴 못 잼 표시 (못 재면 평균으로 채움)
"""
from __future__ import annotations

import json
import math
import os
import time

import numpy as np

from . import age_model as AM

CLASSES = np.arange(3, 15)
FILL = np.array([140.0, 11.8, 5.8])
W_REAL = 20.0
L2 = 1e-3
# 믿을 수 있는 측정값 범위 (밖이면 카메라 거리·보정이 틀린 것 → 그 값은 '못 잼'으로)
FACE_OK = dict(face_w=(8.0, 17.0), ipd=(4.0, 8.5))
HEIGHT_OK = (70.0, 190.0)
Z_MAX = 3.0            # 진짜 자료: 누른 나이의 기준 키에서 표준편차 3배 넘게 벗어나면 학습에서 뺌 (잘못 누름·잘못 잼)
MAE_SLACK = 0.25       # 새 모델이 기준 가상 아이 검증에서 기본 모델보다 이만큼(살) 넘게 나빠지면 안 씀


def clean_feats(x: dict) -> dict:
    """얼굴 값이 사람 얼굴 범위 밖이면 버림 (예: 맥북 카메라처럼 170cm 거리가 아니면 cm 환산이 틀림)"""
    y = dict(x)
    for k, (lo, hi) in FACE_OK.items():
        v = y.get(k)
        if v is not None and not (lo <= float(v) <= hi):
            y[k] = None
    return y


def height_z(ref: dict, age: int, h: float) -> float:
    """그 나이 기준 키에서 몇 표준편차 떨어졌나 (남·여 중 가까운 쪽)"""
    zs = []
    for sex in ('남', '여'):
        m = ref.get((int(age), sex, 'height'))
        if m:
            zs.append(abs(h - m[0]) / max(m[1], 1e-6))
    return min(zs) if zs else 0.0


def clean_samples(samples: list[dict], ref: dict):
    """학습에 쓸 진짜 자료 고르기 → (쓸 자료, 뺀 개수와 이유)"""
    keep, drop = [], {}
    for s in samples:
        try:
            a, h = int(s['age']), float(s['height'])
        except Exception:
            drop['숫자 없음'] = drop.get('숫자 없음', 0) + 1
            continue
        if not (3 <= a <= 14):
            drop['나이 범위 밖'] = drop.get('나이 범위 밖', 0) + 1
        elif not (HEIGHT_OK[0] <= h <= HEIGHT_OK[1]):
            drop['키 범위 밖'] = drop.get('키 범위 밖', 0) + 1
        elif height_z(ref, min(a, 14), h) > Z_MAX:
            drop['그 나이에 안 맞는 키'] = drop.get('그 나이에 안 맞는 키', 0) + 1
        else:
            keep.append(clean_feats(s))
    return keep, drop


def design(X: np.ndarray) -> np.ndarray:
    """X: (n, 3) [키, 얼굴너비, 눈동자] (nan = 못 잼) → (n, 5)"""
    X = np.asarray(X, float)
    miss = np.isnan(X[:, 1]) | np.isnan(X[:, 2])
    Z = np.where(np.isnan(X), FILL, X)
    Z[miss, 1:] = FILL[1:]
    return np.column_stack([Z, (Z[:, 0] - 130.0) ** 2 / 100.0, miss.astype(float)])


def softmax(Z):
    Z = Z - Z.max(axis=1, keepdims=True)
    E = np.exp(Z)
    return E / E.sum(axis=1, keepdims=True)


def fit_softmax(D, y, w, l2=L2, iters=600, lr=0.5):
    """가중치 있는 다항 로지스틱 회귀 (표준화 + 모멘텀 경사하강, 전체 배치). 몇 초 안에 끝남."""
    mu, sd = D.mean(axis=0), D.std(axis=0) + 1e-9
    Xs = (D - mu) / sd
    n, k = Xs.shape
    C = len(CLASSES)
    Y = np.zeros((n, C))
    Y[np.arange(n), np.clip(y - CLASSES[0], 0, C - 1)] = 1
    w = w / w.sum()
    W = np.zeros((k, C))
    b = np.log((Y * w[:, None]).sum(axis=0) + 1e-6)
    vW, vb = np.zeros_like(W), np.zeros_like(b)
    for _ in range(iters):
        P = softmax(Xs @ W + b)
        G = (P - Y) * w[:, None]
        gW = Xs.T @ G + l2 * W
        gb = G.sum(axis=0)
        vW = 0.9 * vW - lr * gW
        vb = 0.9 * vb - lr * gb
        W += vW
        b += vb
    return dict(mu=mu.tolist(), sd=sd.tolist(), W=W.tolist(), b=b.tolist())


class AgeLR:
    kind = 'lr'

    def __init__(self, ref: dict, params: dict | None = None, synth_path: str | None = None):
        self.ref = ref                      # 가상 카메라(virtual_face)가 씀
        self.use = AM.FEATURES
        self.synth_path = synth_path
        self.p = params or {}
        self.n_train = int(self.p.get('n_real', 0))
        self.trained_at = self.p.get('trained_at')
        if 'W' not in self.p:
            self.fit([])

    # ------------------------------------------------------------------ 예측
    def proba(self, X: np.ndarray) -> np.ndarray:
        D = design(X)
        Xs = (D - np.array(self.p['mu'])) / np.array(self.p['sd'])
        return softmax(Xs @ np.array(self.p['W']) + np.array(self.p['b']))

    def predict(self, x: dict) -> dict:
        x = clean_feats(x)
        v = [x.get(f) if f in self.use else None for f in AM.FEATURES]
        v = [np.nan if (a is None or not math.isfinite(float(a))) else float(a) for a in v]
        if math.isnan(v[0]):
            return dict(ok=False)
        P = self.proba(np.array([v]))[0]
        page = {int(a): float(p) for a, p in zip(CLASSES, P)}
        pb = {b: sum(p for a, p in page.items() if AM.band_of_age(a) == b) for b in AM.BANDS}
        band = max(pb, key=pb.get)
        used = [f for f, a in zip(AM.FEATURES, v) if not math.isnan(a)]
        return dict(ok=True, band=band, p_band=pb, p_age=page, age=float(sum(a * p for a, p in page.items())),
                    level=sum(b * p for b, p in pb.items()), conf=pb[band], used=used)

    # ------------------------------------------------------------------ 학습
    def synth(self):
        if not hasattr(self, '_syn'):
            z = np.load(self.synth_path)
            self._syn = (z['X'], z['age'].astype(int))
        return self._syn

    def fit(self, samples: list[dict], w_real=W_REAL):
        Xs, ys = self.synth()
        real, self.dropped = clean_samples([s for s in samples if s.get('height') and s.get('age') is not None], self.ref)
        if real:
            Xr = np.array([[s.get(f) if s.get(f) is not None else np.nan for f in AM.FEATURES] for s in real], float)
            yr = np.array([int(s['age']) for s in real])
            X, y = np.vstack([Xs, Xr]), np.concatenate([ys, yr])
            w = np.concatenate([np.ones(len(ys)), np.full(len(yr), w_real)])
        else:
            X, y, w = Xs, ys, np.ones(len(ys))
        self.p = fit_softmax(design(X), y, w)
        self.p.update(n_real=len(real), n_synth=int(len(ys)), w_real=w_real, trained_at=time.strftime('%Y-%m-%d %H:%M'),
                      model='다항 로지스틱 회귀 (나이 3~14세)', dropped=dict(self.dropped))
        self.n_train = len(real)
        self.trained_at = self.p['trained_at']
        return self

    # ------------------------------------------------------------------ 건강 검진 (쏠린 모델 막기)
    def check(self, default_mae: float | None = None):
        """(괜찮음, 설명). 키가 클수록 나이가 많아지는지 + 기준 가상 아이 검증 오차가 기본 모델보다 크게 나쁘지 않은지."""
        ages = [self.predict(dict(height=h))['age'] for h in (95, 110, 125, 140, 155)]
        if not all(b > a for a, b in zip(ages, ages[1:])) or ages[-1] - ages[0] < 5:
            return False, '키에 따라 나이가 안 바뀌어요 (' + ' · '.join(f'{h}cm→{a:.1f}살' for h, a in zip((95, 110, 125, 140, 155), ages)) + ')'
        mae = self.synth_mae()
        if default_mae is not None and mae > default_mae + MAE_SLACK:
            return False, f'기준 가상 아이 검증 오차 {mae:.2f}살 (기본 모델 {default_mae:.2f}살보다 많이 나쁨)'
        return True, f'검증 오차 {mae:.2f}살 · ' + ' · '.join(f'{h}cm→{a:.1f}살' for h, a in zip((95, 125, 155), ages[::2]))

    def synth_mae(self, n=4000):
        X, y = self.synth()
        X, y = X[-n:], y[-n:]
        P = self.proba(X)
        age = np.clip(np.rint(P @ CLASSES), 3, 14)
        return float(np.mean(np.abs(age - y)))

    # ------------------------------------------------------------------ 저장
    def params(self):
        return dict(self.p)

    def save(self, path: str):
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        json.dump(dict(self.p, kind='lr'), open(path, 'w', encoding='utf-8'), ensure_ascii=False)

    @classmethod
    def load(cls, ref_path: str, params_path: str | None, synth_path: str, default_path: str | None = None,
             use=AM.FEATURES):
        ref = AM.load_reference(ref_path)
        p = None
        for path in (params_path, default_path):
            if path and os.path.exists(path):
                try:
                    q = json.load(open(path, encoding='utf-8'))
                    if q.get('kind') == 'lr' and 'W' in q:
                        p = q
                        break
                except Exception:
                    pass
        m = cls(ref, p, synth_path)
        m.use = tuple(use)
        m.default_path = default_path
        m.health = (True, '')
        if p is not None and p.get('n_real') and default_path and os.path.exists(default_path):
            base = cls(ref, json.load(open(default_path, encoding='utf-8')), synth_path)
            m.base_mae = base.synth_mae()
            ok, why = m.check(m.base_mae)
            m.health = (ok, why)
            if not ok:                           # 학습한 모델이 쏠려 있으면 기본 모델로 돌아감 (파일은 그대로 둠)
                base.use = tuple(use)
                base.default_path = default_path
                base.health = (False, f'학습한 모델이 쏠려 있어서 기본 모델을 써요: {why}')
                base.base_mae = m.base_mae
                return base
        return m

    def summary(self) -> str:
        if not self.n_train:
            return f'로지스틱 회귀 · 기준 자료만 (아직 진짜 자료 없음, {self.trained_at or "-"})'
        return f'로지스틱 회귀 · 진짜 자료 {self.n_train}명 ×{self.p.get("w_real", W_REAL):g} + 기준 가상 아이 ({self.trained_at})'
