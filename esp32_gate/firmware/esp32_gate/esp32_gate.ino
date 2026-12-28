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
String  statusLine  = "READY";
String  detailLine  = "Waiting car...";
String  tagText     = "IDLE";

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

// 按像素宽度截断文本，保证 OLED 每行不串行、不超出边界
String fitWidth(const String &text, uint16_t maxWidth) {
  String s = text;
  while (s.length() > 0 && display.getStringWidth(s) > maxWidth) {
    s.remove(s.length() - 1);
  }
  return s;
}

// ====================== OLED 界面 ======================
void drawScreen() {
  display.clear();

  // 第1行：标题 + 道闸状态（右对齐）
  display.setFont(ArialMT_Plain_10);
  display.setTextAlignment(TEXT_ALIGN_LEFT);
  display.drawString(0, 0, "PARKING GATE");
  display.setTextAlignment(TEXT_ALIGN_RIGHT);
  display.drawString(127, 0, gateOpen ? "OPEN" : "LOCK");

  // 第2行：车牌（16px，最长保留10字符）
  display.setFont(ArialMT_Plain_16);
  display.setTextAlignment(TEXT_ALIGN_LEFT);
  String pShow = plate;
  if (pShow.length() > 10) pShow = pShow.substring(0, 10);
  display.drawString(0, 14, fitWidth(pShow, 126));

  // 第3行：标签（左）+ 状态（固定 x=48 起，避免拼接超长）
  display.setFont(ArialMT_Plain_10);
  display.setTextAlignment(TEXT_ALIGN_LEFT);
  display.drawString(0, 36, fitWidth(tagText, 44));
  display.drawString(48, 36, fitWidth(statusLine, 80));

  // 第4行：车位 / 费用 / 提示
  display.drawString(0, 52, fitWidth(detailLine, 128));

  display.display();
}

void renderIdle() {
  plate      = "------";
  tagText    = "IDLE";
  statusLine = "READY";
  detailLine = "Waiting car...";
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

  jsonGetString(line, "plate", p,     12);
  jsonGetString(line, "space", space, 16);
  jsonGetString(line, "fee",   fee,   12);
  jsonGetString(line, "msg",   msg,   20);
  jsonGetInt(line, "granted", granted);
  jsonGetInt(line, "exit",    isExit);
  bool hasOpen  = jsonGetInt(line, "open",  openFlag);
  bool hasClose = jsonGetInt(line, "close", closeFlag);

  // 未显式给 open/close 时按 granted 兼容推导
  if (!hasOpen)  openFlag  = granted ? 1 : 0;
  if (!hasClose) closeFlag = granted ? 0 : 1;

  plate   = p.length() ? p : "------";
  tagText = isExit ? "EXIT" : "ENTRY";

  if (granted) {
    statusLine = "ALLOWED";
    if (isExit) {
      detailLine = fee.length() ? ("FEE " + fee + " YUAN") : "EXIT PASS";
    } else {
      detailLine = space.length() ? ("SPACE " + space) : "WELCOME";
    }
  } else {
    statusLine = "DENIED";
    detailLine = msg.length() ? msg : "NO ACCESS";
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
  if (jsonGetString(line, "plate", p, 12) && p.length() > 0) {
    plate = p;
  }

  if (cmd == "OPEN") {
    tagText = "MAN";
    doOpenGate("MAN OPEN");
  } else if (cmd == "CLOSE") {
    tagText = "MAN";
    doCloseGate("MAN CLOSE");
  } else if (cmd == "STOP") {
    holdActive = false;
    tagText    = "MAN";
    statusLine = "HELD";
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
    doCloseGate("AUTO CLOSE");
    drawScreen();
    reportState();
  }

  servoSweepTick();
}
