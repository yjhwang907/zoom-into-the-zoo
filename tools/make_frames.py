"""기본 동물 프레임 만들기: assets/frames/{동물 이름}.png (23마리) + default.png

  python3 tools/make_frames.py            없는 것만 만들기
  python3 tools/make_frames.py --force    전부 다시 만들기 (팀이 직접 그린 프레임도 덮어쓰니 주의!)

직접 그린 프레임으로 바꾸려면: 1200×1800 PNG, 사진 칸 4개(animal20q/frames.py 의 CELLS 좌표)는 투명하게.
같은 이름(예: 곰.png)으로 assets/frames 에 넣으면 된다. 좌표 안내 그림: assets/frames/_guide.png
"""
import argparse
import os
import sys

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import pygame                                       # noqa: E402
from animal20q import frames as FR                  # noqa: E402
from animal20q.data_loader import load              # noqa: E402
from animal20q.textutil import fill                 # noqa: E402
from animal20q.ui import find_font                  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    pygame.init()
    data = load(os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    out = os.path.join(BASE, 'assets', 'frames')
    os.makedirs(out, exist_ok=True)
    fb, fr = find_font(True) or find_font(False), find_font(False)
    mp = os.path.join(BASE, 'assets', 'giraffe', '_preview.png')
    mascot = pygame.image.load(mp) if os.path.exists(mp) else None
    title = data.line('마무리', '사진 제목')[0]
    sub = data.line('마무리', '사진 부제')[0]
    made = 0
    for name in [g.name for g in data.groups] + [None]:
        p = os.path.join(out, f'{name or "default"}.png')
        if os.path.exists(p) and not a.force:
            continue
        ap_ = os.path.join(BASE, 'assets', 'animals', f'{name}.png')
        animal = pygame.image.load(ap_) if name and os.path.exists(ap_) else None
        shown = name or data.line('마무리', '비밀 동물')[0]
        surf = FR.draw_frame(name, fill(title, None, 이름=shown), sub, fb, fr, mascot, animal)
        pygame.image.save(surf, p)
        made += 1
    # 직접 그릴 사람을 위한 좌표 안내
    g = pygame.Surface(FR.SIZE)
    g.fill((255, 255, 255))
    f = pygame.font.Font(fb, 40) if fb else pygame.font.Font(None, 40)
    for k, c in enumerate(FR.CELLS):
        pygame.draw.rect(g, (255, 120, 120), c, 6)
        t = f.render(f'사진 {k + 1}: x{c.x} y{c.y} {c.w}×{c.h} (투명)', True, (200, 40, 40))
        g.blit(t, t.get_rect(center=c.center))
    t = f.render('1200×1800 PNG · 빨간 칸 = 투명(알파 0)', True, (40, 40, 40))
    g.blit(t, t.get_rect(midtop=(600, 60)))
    pygame.image.save(g, os.path.join(out, '_guide.png'))
    print(f'프레임 {made}개 만듦 → {out}')


if __name__ == '__main__':
    main()
