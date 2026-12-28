# ESP32 道闸 + OLED 联动说明

把普中 ESP32 开发板接入 `license-plate-parking` 车牌识别停车系统：
- **SG90 舵机（GPIO 17）**：模拟停车场道闸抬杆 / 落杆（0° 落杆，90° 抬杆，平滑扫动防猛冲，默认 15 秒无新放行自动落杆）。
- **0.96 寸 I2C OLED（SSD1306 128×64，SDA=23 / SCL=18）**：显示固定标题与门状态、车牌、入场/出场结果、车位号 / 费用 / 拒绝原因。
- **通信方式**：USB 串口直连（115200），**不依赖路由器、热点或 UDP 网络配置**。原 UDP 网络道闸代码完全保留互不影响。

## 目录结构

```
esp32_gate/
├── firmware/esp32_gate/esp32_gate.ino   # ESP32 固件（适配 Arduino-ESP32 Core 3.x 新 LEDC API）
├── docs/接线与烧录说明.md               # 超详细接线表、烧录步骤、OLED 界面说明、排错
├── test_offline.py                     # 离线自检（不插板子也能跑：JSON协议/C++解析一致性/离线降级/设置页）
├── test_bridge.py                      # 实板串口测试（自动找COM口，PING心跳+6组动作测试并读回传）
├── 一键编译烧录.bat                     # 调 arduino-cli 编译并自动识别 CH340 串口烧录
└── README.md
```

项目根目录新增/修改：
- `esp32_gate_link.py`：Python 串口桥接模块（自动探测 CH340、排除蓝牙串口、打开串口后等待 1s 板子复位再发指令、断线自动重连、纯 ASCII 编码防 OLED 中文乱码）。
- `main.py`：初始化 `self.esp32`；在 `_apply_decision` 统一分发识别结果到 ESP32；手动抬/落/停杆按钮同步下发；设置保存后热重连；退出时关闭串口。
- `settings.py` / `ui_extensions.py`：新增 `esp32_enabled`（默认 True）和 `esp32_port`（默认 `''` 自动识别）两项配置；系统设置页第 5 张卡片可勾选启用、下拉选择或手动输入 COM 口。
- `esp32_gate_link.py` 依赖 `pyserial`（已安装进 `venv_qt6` 和 `venv`）。

## 快速使用

1. **断电接线**（详细见 `docs/接线与烧录说明.md`）：
   - 舵机：橙→GPIO17，红→5V，棕→GND。
   - OLED：GND→GND，VCC→5V，SCL→GPIO18，SDA→GPIO23（以屏背面丝印为准）。
2. **烧录固件**：插 USB，双击 `esp32_gate\一键编译烧录.bat`（若连不上按住板子 BOOT 键再上传）。
3. **实板自测**：
   ```powershell
   cd C:\Project_Code\license-plate-parking
   .\venv_qt6\Scripts\python.exe esp32_gate\test_bridge.py
   ```
4. **正式联动**：用 `启动系统.bat` 打开软件 → 系统设置 → 第 5 张卡片“ESP32 道闸联动（USB 串口）”→ 保存设置。
5. **离线自检**（不插板验证逻辑）：
   ```powershell
   $env:QT_QPA_PLATFORM="offscreen"
   .\venv_qt6\Scripts\python.exe esp32_gate\test_offline.py
   ```

## 重要提醒

- 你当前 `data/settings.json` 中 `allow_unregistered_entry: true`（允许未登记车辆入场），所以直接拿陌生车牌测试默认会显示 `ALLOWED` 抬杆。要测 `DENIED / UNREGISTERED`，请在系统设置关闭“允许未录入车辆入场”、测试已过期车辆，或运行 `test_bridge.py`。
- OLED 默认字库不含中文，所以省份汉字在屏上显示为 `?`（如 `湘A12345` → `?A12345`），原因显示英文短码（`UNREGISTERED` / `EXPIRED` / `PARKING FULL` / `NO ENTRY REC`），避免乱码。
- 权限拒绝但未要求落杆（如部分过期车辆 `should_close_gate=False`）时，固件只刷新屏幕文字、保持门当前角度，防止门开着时落杆砸车。
