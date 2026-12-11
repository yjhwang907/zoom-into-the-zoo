#!/usr/bin/env bash
# 맥북 설치: 터미널에서  bash scripts/mac_setup.sh
set -e
cd "$(dirname "$0")/.."
echo "== 동물 스무고개 AI: 맥북 설치 =="
if ! command -v python3 >/dev/null; then
  echo "python3가 없어요. https://www.python.org/downloads/macos/ 에서 설치한 뒤 다시 실행하세요."
  exit 1
fi
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt     # mediapipe가 OpenCV(contrib)도 같이 설치
echo "== 얼굴 점 모델 받기 (얼굴너비·눈동자 사이 재기용, 약 4MB)"
mkdir -p assets/models
[ -s assets/models/selfie_segmenter.tflite ] || curl -fsL -o assets/models/selfie_segmenter.tflite \
  https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite \
  || echo "※ 사람 분리 모델을 못 받았어요 (인생네컷 배경은 빈 배경 비교로 바꿔요)"
[ -s assets/models/face_landmarker.task ] || curl -fL -o assets/models/face_landmarker.task \
  https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task \
  || echo "※ 모델을 못 받았어요. 인터넷 연결 후 이 스크립트를 다시 실행하세요 (그동안은 키만으로 나이 추정)." 
if ! command -v adb >/dev/null; then
  if command -v brew >/dev/null; then
    echo "== 갤럭시탭 USB 연결용 adb 설치 (Homebrew)"
    brew install --cask android-platform-tools || true
  else
    echo "※ adb가 없어요. 갤럭시탭을 USB로 쓰려면 README '맥북 + 갤럭시탭' 장의 adb 설치를 따라 하세요."
  fi
fi
chmod +x scripts/mac_run.sh
echo
echo "설치 완료! 실행:  bash scripts/mac_run.sh"
