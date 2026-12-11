"""샤오미 포토 프린터 자동 인쇄 '누를 곳' 기록하기 (라즈베리파이에서 한 번만).

  cd ~/animal20q
  sudo systemctl stop animal20q                  # 게임은 잠깐 끄고
  .venv/bin/python tools/record_print_taps.py    # 기록
  .venv/bin/python tools/record_print_taps.py --test   # 기록한 대로 한 번 눌러 보기 (사진 1장 인쇄됨)
  sudo systemctl start animal20q

하는 일
  1) 시험 사진 한 장을 탭 갤러리에 넣고, Xiaomi Home 을 처음부터(강제 종료 후) 연다 — 게임에서 [출력하기]를 누를 때와 똑같이
  2) 직원이 탭에서 평소처럼 [프린터 → 사진 인쇄 → 맨 위 사진 → … → 인쇄]까지 손으로 누른다
  3) 그동안 탭 터치를 `adb shell getevent` 로 엿들어서 '어디를 몇 초 뒤에 눌렀는지' 를 저장
     → ~/.animal20q/printer_taps.json  (게임의 printer.py 가 다음부터 이대로 자동으로 누름)
누른 곳만 저장하고 화면·사진은 저장하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
PKG = 'com.xiaomi.smarthome'
TAB_DIR = '/sdcard/Pictures/Animal20Q'


def adb(*a, timeout=15):
    return subprocess.run([shutil.which('adb') or 'adb', *a], capture_output=True, text=True, timeout=timeout)


# ---------------------------------------------------------------------- 화면·터치 정보
def touch_device(getevent_p: str):
    """`getevent -pl` 출력 → (장치 경로, x 최대, y 최대). 터치스크린 = ABS_MT_POSITION_X 가 있는 장치."""
    dev, best = None, None
    for block in re.split(r'\nadd device \d+: ', '\n' + getevent_p):
        m = re.match(r'\s*(/dev/input/event\d+)', block)
        if not m:
            continue
        mx = re.search(r'ABS_MT_POSITION_X\s*:.*?max (\d+)', block)
        my = re.search(r'ABS_MT_POSITION_Y\s*:.*?max (\d+)', block)
        if mx and my:
            cand = (m.group(1), int(mx.group(1)), int(my.group(1)))
            if 'touch' in block.lower() or best is None:
                best = cand
    return best


def screen_size(wm: str):
    """`wm size` → 자연 방향(세로) 화면 크기. Override 가 있으면 그것."""
    m = re.search(r'Override size:\s*(\d+)x(\d+)', wm) or re.search(r'Physical size:\s*(\d+)x(\d+)', wm)
    return (int(m.group(1)), int(m.group(2))) if m else None


def rotation(text: str) -> int:
    m = re.search(r'SurfaceOrientation:\s*(\d)', text) or re.search(r'mCurrentRotation=ROTATION_(\d+)', text) \
        or re.search(r'mRotation=(\d)', text)
    if not m:
        return 0
    v = int(m.group(1))
    return v // 90 if v >= 90 else v


def to_display(rx, ry, maxx, maxy, size, rot):
    """터치 원값(자연 방향) → 지금 화면 방향의 `input tap` 좌표"""
    W, H = size
    x = rx * W / (maxx + 1)
    y = ry * H / (maxy + 1)
    if rot == 1:
        return y, W - x
    if rot == 2:
        return W - x, H - y
    if rot == 3:
        return H - y, x
    return x, y


def parse_getevent(lines, maxx, maxy, size, rot, t0):
    """`getevent -lt <장치>` 줄들 → [{'x','y','t'(시작 후 초), 'x2','y2','dur'}] (손가락 한 번 = 한 개)"""
    out, cur, x, y = [], None, None, None
    for ln in lines:
        m = re.match(r'\[\s*([\d.]+)\]\s+(\S+)\s+(\S+)\s+(\S+)', ln)
        if not m:
            continue
        ts, typ, code, val = float(m.group(1)), m.group(2), m.group(3), m.group(4)
        if code == 'ABS_MT_POSITION_X':
            x = int(val, 16)
            if cur is not None and cur.get('rx') is None:
                cur['rx'] = x
        elif code == 'ABS_MT_POSITION_Y':
            y = int(val, 16)
            if cur is not None and cur.get('ry') is None:
                cur['ry'] = y
        down = (code == 'BTN_TOUCH' and val == 'DOWN') or (code == 'ABS_MT_TRACKING_ID' and val != 'ffffffff')
        up = (code == 'BTN_TOUCH' and val == 'UP') or (code == 'ABS_MT_TRACKING_ID' and val == 'ffffffff')
        if down and cur is None:
            cur = dict(ts=ts, rx=None, ry=None)
        elif up and cur is not None:
            rx0 = cur['rx'] if cur['rx'] is not None else x
            ry0 = cur['ry'] if cur['ry'] is not None else y
            if rx0 is not None and ry0 is not None and x is not None and y is not None:
                x1, y1 = to_display(rx0, ry0, maxx, maxy, size, rot)
                x2, y2 = to_display(x, y, maxx, maxy, size, rot)
                out.append(dict(x=round(x1), y=round(y1), x2=round(x2), y2=round(y2),
                                t=cur['ts'] - t0, dur=max(0.05, ts - cur['ts'])))
            cur = None
    return out


def to_taps(touches, start_ts, slack=1.0):
    """손가락 기록 → printer_taps.json 형식 (wait = 다음 누름까지 기다릴 초, 실제보다 넉넉하게)"""
    taps = []
    for i, t in enumerate(touches):
        nxt = touches[i + 1]['t'] if i + 1 < len(touches) else t['t'] + 3.0
        item = dict(x=t['x'], y=t['y'], wait=round(min(15.0, max(1.5, nxt - t['t'] - t['dur'] + slack)), 1),
                    what=f'{i + 1}번째 누름')
        if abs(t['x2'] - t['x']) + abs(t['y2'] - t['y']) > 40:          # 밀기(스크롤)
            item.update(x2=t['x2'], y2=t['y2'], ms=int(t['dur'] * 1000), what=f'{i + 1}번째 밀기')
        taps.append(item)
    first = touches[0]['t'] if touches else 4.0
    return dict(wait_first=round(max(2.0, first + slack), 1), taps=taps, force_stop=True,
                recorded=time.strftime('%Y-%m-%d %H:%M'))


# ---------------------------------------------------------------------- 실행
def prepare_tab(test_jpg):
    """게임의 [출력하기]와 똑같이: 사진 넣기 → 갤러리 갱신 → Xiaomi Home 처음부터 열기"""
    name = os.path.basename(test_jpg)
    adb('shell', 'mkdir', '-p', TAB_DIR)
    adb('push', test_jpg, f'{TAB_DIR}/{name}', timeout=40)
    adb('shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', f'file://{TAB_DIR}/{name}')
    adb('shell', 'content', 'call', '--method', 'scan_volume', '--uri', 'content://media', '--arg', 'external_primary')
    adb('shell', 'am', 'force-stop', PKG)
    time.sleep(1)
    adb('shell', 'monkey', '-p', PKG, '-c', 'android.intent.category.LAUNCHER', '1')
    return f'{TAB_DIR}/{name}'


def make_test_jpg():
    import pygame
    from animal20q import frames as FR
    pygame.init()
    fp = FR.frame_path(os.path.join(BASE, 'assets'), '곰')
    fr = FR.load_frame(fp)
    img = FR.compose([], fr, [(230, 230, 230)] * 4, FR.layout(fp))
    p = os.path.join('/tmp', time.strftime('animal20q_test_%H%M%S.jpg'))
    pygame.image.save(img, p)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.expanduser('~/.animal20q/printer_taps.json'))
    ap.add_argument('--test', action='store_true', help='기록한 대로 한 번 눌러 보기')
    ap.add_argument('--landscape', action='store_true', help='기록 전에 탭 화면을 가로로 고정')
    a = ap.parse_args()
    if not shutil.which('adb'):
        sys.exit('adb 가 없어요 (scripts/setup.sh 를 먼저)')
    # 게임을 멈추면 게임이 띄운 adb 도 같이 꺼지므로, 다시 켜고 탭이 보일 때까지 잠깐 기다린다
    adb('start-server', timeout=20)
    out = ''
    for _ in range(20):
        out = adb('devices').stdout
        if any(ln.strip().endswith('device') for ln in out.splitlines()[1:]):
            break
        time.sleep(1)
    else:
        why = '탭에서 "USB 디버깅 허용"을 눌러 주세요' if 'unauthorized' in out else '케이블·"USB 디버깅 허용" 확인'
        sys.exit(f'탭이 USB로 안 보여요 (adb devices) — {why}')
    jpg = make_test_jpg()

    if a.test:
        d = json.load(open(a.out, encoding='utf-8'))
        print(f"기록한 {len(d['taps'])}번을 그대로 눌러 볼게요 (시험 사진이 1장 인쇄돼요)")
        remote = prepare_tab(jpg)
        time.sleep(d.get('wait_first', 4))
        now = rotation(adb('shell', 'dumpsys', 'input').stdout + adb('shell', 'dumpsys', 'window', 'displays').stdout)
        if 'rotation' in d and now != d['rotation']:
            print(f"※ 지금 탭 방향({now * 90}°)이 기록할 때({d['rotation'] * 90}°)와 달라요 → 누를 곳이 어긋나요. 탭을 기록할 때 방향으로 두세요.")
        for t in d['taps']:
            if 'x2' in t:
                adb('shell', 'input', 'swipe', str(t['x']), str(t['y']), str(t['x2']), str(t['y2']), str(t.get('ms', 300)))
            else:
                adb('shell', 'input', 'tap', str(t['x']), str(t['y']))
            print(f"  {t['what']}: ({t['x']}, {t['y']}) → {t['wait']}초 기다림")
            time.sleep(t['wait'])
        print('끝! 사진이 나오면 성공이에요. 안 나왔으면 다시 기록해 주세요.')
        input('탭 정리(시험 사진 지우기)하려면 Enter… ')
        adb('shell', 'rm', '-f', remote)
        return

    dev = touch_device(adb('shell', 'getevent', '-pl').stdout)
    size = screen_size(adb('shell', 'wm', 'size').stdout)
    if not dev or not size:
        sys.exit(f'탭 터치 장치/화면 크기를 못 찾았어요 ({dev}, {size})')
    path, maxx, maxy = dev
    if a.landscape:                                   # 탭을 가로로 고정 (자동 회전 끄고 90°)
        adb('shell', 'settings', 'put', 'system', 'accelerometer_rotation', '0')
        adb('shell', 'settings', 'put', 'system', 'user_rotation', '1' if size[0] < size[1] else '0')
    print('탭에 시험 사진을 넣고 Xiaomi Home 을 처음부터 열게요…')
    remote = prepare_tab(jpg)
    time.sleep(4)
    # 회전은 앱이 열린 뒤에 잰다 (앱이 스스로 세로로 고정할 수도 있어서)
    rot = rotation(adb('shell', 'dumpsys', 'input').stdout + adb('shell', 'dumpsys', 'window', 'displays').stdout)
    print(f'탭 터치: {path} (원값 최대 {maxx}×{maxy}) · 화면 {size[0]}×{size[1]} · 지금 화면 {"가로" if rot in (1, 3) else "세로"} ({rot * 90}°)')
    t0 = None
    lines = []
    p = subprocess.Popen([shutil.which('adb'), 'shell', 'getevent', '-lt', path], stdout=subprocess.PIPE, text=True, bufsize=1)
    start_wall = time.time()

    def reader():
        for ln in p.stdout:
            lines.append(ln)
    threading.Thread(target=reader, daemon=True).start()
    # 장치 시간 기준점: 앱을 연 직후의 장치 시각
    up = adb('shell', 'cat', '/proc/uptime').stdout.split()
    t0 = float(up[0]) if up else None
    print()
    print('▶ 이제 탭에서 평소처럼 인쇄까지 손가락으로 눌러 주세요.')
    print('  (프린터 고르기 → 사진 인쇄 → 맨 위(방금 넣은) 사진 → … → 인쇄)')
    print('  천천히 눌러도 괜찮아요. 화면이 다 바뀐 걸 보고 다음을 누르세요.')
    input('▶ 인쇄 버튼까지 다 눌렀으면 여기서 Enter… ')
    p.terminate()
    time.sleep(0.3)
    if t0 is None:
        ts = [float(m.group(1)) for m in (re.match(r'\[\s*([\d.]+)\]', l) for l in lines) if m]
        t0 = ts[0] - 1.0 if ts else 0.0
    touches = parse_getevent(lines, maxx, maxy, size, rot, t0)
    rot2 = rotation(adb('shell', 'dumpsys', 'input').stdout + adb('shell', 'dumpsys', 'window', 'displays').stdout)
    if rot2 != rot:
        print(f'※ 기록하는 동안 화면 방향이 바뀌었어요 ({rot * 90}° → {rot2 * 90}°). 마지막 방향으로 계산해요.')
        touches = parse_getevent(lines, maxx, maxy, size, rot2, t0)
        rot = rot2
    if not touches:
        sys.exit('누른 기록이 없어요. 다시 해 주세요.')
    d = to_taps(touches, t0)
    d['rotation'] = rot
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(d, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'\n{len(d["taps"])}번 누름을 저장했어요 → {a.out}  (앱 열고 {d["wait_first"]}초 뒤 시작)')
    for t in d['taps']:
        print(f"  {t['what']}: ({t['x']}, {t['y']})  다음까지 {t['wait']}초")
    adb('shell', 'rm', '-f', remote)
    print('\n확인: .venv/bin/python tools/record_print_taps.py --test   (기록대로 한 번 눌러 봄)')
    print(f'처음 걸린 시간 {time.time() - start_wall:.0f}초')


if __name__ == '__main__':
    main()
