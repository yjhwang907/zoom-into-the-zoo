/*
  동물 스무고개 AI · 2.4인치 TFT(ILI9341 병렬) 화면 + 터치 + RGB LED + 진동 (아두이노 우노)

  노트북 프로그램이 화면 그림을 USB로 보내면, 우노는 받은 대로 TFT에 찍기만 해요.
  (우노는 메모리가 2KB라 한글 글꼴을 담을 수 없어서 이렇게 나눴어요)
  아이는 TFT를 손가락으로 눌러서 답해요. 버튼은 쓰지 않아요.

  필요한 라이브러리 (Arduino IDE → 도구 → 라이브러리 관리)
    - MCUFRIEND_kbv  - Adafruit GFX Library  - Adafruit TouchScreen

  배선 (Animal Hearing 하드웨어 연결 명세서와 같음)
    TFT   LCD_D0→D8  LCD_D1→D9  LCD_D2~D7→D2~D7
          LCD_RD→A0  LCD_WR→A1  LCD_RS→A2  LCD_CS→A3  LCD_RST→A4  5V→5V  GND→GND
          (SD_SS·SD_DI·SD_DO·SD_SCK·F_CS·3.3V 는 연결하지 않음)
    RGB LED (공통 음극)  Red  → A5 → 330Ω → 빨간 다리
                         Blue → D10 → 330Ω → 파란 다리
                         공통 다리 → GND,  Green 연결 안 함
    진동 모듈(3핀)       SIG → D11,  VCC → 5V(브레드보드 레일),  GND → GND
    남는 핀: D12, D13(내장 LED)

  시리얼 1,000,000bps
    노트북 → 우노 : A5 | 종류 | 길이 | 내용 | XOR
        'P' 팔레트 16색   'F' 화면 채우기   'S' 팔레트 줄(RLE)   'W' 원본 색 줄
        'E' 효과 [LED모드, 진동모드]  (255 = 바꾸지 않음)
    우노 → 노트북 : 06(받음) 15(오류) / HELLO / Tx,y(터치) / H4(화면 5초 누르기 = 직원 화면)
*/
#include <MCUFRIEND_kbv.h>
#include <TouchScreen.h>

MCUFRIEND_kbv tft;

// ---------------- 터치 설정 (터치 위치가 어긋나면 여기만 고치기) ----------------
#define USE_TOUCH   1
#define TOUCH_DEBUG 0          // 1이면 누른 곳에 빨간 점을 찍고 원래 값을 시리얼로 보여 줘요
const int XP = 8, XM = A2, YP = A3, YM = 9;             // 2.4인치 쉴드에서 가장 흔한 핀 (D8·D9·A2·A3 공유)
const int TS_LEFT = 907, TS_RT = 136, TS_TOP = 942, TS_BOT = 139;
const bool SWAP_XY = true, FLIP_X = false, FLIP_Y = true;
const int MINPRESSURE = 150, MAXPRESSURE = 1000;
TouchScreen ts(XP, YP, XM, YM, 300);

// ---------------- LED · 진동 설정 ----------------
const uint8_t PIN_RED = A5, PIN_BLUE = 10, PIN_VIB = 11;
const uint8_t VIB_PWM = 255;           // 진동 세기 (모듈 정격에 맞게 낮춰도 됨)
const bool VIB_ON_TOUCH = true;        // 화면을 누를 때마다 짧게 진동
// -----------------------------------------------------------------------------

uint16_t pal[16];
uint8_t buf[248];
uint16_t px[16];
bool touching = false, staffSent = false;
unsigned long lastTouch = 0, lastTouchPoll = 0, lastRx = 0, touchStart = 0;

// ---- LED 모드: 0 끄기 1 빨강 2 파랑 3 보라(둘 다) 4 빨강·파랑 번갈아(500ms) 5 파랑 깜빡 3번 6 빨강 깜빡 3번 7 보라 깜빡 1번
uint8_t ledMode = 0;
unsigned long ledT0 = 0;
// ---- 진동 모드: 0 끄기 1 톡(60ms) 2 축하(400ms 켜고 100ms 끄기 ×3) 3 길게(600ms) 4 두 번 톡
uint8_t vibMode = 0;
unsigned long vibT0 = 0;

void setRGB(bool r, bool b) {
  digitalWrite(PIN_RED, r ? HIGH : LOW);
  digitalWrite(PIN_BLUE, b ? HIGH : LOW);
}

void updateLed() {
  unsigned long t = millis() - ledT0;
  switch (ledMode) {
    case 0: setRGB(false, false); break;
    case 1: setRGB(true, false); break;
    case 2: setRGB(false, true); break;
    case 3: setRGB(true, true); break;
    case 4: { bool red = (t / 500) % 2 == 0; setRGB(red, !red); } break;
    case 5: if (t < 1500) setRGB(false, (t / 250) % 2 == 0); else { ledMode = 0; setRGB(false, false); } break;
    case 6: if (t < 1500) setRGB((t / 250) % 2 == 0, false); else { ledMode = 0; setRGB(false, false); } break;
    case 7: if (t < 200) setRGB(true, true); else { ledMode = 0; setRGB(false, false); } break;
  }
}

void updateVib() {
  unsigned long t = millis() - vibT0;
  bool on = false;
  switch (vibMode) {
    case 1: on = t < 60; if (t >= 60) vibMode = 0; break;
    case 2: on = (t < 1500) && (t % 500 < 400); if (t >= 1500) vibMode = 0; break;
    case 3: on = t < 600; if (t >= 600) vibMode = 0; break;
    case 4: on = (t < 70) || (t >= 160 && t < 230); if (t >= 230) vibMode = 0; break;
  }
  analogWrite(PIN_VIB, on ? VIB_PWM : 0);
}

void pushRun(uint16_t color, uint8_t n, bool &first) {
  for (uint8_t i = 0; i < n; i++) px[i] = color;
  tft.pushColors(px, n, first);
  first = false;
}

void drawRows(uint8_t len) {               // 'S' : [y x0(2) n RLE…] 반복
  uint8_t i = 0;
  while (i + 4 <= len) {
    uint8_t y = buf[i];
    uint16_t x = buf[i + 1] | (buf[i + 2] << 8);
    uint8_t n = buf[i + 3];
    i += 4;
    if (i + n > len) return;
    uint16_t w = 0;
    for (uint8_t k = 0; k < n; k++) w += (buf[i + k] >> 4) + 1;
    if (w) {
      tft.setAddrWindow(x, y, x + w - 1, y);
      bool first = true;
      for (uint8_t k = 0; k < n; k++) {
        uint8_t b = buf[i + k];
        pushRun(pal[b & 15], (b >> 4) + 1, first);
      }
    }
    i += n;
  }
}

void drawRaw(uint8_t len) {                // 'W' : y x0(2) w + RGB565 w×2
  if (len < 4) return;
  uint8_t y = buf[0];
  uint16_t x = buf[1] | (buf[2] << 8);
  uint8_t w = buf[3];
  if (w == 0 || 4 + 2 * w > len) return;
  tft.setAddrWindow(x, y, x + w - 1, y);
  tft.pushColors((uint16_t *)(buf + 4), w, true);
}

void readPacket() {
  uint8_t hdr[2];
  if (Serial.readBytes(hdr, 2) != 2) return;
  uint8_t type = hdr[0], len = hdr[1];
  if (len > sizeof(buf) - 1) return;
  if (Serial.readBytes(buf, len + 1) != (size_t)len + 1) return;
  uint8_t x = type ^ len;
  for (uint8_t i = 0; i < len; i++) x ^= buf[i];
  if (x != buf[len]) { Serial.write(0x15); return; }
  if (type == 'P' && len == 32) {
    for (uint8_t i = 0; i < 16; i++) pal[i] = buf[2 * i] | (buf[2 * i + 1] << 8);
  } else if (type == 'F' && len == 1) {
    tft.fillScreen(pal[buf[0] & 15]);
  } else if (type == 'S') {
    drawRows(len);
  } else if (type == 'W') {
    drawRaw(len);
  } else if (type == 'E' && len == 2) {
    if (buf[0] != 255) { ledMode = buf[0]; ledT0 = millis(); }
    if (buf[1] != 255) { vibMode = buf[1]; vibT0 = millis(); }
  }
  Serial.write(0x06);
}

void pollTouch() {
#if USE_TOUCH
  unsigned long now = millis();
  if (now - lastTouchPoll < 25) return;
  if (now - lastRx < 40) return;           // 화면 데이터가 오는 중에는 터치를 읽지 않음 (수신 버퍼 넘침 방지)
  lastTouchPoll = now;
  TSPoint p = ts.getPoint();
  pinMode(XM, OUTPUT);                     // 터치를 읽고 나면 화면 핀을 되돌려야 해요
  pinMode(YP, OUTPUT);
  bool down = p.z > MINPRESSURE && p.z < MAXPRESSURE;
  if (down && !touching) {
    touchStart = now;
    staffSent = false;
    if (now - lastTouch > 250) {
      long a = map(p.x, TS_LEFT, TS_RT, 0, 240);     // 세로 방향 기준
      long b = map(p.y, TS_TOP, TS_BOT, 0, 320);
      long x = SWAP_XY ? b : a, y = SWAP_XY ? a : b;
      if (FLIP_X) x = 319 - x;
      if (FLIP_Y) y = 239 - y;
      x = constrain(x, 0, 319); y = constrain(y, 0, 239);
      Serial.print('T'); Serial.print(x); Serial.print(','); Serial.println(y);
      if (VIB_ON_TOUCH && vibMode == 0) { vibMode = 1; vibT0 = now; }
#if TOUCH_DEBUG
      tft.fillCircle(x, y, 3, 0xF800);
      Serial.print("raw "); Serial.print(p.x); Serial.print(','); Serial.print(p.y); Serial.print(','); Serial.println(p.z);
#endif
      lastTouch = now;
    }
  }
  if (down && touching && !staffSent && now - touchStart > 5000) {   // 5초 누르고 있으면 직원 화면
    Serial.println("H4");
    staffSent = true;
  }
  touching = down;
#endif
}

void setup() {
  Serial.begin(1000000);
  Serial.setTimeout(60);
  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_BLUE, OUTPUT);
  pinMode(PIN_VIB, OUTPUT);
  setRGB(false, false);
  analogWrite(PIN_VIB, 0);
  uint16_t id = tft.readID();
  if (id == 0xD3D3 || id == 0xFFFF || id == 0x0000) id = 0x9341;   // 읽기 안 되는 쉴드는 ILI9341로 가정
  tft.begin(id);
  tft.setRotation(1);                      // 가로 320×240
  tft.fillScreen(0x0000);
  tft.setTextColor(0xFFFF);
  tft.setTextSize(2);
  tft.setCursor(16, 100);
  tft.print("Waiting for laptop...");
  tft.setTextSize(1);
  tft.setCursor(16, 130);
  tft.print("LCD ID 0x"); tft.print(id, HEX);
  for (int i = 0; i < 16; i++) pal[i] = 0;
  // 켜졌다는 신호: 빨강 → 파랑 → 짧은 진동
  setRGB(true, false); delay(150); setRGB(false, true); delay(150); setRGB(false, false);
  vibMode = 1; vibT0 = millis();
  Serial.println("HELLO");
}

void loop() {
  if (Serial.available()) {
    int b = Serial.read();                 // 노트북은 화면을 보내기 전에 깨우는 바이트(00)를 먼저 보냄
    if (b == 0xA5) readPacket();
    lastRx = millis();
  } else {
    pollTouch();
  }
  updateLed();
  updateVib();
}
