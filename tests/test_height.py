import random
from driver import data
from animal20q.height import HeightMeter, VirtualCamera, measure_virtual


def meter_cam(seed=3):
    d = data()
    m = HeightMeter(d.cfg, d.med)
    cam = VirtualCamera(rng=random.Random(seed))
    m.set_background([cam.background() for _ in range(8)])
    return m, cam


def test_virtual_accuracy():
    m, cam = meter_cam()
    errs, lv = [], 0
    for h in range(95, 171, 5):
        for _ in range(6):
            v = measure_virtual(m, cam, h)
            assert v is not None
            errs.append(abs(v - h))
            lv += abs(m.level_of(v) - m.level_of(h)) <= 0.25
    assert sum(errs) / len(errs) <= 1.5
    assert lv / len(errs) >= 0.95


def test_failures():
    m, cam = meter_cam()
    cam.present = False
    r = m.detect(cam.read())
    assert not r['ok'] and r['why'] == 'none'
    cam.present = True
    assert m.judge(m.cm_at(m.y_at(165))) == 'adult'
    s = m.summarize([120, 121, 130, 140, 119, 125, 133, 150], {}, 8)
    assert not s['ok'] and s['why'] == 'shake'


def test_level_and_age():
    m, _ = meter_cam()
    assert m.level_of(110) == 1 and m.level_of(128) == 2 and m.level_of(150) == 3
    assert 1 < m.level_of(120) < 2
    assert 7.0 <= m.age_of(122) <= 7.2
    assert 9.9 <= m.age_of(139) <= 10.1


def test_reference_photo_calibration():
    from animal20q.height import REF_PX, square
    import numpy as np
    m, _ = meter_cam()
    for y, cm in REF_PX:                                  # 기준 사진 눈금 그대로
        assert abs(m.cm_at(y / 1920) - cm) < 0.05
        assert abs(m.y_at(cm) - y / 1920) < 1e-4
    assert abs(m.cm_at((188 + 343) / 2 / 1920) - 155) < 0.3   # 눈금 사이 보간
    assert m.y_at(0) > 1.0                                # 발은 화면 아래 밖
    assert square(np.zeros((480, 640, 3))).shape[:2] == (480, 480)
    assert square(np.zeros((1920, 1080, 3))).shape[:2] == (1080, 1080)


def test_old_two_point_calib_ignored(tmp_path):
    import json
    d = data()
    p = tmp_path / 'calib.json'
    json.dump({'calib': [[0.6, 100], [0.425, 150]], 'zone': [0.3, 0.7]}, open(p, 'w'))
    m = HeightMeter(d.cfg, d.med, str(p))
    assert len(m.calib) == 13 and m.zone == (0.3, 0.7)
    m.shift(0.01); m.save_calib()
    m2 = HeightMeter(d.cfg, d.med, str(p))
    assert abs(m2.y_at(100) - m.y_at(100)) < 1e-9


def test_head_only():
    """머리 끝 부분만 보고 잰다: 몸·다리가 배경과 같은 색이어도 OK, 머리보다 작은 물체는 무시."""
    import numpy as np
    m, cam = meter_cam()
    cam.look = dict(shirt=(232, 226, 216), hair=(26, 26, 26))       # 벽색 옷
    vals = [m.detect(cam.frame(140))for _ in range(8)]
    assert all(r['ok'] for r in vals) and all(abs(r['cm'] - 140) < 2 for r in vals)
    bg = cam.background().astype(np.float32)                         # 머리만 있고 아래는 빈 배경
    f = cam.frame(140, light=1.0, noise=0).astype(np.float32)
    H = f.shape[0]
    cut = int(m.y_at(140 - 12) * H)
    f[cut:] = bg[cut:]
    r = m.detect(f.astype(np.uint8))
    assert r['ok'] and abs(r['cm'] - 140) < 2
    small = cam.background().copy()                                  # 5cm짜리 작은 물체 → 사람 아님
    y0, x = int(m.y_at(120) * H), small.shape[1] // 2
    small[y0:y0 + int(0.04 * H), x - 20:x + 20] = (20, 20, 20)
    assert not m.detect(small)['ok']


def test_dark_hair_top_ignores_shadow_above_head():
    """머리 위에 그림자·밝은 얼룩이 있어도 검은 머리 끝을 잡는다 (예전: 얼룩 위치를 머리 끝으로 착각)."""
    import numpy as np
    m, cam = meter_cam()
    cam.look = dict(shirt=(58, 111, 183), hair=(26, 26, 26))
    H = cam.H
    f = cam.frame(130, light=1.0, noise=0).astype(np.float32)
    y_head = int(m.y_at(130) * H)
    y_blob = int(m.y_at(150) * H)
    x = f.shape[1] // 2
    f[y_blob:y_blob + int(0.05 * H), x - 40:x + 40] *= 0.72            # 머리 위 그림자 (어두워졌지만 검지 않음)
    r = m.detect(f.clip(0, 255).astype(np.uint8))
    assert r['ok'] and r['by'] == 'hair' and abs(r['cm'] - 130) < 2.5


def test_light_hair_falls_back_to_background():
    """검은 머리가 안 보이면 (밝은 모자·금발) 예전처럼 배경 차이로 잰다."""
    m, cam = meter_cam()
    cam.look = dict(shirt=(26, 26, 26), hair=(235, 120, 60))          # 주황 모자 + 검은 옷
    vals = [m.detect(cam.frame(130)) for _ in range(6)]
    assert all(r['ok'] for r in vals)
    assert all(abs(r['cm'] - 130) < 3 for r in vals)
