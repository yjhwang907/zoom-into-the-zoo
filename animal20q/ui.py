"""pygame 화면 그리기. 상태는 app.py가 갖고, 여기서는 그리기만 한다."""
from __future__ import annotations

import math
import os
import random

import numpy as np
import pygame

INK = (28, 40, 48)
MUTED = (106, 119, 128)
CREAM = (255, 250, 245)
FRAME = (45, 51, 56)
ACCENT = (196, 83, 45)
SOFT = (252, 239, 232)
BTN = [(35, 111, 70), (169, 51, 45), (244, 192, 66), (39, 86, 157), (78, 91, 103)]   # 초록 빨강 노랑 파랑 회색
BOX = {'guard': (238, 243, 248), 'note': (255, 244, 230), 'fact': (234, 244, 238), 'train': (236, 246, 255)}
CARD_COLORS = [(233, 176, 122), (143, 188, 143), (135, 170, 214), (230, 160, 170), (200, 180, 120), (170, 150, 200)]

FONT_CANDIDATES = [
    '/usr/share/fonts/opentype/noto/NotoSansCJK-{w}.ttc',
    '/usr/share/fonts/noto-cjk/NotoSansCJK-{w}.ttc',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-{w}.ttc',
    '/usr/share/fonts/truetype/nanum/NanumGothic{n}.ttf',
    'C:/Windows/Fonts/malgun{b}.ttf',                 # 윈도우: 맑은 고딕
    '/System/Library/Fonts/AppleSDGothicNeo.ttc',     # macOS
]


def find_font(bold=False):
    for c in FONT_CANDIDATES:
        p = c.format(w='Bold' if bold else 'Regular', n='Bold' if bold else '', b='bd' if bold else '')
        if os.path.exists(p):
            return p
    return None


class Fonts:
    def __init__(self, scale: float):
        self.scale = scale
        self.reg = find_font(False)
        self.bold = find_font(True) or self.reg
        self.cache = {}

    def get(self, size, bold=False):
        size = max(8, int(size * self.scale))
        key = (size, bold)
        if key not in self.cache:
            path = self.bold if bold else self.reg
            self.cache[key] = pygame.font.Font(path, size) if path else pygame.font.SysFont('notosanscjkkr,nanumgothic,sans', size, bold=bold)
        return self.cache[key]


def wrap(font, text: str, width: int) -> list[str]:
    """띄어쓰기 단위로 줄바꿈 (단어가 너무 길면 글자 단위)."""
    out = []
    for para in str(text).split('\n'):
        line = ''
        for word in para.split(' '):
            cand = (line + ' ' + word) if line else word
            if font.size(cand)[0] <= width:
                line = cand
                continue
            if line:
                out.append(line)
            line = ''
            for ch in word:
                if font.size(line + ch)[0] > width and line:
                    out.append(line)
                    line = ch
                else:
                    line += ch
        out.append(line)
    return out


def rrect(surf, color, rect, r, width=0):
    pygame.draw.rect(surf, color, rect, width, border_radius=int(r))


class UI:
    def __init__(self, screen: pygame.Surface, asset_dir: str):
        self.screen = screen
        self.W, self.H = screen.get_size()
        self.s = min(self.W / 1024, self.H / 600)
        self.f = Fonts(self.s)
        self.asset_dir = asset_dir
        self.img_cache = {}
        self.option_rects = []          # (rect, 버튼 번호) - 터치용
        self.show_back = True           # 왼쪽 위 ↩ 뒤로 버튼 (탭 화면은 탭 페이지가 따로 그림)
        self.back_rect = None
        from .giraffe import Giraffe
        self.giraffe = Giraffe(asset_dir)
        self.t = 0.0                    # 초 (app이 매번 넣어 줌) → 움직임
        self._last_t = 0.0
        self._vid = None
        self._vt0 = 0.0
        self._neck = 0.0
        self._bg = None
        self._clouds = []
        self._wrap_cache = {}
        self.particles = []
        self.press_fx = None
        self.typewriter = False

    def S(self, v):
        return int(v * self.s)

    # ------------------------------------------------------------------ 기본 그림
    def text(self, txt, pos, size=20, color=INK, bold=False, center=False, right=False):
        f = self.f.get(size, bold)
        img = f.render(str(txt), True, color)
        r = img.get_rect()
        if center:
            r.center = pos
        elif right:
            r.topright = pos
        else:
            r.topleft = pos
        self.screen.blit(img, r)
        return r

    def para(self, txt, rect, size=20, color=INK, bold=False, line_gap=1.35, center=False):
        f = self.f.get(size, bold)
        y = rect.top
        lh = int(f.get_linesize() * line_gap / 1.2)
        for ln in wrap(f, txt, rect.width):
            img = f.render(ln, True, color)
            x = rect.centerx - img.get_width() // 2 if center else rect.left
            self.screen.blit(img, (x, y))
            y += lh
        return y

    def para_height(self, txt, width, size=20, bold=False, line_gap=1.35):
        f = self.f.get(size, bold)
        return len(wrap(f, txt, width)) * int(f.get_linesize() * line_gap / 1.2)

    def avatar(self, x, y, size):
        """작은 기린 얼굴 (옛 탐정 아바타 자리)."""
        self.giraffe.draw(self.screen, int(x + size / 2), int(y), int(size), self.t, 'idle')

    # 아이용 그림 (assets/emoji/*.png, Noto Color Emoji 로 미리 그려 둔 것 — 파이에 이모지 글꼴이 없어도 보임)
    EMO_CACHE: dict = {}

    def emoji(self, name, px):
        key = (name, int(px))
        if key not in self.EMO_CACHE:
            img = None
            p = os.path.join(self.asset_dir, 'emoji', f'{name}.png')
            if os.path.exists(p):
                img = pygame.image.load(p)
                if pygame.display.get_surface() is not None:
                    img = img.convert_alpha()
                w, h = img.get_size()
                k = px / max(w, h)
                img = pygame.transform.smoothscale(img, (max(1, int(w * k)), max(1, int(h * k))))
            self.EMO_CACHE[key] = img
        return self.EMO_CACHE[key]

    def blit_emoji(self, name, center, px, angle=0.0):
        img = self.emoji(name, px)
        if img is None:
            return False
        if angle:
            img = pygame.transform.rotozoom(img, angle, 1.0)
        self.screen.blit(img, img.get_rect(center=(int(center[0]), int(center[1]))))
        return True

    # 아이가 모를 수 있는 낱말 → 그림 + 쉬운 설명 (질문 화면 아래에 보여 줌)
    GLOSSARY = [('깃털', 'feather', '새 몸을 덮은 깃털'), ('비늘', 'scale', '물고기·뱀처럼 반짝이는 비늘'),
                ('껍데기', 'shell', '거북 등처럼 딱딱한 껍데기'), ('맨살', 'skin', '털이 없어서 피부가 그대로 보여'),
                ('털', 'fur', '곰처럼 몸을 덮은 털')]
    # 버튼에 보이는 말을 아이 말로 (답 번호는 그대로)
    SHOW_LABEL = {'분홍색(맨살)': '분홍 피부', '비늘·딱딱한 껍데기': '비늘·껍데기', '노란색·황금색': '노랑·황금색',
                  '주황색·빨간색': '주황·빨강'}

    def animal_image(self, name):
        if name not in self.img_cache:
            from .paths import find
            p = find(os.path.join(self.asset_dir, 'animals'), f'{name}.png')   # 맥에서 옮긴 한글 이름(NFD)도
            img = pygame.image.load(p) if p else None
            if img is not None and pygame.display.get_surface() is not None:
                img = img.convert_alpha()
            self.img_cache[name] = img
        return self.img_cache[name]

    def animal_card(self, group, center, size):
        img = self.animal_image(group.name) if group else None
        r = pygame.Rect(0, 0, size, size)
        r.center = center
        if img is not None:
            iw, ih = img.get_size()
            k = size / max(iw, ih)
            im = pygame.transform.smoothscale(img, (int(iw * k), int(ih * k)))
            self.screen.blit(im, im.get_rect(center=center))
            return
        col = CARD_COLORS[(group.idx if group else 0) % len(CARD_COLORS)]
        pygame.draw.circle(self.screen, col, center, size // 2)
        pygame.draw.circle(self.screen, (255, 255, 255), center, size // 2, max(2, self.S(4)))
        name = group.name if group else '?'
        sz = 44 if len(name) <= 3 else 34 if len(name) <= 5 else 26
        self.text(name, center, sz * size / max(1, self.S(200)), (255, 255, 255), True, center=True)

    # ------------------------------------------------------------------ 효과 (app이 부름)
    def pressed(self, i: int):
        """버튼을 누른 순간: 그 버튼 자리에서 반짝이가 톡 터짐."""
        for r, k in self.option_rects:
            if k == i:
                col = BTN[i] if i < len(BTN) else BTN[4]
                self.press_fx = (r.copy(), col, self.t)
                for _ in range(18):
                    a = random.uniform(0, math.tau)
                    sp = random.uniform(120, 360) * self.s
                    self.particles.append([r.centerx, r.centery, math.cos(a) * sp, math.sin(a) * sp - 120 * self.s,
                                           random.choice((col, (255, 255, 255), (255, 214, 102))), 0.7, 'dot'])
                break

    def confetti(self, n=140):
        cols = [(255, 99, 99), (255, 196, 61), (91, 192, 120), (76, 150, 232), (196, 120, 230), (255, 255, 255)]
        for _ in range(n):
            self.particles.append([random.uniform(0, self.W), random.uniform(-self.H * 0.3, -10),
                                   random.uniform(-60, 60) * self.s, random.uniform(80, 260) * self.s,
                                   random.choice(cols), random.uniform(2.2, 3.6), random.choice(('rect', 'rect', 'dot', 'star'))])

    def sparkle(self, center, n=24, col=(255, 214, 102)):
        for _ in range(n):
            a = random.uniform(0, math.tau)
            sp = random.uniform(60, 240) * self.s
            self.particles.append([center[0], center[1], math.cos(a) * sp, math.sin(a) * sp, col, 0.9, 'star'])

    # ------------------------------------------------------------------ 배경 (공원 + 사바나)
    def background(self):
        key = (self.W, self.H)
        if self._bg is None or self._bg[0] != key:
            W, H = self.W, self.H
            bg = pygame.Surface((W, H))
            top, mid = np.array((150, 214, 250)), np.array((255, 244, 214))
            hz = int(H * 0.78)
            for y in range(H):
                f = min(1.0, y / hz)
                pygame.draw.line(bg, tuple(int(v) for v in top * (1 - f) + mid * f), (0, y), (W, y))
            # 먼 언덕 + 아카시아 나무
            far = [(0, int(H * 0.80))] + [(x, int(H * (0.78 + 0.025 * math.sin(x / W * 5.5 + 1)))) for x in range(0, W + 20, 20)] + [(W, H), (0, H)]
            pygame.draw.polygon(bg, (176, 214, 134), far)
            for tx, sc in ((0.62, 1.0), (0.83, 0.75), (0.95, 0.9)):
                x, y = int(W * tx), int(H * (0.79 + 0.025 * math.sin(tx * 5.5 + 1)))
                h = self.S(46 * sc)
                pygame.draw.line(bg, (122, 96, 66), (x, y), (x, y - h), max(2, self.S(4 * sc)))
                pygame.draw.ellipse(bg, (126, 170, 92), pygame.Rect(x - self.S(38 * sc), y - h - self.S(14 * sc), self.S(76 * sc), self.S(22 * sc)))
            near = [(0, int(H * 0.88))] + [(x, int(H * (0.86 + 0.02 * math.sin(x / W * 4 + 2.4)))) for x in range(0, W + 20, 20)] + [(W, H), (0, H)]
            pygame.draw.polygon(bg, (132, 196, 96), near)
            rng = random.Random(3)
            for _ in range(int(W / 18)):                # 풀잎
                x = rng.uniform(0, W)
                y = rng.uniform(H * 0.9, H)
                for d in (-1, 0, 1):
                    pygame.draw.line(bg, (104, 170, 74), (x, y), (x + d * self.S(5), y - self.S(10 + 4 * (d == 0))), max(1, self.S(2)))
            for _ in range(6):                         # 꽃
                x, y = rng.uniform(W * 0.3, W), rng.uniform(H * 0.92, H * 0.99)
                col = rng.choice(((255, 255, 255), (255, 214, 102), (255, 160, 180)))
                for k in range(5):
                    a = k * math.tau / 5
                    pygame.draw.circle(bg, col, (int(x + math.cos(a) * self.S(4)), int(y + math.sin(a) * self.S(4))), self.S(3))
                pygame.draw.circle(bg, (240, 150, 40), (int(x), int(y)), self.S(2))
            self._bg = (key, bg)
            self._clouds = []
            for i in range(4):
                w = self.S(rng.uniform(110, 180))
                c = pygame.Surface((w, w // 2), pygame.SRCALPHA)
                for j in range(5):
                    r = int(w * rng.uniform(0.14, 0.22))
                    pygame.draw.circle(c, (255, 255, 255, 235), (int(w * (0.2 + 0.15 * j)), int(w * 0.32 + rng.uniform(-r * 0.3, r * 0.2))), r)
                pygame.draw.rect(c, (255, 255, 255, 235), pygame.Rect(int(w * 0.18), int(w * 0.3), int(w * 0.66), int(w * 0.16)), border_radius=int(w * 0.08))
                self._clouds.append((c, rng.uniform(0, W), rng.uniform(H * 0.03, H * 0.35), rng.uniform(6, 14)))
        self.screen.blit(self._bg[1], (0, 0))
        for c, x0, y, v in self._clouds:
            x = (x0 + self.t * v * self.s) % (self.W + c.get_width()) - c.get_width()
            self.screen.blit(c, (int(x), int(y)))

    # ------------------------------------------------------------------ 글자 캐시
    def _wrap(self, txt, width, size, bold):
        key = (txt, width, size, bold)
        if key not in self._wrap_cache:
            if len(self._wrap_cache) > 300:
                self._wrap_cache.clear()
            self._wrap_cache[key] = wrap(self.f.get(size, bold), txt, width)
        return self._wrap_cache[key]

    def _para_tw(self, txt, rect, size, color, bold, nchars, line_gap=1.3, shadow=None):
        """타자기처럼 nchars 글자까지만 그린다. 반환: 다음 y"""
        f = self.f.get(size, bold)
        lh = int(f.get_linesize() * line_gap / 1.2)
        y = rect.top
        left = nchars
        for ln in self._wrap(txt, rect.width, size, bold):
            if left <= 0:
                break
            part = ln[:left]
            left -= len(ln) + 1
            if shadow:
                self.screen.blit(f.render(part, True, shadow), (rect.left + self.S(2), y + self.S(2)))
            self.screen.blit(f.render(part, True, color), (rect.left, y))
            y += lh
        return y

    def _para_h(self, txt, width, size, bold, line_gap=1.3):
        f = self.f.get(size, bold)
        return len(self._wrap(txt, width, size, bold)) * int(f.get_linesize() * line_gap / 1.2)

    # ------------------------------------------------------------------ 한 화면
    def draw(self, view: dict, debug: dict | None = None, height_surface=None, fourcut=None):
        sc = self.screen
        dt = max(0.0, min(0.2, self.t - self._last_t))
        self._last_t = self.t
        if self._vid != id(view):                       # 새 화면: 타자기·등장 효과 다시 시작
            self._vid = id(view)
            self._vt0 = self.t
        age = self.t - self._vt0
        self.background()

        lines = view.get('lines', '') or ''
        q = view.get('question', '') or ''
        self._cur_q = q
        opts = view.get('options', [])
        unknown = view.get('unknown', False)
        n_typed = int(age * 34) if self.typewriter else 10 ** 6
        typing = n_typed < len(lines)
        talk_for = (len(lines) + len(q)) / 9.0          # 녹음 목소리(1.2배속) 빠르기와 비슷하게
        talking = age < talk_for and bool(lines or q)

        # ---- 기린 (왼쪽, 확신할수록 목이 길어짐)
        g = view.get('gauge')
        target = 0.0 if g is None else max(0.0, min(1.0, (g - 0.12) / 0.78))
        self._neck += (target - self._neck) * min(1.0, dt * 3.0)
        col_w = self.S(290)
        head_h = self.S(220)
        head_top = int(self.H * 0.40 - self._neck * self.S(150))
        mood = view.get('mood') or ('think' if (view.get('content') or ('',))[0] in ('think',) and not talking else 'idle')
        self.giraffe.draw(sc, col_w // 2, head_top, head_h, self.t, mood, talking, self._neck, self.H + self.S(10))
        if mood == 'think':                              # 생각 거품
            for k in range(3):
                ph = (self.t * 1.2 + k * 0.33) % 1.0
                x = col_w // 2 + self.S(80 + k * 22)
                y = head_top - self.S(10 + k * 22) - int(ph * self.S(8))
                pygame.draw.circle(sc, (255, 255, 255), (x, y), self.S(6 + k * 4))
            self.text('?', (col_w // 2 + self.S(150), head_top - self.S(78) + int(math.sin(self.t * 4) * self.S(4))), 40, ACCENT, True, center=True)

        # 공통 레이아웃: 핵심 질문은 즉시 보이고, 보조 설명과 답변 영역을 분리한다.
        bx = col_w + self.S(4)
        bw = self.W - bx - self.S(24)
        tw = bw - self.S(44)
        content = view.get('content')
        kind = (content or ('',))[0]
        ctx = view.get('screen', '')
        is_start = ctx == 'start'
        bar_h = self.S(112) if (opts or unknown) else 0
        bar = pygame.Rect(bx, self.H - bar_h - self.S(16), bw, bar_h)
        bottom = bar.top - self.S(10) if bar_h else self.H - self.S(20)
        # 보호자 안내·사진 등 내용이 긴 화면에는 본문 공간을 우선 확보한다.
        reserve = {'box': 235 if ctx == 'guardian' else 160, 'stack': 180,
                   'height': 175, 'mirror': 185, 'animal': 180, 'picker': 155,
                   'chips': 180, 'qno': 175, 'think': 110, 'factcard': 210}.get(kind, 0)
        # 화면 문구 바꾸기는 app.screen_text 에서 (화면 글자와 기린 목소리가 같은 문장이 되게)
        if not q and lines and kind not in ('box', 'stack', 'chips') and not (kind == 'factcard' and len(content) > 4):
            q, lines = lines, ''
        y0 = self.S(58)  # 갤탭의 음소거/뒤로가기 오버레이와 분리
        ls = 21 if ctx != 'guardian' else 18
        qs = 52 if is_start else 45 if ctx in ('age_pred','challenge','guess') else 40 if q else 28
        max_h = max(self.S(82), bottom - y0 - self.S(reserve))
        def need():
            return self.S(26) + (self._para_h(lines, tw, ls, False, 1.08) if lines else 0) + (self._para_h(q, tw, qs, True, 1.10) + self.S(7) if q else 0)
        while need() > max_h and (qs > 22 or ls > 15):
            if qs > 22: qs -= 2
            if ls > 15: ls -= 1
        h = max(self.S(88), need())
        if is_start:
            h = max(h, self.S(245))
            y0 = max(y0, self.S(100))
        brect = pygame.Rect(bx, y0, bw, h)
        rrect(sc, (196, 214, 222), brect.move(0, self.S(4)), self.S(24))
        rrect(sc, (255, 253, 247), brect, self.S(24))
        rrect(sc, (224, 190, 105), brect, self.S(24), max(2, self.S(2)))
        ty = brect.centery
        pygame.draw.polygon(sc, (255, 253, 247), [(bx+2, ty-self.S(15)), (bx-self.S(24), ty+self.S(9)), (bx+2,ty+self.S(15))])
        inner = pygame.Rect(bx + self.S(22), brect.top+self.S(12), tw, h-self.S(24))
        yy = inner.top
        if is_start:
            yy += max(0, (h-need())//2)
        if lines:
            yy = self.para(lines, pygame.Rect(inner.x, yy, tw, h), ls, (67, 82, 76), line_gap=1.08, center=is_start)
        if q:
            self.para(q, pygame.Rect(inner.x, yy+self.S(6), tw, h), qs, INK, True, line_gap=1.10, center=is_start)

        # 동일한 크기, 물리 버튼 순서 유지. 회색 버튼도 다른 보기와 같은 면적을 가진다.
        self.option_rects = []
        if bar_h:
            choices = [(i, lab) for i, lab in enumerate(opts)]
            if unknown: choices.append((4, view.get('unknown_label') or '모르겠어요'))
            n = len(choices)
            gap = self.S(10)
            cw = min(self.S(380 if n == 1 else 265), (bar.width - gap*(n-1))//n)
            x = bar.centerx - (cw*n + gap*(n-1))//2
            for i, lab in choices:
                r = pygame.Rect(x, bar.top, cw, bar_h-self.S(5))
                shown = '게임 시작!' if is_start and i == 0 else lab
                self._candy(r, BTN[i], shown, 32 if n <= 2 else 25, visual=kind == 'qno')
                self.option_rects.append((r, i))
                x += cw+gap

        top = brect.bottom + self.S(10)
        stage = pygame.Rect(bx + self.S(10), top, bw - self.S(20), max(1, bottom-top))
        if not is_start and stage.height > self.S(12):
            old_clip = sc.get_clip()
            sc.set_clip(stage.clip(old_clip))
            self.content(content, stage, height_surface, fourcut)
            sc.set_clip(old_clip)
        self.layout_debug = {'header': brect.copy(), 'stage': stage.copy(), 'buttons': [r.copy() for r,_ in self.option_rects], 'header_text_fits': need() <= h}

        # ---- 누른 버튼 물결 + 반짝이·색종이
        if self.press_fx and self.t - self.press_fx[2] < 0.35:
            r, col, t0 = self.press_fx
            k = (self.t - t0) / 0.35
            pygame.draw.rect(sc, col, r.inflate(int(self.S(30) * k), int(self.S(30) * k)), max(1, int(self.S(6) * (1 - k))), border_radius=self.S(22))
        self._particles(dt)

        if view.get('cam_led'):
            pygame.draw.circle(sc, (255, 77, 77), (self.S(24), self.S(22)), self.S(6))
            self.text('카메라', (self.S(36), self.S(13)), 12, INK, True)
        self.back_rect = None
        r = pygame.Rect(self.S(12), self.S(34), self.S(168), self.S(58))
        if self.show_back and view.get('can_back'):
            rrect(sc, (60, 70, 80), r.move(0, self.S(4)), r.height // 2)
            rrect(sc, (255, 255, 255), r, r.height // 2)
            pygame.draw.rect(sc, (60, 70, 80), r, max(2, self.S(3)), border_radius=r.height // 2)
            ic = pygame.Rect(r.left + self.S(7), r.top + self.S(7), r.height - self.S(14), r.height - self.S(14))
            pygame.draw.ellipse(sc, (255, 214, 102), ic)
            cx, cy, a = ic.centerx, ic.centery, ic.width * 0.28              # 왼쪽 화살표 (글꼴에 ↩ 가 없어서 직접 그림)
            th = max(3, self.S(5))
            pygame.draw.line(sc, INK, (cx - a, cy), (cx + a, cy), th)
            pygame.draw.polygon(sc, INK, [(cx - a * 1.25, cy), (cx - a * 0.25, cy - a * 0.8), (cx - a * 0.25, cy + a * 0.8)])
            self.text('뒤로가기', (ic.right + (r.right - ic.right) // 2, r.centery), 22, INK, True, center=True)
            self.back_rect = r
        hint = view.get('back_hint')
        if view.get('can_back') and hint is not None and self.t - hint / 1000 < 6.0:   # 처음 한 번: '여기 누르자' 안내
            k = (self.t * 2.2) % 1.0
            pygame.draw.rect(sc, (255, 170, 60), r.inflate(int(self.S(10) + self.S(16) * k), int(self.S(10) + self.S(16) * k)),
                             max(2, int(self.S(5) * (1 - k))), border_radius=r.height // 2 + self.S(8))
            tip = pygame.Rect(r.left, r.bottom + self.S(14), self.S(250), self.S(50))     # 버튼 아래 (말풍선을 가리지 않게)
            pygame.draw.polygon(sc, (255, 244, 212), [(r.left + self.S(40), tip.top - self.S(12)), (r.left + self.S(28), tip.top + 2), (r.left + self.S(54), tip.top + 2)])
            rrect(sc, (255, 244, 212), tip, self.S(14))
            pygame.draw.rect(sc, (243, 196, 92), tip, max(2, self.S(2)), border_radius=self.S(14))
            self.blit_emoji('back', (tip.left + self.S(26) + int(math.sin(self.t * 6) * self.S(5)), tip.centery), self.S(34))  # 👈
            self.text('뒤로 가려면 여기!', (tip.left + self.S(50), tip.centery - self.S(11)), 19, INK, True)
        if view.get('idle_warning'):
            warning = pygame.Rect(bx, self.S(8), bw - self.S(180), self.S(40))
            rrect(sc, (255, 244, 212), warning, self.S(12))
            self.text('잠시 후 처음 화면으로 돌아가요. 계속하려면 답해 줘!', warning.center, 16, INK, True, center=True)
        if debug:
            self.debug_panel(debug)

    def _candy(self, r, col, label, size, radius=None, visual=False):
        """평면 버튼, 자동 줄바꿈/글자 맞춤, 색상 외 기호/그림으로 보조."""
        sc = self.screen
        radius = radius or self.S(16)
        fg = (39, 42, 36) if col == BTN[2] else (255, 255, 255)
        rrect(sc, tuple(int(c*.72) for c in col), r.move(0,self.S(3)), radius)
        rrect(sc, col, r, radius)
        icon_h = 0
        if visual or label in ('예', '아니요', '모르겠어요', '모르겠어'):
            icon_h = self._option_icon(label, r, fg)
        label = self.SHOW_LABEL.get(label, label)
        max_h = max(1, r.height - icon_h - self.S(12))
        if icon_h:                                    # 그림이 있으면 글자는 한 줄 (밀리지 않게 작게)
            size = min(size, 22)
            while size > 11 and (self.f.get(size, True).size(label)[0] > r.width - self.S(10)
                                 or self.f.get(size, True).get_linesize() > max_h):
                size -= 1
        while size > 12:
            f = self.f.get(size, True)
            ls = self._wrap(label, max(1,r.width-self.S(12)), size, True)
            if len(ls)*f.get_linesize() <= max_h: break
            size -= 1
        f = self.f.get(size, True)
        ls = self._wrap(label, max(1,r.width-self.S(12)), size, True)
        lh = f.get_linesize()
        yy = r.top+icon_h+(r.height-icon_h-lh*len(ls))//2
        for ln in ls:
            img=f.render(ln, True, fg)
            sc.blit(img,img.get_rect(midtop=(r.centerx,yy)))
            yy+=lh

    def _option_icon(self, label, r, fg):
        """선택지의 뜻을 그림으로 (답 번호에는 영향 없음). 돌려준 값 = 그림이 차지한 높이."""
        sc = self.screen
        label = str(label)
        colors = {'갈색': (130, 83, 54), '노란색·황금색': (250, 207, 58), '회색': (145, 151, 158), '검은색': (24, 26, 28),
                  '흰색': (255, 255, 255), '주황색·빨간색': (224, 82, 36), '분홍색(맨살)': (244, 175, 180), '초록색': (67, 155, 81)}
        top = r.top + self.S(7)
        if label in colors:                                         # 색: 크게 (색이 먼저 보이게)
            h = int(r.height * 0.52)
            sw = pygame.Rect(r.left + self.S(8), top, r.width - self.S(16), h)
            rrect(sc, (255, 255, 255), sw, self.S(10))
            rrect(sc, colors[label], sw.inflate(-self.S(6), -self.S(6)), self.S(8))
            if label == '분홍색(맨살)':
                self.blit_emoji('skin', sw.center, h * 0.8)
            return h + self.S(9)
        emo = {'예': ['yes'], '아니요': ['no'], '모르겠어요': ['unknown'], '모르겠어': ['unknown'],
               '털': ['fur'], '깃털': ['feather'], '비늘·딱딱한 껍데기': ['scale', 'shell'], '비늘': ['scale'],
               '딱딱한 껍데기': ['shell']}.get(label)
        if emo:                                                     # 실제 표정·동물 그림
            px = min(int(r.height * 0.52), (r.width - self.S(12)) // len(emo))
            if px < self.S(20) or self.emoji(emo[0], px) is None:
                return 0
            bob = math.sin(self.t * 3 + r.x) * self.S(2)
            for j, e in enumerate(emo):
                cx = r.centerx + (j - (len(emo) - 1) / 2) * px * 0.95
                self.blit_emoji(e, (cx, top + px / 2 + bob), px)
            return px + self.S(8)
        w = min(self.S(66), r.width - self.S(12)); h = self.S(31)
        if w < self.S(22):
            return 0
        icon = pygame.Rect(0, 0, w, h); icon.midtop = (r.centerx, top)
        if any(x in label for x in ('무늬', '얼룩')):
            rrect(sc, (247, 215, 158), icon, self.S(5)); old = sc.get_clip(); sc.set_clip(icon.clip(old))
            dark = (105, 70, 42)
            if '줄무늬' in label or '고리' in label:
                for x in range(icon.left + 5, icon.right, self.S(12)): pygame.draw.line(sc, dark, (x, icon.top), (x + self.S(4), icon.bottom), self.S(4))
            elif '점무늬' in label:
                for x in range(icon.left + 7, icon.right, self.S(14)):
                    for y in (icon.top + self.S(8), icon.bottom - self.S(8)): pygame.draw.circle(sc, dark, (x, y), self.S(3))
            elif '얼룩' in label:
                pygame.draw.ellipse(sc, dark, (icon.left - 4, icon.top + 3, w // 2, h)); pygame.draw.ellipse(sc, dark, (icon.centerx + 3, icon.top - 5, w // 2, h))
            elif '한 부분' in label:
                pygame.draw.rect(sc, dark, (icon.right - w // 3, icon.top, w // 3, h))
            sc.set_clip(old)
        elif '나보다' in label or '나랑 비슷' in label:
            a = self.S(24); b = self.S(13 if '작' in label else 33 if '커' in label else 24)
            for x, hh in ((icon.centerx - self.S(13), a), (icon.centerx + self.S(13), b)):
                pygame.draw.circle(sc, fg, (x, icon.bottom - hh), self.S(4)); rrect(sc, fg, pygame.Rect(x - self.S(5), icon.bottom - hh + self.S(5), self.S(10), max(2, hh - self.S(5))), self.S(3))
        else:
            return 0
        return h + self.S(10)

    def _particles(self, dt):
        sc = self.screen
        keep = []
        for p in self.particles:
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            p[3] += 420 * self.s * dt if p[6] == 'dot' else 60 * self.s * dt
            p[5] -= dt
            if p[5] <= 0 or p[1] > self.H + 20:
                continue
            keep.append(p)
            x, y = int(p[0]), int(p[1])
            if p[6] == 'rect':
                w = self.S(10)
                hgt = max(2, int(self.S(6) * abs(math.sin(p[5] * 9 + x))))
                pygame.draw.rect(sc, p[4], pygame.Rect(x, y, w, hgt))
            elif p[6] == 'star':
                rr = self.S(6)
                pts = [(x + math.cos(-math.pi / 2 + k * math.pi / 5) * (rr if k % 2 == 0 else rr * 0.45),
                        y + math.sin(-math.pi / 2 + k * math.pi / 5) * (rr if k % 2 == 0 else rr * 0.45)) for k in range(10)]
                pygame.draw.polygon(sc, p[4], pts)
            else:
                pygame.draw.circle(sc, p[4], (x, y), self.S(4))
        self.particles = keep[-400:]

    def content(self, c, rect, height_surface=None, fourcut=None):
        if not c:
            return
        kind = c[0]
        sc = self.screen
        age = self.t - self._vt0
        if kind == 'stack':
            flex = [x[0] in ('fourcut', 'height', 'mirror', 'think', 'animal') for x in c[1]]
            fixed = sum(self._content_h(x, rect) for x, fl in zip(c[1], flex) if not fl)
            if fixed > rect.height - self.S(24) and any(flex):
                flex = [False for _ in flex]
                c = ('stack', [x for x in c[1] if x[0] not in ('think',) ])
                flex = [x[0] in ('fourcut', 'height', 'mirror', 'animal') for x in c[1]]
                fixed = sum(self._content_h(x, rect) for x, fl in zip(c[1], flex) if not fl)
            nflex = max(1, sum(flex))
            hs = [max(10, (rect.height - fixed) // nflex) if fl else self._content_h(x, rect) for x, fl in zip(c[1], flex)]
            if sum(hs) > rect.height:
                hs = [max(1,int(h*rect.height/sum(hs))) for h in hs]
            y = rect.top + max(0, (rect.height - sum(hs)) // 2)
            for x, hh in zip(c[1], hs):
                self.content(x, pygame.Rect(rect.left, y, rect.width, hh), height_surface, fourcut)
                y += hh
        elif kind == 'animal':
            size = min(rect.height - self.S(84), rect.width-self.S(20), self.S(310))   # 아래 이름표·흔들림 자리
            if size < 20:
                return
            k = min(1.0, age / 0.25)
            ctr = (rect.centerx, rect.top + size // 2 + self.S(4) + int(math.sin(self.t * 2.4) * self.S(3)))
            glow = pygame.Surface((size * 2, size * 2), pygame.SRCALPHA)
            for i in range(6, 0, -1):
                pygame.draw.circle(glow, (255, 240, 170, 26), (size, size), int(size * (0.55 + i * 0.07)))
            sc.blit(glow, glow.get_rect(center=ctr))
            for i in range(8):                              # 빛줄기
                a = self.t * 0.6 + i * math.tau / 8
                p1 = (ctr[0] + math.cos(a) * size * 0.55, ctr[1] + math.sin(a) * size * 0.55)
                p2 = (ctr[0] + math.cos(a) * size * 0.85, ctr[1] + math.sin(a) * size * 0.85)
                pygame.draw.line(sc, (255, 214, 102), p1, p2, max(2, self.S(4)))
            card = pygame.Rect(0, 0, int(size * (0.6 + 0.4 * k)), int(size * (0.6 + 0.4 * k)))
            card.center = ctr
            rrect(sc, (230, 214, 190), card.move(0, self.S(6)), self.S(26))
            rrect(sc, (255, 255, 255), card, self.S(26))
            self.animal_card(c[1], ctr, int(card.width * 0.84))
            if c[1] is not None:
                t = c[1].name
                f = self.f.get(29, True)
                img = f.render(t, True, INK)
                full = rect.top + size // 2 + self.S(4) + size // 2          # 다 커진 카드 아래 (흔들려도 이름표는 고정)
                tag = img.get_rect(midtop=(ctr[0], min(full + self.S(18), rect.bottom - img.get_height() - self.S(8)))).inflate(self.S(26), self.S(8))
                rrect(sc, (255, 236, 179), tag, tag.height // 2)
                sc.blit(img, img.get_rect(center=tag.center))
        elif kind == 'picker':
            groups = c[1]
            n = max(1, len(groups))
            gap = self.S(14)
            w = min(self.S(190), (rect.width - gap * (n - 1)) // n)
            hgt = min(rect.height, w + self.S(40))
            x = rect.centerx - (w * n + gap * (n - 1)) // 2
            for i, g in enumerate(groups):
                r = pygame.Rect(x, rect.top + (rect.height - hgt) // 2, w, hgt)
                rrect(sc, tuple(int(v * 0.75) for v in BTN[i]), r.move(0, self.S(5)), self.S(18))
                rrect(sc, BTN[i], r, self.S(18))
                inner = r.inflate(-self.S(12), -self.S(12))
                inner.height -= self.S(30)
                rrect(sc, (255, 255, 255), inner, self.S(14))
                self.animal_card(g, inner.center, int(min(inner.width, inner.height) * 0.9))
                self.text(g.name, (r.centerx, r.bottom - self.S(20)), 20 if len(g.name)<6 else 15, (39,42,36) if i==2 else (255,255,255), True, center=True)
                x += w + gap
        elif kind == 'think':
            txt = c[1] if len(c) > 1 else '?'
            size = min(rect.height, self.S(190))
            if size < self.S(40):
                return
            bob = math.sin(self.t * 2.0) * self.S(6)
            ctr = (rect.centerx, rect.centery + int(bob))
            if txt not in ('?', '!'):                       # 나이 같은 답: 금메달 배지
                rad = int(size * 0.42 * (1 + 0.04 * math.sin(self.t * 5)))
                for i in range(12):
                    a = self.t * 0.8 + i * math.tau / 12
                    p1 = (ctr[0] + math.cos(a) * rad * 1.08, ctr[1] + math.sin(a) * rad * 1.08)
                    p2 = (ctr[0] + math.cos(a) * rad * 1.32, ctr[1] + math.sin(a) * rad * 1.32)
                    pygame.draw.line(sc, (255, 214, 102), p1, p2, max(2, self.S(5)))
                pygame.draw.circle(sc, (230, 160, 40), (ctr[0], ctr[1] + self.S(5)), rad)
                pygame.draw.circle(sc, (255, 205, 80), ctr, rad)
                pygame.draw.circle(sc, (255, 236, 170), ctr, int(rad * 0.82), max(2, self.S(4)))
                self.text(txt, ctr, max(30, int(rad / self.s * 0.75)), (150, 70, 20), True, center=True)
                return
            # 생각 구름: 둥실둥실 + 가운데 큰 물음표(통통) + 주위를 도는 발자국·반짝이
            w, h = int(size * 1.5), int(size * 0.9)
            cloud = pygame.Rect(0, 0, w, h); cloud.center = ctr
            puffs = [(-0.32, 0.05, 0.36), (-0.05, -0.18, 0.42), (0.27, -0.05, 0.38), (0.05, 0.18, 0.40), (-0.25, 0.2, 0.3), (0.3, 0.2, 0.3)]
            for dx, dy, rr in puffs:                        # 그림자
                pygame.draw.circle(sc, (200, 218, 230), (int(ctr[0] + dx * w), int(ctr[1] + dy * h + self.S(6))), int(rr * h))
            for dx, dy, rr in puffs:
                pygame.draw.circle(sc, (255, 255, 255), (int(ctr[0] + dx * w), int(ctr[1] + dy * h)), int(rr * h))
            for k2 in range(3):                             # 구름에서 내려오는 작은 방울
                pygame.draw.circle(sc, (255, 255, 255), (int(ctr[0] - w * 0.42 - k2 * self.S(16)), int(ctr[1] + h * 0.45 + k2 * self.S(10))), self.S(9 - k2 * 2))
            jump = abs(math.sin(self.t * 3.2)) * self.S(10)
            ang = math.sin(self.t * 2.4) * 10
            img = self.f.get(int(h / self.s * 0.75), True).render(txt, True, ACCENT)
            img = pygame.transform.rotozoom(img, ang, 1.0)
            sc.blit(img, img.get_rect(center=(ctr[0], int(ctr[1] - jump))))
            for i in range(3):                              # 빙글빙글 도는 친구들
                a = self.t * 1.4 + i * math.tau / 3
                p = (ctr[0] + math.cos(a) * w * 0.62, ctr[1] + math.sin(a) * h * 0.62)
                self.blit_emoji('paw' if i != 1 else 'sparkle', p, self.S(30), angle=math.degrees(-a) * 0.2)
        elif kind == 'qno':
            used = self._branch(rect, c[1], c[2])
            q = getattr(self, '_cur_q', '') or ''
            for word, emo, expl in self.GLOSSARY:
                if word in q and not (word == '털' and ('깃털' in q or '맨살' in q)):
                    card = pygame.Rect(0, 0, min(rect.width, self.S(430)), self.S(54))
                    card.midtop = (rect.centerx, min(rect.bottom - card.height, rect.top + used + self.S(6)))
                    if card.top < rect.top + used - self.S(4):
                        break
                    rrect(sc, (255, 255, 255), card, self.S(16))
                    pygame.draw.rect(sc, (243, 196, 92), card, max(2, self.S(2)), border_radius=self.S(16))
                    self.blit_emoji(emo, (card.left + self.S(32), card.centery + math.sin(self.t * 3) * self.S(2)), self.S(42))
                    self.text(f'{word} = {expl}', (card.left + self.S(62), card.centery - self.S(12)), 21, INK, True)
                    break
        elif kind == 'count':
            k = (self.t - self._vt0) % 0.65 / 0.65
            self.text(str(c[1]), rect.center, int(120 * (1.25 - 0.25 * min(1, k * 3))), ACCENT, True, center=True)
        elif kind == 'hint':
            self.para(c[1], pygame.Rect(rect.left, rect.top, rect.width, rect.height), 15, (70, 80, 88), center=True)
        elif kind == 'factcard':
            g, title, body = c[1], c[2], c[3]
            style = c[4] if len(c) > 4 else 'fact'
            r = pygame.Rect(0, 0, min(rect.width, self.S(820)), rect.height - self.S(6))
            r.midtop = (rect.centerx, rect.top)
            rrect(sc, (205, 196, 182), r.move(0, self.S(5)), self.S(20))
            rrect(sc, BOX.get(style, BOX['fact']), r, self.S(20))
            ph = min(r.height - self.S(24), int(r.width * 0.36))
            pr = pygame.Rect(r.left + self.S(14), r.top + (r.height - ph) // 2, ph, ph)
            rrect(sc, (255, 255, 255), pr, self.S(16))
            self.animal_card(g, pr.center, int(ph * 0.9))
            if g is not None:
                tg = self.f.get(18, True).render(g.name, True, INK)
                tr = tg.get_rect(midbottom=(pr.centerx, pr.bottom - self.S(6))).inflate(self.S(16), self.S(4))
                rrect(sc, (255, 236, 179), tr, tr.height // 2)
                sc.blit(tg, tg.get_rect(center=tr.center))
            tx = pr.right + self.S(18)
            tw2 = r.right - tx - self.S(16)
            ty = r.top + self.S(14)
            if title:
                self.blit_emoji('bulb' if style == 'fact' else 'star', (tx + self.S(16), ty + self.S(16)), self.S(30))
                self.text(title, (tx + self.S(38), ty + self.S(2)), 24, INK, True)
                ty += self.S(42)
            sz = 26
            while sz > 13 and self.para_height(body, tw2, sz, line_gap=1.2) > r.bottom - ty - self.S(12):
                sz -= 1
            self.para(body, pygame.Rect(tx, ty, tw2, r.bottom - ty), sz, INK, line_gap=1.2)
        elif kind == 'box':
            _, style, title, body = c
            w = min(rect.width, self.S(820)); sz=22 if style != 'guard' else 19
            title_h=self.S(30) if title else 0
            while sz>11 and self.para_height(body,w-self.S(32),sz,line_gap=1.05)+title_h+self.S(20)>rect.height: sz-=1
            bh=min(rect.height,self.para_height(body,w-self.S(32),sz,line_gap=1.05)+title_h+self.S(20))
            r=pygame.Rect(0,0,w,bh);r.midtop=(rect.centerx,rect.top)
            rrect(sc,BOX.get(style,BOX['guard']),r,self.S(16)); y=r.top+self.S(8)
            if title:
                self.text(title,(r.left+self.S(16),y),20,INK,True);y+=title_h
            self.para(body,pygame.Rect(r.left+self.S(16),y,w-self.S(32),r.bottom-y),sz,INK,line_gap=1.05)
        elif kind == 'chips':
            entries=c[1]; w=rect.width; n=max(1,len(entries)); gap=self.S(5)
            hh=(rect.height-gap*(n-1))//n
            for i,t in enumerate(entries):
                r=pygame.Rect(rect.left,rect.top+i*(hh+gap),w,hh)
                rrect(sc,(255,253,247),r,self.S(10));sz=21
                while sz>12 and self.para_height(t,w-self.S(44),sz,line_gap=1.0)>hh-self.S(4):sz-=1
                self.text(str(i+1),(r.left+self.S(14),r.centery),19,INK,True,center=True)
                self.para(t,pygame.Rect(r.left+self.S(32),r.top+self.S(2),w-self.S(44),hh),sz,line_gap=1.0)
        elif kind == 'height':
            if height_surface is not None:
                hh = max(1, rect.height - self.S(30))
                k = min(hh / height_surface.get_height(), rect.width / height_surface.get_width())
                hh = max(1, int(height_surface.get_height()*k))
                img = pygame.transform.smoothscale(height_surface, (int(height_surface.get_width() * k), hh))
                r = img.get_rect(midtop=(rect.centerx, rect.top))
                rrect(sc, (255, 255, 255), r.inflate(self.S(12), self.S(12)), self.S(14))
                sc.blit(img, r)
                self.text('영상은 저장하지 않아요', (rect.centerx, r.bottom + self.S(13)), 16, INK, center=True)
        elif kind == 'fourcut':
            if fourcut is not None:
                k = min(rect.height / fourcut.get_height(), rect.width / fourcut.get_width())
                img = pygame.transform.smoothscale(fourcut, (int(fourcut.get_width() * k), int(fourcut.get_height() * k)))
                sc.blit(img, img.get_rect(center=rect.center))
        elif kind == 'mirror':
            self.mirror(c, rect, height_surface)

    def mirror(self, c, rect, live):
        """사진 찍기 거울 화면: 카메라에 비친 내 모습(좌우 반전) + 포즈 이름 + 3·2·1.
        c = ('mirror', 숫자 또는 None, 포즈 이름 또는 None, 몇 번째 컷/모두)"""
        sc = self.screen
        count, pose, shot = (list(c[1:]) + [None, None, None])[:3]
        hh = max(1, rect.height - self.S(30))
        if live is not None:
            k = min(hh / live.get_height(), rect.width / live.get_width())
            img = pygame.transform.smoothscale(live, (max(1, int(live.get_width() * k)), max(1, int(live.get_height() * k))))
        else:
            img = pygame.Surface((int(hh * 4 / 3), hh))
            img.fill((40, 52, 60))
        r = img.get_rect(midtop=(rect.centerx, rect.top))
        rrect(sc, (255, 255, 255), r.inflate(self.S(16), self.S(16)), self.S(18))
        sc.blit(img, r)
        if live is None:
            self.text('카메라 준비 중…', r.center, 26, (230, 236, 240), True, center=True)
        # 네 귀퉁이 사진기 표시
        L, w = self.S(34), max(3, self.S(6))
        for (x, y, dx, dy) in ((r.left, r.top, 1, 1), (r.right, r.top, -1, 1), (r.left, r.bottom, 1, -1), (r.right, r.bottom, -1, -1)):
            x += dx * self.S(14)
            y += dy * self.S(14)
            pygame.draw.line(sc, (255, 255, 255), (x, y), (x + dx * L, y), w)
            pygame.draw.line(sc, (255, 255, 255), (x, y), (x, y + dy * L), w)
        tall = r.height > r.width and rect.right-r.right >= self.S(145)                    # 세로 동물네컷 미리보기: 포즈·숫자는 프레임 오른쪽 밖에 (칸을 가리지 않게)
        if pose:
            emo = {'같은 포즈': 'pose_same', '만세!': 'pose_hooray', '나란히 서기': 'pose_side', '브이!': 'pose_v',
                   '점프!': 'pose_jump'}.get(pose)
            f = self.f.get(24 if r.height > r.width else 28, True)
            t = f.render(pose, True, INK)
            ep = self.S(46 if r.height > r.width else 54)
            bw2 = t.get_width() + (ep + self.S(10) if emo else 0) + self.S(36)
            b = pygame.Rect(0, 0, bw2, max(t.get_height(), ep) + self.S(16))
            if tall:
                b.topleft = (r.right + self.S(22), r.top + self.S(24))
                if b.right > rect.right + self.S(30):              # 오른쪽 밖으로 나가면 글자를 줄임
                    t = self.f.get(22, True).render(pose, True, INK)
                    ep = self.S(40)
                    b.width = t.get_width() + (ep + self.S(10) if emo else 0) + self.S(30)
                    b.height = max(t.get_height(), ep) + self.S(14)
                b.right = min(b.right, self.W - self.S(10))
            else:
                b.midtop = (r.centerx, r.top + self.S(16))
            tilt = math.sin(self.t * 3) * 3                  # 스티커처럼 살짝 흔들
            stk = pygame.Surface(b.inflate(self.S(12), self.S(12)).size, pygame.SRCALPHA)
            sr = stk.get_rect().inflate(-self.S(12), -self.S(12))
            rrect(stk, (0, 0, 0, 40), sr.move(0, self.S(4)), self.S(18))
            rrect(stk, (255, 255, 255), sr, self.S(18))
            pygame.draw.rect(stk, (255, 170, 60), sr, max(3, self.S(4)), border_radius=self.S(18))
            x = sr.left + self.S(18)
            if emo and self.emoji(emo, ep) is not None:
                e = self.emoji(emo, ep)
                stk.blit(e, e.get_rect(midleft=(x, sr.centery)))
                x += ep + self.S(10)
            stk.blit(t, t.get_rect(midleft=(x, sr.centery)))
            stk = pygame.transform.rotozoom(stk, tilt, 1.0)
            sc.blit(stk, stk.get_rect(center=b.center))
        if shot:
            if tall:
                self.text(shot, (r.right + self.S(34), r.bottom - self.S(40)), 22, INK, True)
            else:
                self.text(shot, (r.right - self.S(20), r.bottom - self.S(40)), 18, (255, 255, 255), True, right=True)
        if count:
            k = (self.t - self._vt0) % 1.0
            rad = int(self.S(65) * (1.2 - 0.2 * min(1, k * 3)))       # 얼굴을 가리지 않게 오른쪽 위에
            ctr = (r.right + self.S(110), r.top + self.S(200)) if tall else (r.right - self.S(80), r.top + self.S(90))
            disc = pygame.Surface((rad * 2, rad * 2), pygame.SRCALPHA)
            pygame.draw.circle(disc, (255, 255, 255, 215), (rad, rad), rad)
            sc.blit(disc, disc.get_rect(center=ctr))
            self.text(str(count), ctr, int(98 * (1.2 - 0.2 * min(1, k * 3))), ACCENT, True, center=True)
        self.text('동물 친구 옆에 내 모습이 보여요 · 영상은 저장하지 않아요', (rect.centerx, r.bottom + self.S(16)), 13, INK, center=True)

    def _branch(self, rect, n, total):
        """질문 수 = 나뭇가지의 잎. 기린이 질문할 때마다 잎을 하나씩 먹어요. 돌려준 값 = 쓴 높이."""
        sc = self.screen
        total = max(1, int(total))
        w = min(rect.width - self.S(20), self.S(600))
        y = rect.top + self.S(34)
        x0 = rect.centerx - w // 2
        sway = math.sin(self.t * 1.6) * self.S(3)
        pygame.draw.line(sc, (98, 70, 44), (x0 - self.S(14), y + self.S(3)), (x0 + w + self.S(14), y + self.S(9) + sway), max(4, self.S(13)))
        pygame.draw.line(sc, (140, 100, 62), (x0 - self.S(14), y), (x0 + w + self.S(14), y + self.S(6) + sway), max(3, self.S(7)))
        step = w / total
        for i in range(total):
            lx = int(x0 + step * (i + 0.5))
            by = y + self.S(3) + sway * (i / total)
            up = i % 2 == 0
            ly = by + (-self.S(22) if up else self.S(26))
            if i < n - 1:                                   # 먹은 잎: 꼭지 + 한 입 베어 먹은 자국
                pygame.draw.line(sc, (98, 70, 44), (lx, by), (lx, ly), max(2, self.S(4)))
                pygame.draw.circle(sc, (190, 170, 120), (lx, int(ly)), self.S(5))
                continue
            sz = self.S(24)
            wob = math.sin(self.t * 3 + i) * 0.18
            cur = i == n - 1
            if cur:                                         # 지금 먹는 잎: 통통 + 빛
                sz = int(sz * (1.3 + 0.15 * math.sin(self.t * 8)))
                glow = pygame.Surface((sz * 4, sz * 4), pygame.SRCALPHA)
                pygame.draw.circle(glow, (255, 230, 120, 110), (sz * 2, sz * 2), int(sz * 1.6))
                sc.blit(glow, glow.get_rect(center=(lx, int(ly))))
            pts = []
            for k in range(18):
                a = k / 18 * math.tau
                r = sz * (0.55 + 0.45 * abs(math.cos(a)))
                pts.append((lx + math.cos(a + wob) * r * 0.58, ly + math.sin(a + wob) * r))
            pygame.draw.polygon(sc, (52, 140, 60) if not cur else (120, 200, 70), pts)
            pygame.draw.polygon(sc, (34, 96, 40), pts, max(1, self.S(2)))
            pygame.draw.line(sc, (34, 96, 40), (lx, ly - sz * 0.8), (lx, ly + sz * 0.8), max(1, self.S(2)))
        left = max(0, total - n)
        yy = y + self.S(58)
        f = self.f.get(22, True)
        img = f.render(f'{n}번째 질문', True, (60, 90, 50))
        pill_t = self.f.get(26, True).render(f'남은 질문 최대 {left}개', True, (255, 255, 255))
        pill = pill_t.get_rect().inflate(self.S(28), self.S(10))
        gapx = self.S(14)
        tot_w = img.get_width() + gapx + pill.width
        sc.blit(img, img.get_rect(midleft=(rect.centerx - tot_w // 2, yy + pill.height // 2)))
        pill.topleft = (rect.centerx - tot_w // 2 + img.get_width() + gapx, yy)
        rrect(sc, (52, 140, 60), pill, pill.height // 2)
        sc.blit(pill_t, pill_t.get_rect(center=pill.center))
        return yy + pill.height - rect.top

    def _content_h(self, c, rect):
        kind = c[0]
        if kind == 'box':
            w = min(rect.width, self.S(820))
            return self.para_height(c[3], w - self.S(36), 17) + (self.S(26) if c[2] else 0) + self.S(32)
        if kind == 'hint':
            return self.S(30)
        if kind == 'chips':
            w = min(rect.width, self.S(820))
            return sum(self.para_height(t, w - self.S(30), 18) + self.S(22) for t in c[1])
        if kind in ('animal', 'think'):
            return min(self.S(170), rect.height)
        if kind == 'factcard':
            return rect.height
        return rect.height

    # ------------------------------------------------------------------ 직원용
    def debug_panel(self, d):
        sc = self.screen
        w = self.S(330)
        r = pygame.Rect(self.W - w - self.S(8), self.S(8), w, self.H - self.S(16))
        panel = pygame.Surface(r.size, pygame.SRCALPHA)
        panel.fill((255, 255, 255, 238))
        sc.blit(panel, r)
        x, y = r.left + self.S(12), r.top + self.S(10)
        self.text('AI 속마음 (직원용 · d 키로 끄기)', (x, y), 14, INK, True)
        y += self.S(24)
        for name, p, down in d.get('bars', []):
            self.text(name, (x, y), 12, (160, 160, 160) if down == 'out' else INK)
            bw = w - self.S(150)
            pygame.draw.rect(sc, (241, 236, 231), pygame.Rect(x + self.S(92), y + self.S(4), bw, self.S(10)), border_radius=4)
            pygame.draw.rect(sc, (125, 138, 145) if down is True else ACCENT, pygame.Rect(x + self.S(92), y + self.S(4), int(bw * p), self.S(10)), border_radius=4)
            self.text(f'{p*100:.0f}%', (r.right - self.S(12), y), 11, MUTED, right=True)
            y += self.S(18)
        y += self.S(6)
        for k, v in d.get('kv', []):
            self.text(k, (x, y), 12, MUTED)
            self.text(v, (x + self.S(80), y), 12, INK)
            y += self.S(18)
        y += self.S(6)
        self.text('판단 기록', (x, y), 12, INK, True)
        y += self.S(20)
        for t, kind in d.get('log', []):
            col = (163, 97, 27) if kind == 1 else (47, 125, 91) if kind == 2 else (61, 74, 82)
            y = self.para(t, pygame.Rect(x, y, w - self.S(24), 999), 11, col, bold=kind > 0, line_gap=1.25) + self.S(3)
            if y > r.bottom - self.S(20):
                break

    def staff(self, info: dict, frame_surface=None):
        sc = self.screen
        sc.fill((24, 31, 36))
        self.text('직원 보정 화면', (self.S(20), self.S(14)), 22, (255, 255, 255), True)
        help_ = ('눈금선(기준 사진 50~170cm)이 줄자 눈금과 맞는지 보세요. 초록: [전체 위/아래] ↔ [간격] 바꾸기 · '
                 '노랑: 위로/넓게 · 파랑: 아래로/좁게 · 빨강: 저장하고 나가기 · 모르겠어요: 빈 배경 다시 저장 '
                 '(아무도 없을 때)   |   키보드: 1 2 3 4 0, Esc = 저장 안 하고 나가기')
        self.para(help_, pygame.Rect(self.S(20), self.S(46), self.W - self.S(40), 80), 13, (200, 210, 215))
        if frame_surface is not None:
            area = pygame.Rect(self.S(20), self.S(92), self.W - self.S(360), self.H - self.S(110))
            k = min(area.width / frame_surface.get_width(), area.height / frame_surface.get_height())
            img = pygame.transform.smoothscale(frame_surface, (int(frame_surface.get_width() * k), int(frame_surface.get_height() * k)))
            ir = img.get_rect(topleft=area.topleft)
            sc.blit(img, ir)
            fy = lambda yf: ir.top + int(yf * ir.height)
            z0, z1 = info['zone']
            pygame.draw.rect(sc, (255, 255, 255), pygame.Rect(ir.left + int(z0 * ir.width), ir.top, int((z1 - z0) * ir.width), fy(min(info['floor'], 1.0)) - ir.top - 1), 1)
            for yf, cm in info['calib']:
                col = (255, 214, 90) if cm in (50, 100, 150) else (255, 155, 84)
                pygame.draw.line(sc, col, (ir.left, fy(yf)), (ir.right, fy(yf)), self.S(2))
                self.text(f'{cm:g}cm', (ir.left + self.S(6), fy(yf) - self.S(18)), 13, col, True)
            if info.get('head') is not None:
                pygame.draw.line(sc, (95, 227, 154), (ir.left + int(z0 * ir.width) - 20, fy(info['head'])), (ir.left + int(z1 * ir.width) + 20, fy(info['head'])), self.S(3))
                self.text(f"{info['cm']:.0f}cm", (ir.left + int(z1 * ir.width) + self.S(26), fy(info['head']) - self.S(10)), 16, (95, 227, 154), True)
        x = self.W - self.S(325)
        y = self.S(100)
        for k, v in info.get('kv', []):
            self.text(k, (x, y), 13, (160, 175, 182))
            y = self.para(str(v), pygame.Rect(x, y + self.S(18), self.S(305), 200), 15, (255, 255, 255)) + self.S(8)


def height_surface(meter, raw=False, live=None, face_pts=None, show_head=True):
    """키 재기 화면용 그림.
    live 가 있으면 실제 카메라 영상(1:1, 거울처럼 좌우 반전) 위에 기준선을 그림 — 인생네컷 거울 화면처럼.
    재는 방법(배경 빼기·머리 끝·보정표·얼굴 점)은 그대로이고, 보여 주는 그림만 바뀜. 영상은 저장하지 않음.
    live 가 없으면(카메라 없음) 예전처럼 실루엣."""
    r = meter.last
    z0, z1 = meter.zone
    floor = meter.y_at(0)
    if live is not None and not raw:
        surf = live.copy()
        W, H = surf.get_size()
        lw = max(1, round(H / 240))
        mx = lambda xf: W - xf * W                    # 거울 화면이라 가로를 뒤집어서 그림
        pygame.draw.rect(surf, (255, 255, 255), pygame.Rect(int(mx(z1)), 4, int((z1 - z0) * W), int(min(floor, 1.0) * H) - 5), lw)
        for yf, cm in meter.calib:
            pygame.draw.line(surf, (255, 155, 84), (0, int(yf * H)), (W, int(yf * H)), lw)
        if show_head and r is not None and r.get('ok'):
            y = int(r['y'] * H)
            pygame.draw.line(surf, (95, 227, 154), (int(mx(z1)) - 12 * lw, y), (int(mx(z0)) + 12 * lw, y), 3 * lw)
        if face_pts:
            (lx, ly), (rx, ry), (ax, ay), (bx, by) = [(mx(x), y * H) for x, y in face_pts]
            pygame.draw.line(surf, (110, 200, 255), (lx, ly), (rx, ry), 2 * lw)          # 얼굴너비
            pygame.draw.line(surf, (255, 120, 190), (ax, ay), (bx, by), 2 * lw)          # 눈동자 사이
            for x, y, c in ((lx, ly, (110, 200, 255)), (rx, ry, (110, 200, 255)), (ax, ay, (255, 120, 190)), (bx, by, (255, 120, 190))):
                pygame.draw.circle(surf, (255, 255, 255), (int(x), int(y)), 4 * lw)
                pygame.draw.circle(surf, c, (int(x), int(y)), 3 * lw)
        return surf
    W, H = meter.size
    if raw and meter.last_frame is not None:
        arr = meter.last_frame.astype(np.uint8)
    else:
        arr = np.zeros((H, W, 3), np.uint8)
        arr[:] = (36, 49, 58)
        if r is not None and r.get('mask') is not None:
            arr[r['mask']] = (255, 236, 214)
    surf = pygame.surfarray.make_surface(arr.swapaxes(0, 1))
    pygame.draw.rect(surf, (200, 200, 200), pygame.Rect(int(z0 * W), 4, int((z1 - z0) * W), int(min(floor, 1.0) * H) - 5), 1)
    for yf, cm in meter.calib:
        pygame.draw.line(surf, (255, 155, 84), (0, int(yf * H)), (W, int(yf * H)), 1)
    if r is not None and r.get('ok'):
        y = int(r['y'] * H)
        pygame.draw.line(surf, (95, 227, 154), (int(z0 * W) - 10, y), (int(z1 * W) + 10, y), 2)
    return surf
