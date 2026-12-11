"""팀 동물 프레임(네 컷) → 위 세 컷만 남긴 2:3 프레임(1200×1800)으로 바꾸기.

    python3 tools/make_3cut_frames.py            # assets/frames/*.png(+json) 을 바꿈. 원본은 assets/frames_4cut/ 에 보관
    python3 tools/make_3cut_frames.py --from-backup   # 보관한 원본에서 다시 만들기

하는 일 (프레임마다)
  1) 4번째 줄(동물 사진 + 사진 자리)을 통째로 빼고, 아래 꾸밈(로고·글씨)은 위로 붙임
  2) 둘레의 흰 여백을 잘라 냄
  3) 가장자리 색을 늘려(복제) 정확히 2:3 으로 맞춘 뒤 1200×1800 으로 키움
  4) 사진 자리(boxes)·줄(cells) 좌표를 새 그림에 맞게 다시 적음 (.json)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import unicodedata

import numpy as np
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FR = os.path.join(BASE, 'assets', 'frames')
BK = os.path.join(BASE, 'assets', 'frames_4cut')
OUT_SIZE = (1200, 1800)


def convert(png: str, js: str):
    im = np.array(Image.open(png).convert('RGBA'))
    d = json.load(open(js, encoding='utf-8'))
    cells = sorted(d['cells'], key=lambda c: c[1])
    boxes = sorted(d['boxes'], key=lambda b: b[1])
    if len(cells) < 4:
        raise ValueError('이미 세 컷이에요')
    H, W = im.shape[:2]
    # 1) 4번째 줄 빼기: [3번째 줄 아래 ~ 4번째 줄 아래] 띠를 잘라 냄
    cut0 = cells[2][1] + cells[2][3]
    cut1 = cells[3][1] + cells[3][3]
    im = np.concatenate([im[:cut0], im[cut1:]], axis=0)
    cells, boxes = cells[:3], boxes[:3]
    # 2) 흰(또는 투명하지 않은 흰) 여백 잘라 내기 — 사진 자리(투명)는 내용으로 침
    rgb, a = im[..., :3].astype(int), im[..., 3]
    content = (a < 200) | (np.abs(rgb - 255).sum(axis=2) > 40)
    ys, xs = np.where(content)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    im = im[y0:y1, x0:x1]
    h, w = im.shape[:2]
    # 3) 2:3 맞추기 — 모자란 쪽에 그 가장자리 배경색(단색)을 붙임.
    #    가장자리 맨 끝의 그림자·흰 줄은 먼저 잘라 냄 (그대로 늘리면 줄무늬가 생김)
    def med(a):
        a = a.reshape(-1, 4)
        a = a[a[:, 3] > 200]
        return np.median(a[:, :3], axis=0) if len(a) else np.array([255, 255, 255])

    def far(a, c):
        return np.abs(med(a) - c).sum() > 45

    tall = h * 2 > w * 3
    if tall:
        k0, k1 = max(1, round(w * 0.006)), max(2, round(w * 0.03))
        cl, cr = med(im[:, k0:k1]), med(im[:, w - k1:w - k0])
        a_, b_ = 0, w
        while a_ < k1 and far(im[:, a_:a_ + 1], cl):
            a_ += 1
        while w - b_ < k1 and far(im[:, b_ - 1:b_], cr):
            b_ -= 1
        im, x0 = im[:, a_:b_], x0 + a_
        h, w = im.shape[:2]
        nw = round(h * 2 / 3)
        pl = (nw - w) // 2
        L = np.zeros((h, pl, 4), np.uint8); L[..., :3] = cl; L[..., 3] = 255
        R = np.zeros((h, nw - w - pl, 4), np.uint8); R[..., :3] = cr; R[..., 3] = 255
        im = np.concatenate([L, im, R], axis=1)
        off = (pl, 0)
    else:
        k0, k1 = max(1, round(h * 0.004)), max(2, round(h * 0.02))
        ct, cb = med(im[k0:k1]), med(im[h - k1:h - k0])
        a_, b_ = 0, h
        while a_ < k1 and far(im[a_:a_ + 1], ct):
            a_ += 1
        while h - b_ < k1 and far(im[b_ - 1:b_], cb):
            b_ -= 1
        im, y0 = im[a_:b_], y0 + a_
        h, w = im.shape[:2]
        nh = round(w * 3 / 2)
        pt = (nh - h) // 2
        T = np.zeros((pt, w, 4), np.uint8); T[..., :3] = ct; T[..., 3] = 255
        B = np.zeros((nh - h - pt, w, 4), np.uint8); B[..., :3] = cb; B[..., 3] = 255
        im = np.concatenate([T, im, B], axis=0)
        off = (0, pt)
    h2, w2 = im.shape[:2]
    sx, sy = OUT_SIZE[0] / w2, OUT_SIZE[1] / h2
    # 투명한 사진 자리의 원래 색(동물 옆 배경색)을 지키려고 색과 투명도를 따로 키움 (RGBA 로 키우면 투명한 곳 색이 검게 됨)
    rgb_ = Image.fromarray(np.ascontiguousarray(im[..., :3])).resize(OUT_SIZE, Image.LANCZOS)
    al_ = Image.fromarray(np.ascontiguousarray(im[..., 3])).resize(OUT_SIZE, Image.LANCZOS)
    out = rgb_.copy()
    out.putalpha(al_)

    def tr(r):
        x, y, bw, bh = r
        return [round((x - x0 + off[0]) * sx), round((y - y0 + off[1]) * sy), round(bw * sx), round(bh * sy)]
    nd = dict(size=list(OUT_SIZE), boxes=[tr(b) for b in boxes], cells=[tr(c) for c in cells],
              source=d.get('source'), cuts=3, from_size=d.get('size'))
    return out, nd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from-backup', action='store_true')
    a = ap.parse_args()
    os.makedirs(BK, exist_ok=True)
    n = 0
    for f in sorted(os.listdir(FR)):
        if not f.endswith('.json'):
            continue
        stem = f[:-5]
        png, js = os.path.join(FR, stem + '.png'), os.path.join(FR, f)
        bpng, bjs = os.path.join(BK, stem + '.png'), os.path.join(BK, f)
        if not os.path.exists(bjs):                       # 원본 보관 (한 번만)
            shutil.copy2(png, bpng)
            shutil.copy2(js, bjs)
        src_png, src_js = (bpng, bjs)                     # 항상 보관한 네 컷 원본에서 만듦
        out, nd = convert(src_png, src_js)
        out.save(png)
        json.dump(nd, open(js, 'w', encoding='utf-8'), ensure_ascii=False)
        n += 1
        print(unicodedata.normalize('NFC', stem), '→', nd['size'], '세 컷')
    print(f'{n}개 바꿈 (원본: {BK})')


if __name__ == '__main__':
    main()
