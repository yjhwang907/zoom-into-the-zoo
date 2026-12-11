import threading, time
import numpy as np
from driver import make_app, data
from animal20q.engine import UNKNOWN
from animal20q.tft import FakeUno, FakeSerial, PAL565, surface_to_frame, diff_packets, packet, TftLink
from animal20q.ui_tft import TW, TH


def test_packets_reconstruct_screen():
    import pygame
    pygame.init()
    s = pygame.Surface((TW, TH)); s.fill((255, 250, 245))
    pygame.draw.rect(s, (47, 138, 87), (10, 10, 120, 60))
    pygame.draw.rect(s, (12, 200, 99), (150, 100, 100, 80))          # 원본 색 영역
    fr = surface_to_frame(s, [(150, 100, 100, 80)])
    uno = FakeUno()
    uno.feed(packet('P', b''.join(v.to_bytes(2, 'little') for v in PAL565)))
    uno.feed(packet('F', bytes([0])))
    shown = (np.zeros((TH, TW), np.uint8), np.zeros((TH, TW), np.uint16), np.zeros((TH, TW), bool))
    for pk, _ in diff_packets(fr, shown):
        assert len(pk) <= 244
        uno.feed(b'\x00' + pk)
    exp = np.where(fr[2], fr[1], np.array(PAL565, np.uint16)[fr[0]])
    assert (uno.fb == exp).all()
    assert uno.out.count(0x15) == 0


def test_corrupt_packet_gets_nak():
    uno = FakeUno()
    pk = bytearray(packet('F', bytes([3])))
    pk[-1] ^= 0xFF
    uno.feed(bytes(pk))
    assert uno.out[-1] == 0x15


def test_full_game_on_tft_with_touch():
    app = make_app(['--tft', '--no-serial'])
    link = app.buttons
    uno = FakeUno()
    link.ser = FakeSerial(uno)
    link._stop = False
    threading.Thread(target=link._loop, daemon=True).start()
    threading.Thread(target=link._sender, daemon=True).start()
    E = app.E
    gi = E.d.gi['곰']
    for _ in range(3000):
        app.advance(60)
        app.poll_hw()
        app.tft_update()
        if not app.waiting:
            continue
        k = app.ctx[0]
        if k == 'finale':
            break
        if k == 'age':
            a = 1
        elif k == 'q':
            q, sh = app.ctx[1], app.ctx[2]
            ts = E.tset(q, gi, sh)
            a = ts[0] if ts else (UNKNOWN if q.t == 'dyn' else 0)
        elif k in ('guess', 'lost_ask'):
            a = 0 if app.ctx[1] == gi else 1
        elif k == 'summary_pick':
            a = UNKNOWN
        else:
            a = 0
        app.tft_update(force=True)
        r = [r for r, i in app.tft.option_rects if i == a][0]
        link.q.put(('touch', r.center))                # 화면을 손가락으로 누른 것처럼
        app.poll_hw()
    assert app.ctx[0] == 'finale'
    # 마지막 화면이 우노 화면과 같아질 때까지 기다림
    app.tft_update(force=True)
    t = time.time()
    while link._ver != getattr(link, '_done_ver', -1) and time.time() - t < 10:
        time.sleep(0.02)
    fr = link._frame
    exp = np.where(fr[2], fr[1], np.array(PAL565, np.uint16)[fr[0]])
    assert (uno.fb == exp).all()
    effects = getattr(uno, 'effects', [])
    assert (5, 2) in effects                    # 맞혔을 때 파랑 깜빡 + 축하 진동
    assert any(e[0] == 4 for e in effects)      # 추측할 때 빨강·파랑 번갈아
    link._stop = True
