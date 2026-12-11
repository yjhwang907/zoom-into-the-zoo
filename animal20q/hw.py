"""버튼·LED: 아두이노(USB 시리얼) + 키보드 대체 입력.

아두이노 → 파이:  HELLO / B0~B4 (0=초록 1=빨강 2=노랑 3=파랑 4=모르겠어요) / H4 (회색 5초)
파이 → 아두이노:  G0~G5 (귀 LED 확신 밝기) / E0~E7 (LED 효과) / L10101 (버튼 LED, 지금 보드엔 없음)
시리얼이 끊기면 키보드로 계속 동작하고 3초마다 다시 연결을 시도한다.
"""
from __future__ import annotations

import glob
import queue
import threading
import time


class Buttons:
    def __init__(self, port: str | None = None, baud=115200, enabled=True):
        self.q: queue.Queue = queue.Queue()
        self.port = port
        self.baud = baud
        self.enabled = enabled
        self.ser = None
        self.status = '시리얼 꺼짐' if not enabled else '아두이노 찾는 중'
        self._leds = '00000'
        self._lock = threading.Lock()
        self._stop = False
        if enabled:
            threading.Thread(target=self._loop, daemon=True).start()

    # ---- 연결
    def _candidates(self):
        if self.port:
            return [self.port]
        found = sorted(glob.glob('/dev/ttyACM*') + glob.glob('/dev/ttyUSB*'))
        try:                                        # 윈도우(COM3 등)·macOS: 아두이노로 보이는 포트를 먼저
            from serial.tools import list_ports
            ports = list(list_ports.comports())
            ard = [p.device for p in ports if (p.vid in (0x2341, 0x2A03, 0x1A86, 0x0403)) or 'arduino' in (p.description or '').lower()
                   or 'ch340' in (p.description or '').lower()]
            found = ard + [p.device for p in ports if p.device not in ard and p.device not in found and 'bluetooth' not in (p.description or '').lower()] + found
        except Exception:
            pass
        seen = []
        for d in found:
            low = d.lower()
            if 'bluetooth' in low or 'debug-console' in low or 'wlan-debug' in low:   # macOS 기본 포트는 건너뜀
                continue
            if d not in seen:
                seen.append(d)
        return seen

    def _connect(self):
        try:
            import serial
        except ImportError:
            self.status = 'pyserial 없음 (키보드만)'
            return False
        for p in self._candidates():
            try:
                s = serial.Serial(p, self.baud, timeout=0.2)
            except Exception:
                continue
            # 우노는 포트를 열면 재부팅하면서 HELLO를 보냄 → HELLO가 와야 우리 아두이노로 인정
            ok = False
            t_end = time.time() + 3.5
            while time.time() < t_end:
                try:
                    if s.readline().decode('ascii', 'ignore').strip() == 'HELLO':
                        ok = True
                        break
                except Exception:
                    break
            if ok or self.port:
                with self._lock:
                    self.ser = s
                self.status = f'아두이노 연결됨 ({p})'
                self._write('L' + self._leds)
                return True
            try:
                s.close()
            except Exception:
                pass
        self.status = '아두이노 없음 (키보드로 동작)'
        return False

    def _loop(self):
        while not self._stop:
            if self.ser is None and not self._connect():
                time.sleep(3)
                continue
            try:
                line = self.ser.readline().decode('ascii', 'ignore').strip()
            except Exception:
                with self._lock:
                    try:
                        self.ser.close()
                    except Exception:
                        pass
                    self.ser = None
                self.status = '아두이노 끊김 → 다시 연결 중'
                continue
            if len(line) == 2 and line[0] == 'B' and line[1] in '01234':
                self.q.put(('press', int(line[1])))
            elif line == 'H4':
                self.q.put(('staff', 4))

    def _write(self, msg: str):
        with self._lock:
            if self.ser is None:
                return
            try:
                self.ser.write((msg + '\n').encode('ascii'))
            except Exception:
                pass

    # ---- 바깥에서 쓰는 함수
    def set_leds(self, on: list[bool]):
        s = ''.join('1' if x else '0' for x in (list(on) + [False] * 5)[:5])
        if s != self._leds:
            self._leds = s
            self._write('L' + s)

    def set_gauge(self, n: int):
        """기린 귀 LED 2개의 확신 밝기 (0~5)."""
        n = max(0, min(5, int(n)))
        if n != getattr(self, '_gauge', None):
            self._gauge = n
            self._write(f'G{n}')

    def effect(self, led=None, vib=None):
        """LED 효과 (번호는 app.App.LED와 같음): 0 끔·1 빨강(짐)·2 파랑(키 재기)·3 보라(재질문)·4 번갈아(추측)
        5 맞힘·6 틀림·7 번쩍. 귀 LED 2개로 표현하고, 끝나면 확신 밝기로 돌아간다. 진동은 없음."""
        if led is not None:
            self._write(f'E{int(led)}')

    def play_track(self, n: int):
        self._write(f'P{n:03d}')

    def volume(self, v: int):
        self._write(f'V{max(0, min(30, v)):02d}')

    def poll(self):
        out = []
        while True:
            try:
                out.append(self.q.get_nowait())
            except queue.Empty:
                return out

    def close(self):
        self._stop = True
        self.set_leds([False] * 5)
