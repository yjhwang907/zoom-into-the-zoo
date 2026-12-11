"""갤럭시탭을 아이 화면으로 쓰기.

라즈베리파이(또는 맥북)가 아이 화면을 그려서 작은 웹 서버로 보내고,
탭의 크롬이 그 화면을 전체 화면으로 띄운다. 탭은 화면 표시(+ 소리·카메라) 전용이고,
게임 조작은 아두이노 버튼으로만 한다 (탭을 터치해도 게임은 반응하지 않는다).

연결 (USB 한 줄):
    adb reverse tcp:8765 tcp:8765      → 탭 크롬에서 http://localhost:8765
    adb forward tcp:8080 tcp:8080      → 탭 IP Webcam 영상을 맥북에서 http://127.0.0.1:8080/video
Wi-Fi로 쓸 때는 탭 크롬에서 http://<맥북 IP>:8765 를 열면 된다.

원본 카메라 영상은 보내지 않는다. 보내는 것은 아이 화면(그림)뿐이다.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pygame

from .audio import VOICE_CT

PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>동물 스무고개</title>
<style>
html,body{margin:0;height:100%;background:#000;overflow:hidden;touch-action:none;-webkit-user-select:none;user-select:none}
#v{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
#m{position:absolute;left:0;right:0;bottom:12px;text-align:center;color:#888;font:16px sans-serif}
#mute{position:absolute;top:10px;right:10px;width:64px;height:64px;border-radius:32px;border:3px solid #fff;
  background:rgba(0,0,0,.45);color:#fff;font:34px sans-serif;line-height:58px;text-align:center;z-index:9}
#mute.on{background:#d33}
#repeat{position:absolute;top:10px;right:88px;height:54px;padding:0 14px;border-radius:18px;border:2px solid #fff;background:#263238;color:#fff;font:bold 20px sans-serif;line-height:50px;z-index:9}
#back{position:absolute;top:10px;left:10px;height:84px;padding:0 30px 0 18px;border-radius:42px;border:4px solid #fff;
  background:rgba(0,0,0,.55);color:#fff;font:bold 36px sans-serif;line-height:76px;z-index:9;display:none}
#back b{display:inline-block;width:56px;height:56px;border-radius:28px;background:#ffd666;color:#333;text-align:center;line-height:56px;margin-right:12px;vertical-align:middle}
</style></head><body>
<img id="v" src="/stream" alt="">
<div id="mute" aria-label="소리 끄기/켜기">🔊</div>
<div id="repeat" aria-label="다시 듣기">다시 듣기</div>
<div id="back" aria-label="뒤로가기"><b>↩</b>뒤로가기</div>
<div id="m">준비 중… (소리가 안 나오면 직원이 화면을 한 번 눌러 주세요)</div>
<script>
const v=document.getElementById('v'), m=document.getElementById('m');
let unlocked=false, voice=null, muted=%%MUTED%%;
const VOICE=%%VOICE%%;   // 크롬 TTS 목소리: rate 빠르기, pitch 높이 (어린이 목소리: 높고 조금 빠르게)
// 어린이처럼 들리는 한국어 목소리를 먼저 고른다 (기기에 있는 것 중). 없으면 아무 한국어 목소리 + pitch로 높인다.
const PREF=['SunHi','선희','Yuna','유나','Female','여성','ko-kr-x-kob','ko-kr-x-kod','ko-KR-language'];
function pickVoice(){const vs=speechSynthesis.getVoices().filter(x=>x.lang&&x.lang.replace('_','-').startsWith('ko'));
  voice=null;for(const p of PREF){voice=vs.find(x=>x.name.includes(p)||(x.voiceURI||'').includes(p));if(voice)break;}
  if(!voice)voice=vs[0]||null;}
const mb=document.getElementById('mute');
function showMute(){mb.textContent=muted?'🔇':'🔊';mb.classList.toggle('on',muted);}
function setMute(on,send){muted=!!on;showMute();if(muted)stopVoice();
  if(send)fetch('/mute?'+(muted?'on':'off'),{method:'POST'}).catch(()=>{});}
mb.addEventListener('pointerdown',ev=>{ev.preventDefault();ev.stopPropagation();setMute(!muted,true);unlockOnce();});
document.getElementById('repeat').addEventListener('pointerdown',ev=>{ev.preventDefault();ev.stopPropagation();unlockOnce();fetch('/repeat',{method:'POST'}).catch(()=>{});});
const bk=document.getElementById('back');      // 왼쪽 위 ↩ 뒤로 (뒤로 갈 화면이 있을 때만 보임)
bk.addEventListener('pointerdown',ev=>{ev.preventDefault();ev.stopPropagation();unlockOnce();fetch('/back',{method:'POST'}).catch(()=>{});});
if('speechSynthesis' in window){pickVoice();speechSynthesis.onvoiceschanged=pickVoice;}
function onEvent(d){
  if(d.mute!==undefined){setMute(d.mute,false);return;}
  if(d.back!==undefined){bk.style.display=d.back?'block':'none';return;}
  if(!unlocked||muted)return;
  if(d.sound){const a=new Audio('/sound/'+encodeURIComponent(d.sound));a.play().catch(()=>{});}
  if(d.say!==undefined)d.seq=d.say?[{t:d.say}]:[];
  if(d.seq!==undefined)playSeq(d.seq);
}
// 기린 목소리: 미리 만든 파일(/voice/열쇠.mp3·.wav 어린이 녹음)이 있으면 그 파일, 없으면 크롬 TTS. 새 대사가 오면 앞 대사는 멈춤.
let token=0, cur=null;
function stopVoice(){token++;try{speechSynthesis.cancel();}catch(_){}if(cur){try{cur.pause();}catch(_){}cur=null;}}
function sayTTS(t){return new Promise(r=>{if(!('speechSynthesis' in window))return r();const u=new SpeechSynthesisUtterance(t);u.lang='ko-KR';if(voice)u.voice=voice;
  u.rate=VOICE.rate;u.pitch=VOICE.pitch;u.onend=u.onerror=()=>r();speechSynthesis.speak(u);setTimeout(r,600+t.length*260);});}
function playFile(k,x){return new Promise(r=>{const a=new Audio('/voice/'+k+'.'+(x||'mp3'));cur=a;a.onended=a.onerror=()=>r();a.play().catch(()=>r());});}
async function playSeq(seq){stopVoice();if(muted)return;const my=token;for(const s of seq){if(my!==token||muted)return;if(s.v)await playFile(s.v,s.x);else if(s.t)await sayTTS(s.t);}}
function listen(){const es=new EventSource('/events');es.onmessage=e=>{try{onEvent(JSON.parse(e.data));}catch(_){}};es.onerror=()=>{es.close();setTimeout(listen,1500);};}
listen();
let lock=null;
async function awake(){try{if('wakeLock' in navigator&&!lock){lock=await navigator.wakeLock.request('screen');lock.addEventListener('release',()=>lock=null);}}catch(e){}}
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')awake();});
v.onerror=()=>setTimeout(()=>{v.src='/stream?'+Date.now();},1000);
// 탭은 화면 표시 전용: 게임 조작은 아두이노 버튼으로만 한다.
// 크롬 규칙상 소리·전체 화면은 '첫 터치'가 있어야 켜지므로, 라즈베리파이가 adb로 한 번 대신 눌러 준다.
// 오른쪽 위 🔊/🔇 버튼만은 터치로 누를 수 있다 (소리 끄기·켜기, 모든 화면에서). 나머지 터치는 게임에 쓰지 않음.
function unlockOnce(){if(!unlocked){unlocked=true;m.style.display='none';try{speechSynthesis.speak(new SpeechSynthesisUtterance(''));}catch(_){}}}
showMute();
document.addEventListener('pointerdown',ev=>{
  ev.preventDefault();
  unlockOnce();
  if(!document.fullscreenElement){document.documentElement.requestFullscreen().catch(()=>{});}
  awake();
});
document.addEventListener('contextmenu',ev=>ev.preventDefault());
awake();
</script></body></html>
"""


STAFF_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>직원 화면</title>
<style>body{margin:0;background:#111;font-family:sans-serif}img{width:100%;height:calc(100vh - 54px);object-fit:contain}
#bar{height:54px;display:flex;gap:8px;align-items:center;padding:0 10px;color:#ccc}
button{font-size:16px;padding:8px 14px;border-radius:8px;border:0;cursor:pointer}
.g{background:#2f8a57;color:#fff}.t{background:#3a6fb7;color:#fff}</style></head>
<body><div id="bar">모드: <button class="g" onclick="m('game')">게임 모드</button>
<button class="t" onclick="m('train')">학습 모드 (추측 없이 → 정답 고르기)</button>
<button onclick="c('undo')">↩ 뒤로가기</button><button onclick="c('restart')">처음으로</button>
<button id="mu" onclick="mu()">🔊 소리 끄기</button><a href="/staff/age_samples.csv" style="color:#9cf">나이 자료 CSV</a><span id="s"></span></div>
<img src="/stream_staff" onerror="setTimeout(()=>this.src='/stream_staff?'+Date.now(),1000)">
<script>function c(x){fetch('/staff/'+x,{method:'POST'}).then(r=>r.text()).then(t=>document.getElementById('s').textContent=t);}
function m(x){fetch('/staff/mode?'+x,{method:'POST'}).then(r=>r.text()).then(t=>document.getElementById('s').textContent=t);}
let M=false;function show(){document.getElementById('mu').textContent=M?'🔇 소리 켜기':'🔊 소리 끄기';}
function mu(){fetch('/mute?'+(M?'off':'on'),{method:'POST'}).then(r=>r.text()).then(t=>{M=(t==='on');show();});}
fetch('/mute').then(r=>r.text()).then(t=>{M=(t==='on');show();});
(function ev(){const es=new EventSource('/events');es.onmessage=e=>{try{const d=JSON.parse(e.data);if(d.mute!==undefined){M=d.mute;show();}}catch(_){}};es.onerror=()=>{es.close();setTimeout(ev,2000);};})();</script>
</body></html>"""


class _Stream:
    def __init__(self):
        self.jpg = None
        self.seq = 0
        self.last = 0.0
        self.clients = 0


class TabScreen:
    def __init__(self, port=8765, size=(1280, 768), fps=12, sound_dir=None, voice_dir=None, voice_opts=None,
                 csv_path=None):
        self.port = port
        self.voice_dir = voice_dir
        self.voice_opts = {'rate': 1.1, 'pitch': 1.6, **(voice_opts or {})}
        self.muted = False               # 음소거 (탭 🔊 버튼 · 직원 화면 · 키보드 m)
        self.csv_path = csv_path         # 함수: 나이 학습 자료 CSV 글자를 돌려줌 (직원 화면 내려받기)
        self.size = size
        self.min_dt = 1.0 / fps
        self.sound_dir = sound_dir
        self._cv = threading.Condition()
        self.kid, self.staff = _Stream(), _Stream()
        self._events: list = []          # (번호, json 문자열) 최근 50개
        self.commands: list = []         # 직원 화면에서 온 명령 (모드 바꾸기)
        self._ev_seq = 0
        self.surface = pygame.Surface(size)
        self.status = f'탭 화면 서버 :{port}'
        srv = self

        class H(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a):
                pass

            def _bytes(self, body, ctype):
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def _mjpeg(self, st):
                self.send_response(200)
                self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self.end_headers()
                st.clients += 1
                seen = -1
                try:
                    while True:
                        with srv._cv:
                            srv._cv.wait_for(lambda: st.seq != seen, timeout=2.0)
                            jpg, seen = st.jpg, st.seq
                        if jpg is None:
                            continue
                        self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                                         + str(len(jpg)).encode() + b'\r\n\r\n' + jpg + b'\r\n')
                        self.wfile.flush()
                except Exception:
                    pass
                finally:
                    st.clients -= 1

            def _sse(self):
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self.end_headers()
                with srv._cv:
                    seen = srv._ev_seq
                try:
                    # 새로 붙은 화면(탭 새로고침·인쇄 앱에서 돌아옴·연결 끊겼다 다시 붙음)에는 지금 상태를 먼저 알려 줌.
                    # (안 그러면 뒤로가기·음소거 버튼이 다음에 상태가 '바뀔' 때까지 사라져 있음)
                    for d in ({'back': bool(getattr(srv, '_back', False))}, {'mute': bool(srv.muted)}):
                        self.wfile.write(b'data: ' + json.dumps(d).encode('utf-8') + b'\n\n')
                    self.wfile.flush()
                    while True:
                        with srv._cv:
                            srv._cv.wait_for(lambda: srv._ev_seq != seen, timeout=10.0)
                            new = [e for e in srv._events if e[0] > seen]
                            seen = srv._ev_seq
                        if not new:
                            self.wfile.write(b': ping\n\n')
                        for _, data in new:
                            self.wfile.write(b'data: ' + data.encode('utf-8') + b'\n\n')
                        self.wfile.flush()
                except Exception:
                    pass

            def do_POST(self):
                path, _, qs = self.path.partition('?')
                if path in ('/back', '/repeat'):
                    srv.commands.append((path[1:], None))
                    return self._bytes(b'ok', 'text/plain; charset=utf-8')
                if path == '/mute' and qs in ('on', 'off', 'toggle'):
                    on = (not srv.muted) if qs == 'toggle' else qs == 'on'
                    srv.set_mute(on)
                    srv.commands.append(('mute', on))
                    return self._bytes(('on' if on else 'off').encode(), 'text/plain; charset=utf-8')
                if path in ('/staff/undo', '/staff/restart'):
                    srv.commands.append((path[7:], None))
                    return self._bytes(('↩ 되돌리기' if path.endswith('undo') else '처음으로').encode('utf-8'), 'text/plain; charset=utf-8')
                if path == '/staff/mode' and qs in ('game', 'train', 'eval'):
                    srv.commands.append(('mode', qs))
                    return self._bytes(f'→ {qs} 모드로 바꿔요 (지금 판은 기록하지 않고 새로 시작)'.encode('utf-8'), 'text/plain; charset=utf-8')
                self.send_error(404)

            def do_GET(self):
                path = self.path.split('?')[0]
                if path in ('/', '/index.html'):
                    page = PAGE.replace('%%VOICE%%', json.dumps(srv.voice_opts)).replace('%%MUTED%%', 'true' if srv.muted else 'false')
                    self._bytes(page.encode('utf-8'), 'text/html; charset=utf-8')
                elif path == '/mute':
                    self._bytes(('on' if srv.muted else 'off').encode(), 'text/plain; charset=utf-8')
                elif path == '/staff/age_samples.csv':
                    txt = srv.csv_path() if callable(srv.csv_path) else ''
                    body = ('\ufeff' + (txt or '')).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/csv; charset=utf-8')
                    self.send_header('Content-Disposition', 'attachment; filename="age_samples.csv"')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path.startswith('/voice/') and srv.voice_dir:
                    name = os.path.basename(path[7:])
                    fp = os.path.join(srv.voice_dir, name)
                    ext = name.rsplit('.', 1)[-1]
                    if ext in VOICE_CT and os.path.exists(fp):
                        return self._bytes(open(fp, 'rb').read(), VOICE_CT[ext])
                    self.send_error(404)
                elif path == '/staff':
                    self._bytes(STAFF_PAGE.encode('utf-8'), 'text/html; charset=utf-8')
                elif path == '/stream':
                    self._mjpeg(srv.kid)
                elif path == '/stream_staff':
                    self._mjpeg(srv.staff)
                elif path == '/events':
                    self._sse()
                elif path.startswith('/sound/') and srv.sound_dir:
                    import urllib.parse
                    name = os.path.basename(urllib.parse.unquote(path[7:]))
                    for ext, ct in (('wav', 'audio/wav'), ('ogg', 'audio/ogg'), ('mp3', 'audio/mpeg')):
                        fp = os.path.join(srv.sound_dir, f'{name}.{ext}')
                        if os.path.exists(fp):
                            return self._bytes(open(fp, 'rb').read(), ct)
                    self.send_error(404)
                else:
                    self.send_error(404)


        self.httpd = ThreadingHTTPServer(('0.0.0.0', port), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def clients(self):
        return self.kid.clients

    def due(self, staff=False) -> bool:
        """지금 새 화면을 그려 보낼 차례인지 (보는 화면이 없으면 그리지 않는다)."""
        st = self.staff if staff else self.kid
        return st.clients > 0 and time.time() - st.last >= self.min_dt

    def publish(self, surf: pygame.Surface, staff=False):
        st = self.staff if staff else self.kid
        buf = io.BytesIO()
        pygame.image.save(surf, buf, 'screen.jpg')
        with self._cv:
            st.jpg = buf.getvalue()
            st.seq += 1
            st.last = time.time()
            self._cv.notify_all()

    def event(self, d: dict):
        """탭에서 효과음 재생(sound) · 말하기(say)."""
        with self._cv:
            self._ev_seq += 1
            self._events.append((self._ev_seq, json.dumps(d, ensure_ascii=False)))
            del self._events[:-50]
            self._cv.notify_all()

    def set_back(self, on: bool):
        """탭의 ↩ 뒤로 버튼 보이기/숨기기 (바뀔 때만 알림)."""
        on = bool(on)
        if getattr(self, '_back', None) != on:
            self._back = on
            self.event({'back': on})

    def set_mute(self, on: bool):
        """음소거 켜기/끄기 → 탭·직원 화면에 바로 알림 (탭은 말하던 것도 즉시 멈춤)."""
        self.muted = bool(on)
        self.event({'mute': self.muted})

    def close(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass


def adb_setup(screen_port: int | None, cam_port: int | None, log=print) -> bool:
    """USB로 연결된 탭과 포트를 잇는다. adb가 없거나 탭이 없으면 False (Wi-Fi로 쓰면 무시해도 됨)."""
    adb = shutil.which('adb')
    if not adb:
        log('adb가 없어요 → USB 연결 대신 Wi-Fi 주소로 쓰거나 README의 adb 설치를 따라 하세요')
        return False
    try:
        out = subprocess.run([adb, 'devices'], capture_output=True, text=True, timeout=8).stdout
    except Exception as e:
        log(f'adb 실행 실패: {e}')
        return False
    devs = [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip().endswith('device')]
    if not devs:
        bad = [ln for ln in out.splitlines()[1:] if 'unauthorized' in ln]
        log('탭에서 "USB 디버깅 허용"을 눌러 주세요' if bad else 'USB로 연결된 탭이 없어요 (USB 디버깅 켜기 확인)')
        return False
    ok = True
    try:
        if screen_port:
            subprocess.run([adb, 'reverse', f'tcp:{screen_port}', f'tcp:{screen_port}'], check=True, timeout=8,
                           capture_output=True)
        if cam_port:
            subprocess.run([adb, 'forward', f'tcp:{cam_port}', f'tcp:{cam_port}'], check=True, timeout=8,
                           capture_output=True)
    except Exception as e:
        log(f'adb 포트 연결 실패: {e}')
        ok = False
    if ok:
        log(f'탭 USB 연결됨 ({devs[0]}): 화면 localhost:{screen_port}, 카메라 127.0.0.1:{cam_port}')
    return ok


class AdbKeeper:
    """라즈베리파이가 갤탭을 조종: USB로 꽂히면 포트를 잇고, 화면을 켜 두고, IP Webcam과 게임 화면(크롬)을 띄운다.
    탭을 뺐다 다시 꽂아도 5초 안에 다시 이어진다."""

    def __init__(self, screen_port, cam_port, launch=True, log=print, every=5.0):
        self.screen_port, self.cam_port, self.launch, self.log = screen_port, cam_port, launch, log
        self.adb = shutil.which('adb')
        self.serial = None
        self.status = 'adb 없음' if not self.adb else '탭 기다리는 중'
        self._stop = False
        if self.adb:
            threading.Thread(target=self._loop, args=(every,), daemon=True).start()

    def _run(self, *a, timeout=8):
        return subprocess.run([self.adb, *a], capture_output=True, text=True, timeout=timeout)

    def _loop(self, every):
        while not self._stop:
            try:
                self.tick()
            except Exception as e:
                self.status = f'adb 오류: {type(e).__name__}'
            time.sleep(every)

    def tick(self):
        out = self._run('devices').stdout
        devs = [ln.split()[0] for ln in out.splitlines()[1:] if ln.strip().endswith('device')]
        if not devs:
            self.serial = None
            self.status = '탭에서 "USB 디버깅 허용"을 눌러 주세요' if 'unauthorized' in out else '탭 연결 안 됨'
            return
        dev = devs[0]
        if self.screen_port:
            self._run('-s', dev, 'reverse', f'tcp:{self.screen_port}', f'tcp:{self.screen_port}')
        if self.cam_port:
            self._run('-s', dev, 'forward', f'tcp:{self.cam_port}', f'tcp:{self.cam_port}')
        if dev != self.serial:                       # 새로 꽂힘 → 탭 준비
            self.serial = dev
            self.log(f'탭 USB 연결됨 ({dev})')
            if self.launch:
                self.prepare(dev)
        self.status = f'탭 연결됨 ({dev})'

    def prepare(self, dev):
        sh = lambda *c: self._run('-s', dev, 'shell', *c)
        sh('svc', 'power', 'stayon', 'usb')                      # USB 연결 중엔 화면 안 꺼짐
        sh('input', 'keyevent', 'KEYCODE_WAKEUP')
        if self.cam_port:                                        # IP Webcam 서버 켜기 (앱 설정은 미리 해 둠)
            sh('am', 'start', '-n', 'com.pas.webcam/.Rolling')
            time.sleep(4)
        if self.screen_port:                                     # 게임 화면을 크롬으로 앞에 띄우기
            sh('am', 'start', '-a', 'android.intent.action.VIEW', '-d', f'http://localhost:{self.screen_port}',
               'com.android.chrome')
            time.sleep(4)
            # 크롬은 '첫 터치'가 있어야 소리·전체 화면을 허락하므로 파이가 화면 가운데를 한 번 대신 누른다
            # (게임에는 아무 영향 없음: 탭 터치는 게임 조작에 쓰이지 않음)
            w, h = 1200, 2000
            try:
                size = sh('wm', 'size').stdout.strip().split()[-1]
                w, h = (int(v) for v in size.split('x'))
            except Exception:
                pass
            sh('input', 'tap', str(w // 2), str(h // 2))

    def close(self):
        self._stop = True
