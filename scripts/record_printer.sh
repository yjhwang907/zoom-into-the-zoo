#!/usr/bin/env bash
# 샤오미 프린터 자동 인쇄 설정 (처음 한 번, 또는 Xiaomi Home 화면이 바뀌었을 때) — 다시 하면 예전 기록을 덮어씀
#   cd ~/animal20q && bash scripts/record_printer.sh
#   탭을 가로로 고정하고 기록:  bash scripts/record_printer.sh --landscape
cd "$(dirname "$0")/.."
echo "== 게임을 잠깐 멈춰요"
sudo systemctl stop animal20q 2>/dev/null
adb kill-server 2>/dev/null; adb start-server   # 게임과 함께 꺼진 adb 를 이 창에서 다시 켬
.venv/bin/python tools/record_print_taps.py "$@" || { sudo systemctl start animal20q; exit 1; }
echo
read -r -p "기록한 대로 한 번 시험 인쇄해 볼까요? (y/n) " yn
if [ "$yn" = "y" ]; then .venv/bin/python tools/record_print_taps.py --test; fi
echo "== 게임 다시 켜요"
sudo systemctl start animal20q
echo "끝! 이제 [출력하기]를 누르면 파이가 탭을 대신 눌러 자동으로 인쇄해요."
