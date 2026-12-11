"""팀이 디자인한 동물 네컷 프레임 → 게임용 프레임 (assets/frames/{동물}.png + .json)

  python3 tools/import_frames.py ~/Downloads/동물네컷

원본 프레임: 세로로 칸 4개, 칸마다 왼쪽에 동물 사진, 오른쪽은 빈 배경 (투명 부분 없음).
이 도구가 하는 일
  1) 칸 4개 찾기: 프레임 바탕색도 아니고 검은 테두리도 아닌 큰 덩어리 4개
  2) 칸마다 배경색(오른쪽 끝에서 잼)과 다른 픽셀 = 동물 → 동물은 그대로 두고
  3) 칸의 오른쪽(왼쪽에서 38%부터) 배경 부분을 투명하게 뚫음 → 아이 사진이 동물 '옆에' 보이고, 겹치면 동물이 앞
  4) 사진 자리(뚫린 곳을 감싸는 상자)를 .json 에 저장 → animal20q/frames.py 가 그 자리에 사진을 넣음
파일 이름이 게임의 동물 이름과 다르면 NAMES 표로 맞춘다 (예: 거북이 → 거북, 고슴도치 → 포큐파인).
확인용 미리보기: docs/프레임_미리보기.png
"""
import json
import os
import sys
import unicodedata

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, 'assets', 'frames')
NAMES = {'거북이': '거북', '물범': '물개·물범', '수달인듯': '수달', '말(이히힝)': '말', '고슴도치': '포큐파인'}
PHOTO_FROM = 0.38          # 칸 왼쪽에서 이 비율부터 아이 사진 자리


def runs(flags, min_len=1):
    """참인 구간들의 [시작, 끝)"""
    out, st = [], None
    for i, v in enumerate(list(flags) + [False]):
        if v and st is None:
            st = i
        elif not v and st is not None:
            if i - st >= min_len:
                out.append((st, i))
            st = None
    return out


def cells_by_lines(rgb):
    """검은(진한) 테두리 선으로 칸 찾기: 가로선 5개 + 세로선 2개"""
    H, W, _ = rgb.shape
    dark = rgb.astype(int).sum(axis=2) < 200
    mid = dark[:, int(W * .3):int(W * .7)].mean(axis=1)
    hl = runs(mid > 0.6)
    if len(hl) < 5:
        return []
    ys = [(a + b) / 2 for a, b in hl]
    # 간격이 비슷한 연속 5개를 고름
    best = None
    for i in range(len(hl) - 4):
        gaps = np.diff(ys[i:i + 5])
        if gaps.min() > H * 0.08 and gaps.max() < gaps.min() * 1.3:
            best = hl[i:i + 5]
    if best is None:
        return []
    y_top, y_bot = best[0][1], best[-1][0]
    colf = dark[y_top:y_bot].mean(axis=0)
    vl = runs(colf > 0.6)
    if len(vl) < 2:
        return []
    x0, x1 = vl[0][1], vl[-1][0]
    if x1 - x0 < W * 0.4:
        return []
    return [[int(x0), int(best[k][1]), int(x1 - x0), int(best[k + 1][0] - best[k][1])] for k in range(4)]


def cells_of_color(rgb):
    H, W, _ = rgb.shape
    edge = np.concatenate([rgb[:, :6].reshape(-1, 3), rgb[:, -6:].reshape(-1, 3)])
    frame_col = np.median(edge, axis=0)
    diff = np.abs(rgb.astype(int) - frame_col).sum(axis=2)
    dark = rgb.max(axis=2) < 70
    mask = (diff > 45) & ~dark
    mask = ndimage.binary_opening(mask, iterations=2)
    lab, n = ndimage.label(mask)
    boxes = []
    for sl in ndimage.find_objects(lab):
        y0, y1, x0, x1 = sl[0].start, sl[0].stop, sl[1].start, sl[1].stop
        w, h = x1 - x0, y1 - y0
        if w > W * 0.4 and H * 0.08 < h < H * 0.4:
            boxes.append([x0, y0, w, h])
    boxes.sort(key=lambda b: b[1])
    return boxes


def cut(rgb, alpha, box):
    x, y, w, h = box
    m = 4
    cell = rgb[y + m:y + h - m, x + m:x + w - m].astype(int)
    bg = np.median(cell[:, -max(6, w // 12):].reshape(-1, 3), axis=0)            # 오른쪽 끝 = 빈 배경
    d = np.abs(cell - bg).sum(axis=2)
    noise = float(np.percentile(np.abs(cell[:, -max(6, w // 12):] - bg).sum(axis=2), 95))
    animal = d > max(22.0, noise * 1.6)                                              # 배경 얼룩보다 확실히 다른 곳
    animal = ndimage.binary_closing(animal, iterations=3)
    animal = ndimage.binary_fill_holes(animal)
    lab, n = ndimage.label(animal)                                                  # 작은 얼룩은 버림
    if n:
        sizes = ndimage.sum(animal, lab, range(1, n + 1))
        animal = np.isin(lab, [i + 1 for i, s in enumerate(sizes) if s > 0.01 * animal.size])
    hole = ~animal
    hole[:, :int((w - 2 * m) * PHOTO_FROM)] = False
    soft = Image.fromarray((hole * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.5))
    a = 255 - np.array(soft)
    sub = alpha[y + m:y + h - m, x + m:x + w - m]
    sub[:] = np.minimum(sub, a)
    px0 = x + m + int((w - 2 * m) * PHOTO_FROM)
    return [int(px0), int(y + m), int(x + w - m - px0), int(h - 2 * m)], float(animal.mean())


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser('~/Downloads/동물네컷')
    os.makedirs(OUT, exist_ok=True)
    done, previews = [], []
    for f in sorted(os.listdir(src)):
        if not f.lower().endswith('.png'):
            continue
        stem = unicodedata.normalize('NFC', os.path.splitext(f)[0])
        name = NAMES.get(stem, stem)
        im = Image.open(os.path.join(src, f)).convert('RGB')
        rgb = np.array(im)
        boxes = cells_by_lines(rgb)
        if len(boxes) != 4:
            boxes = cells_of_color(rgb)          # 테두리 선이 없는 프레임 (칸이 바탕색과 다름)
        if len(boxes) != 4:
            print(f'  ✗ {f}: 칸을 {len(boxes)}개 찾음 (4개여야 함) → 건너뜀')
            continue
        alpha = np.full(rgb.shape[:2], 255, np.uint8)
        photo_boxes = []
        for b in boxes:
            pb, frac = cut(rgb, alpha, b)
            photo_boxes.append(pb)
        out = Image.fromarray(np.dstack([rgb, alpha]), 'RGBA')
        out.save(os.path.join(OUT, f'{name}.png'))
        json.dump(dict(size=list(im.size), boxes=photo_boxes, cells=boxes, source=f),
                  open(os.path.join(OUT, f'{name}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        done.append(name)
        # 미리보기: 회색 줄무늬 사진을 넣어 봄
        test = Image.new('RGB', im.size, (120, 170, 220))
        for k, (x, y, w, h) in enumerate(photo_boxes):
            test.paste((90 + 30 * k, 140, 200), (x, y, x + w, y + h))
        test.paste(out, (0, 0), out)
        previews.append(test.resize((int(im.width * 520 / im.height), 520)))
        print(f'  ✓ {f} → {name}.png  {im.size[0]}×{im.size[1]}')
    if previews:
        cols = 8
        rows = (len(previews) + cols - 1) // cols
        cw = max(p.width for p in previews) + 8
        sheet = Image.new('RGB', (cw * cols, 528 * rows), 'white')
        for i, p in enumerate(previews):
            sheet.paste(p, ((i % cols) * cw, (i // cols) * 528))
        sheet.save(os.path.join(BASE, 'docs', '프레임_미리보기.png'))
    print(f'{len(done)}개 → {OUT}')


if __name__ == '__main__':
    main()
