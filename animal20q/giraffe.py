"""화면 속 기린 탐정 (우리 폼보드 머리판 도안 v5 그대로).

assets/giraffe/*.png 조각을 겹쳐 그린다 (조각은 tools/make_giraffe.py 로 다시 만들 수 있음).
- 눈 깜빡임, 가끔 두리번, 말할 때 입이 움직임, 귀 쫑긋
- 기분(mood): idle think happy win sad surprised drum listen
- 확신할수록 목이 길어진다 (neck = 0~1)
"""
from __future__ import annotations

import math
import os

import pygame

VB_X, VB_Y, VB_H = 20, -5, 215          # make_giraffe.py 의 머리 좌표계
SCALE = 4
NECK_X, NECK_Y = 90, 160
PIVOT = {'ear_l': (98, 86), 'ear_r': (177, 86)}

MOODS = {
    #           눈            입        눈썹     덧그림
    'idle':      ('open',     'smile',  None,    None),
    'listen':    ('open',     'smile',  None,    None),
    'think':     ('look_u',   'wavy',   'think', None),
    'happy':     ('happy',    'grin',   None,    'blush'),
    'win':       ('star',     'grin',   None,    'blush'),
    'sad':       ('half',     'sad',    'sad',   'sweat'),
    'surprised': ('big',      'o',      None,    None),
    'drum':      ('look_l',   'wavy',   None,    None),
    'dizzy':     ('dizzy',    'wavy',   None,    'sweat'),
}


class Giraffe:
    def __init__(self, asset_dir: str):
        self.dir = os.path.join(asset_dir, 'giraffe')
        self.ok = os.path.exists(os.path.join(self.dir, 'head.png'))
        self.raw = {}
        self.cache = {}
        if not self.ok:
            return
        for fn in os.listdir(self.dir):
            if fn.endswith('.png') and not fn.startswith('_'):
                img = pygame.image.load(os.path.join(self.dir, fn))
                try:
                    img = img.convert_alpha()
                except pygame.error:
                    pass
                name = fn[:-4]
                if name == 'neck':
                    self.raw[name] = (img, (0, 0))
                    continue
                br = img.get_bounding_rect()
                self.raw[name] = (img.subsurface(br).copy(), br.topleft)
        self.canvas = pygame.image.load(os.path.join(self.dir, 'head.png')).get_size()

    def _layers(self, k: float):
        """k = 화면 px / 원본 px. 크기별로 한 번만 줄여 둔다."""
        key = round(k, 4)
        if key not in self.cache:
            d = {}
            for name, (img, (ox, oy)) in self.raw.items():
                w, h = img.get_size()
                d[name] = (pygame.transform.smoothscale(img, (max(1, int(w * k)), max(1, int(h * k)))), (ox * k, oy * k))
            if len(self.cache) > 6:
                self.cache.clear()
            self.cache[key] = d
        return self.cache[key]

    @staticmethod
    def _blink(t: float, seed: float = 0.0) -> str | None:
        period = 3.1 + 1.4 * (math.sin(seed + math.floor(t / 4.0) * 1.7) * 0.5 + 0.5)
        ph = t % period
        if ph < 0.05 or 0.15 <= ph < 0.2:
            return 'half'
        if ph < 0.15:
            return 'closed'
        return None

    def draw(self, surf: pygame.Surface, cx: int, head_top: int, head_h: int, t: float, mood='idle',
             talking=False, neck=0.0, ground_y: int | None = None):
        """머리 위쪽이 head_top, 머리 높이 head_h px. 목은 ground_y 까지 내려온다."""
        if not self.ok:
            pygame.draw.circle(surf, (253, 189, 46), (cx, head_top + head_h // 2), head_h // 2)
            return
        k = head_h / (VB_H * SCALE)
        L = self._layers(k)
        ku = k * SCALE                                 # 도안 1단위 = ku px
        cw = int(self.canvas[0] * k)
        ch = int(self.canvas[1] * k)
        eyes, mouth, brows, extra = MOODS.get(mood, MOODS['idle'])

        # 움직임
        dx = dy = 0.0
        tilt = 0.0
        if mood in ('happy', 'win'):
            dy = -abs(math.sin(t * 7.0)) * head_h * 0.06
        elif mood == 'drum':
            dx = math.sin(t * 30) * head_h * 0.012
            eyes = 'look_l' if int(t * 4) % 2 == 0 else 'look_r'
        elif mood == 'think':
            tilt = 7 + math.sin(t * 1.5) * 2
            dy = math.sin(t * 1.6) * head_h * 0.01
        elif mood == 'sad':
            tilt = -4
            dy = head_h * 0.02
        elif mood == 'surprised':
            dy = -head_h * 0.03
        else:
            dy = math.sin(t * 2.0) * head_h * 0.012
            tilt = math.sin(t * 0.9) * 2.0
        if mood in ('idle', 'listen') and eyes == 'open':
            w = t % 11.0
            if 6.0 < w < 6.9:
                eyes = 'look_l'
            elif 7.2 < w < 8.0:
                eyes = 'look_r'
        if eyes in ('open', 'look_l', 'look_r', 'look_u', 'big'):
            b = self._blink(t)
            if b:
                eyes = b
        if talking and mood not in ('drum',):
            mouth = ('talk1', 'talk2', 'talk1', 'smile', 'talk2', 'talk1')[int(t * 9) % 6]

        left = cx - cw / 2 + dx
        top = head_top + dy

        # 목: 머리 아래에서 땅까지 (확신이 높을수록 머리가 위로 올라가 목이 길어짐)
        if ground_y is not None and 'neck' in L:
            nimg, _ = L['neck']
            nx = left + (NECK_X - VB_X) * ku
            ny = top + (NECK_Y - VB_Y) * ku
            need = int(ground_y - ny)
            if need > 0:
                need = min(need, nimg.get_height())
                surf.blit(nimg, (int(nx), int(ny)), pygame.Rect(0, 0, nimg.get_width(), need))

        # 머리 합성 (귀 → 머리 → 볼 → 눈 → 눈썹 → 입 → 덧그림)
        comp = pygame.Surface((cw, ch), pygame.SRCALPHA)
        for ear, sgn in (('ear_l', 1), ('ear_r', -1)):
            img, (ox, oy) = L[ear]
            ang = sgn * (math.sin(t * 2.3 + (0 if sgn > 0 else 1.3)) * 3.0)
            if mood in ('happy', 'win'):
                ang += sgn * 8 * abs(math.sin(t * 7))
            elif mood == 'sad':
                ang -= sgn * 14
            elif mood == 'surprised':
                ang += sgn * 10
            elif (t % 7.0) < 0.25:
                ang += sgn * 12 * math.sin((t % 7.0) / 0.25 * math.pi)
            px, py = (PIVOT[ear][0] - VB_X) * ku, (PIVOT[ear][1] - VB_Y) * ku
            c0 = pygame.Vector2(ox + img.get_width() / 2, oy + img.get_height() / 2)
            v = c0 - pygame.Vector2(px, py)
            r = pygame.transform.rotate(img, ang)
            nc = pygame.Vector2(px, py) + v.rotate(-ang)
            comp.blit(r, r.get_rect(center=(int(nc.x), int(nc.y))))
        parts = ['head', 'blush' if extra == 'blush' else 'cheeks', f'eyes_{eyes}']
        if brows:
            parts.append(f'brows_{brows}')
        parts.append(f'mouth_{mouth}')
        if extra == 'sweat':
            parts.append('sweat')
        for p in parts:
            if p in L:
                img, (ox, oy) = L[p]
                comp.blit(img, (int(ox), int(oy)))
        if tilt:
            rc = pygame.transform.rotozoom(comp, tilt, 1.0)
            # 턱 근처를 축으로 기울이기
            pivot = pygame.Vector2(cw / 2, ch * 0.85)
            v = pygame.Vector2(cw / 2, ch / 2) - pivot
            nc = pivot + v.rotate(-tilt)
            surf.blit(rc, rc.get_rect(center=(int(left + nc.x), int(top + nc.y))))
        else:
            surf.blit(comp, (int(left), int(top)))

    def icon(self, size: int, mood='happy') -> pygame.Surface:
        """작은 기린 얼굴 (네컷 사진 도장 등)."""
        s = pygame.Surface((size, size), pygame.SRCALPHA)
        self.draw(s, size // 2, int(size * 0.02), int(size * 0.96), 0.3, mood)
        return s
