"""카메라로 잰 키·얼굴너비·눈동자사이너비 → 나이(연령대) 추정 + 계속 배우기.

기준 자료 v2 (data/age_reference_v2.csv, tools/build_age_reference.py 로 만듦)
  - 키: 2017 소아청소년 성장도표(질병관리청·대한소아과학회) 연령별 신장 LMS, 3~14세 (만 a세 12개월 분포를 섞음)
  - 얼굴너비·눈동자사이너비: 2023 한국인 인체치수조사(아동·청소년) 7~13세 실측,
    3~6·14세는 직선 추세로 늘려 잡은 값 (실측 아님, 표준편차 ×1.25)
  (옛 v1: data/age_reference_2023.csv, 5~13세)

모델 (가우시안 생성 모델 = 나이 3~14세 12개 반의 나이브 베이즈 분류기):
  P(나이 | x) ∝ P(나이) · ½ Σ_성별 Π_항목 N(x_항목 ; μ + 보정, σ² + 측정오차² + 추가분산)
  - 성별은 모르므로 남·여 반반 섞음, 못 잰 항목은 빼고 계산
  - 연령대 1 = 6세 이하, 2 = 7~9세, 3 = 10세 이상 (첫 질문 난이도)
  - 왜 이 방법인지(다른 머신러닝과 비교): docs/나이추정_머신러닝_결과.md · tools/age_ml.py

배우는 부분 (보호자가 '나이대 알려 주기 + 저장 동의'를 한 아이들의 숫자 3개로):
  1) 항목별 보정(offset): 카메라로 잰 값과 3D 스캔 값의 체계적 차이 (예: 얼굴 윤곽점은 광대보다 바깥)
  2) 항목별 추가분산: 카메라 측정이 기준 자료보다 얼마나 더 흔들리는지
  3) 연령대 사전확률: 실제로 부스에 오는 아이들의 나이 분포
  4) 연령대별 실제 데이터 분포: 데이터가 쌓일수록 기준 자료 대신 우리 데이터를 더 믿음 (가짜 표본 n0개와 섞기)
"""
from __future__ import annotations

import csv
import json
import math
import os
import time

import numpy as np

FEATURES = ('height', 'face_w', 'ipd')
FEAT_KO = {'height': '키', 'face_w': '얼굴너비', 'ipd': '눈동자사이너비'}
AGES = list(range(3, 15))
BANDS = {1: (3, 6), 2: (7, 9), 3: (10, 14)}
BAND_KO = {1: '6세 이하', 2: '7~9세', 3: '10세 이상'}
REF_FILE = 'age_reference_v2.csv'
# 카메라 측정오차 기본값 (cm). 탭 해상도·거리에 따라 다름 → 데이터로 '추가분산'을 배움
MEAS_SD = {'height': 1.5, 'face_w': 0.5, 'ipd': 0.25}


def band_of_age(a: float) -> int:
    return 1 if a < 7 else (2 if a < 10 else 3)


def _norm_logpdf(x, mu, var):
    return -0.5 * (math.log(2 * math.pi * var) + (x - mu) ** 2 / var)


def load_reference(path: str, ages=None) -> dict:
    """{(나이, 성별, 항목): (평균, 표준편차, n)}"""
    ref = {}
    with open(path, encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            ref[(int(row['나이']), row['성별'], row['항목'])] = (float(row['평균(cm)']), float(row['표준편차(cm)']),
                                                              int(row['측정수']))
    missing = [(a, s, ft) for a in (ages or AGES) for s in ('남', '여') for ft in FEATURES if (a, s, ft) not in ref]
    if missing:
        raise ValueError(f'기준 자료에 빠진 칸이 있어요: {missing[:5]}')
    return ref


class AgeModel:
    def __init__(self, ref: dict, params: dict | None = None, meas_sd: dict | None = None):
        self.ref = ref
        self.meas_sd = dict(MEAS_SD, **(meas_sd or {}))
        p = params or {}
        self.offset = {f: float(p.get('offset', {}).get(f, 0.0)) for f in FEATURES}
        self.extra_var = {f: float(p.get('extra_var', {}).get(f, 0.0)) for f in FEATURES}
        self.band_prior = {int(k): float(v) for k, v in p.get('band_prior', {1: 1 / 3, 2: 1 / 3, 3: 1 / 3}).items()}
        # 연령대별 우리 데이터 분포: {band: {feature: [n, mean, var]}}
        self.band_data = {int(b): {f: tuple(v) for f, v in d.items()} for b, d in p.get('band_data', {}).items()}
        self.n0 = float(p.get('n0', 20))
        self.n_train = int(p.get('n_train', 0))
        self.trained_at = p.get('trained_at')
        self.use = tuple(p.get('use', FEATURES))

    # ------------------------------------------------------------------ 예측
    def _ref_loglik(self, age, x):
        lls = []
        for sex in ('남', '여'):
            ll = 0.0
            for f in self.use:
                v = x.get(f)
                if v is None:
                    continue
                mu, sd, _ = self.ref[(age, sex, f)]
                var = sd ** 2 + self.meas_sd[f] ** 2 + self.extra_var[f]
                ll += _norm_logpdf(v, mu + self.offset[f], var)
            lls.append(ll)
        m = max(lls)
        return m + math.log(sum(math.exp(l - m) for l in lls) / len(lls))

    def _data_loglik(self, band, x):
        d = self.band_data.get(band)
        if not d:
            return None, 0
        ll, n = 0.0, None
        for f in self.use:
            v = x.get(f)
            if v is None or f not in d:
                continue
            nf, mu, var = d[f]
            n = nf if n is None else min(n, nf)
            ll += _norm_logpdf(v, mu, max(var, 1e-4) + self.meas_sd[f] ** 2 * 0.25)
        return ll, (n or 0)

    def predict(self, x: dict) -> dict:
        """x = {'height': cm, 'face_w': cm or None, 'ipd': cm or None}"""
        x = {f: (None if x.get(f) is None or not math.isfinite(x.get(f)) else float(x[f])) for f in FEATURES}
        used = [f for f in self.use if x[f] is not None]
        if not used:
            return dict(ok=False)
        # 나이별 기준 우도 → 연령대 안에서는 나이 균등
        age_ll = {a: self._ref_loglik(a, x) for a in AGES}
        band_logp = {}
        for b, (lo, hi) in BANDS.items():
            ages = list(range(lo, hi + 1))
            m = max(age_ll[a] for a in ages)
            ref_ll = m + math.log(sum(math.exp(age_ll[a] - m) for a in ages) / len(ages))
            data_ll, n = self._data_loglik(b, x)
            if data_ll is not None and n > 0:          # 기준 자료(n0) : 우리 데이터(n) 비율로 섞기
                w = n / (n + self.n0)
                mm = max(ref_ll, data_ll)
                ll = mm + math.log((1 - w) * math.exp(ref_ll - mm) + w * math.exp(data_ll - mm))
            else:
                ll = ref_ll
            band_logp[b] = ll + math.log(max(self.band_prior.get(b, 1e-6), 1e-6))
        m = max(band_logp.values())
        z = sum(math.exp(v - m) for v in band_logp.values())
        pb = {b: math.exp(v - m) / z for b, v in band_logp.items()}
        # 나이(정수) 분포: 연령대 확률을 그 안 나이 우도로 나눔
        page = {}
        for b, (lo, hi) in BANDS.items():
            ages = list(range(lo, hi + 1))
            mm = max(age_ll[a] for a in ages)
            ws = [math.exp(age_ll[a] - mm) for a in ages]
            s = sum(ws)
            for a, wv in zip(ages, ws):
                page[a] = pb[b] * wv / s
        band = max(pb, key=pb.get)
        return dict(ok=True, band=band, p_band=pb, p_age=page,
                    age=sum(a * p for a, p in page.items()),
                    level=sum(b * p for b, p in pb.items()),        # 시작 수준 (소수 → 첫 대답들로 빨리 정해짐)
                    conf=pb[band], used=used)

    # ------------------------------------------------------------------ 학습
    def _band_ref_mean_var(self, band, f):
        lo, hi = BANDS[band]
        mus, vs = [], []
        for a in range(lo, hi + 1):
            for s in ('남', '여'):
                mu, sd, _ = self.ref[(a, s, f)]
                mus.append(mu)
                vs.append(sd ** 2)
        mus = np.array(mus)
        return float(mus.mean()), float(np.mean(vs) + mus.var())      # 섞인 분포의 평균·분산

    def fit(self, samples: list[dict], k_shrink=5.0, alpha=2.0):
        """samples: [{'height':..,'face_w':..,'ipd':..,'band':1|2|3}, ...] → 배운 값으로 자기 자신을 고침"""
        S = [s for s in samples if s.get('band') in BANDS]
        self.n_train = len(S)
        # 3) 연령대 사전확률 (디리클레 평활)
        cnt = {b: sum(1 for s in S if s['band'] == b) for b in BANDS}
        tot = sum(cnt.values()) + alpha * len(BANDS)
        self.band_prior = {b: (cnt[b] + alpha) / tot for b in BANDS}
        for f in FEATURES:
            res, rvar = [], []
            for s in S:
                v = s.get(f)
                if v is None:
                    continue
                mu, var = self._band_ref_mean_var(s['band'], f)
                res.append(v - mu)
                rvar.append(var)
            n = len(res)
            if n == 0:
                self.offset[f], self.extra_var[f] = 0.0, 0.0
                continue
            r = np.array(res)
            # 1) 보정: 잔차 평균을 표본 수에 따라 줄여서 (적을 땐 0 쪽으로)
            self.offset[f] = float(r.mean() * n / (n + k_shrink))
            # 2) 추가분산: 잔차 분산 − (기준 분산 + 측정오차²)  (음수면 0)
            if n >= 3:
                ex = float(r.var(ddof=1) - np.mean(rvar) - self.meas_sd[f] ** 2)
                self.extra_var[f] = max(0.0, ex) * n / (n + k_shrink)
            else:
                self.extra_var[f] = 0.0
        # 4) 연령대별 우리 데이터 분포
        self.band_data = {}
        for b in BANDS:
            d = {}
            for f in FEATURES:
                vals = [s[f] for s in S if s['band'] == b and s.get(f) is not None]
                if len(vals) >= 3:
                    d[f] = (len(vals), float(np.mean(vals)), float(np.var(vals, ddof=1)))
            if d:
                self.band_data[b] = d
        self.trained_at = time.strftime('%Y-%m-%d %H:%M')
        return self

    # ------------------------------------------------------------------ 저장
    def params(self) -> dict:
        return dict(offset=self.offset, extra_var=self.extra_var, band_prior=self.band_prior,
                    band_data={b: {f: list(v) for f, v in d.items()} for b, d in self.band_data.items()},
                    n0=self.n0, n_train=self.n_train, trained_at=self.trained_at, use=list(self.use))

    def save(self, path: str):
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        json.dump(self.params(), open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    @classmethod
    def load(cls, ref_path: str, params_path: str | None = None, use=FEATURES):
        ref = load_reference(ref_path)
        p = None
        if params_path and os.path.exists(params_path):
            try:
                p = json.load(open(params_path, encoding='utf-8'))
            except Exception:
                p = None
        m = cls(ref, p)
        m.use = tuple(use)
        return m

    def summary(self) -> str:
        if not self.n_train:
            return '기준 자료만 사용 (아직 배운 아이 없음)'
        off = ', '.join(f"{FEAT_KO[f]} {self.offset[f]:+.2f}cm" for f in FEATURES)
        return f'{self.n_train}명으로 학습 ({self.trained_at}) · 보정 {off}'


# ---------------------------------------------------------------------- 기준선 A0: 키 고정 구간
def band_from_height_cutoffs(h: float) -> int:
    """기존 방식(엑셀 키 기준표의 구간): 117cm 이하 1, 123~135 2, 141 이상 3, 사이는 가운데에서 반올림."""
    if h < 120:
        return 1
    if h < 138:
        return 2
    return 3


# ---------------------------------------------------------------------- 표본 저장 (동의한 경우만)

def append_sample(path: str, feats: dict, band: int, pred: dict | None, method: str, age: int | None = None,
                  pred_age: int | None = None):
    """숫자만 저장: 날짜, 키·얼굴너비·눈동자사이너비(cm), 실제 나이(아이가 누른 숫자)와 연령대,
    그때의 예측(나이·연령대·연령대별 확률). 사진·영상·이름 없음."""
    pb = (pred or {}).get('p_band') or {}
    rec = dict(date=time.strftime('%Y-%m-%d'), t=time.strftime('%H:%M'),
               height=_r(feats.get('height')), face_w=_r(feats.get('face_w')), ipd=_r(feats.get('ipd')),
               age=int(age) if age is not None else None, band=int(band), method=method,
               pred_age=int(pred_age) if pred_age is not None else None,
               pred_age_f=_r((pred or {}).get('age'), 2),
               pred_band=(pred or {}).get('band'), pred_conf=_r((pred or {}).get('conf'), 3),
               p1=_r(pb.get(1), 3), p2=_r(pb.get(2), 3), p3=_r(pb.get(3), 3))
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    return rec


CSV_COLS = ['date', 't', 'height', 'face_w', 'ipd', 'age', 'band', 'pred_age', 'pred_age_f', 'pred_band', 'pred_conf',
            'p1', 'p2', 'p3', 'method']


def samples_csv(path: str) -> str:
    """age_samples.jsonl → CSV 글자 (직원 화면 '나이 자료 CSV' · tools/age_study.py 용). 옛 기록은 빈칸."""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLS)
    for r in load_samples(path):
        w.writerow(['' if r.get(c) is None else r.get(c) for c in CSV_COLS])
    return buf.getvalue()


def load_samples(path: str) -> list[dict]:
    out = []
    if not os.path.exists(path):
        return out
    for ln in open(path, encoding='utf-8'):
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out


def _r(v, nd=2):
    return None if v is None else round(float(v), nd)
