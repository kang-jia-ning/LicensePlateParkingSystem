/*
 * 普中 ESP32 开发板 —— 智能停车道闸（OLED + SG90 舵机）固件
 * 对接：license-plate-parking 车牌识别系统（PC 端 USB 串口下发决策）
 *
 * 接线（与官方实验例程一致）：
 *   SG90 舵机  橙色(信号) -> GPIO17
 *              红色(电源) -> 5V
 *              褐色(电源负) -> GND
 *   OLED(I2C)  GND -> GND
 *              VCC -> 5V
 *              SCL -> GPIO18
 *              SDA -> GPIO23
 *
 * 串口协议：115200，一行一条 JSON（\n 结尾，兼容冒号后有无空格），PC -> ESP32：
 *   {"cmd":"DECIDE","plate":"?A12345","granted":1,"open":1,"close":0,"exit":0,"space":"B1-A-001","fee":"","msg":"ALLOWED"}
 *   {"cmd":"OPEN","plate":"?A12345"}
 *   {"cmd":"CLOSE","plate":"?A12345"}
 *   {"cmd":"STOP"}
 *   {"cmd":"PING"}
 * ESP32 -> PC：
 *   {"boot":"esp32_gate_ready"}          （上电就绪）
 *   {"gate":1,"angle":90}                （执行后回报目标道闸状态与目标角度）
 *   PONG                                  （PING 应答）
 */

#include <Wire.h>
#include <SSD1306Wire.h>
#include "hz_font.h"

// ====================== 引脚与参数 ======================
#define SERVO_PIN      17     // 舵机信号线
#define OLED_SDA       23
#define OLED_SCL       18
#define OLED_ADDR      0x3c

#define SERVO_CH       0      // LEDC 通道
#define SERVO_FREQ     50     // 舵机控制频率 50Hz
#define SERVO_RES      16     // 16 位分辨率

#define ANGLE_CLOSED   0      // 落杆（拦车）
#define ANGLE_OPEN     90     // 抬杆（放行）
#define HOLD_MS        15000  // 抬杆后无新放行指令保持 15s（大于默认识别冷却 10s），超时自动落杆

#define SERIAL_BAUD    115200

// ====================== 对象 ======================
SSD1306Wire display(OLED_ADDR, OLED_SDA, OLED_SCL);

// ====================== 运行状态 ======================
String  plate       = "------";
String  statusLine  = "允许通行";
String  detailLine  = "";
String  tagText     = "空闲";

bool     gateOpen     = false;
int      targetAngle  = ANGLE_CLOSED;
float    currentAngle = ANGLE_CLOSED;
bool     holdActive   = false;
unsigned long openStartTime = 0;

// ====================== 舵机 ======================
// 角度 -> 脉冲宽度(us)：0°->500us，180°->2400us（避免超调堵转）
uint32_t angleToDuty(float angle) {
  float us = 500.0f + (2400.0f - 500.0f) * angle / 180.0f;
  return (uint32_t)(us * 65535.0f / 20000.0f);
}

void servoSetAngle(int angle) {
  targetAngle = constrain(angle, 0, 180);
}

void servoSweepTick() {
  // 每 15ms 逼近目标角度 1°，90° 约 1.35s 平滑完成
  static unsigned long last = 0;
  if (millis() - last < 15) return;
  last = millis();
  if (currentAngle < targetAngle) {
    currentAngle = min((float)targetAngle, currentAngle + 1.0f);
  } else if (currentAngle > targetAngle) {
    currentAngle = max((float)targetAngle, currentAngle - 1.0f);
  } else {
    return;
  }
  ledcWriteChannel(SERVO_CH, angleToDuty(currentAngle));
}

// ====================== 串口 JSON 解析（兼容 ": " 空格，不依赖第三方 JSON 库） ======================
int jsonValuePos(const String &line, const char *key) {
  String k = "\"" + String(key) + "\"";
  int i = line.indexOf(k);
  if (i < 0) return -1;
  i += k.length();
  while (i < (int)line.length() && (line[i] == ' ' || line[i] == '\t')) i++;
  if (i >= (int)line.length() || line[i] != ':') return -1;
  i++;
  while (i < (int)line.length() && (line[i] == ' ' || line[i] == '\t')) i++;
  return i;
}

bool jsonGetString(const String &line, const char *key, String &out, size_t maxLen) {
  int p = jsonValuePos(line, key);
  if (p < 0 || line[p] != '"') return false;
  p++;
  int j = line.indexOf('"', p);
  if (j < 0) return false;
  out = line.substring(p, j);
  if (out.length() > (int)maxLen) out = out.substring(0, maxLen);
  return true;
}

bool jsonGetInt(const String &line, const char *key, int &out) {
  int p = jsonValuePos(line, key);
  if (p < 0) return false;
  int start = p;
  if (line[p] == '-') p++;
  int digits = 0;
  while (p < (int)line.length() && line[p] >= '0' && line[p] <= '9') { p++; digits++; }
  if (digits == 0) return false;
  out = line.substring(start, p).toInt();
  return true;
}

// ====================== 中英混排绘制（16x16 汉字 + ArialMT_Plain_16 ASCII） ======================
// 按 UTF-8 字符边界安全截断，避免切断一个汉字的前半字节造成乱码
String utf8Prefix(const String &s, int maxBytes) {
  if ((int)s.length() <= maxBytes) return s;
  int n = 0;
  int lastGood = 0;
  while (n < (int)s.length()) {
    uint8_t b = (uint8_t)s[n];
    int len = 1;
    if (b < 0x80) len = 1;
    else if ((b & 0xE0) == 0xC0) len = 2;
    else if ((b & 0xF0) == 0xE0) len = 3;
    else if ((b & 0xF8) == 0xF0) len = 4;
    if (n + len > maxBytes) break;
    n += len;
    lastGood = n;
  }
  return s.substring(0, lastGood);
}

// 解码字符串中第 pos 个字节起的 UTF-8 码点，返回字节数（非法序列返回 1）
int utf8Decode(const String &s, int pos, uint32_t &cp) {
  uint8_t b = (uint8_t)s[pos];
  if (b < 0x80) { cp = b; return 1; }
  if ((b & 0xE0) == 0xC0 && pos + 1 < (int)s.length()) {
    cp = ((b & 0x1F) << 6) | ((uint8_t)s[pos + 1] & 0x3F);
    return 2;
  }
  if ((b & 0xF0) == 0xE0 && pos + 2 < (int)s.length()) {
    cp = ((b & 0x0F) << 12) | (((uint8_t)s[pos + 1] & 0x3F) << 6) | ((uint8_t)s[pos + 2] & 0x3F);
    return 3;
  }
  if ((b & 0xF8) == 0xF0 && pos + 3 < (int)s.length()) {
    cp = ((b & 0x07) << 18) | (((uint8_t)s[pos + 1] & 0x3F) << 12) |
         (((uint8_t)s[pos + 2] & 0x3F) << 6) | ((uint8_t)s[pos + 3] & 0x3F);
    return 4;
  }
  cp = '?';
  return 1;
}

// 用 Unicode 码点匹配 UTF-8 字符串查找汉字点阵（找到返回点阵指针，未找到返回 nullptr）
const uint8_t* findHzGlyph(uint32_t cp) {
  for (int i = 0; i < HZ_GLYPH_COUNT; i++) {
    String g(HZ_GLYPHS[i].utf8);
    uint32_t gcp = 0;
    utf8Decode(g, 0, gcp);
    if (gcp == cp) return HZ_GLYPHS[i].data;
  }
  return nullptr;
}

void drawHz16(int x, int y, const uint8_t *data) {
  for (int col = 0; col < 16; col++) {
    uint8_t u = data[col];
    uint8_t l = data[16 + col];
    for (int r = 0; r < 8; r++) {
      if ((u >> r) & 1) display.setPixel(x + col, y + r);
      if ((l >> r) & 1) display.setPixel(x + col, y + 8 + r);
    }
  }
}

void drawMixed(int x, int y, const String &text, uint16_t maxW) {
  display.setFont(ArialMT_Plain_16);
  display.setTextAlignment(TEXT_ALIGN_LEFT);
  int cx = x;
  int pos = 0;
  while (pos < (int)text.length()) {
    uint32_t cp = 0;
    int len = utf8Decode(text, pos, cp);
    int cw = 0;
    bool isAscii = (cp < 128);
    if (isAscii) {
      String ch((char)cp);
      cw = display.getStringWidth(ch);
    } else {
      cw = 16;
    }
    if (cx - x + cw > (int)maxW) break;  // 超出本行宽度直接截断，防串行
    if (isAscii) {
      display.drawString(cx, y, String((char)cp));
    } else {
      const uint8_t *g = findHzGlyph(cp);
      if (g) drawHz16(cx, y, g);
      else {
        display.drawString(cx + 4, y, "?");
      }
    }
    cx += cw;
    pos += len;
  }
}

// 把 PC 可能发来的英文原因码映射成中文，未知英文原样混排显示
String localizeMsg(const String &msg) {
  if (msg == "UNREGISTERED") return "未登记";
  if (msg == "EXPIRED") return "已过期";
  if (msg == "PARKING FULL") return "车位已满";
  if (msg == "NO ENTRY REC") return "无记录";
  if (msg == "NO ACCESS") return "禁止通行";
  if (msg == "ALLOWED") return "允许通行";
  return msg;
}

// ====================== OLED 界面（4行 x 16px = 64px，全中文统一行高） ======================
void drawScreen() {
  display.clear();

  // 第1行：标题（左）+ 道闸状态（右对齐）
  drawMixed(0, 0, "智能道闸", 80);
  drawMixed(127 - 32, 0, gateOpen ? "抬杆" : "落杆", 32);

  // 第2行：完整车牌（省份汉字 + 字母数字，如 湘A12345）
  drawMixed(0, 16, plate, 128);

  // 第3行：场景标签（左，32px）+ 结果/原因（x=40 起，宽 88px）
  drawMixed(0, 32, tagText, 34);
  drawMixed(40, 32, statusLine, 88);

  // 第4行：车位 / 费用 / 提示
  if (detailLine.length()) drawMixed(0, 48, detailLine, 128);

  display.display();
}

void renderIdle() {
  plate      = "------";
  tagText    = "空闲";
  statusLine = "等待车辆";
  detailLine = "";
  drawScreen();
}

// ====================== 业务动作 ======================
void doOpenGate(const String &stText) {
  gateOpen      = true;
  holdActive    = true;
  openStartTime = millis();
  servoSetAngle(ANGLE_OPEN);
  statusLine    = stText;
}

void doCloseGate(const String &stText) {
  gateOpen   = false;
  holdActive = false;
  servoSetAngle(ANGLE_CLOSED);
  statusLine = stText;
}

void handleDecision(const String &line) {
  String p, space, fee, msg;
  int granted = 0, isExit = 0, openFlag = -1, closeFlag = -1;

  jsonGetString(line, "plate", p,     40);
  jsonGetString(line, "space", space, 16);
  jsonGetString(line, "fee",   fee,   12);
  jsonGetString(line, "msg",   msg,   48);
  p   = utf8Prefix(p, 32);
  msg = utf8Prefix(msg, 30);
  jsonGetInt(line, "granted", granted);
  jsonGetInt(line, "exit",    isExit);
  bool hasOpen  = jsonGetInt(line, "open",  openFlag);
  bool hasClose = jsonGetInt(line, "close", closeFlag);

  // 未显式给 open/close 时按 granted 兼容推导
  if (!hasOpen)  openFlag  = granted ? 1 : 0;
  if (!hasClose) closeFlag = granted ? 0 : 1;

  plate   = p.length() ? p : "------";
  tagText = isExit ? "出场" : "入场";

  if (granted) {
    statusLine = "允许通行";
    if (isExit) {
      detailLine = fee.length() ? ("费用 " + fee + "元") : "请驶离";
    } else {
      detailLine = space.length() ? ("车位 " + space) : "欢迎";
    }
  } else {
    statusLine = msg.length() ? localizeMsg(msg) : "禁止通行";
    detailLine = "";
  }

  if (openFlag) {
    doOpenGate(statusLine);
  } else if (closeFlag) {
    // 只有明确需要落杆（或门本来就关着）才落杆，避免砸到正在通行的车
    doCloseGate(statusLine);
  } else {
    // 权限拒绝但未要求落杆：保持门当前状态，仅刷新屏幕信息
    drawScreen();
  }
}

void handleManual(const String &line, const String &cmd) {
  String p;
  if (jsonGetString(line, "plate", p, 40) && p.length() > 0) {
    plate = utf8Prefix(p, 32);
  }
  detailLine = "";

  if (cmd == "OPEN") {
    tagText = "手动";
    doOpenGate("抬杆");
  } else if (cmd == "CLOSE") {
    tagText = "手动";
    doCloseGate("落杆");
  } else if (cmd == "STOP") {
    holdActive = false;
    tagText    = "手动";
    statusLine = "保持";
    detailLine = "";
  }
  drawScreen();
}

void reportState() {
  Serial.print("{\"gate\":");
  Serial.print(gateOpen ? 1 : 0);
  Serial.print(",\"angle\":");
  Serial.print(targetAngle);
  Serial.println("}");
}

void processLine(const String &line) {
  if (line.length() == 0) return;

  String cmd;
  jsonGetString(line, "cmd", cmd, 12);

  if (cmd == "DECIDE") {
    handleDecision(line);
  } else if (cmd == "OPEN" || cmd == "CLOSE" || cmd == "STOP") {
    handleManual(line, cmd);
  } else if (cmd == "PING") {
    Serial.println("PONG");
    reportState();
    return;
  } else {
    return;
  }
  reportState();
}

// ====================== 初始化 ======================
void setup() {
  Serial.begin(SERIAL_BAUD);

  // 舵机 PWM（ESP32 core 3.x LEDC API）
  ledcAttachChannel(SERVO_PIN, SERVO_FREQ, SERVO_RES, SERVO_CH);
  ledcWriteChannel(SERVO_CH, angleToDuty(ANGLE_CLOSED));

  // OLED
  display.init();
  display.flipScreenVertically();
  renderIdle();

  Serial.println("{\"boot\":\"esp32_gate_ready\"}");
}

// ====================== 主循环 ======================
void loop() {
  // 串口接收（按行解析）
  static String rxLine;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (rxLine.length()) {
        processLine(rxLine);
        rxLine = "";
      }
    } else {
      rxLine += c;
      if (rxLine.length() > 256) rxLine = "";  // 防止超长脏数据
    }
  }

  // 抬杆保持超时 -> 自动落杆
  if (holdActive && gateOpen && (millis() - openStartTime > HOLD_MS)) {
    tagText = "超时";
    doCloseGate("自动落杆");
    drawScreen();
    reportState();
  }

  servoSweepTick();
}
