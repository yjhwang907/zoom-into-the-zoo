/*
  동물 스무고개 AI · 아두이노 우노: 버튼 5개 + 기린 귀 LED 2개
  (라즈베리파이 = 게임·갤탭 조종, 아두이노 = 버튼·LED)

  배선
    버튼 (왼쪽 → 오른쪽)  1번 D2, 2번 D3, 3번 D4, 4번 D5, 5번(모르겠어요) D6
                          버튼 반대쪽 다리는 GND. 내부 풀업이라 저항 필요 없음.
    귀 LED               왼쪽 귀 D9, 오른쪽 귀 D10  (둘 다 PWM 핀 → 밝기 조절)
                          D핀 → 220Ω → LED 긴 다리(+), 짧은 다리(−) → GND
    D0·D1은 라즈베리파이와 USB로 이야기하는 핀이라 비워 둠.

  확신 표시: AI가 1등 동물을 믿는 정도만큼 두 귀가 밝아짐 (G0 = 꺼짐 … G5 = 가장 밝게)

  시리얼 115200bps (USB)
    아두이노 → 파이 : HELLO (켜질 때) / B0~B4 (버튼 누를 때) / H4 (5번 버튼 5초 = 직원 화면)
    파이 → 아두이노 : G0~G5 (확신 밝기)
                      E0 끔 · E1 짐(천천히 어두워짐) · E2 키 재는 중(숨 쉬듯 밝아졌다 어두워짐)
                      E3 재질문(두 번 빠르게 깜빡) · E4 추측 두근두근(왼쪽·오른쪽 번갈아)
                      E5 맞힘(둘 다 3번 깜빡) · E6 틀림(왼쪽만 3번 깜빡) · E7 번쩍(사진)
                      L10101 (예전 버튼 LED 명령, 무시)
*/

const uint8_t BTN[5] = {2, 3, 4, 5, 6};
const uint8_t EAR_L = 9, EAR_R = 10;
const uint8_t LEVEL[6] = {0, 12, 35, 80, 150, 255};   // G0~G5 밝기 (눈에 고르게 보이도록)
const unsigned long DEBOUNCE_MS = 30;
const unsigned long STAFF_HOLD_MS = 5000;

bool stable[5], lastRead[5];
unsigned long changedAt[5], pressedAt[5];
bool staffSent = false;
String line;

uint8_t gaugeN = 0;
uint8_t fx = 0;
unsigned long fxStart = 0;

void ears(uint8_t l, uint8_t r) { analogWrite(EAR_L, l); analogWrite(EAR_R, r); }

void updateLeds() {
  unsigned long t = millis() - fxStart;
  uint8_t g = LEVEL[gaugeN];
  switch (fx) {
    case 0: ears(g, g); return;
    case 1: {  // 짐: 1.5초 동안 천천히 어두워짐
      if (t > 1500) { fx = 0; return; }
      uint8_t v = 255 - (uint8_t)(255UL * t / 1500);
      ears(v, v); return;
    }
    case 2: {  // 키 재는 중: 숨 쉬듯 (다음 명령까지)
      unsigned long p = t % 1600;
      uint8_t v = p < 800 ? (uint8_t)(255UL * p / 800) : (uint8_t)(255UL * (1600 - p) / 800);
      ears(v, v); return;
    }
    case 3:  // 재질문: 두 번 빠르게 깜빡
      if (t > 800) { fx = 0; return; }
      ears((t / 200) % 2 ? 0 : 255, (t / 200) % 2 ? 0 : 255); return;
    case 4: {  // 추측 두근두근: 왼쪽·오른쪽 번갈아 (다음 명령까지)
      bool a = (t / 250) % 2;
      ears(a ? 255 : 0, a ? 0 : 255); return;
    }
    case 5:  // 맞힘: 둘 다 3번 깜빡
      if (t > 1500) { fx = 0; return; }
      ears((t / 250) % 2 ? 0 : 255, (t / 250) % 2 ? 0 : 255); return;
    case 6:  // 틀림: 왼쪽 귀만 3번 깜빡
      if (t > 1500) { fx = 0; return; }
      ears((t / 250) % 2 ? 0 : 255, 0); return;
    case 7:  // 번쩍
      if (t > 200) { fx = 0; return; }
      ears(255, 255); return;
    default: fx = 0;
  }
}

void handle(const String& cmd) {
  if (cmd.length() < 2) return;
  char c = cmd[0];
  int v = cmd.substring(1).toInt();
  if (c == 'G') gaugeN = constrain(v, 0, 5);
  else if (c == 'E') { fx = constrain(v, 0, 7); fxStart = millis(); }
  // 'L' (버튼 LED)은 이 보드에 없어서 무시
}

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 5; i++) {
    pinMode(BTN[i], INPUT_PULLUP);
    stable[i] = lastRead[i] = HIGH;
    changedAt[i] = 0;
  }
  pinMode(EAR_L, OUTPUT);
  pinMode(EAR_R, OUTPUT);
  ears(255, 0); delay(150); ears(0, 255); delay(150); ears(0, 0);   // 켜질 때 왼쪽·오른쪽 한 번씩
  Serial.println("HELLO");
}

void loop() {
  unsigned long now = millis();
  for (int i = 0; i < 5; i++) {
    bool r = digitalRead(BTN[i]);
    if (r != lastRead[i]) { lastRead[i] = r; changedAt[i] = now; }
    if (now - changedAt[i] > DEBOUNCE_MS && r != stable[i]) {
      stable[i] = r;
      if (r == LOW) {
        pressedAt[i] = now;
        Serial.print('B'); Serial.println(i);
        if (i == 4) staffSent = false;
      }
    }
  }
  if (stable[4] == LOW && !staffSent && now - pressedAt[4] > STAFF_HOLD_MS) {
    Serial.println("H4");
    staffSent = true;
  }
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { if (line.length()) handle(line); line = ""; }
    else if (line.length() < 16) line += ch;
  }
  updateLeds();
}
