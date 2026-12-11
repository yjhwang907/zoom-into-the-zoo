"""실행: python -m animal20q [옵션]

예) 라즈베리파이 부스:   python -m animal20q --fullscreen
    맥북 + 갤럭시탭:     python -m animal20q --tab --debug
    PC에서 시험:         python -m animal20q --camera virtual --no-serial --debug
"""
import argparse
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse(argv=None):
    ap = argparse.ArgumentParser(prog='animal20q', description='동물 스무고개 AI (라즈베리파이)')
    ap.add_argument('--data', default=os.path.join(BASE, 'data', 'Animal_20Q_RaspberryPi_Data.xlsx'))
    ap.add_argument('--mode', choices=['game', 'eval', 'train'], default='game',
                    help='game=10문제·무작위 상위 3개, eval=20문제·항상 최선, train=학습 모드(추측 없이 끝까지 묻고 정답 고르기, 게임 중 t 키로도 전환)')
    default_cam = 'picam' if sys.platform.startswith('linux') else 'usb'     # 맥북·윈도우: usb (갤럭시탭은 --tab)
    ap.add_argument('--camera', default=default_cam,
                    help='picam(라즈베리파이 카메라) / usb(웹캠, usb1·usb2 = 다른 웹캠) / tab(갤럭시탭 IP Webcam) / virtual(가상) / none')
    ap.add_argument('--camera-url', default=None, help='--camera tab 영상 주소 (기본 http://127.0.0.1:8080/video, Wi-Fi면 앱에 나온 주소)')
    ap.add_argument('--tab', action='store_true', help='갤럭시탭을 아이 화면 + 카메라로 쓰기 (= --camera tab --tab-screen)')
    ap.add_argument('--tab-screen', action='store_true', help='아이 화면을 갤럭시탭 크롬으로 보내기 (http://localhost:8765)')
    ap.add_argument('--tab-port', type=int, default=8765, help='탭 화면 웹 서버 포트')
    ap.add_argument('--tab-size', default='1280x768', help='탭으로 보내는 화면 크기 (S6 Lite 비율 5:3)')
    ap.add_argument('--no-adb', action='store_true', help='USB(adb) 포트 연결을 하지 않음 (Wi-Fi로 쓸 때)')
    ap.add_argument('--headless', action='store_true', help='라즈베리파이 모니터 없이 실행 (아이 화면은 갤탭, 직원 화면은 http://<파이 IP>:8765/staff)')
    ap.add_argument('--no-tab-voice', action='store_true', help='갤탭이 말풍선을 소리 내어 읽지 않음')
    ap.add_argument('--no-tab-launch', action='store_true', help='탭을 꽂았을 때 IP Webcam·크롬을 자동으로 띄우지 않음')
    ap.add_argument('--back-pin', type=int, default=9, help='뒤로가기 실물 버튼 BCM GPIO 번호 (기본 9 = 물리 핀 21, -1 = 안 씀)')
    ap.add_argument('--no-cutout', action='store_true', help='인생네컷 사진 배경을 바꾸지 않고 그대로 쓰기')
    ap.add_argument('--no-face', action='store_true', help='얼굴너비·눈동자사이너비를 재지 않고 키로만 나이 추정')
    ap.add_argument('--virtual-kid', type=float, default=124.0, help='가상 카메라 아이 키(cm)')
    ap.add_argument('--hflip', action='store_true')
    ap.add_argument('--vflip', action='store_true')
    ap.add_argument('--serial-port', default=None, help='예: COM3 (윈도우) · /dev/ttyACM0 (라즈베리파이). 없으면 자동으로 찾음')
    ap.add_argument('--io', choices=['gpio', 'arduino'], default=None,
                    help='버튼·귀 LED 연결: gpio(라즈베리파이 핀에 브레드보드로 직접, 라즈베리파이 기본) / arduino(우노 USB)')
    ap.add_argument('--no-serial', action='store_true', help='버튼 하드웨어 없이 키보드만 (시험용)')
    ap.add_argument('--no-loop-log', action='store_true', help='loop_log.csv 기록 끄기')
    ap.add_argument('--tft', action='store_true', help='우노에 연결한 2.4인치 TFT 쉴드에 아이 화면 띄우기 (tft_display.ino)')
    ap.add_argument('--keyboard', action='store_true', help='(호환용) 키보드는 항상 켜져 있어요')
    ap.add_argument('--dfplayer', action='store_true', help='소리를 아두이노 DFPlayer로 재생')
    ap.add_argument('--tts', choices=['espeak', 'say'], default=None, help='말풍선 읽기: espeak(라즈베리파이) / say(맥북 Yuna 음성)')
    ap.add_argument('--voice-rate', type=float, default=1.1, help='탭 크롬 TTS 빠르기 (0.5~2, 어린이 목소리는 조금 빠르게)')
    ap.add_argument('--voice-pitch', type=float, default=1.6, help='탭 크롬 TTS 목소리 높이 (0~2, 높을수록 어린이 같음)')
    ap.add_argument('--machine-tts', action='store_true',
                    help='녹음 없는 문장을 기계 목소리(크롬/맥)로 채워 읽기. 기본은 팀 어린이 녹음만 틀고 나머지는 글자만')
    ap.add_argument('--mute', action='store_true', help='음소거로 시작 (탭 오른쪽 위 🔊 버튼 · 직원 화면 · m 키로 켜고 끄기)')
    ap.add_argument('--printer', choices=['xiaomi', 'folder', 'none'], default='xiaomi',
                    help='[출력하기] 버튼: xiaomi(USB로 연결된 갤탭에 사진을 보내고 Xiaomi Home 앱을 염) / folder(--print-dir 폴더에 저장만) / none(버튼 숨김)')
    ap.add_argument('--print-dir', default=None, help='--printer folder 일 때 저장할 폴더 (기본 ~/.animal20q/print)')
    ap.add_argument('--print-app', default='com.xiaomi.smarthome', help='탭에서 열 프린터 앱 패키지 이름')
    ap.add_argument('--print-taps', default=None, help='프린터 앱에서 자동으로 누를 곳 기록 파일 (기본 ~/.animal20q/printer_taps.json, 없으면 직원이 직접 누름)')
    ap.add_argument('--fullscreen', action='store_true')
    ap.add_argument('--size', default='1024x600', help='창 크기 (전체 화면이 아닐 때)')
    ap.add_argument('--debug', action='store_true', help='AI 속마음 화면 켜고 시작 (d 키로 전환)')
    ap.add_argument('--store', default=os.path.join(os.path.expanduser('~'), '.animal20q'), help='학습 표·세션 기록·보정값 폴더')
    ap.add_argument('--seed', type=int, default=None)
    return ap.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    if args.io is None:                  # 라즈베리파이면 GPIO, 그 밖(맥·윈도우)은 아두이노
        try:
            is_pi = 'raspberry pi' in open('/proc/device-tree/model').read().lower()
        except Exception:
            is_pi = False
        args.io = 'gpio' if is_pi else 'arduino'
    if args.tab:
        args.tab_screen = True
    if getattr(args, 'machine_tts', False) and args.tts is None and not args.tab_screen and sys.platform == 'darwin':
        args.tts = 'say'           # --machine-tts + 맥북 창만: 녹음 없는 문장은 맥 목소리로
        if args.camera in ('usb', 'picam'):
            args.camera = 'tab'
    if args.headless:                    # 라즈베리파이에 모니터 없이: 화면은 갤탭으로만
        os.environ['SDL_VIDEODRIVER'] = 'dummy'
        os.environ['SDL_AUDIODRIVER'] = 'dummy'
        args.fullscreen = False
        args.debug = True                # 직원 화면(http://<파이 IP>:8765/staff)에 AI 속마음까지
    import pygame
    from .app import App
    from .data_loader import DataError, load
    try:
        data = load(args.data)
    except DataError as e:
        print(f'[데이터 오류] {e}', file=sys.stderr)
        sys.exit(2)
    pygame.init()
    pygame.display.set_caption('동물 스무고개 AI')
    if args.fullscreen:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
    else:
        w, h = (int(x) for x in args.size.lower().split('x'))
        screen = pygame.display.set_mode((w, h))
    app = App(data, args, screen, BASE)
    try:
        app.run()
    finally:
        pygame.quit()


if __name__ == '__main__':
    main()
