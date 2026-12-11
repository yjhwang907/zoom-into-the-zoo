# SD카드로 라즈베리파이에 새로 설치하기 (2026-12-02 판)

이 판에 들어간 것: 기준 사진(170cm·1:1) 키 보정, 머리 끝만 보는 키 재기, 키+얼굴로 나이 추정, 녹음 목소리 730개, 팀 프레임 23개.

## 1. 맥에서 — SD카드에 복사
1. 파이를 끄고 SD카드를 빼서 맥에 꽂아요.
2. Finder 왼쪽에 **bootfs** 가 보여요. (맥이 열 수 있는 건 이 칸 하나뿐이에요.)
3. bootfs 안에 예전에 넣은 `animal20q_final` 같은 폴더·zip이 있으면 **휴지통으로 옮기고 휴지통 비우기**를 해요. (bootfs는 512MB라 자리가 모자라요.)
4. `animal20q_sd.zip` **파일 하나만** bootfs에 끌어다 놓아요. (폴더 말고 zip — 파일이 900개라 zip이 빠르고 안전해요.)
5. Finder에서 bootfs 옆 **⏏ 꺼내기** → SD카드를 빼서 파이에 꽂고 켜요.

## 2. 파이에서 — 터미널 (모니터·키보드 연결)
```bash
sudo systemctl stop animal20q 2>/dev/null      # 예전 프로그램이 돌고 있으면 멈춤
mv ~/animal20q ~/animal20q_old 2>/dev/null     # 예전 폴더는 이름만 바꿔 둠
cp /boot/firmware/animal20q_sd.zip ~/
cd ~ && unzip -q animal20q_sd.zip               # → ~/animal20q
cd ~/animal20q && bash scripts/setup.sh         # 인터넷 필요 (핫스폿 OK), 10~20분
sudo reboot
```
- setup.sh 마지막에 `나이 모델 OK`, `녹음 목소리 …개` 가 나오면 성공이에요.
- 다 되면 SD카드 자리를 위해 `sudo rm /boot/firmware/animal20q_sd.zip` 로 지워도 돼요.
- 잘 돌아가는 걸 확인한 뒤 `rm -rf ~/animal20q_old` 로 예전 폴더를 지워요.

## 3. 처음 켠 뒤 꼭 할 것
1. 태블릿을 기준 사진 찍은 높이·각도에, 발자국을 태블릿에서 **170cm**에 둬요.
2. 줄자를 발자국 자리에 세우고 직원 보정 화면을 열어요.
3. 눈금선(50~170cm)이 줄자 눈금과 맞는지 봐요. 안 맞으면:
   - 초록: [전체 위/아래] ↔ [간격]
   - 노랑/파랑: 조정
   - 빨강: 저장
4. 아무도 없을 때 '모르겠어요' 버튼으로 빈 배경을 저장해요.

## 직접 시험
```bash
cd ~/animal20q && bash scripts/run.sh --debug
```
