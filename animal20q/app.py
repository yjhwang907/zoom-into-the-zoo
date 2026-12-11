"""동물 스무고개 AI · 라즈베리파이 앱 (화면 흐름 = 상태 기계).

웹 시제품 v5의 흐름을 그대로 옮겼다:
시작 → 보호자 동의 → 키 재기(또는 나이 버튼) → 기념사진 → 도전 → 1단계 질문 → 추측 → 2단계 → 오답노트 → 마무리
"""
from __future__ import annotations

import copy
import heapq
import threading
import json
import os
import time
import shutil
import random
from collections import deque

import numpy as np
import pygame

from . import age_model as AM
from . import frames as FR
from .audio import Audio
from .data_loader import GameData
from .engine import Engine, UNKNOWN
from .height import Camera, HeightMeter, VirtualCamera, open_camera
from .hw import Buttons
from .store import Store
from .looplog import LoopLog, strict_b2
from .textutil import fill, present
from .ui import UI, ACCENT, INK, MUTED, height_surface

POSES = ['같은 포즈', '만세!', '브이!']        # 동물 세컷 (프레임 위 세 줄)
POSE_BG = [(232, 242, 248), (238, 245, 230), (246, 239, 226), (233, 238, 249)]
IDLE_RESET_MS = 120_000
NUDGE_MS = 15_000
AGE_MIN, AGE_MAX = 3, 14           # 실제 나이 버튼: 3세 ~ 13세, 14 = '14세 이상'
AGE_PAGES = [(3, 4, 5, 6), (7, 8, 9, 10), (11, 12, 13, 14)]


def age_pages(pred):
    """실제 나이 버튼 쪽들: 첫 쪽은 추정 나이 둘레 4개, 그다음은 3~6 / 7~10 / 11~14 차례로."""
    pages = []
    if pred is not None:
        a0 = min(max(int(pred) - 1, AGE_MIN), AGE_MAX - 3)
        pages.append(tuple(range(a0, a0 + 4)))
    pages += [p for p in AGE_PAGES if p not in pages]
    return pages


class App:
    def __init__(self, data: GameData, args, screen: pygame.Surface, base_dir: str):
        self.data = data
        self.c = data.cfg
        self.args = args
        self.mode = args.mode
        self.base = base_dir
        self.store = Store(args.store)
        self.looplog = LoopLog(args.store, enabled=not getattr(args, 'no_loop_log', False))
        self._t_press = None
        self.E = Engine(data, self.store.load_learn(), random.Random(args.seed), learned=self.store.load_learned())
        self.rng = self.E.rng
        self.tft = None
        if getattr(args, 'tft', False):           # 2.4인치 TFT 쉴드: 화면 + 터치 + 버튼을 우노 하나로
            from .tft import TftLink
            from .ui_tft import TftUI
            self.buttons = TftLink(args.serial_port, enabled=not args.no_serial)
            self.tft = TftUI(os.path.join(base_dir, 'assets'))
            self._tft_sig = None
            self._tft_t = -10_000
        elif getattr(args, 'io', 'arduino') == 'gpio':   # 라즈베리파이 GPIO에 브레드보드로 직접
            from .hw_gpio import GpioButtons
            self.buttons = GpioButtons(enabled=not args.no_serial, back_pin=getattr(args, 'back_pin', 9))
        else:
            self.buttons = Buttons(args.serial_port, enabled=not args.no_serial)
        self.audio = Audio(os.path.join(base_dir, 'assets', 'sounds'), self.buttons, args.dfplayer, args.tts)
        self.audio.voice_dir = os.path.join(base_dir, 'assets', 'voice')
        self.audio.recorded_only = not getattr(args, 'machine_tts', False)
        self.audio.needed_path = os.path.join(args.store, 'voice_needed.txt')
        self.ui = UI(screen, os.path.join(base_dir, 'assets'))
        self.logs = deque(maxlen=80)
        self.tab = None                              # 갤럭시탭 아이 화면 (크롬)
        self.adb = None
        if (getattr(args, 'tab_screen', False) or args.camera == 'tab') and not getattr(args, 'no_adb', False):
            from .tabscreen import AdbKeeper
            cam_port = None
            url = getattr(args, 'camera_url', None) or 'http://127.0.0.1:8080/video'
            if args.camera == 'tab' and ('127.0.0.1' in url or 'localhost' in url):
                try:
                    cam_port = int(url.split('://', 1)[1].split('/', 1)[0].split(':')[1])
                except Exception:
                    cam_port = 8080
            self.adb = AdbKeeper(args.tab_port if getattr(args, 'tab_screen', False) else None, cam_port,
                                 launch=not getattr(args, 'no_tab_launch', False), log=lambda m: self.log('[탭] ' + m, 2))
            self.log('[탭] ' + self.adb.status, 1)
        if getattr(args, 'tab_screen', False):
            try:
                from .tabscreen import TabScreen
                tw, th = (int(x) for x in str(args.tab_size).lower().split('x'))
                self.tab = TabScreen(args.tab_port, (tw, th), sound_dir=os.path.join(base_dir, 'assets', 'sounds'),
                                     voice_dir=os.path.join(base_dir, 'assets', 'voice'),
                                     voice_opts=dict(rate=getattr(args, 'voice_rate', 1.1), pitch=getattr(args, 'voice_pitch', 1.6)),
                                     csv_path=lambda: AM.samples_csv(self.age_samples_path))
                self.audio.tab = self.tab
                self.audio.tab_voice = not getattr(args, 'no_tab_voice', False)
                self.tab_ui = UI(self.tab.surface, os.path.join(base_dir, 'assets'))
                self.tab_ui.show_back = False        # 탭은 페이지 위 ↩ 버튼(터치)으로
                self.log(f'탭 화면: 탭 크롬에서 http://localhost:{args.tab_port} 열기', 2)
            except Exception as e:
                self.tab = None
                self.log(f'탭 화면 서버를 열 수 없어요: {e}', 1)
        try:
            self.cam: Camera = open_camera(args.camera, kid_h=args.virtual_kid, hflip=args.hflip, vflip=args.vflip,
                                           url=getattr(args, 'camera_url', None))
        except Exception as e:                       # 카메라가 없어도 게임은 돌아가야 한다
            self.cam = Camera()
            self.log(f'카메라를 열 수 없어요 ({args.camera}): {e}', 1)
            if args.camera == 'picam' and shutil.which('adb'):   # 파이 카메라 모듈이 없으면 갤럭시탭 카메라로
                self.cam = open_camera('tab', hflip=args.hflip, vflip=args.vflip, url=getattr(args, 'camera_url', None))
                self.log('→ 파이 카메라 대신 갤럭시탭 카메라(IP Webcam)를 써요 (--tab 으로 켜는 게 정석)', 1)
                if self.adb is None and not getattr(args, 'no_adb', False):
                    from .tabscreen import AdbKeeper
                    self.adb = AdbKeeper(None, 8080, launch=False, log=lambda m: self.log('[탭] ' + m, 1))
        self.log(f"카메라: {self.cam.name}" + (f" ({getattr(self.cam, 'status', '')})" if getattr(self.cam, 'status', '') else ''), 2)
        self.cam_ok = self.cam.name != 'none'
        self.meter = HeightMeter(self.c, data.med, self.store.calib_path)
        # 나이 추정: 키 + 얼굴너비 + 눈동자사이너비 → 다항 로지스틱 회귀 (나이 3~14세)
        #   기준 가상 아이(2017 성장도표 키 + 2023 인체치수조사 얼굴) + 아이가 누른 실제 나이로 계속 학습
        self.age_samples_path = os.path.join(args.store, 'age_samples.jsonl')
        self.age_params_path = os.path.join(args.store, 'age_model.json')
        use = AM.FEATURES if not getattr(args, 'no_face', False) else ('height',)
        dd = os.path.join(base_dir, 'data')
        try:
            from .age_lr import AgeLR
            self.age_model = AgeLR.load(os.path.join(dd, AM.REF_FILE), self.age_params_path,
                                        os.path.join(dd, 'age_synth_v2.npz'), os.path.join(dd, 'age_lr_default.json'), use)
            h_ok, why = getattr(self.age_model, 'health', (True, ''))
            if not h_ok:
                self.log(why, 1)
        except Exception as e:                       # 자료 파일이 없으면 옛 생성 모델로
            self.log(f'로지스틱 회귀 모델을 못 불러와서 생성 모델로: {e}', 1)
            self.age_model = AM.AgeModel.load(os.path.join(dd, AM.REF_FILE), self.age_params_path, use)
        self._retrain_thread = None
        self.face = None
        if self.cam_ok and not getattr(args, 'no_face', False) and not isinstance(self.cam, VirtualCamera):
            from .face import FaceMeter
            self.face = FaceMeter(os.path.join(base_dir, 'assets', 'models', 'face_landmarker.task'))
            self.log(self.face.status, 2 if self.face.ok else 1)
        self.log('나이 모델: ' + self.age_model.summary(), 2)
        # 인생네컷: 사람만 남기고 배경을 프레임 칸 색으로 (segment.py)
        self.seg = None
        if self.cam_ok and not getattr(args, 'no_cutout', False) and not isinstance(self.cam, VirtualCamera):
            from .segment import PersonSegmenter
            self.seg = PersonSegmenter(os.path.join(base_dir, 'assets', 'models', 'selfie_segmenter.tflite'))
            self.log(self.seg.status, 2 if self.seg.ok else 1)
        self.photo_alphas: list = []
        # 음소거 (탭 오른쪽 위 🔊 버튼 · 직원 화면 버튼 · m 키)
        self.muted = False
        if getattr(args, 'mute', False):
            self.set_mute(True)
        # [출력하기] → 샤오미 포토 프린터 (USB로 연결된 갤탭의 Xiaomi Home 앱을 거쳐서)
        from .printer import Printer
        self.printer = Printer(getattr(args, 'printer', 'xiaomi'), args.store, getattr(args, 'print_app', 'com.xiaomi.smarthome'),
                               getattr(args, 'print_taps', None), f"http://localhost:{getattr(args, 'tab_port', 8765)}",
                               getattr(args, 'print_dir', None), log=lambda m: self.log(m, 2),
                               serial=(lambda: self.adb.serial) if self.adb is not None else None)
        self._frame_cache = {}
        self.mirror_frame = None         # 사진 찍기 거울 화면 (메모리에만)
        self.prev = None                 # 사진 찍기: 동물네컷 미리보기 (프레임·칸·색·찍은 칸)
        self.height_live = None          # 키 재기 화면: 실제 카메라 영상 (1:1, 좌우 반전, 메모리에만)
        self._height_gen = 0
        self._mirror_gen = 0
        self._main_q = deque()           # 다른 스레드(인쇄)에서 끝난 일 → 화면 흐름은 메인 스레드에서
        self.now = 0
        self._timers = []
        self._seq = 0
        self.gen = 0
        self.view = {}
        self.ctx = None                              # 지금 화면의 의미 (테스트·디버그용)
        self.waiting = None
        self.t0 = 0
        self.ask_id = 0
        self.debug = args.debug
        self.staff = None
        self.flash_until = 0
        self.last_input = 0
        self._last_hw_press = -1000
        self.phase = 'start'
        self.photos: list[pygame.Surface] = []
        self.fourcut = None
        self.empty_ticks = 0
        self.S = None
        self.sess = {}
        self._mood = None
        self.undo_stack = []            # 되돌리기: 질문 화면마다 그때의 상태를 저장
        self.screen_hist = []           # 뒤로가기: 게임 질문이 아닌 화면 기록 (단계, ask 인자)
        self._age_saved = False
        self.running = True
        if self.E.learned:
            self.log(f"학습한 값 사용 (learned.json · {self.E.learned.get('n_games', '?')}판 · {self.E.learned.get('trained_at', '')})", 2)
        if self.cam_ok:
            self.after(600, self.capture_background, persistent=True)
        self.after(150, self.camera_tick, persistent=True)
        self.start()

    # ================================================================== 기본 장치
    def log(self, msg, kind=0):
        self.logs.appendleft((msg, kind))
        if getattr(self, '_print_log', True):        # 터미널·journalctl 에도 (모니터 없이 원격으로 볼 때)
            try:
                print(f"{time.strftime('%H:%M:%S')} {'!' if kind == 1 else '·'} {msg}", flush=True)
            except Exception:
                pass

    def after(self, ms, fn, persistent=False):
        self._seq += 1
        heapq.heappush(self._timers, (self.now + ms, self._seq, fn, None if persistent else self.gen))

    def advance(self, ms):
        """시간을 ms만큼 진행하면서 예약된 일을 실행 (실제 실행·테스트 공용)."""
        end = self.now + ms
        while self._main_q:
            self._main_q.popleft()()
        while self._timers and self._timers[0][0] <= end:
            due, _, fn, gen = heapq.heappop(self._timers)
            self.now = max(self.now, due)
            if gen is None or gen == self.gen:
                fn()
        self.now = end
        limit = IDLE_RESET_MS * (3 if self.phase == 'print' else 1)     # 앱에서 인쇄 중이면 6분까지 기다림
        if self.phase not in ('start', 'photo', 'measuring') and self.staff is None and self.now - self.last_input > limit:
            self.log(f'{limit // 60000}분 동안 입력 없음 → 사진 지우고 처음으로', 1)
            self.end_session()
            self.start()
        elif self.phase not in ('start','photo','measuring','print') and self.waiting and self.staff is None and self.now - self.last_input > limit - 15000:
            self.view['idle_warning'] = True
        elif self.view.get('idle_warning'):
            self.view.pop('idle_warning', None)

    def L(self, stage, sit, **kw):
        line, q, btns = self.data.line(stage, sit)
        return fill(line, self.rng, **kw), fill(q, self.rng, **kw), [fill(b, self.rng, **kw) for b in btns]

    UNDO_CTX = ('q', 'confirm', 'guess')
    # 뒤로가기를 막는 화면 (처음 화면·마무리·인쇄 중: 앞 화면으로 가면 사진·기록이 꼬임)
    BACK_BLOCK = ('start', 'train_start', 'finale', 'printing', 'print_app', 'print_saved', 'print_fail', 'print_done',
                  'train_saved', 'photo_review', 'bonus_offer')

    def can_back(self):
        if not (self.waiting and self.ctx) or self.ctx[0] in self.BACK_BLOCK:
            return False
        if self.ctx[0] in self.UNDO_CTX and len(self.undo_stack) >= 2:
            return True
        return len(self.screen_hist) >= 2

    def _loop_row(self, event, q=None, a=None, rt=None, t=None, outcome='', truth=''):
        """loop_log.csv 한 줄 (다음 화면이 나가면 지연 시간과 함께 기록)."""
        eng = (time.perf_counter() - t) * 1000 if t is not None else None
        if not self.looplog.enabled or self.S is None:
            return
        try:
            p = self.E.posterior(self.S)
            order = sorted(range(len(p)), key=lambda i: -p[i])
            top = p[order[0]] if p else 0.0
            n2, b2 = strict_b2(self.E, self.S)
            ans = '' if a is None else ('unknown' if a == UNKNOWN else (('yes' if a == 0 else 'no') if event == 'guess' else a))
            row = dict(event=event, q_no=self.S.q_count, question_id=q.id if q is not None else '', answer=ans,
                       rt_s=round(rt, 2) if rt is not None else '', top_animal=self.E.G[order[0]].name if p else '',
                       top_p=top, margin=top - (p[order[1]] if len(p) > 1 else 0.0), b2_alive=n2, b2_guess=b2,
                       outcome=outcome, truth=truth)
            if eng is not None:
                row['engine_ms'] = eng
            self.looplog.hold(row, self._t_press)
        except Exception as e:                      # 기록 때문에 게임이 멈추면 안 됨
            self.log(f'loop 기록 실패: {e}', 1)

    def go_back(self):
        """뒤로가기 (화면 왼쪽 위 ↩ 버튼 · 탭 ↩ · 직원 화면 · Backspace).
        게임 질문 중에는 한 문제 되돌리기, 그 밖의 화면은 바로 앞 화면으로."""
        if not self.can_back():
            self.log('더 뒤로 갈 화면이 없어요', 1)
            return False
        if self.S is not None and self.ctx and self.ctx[0] in self.UNDO_CTX:
            self._loop_row('back')
        if self.ctx[0] in self.UNDO_CTX and len(self.undo_stack) >= 2:
            return self.undo()
        self.screen_hist.pop()                       # 지금 화면
        phase, args = self.screen_hist.pop()         # 바로 앞 화면
        self.gen += 1                                # 예약된 일(재촉·자동 진행) 취소
        self.phase = phase
        if phase == 'photo_ready':                   # 거울 화면이면 카메라 영상 다시 켜기
            self._mirror_gen += 1
            self.mirror_tick(self._mirror_gen)
        self.log(f'↩ 뒤로 → {args[7][0] if args[7] else "앞 화면"}', 1)
        self.ask(*args)
        return True

    def undo(self):
        """한 문제 되돌리기 (Backspace 키 / 직원 화면 버튼). 질문·확인·추측 화면에서만."""
        if not (self.waiting and self.ctx and self.ctx[0] in self.UNDO_CTX) or len(self.undo_stack) < 2:
            self.log('되돌릴 질문이 없어요', 1)
            return False
        self.undo_stack.pop()                       # 지금 화면
        snap = self.undo_stack.pop()                # 바로 앞 질문 화면
        self.gen += 1                               # 예약된 일(재촉 등) 취소
        self.S = copy.deepcopy(snap['S'])
        self.sess = copy.deepcopy(snap['sess'])
        self.pre_line = ''
        self.gauge(self.E.posterior(self.S))
        self.log(f'↩ 한 문제 되돌림 → 질문 {self.S.q_count + 1}번 다시', 1)
        self.mood('listen')
        lines, question, options, on_answer, unknown, content, timed, ctx, unknown_label = snap['args']
        self.ask('앗, 다시 고를래? 괜찮아!', question, options, on_answer, unknown, content, timed, ctx, unknown_label)
        return True

    def restart(self):
        """처음으로 (R 키 / 직원 화면 버튼). 지금 판은 기록하지 않아요."""
        self.log('처음으로 돌아감 (지금 판은 기록 안 함)', 1)
        self.S = None
        self.gen += 1
        self.start()

    def set_mute(self, on: bool, from_tab=False):
        """음소거: 말하던 것도 바로 멈추고, 켜 둔 동안은 기린 목소리·효과음을 보내지 않는다."""
        self.muted = bool(on)
        self.audio.muted = self.muted
        if self.muted:
            self.audio.stop_say()
        if self.tab is not None and not from_tab:
            self.tab.set_mute(self.muted)
        self.log('🔇 음소거 켬' if self.muted else '🔊 소리 켬', 1)

    def mood(self, name):
        """다음 화면에서 기린 표정 (idle think happy win sad surprised drum listen dizzy)"""
        self._mood = name

    def screen_text(self, ctx, lines, question, content):
        """화면별로 짧고 쉬운 문구 (UX 수정판). 화면 글자와 목소리가 같은 문장이 되도록 여기서 바꾼다."""
        k = ctx[0] if ctx else ''
        kind = (content or ('',))[0]
        if k == 'start':
            return '안녕! 나는 기린 탐정 뭉치야!', '나는 네가 생각한 동물을\n맞힐 수 있어! 해 볼래?'
        if k == 'challenge':
            return '오늘 본 동물 하나를 골라 봐. 나한테는 비밀이야!', '마음속으로 골랐어?'
        if k == 'lost_pick' and lines and '이겼' in lines:
            return '네가 이겼어!', question
        if k == 'guardian':
            return '보호자님께 부탁드려요', question
        if k == 'summary':
            return '지금까지 준 힌트야!', '이렇게 기억하면 될까?'
        if k == 'photo_ready':
            return '동물 친구와 사진을 찍어 볼까?', '준비되면 초록 버튼!'
        if k == 'finale' and kind == 'stack':
            return '우리의 기념사진이 완성됐어!', '사진을 어떻게 할까?'
        if k == 'finale' and kind == 'animal':
            return '오늘 만난 동물 친구야!', '다음에 또 만나자!'
        return lines, question

    BACK_HINT = '뒤로 가고 싶으면 뒤로가기 버튼을 누르면 돼!'

    def ask(self, lines, question, options, on_answer, unknown=True, content=None, timed=False, ctx=None, unknown_label=None):
        self.ask_id += 1
        aid = self.ask_id
        self.looplog.view_ready(ctx[0] if ctx else 'ask', wait_publish=self.tab is not None)
        lines, question = self.screen_text(ctx, lines, question, content)
        self.view = dict(lines=lines, question=question, options=list(options), unknown=unknown, content=content,
                         gauge=self.view.get('gauge'), cam_led=self.phase in ('height_wait', 'measuring', 'photo_ready', 'photo'),
                         mood=self._mood, unknown_label=unknown_label, screen=ctx[0] if ctx else '')
        self._mood = None
        active = list(range(len(options))) + ([UNKNOWN] if unknown else [])
        self.buttons.set_leds([i in active for i in range(5)])
        self.waiting = (active, on_answer, aid)
        self.ctx = ctx
        self.t0 = self.now
        speak = [x for x in (lines, question) if x]
        if not (ctx and ctx[0] in self.UNDO_CTX):        # 뒤로가기용 화면 기록 (게임 질문은 undo_stack 이 맡음)
            self.screen_hist.append((self.phase, (lines, question, options, on_answer, unknown, content, timed, ctx,
                                                  unknown_label)))
            del self.screen_hist[:-20]
        self.view['can_back'] = self.can_back()
        if self.view['can_back'] and not self.sess.get('back_hint'):   # 처음 뒤로가기가 생길 때 한 번: 말 + 손가락 안내
            self.sess['back_hint'] = True
            self.view['back_hint'] = self.now
            speak.append(self.BACK_HINT)
        self.audio.say(speak)
        if self.tab is not None:
            self.tab.set_back(self.view['can_back'])
        if ctx and ctx[0] in self.UNDO_CTX and self.S is not None:
            self.undo_stack.append(dict(S=copy.deepcopy(self.S), sess=copy.deepcopy(self.sess), view=dict(self.view),
                                        args=(lines, question, options, on_answer, unknown, content, timed, ctx, unknown_label)))
            del self.undo_stack[:-30]
        if timed:
            def nudge():
                if self.waiting and self.waiting[2] == aid:
                    self.log('15초 응답 없음 → 재촉', 1)
                    self.view['lines'] = self.L('질문', '대답 없음')[0]
            self.after(NUDGE_MS, nudge)

    def say(self, lines, question='', content=None, ctx=None):
        self.looplog.view_ready(ctx[0] if ctx else 'say', wait_publish=self.tab is not None)
        lines, question = self.screen_text(ctx, lines, question, content)
        if self.tab is not None:
            self.tab.set_back(False)
        self.view = dict(lines=lines, question=question, options=[], unknown=False, content=content,
                         gauge=self.view.get('gauge'), cam_led=self.phase in ('height_wait', 'measuring', 'photo_ready', 'photo'),
                         mood=self._mood, screen=ctx[0] if ctx else '')
        self._mood = None
        self.waiting = None
        self.ctx = ctx
        self.buttons.set_leds([False] * 5)
        self.audio.say([x for x in (lines, question) if x])

    def press(self, i: int):
        self.last_input = self.now
        self.view.pop('idle_warning', None)
        if self.staff is not None:
            return self.staff_press(i)
        if self.waiting and i in self.waiting[0]:
            _, cb, _ = self.waiting
            self.waiting = None
            for u in (self.ui, getattr(self, 'tab_ui', None) if self.tab is not None else None):
                if u is not None:
                    u.pressed(i)
            if self._t_press is None:
                self._t_press = time.perf_counter()
            try:
                cb(i, (self.now - self.t0) / 1000)
            finally:
                self._t_press = None

    # RGB LED·진동 (TFT 우노에 연결된 경우만 동작)
    LED = dict(off=0, red=1, blue=2, purple=3, alt=4, blink_blue=5, blink_red=6, flash=7)
    VIB = dict(off=0, tap=1, celebrate=2, long=3, double=4)

    def fx(self, led=None, vib=None):
        self.buttons.effect(self.LED.get(led) if led else None, self.VIB.get(vib) if vib else None)
        if vib == 'celebrate':                       # 화면에도 색종이
            for u in (self.ui, getattr(self, 'tab_ui', None) if self.tab is not None else None):
                if u is not None:
                    u.confetti()

    def gauge(self, p):
        self.view['gauge'] = max(p) if p else None
        sg = getattr(self.buttons, 'set_gauge', None)       # 귀 LED 2개 (확신 밝기 0~5)
        if sg:
            sg(int(round(max(p) * 5)) if p else 0)

    # ================================================================== 카메라
    def capture_background(self):
        if not self.cam_ok:
            return
        self.cam.unlock()
        if isinstance(self.cam, VirtualCamera):
            frames = [self.cam.background() for _ in range(8)]
        else:
            frames = [f for f in (self.cam.read() for _ in range(8)) if f is not None]
        if frames:
            self.meter.set_background(frames)
            self.cam.lock()
            self.log('빈 배경 저장 (노출·화이트밸런스 고정)', 2)
        else:                                         # 탭 카메라처럼 영상이 늦게 들어오면 1초 뒤 다시
            self.log('카메라 영상이 아직 없어요 → 1초 뒤 다시 배경 저장', 1)
            self.after(1000, self.capture_background, persistent=True)

    def camera_tick(self):
        """대기·키 재기 화면에서 실루엣 미리 보기, 아무도 없으면 배경을 천천히 갱신."""
        self.after(150, self.camera_tick, persistent=True)
        if not self.cam_ok or self.meter.bg is None or self.staff is not None:
            return
        if self.phase not in ('start', 'height_wait'):
            return
        f = self.cam.read()
        if f is None:
            return
        self.meter.detect(f)
        if self.phase == 'start' and self.meter.zone_empty():
            self.empty_ticks += 1
            if self.empty_ticks > 33:                 # 약 5초 동안 비어 있으면
                self.meter.update_background(f, 0.03)
        else:
            self.empty_ticks = 0

    # ================================================================== 흐름
    def start(self):
        self.gen += 1
        self.phase = 'start'
        self.last_input = self.now
        self.photos = []
        self.photo_alphas = []
        self.fourcut = None
        self.S = self.E.new_state(2, self.mode)
        self.looplog.new_session()
        self.S.photo = False
        self.pre_line = ''
        self.sess = dict(mode=self.mode, level_source=None, start_band=None, truth=None, stage2=None, won=False)
        self.view = {}
        self.audio.play('start')
        self.fx('off', 'off')
        self.undo_stack = []
        self.screen_hist = []
        self._age_saved = False
        if self.mode == 'train':
            self.S.train = True
            self.sess['train'] = True
            ln, q, b = self.L('학습', '시작')
            self.mood('happy')
            return self.ask(ln, q, b, lambda i, rt: self.age_step(), unknown=False, content=('think', '?'), ctx=('train_start',))
        ln, q, b = self.L('시작', '첫 화면')
        self.mood('happy')
        self.ask(ln, q, b, lambda i, rt: self.guardian(), unknown=False, content=('think', '?'), ctx=('start',))

    def guardian(self):
        self.phase = 'guardian'
        if not self.cam_ok:
            self.log('카메라 없음 → 보호자 나이 버튼으로')
            return self.age_step()
        ln, q, b = self.L('보호자', '동의')
        box = self.L('보호자', '동의 안내 상자')[0]
        def on(i, rt):
            # 0 = 키·얼굴 + 사진, 1 = 키·얼굴만, 2 = 키만, 3 = 카메라 없이
            self.S.photo = i == 0
            self.S.cam = i < 3
            self.S.face = i < 2 and self.age_model.use != ('height',)
            self.log(['보호자 동의: 키·얼굴 비율 + 기념사진', '보호자 동의: 키·얼굴 비율만 (사진 없음)',
                      '보호자 동의: 키만 (얼굴·사진 없음)', '카메라 거절 → 나이 버튼 + 사진 없이'][i])
            self.height_step() if self.S.cam else self.age_step()
        self.ask(ln, q, b, on, unknown=False, content=('box', 'guard', '보호자님들께', box), ctx=('guardian',))

    def age_step(self):
        """카메라 없이 / 키 재기 실패 / 학습 모드: 실제 나이만 묻는다 (저장 안 함, 난이도에만 씀)."""
        self.S.age_feats = None
        self.real_age_step(None, save=False)

    # ---------------------------------------------------------------- 나이: 예측 → 실제 나이
    def age_predict_step(self, success_line, box, save=True):
        """키 재기 성공 뒤: '내가 생각한 너의 나이는 N세야!' 를 보여 주고 말한다 (키를 쟀으면 꼭)."""
        est = self.S.age_pred or {}
        if not est.get('ok'):                         # 모델이 예측을 못 하면 키만으로 (성장도표 평균 키 → 나이)
            h = (self.S.age_feats or {}).get('height')
            est = dict(ok=h is not None, age=float(self.meter.age_of(h)) if h is not None else 0.0)
        pred = int(min(AGE_MAX - 1, max(AGE_MIN, round(est['age'])))) if est.get('ok') else None
        self.S.pred_age = pred
        if pred is None:
            return self.real_age_step(None, save=save)
        ln, q, b = self.L('나이', '예측', 예측나이=pred)
        self.phase = 'age_pred'
        self.mood('think')
        self.log(f'예측 나이 {pred}세 (약 {est["age"]:.1f}살) 보여 줌', 2)
        # 말풍선 큰 글씨 = '내가 생각한 너의 나이는 N세야! 맞았을까?' (말할 때는 키 재기 성공 대사 다음에)
        self.ask(success_line, ' '.join(x for x in (ln, q) if x), b, lambda i, rt: self.real_age_step(pred, save=save),
                 unknown=False, content=('stack', [('think', f'{pred}세'), ('box', 'guard', '보호자님들께', box)]),
                 ctx=('age_pred', pred))

    def real_age_step(self, pred, save=True, page=0):
        """'너의 실제 나이는 얼마야?' 큰 숫자 버튼 4개 + 회색 '다른 나이'(다음 쪽).
        save=True 이고 측정값이 있으면 숫자를 누를 때 학습 자료로 저장 (마지막 쪽 회색 = '저장 안 할래요')."""
        self.phase = 'age'
        pages = age_pages(pred)
        page %= len(pages)
        ages = pages[page]
        ln, q, b = self.L('나이', '실제 나이')
        other, nosave, top = (b + ['다른 나이', '저장 안 할래요', '14세 이상'][len(b):])[:3]
        can_save = save and bool(getattr(self.S, 'age_feats', None))
        last = page == len(pages) - 1
        gray = nosave if (can_save and last) else other
        labels = [top if a >= AGE_MAX else f'{a}세' for a in ages]
        box = self.L('나이', '안내 상자' if can_save else '안내 상자 저장 없음')[0]
        if page:
            ln = ''                                     # 다른 쪽으로 넘길 때는 큰 글씨 질문만 다시
        self.mood('listen')

        def on(i, rt):
            if i == UNKNOWN:
                if gray == nosave:
                    self.log('보호자/아이: 나이 저장 안 함 (숫자도 남기지 않음)')
                    self.say(self.L('나이', '저장 안 함')[0])
                    return self.after(1400, lambda: self.real_age_step(pred, save=False))
                return self.real_age_step(pred, save, page + 1)
            self.on_real_age(ages[i], pred, can_save)
        self.ask(ln, q, labels, on, unknown=True, unknown_label=gray,
                 content=('stack', [('think', '?'), ('box', 'guard', '보호자님들께', box)]),
                 ctx=('age', page, ages, can_save))

    def on_real_age(self, age, pred, save):
        band = AM.band_of_age(age)
        S = self.S
        if save and getattr(self, '_age_saved', False):
            self.log('이번 판 나이는 이미 저장함 (뒤로가기로 다시 고름 → 다시 저장 안 함)', 1)
            save = False
        if save:
            self._age_saved = True
            try:
                AM.append_sample(self.age_samples_path, S.age_feats, band, S.age_pred, S.age_method, age=age, pred_age=pred)
                pb = (S.age_pred or {}).get('band')
                self.log(f"학습 자료 저장: 실제 {age}세({AM.BAND_KO[band]}) / 예측 {pred}세({AM.BAND_KO.get(pb, '-')}) "
                         f"→ 뒤에서 다시 학습", 2)
                self.retrain_age()
            except Exception as e:
                self.log(f'학습 자료 저장 실패: {e}', 1)
        S.L = float(band)                               # 실제 나이로 첫 질문 난이도
        self.sess['level_source'] = 'height' if S.age_feats else 'age'
        self.sess['start_band'] = band
        self.log(f'실제 나이 {age}세 → 시작 수준 {band}단계', 2)
        sit = '확인' if pred is None else ('맞음' if age == pred else '틀림')
        self.mood('happy' if sit == '맞음' else 'listen')
        if sit == '맞음':
            self.fx('flash', 'tap')
        label = '14세 이상' if age >= AGE_MAX else f'{age}세'
        self.say(self.L('나이', sit, 나이=age)[0], content=('think', label), ctx=('age_done', age))

        def go():
            if S.train:
                self.phase = 'game'
                return self.step()
            self.challenge()                         # 인생네컷은 동물을 맞힌 뒤 마지막에 찍음
        self.after(1800, go)

    # ---------------------------------------------------------------- 키 재기
    def height_step(self, tries=0, why=None):
        self.phase = 'height_wait'
        self._height_gen += 1
        self.height_tick(self._height_gen)
        sit = '안내' if tries == 0 else ('움직임' if why == 'shake' else '실패 후 다시')
        ln, q, b = self.L('키 재기', sit)
        def on(i, rt):
            if i == 1:
                self.log('키 재기 대신 보호자 나이 선택')
                return self.age_step()
            self.measure(tries)
        self.ask(ln, q, b, on, unknown=False, content=('height',), ctx=('height', tries))

    def measure(self, tries):
        self.phase = 'measuring'
        self.fx('blue')
        self.say(self.L('키 재기', '재는 중')[0], content=('height',), ctx=('measuring',))
        if isinstance(self.cam, VirtualCamera):
            self.cam.new_kid()
        n = int(self.c['height.frames'])
        st = dict(k=0, vals=[], whys={}, face=[], fh=None)
        want_face = bool(getattr(self.S, 'face', False)) and self.face is not None and self.face.ok

        def tick():
            f = self.cam.read() if self.cam_ok else None
            if f is None or self.meter.bg is None:
                st['whys']['nosrc'] = st['whys'].get('nosrc', 0) + 1
            else:
                self.height_live = self.to_surface(self.meter.prep(f), mirror=True, max_w=640)
                r = self.meter.detect(f)
                if r['ok']:
                    st['vals'].append(r['cm'])
                    st['by'] = st.get('by', 0) + (r.get('by') == 'hair')
                else:
                    st['whys'][r['why']] = st['whys'].get(r['why'], 0) + 1
                if want_face:                          # 얼굴 점 4개 사이 거리만 (영상은 버림)
                    fs = self.meter.prep(f)            # 키와 같은 1:1 화면에서
                    m = self.face.measure_px(fs, self.meter.zone)
                    if m:
                        st['face'].append(m)
                        st['fh'] = fs.shape[0]
            st['k'] += 1
            if st['k'] < n:
                return self.after(int(self.c['height.interval_ms']), tick)
            if st['whys'].get('nosrc', 0) > n // 2:
                return self.after_measure(dict(ok=False, why='nosrc'), tries)
            self._face_px = (st['face'], st['fh'])
            if st['vals']:
                self.log(f"머리 끝: 검은 머리카락으로 {st.get('by', 0)}/{len(st['vals'])}프레임 (나머지는 배경 차이)", 2)
            self.after_measure(self.meter.summarize(st['vals'], st['whys'], n), tries)
        self.after(300, tick)

    def height_tick(self, gen):
        """키 재기 안내 화면: 아이가 서는 동안 실제 영상을 계속 보여 줌 (재는 중에는 measure 가 바꿈)."""
        if self.phase != 'height_wait' or gen != self._height_gen:
            return
        f = self.cam.read() if self.cam_ok else None
        if f is not None:
            self.height_live = self.to_surface(self.meter.prep(f), mirror=True, max_w=640)
        self.after(80, lambda: self.height_tick(gen))

    def after_measure(self, r, tries):
        self.fx('off')
        WHY = {'none': '사람이 안 보임', 'tall': '머리가 화면 위로 벗어남', 'shake': '움직여서 값이 흔들림', 'nosrc': '카메라·배경 준비 안 됨'}
        max_tries = int(self.c['height.max_tries'])
        if not r['ok']:
            self.log(f"키 재기 실패: {WHY.get(r['why'], r['why'])}", 1)
            if r['why'] == 'tall':
                return self.adult_check()
            if r['why'] == 'nosrc':
                self.say(self.L('키 재기', '카메라 준비 안 됨')[0])
                return self.after(1500, self.age_step)
            if tries >= max_tries - 1:
                self.log(f'{max_tries}번 실패 → 보호자 나이 선택으로', 1)
                self.say(self.L('키 재기', '3번 실패')[0])
                return self.after(1500, self.age_step)
            return self.height_step(tries + 1, r['why'])
        h = r['cm']
        j = self.meter.judge(h)
        if j == 'adult':
            return self.adult_check(h)
        if j == 'small':
            self.log(f'키 {h:.0f}cm: 너무 작게 나옴 (앉았거나 일부만 보임)', 1)
            if tries >= max_tries - 1:                   # 다시 재도 작으면 그 키로 예측은 꼭 보여 줌
                return self.predict_show(h, r, save=False)
            return self.height_step(tries + 1, 'none')
        self.predict_show(h, r)

    def predict_show(self, h, r=None, save=True, line=None):
        """키(+얼굴)로 나이를 추정하고 '내가 생각한 너의 나이는 N세야!' 를 꼭 보여 준다.
        save=False: 어른·너무 작음처럼 믿기 어려운 키면 학습 자료로 저장하지 않음 (예측은 보여 줌)."""
        feats, method = self.face_features(h)
        est = self.age_model.predict(feats)
        self.S.age_feats, self.S.age_pred, self.S.age_method = feats, est, method
        self.S.L = min(3.0, max(1.0, est['level'])) if est.get('ok') else self.meter.level_of(h)
        self.sess['level_source'] = 'height'
        self.sess['start_band'] = self.E.lvl(self.S)
        fx = ' · '.join(f"{AM.FEAT_KO[k]} {feats[k]:.1f}cm" for k in AM.FEATURES if feats.get(k) is not None)
        pb = ' / '.join(f"{AM.BAND_KO[b]} {est['p_band'][b]:.0%}" for b in AM.BANDS) if est.get('ok') else '-'
        if r is not None:
            self.log(f"키 {h:.1f}cm (프레임 {r['n']}개 중앙값, 흔들림 {r['iqr']:.1f}cm) · {method}", 2)
        else:
            self.log(f"키 {h:.1f}cm (확인 화면 뒤 그대로 예측) · {method}", 2)
        self.log(f"측정: {fx} → 나이 약 {est.get('age', 0):.1f}살 [{pb}] → 시작 수준 {self.S.L:.2f}", 2)
        if self.S.L % 1:
            self.log('경계 근처 키라 두 수준 사이에서 시작 → 첫 대답들로 빨리 정해져요', 1)
        if not save:
            self.log('믿기 어려운 키라 이번 숫자는 학습 자료로 저장하지 않아요', 1)
        ln = line if line is not None else self.L('키 재기', '성공 큼' if h >= 140 else '성공 작음', 마리=max(3, round(h / 30)))[0]
        box = self.L('키 재기', '성공 보호자 상자', 수준=self.E.lvl(self.S))[0]
        self.phase = 'height_done'
        self.fx('flash', 'tap')
        self.age_predict_step(ln, box, save=save)

    def face_features(self, h):
        """키(cm) + 이번 측정에서 모은 얼굴 픽셀값 → {'height','face_w','ipd'} (cm), 측정 방법 설명."""
        feats = {'height': h, 'face_w': None, 'ipd': None}
        if not getattr(self.S, 'face', False):
            return feats, '키만 (얼굴 측정 동의 안 함)'
        if isinstance(self.cam, VirtualCamera):        # 가상 카메라: 기준 자료에서 그 키 또래 얼굴값을 뽑음
            from .face import virtual_face
            fw, ipd = virtual_face(self.meter.age_of(h) + self.rng.uniform(-0.7, 0.7), self.rng, self.age_model.ref)
            feats.update(face_w=fw, ipd=ipd)
            return feats, '가상 얼굴'
        if self.face is None or not self.face.ok:
            return feats, '키만 (' + (self.face.status if self.face else '얼굴 측정 꺼짐') + ')'
        from .face import px_to_cm_scale, summarize
        vals, fh = getattr(self, '_face_px', ([], None))
        sm = summarize(vals, px_to_cm_scale(self.meter.calib, fh, h - 10)) if fh else None
        if not sm:
            return feats, f'키만 (정면 얼굴이 {len(vals)}장뿐)'
        feats.update(face_w=sm['face_w'], ipd=sm['ipd'])
        return feats, (f"얼굴 {sm['n']}장 · 얼굴너비 {sm['px_fw']:.0f}px · 눈동자 {sm['px_ipd']:.0f}px "
                       f"(1px = {sm['cm_per_px']:.2f}cm)")

    def retrain_age(self, wait=False):
        """모인 진짜 자료 + 기준 가상 아이로 다시 학습 (몇 초 걸려서 뒤에서; 그동안은 이전 모델로 예측)."""
        samples = AM.load_samples(self.age_samples_path)

        def work():
            try:
                m = copy.copy(self.age_model)
                m.fit(samples)
                if getattr(m, 'dropped', None):
                    self.log('학습에서 뺀 자료: ' + ', '.join(f'{k} {v}개' for k, v in m.dropped.items()), 1)
                if hasattr(m, 'check'):
                    if getattr(m, 'base_mae', None) is None:
                        from .age_lr import AgeLR
                        dp = getattr(m, 'default_path', None)
                        m.base_mae = AgeLR(m.ref, json.load(open(dp, encoding='utf-8')), m.synth_path).synth_mae() if dp and os.path.exists(dp) else None
                    ok, why = m.check(m.base_mae)
                    if not ok:                       # 쏠린 모델은 저장하지 않고 이전 모델을 계속 씀
                        self.log(f'새로 학습한 나이 모델이 이상해서 안 써요: {why}', 1)
                        return
                m.save(self.age_params_path)
                self.age_model = m
                self.log('나이 모델 다시 학습 끝: ' + m.summary(), 2)
            except Exception as e:
                self.log(f'나이 모델 학습 실패: {e}', 1)
        self._retrain_thread = threading.Thread(target=work, daemon=True)
        self._retrain_thread.start()
        if wait:
            self._retrain_thread.join()

    def adult_check(self, h=None):
        self.log(f'키 {h:.0f}cm → 어른일 가능성' if h else '머리가 화면 위로 벗어남 → 어른일 가능성', 1)
        ln, q, b = self.L('키 재기', '어른 같음')
        def on(i, rt):
            if i == 0:
                if isinstance(self.cam, VirtualCamera) and self.cam.kid_h >= 158:
                    self.cam.kid_h = 124.0
                    self.log('가상 아이 키를 124cm로 바꿔서 다시 재요')
                self.height_step(0)
            else:                                        # 그대로 진행해도 잰 키로 예측 나이는 꼭 보여 줌
                hh = h if h else self.meter.cm_at(0.0)   # 화면 위로 벗어남 = 화면 맨 위 높이 이상
                self.predict_show(hh, None, save=False, line='')
        self.ask(ln, q, b, on, unknown=False, ctx=('adult',))

    # ---------------------------------------------------------------- 기념사진
    # ---------------------------------------------------------------- 사진: 거울 화면
    def live_surface(self):
        """지금 화면에 필요한 카메라 그림: 키 재기 = 실제 영상+기준선, 사진 찍기 = 거울(좌우 반전) 영상."""
        c = self.view.get('content')
        kind = c[0] if c else None
        if kind == 'stack':
            kinds = [x[0] for x in c[1]]
            kind = 'mirror' if 'mirror' in kinds else 'height' if 'height' in kinds else None
        if kind == 'height':
            face_pts = self.face.last_pts if (self.face is not None and self.phase == 'measuring') else None
            return height_surface(self.meter, live=self.height_live, face_pts=face_pts,
                                  show_head=True)
        if kind == 'mirror':
            return self.mirror_frame
        return None

    def mirror_tick(self, gen):
        """사진 찍는 동안 카메라 영상을 계속 읽어 거울 화면을 바꾼다 (메모리에만, 저장 안 함)."""
        if gen != self._mirror_gen:                   # 찍힌 사진·다 찍은 네컷을 잠깐 멈춰 보여 주는 중
            return
        if self.phase not in ('photo_ready', 'photo'):
            self.mirror_frame = None
            return
        f = self.cam.read() if self.cam_ok else None
        if f is not None:
            self.mirror_frame = self.framed_preview(f) if self.prev is not None else self.to_surface(f, mirror=True, max_w=640)
        self.after(100, lambda: self.mirror_tick(gen))

    @staticmethod
    def to_surface(f, mirror=True, max_w=None):
        arr = np.ascontiguousarray((f[:, ::-1] if mirror else f).swapaxes(0, 1))
        surf = pygame.surfarray.make_surface(arr)
        if max_w and surf.get_width() > max_w:
            k = max_w / surf.get_width()
            surf = pygame.transform.smoothscale(surf, (max_w, int(surf.get_height() * k)))
        return surf

    # 미리보기: 완성될 동물네컷을 처음부터 보여 주고, 지금 찍을 칸에 내 모습(배경은 프레임 색)을 실시간으로
    PREVIEW_H = 640

    def setup_preview(self, g):
        fr, boxes = self.frame_for(g)
        size = fr.get_size() if (fr is not None and boxes) else FR.SIZE
        cells = boxes or FR.CELLS
        k = self.PREVIEW_H / size[1]
        fr_s = pygame.transform.smoothscale(fr, (int(size[0] * k), self.PREVIEW_H)) if fr is not None else None
        if fr_s is not None and not boxes and fr.get_size() != size:
            fr_s = pygame.transform.smoothscale(fr, (int(size[0] * k), self.PREVIEW_H))
        boxes_s = [pygame.Rect(int(b.x * k), int(b.y * k), int(b.w * k), int(b.h * k)) for b in cells]
        cols = (FR.cell_colors(fr, boxes) if boxes else None) or POSE_BG
        self.prev = dict(fr=fr_s, boxes=boxes_s, cols=cols, done=[])

    def cutout_surface(self, f, k, max_w=None):
        """카메라 프레임 → 거울 방향 + 사람 밖은 k번째 칸 색 (사람을 못 찾으면 그대로)"""
        if max_w and f.shape[1] > max_w:
            st = int(np.ceil(f.shape[1] / max_w))
            f = np.ascontiguousarray(f[::st, ::st])
        a = self.person_alpha(f)
        rgb = np.ascontiguousarray(f[:, ::-1])
        if a is not None:
            from .segment import replace_bg
            cols = self.prev['cols'] if self.prev else POSE_BG
            rgb = replace_bg(rgb, a, cols[k % len(cols)])
        return pygame.surfarray.make_surface(np.ascontiguousarray(rgb.swapaxes(0, 1)))

    def framed_preview(self, f=None):
        """지금까지 찍은 칸 + (f 가 있으면) 지금 칸에 실시간 내 모습 → 프레임을 덮은 미리보기"""
        P = self.prev
        k = len(P['done'])
        photos = list(P['done'])
        if f is not None and k < len(P['boxes']):
            photos.append(self.cutout_surface(f, k, max_w=480))
        out = FR.compose(photos, P['fr'], P['cols'], P['boxes'])
        if k < len(P['boxes']) and f is not None:                 # 지금 찍을 칸 표시
            b = P['boxes'][k]
            on = (self.now // 400) % 2 == 0
            pygame.draw.rect(out, ACCENT if on else (255, 255, 255), b.inflate(6, 6), 4, border_radius=8)
        return out

    def photo_step(self, gi=None):
        """인생네컷 (동물을 맞힌 뒤 마지막): 처음부터 완성될 동물네컷을 보여 주고,
        동물 옆 칸에 내 모습을 실시간으로 넣어서 동물과 같이 포즈를 잡게 한다. 버튼을 누르면 4번 찍기."""
        if not self.cam_ok:
            return self._finale(gi)
        g = self.E.G[gi] if gi is not None else None
        self.phase = 'photo_ready'
        self._photo_gi = gi
        self.fourcut = None
        self.photos = []
        self.photo_alphas = []
        self.setup_preview(g)
        self.mirror_frame = None
        self._mirror_gen = getattr(self, '_mirror_gen', 0) + 1
        self.mirror_tick(self._mirror_gen)
        name = g.name if g else self.L('마무리', '비밀 동물')[0]
        ln, q, b = self.L('사진', '거울', 이름=name)
        self.mood('happy')
        def choose(i, rt):
            if i == 0:
                return self.photo_shoot()
            self._mirror_gen += 1
            self.mirror_frame = None
            self.prev = None
            self.photos = []
            self.photo_alphas = []
            self.S.photo = False
            self._finale(gi)
        self.ask(ln, q, [b[0], '사진 안 찍을래'], choose, unknown=False,
                 content=('mirror', None, None, '찰칵 4번!'), ctx=('photo_ready',))

    def photo_shoot(self):
        self.phase = 'photo'
        ln, q, _ = self.L('사진', '촬영')
        shots = []
        alphas = []
        n = len(POSES)
        gi = getattr(self, '_photo_gi', None)

        def shot(k):
            if k >= n:
                return done()
            seq = [3, 2, 1]
            label = f'{k + 1} / {n}'

            def count(j):
                if j < len(seq):
                    self.say(ln if (k == 0 and j == 0) else '', POSES[k], content=('mirror', seq[j], POSES[k], label),
                             ctx=('photo', k))
                    self.audio.play('tick')
                    return self.after(900, lambda: count(j + 1))
                f = self.cam.read()
                self.audio.play('shutter')
                self.fx('flash', 'tap')
                self.flash_until = self.now + 100
                if f is not None:
                    shots.append(self.to_surface(f, mirror=True))   # 거울 화면에 보이던 그대로 (인쇄용 원본)
                    alphas.append(self.person_alpha(f))              # 사람 부분 (배경 바꾸기용, 메모리만)
                    if self.prev is not None:
                        self.prev['done'].append(self.cutout_surface(f, k, max_w=480))
                        self.mirror_frame = self.framed_preview()
                    else:
                        self.mirror_frame = shots[-1]
                self.say('', POSES[k], content=('mirror', None, POSES[k], f'찰칵! {label}'), ctx=('photo_snap', k))
                self._mirror_gen += 1                                # 찍힌 사진을 잠깐 멈춰 보여 줌
                g = self._mirror_gen

                def resume():
                    self.mirror_tick(g)
                    shot(k + 1)
                self.after(900, resume)
            count(0)

        def done():
            self._mirror_gen += 1
            # 다 찍은 동물네컷을 잠깐 그대로 보여 주고 (빈 '카메라 준비 중' 화면이 끼지 않게) 마무리로
            self.mirror_frame = self.framed_preview() if (self.prev is not None and len(shots) == n) else None
            self.prev = None
            self.photos = shots                       # 메모리에만 보관 (디스크 저장 안 함)
            self.photo_alphas = alphas
            cut = sum(a is not None for a in alphas)
            if self.photo_alphas:
                self.log(f'사람 분리 {cut}/{len(alphas)}컷 → 배경을 프레임 색으로 바꿔요' if cut else '사람 분리 안 됨 → 사진 배경 그대로', 2 if cut else 1)
            self.log(f'포즈 사진 {len(shots)}컷 촬영 (메모리에만 보관)')
            self.phase = 'ready'
            self.last_input = self.now
            if len(shots) != n:
                self.photos = []
                self.photo_alphas = []
                self.ask('사진이 모두 찍히지 않았어. 다시 찍을 수 있어!', '어떻게 할까?', ['다시 찍기', '사진 없이 끝내기'],
                         lambda i, rt: self.photo_step(gi) if i == 0 else self._finale(gi), unknown=False, ctx=('photo_review',))
            else:
                def go():
                    self.mirror_frame = None
                    self._finale(gi)
                self.after(600, go)
        shot(0)

    # ---------------------------------------------------------------- 1단계
    def challenge(self):
        self.phase = 'challenge'
        self.fx('off')
        ln, q, b = self.L('도전', '동물 고르기')
        def on(i, rt):
            self.phase = 'game'
            self.say(self.L('도전', '시작 게임 모드' if self.mode == 'game' else '시작 평가 모드')[0], content=('think', '!'))
            self.after(1100, self.step)
        self.ask(ln, q, b, on, unknown=False, content=('think', '?'), ctx=('challenge',))

    def step(self):
        t = time.perf_counter()
        act = self.E.next_action(self.S)
        r = self.looplog.pending
        if r is not None and 'view_ms' not in r:
            r['engine_ms'] = r.get('engine_ms', 0.0) + (time.perf_counter() - t) * 1000
        self.gauge(act['p'])
        if act['type'] == 'summary':
            return self.summary(act['items'])
        if act['type'] == 'train_done':
            return self.train_pick()
        if act['type'] == 'guess':
            return self.guess(act['gi'], act['early'], act['last'])
        self.ask_q(act['q'], None, act['shown'], act['gain'])

    def yn_labels(self):
        return ['예', '아니요']

    def ask_q(self, q, reask_of=None, shown=None, gain=None):
        lead, self.pre_line = self.pre_line, ''
        text, mc_opts, v = self.E.text_for(q, self.S)            # 나이대별 말투 (학습으로 고름)
        kind = '예/아니요' if q.t == 'yn' else (f'자동 보기 {len(shown)}개' if q.t == 'dyn' else f'{len(q.opts)}지선다')
        vname = {1: '쉬운 말', 2: '보통 말', 3: '자세한 말'}[v]
        self.log(f"{'↻ 재질문' if reask_of is not None else 'Q' + str(self.S.q_count + 1)} [관찰 {q.rel}·{kind}·{vname}"
                 f"{f' · 정보량 {gain:.2f}' if gain else ''}] {text}")
        opts = self.yn_labels() if q.t == 'yn' else list(shown if q.t == 'dyn' else mc_opts)
        question = self.L('질문', '질문 형식', 질문=text)[1]

        def on(a, rt):
            t = time.perf_counter()
            prev = self.E.posterior(self.S)
            ev = self.E.record(self.S, q, a, rt, reask_of, shown, v)
            self._loop_row('answer', q=q, a=a, rt=rt, t=t)
            self.after_answer(ev, prev, q)
        self.mood('listen')
        self.ask(lead, question, opts, on, unknown=True, timed=True, content=('qno', self.S.q_count + 1, self.c['modes'][self.S.mode]['max_q']),
                 ctx=('q', q, tuple(shown) if shown else None))

    def after_answer(self, ev, prev, q):
        p = self.E.posterior(self.S)
        self.gauge(p)
        downs = sorted(((prev[i] - p[i], g.name) for i, g in enumerate(self.E.G) if prev[i] - p[i] > 0.05), reverse=True)[:3]
        if downs:
            self.log('확률 ↓ ' + ', '.join(f'{n} −{d*100:.0f}%p' for d, n in downs))
        if 'unknown' in ev:
            self.log(f"\"모르겠어요\" (연속 {ev['unknown']}) → 수준 −{self.c['unknown_level_down']} · 그 주제는 잠시 쉼", 1)
            if ev.get('level_down'):
                self.log('"모르겠어요" 2연속 → 수준 한 단계 ↓', 1)
                self.pre_line = self.L('질문', '모르겠어요 2번 연속')[0]
            else:
                self.pre_line = self.L('질문', '모르겠어요')[0]
            self.mood('think')
            return self.step()
        if ev.get('level_up'):
            self.pre_line = self.L('질문', '수준 올림')[0]
            self.log('빠르고 막힘없는 답 → 수준 ↑', 1)
        if 'invalidated' in ev:
            self.log(f"확인 결과 \"{self.E.QI[self.S.answers[ev['invalidated']].q].text}\" 답을 무효 처리", 1)
            self.pre_line = self.L('질문', '예/아니요 반응')[0]
            return self.step()
        if 'concept' in ev:
            self.log('확인해도 같은 답 → 그대로 믿음 (오개념 후보로 기록)', 1)
            self.pre_line = self.L('질문', '예/아니요 반응')[0]
            return self.step()
        if 'contradiction' in ev:
            c = ev['contradiction']
            self.fx('purple')
            self.after(1200, lambda: self.fx('off'))
            self.mood('surprised')
            if c.get('confirm') or c.get('reask') is None:
                self.log(f"⚠ 모순: 어떤 동물과도 맞지 않는 답 → \"{c['q'].text}\" 답이 맞는지 확인 (같은 질문 반복 안 함)", 1)
                return self.confirm_q(c['idx'])
            self.log(f"⚠ 모순: 어떤 동물과도 맞지 않는 답 → 의심 답 \"{c['q'].text}\" → \"{c['reask'].text}\"로 다른 말로 확인, 수준 ↓", 1)
            self.pre_line = self.L('질문', '모순 재질문')[0]
            return self.ask_q(c['reask'], c['idx'], c['shown'])
        if not self.pre_line:
            key = '선다형 반응' if q.t != 'yn' else '예/아니요 반응'
            if self.rng.random() < 0.25:
                try:
                    self.data.line('질문', '반응 기린')
                    key = '반응 기린'
                except Exception:
                    pass
            self.pre_line = self.L('질문', key)[0]
        self.step()

    def confirm_q(self, idx):
        """같은 질문을 또 묻지 않고, "아까 ○○라고 했지?"로 한 번만 확인한다."""
        r = self.S.answers[idx]
        q = self.E.QI[r.q]
        text = (getattr(q, 'texts', {}) or {}).get(r.v) or q.text
        if q.t == 'yn':
            ans = '예' if r.ans == 0 else '아니요'
        else:
            ol = (r.shown or (getattr(q, 'opts_lv', {}) or {}).get(r.v) or q.opts)
            ans = ol[r.ans] if 0 <= r.ans < len(ol) else '?'
        ln, qq, b = self.L('질문', '확인 질문', 질문=text.rstrip('?'), 답=ans)

        def on(i, rt):
            prev = self.E.posterior(self.S)
            ev = self.E.record_confirm(self.S, idx, i == 0, rt)
            self.after_answer(ev, prev, q)
        self.mood('surprised')
        self.ask(ln, qq, b, on, unknown=False, content=('think', '?'), ctx=('confirm', idx))

    def stmt(self, r):
        q = self.E.QI[r.q]
        a = ('예' if r.ans == 0 else '아니요') if q.t == 'yn' else (r.shown or q.opts)[r.ans]
        return f'{q.text} → {a}'

    def summary(self, items):
        self.log(f'요약 점검 ({self.S.q_count}번째 질문 뒤)', 1)
        ln, q, b = self.L('점검', '요약 점검')

        def on(i, rt):
            if i == 0:
                self.pre_line = self.L('점검', '다 맞음')[0]
                return self.step()
            ln2, q2, _ = self.L('점검', '틀린 것 고르기')
            def pick(j, rt2):
                if j < len(items):
                    self.E.invalidate(self.S, items[j])
                    self.log(f'요약 점검에서 "{self.E.QI[items[j].q].text}" 무효 처리', 1)
                self.pre_line = self.L('점검', '고친 뒤')[0]
                self.step()
            self.ask(ln2, q2, [self.E.QI[r.q].text.rstrip('?') for r in items], pick, unknown=True, ctx=('summary_pick', items))
        self.ask(ln, q, b, on, unknown=False, content=('chips', [self.stmt(r) for r in items]), ctx=('summary', items))

    def guess(self, gi, early, last):
        g = self.E.G[gi]
        p = self.E.posterior(self.S)
        self.log(f"{'일찍 찍어 보기' if early else '추측'}: {g.name} ({p[gi]*100:.0f}%)", 1)
        self.mood('drum')
        self.say(self.L('추측', '찍어 보기 전' if early else '추측 전')[0], content=('think', '?'))
        self.audio.play('drum')
        self.fx('alt')

        def show():
            ln, q, b = self.L('추측', '추측', 이름=g.name)
            def on(i, rt):
                self._loop_row('guess', a=i, rt=rt, outcome='correct' if i == 0 else 'wrong',
                               truth=g.name if i == 0 else '')
                if i == 0:
                    self.E.guess_result(self.S, gi, True, last)
                    self.log(f'1단계 성공: {g.name} ({self.S.q_count}문제)', 2)
                    self.sess['won'] = True
                    self.audio.play('correct')
                    self.fx('blink_blue', 'celebrate')
                    self.mood('win')
                    self.say(self.L('추측', '맞힘')[0], content=('animal', g))
                    return self.after(1400, lambda: self.won(gi))
                res = self.E.guess_result(self.S, gi, False, last)
                self.log(f'추측 실패 → {g.name} 제외', 1)
                self.audio.play('wrong')
                self.fx('blink_red', 'double')
                if res == 'lost':
                    return self.lost()
                self.pre_line = self.L('추측', '찍어 보기 틀림' if early else '틀림')[0]
                self.mood('sad')
                self.step()
            self.mood('happy')
            self.ask(ln, q, b, on, unknown=False, content=('animal', g), ctx=('guess', gi))
        self.after(1300, show)

    def pick_animal(self, order, first, on_pick, on_none, ctx='pick'):
        """동물 4마리씩 보여 주고 색 버튼으로 고르기. 회색 버튼 = 여기 없어 (다음 4마리)."""
        page = int(self.c.get('lost_page', 4))
        st = dict(k=0)

        def show():
            chunk = order[st['k']: st['k'] + page]
            if not chunk:
                return on_none()
            ln, q, _ = self.L(*first) if st['k'] == 0 else self.L('짐', '고르기 다음')
            names = [self.E.G[gi].name for gi in chunk]
            more = st['k'] + page < len(order)
            def on(i, rt):
                if i == UNKNOWN or i >= len(chunk):
                    st['k'] += page
                    return show()
                on_pick(chunk[i])
            if st['k']:
                self.mood('think')
            self.ask(ln, q, names, on, unknown=True, unknown_label=self.L('짐', '여기 없어')[0] if more else '목록에 없어',
                     content=('picker', [self.E.G[gi] for gi in chunk]), ctx=(ctx, tuple(chunk)))
        show()

    def lost(self):
        self.log('AI가 졌어요 → 아이에게 정답 배우기 (4마리씩 보여 주기)', 1)
        self.fx('red', 'long')
        order = [gi for gi in self.E.lost_order(self.S) if gi not in self.S.out]

        def pick(gi):
            g = self.E.G[gi]
            self.sess['lost_reveal'] = True
            self.fx('blink_blue', 'tap')
            self.mood('surprised')
            self.say(self.L('짐', '정답 알게 됨', 이름=g.name)[0], content=('animal', g))
            self.learn(gi)
            self.after(1600, lambda: self.offer_stage2(gi, False))

        def none():
            self.mood('dizzy')
            self.say(self.L('짐', '목록에 없음')[0])
            self.after(1600, lambda: self.finale(None))
        self.mood('sad')
        self.pick_animal(order, ('짐', '고르기'), pick, none, 'lost_pick')

    # ---------------------------------------------------------------- 학습 모드
    def train_pick(self):
        """학습 모드: 추측하지 않고 질문을 끝까지 한 뒤 아이가 정답을 고른다 → 학습 자료 한 판."""
        p = self.E.posterior(self.S)
        top = max(range(len(p)), key=lambda i: p[i])
        self.log(f'학습 모드: 질문 {self.S.q_count}개 끝 → 정답 고르기 (AI 1등 생각: {self.E.G[top].name} {p[top]*100:.0f}%)', 1)
        order = sorted(range(len(self.E.G)), key=lambda gi: -p[gi])

        def pick(gi):
            g = self.E.G[gi]
            self.sess['truth'] = g.name
            self.learn(gi)
            n = self.store.count_train() + 1
            ok = gi == top
            self.log(f"학습 자료 {n}판째: 정답 {g.name} / AI 1등 {self.E.G[top].name} ({'맞음' if ok else '틀림'})", 2)
            self.end_session()
            self.mood('win' if ok else 'happy')
            if ok:
                self.fx('blink_blue', 'celebrate')
            ln, q, b = self.L('학습', '저장 맞음' if ok else '저장 틀림', n=n, 이름=self.E.G[top].name)
            self.ask(ln, q, b, lambda i, rt: self.start(), unknown=False, content=('animal', g), ctx=('train_saved', gi))

        def none():
            self.log('학습 모드: 목록에 없는 동물 → 이 판은 학습에 안 씀', 1)
            self.end_session()
            self.start()
        self.mood('happy')
        self.pick_animal(order, ('학습', '정답 고르기'), pick, none, 'train_pick')

    def learn(self, gi):
        n = self.E.learn(self.S, gi)
        try:
            self.store.save_learn(self.E.learn_table)
        except Exception as e:
            self.log(f'학습 표 저장 실패: {e}', 1)
        self.log(f'학습: {self.E.G[gi].name} 게임의 답 {n}개를 확률표에 반영', 2)

    def won(self, gi):
        self.learn(gi)
        self.offer_stage2(gi, True)

    # ---------------------------------------------------------------- 2단계
    def offer_stage2(self, gi, won_game):
        g = self.E.G[gi]
        if self.mode != 'game' or len(g.species) <= 1:
            return self.stage2(gi, won_game)
        self.sess['truth'] = g.name
        self.phase = 'stage2'
        self.ask('동물 친구를 찾았어!', '보너스 퀴즈도 해 볼까?', ['응, 좋아!', '안 할래'],
                 lambda i, rt: self.stage2(gi, won_game) if i == 0 else self.skip_stage2(gi),
                 unknown=False, content=('animal', g), ctx=('bonus_offer',))

    def skip_stage2(self, gi):
        g = self.E.G[gi]
        self.sess['stage2'] = None
        self.ask('', '재미있는 사실!', ['다음'], lambda i, rt: self.note(gi), unknown=False,
                 content=('factcard', g, self.L('2단계', '재미있는 사실 제목')[0], g.fact), ctx=('fact',))

    def stage2(self, gi, won_game):
        g = self.E.G[gi]
        self.sess['truth'] = g.name
        self.phase = 'stage2'
        fact_t = self.L('2단계', '재미있는 사실 제목')[0]
        if len(g.species) == 1:
            ln, q, b = self.L('2단계', '종이 하나', 이름=g.name, 종=g.species[0])
            return self.ask(ln, q, b, lambda i, rt: self.note(gi), unknown=False,
                            content=('factcard', g, fact_t, g.fact), ctx=('fact',))
        self.log(f'2단계 시작: {g.name}의 종 {len(g.species)}개')
        self.audio.play('bonus')
        ans2 = []
        st = dict(n=0)

        def loop():
            p = self.E.sp2_post(g.name, ans2)
            self.gauge(p)
            c = self.E.sp2_choose(g.name, ans2, self.S.mode) if st['n'] < self.c['stage2_max_q'] and max(p) < self.c['stage2_stop'] else None
            if not c:
                return reveal(p)
            st['n'] += 1
            text, _v = self.E.text2_for(c, self.S.L)
            self.log(f'보너스 Q{st["n"]}: {text}')
            if st['n'] == 1:
                ln, q, _ = self.L('2단계', '보너스 시작', 이름=g.name, 질문=text)
            else:
                ln = self.L('질문', '예/아니요 반응')[0]
                q = self.L('2단계', '보너스 질문', 이름=g.name, 질문=text)[1]
            self.ask(ln, q, self.yn_labels(), lambda a, rt: (ans2.append((c.id, a)), loop()), unknown=True, ctx=('sp2q', gi, c))

        def reveal(p):
            order = sorted(range(len(g.species)), key=lambda i: -p[i])
            best = g.species[order[0]]
            shown = [g.species[i] for i in order[: int(self.c['stage2_show'])]]
            self.log(f'2단계 추측: {best} ({p[order[0]]*100:.0f}%)', 1)
            ln, q, _ = self.L('2단계', '공개', 이름=g.name, 종=best)

            def on(j, rt):
                if j == UNKNOWN:
                    l2 = self.L('2단계', '모름', 이름=g.name)
                elif shown[j] == best:
                    l2 = self.L('2단계', '맞음')
                    self.fx('blink_blue', 'celebrate')
                    self.mood('win')
                    self.sess['stage2'] = True
                    self.log('2단계 성공', 2)
                else:
                    l2 = self.L('2단계', '다름', 고른종=shown[j])
                    self.sess['stage2'] = False
                    self.log(f'2단계 실패: 정답 {shown[j]}', 1)
                self.ask(l2[0], '', l2[2], lambda i, rt: self.note(gi), unknown=False,
                         content=('factcard', g, fact_t, g.fact), ctx=('fact',))
            self.ask(ln, q, shown, on, unknown=True, content=('animal', g), ctx=('sp2reveal', gi, shown))
        loop()

    # ---------------------------------------------------------------- 오답노트 · 마무리
    def note(self, gi):
        g = self.E.G[gi]
        wrong = self.E.wrong_answers(self.S, gi)
        if not wrong:
            return self.finale(gi)
        lines = []
        for q, r in wrong:
            if q.t == 'dyn':
                lst = ', '.join(l for l in q.opts if l in q.sets[gi])
                lines.append(self.L('오답노트', '색·무늬', 이름=g.name, 질문=q.text, 목록=lst)[0])
            elif q.t == 'yn':
                if q.truth[gi][0] == 0:
                    lines.append(self.L('오답노트', '예인데 아니요', 이름=g.name, 현재형=present(q.text))[0])
                else:
                    lines.append(self.L('오답노트', '아니요인데 예', 이름=g.name, 질문=q.text)[0])
            else:
                lines.append(self.L('오답노트', '선다형', 질문=q.text, 정답=q.opts[q.truth[gi][0]])[0])
        self.log(f'오답노트 {len(lines)}개', 1)
        ln, q, b = self.L('오답노트', '안내')
        self.ask(ln, q, b, lambda i, rt: self.finale(gi), unknown=False,
                 content=('factcard', g, '새로 알게 된 사실' if self.mode == 'game' else self.L('오답노트', '제목')[0], '\n'.join(lines[:1] if self.mode == 'game' else lines), 'note'), ctx=('note', lines))

    def make_fourcut(self, g):
        ui = self.ui
        cw, ch, pad = 300, 225, 12
        n = len(POSES)
        W, H = cw + pad * 2, ch * n + pad * (n + 1) + 70
        surf = pygame.Surface((W, H))
        surf.fill((255, 255, 255))
        pygame.draw.rect(surf, ACCENT, surf.get_rect(), 5, border_radius=16)
        fnt = lambda size, bold=False: pygame.font.Font(ui.f.bold if bold else ui.f.reg, size) if ui.f.reg else pygame.font.SysFont('sans', size, bold)
        for k in range(n):
            x, y = pad, pad + k * (ch + pad)
            cell = pygame.Rect(x, y, cw, ch)
            pygame.draw.rect(surf, POSE_BG[k], cell, border_radius=10)
            if k < len(self.photos):
                ph = self.photos[k]
                pw, phh = ph.get_size()
                s = max(cw / pw, ch / phh)
                img = pygame.transform.smoothscale(ph, (int(pw * s), int(phh * s)))
                sub = pygame.Surface((cw, ch))
                sub.blit(img, ((cw - img.get_width()) // 2, (ch - img.get_height()) // 2))
                surf.blit(sub, cell)
            r = 46
            cx, cy = x + cw - r - 8, y + ch - r - 8
            pygame.draw.circle(surf, (233, 176, 122), (cx, cy), r)
            pygame.draw.circle(surf, (255, 255, 255), (cx, cy), r, 3)
            img = ui.animal_image(g.name) if g else None
            if img is not None:
                iw, ih = img.get_size()
                kk = (2 * r - 10) / max(iw, ih)
                im = pygame.transform.smoothscale(img, (int(iw * kk), int(ih * kk)))
                surf.blit(im, im.get_rect(center=(cx, cy)))
            else:
                t = fnt(20 if len(g.name if g else '?') <= 3 else 14, True).render(g.name if g else '?', True, (255, 255, 255))
                surf.blit(t, t.get_rect(center=(cx, cy)))
            lab = fnt(15, True).render(POSES[k], True, (90, 102, 112))
            bg = pygame.Rect(x + 6, y + 6, lab.get_width() + 12, lab.get_height() + 4)
            pygame.draw.rect(surf, (255, 255, 255), bg, border_radius=6)
            surf.blit(lab, (x + 12, y + 8))
        name = g.name if g else self.L('마무리', '비밀 동물')[0]
        t1 = fnt(24, True).render(self.L('마무리', '사진 제목', 이름=name)[0], True, INK)
        t2 = fnt(15).render(self.L('마무리', '사진 부제')[0], True, MUTED)
        surf.blit(t1, t1.get_rect(midtop=(W // 2, H - 66)))
        surf.blit(t2, t2.get_rect(midtop=(W // 2, H - 30)))
        return surf

    def frame_for(self, g):
        """assets/frames/{동물 이름}.png → default.png → 그 자리에서 그린 기본 프레임."""
        key = g.name if g else None
        if key not in self._frame_cache:
            fp = FR.frame_path(os.path.join(self.base, 'assets'), key)
            fr = FR.load_frame(fp)
            boxes = FR.layout(fp) if fr is not None else None
            if fr is None:
                name = key or self.L('마무리', '비밀 동물')[0]
                mascot = None
                mp = os.path.join(self.base, 'assets', 'giraffe', '_preview.png')
                try:
                    mascot = pygame.image.load(mp) if os.path.exists(mp) else None
                except Exception:
                    pass
                fr = FR.draw_frame(name, self.L('마무리', '사진 제목', 이름=name)[0], self.L('마무리', '사진 부제')[0],
                                   self.ui.f.bold, self.ui.f.reg, mascot, self.ui.animal_image(key) if key else None)
            self._frame_cache[key] = (fr, boxes)
        return self._frame_cache[key]

    def person_alpha(self, f):
        """사진 한 장에서 사람 부분 (거울 화면과 같은 방향, 0~1) 또는 None"""
        if getattr(self.args, 'no_cutout', False):
            return None
        from . import segment as SG
        a = self.seg.mask(f) if self.seg is not None else None
        if a is None:
            a = SG.mask_from_background(self.meter, f)
        return None if a is None else np.ascontiguousarray(a[:, ::-1])

    def make_framed(self, g):
        """네 컷 사진 + 맞힌 동물 프레임 → 인쇄용 한 장 (메모리에서만).
        사람을 찾은 사진은 배경을 그 칸의 프레임 배경색(동물 쪽 빈 배경과 같은 단색)으로 바꾼다."""
        fr, boxes = self.frame_for(g)
        cols = FR.cell_colors(fr, boxes) if boxes else None
        cols = cols or POSE_BG
        photos = []
        from .segment import replace_bg
        for k, ph in enumerate(self.photos):
            a = self.photo_alphas[k] if k < len(self.photo_alphas) else None
            if ph is None or a is None or a.shape != (ph.get_height(), ph.get_width()):
                photos.append(ph)
                continue
            rgb = pygame.surfarray.array3d(ph).swapaxes(0, 1)
            out = replace_bg(rgb, a, cols[k % len(cols)])
            photos.append(pygame.surfarray.make_surface(np.ascontiguousarray(out.swapaxes(0, 1))))
        return FR.compose(photos, fr, POSE_BG if not boxes else cols, boxes)

    def finale(self, gi):
        """동물을 다 맞힌 뒤: 사진 동의가 있으면 그 동물 프레임으로 인생네컷을 찍고 마무리."""
        S = self.S
        if S is not None and S.photo and self.cam_ok and not S.train and not self.photos:
            return self.photo_step(gi)
        self._finale(gi)

    def _finale(self, gi):
        self.phase = 'finale'
        g = self.E.G[gi] if gi is not None else None
        name = g.name if g else self.L('마무리', '비밀 동물')[0]
        has_photo = bool(self.S.photo and self.photos)
        parts = [self.L('마무리', '사진 있음' if has_photo else '사진 없음', 이름=name)[0]]
        if g:
            parts.append(self.L('마무리', '다시 찾아가기', 이름=name)[0])
        parts.append(self.L('마무리', '인사')[0])
        can_print = has_photo and self.printer.enabled
        b = list(self.L('마무리', '사진 있음')[2] if can_print else self.L('마무리', '사진 없음')[2])
        if has_photo and self.cam_ok:
            b.append('다시 찍기')
        q = self.L('마무리', '사진 있음')[1] if can_print else ''
        self.audio.play('finale')
        self.mood('happy')
        self.fx('alt', 'celebrate')
        self.after(3000, lambda: self.fx('off'))
        if has_photo:
            self.fourcut = self.make_framed(g)
            content = ('stack', [('fourcut',), ('hint', self.L('마무리', '안내 문구')[0])])
        else:
            content = ('animal', g) if g else ('think', '?')

        def on(i, rt):
            if has_photo and self.cam_ok and i == len(b) - 1:
                return self.photo_step(gi)
            if can_print and i == 0:
                return self.print_step(gi)
            self.again()
        self.ask(' '.join(parts), q, b, on, unknown=False, content=content, ctx=('finale', gi, can_print))

    def again(self):
        self.log('세션 종료 → 사진 삭제')
        self.end_session()
        self.start()

    # ---------------------------------------------------------------- 인쇄 (샤오미 포토 프린터)
    def print_step(self, gi):
        """[출력하기]를 눌렀을 때만: 프레임 사진을 탭 → Xiaomi Home 으로 보낸다."""
        self.phase = 'print'
        self.last_input = self.now
        self.say(self.L('인쇄', '보내는 중')[0], content=('stack', [('fourcut',)]), ctx=('printing',))
        self.log('[인쇄] 출력하기 누름 → ' + self.printer.ready()[1], 2)

        def done(ok, st, msg):
            self._main_q.append(lambda: self.after_print(gi, ok, st))
        if not self.printer.send(self.fourcut, done):
            self.log('[인쇄] 이미 보내는 중', 1)

    def after_print(self, gi, ok, st):
        if self.phase != 'print':
            return
        content = ('stack', [('fourcut',)])
        if st == 'saved':
            ln, q, b = self.L('인쇄', '저장만')
            return self.ask(ln, q, b, lambda i, rt: self.print_finish(), unknown=False, content=content, ctx=('print_saved',))
        if ok:
            ln, q, b = self.L('인쇄', '자동' if self.printer.auto else '앱 안내')

            def on(i, rt):
                if i == 1:                                   # 다시 보내기
                    self.printer.back_to_game()
                    return self.print_step(gi)
                self.print_finish()
            return self.ask(ln, q, b, on, unknown=False, content=content, ctx=('print_app', self.printer.auto))
        ln, q, b = self.L('인쇄', '실패')
        self.fx('blink_red')
        self.ask(ln, q, b, lambda i, rt: self.print_step(gi) if i == 0 else self.print_finish(), unknown=False,
                 content=content, ctx=('print_fail',))

    def print_finish(self):
        """탭을 게임 화면으로 되돌리고, 파이·탭의 임시 사진을 지운 뒤 끝."""
        threading.Thread(target=self.printer.finish, daemon=True).start()
        self.say(self.L('인쇄', '끝')[0], content=('stack', [('fourcut',)]), ctx=('print_done',))
        self.after(1800, self.again)

    def end_session(self):
        """사진을 지우고 세션 기록(개인정보 없는 항목만)을 남긴다."""
        self.photos = []
        self.photo_alphas = []
        self.fourcut = None
        self.prev = None
        self.mirror_frame = None
        self._mirror_gen += 1
        if self.printer._files:                      # 인쇄용 임시 사진이 남아 있으면 지우고 탭은 게임 화면으로
            threading.Thread(target=self.printer.finish, daemon=True).start()
        S = self.S
        if S is not None and S.answers:
            rec = dict(self.sess)
            rec.update(questions=S.q_count, guesses=S.guesses, reasks=S.reasks,
                       answers=[dict(q=r.q, a=r.ans, rt=round(r.rt, 1), reask=r.reask, valid=r.valid, confirm=r.confirm,
                                     shown=list(r.shown) if r.shown else None, v=r.v, band=r.band) for r in S.answers])
            try:
                self.store.log_session(rec)
            except Exception as e:
                self.log(f'세션 기록 실패: {e}', 1)
            self.looplog.flush()
            self.looplog.write(dict(event='session_end', q_no=S.q_count,
                                    outcome='won' if self.sess.get('won') else ('lost' if self.sess.get('truth') or S.guesses else 'quit'),
                                    truth=self.sess.get('truth', '')))
        self.S = None

    # ================================================================== 직원 화면
    def enter_staff(self):
        if self.staff is None:
            self.staff = dict(sel=0, saved_calib=list(self.meter.calib), msg='')
            self.buttons.set_leds([True] * 5)
            self.log('직원 보정 화면 열림', 1)

    def leave_staff(self, save: bool):
        if save:
            self.meter.save_calib()
            self.log('보정값 저장', 2)
        else:
            self.meter.calib = self.staff['saved_calib']
        self.staff = None
        self.end_session()
        self.start()

    def staff_press(self, i):
        st = self.staff
        if i == 0:
            st['sel'] = 1 - st['sel']
        elif i in (2, 3):
            if st['sel'] == 0:                                 # 보정표 전체 위/아래
                self.meter.shift(-0.003 if i == 2 else 0.003)
            else:                                              # 간격 넓히기/좁히기
                self.meter.stretch(1.005 if i == 2 else 1 / 1.005)
        elif i == 1:
            self.leave_staff(True)
        elif i == 4:
            self.capture_background()
            st['msg'] = '빈 배경 다시 저장함'

    def staff_info(self):
        f = self.cam.read() if self.cam_ok else None
        surf = None
        head = cm = None
        if f is not None:
            r = self.meter.detect(f)
            sq = self.meter.prep(f)                            # 키 재는 것과 같은 1:1 화면
            surf = pygame.surfarray.make_surface(np.ascontiguousarray(sq.swapaxes(0, 1)))
            if r.get('ok'):
                head, cm = r['y'], r['cm']
        kv = [('카메라', self.cam.name), ('버튼', self.buttons.status), ('빈 배경', '저장됨' if self.meter.bg is not None else '없음'),
              ('측정 영역', f'{self.meter.zone[0]:.2f} ~ {self.meter.zone[1]:.2f} (calib.json에서 바꿈)'),
              ('보정표', f'기준 사진(170cm·1:1) {len(self.meter.calib)}점 · 170cm @ {self.meter.y_at(170):.3f}, '
                        f'100cm @ {self.meter.y_at(100):.3f}, 50cm @ {self.meter.y_at(50):.3f}'),
              ('조정', '전체 위/아래' if self.staff['sel'] == 0 else '간격 넓히기/좁히기'),
              ('머리 끝 찾기', {'hair': '검은 머리카락', 'bg': '배경 차이 (검은 머리 안 보임)'}.get((self.meter.last or {}).get('by'), '-')),
              ('지금 잰 키', f'{cm:.1f}cm' if cm else '사람 없음'), ('메시지', self.staff.get('msg', ''))]
        return surf, dict(zone=self.meter.zone, floor=self.meter.y_at(0), calib=self.meter.calib, sel=self.staff['sel'],
                          head=head, cm=cm, kv=kv)

    # ================================================================== 그리기 · 실행
    def debug_info(self):
        S = self.S
        bars = []
        if S is not None:
            p = self.E.posterior(S)
            for gi in sorted(range(len(p)), key=lambda i: -p[i])[:8]:
                bars.append((self.E.G[gi].name, p[gi], 'out' if gi in S.out else False))
        kv = [('모드', {'game': '게임 (10문제)', 'eval': '평가 (20문제)', 'train': '학습 (추측 없이 끝까지 → 정답 고르기)'}[self.mode]),
              ('화면', self.phase)]
        if S is not None:
            kv += [('아이 수준', f'{self.E.lvl(S)}단계 ({S.L:.2f})'), ('질문 수', f"{S.q_count} / {self.c['modes'][S.mode]['max_q']}")]
        kv += [('학습한 게임', f"{self.E.learn_table.get('_games', 0)}판" + (' · learned.json 사용' if self.E.learned else '')), ('시작 수준', str(self.sess.get('level_source') or '-')),
               ('카메라', self.cam.name + (f" · {self.cam.status}" if hasattr(self.cam, 'status') else '')),
               ('버튼', self.buttons.status)]
        if self.tab is not None:
            kv.append(('탭 화면', f'{self.tab.clients}대 보는 중 · :{self.tab.port}'))
        if self.adb is not None:
            kv.append(('탭 USB', self.adb.status))
        kv.append(('소리', '🔇 음소거 (m 키로 켜기)' if self.muted else '🔊 켜짐 (m 키로 끄기)'))
        kv.append(('프린터', f"{self.printer.mode} · {self.printer.ready()[1] if self.printer.mode != 'xiaomi' else self.printer.state}"))
        kv.append(('나이 모델', self.age_model.summary()))
        est = getattr(self.S, 'age_pred', None) if self.S is not None else None
        if est and est.get('ok'):
            kv.append(('나이 추정', (f"예측 {self.S.pred_age}세 · " if getattr(self.S, 'pred_age', None) else '') + f"약 {est['age']:.1f}살 · " + ' / '.join(f"{AM.BAND_KO[b]} {est['p_band'][b]:.0%}" for b in AM.BANDS)))
        return dict(bars=bars, kv=kv, log=list(self.logs)[:18])

    def draw(self):
        if self.staff is not None:
            surf, info = self.staff_info()
            self.ui.staff(info, surf)
            return
        self.ui.t = self.now / 1000
        hs = self.live_surface()
        self.view['cam_led'] = self.phase in ('height_wait', 'measuring', 'photo_ready', 'photo')
        self.ui.draw(self.view, self.debug_info() if self.debug else None, hs, self.fourcut)
        if self.now < self.flash_until:
            fl = pygame.Surface(self.ui.screen.get_size())
            fl.fill((255, 255, 255))
            fl.set_alpha(75)
            self.ui.screen.blit(fl, (0, 0))

    def handle_event(self, e):
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:          # 화면의 ↩ 뒤로 버튼만 마우스로
            if self.ui.back_rect is not None and self.ui.back_rect.collidepoint(e.pos):
                self.go_back()
        elif e.type == pygame.KEYDOWN:
            k = e.key
            m = {pygame.K_1: 0, pygame.K_2: 1, pygame.K_3: 2, pygame.K_4: 3, pygame.K_0: 4, pygame.K_5: 4,
                 pygame.K_KP1: 0, pygame.K_KP2: 1, pygame.K_KP3: 2, pygame.K_KP4: 3, pygame.K_KP0: 4}
            if k in m:
                self.press(m[k])
            elif k == pygame.K_c:
                self.enter_staff()
            elif k == pygame.K_d:
                self.debug = not self.debug
            elif k in (pygame.K_BACKSPACE, pygame.K_LEFT):
                self.go_back()
            elif k == pygame.K_r:
                self.restart()
            elif k == pygame.K_m:
                self.set_mute(not self.muted)
            elif k == pygame.K_SPACE:
                self.replay_prompt()
            elif k == pygame.K_t:
                self.set_mode('game' if self.mode == 'train' else 'train')
            elif k == pygame.K_ESCAPE:
                if self.staff is not None:
                    self.leave_staff(False)
                else:
                    self.running = False

    def set_mode(self, mode):
        """t 키 / 직원 화면: 게임 ↔ 학습 모드 (지금 판은 기록하지 않고 새로 시작)"""
        self.mode = mode
        self.log(f"모드 바꿈 → {'학습 모드 (추측 없이 끝까지 묻고 정답 고르기)' if mode == 'train' else '게임 모드'}", 1)
        self.S = None
        self.gen += 1
        self.start()

    def poll_hw(self):
        for kind, i in self.buttons.poll():
            if kind == 'press':
                if self.now - self._last_hw_press >= 250:
                    self._last_hw_press = self.now
                    self._t_press = getattr(self.buttons, 'edge_t', {}).get(i)
                    self.press(i)
            elif kind == 'back':                       # 실물 뒤로가기 버튼 (GPIO9 = 핀 21)
                if self.staff is None and self.now - self._last_hw_press >= 250:
                    self._last_hw_press = self.now
                    self.last_input = self.now
                    self.go_back()
            elif kind == 'staff':
                self.enter_staff()
            elif kind == 'touch' and self.tft is not None and self.staff is None:
                for r, k in self.tft.option_rects:
                    if r.inflate(6, 6).collidepoint(i):
                        self.press(k)
                        break

    def tft_update(self, force=False):
        """TFT 화면이 바뀌었으면 다시 그려서 보낸다 (바뀐 줄만 전송됨)."""
        if self.tft is None:
            return
        v = self.view
        c = v.get('content')
        live = c is not None and c[0] in ('height', 'mirror')
        sig = (id(v), v.get('lines'), v.get('question'), tuple(v.get('options') or ()), v.get('unknown'),
               round(v.get('gauge') or 0, 1), self.staff is not None, self.now < self.flash_until,
               (self.now // 300) if live else 0, id(self.fourcut))
        if not force and sig == self._tft_sig:
            return
        if not force and self.now - self._tft_t < 100:
            return
        self._tft_sig, self._tft_t = sig, self.now
        from .tft import surface_to_frame
        if self.staff is not None:
            surf = self.tft.render(v, message='직원 설정 중이에요. 잠시만 기다려 주세요!')
        else:
            hs = self.live_surface()
            surf = self.tft.render(v, hs, self.fourcut)
            if self.now < self.flash_until:
                fl = pygame.Surface(surf.get_size()); fl.fill((255,255,255)); fl.set_alpha(75); surf.blit(fl,(0,0))
        self.buttons.post(surface_to_frame(surf, self.tft.raw_rects))

    def tab_update(self):
        """갤럭시탭 크롬으로 아이 화면 보내기 (직원용 AI 속마음은 보내지 않음)."""
        if self.tab is None or not self.tab.due():
            return
        surf = self.tab.surface
        if self.staff is not None:                    # 직원 보정 화면도 탭에 (라즈베리파이에 모니터가 없을 때)
            fsurf, info = self.staff_info()
            self.tab_ui.option_rects = []
            self.tab_ui.staff(info, fsurf)
        else:
            hs = self.live_surface()
            self.tab_ui.t = self.now / 1000
            self.tab_ui.draw(self.view, None, hs, self.fourcut)
            if self.now < self.flash_until:
                fl = pygame.Surface(surf.get_size()); fl.fill((255,255,255)); fl.set_alpha(75); surf.blit(fl,(0,0))
        self.tab.publish(surf)
        self.looplog.published()

    def replay_prompt(self):
        if self.staff is None and self.waiting and not self.muted:
            self.audio.say([x for x in (self.view.get('lines'), self.view.get('question')) if x])
            self.last_input = self.now

    def run_commands(self):
        """탭(🔊 버튼)·직원 화면에서 온 명령."""
        while self.tab is not None and self.tab.commands:
            cmd, arg = self.tab.commands.pop(0)
            if cmd == 'mode' and arg != self.mode:
                self.set_mode(arg)
            elif cmd == 'undo':
                self.go_back()
            elif cmd == 'restart':
                self.restart()
            elif cmd == 'mute':
                self.set_mute(arg, from_tab=True)
            elif cmd == 'back':
                self.go_back()
            elif cmd == 'repeat':
                self.replay_prompt()

    def run(self):
        clock = pygame.time.Clock()
        while self.running:
            dt = clock.tick(30)
            for e in pygame.event.get():
                self.handle_event(e)
            self.poll_hw()
            self.run_commands()
            self.advance(dt)
            staff_due = self.tab is not None and self.tab.due(staff=True)
            if not getattr(self.args, 'headless', False) or staff_due:   # 모니터 없으면 직원 화면 볼 때만 그림 (CPU 아끼기)
                self.draw()
            self.tft_update()
            self.tab_update()
            if staff_due:                                                 # http://<파이 IP>:8765/staff
                self.tab.publish(self.ui.screen, staff=True)
            pygame.display.flip()
        self.buttons.close()
        self.cam.close()
        if self.tab is not None:
            self.tab.close()
        if self.adb is not None:
            self.adb.close()
