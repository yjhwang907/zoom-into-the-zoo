"""카메라 한 장에서 얼굴너비·눈동자사이너비(픽셀) 재기.

MediaPipe Face Landmarker(얼굴 점 478개)를 쓴다. 얼굴이 누구인지 알아보는 기능(얼굴 인식)은 없고,
점 4개 사이 거리만 계산한 뒤 영상은 버린다.
  - 얼굴너비: 양쪽 얼굴 윤곽 점 234 ↔ 454
  - 눈동자사이너비: 양쪽 홍채 중심 468 ↔ 473
  - 고개를 돌리면 너비가 줄어들므로, 코끝(1)이 양쪽 윤곽의 가운데에서 많이 벗어나면 그 장은 버린다.
픽셀 → cm 는 키 보정선(같은 거리의 기둥 100cm·150cm 표시)으로 바꾼다 (얼굴이 발자국 위, 기둥과 같은 거리에 있다고 가정).

모델 파일 assets/models/face_landmarker.task 가 없거나 mediapipe가 없으면 얼굴은 건너뛰고 키만 쓴다.
"""
from __future__ import annotations

import math
import os

import numpy as np

MODEL_URL = 'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task'
L_CHEEK, R_CHEEK, NOSE, L_IRIS, R_IRIS = 234, 454, 1, 468, 473


class FaceMeter:
    def __init__(self, model_path: str, max_yaw=0.18):
        self.max_yaw = max_yaw
        self.ok = False
        self.status = '얼굴 측정 꺼짐'
        self._lm = None
        self.last_pts = None             # 화면 표시용: 최근 얼굴의 양 볼·두 눈동자 위치 (화면 비율, 메모리만)
        if not os.path.exists(model_path):
            self.status = '얼굴 모델 파일 없음 (키만 사용) → scripts/mac_setup.sh 다시 실행'
            return
        try:
            import mediapipe as mp
            from mediapipe.tasks.python import BaseOptions, vision
            opts = vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=model_path),
                                                running_mode=vision.RunningMode.IMAGE, num_faces=3)
            self._lm = vision.FaceLandmarker.create_from_options(opts)
            self._mp = mp
            self.ok = True
            self.status = '얼굴 측정 준비됨 (MediaPipe)'
        except Exception as e:
            self.status = f'mediapipe 없음/오류 (키만 사용): {type(e).__name__}'

    def landmarks(self, rgb: np.ndarray):
        """[(x_px, y_px) 478개] 얼굴마다. 테스트에서는 이 함수를 바꿔 끼운다."""
        img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        res = self._lm.detect(img)
        H, W = rgb.shape[:2]
        return [[(p.x * W, p.y * H) for p in face] for face in (res.face_landmarks or [])]

    def measure_px(self, rgb: np.ndarray, zone=None):
        """가장 큰(가까운) 얼굴의 (얼굴너비 px, 눈동자사이 px) 또는 None.
        zone = (x0, x1) 화면 가로 비율: 발자국 위 측정 영역 안의 얼굴만 (옆에 선 보호자 제외)."""
        if not self.ok and self.__class__.landmarks is FaceMeter.landmarks:
            return None
        try:
            faces = self.landmarks(rgb)
        except Exception:
            return None
        H, W = rgb.shape[:2]
        best = None
        self.last_pts = None
        for pts in faces:
            if len(pts) <= R_IRIS:
                continue
            lx, ly = pts[L_CHEEK]
            rx, ry = pts[R_CHEEK]
            cx = (lx + rx) / 2
            if zone and not (zone[0] * W <= cx <= zone[1] * W):
                continue
            fw = math.hypot(rx - lx, ry - ly)
            if fw < 8:
                continue
            nx = pts[NOSE][0]
            yaw = abs((nx - lx) - (rx - nx)) / fw             # 0 = 정면
            if yaw > self.max_yaw:
                continue
            ipd = math.hypot(pts[R_IRIS][0] - pts[L_IRIS][0], pts[R_IRIS][1] - pts[L_IRIS][1])
            if best is None or fw > best[0]:
                best = (fw, ipd)
                self.last_pts = [(pts[i][0] / W, pts[i][1] / H) for i in (L_CHEEK, R_CHEEK, L_IRIS, R_IRIS)]
        return best


def px_to_cm_scale(calib, frame_h: int, at_cm: float | None = None) -> float:
    """보정표 [(화면 높이 비율, cm), …] → 발자국 거리에서 1픽셀이 몇 cm인지 (정사각 픽셀 가정).
    at_cm: 얼굴이 있는 높이(키 − 10cm 쯤). 기준 사진은 위·아래 눈금 간격이 조금 달라서 그 높이의 간격을 쓴다."""
    from .height import calib_slope
    if at_cm is None:
        pts = sorted(calib)
        (y1, c1), (y2, c2) = pts[0], pts[-1]
        return abs(c2 - c1) / (abs(y2 - y1) * frame_h)
    return calib_slope(calib, at_cm) / frame_h


def summarize(vals: list[tuple[float, float]], scale: float, min_n=3):
    """여러 장의 (얼굴너비 px, 눈동자 px) → 중앙값 cm. 장 수가 모자라면 None."""
    if len(vals) < min_n:
        return None
    a = np.array(vals)
    fw, ipd = np.median(a[:, 0]) * scale, np.median(a[:, 1]) * scale
    return dict(face_w=float(fw), ipd=float(ipd), n=len(vals), px_fw=float(np.median(a[:, 0])),
                px_ipd=float(np.median(a[:, 1])), cm_per_px=scale)


def virtual_face(age: float, rng, ref) -> tuple[float, float]:
    """가상 카메라용: 기준 자료에서 그 나이 아이의 얼굴너비·눈동자사이너비(cm)를 뽑는다."""
    a = int(min(14, max(3, round(age))))
    sex = rng.choice(['남', '여'])
    fw = rng.gauss(ref[(a, sex, 'face_w')][0], ref[(a, sex, 'face_w')][1])
    ipd = rng.gauss(ref[(a, sex, 'ipd')][0], ref[(a, sex, 'ipd')][1])
    return fw, ipd
