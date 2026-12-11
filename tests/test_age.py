"""나이 추정: 기준 자료 · 예측 · 학습 · 저장 · 앱 흐름."""
import json, os, tempfile
import numpy as np
from driver import finish, make_app, play
from animal20q import age_model as AM
from animal20q.age_train import simulate, evaluate, REF
from animal20q.face import FaceMeter, px_to_cm_scale, summarize


def test_reference_from_report():
    ref = AM.load_reference(REF)
    # v2 키 = 2017 성장도표 LMS (만 a세 12개월 섞음), 얼굴 = 2023 인체치수조사
    assert abs(ref[(7, '남', 'height')][0] - 124.85) < 0.01 and abs(ref[(3, '여', 'height')][0] - 98.43) < 0.01
    assert ref[(7, '남', 'face_w')][0] == 11.6 and ref[(13, '남', 'face_w')][0] == 12.4
    assert ref[(10, '여', 'ipd')][0] == 5.8
    assert ref[(3, '남', 'face_w')][2] == 0 and ref[(14, '여', 'ipd')][2] == 0      # 3·4·14세 얼굴은 외삽
    old = AM.load_reference(REF.replace(AM.REF_FILE, 'age_reference_2023.csv'), ages=range(5, 14))
    assert old[(7, '남', 'height')][:2] == (128.4, 5.177)                       # 옛 표는 그대로 남김


def test_predict_monotone_and_missing_face():
    m = AM.AgeModel(AM.load_reference(REF))
    small = m.predict({'height': 112, 'face_w': 11.0, 'ipd': 5.3})
    mid = m.predict({'height': 134, 'face_w': 11.7, 'ipd': 5.7})
    big = m.predict({'height': 155, 'face_w': 12.3, 'ipd': 6.0})
    assert small['band'] == 1 and mid['band'] == 2 and big['band'] == 3
    assert small['age'] < mid['age'] < big['age']
    only_h = m.predict({'height': 134})
    assert only_h['ok'] and only_h['used'] == ['height']
    assert abs(sum(only_h['p_band'].values()) - 1) < 1e-9


def test_learning_recovers_camera_bias_and_saves():
    S = simulate(400, seed=3)
    m = AM.AgeModel(AM.load_reference(REF)).fit(S)
    assert abs(m.offset['face_w'] - 0.9) < 0.25 and abs(m.offset['height'] - 1.0) < 0.8
    d = tempfile.mkdtemp()
    m.save(os.path.join(d, 'm.json'))
    m2 = AM.AgeModel.load(REF, os.path.join(d, 'm.json'))
    x = {'height': 130, 'face_w': 12.4, 'ipd': 5.6}
    assert abs(m.predict(x)['age'] - m2.predict(x)['age']) < 1e-9
    r = evaluate(S, B=200, log=lambda *a: None)
    assert r and r['n_test'] > 0


def test_face_pixels_to_cm():
    calib = [(0.60, 100), (0.425, 150)]
    sc = px_to_cm_scale(calib, 720)           # 50cm = 0.175 * 720 px
    assert abs(sc - 50 / (0.175 * 720)) < 1e-9
    from animal20q.height import REF_CALIB
    top, bot = px_to_cm_scale(REF_CALIB, 1920, 155), px_to_cm_scale(REF_CALIB, 1920, 55)
    assert abs(top - 10 / 160) < 0.003 and abs(bot - 10 / 144) < 0.003     # 기준 사진: 위 160px, 아래 144px / 10cm
    sm = summarize([(60, 28), (61, 28), (59, 29)], sc)
    assert abs(sm['face_w'] - 60 * sc) < 1e-6


class FakeFace(FaceMeter):
    def __init__(self, pts_list):
        self.max_yaw, self.ok, self.status, self._pts = 0.18, True, 'fake', pts_list

    def landmarks(self, rgb):
        return self._pts


def _face(cx, fw, ipd, yaw=0.0):
    pts = [(cx, 100.0)] * 478
    pts[234], pts[454] = (cx - fw / 2, 100), (cx + fw / 2, 100)
    pts[1] = (cx + yaw * fw, 105)
    pts[468], pts[473] = (cx - ipd / 2, 90), (cx + ipd / 2, 90)
    return pts


def test_face_meter_picks_kid_in_zone_and_rejects_turned_head():
    img = np.zeros((480, 640, 3), np.uint8)
    fm = FakeFace([_face(320, 40, 18), _face(80, 70, 30)])      # 아이(가운데) + 옆 보호자(더 큼)
    assert fm.measure_px(img, (0.36, 0.64)) == (40, 18)
    fm = FakeFace([_face(320, 40, 18, yaw=0.3)])                 # 고개 돌림
    assert fm.measure_px(img, (0.36, 0.64)) is None


def test_app_flow_with_face_and_learning():
    store = tempfile.mkdtemp()
    app = make_app(['--virtual-kid', '128'], store=store)
    r = play(app, '곰', label_band=2)
    assert not r['stuck']
    assert app.S.age_pred['ok'] and set(app.S.age_pred['used']) == {'height', 'face_w', 'ipd'}
    lines = open(os.path.join(store, 'age_samples.jsonl'), encoding='utf-8').read().splitlines()
    rec = json.loads(lines[0])
    assert rec['band'] == 2 and 7 <= rec['age'] <= 9 and rec['height'] and rec['face_w'] and set(rec) <= {
        'date', 't', 'height', 'face_w', 'ipd', 'age', 'band', 'method', 'pred_age', 'pred_age_f', 'pred_band',
        'pred_conf', 'p1', 'p2', 'p3'}
    assert rec['pred_age'] == app.S.pred_age and abs(rec['p1'] + rec['p2'] + rec['p3'] - 1) < 0.01
    assert app.E.lvl(app.S) >= 1 and app.sess['start_band'] == 2
    app._retrain_thread.join()
    assert os.path.exists(os.path.join(store, 'age_model.json'))
    assert json.load(open(os.path.join(store, 'age_model.json')))['n_real'] == 1 and app.age_model.n_train == 1
    finish(app)
    r = play(app, '원숭이')              # 저장 안 함
    assert len(open(os.path.join(store, 'age_samples.jsonl'), encoding='utf-8').read().splitlines()) == 1


def test_out_of_range_face_ignored_and_bad_samples_dropped():
    """카메라 거리가 틀려 얼굴이 30~40cm로 재지면 그 값은 버림 (예전엔 키가 작아도 13세가 나옴).
    누른 나이에 안 맞는 키(표준편차 3배 밖)는 학습에서 뺌."""
    import copy
    from animal20q.age_lr import AgeLR, clean_samples
    D = os.path.dirname(REF)
    m = AgeLR.load(os.path.join(D, AM.REF_FILE), None, os.path.join(D, 'age_synth_v2.npz'), os.path.join(D, 'age_lr_default.json'))
    assert m.predict(dict(height=110, face_w=40, ipd=19))['age'] < 7
    keep, drop = clean_samples([dict(height=110, age=13), dict(height=150, age=12, face_w=35, ipd=6)], m.ref)
    assert len(keep) == 1 and keep[0]['face_w'] is None and sum(drop.values()) == 1
    ok, _ = m.check(m.synth_mae())
    assert ok
    bad = copy.copy(m)                                     # 쏠린 모델: 키와 상관없이 같은 나이
    bad.p = dict(m.p, W=[[0.0] * 12 for _ in range(5)], b=[0.0] * 11 + [9.0])
    ok, why = bad.check(m.synth_mae())
    assert not ok and '안 바뀌어요' in why
