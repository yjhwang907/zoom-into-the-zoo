"""카메라로 키 재기.

얼굴·몸 인식 모델은 쓰지 않는다. 아무도 없을 때 저장한 '빈 배경'과 지금 화면을 비교해서,
발자국 위 측정 영역에서 사람이 처음 시작되는 줄(= 머리 꼭대기)을 찾고, 보정표로 cm로 바꾼다.
머리 끝 부분만 쓴다: 머리 끝 아래 머리 윗부분(약 10cm)만 사람인지 확인하고, 몸·다리·발(신체 비율)은 보지 않는다.
머리 끝 = 배경과 다르면서 '검은 머리카락'(어둡고 배경보다 확실히 어두운 점)이 시작되는 줄.
  그림자·조명 변화·밝은 물체 때문에 생기는 엉뚱한 선을 막는다. 검은 머리가 안 보이면(모자·밝은 머리) 예전처럼 배경 차이로.
영상·키 숫자는 디스크에 저장하지 않는다.

보정표 (v2, 2025 팀 실측 사진 data/height_reference_170cm.json)
  - 태블릿을 부스 실제 높이에 두고, 태블릿에서 170cm 떨어진 곳에 줄자를 세워 카메라 비율 1:1로 찍은 사진에서
    50~170cm 눈금 13개가 화면 위에서 몇 % 높이에 있는지 잰 표. 사람도 늘 이 거리(발자국)에 선다.
  - 카메라가 약간 아래를 보고 있어서 10cm 간격이 위쪽 160px → 아래쪽 144px로 조금씩 좁아진다
    → 두 점 직선 대신 13점 구간별 직선(보간)으로 바꾼다.
  - 카메라 영상이 정사각형이 아니면 가운데를 정사각형으로 잘라서 쓴다 (사진과 같은 1:1).
"""
from __future__ import annotations

import json
import math
import os
import random

import numpy as np

# ---------------------------------------------------------------------- 카메라들

def _down(frame: np.ndarray, size) -> np.ndarray:
    """RGB 프레임을 작업 해상도로 줄인다."""
    w, h = size
    fh, fw = frame.shape[:2]
    if (fw, fh) == (w, h):
        return frame
    if fw == 2 * w and fh == 2 * h:
        return frame[::2, ::2]
    try:
        import cv2
        return cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
    except Exception:
        ys = np.linspace(0, fh - 1, h).astype(int)
        xs = np.linspace(0, fw - 1, w).astype(int)
        return frame[ys][:, xs]


class Camera:
    """공통 인터페이스: read() → RGB uint8 (H, W, 3) 전체 해상도, lock()/unlock() 노출 고정."""
    name = 'none'

    def read(self):
        return None

    def lock(self):
        pass

    def unlock(self):
        pass

    def close(self):
        pass


class PiCamera(Camera):
    name = 'picam'

    def __init__(self, size=(640, 480), hflip=False, vflip=False):
        from picamera2 import Picamera2
        try:
            from libcamera import Transform
            tr = Transform(hflip=int(hflip), vflip=int(vflip))
        except Exception:
            tr = None
        self.cam = Picamera2()
        kw = dict(main={'size': size, 'format': 'RGB888'})
        if tr is not None:
            kw['transform'] = tr
        self.cam.configure(self.cam.create_video_configuration(**kw))
        self.cam.start()

    def read(self):
        arr = self.cam.capture_array()
        return np.ascontiguousarray(arr[..., ::-1])      # Picamera2의 RGB888은 B,G,R 순서

    def lock(self):
        try:
            md = self.cam.capture_metadata()
            ctl = {'AeEnable': False, 'AwbEnable': False}
            for k in ('ExposureTime', 'AnalogueGain', 'ColourGains'):
                if k in md:
                    ctl[k] = md[k]
            self.cam.set_controls(ctl)
        except Exception:
            pass

    def unlock(self):
        try:
            self.cam.set_controls({'AeEnable': True, 'AwbEnable': True})
        except Exception:
            pass

    def close(self):
        try:
            self.cam.stop()
            self.cam.close()
        except Exception:
            pass


class UsbCamera(Camera):
    name = 'usb'

    def __init__(self, index=0, size=(640, 480), hflip=False, vflip=False):
        import cv2
        import sys
        self.cv2 = cv2
        self.win = sys.platform.startswith('win')
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if self.win else cv2.VideoCapture(index)
        if not self.cap.isOpened() and self.win:
            self.cap = cv2.VideoCapture(index)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
        self.flip = (-1 if hflip and vflip else 1 if hflip else 0 if vflip else None)
        if not self.cap.isOpened():
            raise RuntimeError('USB 카메라를 열 수 없어요')

    def read(self):
        ok, f = self.cap.read()
        if not ok:
            return None
        if self.flip is not None:
            f = self.cv2.flip(f, self.flip)
        return f[..., ::-1].copy()

    def lock(self):
        try:   # V4L2: 1 = 수동, DirectShow: 0.25 = 수동. 드라이버마다 다를 수 있음
            self.cap.set(self.cv2.CAP_PROP_AUTO_EXPOSURE, 0.25 if self.win else 1)
            self.cap.set(self.cv2.CAP_PROP_AUTO_WB, 0)
        except Exception:
            pass

    def unlock(self):
        try:
            self.cap.set(self.cv2.CAP_PROP_AUTO_EXPOSURE, 0.75 if self.win else 3)
            self.cap.set(self.cv2.CAP_PROP_AUTO_WB, 1)
        except Exception:
            pass

    def close(self):
        self.cap.release()


class IpCamera(Camera):
    """갤럭시탭·안드로이드 폰 카메라를 MJPEG 스트림으로 받는다.

    탭에서 'IP Webcam' 앱(또는 DroidCam 등 MJPEG 앱)을 켜 두고 USB로 연결한 뒤
    `adb forward tcp:8080 tcp:8080` 을 하면 http://127.0.0.1:8080/video 로 영상이 들어온다.
    (Wi-Fi로 쓸 때는 앱 화면에 나오는 주소를 --camera-url 로 넘긴다.)
    별도 스레드가 스트림을 계속 읽어서 '가장 최근 한 장'만 들고 있으므로 지연이 쌓이지 않는다.
    """
    name = 'tab'

    def __init__(self, url='http://127.0.0.1:8080/video', hflip=False, vflip=False, first_wait=4.0):
        import threading
        import time
        self.url = url
        self.base = url.rsplit('/', 1)[0] if url.count('/') > 2 else url
        self.hflip, self.vflip = hflip, vflip
        self._frame = None
        self._t = 0.0
        self._stop = False
        self._lock = threading.Lock()
        self.status = '연결 중'
        print(f'[카메라] 갤럭시탭 영상 받기: {url}', flush=True)
        threading.Thread(target=self._loop, daemon=True).start()
        t_end = time.time() + first_wait
        while self._frame is None and time.time() < t_end:
            time.sleep(0.05)
        if self._frame is None:          # 탭이 늦게 켜져도 괜찮게: 뒤에서 계속 다시 연결함
            self._set_status('영상 기다리는 중 (IP Webcam 서버·USB 확인)')

    # -- JPEG 한 장 → RGB numpy
    @staticmethod
    def _decode(buf: bytes):
        try:
            import cv2
            a = cv2.imdecode(np.frombuffer(buf, np.uint8), cv2.IMREAD_COLOR)
            if a is not None:
                return a[..., ::-1]
        except Exception:
            pass
        try:
            import io
            import pygame
            surf = pygame.image.load(io.BytesIO(buf), 'f.jpg')
            return pygame.surfarray.array3d(surf).swapaxes(0, 1)
        except Exception:
            pass
        try:
            import io
            from PIL import Image
            return np.asarray(Image.open(io.BytesIO(buf)).convert('RGB'))
        except Exception:
            return None

    def _set_status(self, st):
        if st != self.status:
            self.status = st
            print(f'[카메라] {st}', flush=True)          # journalctl 에서 보이게

    def _put(self, img):
        import time
        with self._lock:
            self._frame = img
            self._t = time.time()

    def _stream(self):
        """MJPEG 스트림 (/video). 3초 동안 한 장도 못 받으면 포기하고 사진 방식으로."""
        import time
        import urllib.request
        with urllib.request.urlopen(self.url, timeout=5) as r:
            self._set_status('연결됨 (영상 스트림)')
            buf, last = b'', time.time()
            while not self._stop:
                chunk = r.read1(65536) if hasattr(r, 'read1') else r.read(16384)
                if not chunk:
                    return
                buf += chunk
                a = buf.find(b'\xff\xd8')
                b = buf.find(b'\xff\xd9', a + 2) if a >= 0 else -1
                while a >= 0 and b >= 0:
                    img = self._decode(buf[a:b + 2])
                    buf = buf[b + 2:]
                    if img is not None:
                        self._put(img)
                        last = time.time()
                    a = buf.find(b'\xff\xd8')
                    b = buf.find(b'\xff\xd9', a + 2) if a >= 0 else -1
                if len(buf) > 4_000_000:        # 깨진 스트림 보호
                    buf = b''
                if time.time() - last > 3.0:
                    self._set_status('스트림에서 사진이 안 나옴 → 한 장씩 받기로')
                    return

    def _shots(self, seconds=20.0):
        """사진 한 장씩 받기 (/shot.jpg) — 스트림이 안 될 때 대신."""
        import time
        import urllib.request
        end = time.time() + seconds
        ok = 0
        while not self._stop and time.time() < end:
            with urllib.request.urlopen(self.base + '/shot.jpg', timeout=3) as r:
                img = self._decode(r.read())
            if img is not None:
                self._put(img)
                ok += 1
                if ok == 1:
                    self._set_status('연결됨 (사진 한 장씩)')
            time.sleep(0.08)

    def _adb_forward(self):
        """'Connection refused' = 파이 쪽 8080 포트가 탭과 안 이어짐 → adb forward 를 직접 다시 건다."""
        import shutil
        import subprocess
        import time
        if not any(h in self.url for h in ('127.0.0.1', 'localhost')):
            return
        if time.time() - getattr(self, '_fw_t', 0) < 3.0:
            return
        self._fw_t = time.time()
        adb = shutil.which('adb')
        if not adb:
            self._set_status('adb 없음 → USB로 탭 카메라를 받을 수 없어요 (setup.sh 다시 실행)')
            return
        try:
            port = self.url.split('://', 1)[1].split('/', 1)[0].split(':')[1]
        except Exception:
            port = '8080'
        try:
            out = subprocess.run([adb, 'devices'], capture_output=True, text=True, timeout=8).stdout
            devs = [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip().endswith('device')]
            if not devs:
                self._set_status('탭이 USB로 안 보여요 (adb devices 비어 있음 · "USB 디버깅 허용" 확인)'
                                 if 'unauthorized' not in out else '탭에서 "USB 디버깅 허용"을 눌러 주세요')
                return
            r = subprocess.run([adb, '-s', devs[0], 'forward', f'tcp:{port}', f'tcp:{port}'],
                               capture_output=True, text=True, timeout=8)
            print(f'[카메라] adb forward tcp:{port} 다시 연결 ({devs[0]}) {r.stderr.strip()}', flush=True)
        except Exception as e:
            print(f'[카메라] adb forward 실패: {e}', flush=True)

    def _loop(self):
        import time
        while not self._stop:
            try:
                self._stream()
            except Exception as e:
                if 'refused' in str(e).lower():
                    self._adb_forward()
                self._set_status(f'영상 스트림 안 됨 ({type(e).__name__}) → 사진 한 장씩 시도')
            try:
                self._shots()
            except Exception as e:
                if 'refused' in str(e).lower():
                    self._adb_forward()
                    self._set_status('파이 8080 포트가 탭과 안 이어져 있음 → adb forward 다시 거는 중')
                else:
                    self._set_status(f'끊김 → 다시 연결 ({type(e).__name__}: {e}) · 탭의 IP Webcam 서버가 켜져 있는지 확인')
            time.sleep(1.0)

    def read(self):
        import time
        with self._lock:
            f, t = self._frame, self._t
        if f is None or time.time() - t > 3.0:          # 3초 넘게 새 영상이 없으면 '없음'
            return None
        if self.hflip:
            f = f[:, ::-1]
        if self.vflip:
            f = f[::-1]
        return np.ascontiguousarray(f)

    def _setting(self, key, value):
        """IP Webcam 앱 설정 바꾸기 (다른 앱이면 조용히 실패)."""
        import urllib.request
        try:
            urllib.request.urlopen(f'{self.base}/settings/{key}?set={value}', timeout=1.5).read()
        except Exception:
            pass

    def lock(self):
        self._setting('exposure_lock', 'on')
        self._setting('whitebalance_lock', 'on')

    def unlock(self):
        self._setting('exposure_lock', 'off')
        self._setting('whitebalance_lock', 'off')

    def close(self):
        self._stop = True


# ---------------------------------------------------------------------- 가상 카메라 (테스트·시연용)

# 기준 사진(1920×1920)에서 잰 눈금 줄 위치: (화면 위에서의 비율, cm)
REF_PX = [(28, 170), (188, 160), (343, 150), (496, 140), (647, 130), (797, 120), (945, 110), (1093, 100),
          (1239, 90), (1384, 80), (1530, 70), (1674, 60), (1818, 50)]
REF_CALIB = [(round(y / 1920, 5), float(cm)) for y, cm in REF_PX]
CALIB_VERSION = 2


def _interp(x, xs, ys):
    """구간별 직선 보간 (xs 오름차순). 표 밖은 끝 구간을 그대로 늘린다."""
    if x <= xs[0]:
        i = 0
    elif x >= xs[-1]:
        i = len(xs) - 2
    else:
        i = int(np.searchsorted(xs, x)) - 1
    x0, x1, y0, y1 = xs[i], xs[i + 1], ys[i], ys[i + 1]
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def calib_cm_at(calib, y):
    pts = sorted(calib)                                  # y 오름차순 (cm는 내림차순)
    return _interp(y, [p[0] for p in pts], [p[1] for p in pts])


def calib_y_at(calib, cm):
    pts = sorted(calib, key=lambda p: p[1])              # cm 오름차순
    return _interp(cm, [p[1] for p in pts], [p[0] for p in pts])


def calib_slope(calib, cm):
    """그 높이 근처에서 화면 1(전체 높이)당 cm (얼굴 크기 → cm 환산용)"""
    return abs(1.0 / ((calib_y_at(calib, cm + 2.5) - calib_y_at(calib, cm - 2.5)) / 5.0))


def square(frame: np.ndarray) -> np.ndarray:
    """가운데를 정사각형으로 자르기 (기준 사진과 같은 1:1)."""
    h, w = frame.shape[:2]
    if w > h:
        x = (w - h) // 2
        return frame[:, x:x + h]
    if h > w:
        y = (h - w) // 2
        return frame[y:y + w]
    return frame


def _vy(cm):            # 가상 카메라도 기준 사진과 같은 원근 (발은 화면 아래 밖)
    return calib_y_at(REF_CALIB, cm)


SHIRTS = [(58, 111, 183), (198, 70, 58), (47, 138, 87), (211, 154, 31), (142, 91, 181), (232, 226, 216), (242, 155, 177)]
HAIRS = [(43, 33, 28), (74, 52, 38), (26, 26, 26)]


class VirtualCamera(Camera):
    """벽·키재기 기둥·발자국·아이 실루엣을 그리는 가상 장면. kid_h=0이면 빈 배경."""
    name = 'virtual'

    def __init__(self, kid_h=124.0, size=(480, 480), rng=None):
        self.kid_h = kid_h
        self.present = True
        self.W, self.H = size
        self.rng = rng or random.Random()
        self._bg = self._scene()
        self.look = None
        self.new_kid()

    def new_kid(self):
        self.look = dict(shirt=self.rng.choice(SHIRTS), hair=self.rng.choice(HAIRS))

    def _scene(self):
        W, H = self.W, self.H
        img = np.zeros((H, W, 3), np.float32)
        t = np.linspace(0, 1, H)[:, None]
        img[:] = (np.array([221, 214, 202]) * (1 - t) + np.array([205, 196, 182]) * t)[:, None, :]
        img[int(H * .16):int(H * .31), int(W * .056):int(W * .22)] = (185, 207, 168)
        yy, xx = np.mgrid[0:H, 0:W]
        img[((xx - W * .86) ** 2 + (yy - H * .24) ** 2) < (H * .07) ** 2] = (231, 185, 143)
        img[int(min(_vy(0), 1.0) * H):] = (143, 138, 128)
        px = W * 0.29
        img[int(_vy(185) * H):int(_vy(0) * H), int(px - W * .0125):int(px + W * .0125)] = (246, 241, 232)
        for cm in range(50, 171, 10):
            y = int(_vy(cm) * H)
            img[y - 1:y + 2, int(px - W * .025):int(px + W * .025)] = (196, 83, 45)
        fy = _vy(0) * H + H * 0.02
        for fx in (W * .47, W * .53):
            img[(((xx - fx) / (W * .025)) ** 2 + ((yy - fy) / (H * .0125)) ** 2) < 1] = (233, 196, 106)
        return img

    def _kid(self, img, h, sway=0.0, hair=0.0):
        W, H = self.W, self.H
        yy, xx = np.mgrid[0:H, 0:W]
        cx = W * 0.5 + sway * 0.0035 * H
        top = _vy(h + hair) * H
        foot = _vy(0) * H
        hp = foot - top
        hr = hp * 0.088
        shirt = self.look['shirt']
        # 다리
        img[int(foot - hp * .47):int(foot), int(cx - hp * .11):int(cx - hp * .02)] = (55, 71, 79)
        img[int(foot - hp * .47):int(foot), int(cx + hp * .02):int(cx + hp * .11)] = (55, 71, 79)
        # 몸통
        img[int(top + hr * 2 - hp * .01):int(top + hr * 2 + hp * .35), int(cx - hp * .14):int(cx + hp * .14)] = shirt
        # 팔
        for sgn in (-1, 1):
            x0, y0, x1, y1 = cx + sgn * hp * .13, top + hr * 2.4, cx + sgn * hp * .19, top + hr * 2 + hp * .32
            dx, dy = x1 - x0, y1 - y0
            tt = np.clip(((xx - x0) * dx + (yy - y0) * dy) / (dx * dx + dy * dy), 0, 1)
            d2 = (xx - (x0 + tt * dx)) ** 2 + (yy - (y0 + tt * dy)) ** 2
            img[d2 < (hp * .03) ** 2] = shirt
        # 머리와 머리카락
        cy = top + hr
        img[((xx - cx) ** 2 + (yy - cy) ** 2) < hr ** 2] = (241, 201, 165)
        hcy, R = top + hr * 1.05, hr * 1.04
        img[(((xx - cx) ** 2 + (yy - hcy) ** 2) < R ** 2) & (yy < hcy - 0.156 * R)] = self.look['hair']

    def frame(self, h=None, light=None, noise=8.0, sway=None, hair=None):
        r = self.rng
        img = self._bg.copy()
        h = self.kid_h if h is None else h
        if h and self.present:
            self._kid(img, h, (r.random() - .5) * 5 if sway is None else sway, (r.random() - .5) * 2.5 if hair is None else hair)
        img *= (0.88 + r.random() * 0.24) if light is None else light
        if noise:
            img += np.random.default_rng(r.randrange(1 << 30)).uniform(-noise / 2, noise / 2, (self.H, self.W, 1))
        return np.clip(img, 0, 255).astype(np.uint8)

    def background(self):
        return self.frame(h=0, light=1.0)

    def read(self):
        return self.frame()


def open_camera(kind: str, **kw) -> Camera:
    if kind == 'picam':
        return PiCamera(**{k: v for k, v in kw.items() if k in ('hflip', 'vflip')})
    if kind == 'usb':
        return UsbCamera(**{k: v for k, v in kw.items() if k in ('index', 'hflip', 'vflip')})
    if kind.startswith('usb') and kind[3:].isdigit():          # usb1, usb2 … = 두 번째·세 번째 카메라
        return UsbCamera(index=int(kind[3:]), **{k: v for k, v in kw.items() if k in ('hflip', 'vflip')})
    if kind == 'virtual':
        return VirtualCamera(kw.get('kid_h', 124.0))
    if kind == 'tab':                                       # 갤럭시탭 (IP Webcam 앱 MJPEG)
        return IpCamera(kw.get('url') or 'http://127.0.0.1:8080/video', kw.get('hflip', False), kw.get('vflip', False))
    return Camera()


# ---------------------------------------------------------------------- 키 계산

class HeightMeter:
    def __init__(self, cfg: dict, med: list, calib_path: str | None = None):
        self.c = cfg
        self.size = cfg['height.work_size']
        self.med = med
        self.calib = list(cfg['height.calib'])          # [(화면 높이 비율, cm), …] 기준 사진 13점
        self.base_calib = list(self.calib)
        self.crop = cfg.get('height.crop', 'square')
        self.zone = cfg['height.zone']
        self.calib_path = calib_path
        self.bg = None
        self.last_frame = None                          # 작업 해상도 최근 프레임 (직원 화면용, 메모리만)
        self.last = None                                # 최근 detect 결과
        if calib_path and os.path.exists(calib_path):
            try:
                j = json.load(open(calib_path, encoding='utf-8'))
                self.zone = tuple(j.get('zone', self.zone))
                if j.get('version') == CALIB_VERSION and len(j['calib']) >= 2:   # 옛 두 점 보정값은 버림
                    self.calib = [tuple(x) for x in j['calib']]
            except Exception:
                pass

    # -- 보정
    def save_calib(self):
        if self.calib_path:
            os.makedirs(os.path.dirname(self.calib_path) or '.', exist_ok=True)
            json.dump({'version': CALIB_VERSION, 'calib': self.calib, 'zone': list(self.zone),
                       'ref': '태블릿에서 170cm, 카메라 1:1 기준 사진'}, open(self.calib_path, 'w', encoding='utf-8'))

    def shift(self, dy):
        """보정표 전체를 위(-)/아래(+)로 옮기기 (태블릿 높이가 조금 바뀌었을 때)."""
        self.calib = [(y + dy, cm) for y, cm in self.calib]

    def stretch(self, k):
        """보정표 간격 늘이기(k>1)/줄이기 — 가운데(110cm 근처) 기준 (거리가 조금 바뀌었을 때)."""
        yc = self.y_at(110)
        self.calib = [(yc + (y - yc) * k, cm) for y, cm in self.calib]

    def reset_calib(self):
        self.calib = list(self.base_calib)

    def cm_at(self, y):
        return calib_cm_at(self.calib, y)

    def y_at(self, cm):
        return calib_y_at(self.calib, cm)

    def prep(self, frame):
        """카메라 프레임 → (1:1로 자른) 프레임"""
        return square(frame) if self.crop == 'square' else frame

    # -- 배경
    def set_background(self, frames):
        acc = None
        for f in frames:
            s = _down(self.prep(f), self.size).astype(np.float32)
            acc = s if acc is None else acc + s
        self.bg = acc / len(frames)

    def update_background(self, frame, rate=0.05):
        """측정 영역이 비어 있을 때 조금씩 배경을 갱신 (조명이 천천히 바뀌는 것 대응)."""
        s = _down(self.prep(frame), self.size).astype(np.float32)
        self.bg = s if self.bg is None else self.bg * (1 - rate) + s * rate

    # -- 한 프레임
    def detect(self, frame) -> dict:
        c = self.c
        cur = _down(self.prep(frame), self.size).astype(np.float32)
        self.last_frame = cur
        if self.bg is None:
            self.last = dict(ok=False, why='nobg', mask=None)
            return self.last
        W, H = self.size
        z0, z1 = int(round(self.zone[0] * W)), int(round(self.zone[1] * W))
        cols = np.arange(0, W, 2)
        cols = cols[(cols <= z0 - 20) | (cols >= z1 + 20)]
        sc = cur[::2][:, cols].reshape(-1, 3).sum(0) + 1
        sb = self.bg[::2][:, cols].reshape(-1, 3).sum(0) + 1
        gn = sb / sc                                            # 조명 변화 보정
        diff = np.abs(cur[:, z0:z1] * gn - self.bg[:, z0:z1]).sum(2) > c['height.diff_threshold']
        need = max(3, round((z1 - z0) * c['height.row_need']))
        occ = diff.sum(1) >= need
        last_y = H - 1                                  # 머리 끝만 찾으므로 바닥·발은 필요 없음
        run, run_need = c['height.run']
        top = -1
        for y in range(0, last_y - run):
            if occ[y] and occ[y:y + run].sum() >= run_need:
                top = y
                break
        # 검은 머리카락 찾기: 배경과 다르고 + 어둡고 + 배경보다 확실히 어두운 점
        #   (그림자·조명 변화·밝은 물체는 배경과 달라도 '검은 머리'가 아니라서 걸러짐)
        lw = np.array([0.299, 0.587, 0.114], np.float32)
        lum = (cur[:, z0:z1] * gn) @ lw
        blum = self.bg[:, z0:z1] @ lw
        dark = diff & (lum < c.get('height.hair_luma', 120.0)) & (lum < blum - c.get('height.hair_contrast', 30.0))
        dneed = max(2, round((z1 - z0) * c.get('height.hair_row_need', 0.03)))
        docc = dark.sum(1) >= dneed
        hair_top = -1
        hrun, hneed = 4, 3                                      # 머리카락은 4줄 중 3줄 (머리 윗부분이 얇아도)
        for y in range(0, last_y - hrun):
            if docc[y] and docc[y:y + hrun].sum() >= hneed:
                hair_top = y
                break
        if hair_top >= 0:
            # 머리 모양인지: 검은 부분 끝에서 2.5cm 아래 줄의 폭이 머리 폭(약 22cm) 이하여야 함
            #   (검은 옷의 어깨는 처음부터 넓음 → 머리가 아님 → 배경 차이로)
            cm_top = self.cm_at(hair_top / H)
            cmpp = calib_slope(self.calib, cm_top) / H                 # 1픽셀 = 몇 cm
            yk = min(H - 1, hair_top + max(1, round(2.5 / cmpp)))
            xs = np.flatnonzero(dark[yk])
            width_cm = (xs[-1] - xs[0] + 1) * cmpp if len(xs) else 0.0
            if width_cm > c.get('height.hair_max_cm', 22.0):
                hair_top = -1
        by = 'bg'
        if hair_top >= 0 and (top < 0 or hair_top <= top):
            top, by = hair_top, 'hair'                          # 검은 머리가 배경 차이 끝보다 위/같음 → 머리 끝
        elif hair_top >= 0:
            gap = occ[top:hair_top]
            # 배경 차이로 찾은 끝과 검은 머리 끝 사이가 사람으로 꽉 차 있으면 (모자·밝은 머리) 예전 끝을 믿음,
            # 듬성듬성하면 (그림자·잡음) 검은 머리 끝을 씀
            if len(gap) == 0 or gap.mean() < c.get('height.hair_gap_fill', 0.7):
                top, by = hair_top, 'hair'
        if top > 0:     # 머리카락 끝(폭이 좁은 줄)까지 최대 4줄 위로 다듬기
            row_cnt = (dark if by == 'hair' else diff).sum(1)
            for _ in range(4):
                if top > 0 and row_cnt[top - 1] >= 2:
                    top -= 1
                else:
                    break
        mask = np.zeros((H, W), bool)
        mask[:, z0:z1] = diff
        head_end = min(H, round(self.y_at(self.cm_at(max(top, 0) / H) - c.get('height.head_cm', 10.0)) * H)) if top >= 0 else 0
        if top < 0:
            r = dict(ok=False, why='none', mask=mask)
        elif occ[top:head_end].sum() / max(1, head_end - top) < c.get('height.head_ratio', 0.6):
            r = dict(ok=False, why='none', mask=mask)       # 머리 끝 아래 머리 길이만큼이 사람이어야 함 (몸은 안 봄)
        elif top <= 1:
            r = dict(ok=False, why='tall', mask=mask)
        else:
            yf = (top - 0.5) / H          # 줄 경계 보정: 머리 끝은 평균적으로 첫 줄의 반 줄 위
            r = dict(ok=True, y=yf, cm=self.cm_at(yf), mask=mask, by=by)
        self.last = r
        return r

    def zone_empty(self) -> bool:
        return self.last is not None and not self.last.get('ok') and self.last.get('why') == 'none' \
            and self.last['mask'] is not None and self.last['mask'].mean() < 0.002

    # -- 여러 프레임 요약
    def summarize(self, vals: list[float], whys: dict, n: int) -> dict:
        if len(vals) < math.ceil(n / 2):
            if not vals and not whys:
                return dict(ok=False, why='none')
            why = 'tall' if whys.get('tall', 0) >= whys.get('none', 0) and whys.get('tall', 0) > 0 else (max(whys, key=whys.get) if whys else 'none')
            return dict(ok=False, why=why)
        v = sorted(vals)
        med = v[len(v) // 2]
        iqr = v[int(len(v) * .75)] - v[int(len(v) * .25)]
        if iqr > self.c['height.max_iqr']:
            return dict(ok=False, why='shake')
        return dict(ok=True, cm=med, n=len(v), iqr=iqr)

    # -- 키 → 나이 · 시작 수준
    def age_of(self, h: float) -> float:
        med = self.med
        if h <= med[0][1]:
            return max(2.0, med[0][0] - (med[0][1] - h) / 6.5)
        if h >= med[-1][1]:
            return med[-1][0] + (h - med[-1][1]) / 6
        for (a0, h0), (a1, h1) in zip(med, med[1:]):
            if h <= h1:
                return a0 + (h - h0) / (h1 - h0)
        return med[-1][0]

    @staticmethod
    def level_of(h: float) -> float:
        if h <= 117:
            return 1.0
        if h < 123:
            return 1 + (h - 117) / 6
        if h <= 135:
            return 2.0
        if h < 141:
            return 2 + (h - 135) / 6
        return 3.0

    def judge(self, cm: float) -> str:
        if cm >= self.c['height.adult_cm']:
            return 'adult'
        if cm < self.c['height.min_cm']:
            return 'small'
        return 'ok'


def measure_virtual(meter: HeightMeter, cam: VirtualCamera, h: float, n=12) -> float | None:
    """가상 카메라로 한 번 재기 (테스트용, 동기)."""
    cam.new_kid()
    vals, whys = [], {}
    for _ in range(n):
        r = meter.detect(cam.frame(h))
        if r['ok']:
            vals.append(r['cm'])
        else:
            whys[r['why']] = whys.get(r['why'], 0) + 1
    s = meter.summarize(vals, whys, n)
    return s['cm'] if s['ok'] else None
