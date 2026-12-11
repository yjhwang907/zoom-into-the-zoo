"""인생네컷: 사진에서 사람만 남기고 배경을 프레임 칸의 단색 배경으로 바꾸기 (메모리에서만).

1순위: MediaPipe 사람 분리 모델 (assets/models/selfie_segmenter.tflite, 약 250KB)
       - 없으면 처음 실행할 때 인터넷으로 한 번 받아 둔다 (설치 스크립트도 받음).
2순위: 모델이 없으면 키 재기용 빈 배경(HeightMeter.bg)과 비교해서 사람 부분을 찾는다 (가장자리가 조금 거침).
3순위: 둘 다 안 되면 사진을 그대로 쓴다 (예전 방식).
"""
from __future__ import annotations

import os
import threading

import numpy as np

MODEL_URL = ('https://storage.googleapis.com/mediapipe-models/image_segmenter/'
             'selfie_segmenter/float16/latest/selfie_segmenter.tflite')


class PersonSegmenter:
    def __init__(self, model_path: str, download: bool = True):
        self.path = model_path
        self.ok = False
        self.status = '사람 분리 꺼짐'
        self._seg = None
        self._lock = threading.Lock()
        if os.path.exists(model_path):
            self._load()
        elif download:
            self.status = '사람 분리 모델 받는 중…'
            threading.Thread(target=self._download, daemon=True).start()
        else:
            self.status = '사람 분리 모델 없음 (빈 배경 비교로 대신)'

    def _download(self):
        try:
            import urllib.request
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + '.part'
            with urllib.request.urlopen(MODEL_URL, timeout=15) as r, open(tmp, 'wb') as f:
                f.write(r.read())
            if os.path.getsize(tmp) > 10000:
                os.replace(tmp, self.path)
                self._load()
                return
        except Exception as e:
            self.status = f'사람 분리 모델을 못 받음 (빈 배경 비교로 대신): {type(e).__name__}'

    def _load(self):
        try:
            import mediapipe as mp
            from mediapipe.tasks.python import BaseOptions, vision
            opts = vision.ImageSegmenterOptions(base_options=BaseOptions(model_asset_path=self.path),
                                                running_mode=vision.RunningMode.IMAGE,
                                                output_confidence_masks=True, output_category_mask=False)
            self._seg = vision.ImageSegmenter.create_from_options(opts)
            self._mp = mp
            self.ok = True
            self.status = '사람 분리 준비됨 (MediaPipe)'
        except Exception as e:
            self.status = f'사람 분리 모델 오류 (빈 배경 비교로 대신): {type(e).__name__}'

    def mask(self, rgb: np.ndarray):
        """사람일 확률 0~1 (H, W) 또는 None"""
        if not self.ok:
            return None
        try:
            with self._lock:
                img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
                res = self._seg.segment(img)
            m = res.confidence_masks[-1].numpy_view()           # 마지막 = 사람
            m = np.asarray(m, np.float32).reshape(rgb.shape[:2])
            return soften(m)
        except Exception:
            return None


def soften(m: np.ndarray, lo=0.35, hi=0.7) -> np.ndarray:
    """확률 → 알파: 확실한 곳은 0/1, 경계만 부드럽게"""
    return np.clip((m - lo) / (hi - lo), 0.0, 1.0)


def _blur(a: np.ndarray, k: int = 2) -> np.ndarray:
    """numpy 만으로 간단한 상자 흐림 (가장자리 부드럽게)"""
    out = a.copy()
    for _ in range(k):
        p = np.pad(out, 1, mode='edge')
        out = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + p[1:-1, 1:-1]) / 5.0
    return out


def mask_from_background(meter, frame: np.ndarray):
    """모델이 없을 때: 키 재기용 빈 배경과 비교해서 사람 부분 (frame 전체 크기, 0~1) 또는 None"""
    if meter is None or meter.bg is None:
        return None
    from .height import _down
    sq = meter.prep(frame)
    cur = _down(sq, meter.size).astype(np.float32)
    gn = (meter.bg.reshape(-1, 3).sum(0) + 1) / (cur.reshape(-1, 3).sum(0) + 1)
    diff = np.abs(cur * gn - meter.bg).sum(2) > meter.c['height.diff_threshold']
    if diff.mean() < 0.01:
        return None
    # 줄마다 가장 왼쪽~오른쪽 사람 부분을 채워서 옷 속 구멍 메우기
    filled = diff.copy()
    for y in range(diff.shape[0]):
        xs = np.flatnonzero(diff[y])
        if len(xs) >= 2 and xs[-1] - xs[0] < diff.shape[1] * 0.6:
            filled[y, xs[0]:xs[-1] + 1] = True
    a = _blur(filled.astype(np.float32), 2)
    # 1:1 로 자른 자리로 늘려서 원래 프레임에 놓기
    fh, fw = frame.shape[:2]
    sh, sw = sq.shape[:2]
    ys = np.linspace(0, a.shape[0] - 1, sh)
    xs = np.linspace(0, a.shape[1] - 1, sw)
    big = _bilinear(a, ys, xs)
    out = np.zeros((fh, fw), np.float32)
    y0, x0 = (fh - sh) // 2, (fw - sw) // 2
    out[y0:y0 + sh, x0:x0 + sw] = big
    return soften(out, 0.3, 0.7)


def _bilinear(a, ys, xs):
    y0 = np.floor(ys).astype(int); x0 = np.floor(xs).astype(int)
    y1 = np.minimum(y0 + 1, a.shape[0] - 1); x1 = np.minimum(x0 + 1, a.shape[1] - 1)
    wy = (ys - y0)[:, None]; wx = (xs - x0)[None, :]
    return (a[y0][:, x0] * (1 - wy) * (1 - wx) + a[y0][:, x1] * (1 - wy) * wx
            + a[y1][:, x0] * wy * (1 - wx) + a[y1][:, x1] * wy * wx)


def replace_bg(rgb: np.ndarray, alpha: np.ndarray, color) -> np.ndarray:
    """사람(alpha) 은 그대로, 나머지는 단색"""
    a = alpha[..., None].astype(np.float32)
    bg = np.empty_like(rgb, dtype=np.float32)
    bg[:] = color
    return (rgb.astype(np.float32) * a + bg * (1 - a)).astype(np.uint8)
