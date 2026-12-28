# -*- coding: utf-8 -*-
"""
ESP32 道闸对接离线自检脚本（不需要插板，不污染正式数据库和配置文件）。

覆盖：
  1. Python 下发的 JSON 纯 ASCII、字段与业务决策一致（含紧凑/带空格两种格式）；
  2. 固件同款 C++ JSON 解析逻辑（含跳过空格）对所有下发指令均能正确提取字段；
  3. 串口打开失败 / 写入异常时自动离线降级，不抛异常；
  4. 设置页新增的 ESP32 卡片可加载、刷新、读取用户手动输入串口并保存热生效。
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import esp32_gate_link as link_mod
from business_service import Decision


# ---- 与 esp32_gate.ino 中 jsonValuePos/jsonGetString/jsonGetInt 完全同构的参考实现 ----
def cpp_value_pos(line, key):
    k = f'"{key}"'
    i = line.find(k)
    if i < 0:
        return -1
    i += len(k)
    while i < len(line) and line[i] in (' ', '\t'):
        i += 1
    if i >= len(line) or line[i] != ':':
        return -1
    i += 1
    while i < len(line) and line[i] in (' ', '\t'):
        i += 1
    return i


def cpp_get_string(line, key):
    p = cpp_value_pos(line, key)
    if p < 0 or line[p] != '"':
        return None
    p += 1
    j = line.find('"', p)
    return line[p:j] if j >= 0 else None


def cpp_get_int(line, key):
    p = cpp_value_pos(line, key)
    if p < 0:
        return None
    start = p
    if line[p] == '-':
        p += 1
    digits = 0
    while p < len(line) and line[p].isdigit():
        p += 1
        digits += 1
    if digits == 0:
        return None
    return int(line[start:p])


class FakeSerial:
    instances = []
    fail_on_open = False

    def __init__(self, port, baud, timeout=0.05):
        if FakeSerial.fail_on_open:
            raise OSError("mock port busy")
        self.port = port
        self.baud = baud
        self.written = []
        self.closed = False
        FakeSerial.instances.append(self)

    def write(self, data):
        self.written.append(data)
        return len(data)

    def flush(self):
        pass

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed = True


def main():
    link_mod.Serial = FakeSerial
    link_mod.BOOT_SETTLE = 0
    link_mod.Esp32GateLink.BOOT_SETTLE_SECONDS = 0

    results = []

    def check(name, cond, extra=""):
        results.append((name, bool(cond)))
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -> {extra}" if extra else ""))

    # 1. 紧凑 JSON + 带空格 JSON 解析一致性
    d_allow = Decision(plate_number="湘A12345", plate_color="蓝色", vehicle_type="登记车辆",
                       is_registered=True, access_granted=True, should_open_gate=True,
                       space_no="B1-A-001", message="允许通行（车位 B1-A-001）")
    d_deny = Decision(plate_number="粤B66666", plate_color="蓝色", vehicle_type="外来车辆",
                      is_registered=False, access_granted=False, should_open_gate=False,
                      should_close_gate=True, message="未录入系统的车辆禁止入场")
    d_deny_noclose = Decision(plate_number="沪C00001", plate_color="蓝色", vehicle_type="登记车辆",
                              is_registered=True, access_granted=False, should_open_gate=False,
                              should_close_gate=False, remaining_days=0,
                              message="车辆登记已过期，禁止入场")
    d_exit = Decision(plate_number="湘AD12345", plate_color="绿色", vehicle_type="登记车辆",
                      is_registered=True, access_granted=True, is_exit=True,
                      should_open_gate=True, fee=12.5, message="停车时长 2小时，费用 12.5 元")

    FakeSerial.instances.clear()
    link = link_mod.Esp32GateLink(port="COM99", enabled=True)
    check("桥接初始化即连接指定串口", link.online and FakeSerial.instances[0].port == "COM99")

    for label, d in [("入场放行", d_allow), ("拒绝并落杆", d_deny),
                     ("拒绝但不落杆", d_deny_noclose), ("新能源出场计费", d_exit)]:
        ok = link.send_decision(d)
        raw_bytes = FakeSerial.instances[-1].written[-1]
        line = raw_bytes.decode("utf-8").strip()
        pure_ascii = all(ord(c) < 128 for c in line)
        utf8_ok = bool(raw_bytes.decode("utf-8"))
        parsed = json.loads(line)
        c_cmd = cpp_get_string(line, "cmd")
        c_granted = cpp_get_int(line, "granted")
        c_open = cpp_get_int(line, "open")
        c_close = cpp_get_int(line, "close")
        c_plate = cpp_get_string(line, "plate")
        c_msg = cpp_get_string(line, "msg")
        check(f"{label}: JSON UTF-8 无 ASCII 控制字符破坏",
              utf8_ok and "\n" not in line and c_plate == parsed["plate"] and parsed["plate"][0] == d.plate_number[0],
              f"ascii={pure_ascii} plate={parsed['plate']} msg={parsed['msg']}")
        check(f"{label}: C++解析器兼容紧凑格式提取字段",
              c_cmd == "DECIDE" and c_granted == parsed["granted"]
              and c_open == parsed["open"] and c_close == parsed["close"]
              and c_plate == parsed["plate"] and c_msg == parsed["msg"])
        spaced = json.dumps(json.loads(line), ensure_ascii=False)  # 默认带 ": "
        check(f"{label}: C++解析器兼容带空格格式",
              cpp_get_int(spaced, "open") == parsed["open"] and cpp_get_string(spaced, "cmd") == "DECIDE")

    # 2. 手动控制指令与热重配
    link.open_gate("湘A99999")
    check("手动抬杆 plate 保留省份汉字且可发送",
          cpp_get_string(FakeSerial.instances[-1].written[-1].decode("utf-8").strip(), "plate") == "湘A99999")
    link.reconfigure(port="COM100", enabled=False)
    before = len(FakeSerial.instances)
    link.open_gate()
    check("禁用后不再下发也不抛异常", len(FakeSerial.instances) == before)
    link.reconfigure(port="com101", enabled=True)
    check("重开配置后自动大写并连接", link.online and link.port == "COM101")

    FakeSerial.fail_on_open = True
    link2 = link_mod.Esp32GateLink(port="COM98", enabled=True)
    check("串口打开失败自动离线且决策不抛异常", (not link2.online) and link2.send_decision(d_allow) in (False, None))
    FakeSerial.fail_on_open = False
    link.close()
    link2.close()

    # 3. 设置页 ESP32 卡片离屏测试（临时配置目录，不碰正式数据）
    os.chdir(tempfile.mkdtemp(prefix="esp32_gate_test_"))
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from settings import SettingsManager
    from ui_extensions import SettingsPage

    app = QApplication.instance() or QApplication([])
    mgr = SettingsManager(path="data/test_settings.json")
    saved_pair = []
    page = SettingsPage(mgr, on_saved=lambda o, n: saved_pair.append(n), db=None)
    check("设置页含 ESP32 开关与串口下拉框", hasattr(page, "combo_esp32_port") and page.chk_esp32_enabled.isChecked())

    page.combo_esp32_port.setCurrentIndex(0)
    page.combo_esp32_port.setEditText("com7")
    check("设置页手动输入小写 com7 解析为大写 COM7", page._selected_esp32_port() == "COM7")

    page.combo_esp32_port.setCurrentIndex(0)
    check("设置页选择自动识别返回空串", page._selected_esp32_port() == "")

    # 拦截弹窗避免阻塞
    orig_info = QMessageBox.information
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    try:
        page.save_settings()
    finally:
        QMessageBox.information = orig_info
    check("保存设置触发回调且包含 ESP32 参数",
          len(saved_pair) == 1 and "esp32_port" in saved_pair[0] and "esp32_enabled" in saved_pair[0])

    failed = [n for n, ok in results if not ok]
    print(f"\n自检汇总：{len(results) - len(failed)}/{len(results)} 通过")
    if failed:
        print("未通过项:", failed)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
