"""[출력하기] 버튼 → 샤오미 포토 프린터로 사진 보내기.

샤오미 포토 프린터(Mi Portable Photo Printer)는 휴대폰·태블릿의 'Xiaomi Home'(Mi Home) 앱으로만 인쇄할 수 있고,
컴퓨터(라즈베리파이)용 프로그램이나 공개된 인쇄 방법이 없다. 그래서 USB로 이미 연결된 갤럭시탭을 거쳐서 보낸다.

mode='xiaomi' (기본)
  1) 프레임 씌운 사진을 라즈베리파이에 임시 JPG로 저장
  2) adb push → 탭의 /sdcard/Pictures/Animal20Q/ (탭 갤러리에 보이도록 미디어 스캔)
  3) 탭에서 Xiaomi Home 앱을 앞으로 띄움
  4) printer_taps.json 이 있으면 기록해 둔 곳을 차례로 눌러 끝까지 자동 인쇄 (반자동이 기본)
     없으면 직원·보호자가 앱에서 [사진 고르기 → 맨 위 사진 → 인쇄]를 직접 누름
  5) finish(): 탭과 파이의 임시 사진을 지우고 게임 화면(크롬)을 다시 앞으로
mode='folder'  시험용: --print-dir 폴더에 JPG를 저장만 (세션이 끝날 때 지움)
mode='none'    [출력하기] 버튼을 보이지 않음

printer_taps.json 만들기: tools/record_print_taps.py (직원이 한 번 손으로 인쇄하면 누른 곳·시간을 기록)
printer_taps.json 예시 (좌표는 탭 화면 픽셀. 탭 '개발자 옵션 → 포인터 위치'를 켜고 손가락으로 눌러 보면 보인다)
  {"wait_first": 4, "taps": [
     {"x": 600, "y": 1650, "wait": 2, "what": "프린터 카드"},
     {"x": 600, "y": 1800, "wait": 3, "what": "사진 인쇄"},
     {"x": 200, "y": 420,  "wait": 2, "what": "맨 위(가장 최근) 사진"},
     {"x": 1050, "y": 120, "wait": 2, "what": "다음/확인"},
     {"x": 600, "y": 1850, "wait": 1, "what": "인쇄"}]}
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time

import pygame


PAPER = (2, 3)          # 샤오미 포토 프린터 종이 = 2×3인치 (가로:세로 2:3)


def fit_paper(surf: pygame.Surface, paper=PAPER) -> pygame.Surface:
    """종이 비율(2:3)과 다른 사진은 자르지 않고 양옆(또는 위아래)에 여백을 붙여 2:3으로 맞춘다.
    (예: 887×1774 = 1:2 프레임을 그대로 보내면 프린터 앱이 위아래를 잘라 버림)
    여백 색 = 사진 테두리 색의 평균 → 프레임 배경과 이어져 보임."""
    w, h = surf.get_size()
    pw, ph = paper
    if abs(w * ph - h * pw) <= max(w, h) * 0.01:          # 이미 2:3
        return surf
    if w * ph < h * pw:                                    # 더 길쭉함 → 가로를 넓힘
        W, H = round(h * pw / ph), h
    else:                                                  # 더 납작함 → 세로를 늘림
        W, H = w, round(w * ph / pw)
    edge = []
    for i in range(0, h, max(1, h // 40)):
        edge += [surf.get_at((0, i)), surf.get_at((w - 1, i))]
    for i in range(0, w, max(1, w // 40)):
        edge += [surf.get_at((i, 0)), surf.get_at((i, h - 1))]
    col = tuple(sum(c[k] for c in edge) // len(edge) for k in range(3))
    out = pygame.Surface((W, H))
    out.fill(col)
    out.blit(surf, ((W - w) // 2, (H - h) // 2))
    return out

TAB_DIR = '/sdcard/Pictures/Animal20Q'


class Printer:
    def __init__(self, mode='xiaomi', store='.', app_pkg='com.xiaomi.smarthome', taps_path=None,
                 tab_url='http://localhost:8765', print_dir=None, log=print, adb=None, serial=None):
        self.mode = mode
        self.app_pkg = app_pkg
        self.taps_path = taps_path or os.path.join(store, 'printer_taps.json')
        self.tab_url = tab_url
        self.tmp_dir = os.path.join(store, 'print_tmp')
        self.print_dir = print_dir or os.path.join(store, 'print')
        self.log = log
        self.adb = adb if adb is not None else shutil.which('adb')
        self.serial = serial                 # 함수 또는 문자열 (AdbKeeper.serial)
        self.busy = False
        self.state = 'idle'                  # idle / sending / in_app / done / failed / saved
        self.msg = ''
        self.auto = False
        self.force_stop = False
        self._files: list[tuple[str, str | None]] = []   # (파이 임시 파일, 탭 파일)

    # ------------------------------------------------------------------ 상태
    @property
    def enabled(self) -> bool:
        return self.mode in ('xiaomi', 'folder')

    def _dev(self):
        s = self.serial() if callable(self.serial) else self.serial
        return s

    def _adb(self, *a, timeout=15):
        dev = self._dev()
        cmd = [self.adb] + (['-s', dev] if dev else []) + list(a)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    def ready(self) -> tuple[bool, str]:
        if self.mode == 'none':
            return False, '프린터 꺼짐 (--printer none)'
        if self.mode == 'folder':
            return True, f'폴더에 저장: {self.print_dir}'
        if not self.adb:
            return False, 'adb가 없어요'
        if self._dev():
            return True, '탭(Xiaomi Home)으로 보내기'
        try:
            out = self._adb('devices', timeout=6).stdout
        except Exception as e:
            return False, f'adb 실행 실패: {e}'
        if not any(ln.strip().endswith('device') for ln in out.splitlines()[1:]):
            return False, '탭이 USB로 연결되어 있지 않아요'
        return True, '탭(Xiaomi Home)으로 보내기'

    def load_taps(self):
        try:
            d = json.load(open(self.taps_path, encoding='utf-8'))
            taps = [t for t in d.get('taps', []) if 'x' in t and 'y' in t]
            self.force_stop = bool(d.get('force_stop', False))
            return float(d.get('wait_first', 4)), taps
        except Exception:
            self.force_stop = False
            return 0.0, []

    # ------------------------------------------------------------------ 보내기
    def send(self, surf: pygame.Surface, done=None):
        """뒤에서(스레드) 보낸다. done(ok: bool, state: str, msg: str) 은 다 끝났을 때 한 번."""
        if self.busy:
            return False
        self.busy = True
        self.state = 'sending'
        jpg = fit_paper(surf.copy())         # 메인 스레드 화면과 떨어뜨리기 + 종이 비율(2:3)에 맞춤 (잘림 방지)

        def work():
            try:
                ok, st, msg = self._send(jpg)
            except Exception as e:
                ok, st, msg = False, 'failed', f'{type(e).__name__}: {e}'
            self.state, self.msg, self.busy = st, msg, False
            self.log(('[인쇄] ' if ok else '[인쇄 실패] ') + msg)
            if done:
                done(ok, st, msg)
        threading.Thread(target=work, daemon=True).start()
        return True

    def _save_jpg(self, surf, folder):
        os.makedirs(folder, exist_ok=True)
        name = time.strftime('animal20q_%Y%m%d_%H%M%S') + '.jpg'
        p = os.path.join(folder, name)
        pygame.image.save(surf, p)
        return p, name

    def _send(self, surf):
        if self.mode == 'folder':
            p, _ = self._save_jpg(surf, self.print_dir)
            self._files.append((p, None))
            return True, 'saved', f'사진을 저장했어요: {p}'
        ok, why = self.ready()
        if not ok:
            return False, 'failed', why
        p, name = self._save_jpg(surf, self.tmp_dir)
        remote = f'{TAB_DIR}/{name}'
        self._files.append((p, remote))
        self._adb('shell', 'mkdir', '-p', TAB_DIR)
        r = self._adb('push', p, remote, timeout=40)
        if r.returncode != 0:
            return False, 'failed', f'탭으로 사진 보내기 실패: {(r.stderr or r.stdout).strip()[:120]}'
        # 갤러리에 바로 보이게 (안드로이드 버전마다 방법이 달라서 둘 다)
        self._adb('shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', f'file://{remote}')
        self._adb('shell', 'content', 'call', '--method', 'scan_volume', '--uri', 'content://media', '--arg', 'external_primary')
        wait_first, taps = self.load_taps()
        if taps and self.force_stop:          # 기록할 때처럼 앱을 처음 화면부터 (지난번 화면이 남아 있으면 누를 곳이 어긋남)
            self._adb('shell', 'am', 'force-stop', self.app_pkg)
            time.sleep(1)
        r = self._adb('shell', 'monkey', '-p', self.app_pkg, '-c', 'android.intent.category.LAUNCHER', '1')
        if r.returncode != 0 or 'No activities found' in (r.stdout + r.stderr):
            return False, 'failed', f'탭에 {self.app_pkg} 앱이 없어요 (Xiaomi Home 설치·로그인·프린터 연결 필요)'
        self.auto = bool(taps)
        if taps:
            self._adb('shell', 'input', 'keyevent', 'KEYCODE_WAKEUP')
            time.sleep(wait_first)
            for t in taps:
                if 'x2' in t:                     # 밀기 (목록 내리기 등)
                    self._adb('shell', 'input', 'swipe', str(int(t['x'])), str(int(t['y'])),
                              str(int(t['x2'])), str(int(t['y2'])), str(int(t.get('ms', 300))))
                else:
                    self._adb('shell', 'input', 'tap', str(int(t['x'])), str(int(t['y'])))
                time.sleep(float(t.get('wait', 2)))
            return True, 'in_app', f'자동 인쇄 누름 {len(taps)}번 완료 ({name})'
        return True, 'in_app', f'Xiaomi Home을 열었어요 → 맨 위 사진({name})을 골라 인쇄'

    # ------------------------------------------------------------------ 정리
    def back_to_game(self):
        """탭 앞 화면을 게임(크롬)으로 되돌림."""
        if self.mode != 'xiaomi' or not self.adb:
            return
        try:
            self._adb('shell', 'am', 'start', '-a', 'android.intent.action.VIEW', '-d', self.tab_url, 'com.android.chrome')
        except Exception:
            pass

    def cleanup(self):
        """임시 사진을 파이와 탭에서 모두 지운다 (세션이 끝날 때 꼭 부름)."""
        for local, remote in self._files:
            try:
                if os.path.exists(local):
                    os.remove(local)
            except Exception:
                pass
            if remote and self.adb:
                try:
                    self._adb('shell', 'rm', '-f', remote)
                    self._adb('shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', f'file://{remote}')
                except Exception:
                    pass
        n = len(self._files)
        self._files = []
        self.state = 'idle'
        return n

    def finish(self):
        self.back_to_game()
        return self.cleanup()
