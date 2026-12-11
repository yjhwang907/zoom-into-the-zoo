"""버튼 5개 + 기린 귀 LED 2개를 라즈베리파이 GPIO에 브레드보드로 직접 연결 (아두이노 없이).

배선 (물리 핀 번호 · BCM GPIO 번호)
  버튼 1번 (초록 카드)        핀 11 · GPIO17
  버튼 2번 (빨강 카드)        핀 13 · GPIO27
  버튼 3번 (노랑 카드)        핀 15 · GPIO22
  버튼 4번 (파랑 카드)        핀 29 · GPIO5
  버튼 5번 (모르겠어요)       핀 31 · GPIO6     (5초 누르면 직원 화면)
  뒤로가기 버튼              핀 21 · GPIO9     (반대쪽 다리 → 핀 9 GND 또는 − 줄)
  왼쪽 귀 LED                핀 33 · GPIO13 → 220Ω → LED(+), LED(−) → GND
  오른쪽 귀 LED              핀 35 · GPIO19 → 220Ω → LED(+), LED(−) → GND
  GND                        핀 39 → 브레드보드 − 줄
  버튼 반대쪽 다리는 − 줄(GND). 내부 풀업이라 버튼에 저항 필요 없음.

hw.Buttons(아두이노)와 같은 함수를 가진다: poll(), set_leds(), set_gauge(), effect(), close()
"""
from __future__ import annotations

import queue
import threading
import time

BUTTON_PINS = (17, 27, 22, 5, 6)          # BCM, 왼쪽 → 오른쪽
EAR_PINS = (13, 19)                       # BCM, 왼쪽 귀 · 오른쪽 귀
BACK_PIN = 9                              # BCM GPIO9 = 물리 핀 21 · 뒤로가기 버튼 (물리 핀 9 는 GND)
LEVEL = (0.0, 0.05, 0.14, 0.31, 0.59, 1.0)  # 확신 밝기 G0~G5 (눈에 고르게 보이도록)
STAFF_HOLD_S = 5.0


class GpioButtons:
    def __init__(self, enabled=True, factory=None, back_pin=BACK_PIN):
        self.q: queue.Queue = queue.Queue()
        self.edge_t: dict = {}
        self.status = 'GPIO 꺼짐'
        self._gauge = 0
        self._fx = 0
        self._fx_t = 0.0
        self._stop = False
        self.btns, self.ears = [], []
        if not enabled:
            return
        try:
            from gpiozero import Button, Device, PWMLED
            if factory is not None:
                Device.pin_factory = factory
            for i, p in enumerate(BUTTON_PINS):
                b = Button(p, pull_up=True, bounce_time=0.03, hold_time=STAFF_HOLD_S if i == 4 else 1.0)
                b.when_pressed = (lambda k=i: self._edge(k))
                if i == 4:
                    b.when_held = lambda: self.q.put(('staff', 4))
                self.btns.append(b)
            self.back = None
            if back_pin is not None and back_pin >= 0:
                try:                                  # 뒤로가기 버튼 (없어도 나머지는 동작)
                    self.back = Button(back_pin, pull_up=True, bounce_time=0.03)
                    self.back.when_pressed = lambda: self.q.put(('back', None))
                except Exception as e:
                    self.back = None
                    self.back_status = f'뒤로가기 버튼 핀 오류: {e}'
            self.ears = [PWMLED(p) for p in EAR_PINS]
            self.status = 'GPIO 버튼·귀 LED 준비됨'
            threading.Thread(target=self._led_loop, daemon=True).start()
            self._hello()
        except Exception as e:
            self.status = f'GPIO를 쓸 수 없어요 (키보드로 동작): {type(e).__name__}: {e}'

    def _edge(self, k):
        """버튼 신호가 들어온 순간을 적어 둔다 (loop_log 의 지연 시간 기준점)."""
        self.edge_t[k] = time.perf_counter()
        self.q.put(('press', k))

    def _hello(self):                      # 켜질 때 왼쪽 → 오른쪽 귀 한 번씩
        self._set(1, 0)
        time.sleep(0.15)
        self._set(0, 1)
        time.sleep(0.15)
        self._set(0, 0)

    def _set(self, l, r):
        if self.ears:
            self.ears[0].value, self.ears[1].value = l, r

    # ---- 귀 LED: 아두이노 스케치(buttons_gauge.ino)와 같은 효과
    def _frame(self, t):
        g = LEVEL[self._gauge]
        fx = self._fx
        if fx == 0:
            return g, g
        if fx == 1:                                   # 짐: 천천히 어두워짐
            if t > 1.5:
                self._fx = 0
                return g, g
            v = 1 - t / 1.5
            return v, v
        if fx == 2:                                   # 키 재는 중: 숨 쉬듯
            p = t % 1.6
            v = p / 0.8 if p < 0.8 else (1.6 - p) / 0.8
            return v, v
        if fx == 3:                                   # 재질문: 두 번 깜빡
            if t > 0.8:
                self._fx = 0
                return g, g
            v = 0 if int(t / 0.2) % 2 else 1
            return v, v
        if fx == 4:                                   # 추측 두근두근: 번갈아
            a = int(t / 0.25) % 2
            return (1, 0) if a else (0, 1)
        if fx == 5:                                   # 맞힘: 둘 다 3번 깜빡
            if t > 1.5:
                self._fx = 0
                return g, g
            v = 0 if int(t / 0.25) % 2 else 1
            return v, v
        if fx == 6:                                   # 틀림: 왼쪽만 3번 깜빡
            if t > 1.5:
                self._fx = 0
                return g, g
            return (0 if int(t / 0.25) % 2 else 1), 0
        if fx == 7:                                   # 번쩍
            if t > 0.2:
                self._fx = 0
                return g, g
            return 1, 1
        self._fx = 0
        return g, g

    def _led_loop(self):
        last = None
        while not self._stop:
            v = self._frame(time.time() - self._fx_t)
            if v != last:
                try:
                    self._set(*v)
                except Exception:
                    pass
                last = v
            time.sleep(0.02)

    # ---- 바깥에서 쓰는 함수 (hw.Buttons와 같음)
    def set_leds(self, on):           # 키트 버튼에는 불이 없음
        pass

    def set_gauge(self, n: int):
        self._gauge = max(0, min(5, int(n)))

    def effect(self, led=None, vib=None):
        if led is not None:
            self._fx = max(0, min(7, int(led)))
            self._fx_t = time.time()

    def play_track(self, n):
        pass

    def volume(self, v):
        pass

    def poll(self):
        out = []
        while True:
            try:
                out.append(self.q.get_nowait())
            except queue.Empty:
                return out

    def close(self):
        self._stop = True
        try:
            self._set(0, 0)
            for d in self.btns + self.ears:
                d.close()
        except Exception:
            pass
