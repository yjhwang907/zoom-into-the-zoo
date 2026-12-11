# 라즈베리파이 5에 넣기

## 준비물
- 라즈베리파이 5 (Raspberry Pi OS Bookworm 64비트)
- USB 메모리 (또는 맥과 같은 Wi‑Fi/핫스폿)
- 설치할 때만 인터넷 (휴대폰 핫스폿 가능)

## 1. 파일 옮기기 (둘 중 하나)
**A. USB 메모리**
1. 맥: `animal20q_pi.zip` 을 USB 메모리에 복사
2. 파이: USB를 꽂고 터미널에서
   ```bash
   cp /media/$USER/*/animal20q_pi.zip ~/
   cd ~ && unzip -o animal20q_pi.zip -d animal20q
   ```

**B. 같은 Wi‑Fi (맥 터미널에서, `<파이이름>` 은 파이 사용자·주소)**
```bash
scp ~/Downloads/animal20q_pi.zip <사용자>@<파이주소>:~/
ssh <사용자>@<파이주소> "cd ~ && unzip -o animal20q_pi.zip -d animal20q"
```

## 2. 설치 (처음 한 번, 인터넷 필요, 10~20분)
```bash
cd ~/animal20q
bash scripts/setup.sh
sudo reboot
```
마지막에 `나이 모델 OK`, `녹음 목소리 731개` 가 나오면 성공.

## 3. 실행
- 다시 켜면 **자동으로 시작** (갤탭 USB 연결, GPIO 버튼 5개·귀 LED 2개)
- 직접 시험: `bash scripts/run.sh --debug` (모니터가 있으면 직원 화면도 보임)
- 자동 실행 끄기/켜기: `sudo systemctl stop animal20q` / `sudo systemctl start animal20q`
- 기록 보기: `journalctl -u animal20q -f`

## 4. 새 버전으로 바꿀 때
```bash
sudo systemctl stop animal20q
cd ~ && unzip -o animal20q_pi.zip -d animal20q
sudo systemctl start animal20q
```
설치(setup.sh)는 다시 안 해도 됨 (requirements.txt 가 바뀐 경우만).
나이 학습 자료·모델(`~/.animal20q/`)은 프로그램 폴더 밖이라 그대로 남음.

## 5. 나이 모델 정기 학습 (일주일에 한 번)
```bash
cd ~/animal20q && .venv/bin/python -m animal20q.age_train
```
