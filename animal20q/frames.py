"""동물별 사진 프레임 (세 컷 사진 + 프레임 → 인쇄용 한 장, 2:3).

프레임 파일:  assets/frames/{동물 이름}.png   예) assets/frames/곰.png, assets/frames/물개·물범.png
  - 팀 디자인 프레임(HAPPY ZOO): tools/import_frames.py 로 넣은 네 컷 원본(assets/frames_4cut/)을
    tools/make_3cut_frames.py 로 '위 세 컷만 남긴 1200×1800(2:3)' 으로 바꿔 씀. 같은 이름의 .json 에 사진 자리(boxes 3개).
  - 없으면 assets/frames/default.png, 그것도 없으면 프로그램이 그 자리에서 그린다.
  - 크기 1200×1800 (2:3 세로, 샤오미 포토 프린터 2×3인치 종이 비율). 다른 크기면 그 크기로 늘려 맞춘다.
  - 사진 3장이 들어갈 칸(CELLS)은 투명하게 비워 둔다(알파 0). 칸 밖은 마음대로 꾸며도 된다.
  - 팀이 직접 그린 프레임으로 바꾸려면 같은 이름으로 덮어쓰기만 하면 된다 (tools/make_frames.py 로 기본 프레임 다시 만들기).

사진은 메모리에서만 합성한다. 인쇄할 때만 임시 JPG가 생기고, 인쇄가 끝나거나 세션이 끝나면 지운다(printer.py).
"""
from __future__ import annotations

import colorsys
import os

import pygame

SIZE = (1200, 1800)
N_CUTS = 3                         # 동물 세컷 (위에서부터 세 줄)
M, GAP, TOP, BOTTOM = 60, 28, 270, 290
_CW = SIZE[0] - 2 * M
_CH = (SIZE[1] - TOP - BOTTOM - GAP * (N_CUTS - 1)) // N_CUTS
CELLS = [pygame.Rect(M, TOP + k * (_CH + GAP), _CW, _CH) for k in range(N_CUTS)]
RADIUS = 28


def frame_path(asset_dir: str, name: str | None) -> str | None:
    """동물 이름 → 쓸 프레임 파일 (없으면 default.png, 그것도 없으면 None)."""
    d = os.path.join(asset_dir, 'frames')
    from .paths import find
    for n in ([name] if name else []) + ['default']:
        p = find(d, f'{n}.png')                   # 맥에서 옮긴 한글 이름(NFD)도 찾음
        if p:
            return p
    return None


def theme(name: str | None):
    """동물마다 다른 색 (이름으로 정해져서 늘 같은 색)."""
    if not name:
        return (243, 176, 64), (255, 247, 228), (122, 78, 28)
    h = (sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 360) / 360
    main = tuple(int(v * 255) for v in colorsys.hls_to_rgb(h, 0.62, 0.70))
    light = tuple(int(v * 255) for v in colorsys.hls_to_rgb(h, 0.94, 0.65))
    dark = tuple(int(v * 255) for v in colorsys.hls_to_rgb(h, 0.28, 0.55))
    return main, light, dark


def _font(path, size):
    try:
        return pygame.font.Font(path, size) if path else pygame.font.SysFont('notosanscjkkr,nanumgothic,applesdgothicneo,sans', size)
    except Exception:
        return pygame.font.Font(None, size)


def draw_frame(name: str | None, title: str, sub: str, font_bold=None, font_reg=None, mascot: pygame.Surface | None = None,
               animal: pygame.Surface | None = None) -> pygame.Surface:
    """기본 프레임 그리기 (투명 사진 칸 3개). tools/make_frames.py 와 프레임 파일이 없을 때 같이 쓴다."""
    W, H = SIZE
    main, light, dark = theme(name)
    s = pygame.Surface(SIZE, pygame.SRCALPHA)
    s.fill(light + (255,))
    # 물방울 무늬 (기린 무늬 느낌)
    dots = pygame.Surface(SIZE, pygame.SRCALPHA)        # 반투명 무늬는 따로 그려서 섞기 (배경은 불투명 유지)
    for i in range(0, W + 120, 120):
        for j, y in enumerate(range(0, H + 120, 120)):
            x = i + (60 if j % 2 else 0)
            pygame.draw.circle(dots, main + (60,), (x, y), 30)
    s.blit(dots, (0, 0))
    pygame.draw.rect(s, main + (255,), s.get_rect(), 26, border_radius=48)
    pygame.draw.rect(s, (255, 255, 255, 255), s.get_rect().inflate(-26, -26), 8, border_radius=40)
    # 머리글: 게임 이름 + 동물 이름
    fb = _font(font_bold, 64)
    t = fb.render('Guess My Animal!', True, dark)
    s.blit(t, t.get_rect(midtop=(W // 2, 34)))
    tag = _font(font_bold, 54).render(name or '?', True, (255, 255, 255))
    r = tag.get_rect(midtop=(W // 2, 160)).inflate(70, 18)
    pygame.draw.rect(s, dark + (255,), r, border_radius=r.height // 2)
    s.blit(tag, tag.get_rect(center=r.center))
    # 사진 칸: 흰 테두리 + 투명 구멍
    for c in CELLS:
        pygame.draw.rect(s, (255, 255, 255, 255), c.inflate(20, 20), border_radius=RADIUS + 8)
    for c in CELLS:
        hole = pygame.Surface(c.size, pygame.SRCALPHA)
        hole.fill((0, 0, 0, 0))
        mask = pygame.Surface(c.size, pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=RADIUS)
        # 둥근 모서리 밖은 흰색으로 남기고 안쪽만 투명
        corner = pygame.Surface(c.size, pygame.SRCALPHA)
        corner.fill((255, 255, 255, 255))
        corner.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
        s.fill((0, 0, 0, 0), c)
        s.blit(corner, c.topleft)
    # 바닥글: 제목·부제 + 마스코트/동물 그림
    y0 = CELLS[-1].bottom + 34
    t1 = _font(font_bold, 52).render(title, True, dark)
    t2 = _font(font_reg, 34).render(sub, True, dark)
    s.blit(t1, t1.get_rect(midtop=(W // 2, y0 + 20)))
    s.blit(t2, t2.get_rect(midtop=(W // 2, y0 + 92)))
    for img, cx in ((mascot, 150), (animal, W - 150)):
        if img is not None:
            iw, ih = img.get_size()
            k = 200 / max(iw, ih)
            im = pygame.transform.smoothscale(img, (max(1, int(iw * k)), max(1, int(ih * k))))
            s.blit(im, im.get_rect(center=(cx, H - 120)))
    return s


def layout(path: str | None):
    """프레임 옆 .json → [pygame.Rect × 3] (사진 자리) 또는 None (기본 배치 CELLS)"""
    if not path:
        return None
    jp = os.path.splitext(path)[0] + '.json'
    try:
        import json
        d = json.load(open(jp, encoding='utf-8'))
        boxes = [pygame.Rect(*b) for b in d['boxes']]
        return boxes[:N_CUTS] if len(boxes) >= N_CUTS else None
    except Exception:
        return None


def cell_colors(frame: pygame.Surface | None, boxes):
    """프레임 칸마다 사진 자리(투명하게 뚫린 곳)의 원래 배경색 = 동물 옆 빈 배경과 같은 단색.
    tools/import_frames.py 는 투명하게만 하고 색(RGB)은 그대로 두므로 그 색을 읽는다."""
    if frame is None or not boxes:
        return None
    try:
        import numpy as np
        rgb = pygame.surfarray.array3d(frame)
        al = pygame.surfarray.array_alpha(frame)
        out = []
        for b in boxes:
            sub = rgb[b.left:b.right, b.top:b.bottom].reshape(-1, 3)
            a = al[b.left:b.right, b.top:b.bottom].reshape(-1)
            px = sub[a < 10] if (a < 10).sum() > 100 else sub
            out.append(tuple(int(v) for v in np.median(px, axis=0)))
        return out
    except Exception:
        return None


def load_frame(path: str | None) -> pygame.Surface | None:
    if not path:
        return None
    try:
        img = pygame.image.load(path)
        img = img.convert_alpha() if pygame.display.get_init() and pygame.display.get_surface() else img
        if layout(path) is None and img.get_size() != SIZE:        # 사진 자리 정보가 없으면 기본 크기로
            img = pygame.transform.smoothscale(img, SIZE)
        return img
    except Exception:
        return None


def compose(photos: list, frame: pygame.Surface | None, pose_bg=None, boxes=None) -> pygame.Surface:
    """사진 3장(pygame Surface)을 사진 자리에 꽉 차게(가운데 자르기) 넣고 프레임을 위에 덮는다.
    boxes 가 없으면 기본 배치(1200×1800, CELLS)."""
    size = frame.get_size() if (frame is not None and boxes) else SIZE
    cells = boxes or CELLS
    out = pygame.Surface(size)
    out.fill((255, 255, 255))
    for k, c in enumerate(cells):
        if pose_bg:
            out.fill(pose_bg[k % len(pose_bg)], c)
        if k < len(photos) and photos[k] is not None:
            ph = photos[k]
            pw, phh = ph.get_size()
            sc = max(c.width / pw, c.height / phh)
            img = pygame.transform.smoothscale(ph, (max(1, int(pw * sc)), max(1, int(phh * sc))))
            sub = pygame.Surface(c.size)
            sub.blit(img, ((c.width - img.get_width()) // 2, (c.height - img.get_height()) // 2))
            out.blit(sub, c)
    if frame is not None:
        out.blit(frame, (0, 0))
    return out
