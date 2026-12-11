"""2.4인치 TFT(320×240, 가로)용 아이 화면.

노트북 화면(ui.py)과 같은 view를 받아 작은 화면에 맞게 다시 배치한다.
팔레트 16색으로 줄여서 보내기 때문에 색은 PALETTE 안에서만 쓴다(글자 가장자리는 가까운 색으로 바뀜).
사진(4컷)과 동물 그림은 raw_rects로 알려 주면 원본 색으로 보낸다.
"""
from __future__ import annotations

import os

import pygame

from .ui import find_font, wrap

TW, TH = 320, 240

PALETTE = [
    (255, 250, 245),   # 0 크림 배경
    (28, 40, 48),      # 1 글자
    (106, 119, 128),   # 2 흐린 글자
    (190, 195, 198),   # 3 중간 회색 (글자 가장자리)
    (255, 255, 255),   # 4 흰색
    (196, 83, 45),     # 5 강조
    (47, 138, 87),     # 6 초록
    (198, 70, 58),     # 7 빨강
    (211, 154, 31),    # 8 노랑
    (58, 111, 183),    # 9 파랑
    (125, 138, 145),   # 10 회색 버튼
    (252, 236, 226),   # 11 연분홍 (말풍선 테두리·요약 칩)
    (234, 241, 248),   # 12 연파랑 (보호자 상자)
    (36, 49, 58),      # 13 어두운 배경 (실루엣 화면)
    (255, 155, 84),    # 14 주황 (보정선·게이지)
    (233, 176, 122),   # 15 동물 카드·곰
]
C = {k: PALETTE[i] for i, k in enumerate(
    ['bg', 'ink', 'muted', 'mid', 'white', 'accent', 'g', 'r', 'y', 'b', 'k', 'soft', 'guard', 'dark', 'orange', 'card'])}
BTN = [C['g'], C['r'], C['y'], C['b'], C['k']]


class TftUI:
    def __init__(self, asset_dir: str):
        self.asset_dir = asset_dir
        self.reg = find_font(False)
        self.bold = find_font(True) or self.reg
        self.cache = {}
        self.img_cache = {}
        self.surf = pygame.Surface((TW, TH))
        self.option_rects = []
        self.raw_rects = []

    def font(self, size, bold=False):
        key = (size, bold)
        if key not in self.cache:
            p = self.bold if bold else self.reg
            self.cache[key] = pygame.font.Font(p, size) if p else pygame.font.SysFont('malgungothic,notosanscjkkr,sans', size, bold=bold)
        return self.cache[key]

    def text(self, t, pos, size, color, bold=False, center=False):
        img = self.font(size, bold).render(str(t), True, color)
        r = img.get_rect(center=pos) if center else img.get_rect(topleft=pos)
        self.surf.blit(img, r)
        return r

    def para(self, t, x, y, w, size, color, bold=False, max_lines=99, center=False, gap=2):
        f = self.font(size, bold)
        lines = wrap(f, t, w)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1][:-1] + '…'
        for ln in lines:
            img = f.render(ln, True, color)
            self.surf.blit(img, (x + (w - img.get_width()) // 2 if center else x, y))
            y += f.get_linesize() - 2 + gap
        return y

    def para_h(self, t, w, size, bold=False, max_lines=99, gap=2):
        f = self.font(size, bold)
        return min(len(wrap(f, t, w)), max_lines) * (f.get_linesize() - 2 + gap)

    def animal_image(self, name):
        if name not in self.img_cache:
            p = os.path.join(self.asset_dir, 'animals', f'{name}.png')
            self.img_cache[name] = pygame.image.load(p) if os.path.exists(p) else None
        return self.img_cache[name]

    # ------------------------------------------------------------------
    def render(self, view: dict, height_surface=None, fourcut=None, message=None):
        s = self.surf
        s.fill(C['bg'])
        self.option_rects = []
        self.raw_rects = []
        if message:
            self.para(message, 20, 100, 280, 16, C['ink'], True, center=True)
            return s

        # 말풍선
        lines = view.get('lines') or ''
        q = view.get('question') or ''
        bx, bw = 4, TW - 8
        tw = bw - 14
        h = 8 + (self.para_h(lines, tw, 12, max_lines=3) if lines else 0) + (self.para_h(q, tw, 15, True, max_lines=3) if q else 0)
        h = max(h, 26)
        br = pygame.Rect(bx, 4, bw, h)
        pygame.draw.rect(s, C['white'], br, border_radius=8)
        pygame.draw.rect(s, C['soft'], br, 2, border_radius=8)
        y = br.top + 4
        if lines:
            y = self.para(lines, bx + 7, y, tw, 12, C['ink'], max_lines=3)
        if q:
            self.para(q, bx + 7, y, tw, 15, C['ink'], True, max_lines=3)

        # 보기 버튼: 1~3개는 한 줄, 4개는 2×2, 모르겠어요는 오른쪽 회색 버튼
        opts = view.get('options') or []
        unknown = view.get('unknown', False)
        n = len(opts)
        rows = 0 if (n == 0 and not unknown) else (2 if n == 4 else 1)
        area_h = {0: 0, 1: 42, 2: 80}[rows]
        area = pygame.Rect(4, TH - area_h - 4, TW - 8, area_h)
        if rows:
            gap = 4
            unk_w = 56 if unknown else 0
            gw = area.width - (unk_w + gap if unknown else 0)
            cols = 2 if n == 4 else max(1, n)
            ch = (area.height - gap * (rows - 1)) // rows
            cw = (gw - gap * (cols - 1)) // cols
            if n == 1:
                cw = min(gw, 200)
            for i, lab in enumerate(opts):
                r_, c_ = divmod(i, cols)
                x = area.left + c_ * (cw + gap) + ((gw - cw) // 2 if n == 1 else 0)
                r = pygame.Rect(x, area.top + r_ * (ch + gap), cw, ch)
                pygame.draw.rect(s, BTN[i], r, border_radius=8)
                f = self.font(14 if len(lab) <= 7 else 12, True)
                ls = wrap(f, lab, cw - 8)[:2]
                lh = f.get_linesize() - 2
                yy = r.centery - lh * len(ls) // 2
                for ln in ls:
                    img = f.render(ln, True, C['white'])
                    s.blit(img, img.get_rect(midtop=(r.centerx, yy)))
                    yy += lh
                self.option_rects.append((r, i))
            if unknown:
                r = pygame.Rect(area.right - unk_w, area.top, unk_w, area.height)
                pygame.draw.rect(s, C['k'], r, border_radius=10)
                label = view.get('unknown_label') or '모르겠어요'
                fs = 12
                while fs > 8 and self.para_h(label, r.width-6, fs, True, gap=0) > r.height-4:
                    fs -= 1
                hh = self.para_h(label, r.width-6, fs, True, gap=0)
                self.para(label,r.left+3,r.centery-hh//2,r.width-6,fs,C['white'],True,center=True,gap=0)
                self.option_rects.append((r, 4))

        top = br.bottom + 4
        bottom = (area.top - 4) if rows else TH - 4
        stage = pygame.Rect(8, top, TW - 16, max(10, bottom - top))
        self.content(view.get('content'), stage, height_surface, fourcut)

        g = view.get('gauge')
        if g is not None and rows:
            k = int(round(g * 10))
            for i in range(10):
                pygame.draw.rect(s, C['orange'] if i < k else C['mid'], pygame.Rect(TW - 8 - (10 - i) * 7, area.top - 5, 5, 3))
        return s

    def content(self, c, rect, height_surface=None, fourcut=None):
        if not c:
            return
        s = self.surf
        kind = c[0]
        if kind == 'stack':
            items = [x for x in c[1] if x[0] != 'hint']        # 작은 화면에서는 안내 문구 생략
            for x in items:
                self.content(x, rect, height_surface, fourcut)
        elif kind == 'animal':
            g = c[1]
            size = min(rect.height, 96)
            img = self.animal_image(g.name) if g else None
            if img is not None:
                iw, ih = img.get_size()
                k = size / max(iw, ih)
                im = pygame.transform.smoothscale(img, (int(iw * k), int(ih * k)))
                r = im.get_rect(center=rect.center)
                pygame.draw.rect(s, C['white'], r)
                s.blit(im, r)
                self.raw_rects.append(r)
            else:
                pygame.draw.circle(s, C['card'], rect.center, size // 2)
                pygame.draw.circle(s, C['white'], rect.center, size // 2, 3)
                name = g.name if g else '?'
                fs = 22 if len(name) <= 3 else 16 if len(name) <= 5 else 12
                self.text(name, rect.center, fs, C['white'], True, center=True)
        elif kind == 'think':
            size = min(rect.height, 80)
            pygame.draw.circle(s, C['soft'], rect.center, size // 2)
            self.text(c[1] if len(c) > 1 else '?', rect.center, 40, C['accent'], True, center=True)
        elif kind == 'qno':
            size = min(rect.height, 70)
            pygame.draw.circle(s, C['soft'], rect.center, size // 2)
            self.text(str(c[1]), (rect.centerx, rect.centery - 4), 30, C['accent'], True, center=True)
            self.text(f'/ {c[2]}', (rect.centerx, rect.centery + size // 2 - 10), 10, C['muted'], center=True)
        elif kind == 'count':
            self.text(str(c[1]), rect.center, 60, C['accent'], True, center=True)
        elif kind == 'hint':
            self.para(c[1], rect.left, rect.top, rect.width, 10, C['muted'], center=True, max_lines=2)
        elif kind == 'box':
            _, style, title, body = c
            need = 8 + (15 if title else 0) + self.para_h(body, rect.width - 12, 11, gap=0)
            r = pygame.Rect(rect.left, rect.top, rect.width, min(rect.height, need))
            pygame.draw.rect(s, C['guard'] if style == 'guard' else C['soft'], r, border_radius=8)
            y = r.top + 4
            if title:
                self.text(title, (r.left + 6, y), 11, C['ink'], True)
                y += 15
            max_lines = max(1, (r.bottom - y - 2) // 13)
            self.para(body, r.left + 6, y, r.width - 12, 11, C['ink'], max_lines=max_lines, gap=0)
        elif kind == 'chips':
            y = rect.top
            hh = min(22, (rect.height - 3 * 3) // max(1, len(c[1])))
            for t in c[1]:
                r = pygame.Rect(rect.left, y, rect.width, hh)
                pygame.draw.rect(s, C['soft'], r, border_radius=6)
                f = self.font(11)
                ln = wrap(f, t, rect.width - 10)[0]
                if len(wrap(f, t, rect.width - 10)) > 1:
                    ln = ln[:-1] + '…'
                s.blit(f.render(ln, True, C['ink']), (r.left + 5, r.top + (hh - f.get_linesize()) // 2 + 1))
                y += hh + 3
        elif kind == 'height':
            if height_surface is not None:
                hh = rect.height
                k = hh / height_surface.get_height()
                img = pygame.transform.scale(height_surface, (int(height_surface.get_width() * k), hh))
                s.blit(img, img.get_rect(midtop=(rect.centerx, rect.top)))
        elif kind == 'mirror':                                # 사진 찍기 거울 화면 (작은 화면용)
            live = height_surface
            if live is not None:
                k = min(rect.height / live.get_height(), rect.width / live.get_width())
                img = pygame.transform.scale(live, (max(1, int(live.get_width() * k)), max(1, int(live.get_height() * k))))
                r = img.get_rect(center=rect.center)
                s.blit(img, r)
            else:
                r = rect
                pygame.draw.rect(s, C['soft'], r, border_radius=8)
            if len(c) > 2 and c[2]:
                self.text(c[2], (r.centerx, r.top + 12), 14, C['accent'], True, center=True)
            if len(c) > 1 and c[1]:
                self.text(str(c[1]), r.center, 54, C['accent'], True, center=True)
        elif kind == 'fourcut':
            if fourcut is not None:
                k = min(rect.height / fourcut.get_height(), rect.width / fourcut.get_width())
                img = pygame.transform.smoothscale(fourcut, (max(1, int(fourcut.get_width() * k)), max(1, int(fourcut.get_height() * k))))
                r = img.get_rect(center=rect.center)
                s.blit(img, r)
                self.raw_rects.append(r)
