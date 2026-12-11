#!/usr/bin/env bash
# 라즈베리파이 5 (Raspberry Pi OS Bookworm 64비트) 설치 스크립트
#   라즈베리파이 = 게임 + 갤럭시탭 조종(USB) + 버튼 5개·귀 LED 2개(GPIO, 브레드보드)
# 사용: cd ~/animal20q && bash scripts/setup.sh
set -e
cd "$(dirname "$0")/.."
DIR="$(pwd)"
echo "== 1/6 시스템 패키지 (adb = 갤탭 조종, 한글 글꼴)"
sudo apt update
sudo apt install -y python3-venv python3-numpy python3-gpiozero python3-lgpio fonts-noto-cjk libsdl2-ttf-2.0-0 adb android-sdk-platform-tools-common curl ffmpeg
echo "== 2/6 가상환경 + 파이썬 패키지 (pygame-ce, mediapipe 등, 몇 분 걸려요)"
python3 -m venv --system-site-packages .venv      # GPIO 라이브러리(gpiozero·lgpio)는 시스템 것을 씀
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
echo "== 3/6 얼굴 점 모델 받기 (약 4MB)"
mkdir -p assets/models
[ -s assets/models/selfie_segmenter.tflite ] || curl -fsL -o assets/models/selfie_segmenter.tflite \
  https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite \
  || echo "※ 사람 분리 모델을 못 받았어요 (인생네컷 배경은 빈 배경 비교로 바꿔요)"
[ -s assets/models/face_landmarker.task ] || curl -fL -o assets/models/face_landmarker.task \
  https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task \
  || echo "※ 모델을 못 받았어요. 인터넷 연결 후 다시 실행하세요 (그동안은 키만으로 나이 추정)."
echo "== 4/6 GPIO·갤탭 USB 권한"
sudo usermod -aG gpio,dialout,plugdev "$USER" || true
echo "== 5/6 켜지면 자동 실행 (systemd 서비스, 모니터 없어도 동작)"
sed -e "s#__DIR__#$DIR#g" -e "s#__USER__#$USER#g" scripts/animal20q.service | sudo tee /etc/systemd/system/animal20q.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable animal20q.service
rm -f ~/.config/autostart/animal20q.desktop        # 예전 방식(데스크톱 자동 실행)은 끔
chmod +x scripts/run.sh
echo "== 점검: 프로그램·나이 모델·녹음 목소리"
.venv/bin/python - <<'PY'
import os, sys
sys.path.insert(0, os.getcwd())
from animal20q import age_model as AM
from animal20q.age_lr import AgeLR
m = AgeLR.load('data/' + AM.REF_FILE, os.path.expanduser('~/.animal20q/age_model.json'), 'data/age_synth_v2.npz', 'data/age_lr_default.json')
r = m.predict({'height': 125})
print(f"  나이 모델 OK: 키 125cm → 약 {r['age']:.1f}살 ({m.summary()})")
n = len([f for f in os.listdir('assets/voice') if f.endswith(('.wav', '.mp3'))])
print(f"  녹음 목소리 {n}개" + ("" if n > 700 else "  ← 너무 적어요! assets/voice 를 다시 복사하세요"))
print("  얼굴 모델", "OK" if os.path.exists('assets/models/face_landmarker.task') else "없음 (키만으로 나이 추정)")
print("  사람 분리 모델", "OK" if os.path.exists('assets/models/selfie_segmenter.tflite') else "없음 (처음 실행할 때 받거나 빈 배경 비교)")
PY
echo "== 6/6 완료!"
echo "  다시 부팅하면 자동으로 켜져요:  sudo reboot"
echo "  지금 바로 직접 실행(시험):       bash scripts/run.sh"
echo "  자동 실행 기록 보기:             journalctl -u animal20q -f"
echo "  자동 실행 멈추기/켜기:           sudo systemctl stop animal20q / sudo systemctl start animal20q"
