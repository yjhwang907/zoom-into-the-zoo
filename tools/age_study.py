"""나이 추정: 키·얼굴너비·눈동자사이너비가 각각 얼마나 도움이 되는지 가상 실험.

  python3 tools/age_study.py

가상 아이: 5~12세(부스에 오는 나이) 고르게, 성별 반반, 기준 자료(data/age_reference_2023.csv)에서 몸 치수를 뽑음.
카메라 측정: 탭 카메라 가로 화각 약 65°, 아이까지 거리 D, 가로 해상도 W px → 1px = 2·D·tan(32.5°)/W cm.
  얼굴 점 흔들림(점 하나당 σ px, 여러 장 중앙값이라 조금 줄어듦) + 발자국에서 앞뒤로 선 오차(거리 ±σ cm → 크기 비율 오차).
  키는 키 재기 오차 σ 1.5cm + 같은 거리 오차의 일부(카메라 높이가 아이 머리 높이와 비슷하면 작아짐).
결과: 연령대(5~6 / 7~9 / 10+) 맞힘 비율.
"""
import math
import os
import random
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from animal20q import age_model as AM          # noqa: E402

REF = AM.load_reference(os.path.join(BASE, 'data', AM.REF_FILE))


def kid(rng):
    age = rng.randint(5, 12)
    sex = rng.choice(['남', '여'])
    x = {f: rng.gauss(*REF[(age, sex, f)][:2]) for f in AM.FEATURES}
    return age, x


def measure(x, rng, W=1280, D=250, px_sd=1.5, dist_sd=10, h_sd=1.5, cam_h=110):
    cm_px = 2 * D * math.tan(math.radians(32.5)) / W
    d = rng.gauss(0, dist_sd)
    s = D / (D + d)                                   # 앞으로 서면(d<0) 크게 보임
    fw = x['face_w'] * s + rng.gauss(0, px_sd * math.sqrt(2) / 2) * cm_px       # 6장 중앙값 → 흔들림 약 ½
    ipd = x['ipd'] * s + rng.gauss(0, px_sd * math.sqrt(2) / 2) * cm_px
    h = cam_h + (x['height'] - cam_h) * s + rng.gauss(0, h_sd)                  # 보정선 평면 기준 원근 오차
    return dict(height=h, face_w=fw, ipd=ipd), cm_px


def run(name, use, n=6000, seed=1, **kw):
    rng = random.Random(seed)
    m = AM.AgeModel(REF)
    m.use = use
    ok = 0
    cm_px = None
    for _ in range(n):
        age, x = kid(rng)
        if kw.get('ideal'):
            mx = dict(x)
        else:
            mx, cm_px = measure(x, rng, **{k: v for k, v in kw.items() if k != 'ideal'})
        if cm_px is not None:                         # 모델에 카메라 오차 크기를 알려 줌
            m.meas_sd = dict(AM.MEAS_SD, face_w=max(0.2, cm_px * kw.get('px_sd', 1.5) * 0.75 + 0.05 * 11.5 * kw.get('dist_sd', 10) / 250),
                             ipd=max(0.1, cm_px * kw.get('px_sd', 1.5) * 0.75 + 0.05 * 5.7 * kw.get('dist_sd', 10) / 250))
        if use == 'cutoff':
            b = AM.band_from_height_cutoffs(mx['height'])
        else:
            b = m.predict(mx)['band']
        ok += b == AM.band_of_age(age)
    extra = f' (1px = {cm_px:.2f}cm)' if cm_px else ''
    print(f'{name:44s} {ok / n:6.1%}{extra}')
    return ok / n


def main():
    print('연령대 맞힘 비율 (가상 아이 6000명, 5~12세 고르게)\n')
    print('[1] 측정이 완벽할 때 (3D 스캐너 수준) — 자료 자체의 힘')
    run('  키만 (엑셀 키 구간)', 'cutoff', ideal=True)
    run('  키만 (가우시안 모델)', ('height',), ideal=True)
    run('  얼굴너비만', ('face_w',), ideal=True)
    run('  눈동자사이만', ('ipd',), ideal=True)
    run('  키 + 얼굴너비 + 눈동자사이', AM.FEATURES, ideal=True)
    print('\n[2] 부스 카메라 (탭 1280px, 2.5m, 점 흔들림 1.5px, 앞뒤 ±10cm)')
    run('  키만', ('height',))
    run('  키 + 얼굴', AM.FEATURES)
    print('\n[3] 카메라를 바꾸면')
    run('  1920px, 2.0m (얼굴이 더 크게)', AM.FEATURES, W=1920, D=200)
    run('  1920px, 2.0m, 발자국 정확히 (±3cm)', AM.FEATURES, W=1920, D=200, dist_sd=3)
    run('  키만, 카메라 높이 60cm (원근 오차 큼)', ('height',), cam_h=60)
    run('  키만, 카메라 높이 120cm (아이 머리 높이)', ('height',), cam_h=120)
    print('\n해석: 얼굴너비·눈동자사이는 5~12세 동안 1년에 0.1~0.15cm밖에 안 자라서(키는 약 5.5cm),'
          '\n완벽하게 재도 키에 몇 %p만 더해 줘요. 부스 카메라 해상도에서는 1px이 0.2cm 안팎이라 거의 묻혀요.'
          '\n→ 나이 추정은 "키 + 보호자 확인 + 게임 중 대답으로 수준 조정"이 핵심이고, 얼굴은 보조 자료로만.')


if __name__ == '__main__':
    main()
