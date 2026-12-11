"""v3: 어린이 목소리·음소거, 예측 나이 → 실제 나이, 동물 프레임, [출력하기] 인쇄."""
import json
import os
import stat
import sys
import tempfile
import urllib.request

import pygame

from driver import make_app, play, finish, BASE
from test_tab import free_port
from animal20q import age_model as AM
from animal20q import frames as FR
from animal20q.app import age_pages, AGE_MAX
from animal20q.engine import UNKNOWN


def run_until(app, want, answer=lambda app: 0, steps=3000, sleep=0.0):
    import time
    for _ in range(steps):
        app.advance(60)
        if sleep:
            time.sleep(sleep)
        if app.waiting and app.ctx and app.ctx[0] == want:
            return True
        if app.waiting:
            app.press(answer(app))
    return False


class FakeTab:
    def __init__(self):
        self.events = []

    def event(self, d):
        self.events.append(d)

    def set_mute(self, on):
        self.events.append({'mute': on})

    def set_back(self, on):
        pass


def test_age_pages():
    assert age_pages(8)[0] == (7, 8, 9, 10)
    assert age_pages(3)[0] == (3, 4, 5, 6) and age_pages(13)[0] == (11, 12, 13, 14)
    assert age_pages(None) == [(3, 4, 5, 6), (7, 8, 9, 10), (11, 12, 13, 14)]
    for p in (3, 5, 8, 13):
        pages = age_pages(p)
        assert len({a for pg in pages for a in pg}) == AGE_MAX - 2   # 3~14 전부, 빠짐없이


def test_prediction_screen_and_real_age_saved():
    store = tempfile.mkdtemp()
    app = make_app(['--virtual-kid', '126', '--machine-tts'], store=store)
    tab = FakeTab()
    app.audio.tab = tab
    assert run_until(app, 'age_pred')
    pred = app.ctx[1]
    assert app.view['question'].startswith(f'내가 생각한 너의 나이는 {pred}세야!')
    from animal20q.audio import voice_key
    said = [s.get('t') or s.get('v') for e in tab.events if 'seq' in e for s in e['seq']]
    line = f'내가 생각한 너의 나이는 {pred}세야!'
    assert any(line in (t or '') or t == voice_key(line) for t in said)      # 말로도 읽음 (녹음 또는 기계 목소리)
    app.draw()
    app.press(0)                                              # 다음
    assert app.ctx[0] == 'age' and app.view['question'] == '너의 실제 나이는 얼마야?'
    assert pred in app.ctx[2] and app.view['unknown_label'] == '다른 나이'
    app.draw()
    app.press(UNKNOWN)                                        # 다른 나이 → 다음 쪽
    assert app.ctx[0] == 'age' and app.ctx[1] == 1
    ages = app.ctx[2]
    i = len(ages) - 1
    app.press(i)
    real = ages[i]
    rec = json.loads(open(os.path.join(store, 'age_samples.jsonl'), encoding='utf-8').read().splitlines()[-1])
    assert rec['age'] == real and rec['pred_age'] == pred and rec['band'] == AM.band_of_age(real)
    assert rec['height'] and rec['face_w'] and rec['ipd']
    assert app.S.L == float(AM.band_of_age(real)) and app.sess['start_band'] == AM.band_of_age(real)
    assert app.ctx[0] == 'age_done'
    csv = AM.samples_csv(os.path.join(store, 'age_samples.jsonl'))
    assert csv.splitlines()[0].startswith('date,t,height') and str(real) in csv.splitlines()[1]


def test_no_save_choice_leaves_nothing():
    store = tempfile.mkdtemp()
    app = make_app(['--virtual-kid', '126'], store=store)
    assert run_until(app, 'age_pred')
    app.press(0)
    for _ in range(6):                                        # 마지막 쪽 회색 = 저장 안 할래요
        if app.view['unknown_label'] == '저장 안 할래요':
            break
        app.press(UNKNOWN)
    assert app.view['unknown_label'] == '저장 안 할래요'
    app.press(UNKNOWN)
    app.advance(2000)
    assert app.ctx[0] == 'age' and app.ctx[3] is False         # 저장 없이 나이만 다시
    app.press(0)
    assert not os.path.exists(os.path.join(store, 'age_samples.jsonl'))


def test_no_camera_asks_real_age_without_prediction():
    app = make_app(['--camera', 'none'])
    app.advance(100)
    app.press(0)
    app.advance(100)
    assert app.ctx[0] == 'age' and app.ctx[3] is False
    assert app.view['question'] == '너의 실제 나이는 얼마야?'


def test_mute_blocks_voice_and_sound():
    app = make_app()
    tab = FakeTab()
    app.audio.tab = tab
    app.tab = tab
    app.set_mute(True)
    assert {'mute': True} in tab.events
    n = len(tab.events)
    app.audio.say(['안녕']); app.audio.play('tick')
    assert len(tab.events) == n
    app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m))
    assert not app.muted and {'mute': False} in tab.events
    app.audio.say(['안녕'])
    assert 'seq' in tab.events[-1]
    app.tab = None


def test_tab_mute_button_endpoint_and_csv():
    store = tempfile.mkdtemp()
    port = free_port()
    app = make_app(['--tab-screen', '--tab-port', str(port), '--no-adb'], store=store)
    try:
        page = urllib.request.urlopen(f'http://127.0.0.1:{port}/').read().decode('utf-8')
        assert 'id="mute"' in page and 'muted=false' in page and '"pitch": 1.6' in page
        r = urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/mute?on', method='POST')).read()
        assert r == b'on'
        app.advance(10)
        app.run_commands()
        assert app.muted and app.audio.muted
        page = urllib.request.urlopen(f'http://127.0.0.1:{port}/').read().decode('utf-8')
        assert 'muted=true' in page
        staff = urllib.request.urlopen(f'http://127.0.0.1:{port}/staff').read().decode('utf-8')
        assert '소리 끄기' in staff and 'age_samples.csv' in staff
        csv = urllib.request.urlopen(f'http://127.0.0.1:{port}/staff/age_samples.csv').read().decode('utf-8-sig')
        assert csv.startswith('date,t,height')
    finally:
        app.tab.close()


def test_frames_paths_and_compose(tmp_path):
    (tmp_path / 'frames').mkdir()
    assert FR.frame_path(str(tmp_path), '곰') is None
    pygame.image.save(pygame.Surface((10, 10)), str(tmp_path / 'frames' / 'default.png'))
    assert FR.frame_path(str(tmp_path), '곰').endswith('default.png')
    pygame.image.save(pygame.Surface((10, 10)), str(tmp_path / 'frames' / '곰.png'))
    assert FR.frame_path(str(tmp_path), '곰').endswith('곰.png')
    pygame.init()
    fr = FR.draw_frame('곰', '오늘의 동물 친구: 곰', '부제')
    assert fr.get_size() == FR.SIZE
    for c in FR.CELLS:                                        # 사진 칸은 투명
        assert fr.get_at(c.center).a == 0
    assert fr.get_at((5, 5)).a == 255
    red = pygame.Surface((640, 480)); red.fill((255, 0, 0))
    out = FR.compose([red] * 4, fr)
    assert out.get_size() == FR.SIZE and tuple(out.get_at(FR.CELLS[0].center))[:3] == (255, 0, 0)


def test_shipped_frames_exist_for_every_animal():
    from driver import data
    for g in data().groups:
        p = FR.frame_path(os.path.join(BASE, 'assets'), g.name)
        assert p and os.path.basename(p) == f'{g.name}.png', g.name
        img = pygame.image.load(p)
        boxes = FR.layout(p)                                   # 팀 디자인 프레임: 사진 자리 3칸 (동물 세컷, 2:3)
        assert boxes and len(boxes) == 3 and img.get_size() == (1200, 1800), g.name
        W, H = img.get_size()
        assert all(0 <= b.left and b.right <= W and 0 <= b.top and b.bottom <= H for b in boxes)
        assert all(boxes[i].bottom <= boxes[i + 1].top for i in range(2))     # 위에서 아래로 겹치지 않게
        b = boxes[0]
        assert img.get_at((b.right - 10, b.centery)).a < 128, g.name      # 사진 자리 오른쪽 끝은 투명 (사진이 보임)


def finale_app(store, extra=()):
    app = make_app(['--mode', 'eval', *extra], store=store)
    r = play(app, '곰', label_band=2)
    assert not r['stuck'] and app.ctx[0] == 'finale'
    return app


def test_finale_has_print_and_end_buttons_and_frame():
    app = finale_app(tempfile.mkdtemp())
    assert app.view['options'] == ['출력하기', '끝내기', '다시 찍기'] and app.ctx[2]
    bear = pygame.image.load(os.path.join(BASE, 'assets', 'frames', '곰.png'))
    assert app.fourcut.get_size() == bear.get_size()          # 곰 프레임 크기 그대로
    b = FR.layout(os.path.join(BASE, 'assets', 'frames', '곰.png'))[0]
    px = app.fourcut.get_at((b.right - 20, b.centery))          # 사진 자리 오른쪽 = 찍은 사진이 보임
    fr = bear.get_at((b.right - 20, b.centery))
    assert tuple(px)[:3] != tuple(fr)[:3]
    app.draw()
    finish(app)                                              # 끝내기 → 새 판
    assert app.ctx[0] == 'start' and app.fourcut is None


def test_printer_none_hides_button():
    app = finale_app(tempfile.mkdtemp(), ['--printer', 'none'])
    assert app.view['options'] == ['끝내기', '다시 찍기']


def test_print_folder_mode_and_cleanup():
    store = tempfile.mkdtemp()
    pd = os.path.join(store, 'out')
    app = finale_app(store, ['--printer', 'folder', '--print-dir', pd])
    app.press(0)                                             # 출력하기
    assert app.ctx[0] == 'printing'
    assert run_until(app, 'print_saved', steps=300, sleep=0.02)
    files = os.listdir(pd)
    assert len(files) == 1 and files[0].endswith('.jpg')
    assert pygame.image.load(os.path.join(pd, files[0])).get_size() == app.fourcut.get_size()
    app.press(0)                                             # 끝내기
    app.advance(2500)
    import time; time.sleep(0.3)
    assert os.listdir(pd) == [] and app.ctx[0] == 'start'


def fake_adb(dirpath, log):
    p = os.path.join(dirpath, 'adb')
    with open(p, 'w') as f:
        f.write(f'#!{sys.executable}\nimport sys\nopen({log!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")\n'
                'print("List of devices attached\\nR52T dev device" if sys.argv[1:] == ["devices"] else "ok")\n')
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    return p


def test_print_xiaomi_via_fake_adb(tmp_path):
    from animal20q.printer import Printer
    log = str(tmp_path / 'adb.log')
    adb = fake_adb(str(tmp_path), log)
    pr = Printer('xiaomi', str(tmp_path), adb=adb, serial='R52T', log=lambda m: None)
    taps = {'wait_first': 0, 'taps': [{'x': 10, 'y': 20, 'wait': 0}, {'x': 30, 'y': 40, 'wait': 0}]}
    json.dump(taps, open(pr.taps_path, 'w'))
    res = []
    pygame.init()
    surf = pygame.Surface(FR.SIZE)
    assert pr.send(surf, lambda *a: res.append(a))
    import time
    for _ in range(100):
        if res:
            break
        time.sleep(0.05)
    assert res and res[0][0] and res[0][1] == 'in_app' and pr.auto
    calls = open(log).read()
    assert '-s R52T push' in calls and '/sdcard/Pictures/Animal20Q/animal20q_' in calls
    assert 'monkey -p com.xiaomi.smarthome' in calls and 'input tap 10 20' in calls and 'input tap 30 40' in calls
    local = pr._files[0][0]
    assert os.path.exists(local)
    assert pr.finish() == 1
    assert not os.path.exists(local)
    calls = open(log).read()
    assert 'shell rm -f /sdcard/Pictures/Animal20Q/' in calls and 'com.android.chrome' in calls


def test_print_failure_without_tablet():
    app = finale_app(tempfile.mkdtemp())
    app.printer.adb = None                                   # adb 없음 = 탭 없음
    app.press(0)
    assert run_until(app, 'print_fail', steps=300, sleep=0.02)
    app.press(1)                                             # 끝내기
    app.advance(2500)
    assert app.ctx[0] == 'start'


def test_voice_list_contains_new_lines():
    sys.path.insert(0, os.path.join(BASE, 'tools'))
    import make_voices
    from driver import data
    lines = {t for t, _ in make_voices.collect(data(), tempfile.mkdtemp()).values()}
    assert '내가 생각한 너의 나이는 8세야!' in lines and '너의 실제 나이는 얼마야?' in lines
    assert '사진을 프린터로 보내고 있어! 잠깐만 기다려~' in lines
    assert any(t.startswith('와, 내가 맞혔다! 너는 8살이구나') for t in lines)


def test_child_voice_recordings_are_used(tmp_path):
    """어린이 녹음(wav): '그 동물은 …' 질문도 질문 녹음으로, 없는 문장은 크롬 TTS."""
    from animal20q.audio import Audio, voice_key
    vd = os.path.join(BASE, 'assets', 'voice')
    a = Audio(str(tmp_path), None, False, None)
    a.voice_dir = vd
    a.needed_path = str(tmp_path / 'need.txt')
    texts = ['그 동물은 크기가 너랑 비교하면 어땠어?', '네 나이 버튼을 눌러 줘!', '없는 문장이야']
    segs = a.segments(texts)                                   # 기본: 팀 녹음만, 녹음 없는 문장은 소리 없음
    assert segs == [{'v': voice_key('크기가 너랑 비교하면 어땠어?'), 'x': 'wav'},
                    {'v': voice_key('네 나이 버튼을 눌러 줘!'), 'x': 'wav'}]
    assert '없는 문장이야' in open(tmp_path / 'need.txt', encoding='utf-8').read()
    a.recorded_only = False                                    # --machine-tts
    assert a.segments(texts)[2] == {'t': '없는 문장이야'}


def test_tab_serves_wav_voice():
    from animal20q.audio import voice_key
    port = free_port()
    app = make_app(['--tab-screen', '--tab-port', str(port), '--no-adb'])
    try:
        k = voice_key('너보다 컸어, 작았어?')
        r = urllib.request.urlopen(f'http://127.0.0.1:{port}/voice/{k}.wav')
        assert r.headers['Content-Type'] == 'audio/wav' and r.read(4) == b'RIFF'
        page = urllib.request.urlopen(f'http://127.0.0.1:{port}/').read().decode('utf-8')
        assert "playFile(s.v,s.x)" in page
    finally:
        app.tab.close()


def test_import_voices_maps_names(tmp_path):
    import subprocess
    src = tmp_path / 'rec'
    (src / '1단계').mkdir(parents=True)
    wav = b'RIFF0000WAVE'
    for n in ('1단계/B02_쉬운.wav', '나이화면_네나이버튼.wav', '1단계/ZZ99_보통.wav'):
        (src / n).write_bytes(wav)
    out = tmp_path / 'voice'
    r = subprocess.run([sys.executable, os.path.join(BASE, 'tools', 'import_voices.py'), str(src), '--out', str(out)],
                       capture_output=True, text=True)
    from animal20q.audio import voice_key
    assert (out / f"{voice_key('너보다 컸어, 작았어?')}.wav").exists()
    assert (out / f"{voice_key('네 나이 버튼을 눌러 줘!')}.wav").exists()
    assert 'ZZ99' in r.stdout and r.returncode == 1          # 모르는 질문은 알려 줌


def test_photo_at_end_with_animal_frame_preview():
    """인생네컷은 동물을 맞힌 뒤 마지막에: 처음부터 완성될 동물네컷을 보여 주고, 지금 칸에 내 모습(배경=프레임 색)."""
    import numpy as np
    app = make_app(['--virtual-kid', '126'])
    assert run_until(app, 'challenge')                                # 나이 다음엔 바로 게임 (사진 없음)
    assert app.photos == [] and app.S.photo
    gi = [i for i, g in enumerate(app.E.G) if g.name == '곰'][0]
    app.finale(gi)                                                     # 동물을 맞힌 뒤
    assert app.ctx[0] == 'photo_ready' and app.prev is not None
    for _ in range(5):
        app.advance(120)
    pv = app.mirror_frame
    assert pv is not None and pv.get_height() == app.PREVIEW_H and pv.get_height() > pv.get_width()   # 세로 동물네컷
    b = app.prev['boxes'][0]
    assert min(pv.get_at((b.right - 4, b.top + 4))[:3]) > 230       # 첫 칸 배경 = 곰 프레임의 흰 배경
    f = app.cam.read()
    raw = pygame.surfarray.array3d(app.to_surface(f, mirror=False))
    mir = pygame.surfarray.array3d(app.to_surface(f, mirror=True))
    assert np.array_equal(raw[::-1], mir)                              # 좌우 반전 = 거울
    assert app.live_surface() is app.mirror_frame
    app.draw()
    app.press(0)                                                       # 찍을래!
    assert app.ctx[0] == 'photo' and app.view['content'][:3] == ('mirror', 3, '같은 포즈')
    assert run_until(app, 'finale')
    assert len(app.photos) == 3 and app.mirror_frame is None and app.fourcut is not None


def test_window_only_speaks_without_tab(monkeypatch):
    """탭 없이 맥북 창만: 녹음 없는 문장도 컴퓨터 TTS로 (예전엔 소리가 안 났음)."""
    from animal20q.audio import Audio
    a = Audio(tempfile.mkdtemp(), None, False, None)
    a.recorded_only = False
    a.tts = 'say'
    a.voice_dir = os.path.join(BASE, 'assets', 'voice')
    got = []
    monkeypatch.setattr(a, '_play_local', lambda segs: got.append(segs))
    a.say(['없는 문장이야', '그 동물은 크기가 너랑 비교하면 어땠어?'])
    assert got and got[0][0] == {'t': '없는 문장이야'} and got[0][1]['x'] == 'wav'
    assert a.tts_cmd('안녕')[0] == 'say' and a.tts_cmd('안녕')[-1] == '안녕'


def test_default_plays_only_team_recordings():
    """기본 설정: 탭으로 가는 말에는 팀 녹음만 들어가고 기계 목소리 문장은 없다."""
    app = make_app(['--mode', 'eval'])
    tab = FakeTab()
    app.audio.tab = tab
    play(app, '곰', label_band=2)
    segs = [sg for e in tab.events if 'seq' in e for sg in e['seq']]
    assert segs and all('v' in sg and sg['x'] == 'wav' for sg in segs)


def test_back_button_goes_to_previous_screen():
    store = tempfile.mkdtemp()
    app = make_app(['--virtual-kid', '126'], store=store)
    app.advance(100)
    assert app.ctx[0] == 'start' and not app.can_back()
    app.press(0)
    app.advance(100)
    assert app.ctx[0] == 'guardian' and app.view['can_back']
    app.draw()
    assert app.ui.back_rect is not None
    app.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=app.ui.back_rect.center))
    assert app.ctx[0] == 'start'                                       # 마우스로 ↩ 뒤로
    assert run_until(app, 'age_pred')
    app.press(0)
    app.press(UNKNOWN)                                                 # 다른 나이 → 2쪽
    assert app.ctx[:2] == ('age', 1)
    app.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKSPACE))
    assert app.ctx[:2] == ('age', 0)                                   # 1쪽으로
    app.go_back()
    assert app.ctx[0] == 'age_pred'                                    # 예측 화면으로
    app.press(0)
    app.press(0)                                                       # 나이 고름 → 저장
    assert run_until(app, 'challenge')
    app.go_back()
    assert app.ctx[0] == 'age' and app.phase == 'age'                  # 도전 화면 → 나이 화면
    app.press(1)                                                       # 다시 골라도
    lines = open(os.path.join(store, 'age_samples.jsonl'), encoding='utf-8').read().splitlines()
    assert len(lines) == 1                                             # 학습 자료는 한 번만 저장
    assert run_until(app, 'q')
    app.press(0)
    app.advance(100)
    assert run_until(app, 'q', answer=lambda a: 0, steps=50)
    n = app.S.q_count
    app.go_back()                                                      # 게임 중에는 한 문제 되돌리기
    assert app.S.q_count == n - 1


def test_tab_back_endpoint():
    port = free_port()
    app = make_app(['--tab-screen', '--tab-port', str(port), '--no-adb'])
    try:
        app.advance(100)
        app.press(0)
        app.advance(100)
        page = urllib.request.urlopen(f'http://127.0.0.1:{port}/').read().decode('utf-8')
        assert 'id="back"' in page
        urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}/back', method='POST')).read()
        app.run_commands()
        assert app.ctx[0] == 'start'
    finally:
        app.tab.close()


def test_photo_background_becomes_frame_color():
    """인생네컷: 사람만 남기고 배경을 프레임 칸 색(동물 옆 빈 배경)으로"""
    import numpy as np
    import pygame
    from driver import make_app
    from animal20q import frames as FR
    from animal20q.segment import replace_bg
    app = make_app()
    for _ in range(40):
        app.advance(60)
    f = app.cam.frame(124)
    a = app.person_alpha(f)                       # 가상 카메라 → 빈 배경 비교
    assert a is not None and 0.05 < a.mean() < 0.5
    g = [x for x in app.E.G if x.name == '곰'][0]
    fr, boxes = app.frame_for(g)
    cols = FR.cell_colors(fr, boxes)
    assert cols and all(min(c) > 240 for c in cols)          # 곰 프레임 칸 = 흰 배경
    rgb = np.zeros((4, 4, 3), np.uint8)
    out = replace_bg(rgb, np.array([[1, 0, 0, 0]] * 4, float), (250, 250, 250))
    assert out[0, 0].tolist() == [0, 0, 0] and out[0, 3].tolist() == [250, 250, 250]
    app.photos = [app.to_surface(f, mirror=True)] * 3
    app.photo_alphas = [a] * 3
    img = app.make_framed(g)
    x, y, w, h = boxes[0]
    corner = img.get_at((x + w - 6, y + 6))[:3]              # 사진 칸 오른쪽 위 = 배경 → 흰색
    assert min(corner) > 235


def test_predicted_age_always_shown_after_measuring():
    """키가 어른처럼 커도 [나이로 할게요]를 누르면 잰 키로 예측 나이를 꼭 보여 줌 (학습 자료로는 저장 안 함)."""
    store = tempfile.mkdtemp()
    app = make_app(['--virtual-kid', '172'], store=store)
    assert run_until(app, 'adult')
    app.press(1)                                                       # 나이로 할게요
    assert app.ctx[0] == 'age_pred' and 3 <= app.ctx[1] <= 13
    app.press(0)
    assert app.ctx[0] == 'age'
    app.press(0)
    assert not os.path.exists(os.path.join(store, 'age_samples.jsonl'))


def test_korean_filenames_from_mac_nfd(tmp_path):
    """맥에서 옮긴 한글 파일 이름(자모 분리, NFD)도 프레임·동물 그림을 찾는다 (파이에서 기본 프레임이 뜨던 문제)."""
    import unicodedata
    from animal20q.paths import find
    from animal20q import frames as FR
    d = tmp_path / 'frames'
    d.mkdir()
    (d / unicodedata.normalize('NFD', '포큐파인.png')).write_bytes(b'x')
    (d / 'default.png').write_bytes(b'x')
    assert find(str(d), '포큐파인.png') is not None
    assert os.path.basename(FR.frame_path(str(tmp_path), '포큐파인')) != 'default.png'


def test_record_print_taps_parser():
    """프린터 자동 인쇄 기록: 탭 터치 원값(getevent) → 화면 좌표·기다리는 시간."""
    sys.path.insert(0, os.path.join(BASE, 'tools'))
    import record_print_taps as R
    p = R.touch_device('add device 1: /dev/input/event2\\n  name:     "sec_touchscreen"\\n  events:\\n'
                       '    ABS (0003): ABS_MT_POSITION_X    : value 0, min 0, max 4095, fuzz 0\\n'
                       '                ABS_MT_POSITION_Y    : value 0, min 0, max 4095, fuzz 0\\n'.replace('\\\\n', '\\n'))
    assert p == ('/dev/input/event2', 4095, 4095)
    assert R.screen_size('Physical size: 1200x2000') == (1200, 2000)
    assert R.rotation('  SurfaceOrientation: 1') == 1
    ev = ['[ 100.000000] EV_ABS ABS_MT_TRACKING_ID 00000001', '[ 100.000000] EV_KEY BTN_TOUCH DOWN',
          '[ 100.000000] EV_ABS ABS_MT_POSITION_X 00000800', '[ 100.000000] EV_ABS ABS_MT_POSITION_Y 00000400',
          '[ 100.100000] EV_ABS ABS_MT_TRACKING_ID ffffffff', '[ 100.100000] EV_KEY BTN_TOUCH UP',
          '[ 103.000000] EV_KEY BTN_TOUCH DOWN', '[ 103.000000] EV_ABS ABS_MT_POSITION_X 00000100',
          '[ 103.000000] EV_ABS ABS_MT_POSITION_Y 00000f00', '[ 103.200000] EV_KEY BTN_TOUCH UP']
    t = R.parse_getevent(ev, 4095, 4095, (1200, 2000), 0, 95.0)
    assert len(t) == 2 and abs(t[0]['x'] - 600) <= 1 and abs(t[0]['y'] - 500) <= 1 and abs(t[0]['t'] - 5.0) < 0.01
    t90 = R.parse_getevent(ev[:6], 4095, 4095, (1200, 2000), 1, 95.0)
    assert abs(t90[0]['x'] - 500) <= 1 and abs(t90[0]['y'] - 600) <= 1          # 가로로 돌린 탭
    d = R.to_taps(t, 95.0)
    assert d['force_stop'] and len(d['taps']) == 2 and d['taps'][0]['wait'] >= 2.5 and d['wait_first'] >= 5
