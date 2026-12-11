#!/usr/bin/env bash
# 부스용 실행 (라즈베리파이): 아이 화면·카메라 = 갤럭시탭(USB), 버튼·귀 LED = GPIO(브레드보드)
#   모니터 없이:        bash scripts/run.sh --headless   (자동 실행 서비스가 이렇게 켬)
#   모니터에 직원 화면:  bash scripts/run.sh --debug
#   다른 옵션은 README 실행 옵션 표를 보세요.
cd "$(dirname "$0")/.."
ARGS=(--tab)
if [ -z "$DISPLAY" ] && [ -z "$WAYLAND_DISPLAY" ]; then ARGS+=(--headless); fi
exec .venv/bin/python -m animal20q "${ARGS[@]}" "$@"
