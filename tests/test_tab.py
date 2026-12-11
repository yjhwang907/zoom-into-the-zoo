"""갤럭시탭: IP Webcam 영상 받기 + 크롬 아이 화면 + 터치."""
import io
import json
import socket
import threading
import time
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pygame

from driver import make_app
from animal20q.height import IpCamera, VirtualCamera, HeightMeter
from driver import data


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def jpg(arr):
    surf = pygame.surfarray.make_surface(arr.swapaxes(0, 1))
    b = io.BytesIO()
    pygame.image.save(surf, b, 'f.jpg')
    return b.getvalue()


def fake_ipwebcam(cam, port):
    """IP Webcam 앱 흉내: /video = MJPEG, /settings/* = 200"""
    hits = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith('/settings/'):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'ok')
                return
            self.send_response(200)
            self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=--BoundaryString')
            self.end_headers()
            try:
                for _ in range(400):
                    b = jpg(cam.read())
                    self.wfile.write(b'--BoundaryString\r\nContent-type: image/jpeg\r\nContent-Length: '
                                     + str(len(b)).encode() + b'\r\n\r\n' + b + b'\r\n')
                    time.sleep(0.03)
            except Exception:
                pass

    srv = ThreadingHTTPServer(('127.0.0.1', port), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, hits


def test_ip_camera_stream_and_height():
    pygame.init()
    port = free_port()
    vc = VirtualCamera(131.0)
    srv, hits = fake_ipwebcam(vc, port)
    cam = IpCamera(f'http://127.0.0.1:{port}/video')
    f = cam.read()
    assert f is not None and f.shape == (480, 480, 3)
    cam.lock()
    assert any('exposure_lock?set=on' in h for h in hits)
    # JPEG로 한 번 압축된 영상으로도 키가 맞는지
    m = HeightMeter(data().cfg, data().med)
    vc.present = False
    time.sleep(0.2)
    m.set_background([cam.read() for _ in range(3)])
    vc.present = True
    vals = []
    for _ in range(10):
        time.sleep(0.06)
        r = m.detect(cam.read())
        if r['ok']:
            vals.append(r['cm'])
    cam.close()
    srv.shutdown()
    assert len(vals) >= 6
    vals.sort()
    assert abs(vals[len(vals) // 2] - 131.0) < 3.0


def test_tab_is_display_only_and_buttons_control():
    port = free_port()
    app = make_app(['--tab-screen', '--tab-port', str(port)])
    assert app.tab is not None
    html = urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=3).read().decode()
    assert '/stream' in html and '/tap' not in html          # 탭은 터치를 게임으로 보내지 않음
    r = urllib.request.urlopen(f'http://127.0.0.1:{port}/stream', timeout=5)
    for _ in range(40):
        app.advance(60); app.draw(); app.tab_update()
        time.sleep(0.02)
    head = r.read(200)
    assert b'--frame' in head and b'image/jpeg' in head
    # 터치(POST /tap)는 받지 않음
    req = urllib.request.Request(f'http://127.0.0.1:{port}/tap', b'{"x":0.5,"y":0.9}', {'Content-Type': 'application/json'})
    try:
        urllib.request.urlopen(req, timeout=3)
        assert False, '/tap이 열려 있으면 안 돼요'
    except urllib.error.HTTPError as e:
        assert e.code in (404, 501)
    # 아두이노 버튼(B0)으로만 다음 화면
    ctx0 = app.ctx
    app.buttons.q.put(('press', 0))
    app.poll_hw()
    for _ in range(30):
        app.advance(60)
    assert app.ctx != ctx0
    r.close()
    app.tab.close()


def test_tab_events_staff_and_arduino_gauge():
    from animal20q.hw import Buttons
    port = free_port()
    app = make_app(['--tab-screen', '--tab-port', str(port), '--machine-tts'])
    sent = []
    app.buttons._write = sent.append            # 아두이노로 가는 줄을 가로챔
    ev = urllib.request.urlopen(f'http://127.0.0.1:{port}/events', timeout=5)
    time.sleep(0.2)
    app.audio.play('correct')
    app.audio.say('안녕')
    got = b''
    t_end = time.time() + 3
    while time.time() < t_end and b'seq' not in got:
        got += ev.read1(4096)
    assert b'"sound": "correct"' in got and '안녕'.encode() in got
    app.gauge([0.1, 0.62, 0.28])
    app.fx('blink_blue')
    assert 'G3' in sent and 'E5' in sent
    # 직원 화면 스트림 + 직원 모드면 탭에도 보정 화면
    st = urllib.request.urlopen(f'http://127.0.0.1:{port}/stream_staff', timeout=5)
    app.enter_staff()
    for _ in range(10):
        app.advance(60); app.draw(); app.tab._last = 0; app.tab.kid.last = 0; app.tab.staff.last = 0
        app.tab_update()
        if app.tab.due(staff=True):
            app.tab.publish(app.ui.screen, staff=True)
        time.sleep(0.02)
    assert b'image/jpeg' in st.read(300)
    st.close(); ev.close(); app.tab.close()


def test_gpio_buttons_and_ears():
    from gpiozero.pins.mock import MockFactory, MockPWMPin
    from animal20q.hw_gpio import GpioButtons, BUTTON_PINS, EAR_PINS
    f = MockFactory(pin_class=MockPWMPin)
    g = GpioButtons(factory=f)
    assert 'GPIO' in g.status and len(g.btns) == 5
    pin = f.pin(BUTTON_PINS[2])
    pin.drive_low(); time.sleep(0.08); pin.drive_high(); time.sleep(0.05)
    assert ('press', 2) in g.poll()
    from animal20q.hw_gpio import BACK_PIN
    bp = f.pin(BACK_PIN)                                            # 뒤로가기 버튼 (GPIO9 = 핀 21)
    bp.drive_low(); time.sleep(0.08); bp.drive_high(); time.sleep(0.05)
    assert ('back', None) in g.poll()
    g.set_gauge(5); time.sleep(0.1)
    assert g.ears[0].value == 1.0 and g.ears[1].value == 1.0
    g.set_gauge(0); g.effect(6); time.sleep(0.1)
    assert g.ears[0].value == 1 and g.ears[1].value == 0          # 틀림: 왼쪽만
    g.close()
    from gpiozero import Device
    Device.pin_factory = None


def test_print_fits_paper_ratio():
    """1:2 프레임(수달 등)도 인쇄 전에 2:3 종이 비율로 맞춰서 프린터 앱이 자르지 않게."""
    import pygame
    from animal20q.printer import fit_paper
    tall = pygame.Surface((887, 1774)); tall.fill((255, 255, 255))
    out = fit_paper(tall)
    assert abs(out.get_width() / out.get_height() - 2 / 3) < 0.005 and out.get_height() == 1774
    ok = pygame.Surface((1024, 1536))
    assert fit_paper(ok) is ok


def test_tab_reconnect_gets_back_button_state():
    """탭이 새로 붙거나 다시 연결돼도 뒤로가기 버튼 상태를 바로 받는다 (예전엔 상태가 바뀔 때까지 사라져 있었음)."""
    import socket
    import urllib.request
    from animal20q.tabscreen import TabScreen
    s = socket.socket(); s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]; s.close()
    tab = TabScreen(port=port)
    tab.set_back(True)                                  # 이미 보이는 상태에서
    r = urllib.request.urlopen(f'http://127.0.0.1:{port}/events', timeout=5)   # 탭 새로고침 = 새 연결
    first = r.readline().decode() + r.readline().decode()
    assert '"back": true' in first
