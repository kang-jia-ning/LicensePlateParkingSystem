# -*- coding: utf-8 -*-
"""
ESP32 道闸串口独立测试脚本（不启动车牌识别 GUI，需串口双向通信验证）。

用法：
    python esp32_gate/test_bridge.py            # 自动识别 CH340 串口
    python esp32_gate/test_bridge.py COM5       # 指定串口

流程：连接并等待板子就绪 -> PING -> 入场放行 -> 拒绝入场 -> 出场计费 -> 手动抬杆/落杆，
每步读取并打印 ESP32 回传的 JSON 状态，验证固件、OLED、舵机与串口链路全部正常。
"""
import sys
import time

sys.path.insert(0, ".")
from esp32_gate_link import Esp32GateLink, list_usb_serial_ports, _SERIAL_AVAILABLE


def main():
    if not _SERIAL_AVAILABLE:
        print("[错误] 当前 Python 环境未安装 pyserial，请在 venv_qt6 中执行：pip install pyserial")
        return 1

    ports = list_usb_serial_ports()
    print("可用非蓝牙串口：")
    if not ports:
        print("  （未发现串口，请检查板子是否插入 USB、数据线是否支持传输）")
    for i, (dev, desc) in enumerate(ports):
        print(f"  [{i}] {dev}  {desc}")

    port = sys.argv[1] if len(sys.argv) > 1 else ""
    print("\n正在连接 ESP32 并等待板子复位启动（约 1 秒）...")
    link = Esp32GateLink(port=port, enabled=True)

    if not link.online:
        print(f"[失败] 打不开串口 {port or '(自动探测)'}，请确认：")
        print("       1) 板子已插 USB，设备管理器里能看到 CH340 的 COM 口；")
        print("       2) 串口未被 sscom / 串口监视器等其他软件占用；")
        print("       3) 端口号输入正确，例如：python esp32_gate\\test_bridge.py COM5")
        return 1

    print(f"[OK] 串口已打开：{link.port}")

    # 心跳测试
    link.ping()
    pong_lines = link.read_lines(duration=1.0)
    print("  心跳应答:", pong_lines or "（无）")
    if not any("PONG" in s for s in pong_lines):
        print("[提示] 未收到 PONG：若板子刚插上是旧固件，请先烧录 esp32_gate.ino；OLED 若仍刷新则可继续观察。")

    steps = [
        ("1. 入场放行（湘A12345 车位 B1-A-001，道闸抬起到 90°）", {
            "cmd": "DECIDE", "plate": "湘A12345", "granted": 1, "open": 1, "close": 0,
            "exit": 0, "space": "B1-A-001", "fee": "", "msg": "允许通行"
        }),
        ("2. 未登记拒绝（显示 未登记，门保持不落杆以防砸车）", {
            "cmd": "DECIDE", "plate": "粤B88888", "granted": 0, "open": 0, "close": 0,
            "exit": 0, "space": "", "fee": "", "msg": "未登记"
        }),
        ("3. 车位已满拒绝并落杆（道闸落下到 0°）", {
            "cmd": "DECIDE", "plate": "京C66666", "granted": 0, "open": 0, "close": 1,
            "exit": 0, "space": "", "fee": "", "msg": "车位已满"
        }),
        ("4. 出场计费（显示 费用 12.5元，道闸抬起）", {
            "cmd": "DECIDE", "plate": "沪AD12345", "granted": 1, "open": 1, "close": 0,
            "exit": 1, "space": "", "fee": "12.5", "msg": "允许通行"
        }),
        ("5. 已过期拒绝（显示 已过期，门保持当前状态）", {
            "cmd": "DECIDE", "plate": "川B00001", "granted": 0, "open": 0, "close": 0,
            "exit": 0, "space": "", "fee": "", "msg": "已过期"
        }),
        ("6. 手动抬杆（保持 15 秒内不落杆，否则下次指令覆盖）", {
            "cmd": "OPEN", "plate": "湘A99999"
        }),
        ("7. 手动落杆", {
            "cmd": "CLOSE", "plate": ""
        }),
    ]

    ok_count = 0
    for title, obj in steps:
        print(f"\n{title}")
        ok = link.send_json(obj)
        time.sleep(0.4)
        replies = link.read_lines(duration=0.8)
        print("   下发:", obj)
        print("   回传:", replies or "（未收到串口回传）")
        if ok and any('"gate"' in r for r in replies):
            ok_count += 1

    print(f"\n结果：{ok_count}/{len(steps)} 条指令获得 ESP32 回传确认。")
    print("请同时核对 OLED 画面与舵机实际角度是否和上面步骤一致。")
    link.close()
    return 0 if ok_count >= 1 else 1


if __name__ == "__main__":
    sys.exit(main())
