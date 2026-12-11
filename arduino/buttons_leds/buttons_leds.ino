/*
  동물 스무고개 AI · 버튼 5개 + LED 5개 + DFPlayer (아두이노 우노)

  배선 (README 배선표와 같음)
    버튼  왼쪽부터 1번 D2, 2번 D3, 3번 D4, 4번 D5, 5번 D6  → 버튼 다른 쪽 다리는 GND (내부 풀업, 저항 필요 없음)
          (화면 카드 색: 1번 초록, 2번 빨강, 3번 노랑, 4번 파랑, 5번 회색=모르겠어요)
          ※ D0·D1은 맥북·라즈베리파이와 USB로 이야기하는 핀(RX·TX)이라 버튼을 꽂으면 안 돼요.
          ※ 키트의 네 다리 버튼은 '대각선' 두 다리를 쓰면 확실해요 (같은 쪽 두 다리는 원래 붙어 있을 수 있음).
    LED는 없어도 돼요 (꽂지 않으면 그냥 안 켜질 뿐).
    LED   초록 D7, 빨강 D8, 노랑 D9, 파랑 D12, 회색 D13            → 220Ω 저항 거쳐 GND
    DFPlayer Mini: 아두이노 D10(RX) ← DFPlayer TX,  아두이노 D11(TX) → 1kΩ → DFPlayer RX,  VCC 5V, GND
                   스피커는 DFPlayer SPK1·SPK2, SD 카드 /mp3/0001.mp3 ~ 0009.mp3

  시리얼 115200bps
    아두이노 → 파이 : HELLO / B0~B4 (누를 때 한 번) / H4 (회색 버튼 5초 = 직원 화면)
    파이 → 아두이노 : L10101 (LED 5개) / P007 (7번 트랙) / V20 (음량 0~30)
*/
#include <SoftwareSerial.h>

const uint8_t BTN[5] = {2, 3, 4, 5, 6};
const uint8_t LED[5] = {7, 8, 9, 12, 13};
const unsigned long DEBOUNCE_MS = 30;
const unsigned long STAFF_HOLD_MS = 5000;

SoftwareSerial df(10, 11);   // RX, TX

bool stable[5];
bool lastRead[5];
unsigned long changedAt[5];
unsigned long pressedAt[5];
bool staffSent = false;
String line;

void dfSend(uint8_t cmd, uint16_t param) {
  uint8_t b[10] = {0x7E, 0xFF, 0x06, cmd, 0x00, (uint8_t)(param >> 8), (uint8_t)(param & 0xFF), 0, 0, 0xEF};
  int16_t sum = 0;
  for (int i = 1; i < 7; i++) sum += b[i];
  sum = -sum;
  b[7] = (uint8_t)(sum >> 8);
  b[8] = (uint8_t)(sum & 0xFF);
  for (int i = 0; i < 10; i++) df.write(b[i]);
}

void setLeds(const String& s) {
  for (int i = 0; i < 5 && i < (int)s.length(); i++) digitalWrite(LED[i], s[i] == '1' ? HIGH : LOW);
}

void handle(const String& cmd) {
  if (cmd.length() < 2) return;
  char c = cmd[0];
  String arg = cmd.substring(1);
  if (c == 'L') setLeds(arg);
  else if (c == 'P') dfSend(0x12, (uint16_t)arg.toInt());      // /mp3/000N.mp3 재생
  else if (c == 'V') dfSend(0x06, (uint16_t)constrain(arg.toInt(), 0, 30));
}

void setup() {
  Serial.begin(115200);
  df.begin(9600);
  for (int i = 0; i < 5; i++) {
    pinMode(BTN[i], INPUT_PULLUP);
    pinMode(LED[i], OUTPUT);
    stable[i] = lastRead[i] = HIGH;
    changedAt[i] = 0;
  }
  // 켜질 때 LED 한 바퀴
  for (int i = 0; i < 5; i++) { digitalWrite(LED[i], HIGH); delay(80); digitalWrite(LED[i], LOW); }
  delay(300);
  dfSend(0x06, 20);
  Serial.println("HELLO");
}

void loop() {
  unsigned long now = millis();
  for (int i = 0; i < 5; i++) {
    bool r = digitalRead(BTN[i]);
    if (r != lastRead[i]) { lastRead[i] = r; changedAt[i] = now; }
    if (now - changedAt[i] > DEBOUNCE_MS && r != stable[i]) {
      stable[i] = r;
      if (r == LOW) {                       // 눌림
        pressedAt[i] = now;
        Serial.print('B'); Serial.println(i);
        if (i == 4) staffSent = false;
      }
    }
  }
  // 회색 버튼 5초 누르기 → 직원 화면
  if (stable[4] == LOW && !staffSent && now - pressedAt[4] > STAFF_HOLD_MS) {
    Serial.println("H4");
    staffSent = true;
  }
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') { if (line.length()) handle(line); line = ""; }
    else if (line.length() < 16) line += ch;
  }
}
