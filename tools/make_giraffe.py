"""우리 기린(폼보드 머리판 도안 v5)을 화면용 그림 조각으로 만든다.

  python3 tools/make_giraffe.py          → assets/giraffe/*.png  (rsvg-convert 필요: sudo apt install librsvg2-bin)

머리판 도안의 좌표·색을 그대로 썼다. 색을 바꾸려면 아래 Y(노랑)·C(크림)·B(갈색)·LINE(윤곽)만 고치면 된다.
조각: 목(neck) · 귀 왼쪽/오른쪽(ear_l/ear_r, 따로 움직임) · 머리(head) · 눈 8가지 · 입 7가지 · 눈썹 2가지 · 땀/반짝이
화면에서는 조각을 겹쳐 그리며 눈 깜빡임, 말할 때 입 움직임, 기분, 확신할수록 목이 길어지는 효과를 낸다.
"""
import os
import subprocess
import sys

Y, C, B, LINE, INKC, PINK = '#fdbd2e', '#fde3aa', '#b8651b', '#8a5a2b', '#1d1d1f', '#f4a0a0'
HEAD = 'M137.5 45 C185 45 209.5 78 209.5 118 C209.5 165 178 198 137.5 198 C97 198 65.5 165 65.5 118 C65.5 78 90 45 137.5 45 Z'
VB = (20, -5, 235, 215)          # 머리 조각 공통 좌표계 (x, y, w, h)
SCALE = 4                        # 1 단위 = 4px → 머리 그림 약 940×860px (화면에서 줄여 씀)

def svg(body, vb=VB, defs=''):
    x, y, w, h = vb
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w*SCALE}" height="{h*SCALE}" viewBox="{x} {y} {w} {h}">'
            f'<defs><clipPath id="ch"><path d="{HEAD}"/></clipPath>{defs}</defs>{body}</svg>')

EAR_L = (f'<path d="M70 110 C52 90 36 65 40 35 C66 35 92 47 104 67 Z" fill="{Y}" stroke="{LINE}" stroke-width="2" stroke-linejoin="round"/>'
         f'<path d="M72 103 C58 87 48 67 50 47 C68 49 86 57 94 71 Z" fill="{C}"/>')
EAR_R = (f'<path d="M205 110 C223 90 239 65 235 35 C209 35 183 47 171 67 Z" fill="{Y}" stroke="{LINE}" stroke-width="2" stroke-linejoin="round"/>'
         f'<path d="M203 103 C217 87 227 67 225 47 C207 49 189 57 181 71 Z" fill="{C}"/>')
HORNS = (f'<polygon points="118.85,65.55 105.15,68.45 94.15,16.45 107.85,13.55" fill="{Y}" stroke="{LINE}" stroke-width="2"/>'
         f'<polygon points="156.15,65.55 169.85,68.45 180.85,16.45 167.15,13.55" fill="{Y}" stroke="{LINE}" stroke-width="2"/>'
         f'<circle cx="100" cy="11" r="11" fill="{B}" stroke="{LINE}" stroke-width="2"/>'
         f'<circle cx="175" cy="11" r="11" fill="{B}" stroke="{LINE}" stroke-width="2"/>')
HEAD_FILL = (f'<path d="{HEAD}" fill="{Y}"/>'
             f'<g clip-path="url(#ch)"><ellipse cx="137.5" cy="192" rx="82" ry="70" fill="{C}"/>'
             f'<ellipse cx="137.5" cy="85" rx="15" ry="12" fill="{B}"/><ellipse cx="137.5" cy="100" rx="7" ry="8" fill="{B}"/>'
             f'<ellipse cx="68" cy="122" rx="15" ry="28" fill="{B}" transform="rotate(-10 68 122)"/>'
             f'<ellipse cx="207" cy="108" rx="13" ry="20" fill="{B}" transform="rotate(15 207 108)"/>'
             f'<ellipse cx="205" cy="160" rx="12" ry="12" fill="{B}"/>'
             f'<ellipse cx="110" cy="58" rx="22" ry="9" fill="{B}" transform="rotate(-15 110 58)"/>'
             f'<ellipse cx="172" cy="60" rx="14" ry="9" fill="{B}" transform="rotate(20 172 60)"/></g>'
             f'<path d="{HEAD}" fill="none" stroke="{LINE}" stroke-width="2.4"/>'
             f'<ellipse cx="114" cy="152" rx="11" ry="8" fill="{B}" transform="rotate(-15 114 152)"/>'
             f'<ellipse cx="161" cy="152" rx="11" ry="8" fill="{B}" transform="rotate(15 161 152)"/>')
CHEEKS = f'<circle cx="90" cy="134" r="7" fill="{PINK}" fill-opacity=".85"/><circle cx="185" cy="134" r="7" fill="{PINK}" fill-opacity=".85"/>'

def eye(cx, cy, kind):
    k = INKC
    if kind == 'open':
        return (f'<ellipse cx="{cx}" cy="{cy}" rx="12" ry="15" fill="{k}"/>'
                f'<circle cx="{cx-4}" cy="{cy-7}" r="4.5" fill="#fff"/><circle cx="{cx+4}" cy="{cy+8}" r="2" fill="#fff"/>')
    if kind in ('look_l', 'look_r', 'look_u'):
        dx, dy = {'look_l': (-4, 0), 'look_r': (4, 0), 'look_u': (1, -5)}[kind]
        return (f'<ellipse cx="{cx}" cy="{cy}" rx="12" ry="15" fill="{k}"/>'
                f'<circle cx="{cx-4+dx}" cy="{cy-7+dy}" r="4.5" fill="#fff"/><circle cx="{cx+4+dx}" cy="{cy+8+dy}" r="2" fill="#fff"/>')
    if kind == 'half':
        return (f'<path d="M{cx-12} {cy} A12 9 0 0 0 {cx+12} {cy} Z" fill="{k}"/>'
                f'<circle cx="{cx-3}" cy="{cy+3}" r="2.5" fill="#fff"/>'
                f'<path d="M{cx-13} {cy} L{cx+13} {cy}" stroke="{k}" stroke-width="2.6" stroke-linecap="round"/>')
    if kind == 'closed':
        return f'<path d="M{cx-12} {cy+1} Q{cx} {cy+9} {cx+12} {cy+1}" fill="none" stroke="{k}" stroke-width="3.4" stroke-linecap="round"/>'
    if kind == 'happy':
        return f'<path d="M{cx-12} {cy+5} Q{cx} {cy-11} {cx+12} {cy+5}" fill="none" stroke="{k}" stroke-width="4" stroke-linecap="round"/>'
    if kind == 'big':
        return (f'<ellipse cx="{cx}" cy="{cy}" rx="14" ry="18" fill="#fff" stroke="{k}" stroke-width="2.4"/>'
                f'<circle cx="{cx}" cy="{cy+1}" r="7" fill="{k}"/><circle cx="{cx-2}" cy="{cy-2}" r="2.2" fill="#fff"/>')
    if kind == 'star':
        import math
        pts = []
        for i in range(10):
            r = 15 if i % 2 == 0 else 6.5
            a = -math.pi / 2 + i * math.pi / 5
            pts.append(f'{cx + r*math.cos(a):.1f},{cy + r*math.sin(a):.1f}')
        return f'<polygon points="{" ".join(pts)}" fill="#ffd23f" stroke="{k}" stroke-width="2" stroke-linejoin="round"/>'
    if kind == 'dizzy':
        return (f'<path d="M{cx} {cy} m-2 0 a2 2 0 1 1 4 0 a5 5 0 1 1 -10 0 a8 8 0 1 1 16 0 a11 11 0 1 1 -22 0" '
                f'fill="none" stroke="{k}" stroke-width="2.6" stroke-linecap="round"/>')
    raise ValueError(kind)

EYES = ['open', 'half', 'closed', 'happy', 'look_l', 'look_r', 'look_u', 'big', 'star', 'dizzy']
MOUTH = {
    'smile': f'<path d="M127 174 Q137.5 186 148 174" fill="none" stroke="{INKC}" stroke-width="2.6" stroke-linecap="round"/>',
    'talk1': f'<path d="M128 174 Q137.5 188 147 174 Z" fill="#7a2e22" stroke="{INKC}" stroke-width="2.2" stroke-linejoin="round"/>',
    'talk2': (f'<path d="M126 172 Q137.5 196 149 172 Z" fill="#7a2e22" stroke="{INKC}" stroke-width="2.2" stroke-linejoin="round"/>'
              f'<path d="M131 183 Q137.5 179 144 183 Q137.5 192 131 183 Z" fill="#e8737a"/>'),
    'grin': (f'<path d="M121 171 Q137.5 200 154 171 Z" fill="#7a2e22" stroke="{INKC}" stroke-width="2.4" stroke-linejoin="round"/>'
             f'<path d="M129 185 Q137.5 179 146 185 Q137.5 195 129 185 Z" fill="#e8737a"/>'
             f'<path d="M123 172 L152 172 L150 176 L125 176 Z" fill="#fff"/>'),
    'o': f'<ellipse cx="137.5" cy="179" rx="6" ry="7.5" fill="#7a2e22" stroke="{INKC}" stroke-width="2.2"/>',
    'sad': f'<path d="M127 182 Q137.5 172 148 182" fill="none" stroke="{INKC}" stroke-width="2.6" stroke-linecap="round"/>',
    'wavy': f'<path d="M124 178 q3.5 -4 7 0 t7 0 t7 0 t7 0" fill="none" stroke="{INKC}" stroke-width="2.4" stroke-linecap="round"/>',
}
BROWS = {
    'think': (f'<path d="M92 86 Q104 80 116 88" fill="none" stroke="{LINE}" stroke-width="3.4" stroke-linecap="round"/>'
              f'<path d="M159 80 Q171 70 183 78" fill="none" stroke="{LINE}" stroke-width="3.4" stroke-linecap="round"/>'),
    'sad': (f'<path d="M92 88 Q104 80 116 84" fill="none" stroke="{LINE}" stroke-width="3.4" stroke-linecap="round" transform="rotate(-12 104 84)"/>'
            f'<path d="M159 84 Q171 80 183 88" fill="none" stroke="{LINE}" stroke-width="3.4" stroke-linecap="round" transform="rotate(12 171 84)"/>'),
}
EXTRA = {
    'blush': f'<ellipse cx="88" cy="136" rx="14" ry="8" fill="#ff7f8a" fill-opacity=".55"/><ellipse cx="187" cy="136" rx="14" ry="8" fill="#ff7f8a" fill-opacity=".55"/>',
    'sweat': '<path d="M214 72 C206 86 206 94 214 96 C222 94 222 86 214 72 Z" fill="#8fd3ff" stroke="#3d8fc4" stroke-width="1.6"/>'
             '<ellipse cx="211" cy="88" rx="2" ry="3" fill="#fff"/>',
}
# 목: 머리 아래(턱 y≈170)부터 아주 길게. 화면에서는 위쪽부터 필요한 만큼만 잘라 쓴다.
NECK_VB = (90, 160, 95, 600)
def neck():
    spots = []
    import random
    rng = random.Random(7)
    y = 205
    side = 0
    while y < 750:
        x = 112 + (side % 2) * 34 + rng.uniform(-4, 4)
        rx, ry = rng.uniform(10, 14), rng.uniform(12, 17)
        spots.append(f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{B}" transform="rotate({rng.uniform(-20,20):.0f} {x:.1f} {y:.1f})"/>')
        y += rng.uniform(30, 40)
        side += 1
    mane = ''.join(f'<path d="M172 {yy} q9 8 0 18" fill="{B}" stroke="{LINE}" stroke-width="1.4"/>' for yy in range(200, 760, 20))
    body = (f'<clipPath id="nk"><rect x="102" y="160" width="72" height="610" rx="4"/></clipPath>'
            f'{mane}<rect x="102" y="160" width="72" height="610" fill="{Y}" stroke="{LINE}" stroke-width="2.4"/>'
            f'<g clip-path="url(#nk)"><rect x="104" y="160" width="20" height="610" fill="#ffd36a" opacity=".55"/>{"".join(spots)}</g>')
    return svg(body, NECK_VB)

def main():
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(base, 'assets', 'giraffe')
    os.makedirs(out, exist_ok=True)
    parts = {'head': svg(HORNS + HEAD_FILL), 'cheeks': svg(CHEEKS), 'ear_l': svg(EAR_L), 'ear_r': svg(EAR_R), 'neck': neck()}
    for k in EYES:
        parts[f'eyes_{k}'] = svg(eye(104, 110, k) + eye(171, 110, k))
    for k, v in MOUTH.items():
        parts[f'mouth_{k}'] = svg(v)
    for k, v in BROWS.items():
        parts[f'brows_{k}'] = svg(v)
    for k, v in EXTRA.items():
        parts[k] = svg(v)
    # 미리 보기용 전체 모습 하나
    parts['_preview'] = svg(EAR_L + EAR_R + HORNS + HEAD_FILL + CHEEKS + eye(104, 110, 'open') + eye(171, 110, 'open') + MOUTH['smile'])
    for name, s in parts.items():
        p = os.path.join(out, name + '.png')
        subprocess.run(['rsvg-convert', '-o', p], input=s.encode(), check=True)
    print(f'{len(parts)}개 조각 → {out}')

if __name__ == '__main__':
    sys.exit(main())
