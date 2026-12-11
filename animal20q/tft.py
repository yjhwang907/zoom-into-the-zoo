"""2.4인치 TFT 쉴드로 화면 보내기 (노트북 → USB 시리얼 → 우노 → TFT).

우노는 메모리가 2KB라 한글 글꼴을 담을 수 없다. 그래서 노트북이 320×240 화면을 그려서
'바뀐 줄만' 보내고, 우노는 받은 대로 점을 찍기만 한다.

패킷:  A5 | 종류 | 길이(1) | 내용(≤240) | XOR(종류·길이·내용)
  'P' 팔레트 16색 (RGB565 ×16, 리틀 엔디언)
  'F' 화면 전체를 팔레트 색 하나로 채우기 (1바이트)
  'S' 팔레트 줄: [y(1) x0(2) n(1) RLE n바이트] 반복.  RLE 1바이트 = (반복-1)<<4 | 색번호, 반복 1~16
  'W' 원본 색 줄 (사진): y(1) x0(2) w(1) + RGB565 w×2바이트
  'E' 효과: LED모드(1) 진동모드(1)  (255 = 그대로)
우노 응답: 패킷마다 06(받음) / 15(오류). 그 밖의 줄: HELLO, B0~B4, H4, Txxx,yyy (터치)
"""
from __future__ import annotations

import threading
import time

import numpy as np
import pygame

from .hw import Buttons
from .ui_tft import PALETTE, TH, TW

STX, ACK, NAK = 0xA5, 0x06, 0x15
MAXP = 240
PAL = np.array(PALETTE, np.int32)


def rgb565(rgb: np.ndarray) -> np.ndarray:
    r, g, b = rgb[..., 0].astype(np.uint16), rgb[..., 1].astype(np.uint16), rgb[..., 2].astype(np.uint16)
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


PAL565 = [int(v) for v in rgb565(PAL.astype(np.uint8)[None])[0]]


def surface_to_frame(surf: pygame.Surface, raw_rects=()):
    """화면 → (팔레트 번호 배열, RGB565 배열, 원본 색으로 보낼 영역)."""
    rgb = pygame.surfarray.array3d(surf).swapaxes(0, 1).astype(np.int32)        # H, W, 3
    d = ((rgb[:, :, None, :] - PAL[None, None]) ** 2).sum(-1)
    idx = d.argmin(-1).astype(np.uint8)
    raw = rgb565(rgb)
    mask = np.zeros(idx.shape, bool)
    for r in raw_rects:
        r = pygame.Rect(r).clip(pygame.Rect(0, 0, TW, TH))
        mask[r.top:r.bottom, r.left:r.right] = True
    return idx, raw, mask


def packet(kind: str, payload: bytes) -> bytes:
    t = ord(kind)
    x = t ^ len(payload)
    for b in payload:
        x ^= b
    return bytes([STX, t, len(payload)]) + payload + bytes([x])


def rle_runs(colors: np.ndarray):
    """[(색, 반복 1~16)…]"""
    out = []
    n = len(colors)
    i = 0
    while i < n:
        c = int(colors[i])
        j = i + 1
        while j < n and colors[j] == c and j - i < 16:
            j += 1
        out.append((c, j - i))
        i = j
    return out


def row_records(y: int, x0: int, colors: np.ndarray):
    """한 줄의 팔레트 구간 → 'S' 레코드 바이트들 (레코드 하나가 너무 길면 나눔)."""
    recs = []
    runs = rle_runs(colors)
    k = 0
    x = x0
    while k < len(runs):
        chunk = runs[k:k + (MAXP - 4)]
        body = bytes(((r - 1) << 4) | c for c, r in chunk)
        recs.append(bytes([y, x & 0xFF, x >> 8, len(body)]) + body)
        x += sum(r for _, r in chunk)
        k += len(chunk)
    return recs


def raw_packets(y: int, x0: int, vals: np.ndarray):
    out = []
    step = (MAXP - 4) // 2
    for i in range(0, len(vals), step):
        seg = vals[i:i + step].astype('<u2').tobytes()
        x = x0 + i
        out.append(packet('W', bytes([y, x & 0xFF, x >> 8, len(seg) // 2]) + seg))
    return out


def diff_packets(new, shown):
    """바뀐 부분만 보내는 패킷 목록. 각 항목: (패킷, y, x0, x1) — 받으면 shown의 그 구간을 갱신."""
    idx, raw, mask = new
    sidx, sraw, smask = shown
    changed = (idx != sidx) | (mask != smask) | (mask & (raw != sraw))
    rows = np.nonzero(changed.any(1))[0]
    pk = []
    pending, pend_rows = b'', []
    for y in rows:
        xs = np.nonzero(changed[y])[0]
        x0, x1 = int(xs[0]), int(xs[-1]) + 1
        # 원본/팔레트 구간 나누기
        seg_start = x0
        for x in range(x0 + 1, x1 + 1):
            if x == x1 or mask[y, x] != mask[y, seg_start]:
                if mask[y, seg_start]:
                    if pending:
                        pk.append((packet('S', pending), pend_rows))
                        pending, pend_rows = b'', []
                    for p in raw_packets(int(y), seg_start, raw[y, seg_start:x]):
                        pk.append((p, [(int(y), seg_start, x)]))
                else:
                    for rec in row_records(int(y), seg_start, idx[y, seg_start:x]):
                        if len(pending) + len(rec) > MAXP:
                            pk.append((packet('S', pending), pend_rows))
                            pending, pend_rows = b'', []
                        pending += rec
                    pend_rows.append((int(y), seg_start, x))
                seg_start = x
    if pending:
        pk.append((packet('S', pending), pend_rows))
    return pk


class TftLink(Buttons):
    """버튼·터치 입력 + TFT 화면 전송. Buttons와 같은 방식으로 쓴다."""

    def __init__(self, port=None, baud=1_000_000, enabled=True):
        self._ack = threading.Event()
        self._ack_ok = False
        self._frame = None
        self._ver = 0
        self._need_init = True
        self._shown = None
        self.sent_bytes = 0
        self.frames_done = 0
        self._cv = threading.Condition()
        self._fx = []
        super().__init__(port, baud, enabled)
        if enabled:
            threading.Thread(target=self._sender, daemon=True).start()

    # ---- 받기 (버튼, 터치, ACK)
    def _loop(self):
        line = bytearray()
        while not self._stop:
            if self.ser is None:
                if not self._connect():
                    time.sleep(3)
                    continue
                self._need_init = True
                with self._cv:
                    self._cv.notify_all()
            try:
                data = self.ser.read(64)
            except Exception:
                with self._lock:
                    try:
                        self.ser.close()
                    except Exception:
                        pass
                    self.ser = None
                self.status = '우노 끊김 → 다시 연결 중'
                continue
            for b in data:
                if b == ACK:
                    self._ack_ok = True
                    self._ack.set()
                elif b == NAK:
                    self._ack_ok = False
                    self._ack.set()
                elif b in (10, 13):
                    if line:
                        self._line(line.decode('ascii', 'ignore'))
                        line = bytearray()
                elif 32 <= b < 127 and len(line) < 40:
                    line.append(b)

    def _line(self, s: str):
        if len(s) == 2 and s[0] == 'B' and s[1] in '01234':
            self.q.put(('press', int(s[1])))
        elif s == 'H4':
            self.q.put(('staff', 4))
        elif s.startswith('T') and ',' in s:
            try:
                x, y = (int(v) for v in s[1:].split(','))
                self.q.put(('touch', (x, y)))
            except ValueError:
                pass
        elif s.startswith('HELLO'):            # 우노가 다시 켜짐 → 화면 처음부터
            self._need_init = True
            with self._cv:
                self._cv.notify_all()

    def set_leds(self, on):                   # 버튼 LED 없음 (화면의 버튼 색으로 대신)
        pass

    def effect(self, led=None, vib=None):
        """RGB LED·진동 효과. 번호는 tft_display.ino의 ledMode·vibMode와 같음."""
        with self._cv:
            self._fx.append(bytes([255 if led is None else led, 255 if vib is None else vib]))
            self._cv.notify_all()

    # ---- 보내기
    def post(self, frame):
        with self._cv:
            self._frame = frame
            self._ver += 1
            self._cv.notify_all()

    def _send(self, pk: bytes, timeout=0.3) -> bool:
        for _ in range(4):
            self._ack.clear()
            with self._lock:
                if self.ser is None:
                    return False
                try:
                    if time.time() - getattr(self, '_last_tx', 0) > 0.02:
                        self.ser.write(b'\x00')      # 우노가 터치 읽기를 멈추고 받을 준비를 하게 깨우기
                        time.sleep(0.004)
                    self.ser.write(pk)
                    self._last_tx = time.time()
                except Exception:
                    return False
            self.sent_bytes += len(pk)
            if self._ack.wait(timeout) and self._ack_ok:
                return True
        return False

    def _sender(self):
        while not self._stop:
            with self._cv:
                while not self._stop and (self.ser is None or (not self._fx and (
                        self._frame is None or (self._ver == getattr(self, '_done_ver', -1) and not self._need_init)))):
                    self._cv.wait(0.5)
                frame, ver = self._frame, self._ver
                fx, self._fx = self._fx, []
            for e in fx:                           # LED·진동은 화면보다 먼저
                self._send(packet('E', e))
            if frame is None:
                continue
            if self._need_init:
                pal = b''.join(v.to_bytes(2, 'little') for v in PAL565)
                if not (self._send(packet('P', pal)) and self._send(packet('F', bytes([0])))):
                    time.sleep(0.5)
                    continue
                self._shown = (np.zeros((TH, TW), np.uint8), np.zeros((TH, TW), np.uint16), np.zeros((TH, TW), bool))
                self._need_init = False
            ok = True
            for pk, segs in diff_packets(frame, self._shown):
                if not self._send(pk):
                    ok = False
                    break
                si, sr, sm = self._shown
                for y, a, b in segs:
                    si[y, a:b] = frame[0][y, a:b]
                    sr[y, a:b] = frame[1][y, a:b]
                    sm[y, a:b] = frame[2][y, a:b]
                if self._ver != ver:              # 새 화면이 왔으면 지금 상태에서 다시 비교
                    break
            if not ok:
                self._need_init = True
                time.sleep(0.3)
                continue
            if self._ver == ver:
                self._done_ver = ver
                self.frames_done += 1


class FakeUno:
    """테스트용: 우노 스케치와 같은 방식으로 패킷을 풀어 화면(RGB565)을 만든다."""

    def __init__(self):
        self.fb = np.zeros((TH, TW), np.uint16)
        self.pal = [0] * 16
        self.buf = bytearray()
        self.out = bytearray()
        self.packets = 0

    def feed(self, data: bytes):
        self.buf += data
        while True:
            while self.buf and self.buf[0] != STX:
                self.buf.pop(0)
            if len(self.buf) < 3 or len(self.buf) < 3 + self.buf[2] + 1:
                return
            t, n = self.buf[1], self.buf[2]
            pl = bytes(self.buf[3:3 + n])
            chk = self.buf[3 + n]
            del self.buf[:4 + n]
            x = t ^ n
            for b in pl:
                x ^= b
            if x != chk:
                self.out.append(NAK)
                continue
            self.apply(chr(t), pl)
            self.packets += 1
            self.out.append(ACK)

    def apply(self, t, pl):
        if t == 'P':
            self.pal = [pl[2 * i] | (pl[2 * i + 1] << 8) for i in range(16)]
        elif t == 'F':
            self.fb[:] = self.pal[pl[0]]
        elif t == 'S':
            i = 0
            while i < len(pl):
                y, x, n = pl[i], pl[i + 1] | (pl[i + 2] << 8), pl[i + 3]
                i += 4
                for b in pl[i:i + n]:
                    run = (b >> 4) + 1
                    self.fb[y, x:x + run] = self.pal[b & 15]
                    x += run
                i += n
        elif t == 'W':
            y, x, w = pl[0], pl[1] | (pl[2] << 8), pl[3]
            self.fb[y, x:x + w] = np.frombuffer(pl[4:4 + 2 * w], '<u2')
        elif t == 'E':
            self.effects = getattr(self, 'effects', []) + [tuple(pl)]


class FakeSerial:
    def __init__(self, uno: FakeUno, baud=1_000_000):
        self.uno = uno
        self.baud = baud
        self.lock = threading.Lock()

    def write(self, data):
        time.sleep(len(data) * 10 / self.baud)        # 전송 시간 흉내
        with self.lock:
            self.uno.feed(bytes(data))
        return len(data)

    def read(self, n):
        for _ in range(20):
            with self.lock:
                if self.uno.out:
                    d = bytes(self.uno.out[:n])
                    del self.uno.out[:n]
                    return d
            time.sleep(0.001)
        return b''

    def readline(self):
        return b''

    def close(self):
        pass
