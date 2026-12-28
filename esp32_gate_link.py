# -*- coding: utf-8 -*-
"""
ESP32 道闸串口桥接模块。

把车牌识别系统的决策（放行 / 拒绝 / 出场计费）通过 USB 串口下发给 ESP32：
  - OLED 显示车牌、进出状态、车位 / 费用 / 简短原因
  - SG90 舵机模拟道闸抬杆 / 落杆

设计原则：
  - 未插板子、串口不存在或未开启时自动降级为离线模式，绝不影响主程序启动；
  - 所有串口异常都被捕获，不向 Qt 主线程抛出；
  - 串口开关与写操作统一加锁，避免多线程并发冲突；
  - OLED 字库仅支持 ASCII：车牌省份汉字替换为 '?'，提示信息映射为短英文代码。
"""
import json
import logging
import re
import threading
import time

logger = logging.getLogger(__name__)

try:
    import serial
    from serial import Serial, SerialException
    from serial.tools import list_ports
    _SERIAL_AVAILABLE = True
except Exception:  # pyserial 未安装时也能导入本模块
    serial = None
    Serial = None
    SerialException = Exception
    list_ports = None
    _SERIAL_AVAILABLE = False

# 常见 USB 转串口芯片描述关键字（用于自动识别 ESP32 板子）
_USB_SERIAL_HINTS = ("CH340", "CP210", "CP2102", "USB-SERIAL", "USB Serial",
                     "SLAB", "ESP32", "ESP32-S3", "USB JTAG", "JTAG")
# 需要排除的蓝牙串口等非板卡串口描述关键字
_EXCLUDE_HINTS = ("蓝牙", "Bluetooth", "BTHENUM", "SPP", "Serial Port Profile")


def list_usb_serial_ports():
    """返回 [(端口, 描述), ...]，按板卡关键字优先排序，排除蓝牙串口。"""
    if not _SERIAL_AVAILABLE:
        return []
    ports = []
    for p in list_ports.comports():
        desc = (p.description or "")
        if any(h in desc for h in _EXCLUDE_HINTS):
            continue
        ports.append((p.device, desc))
    ports.sort(key=lambda x: (not any(h in x[1] for h in _USB_SERIAL_HINTS), x[0]))
    return ports


def _detect_port():
    """自动挑选一个 USB 转串口；找不到返回空串。"""
    ports = list_usb_serial_ports()
    if not ports:
        return ""
    for device, desc in ports:
        if any(h in desc for h in _USB_SERIAL_HINTS):
            return device
    return ports[0][0]


def _plate_safe(text, max_chars=10):
    """车牌保留中文省份汉字与 ASCII，只剔除引号/反斜杠/控制字符，按字符数截断（UTF-8 传输）。"""
    out = []
    for ch in str(text or ""):
        if ch in ('"', '\\') or ord(ch) < 32:
            out.append("?")
        else:
            out.append(ch)
    return "".join(out)[:max_chars]


def _ascii_safe(text, max_len=16):
    """只保留可打印 ASCII（并去掉引号/反斜杠防 JSON 解析歧义），超长按长度截断。"""
    s = "".join(ch if 32 <= ord(ch) < 127 and ch not in ('"', '\\') else "?" for ch in str(text or ""))
    return s[:max_len]


def _reason_code(message):
    """把中文拒绝原因压缩成 4 字以内的中文短码（OLED 16x16 字库已内置这些汉字）。"""
    m = str(message or "")
    if "未录入" in m or "未登记" in m or "陌生" in m or "外来" in m:
        return "未登记"
    if "过期" in m or "到期" in m:
        return "已过期"
    if "已满" in m or "满位" in m:
        return "车位已满"
    if "未找到" in m or "进入记录" in m or "入场记录" in m:
        return "无记录"
    return "禁止通行"


class Esp32GateLink:
    """ESP32 道闸串口客户端（懒连接、可自动重连、可离线降级）。"""

    # 串口打开瞬间 CH340 自动复位电路会让 ESP32 重启，需等待其进入 setup() 完成
    BOOT_SETTLE_SECONDS = 1.0

    def __init__(self, port=None, baud=115200, enabled=True):
        self.baud = baud
        self._lock = threading.RLock()
        self._ser = None
        self.online = False
        self._closed = False
        self.port = (port or "").strip().upper()
        self.enabled = bool(enabled) and _SERIAL_AVAILABLE

        if self.enabled:
            self._connect()

    # ---------- 内部 ----------
    def _connect(self, retries=4):
        """调用方须持有 self._lock。CH340 关闭后驱动释放有延迟，失败需间隔重试。"""
        if not self.enabled or self._closed:
            return False
        last_err = None
        for attempt in range(max(1, retries)):
            target = self.port or _detect_port()
            if not target:
                self.online = False
                return False
            try:
                ser = Serial(target, self.baud, timeout=0.05)
                # 等待 ESP32 复位与 OLED/舵机初始化完成，避免首条指令在启动阶段丢失
                time.sleep(self.BOOT_SETTLE_SECONDS)
                try:
                    ser.reset_input_buffer()
                except Exception:
                    pass
                self.port = target
                self._ser = ser
                self.online = True
                logger.info("ESP32 道闸串口已连接: %s", self.port)
                return True
            except Exception as e:  # 串口被占用 / 驱动未释放完 / 设备未插
                last_err = e
                self._ser = None
                self.online = False
                logger.warning("ESP32 串口连接失败(%s, 第%d次): %s", target, attempt + 1, e)
                # PermissionError 常见原因：刚关闭驱动未释放（重试可恢复）或被其他软件占用（重试无效）
                err_no = getattr(e, "errno", None) or getattr(getattr(e, "args", [None])[0], "errno", None)
                is_busy = isinstance(e, PermissionError) or err_no == 13 or "拒绝访问" in str(e) or "Access is denied" in str(e)
                if is_busy and attempt < retries - 1:
                    # 驱动释放延迟通常 0.5~1.5s 内恢复；间隔 1.0s 重试，共覆盖约 3s
                    time.sleep(1.0)
                    continue
                break
        logger.warning("ESP32 串口最终连接失败(%s): %s", self.port, last_err)
        return False

    def _drop_serial(self):
        try:
            if self._ser is not None:
                self._ser.close()
        except Exception:
            pass
        self._ser = None
        self.online = False

    def _send_locked(self, obj):
        """调用方须持有 self._lock。"""
        if not self.enabled or self._closed:
            return False
        if self._ser is None and not self._connect():
            return False
        # 紧凑格式 + UTF-8；固件解析器同样兼容带空格 JSON
        line = (json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + "\n").encode("utf-8")
        try:
            self._ser.write(line)
            self._ser.flush()
            self.online = True
            return True
        except Exception as e:
            logger.warning("ESP32 串口写入失败，将下次重连: %s", e)
            self._drop_serial()
            return False

    # ---------- 对外接口 ----------
    def send_json(self, obj):
        """公开原始 JSON 下发接口，返回是否成功写入串口。"""
        with self._lock:
            return self._send_locked(obj)

    def reconfigure(self, port=None, enabled=True):
        """运行时修改开关或串口号（设置页保存时调用），立即生效。"""
        with self._lock:
            self._drop_serial()
            self._closed = False
            self.enabled = bool(enabled) and _SERIAL_AVAILABLE
            self.port = (port or "").strip().upper()
            if self.enabled:
                # 先等 CH340 驱动释放旧句柄再打开，避免刚关就报复活拒绝访问
                time.sleep(0.6)
                self._connect(retries=4)
            return self.online

    def send_decision(self, decision):
        """把业务决策下发给 ESP32。decision 为 business_service.Decision 实例。"""
        if not self.enabled:
            return False
        try:
            fee = getattr(decision, "fee", None)
            granted = bool(getattr(decision, "access_granted", False))
            should_open = bool(getattr(decision, "should_open_gate", granted))
            should_close = bool(getattr(decision, "should_close_gate", False))
            obj = {
                "cmd": "DECIDE",
                "plate": _plate_safe(getattr(decision, "plate_number", ""), 10),
                "granted": 1 if granted else 0,
                "open": 1 if should_open else 0,
                "close": 1 if should_close else 0,
                "exit": 1 if getattr(decision, "is_exit", False) else 0,
                "space": _ascii_safe(getattr(decision, "space_no", "") or "", 12),
                "fee": "" if fee is None else _ascii_safe(f"{fee:g}", 10),
                "msg": "允许通行" if granted else _reason_code(getattr(decision, "message", "")),
            }
            return self.send_json(obj)
        except Exception as e:
            logger.warning("下发 ESP32 决策失败: %s", e)
            return False

    def open_gate(self, plate=""):
        return self.send_json({"cmd": "OPEN", "plate": _plate_safe(plate, 10)})

    def close_gate(self, plate=""):
        return self.send_json({"cmd": "CLOSE", "plate": _plate_safe(plate, 10)})

    def stop_gate(self):
        return self.send_json({"cmd": "STOP"})

    def ping(self):
        return self.send_json({"cmd": "PING"})

    def read_lines(self, duration=0.4):
        """非阻塞收集一段时间内的 ESP32 上行文本（测试脚本用）。"""
        lines = []
        end = time.time() + duration
        with self._lock:
            if self._ser is None:
                return lines
            buf = b""
            while time.time() < end:
                try:
                    chunk = self._ser.read(256)
                except Exception:
                    break
                if chunk:
                    buf += chunk
                else:
                    time.sleep(0.03)
            for raw in buf.splitlines():
                txt = raw.decode("utf-8", errors="replace").strip()
                if txt:
                    lines.append(txt)
        return lines

    def close(self):
        """关闭串口，程序退出时调用。"""
        with self._lock:
            self._closed = True
            self._drop_serial()
