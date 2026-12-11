"""assets/voice 의 녹음을 한꺼번에 빠르게/느리게 (음 높이는 그대로, ffmpeg atempo).

  python3 tools/speed_voices.py 1.2      지금 파일들을 1.2배속으로 (이미 바꾼 배속은 _speed.txt 에 적혀 있어 두 번 곱하지 않음)
  python3 tools/speed_voices.py 1.0      _speed.txt 기준으로 원래 빠르기로 되돌림 (조금 음질이 깎임 → 원본 다시 넣기를 권함)
"""
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VD = os.path.join(BASE, 'assets', 'voice')


def main():
    want = float(sys.argv[1]) if len(sys.argv) > 1 else 1.2
    sp = os.path.join(VD, '_speed.txt')
    now = float(open(sp).read().split()[0]) if os.path.exists(sp) else 1.0
    k = want / now
    if abs(k - 1) < 1e-3:
        print(f'이미 {want}배속이에요.')
        return
    files = [f for f in os.listdir(VD) if f.rsplit('.', 1)[-1] in ('wav', 'mp3', 'm4a', 'ogg') and '.tmp.' not in f]
    for i, f in enumerate(files, 1):
        p = os.path.join(VD, f)
        tmp = p + '.tmp.' + f.rsplit('.', 1)[-1]
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', p, '-filter:a', f'atempo={k:.4f}', tmp], check=True)
        os.replace(tmp, p)
        if i % 100 == 0:
            print(f'  {i}/{len(files)}')
    open(sp, 'w').write(f'{want}\n')
    print(f'{len(files)}개 → {want}배속')


if __name__ == '__main__':
    main()
