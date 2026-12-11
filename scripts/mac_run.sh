#!/usr/bin/env bash
# 맥북 + 아두이노 버튼 + 갤럭시탭(화면·카메라).  실행:  bash scripts/mac_run.sh
#   갤럭시탭 없이 흐름만:   bash scripts/mac_run.sh --camera virtual
#   탭을 Wi-Fi로:          bash scripts/mac_run.sh --no-adb --camera-url http://192.168.0.5:8080/video
#   아두이노 없이(키보드):   bash scripts/mac_run.sh --no-serial
cd "$(dirname "$0")/.."
exec .venv/bin/python -m animal20q --tab --debug "$@"
