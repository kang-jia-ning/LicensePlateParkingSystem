# -*- coding: utf-8 -*-
from PyQt6.QtWidgets import QApplication , QMainWindow, QFileDialog, \
    QMessageBox,QWidget,QHeaderView,QTableWidgetItem, QAbstractItemView, QStackedLayout, QLayout, QDateEdit, \
    QDialog, QFormLayout, QDialogButtonBox, QLineEdit, QComboBox, QLabel, QVBoxLayout, QHBoxLayout, QScrollArea, QFrame
from PyQt6.QtCore import QCoreApplication, QTimer, Qt, QThread, pyqtSignal,QSize, QDate
from PyQt6.QtGui import QIcon, QGuiApplication, QPixmap
import sys
import os
import csv
import socket
import threading
import json
from PyQt6.QtCore import QObject, pyqtSignal
# 添加高DPI支持，确保在不同显示设备上正常显示
if hasattr(Qt, 'AA_EnableHighDpiScaling'):
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
if hasattr(Qt, 'AA_UseHighDpiPixmaps'):
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)

# 设置环境变量，在Windows系统上可以改善DPI缩放
if os.name == 'nt':
    # 告诉Qt为每个显示器设置不同的DPI
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
    # 使用Windows系统的缩放策略
    os.environ["QT_SCALE_FACTOR_ROUNDING_POLICY"] = "PassThrough"
    # 禁用整数比例缩放，允许更精细的缩放
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"

sys.path.append('UIProgram')
from UIProgram.MainPro import Ui_MainWindow
from UIProgram.RecWidget import Ui_RecForm
from UIProgram.InfoEntry import Ui_InfoEntryForm
from UIProgram.recRecordWidget import Ui_recRecordFrom
from UIProgram.DataManageWidget import Ui_DataManageForm
from UIProgram.AboutWidget import Ui_aboutForm
import detect_tools as tools
import cv2
import Config
import datetime
import os
import time
import logging
from logging.handlers import RotatingFileHandler
import pandas as pd
from PyQt6.QtWidgets import QPushButton
from PyQt6.QtGui import QFont
from UIProgram.QssLoader import QSSLoader
import threading

from settings import SettingsManager
from db_manager import DatabaseManager, RECORD_COLUMNS, normalize_datetime_text, normalize_date_text
from business_service import ParkingService
from plate_validate import validate_plate, plate_reason
import ui_dialogs
ui_dialogs.install()
from inference_worker import RecognitionThreadManager
from esp32_gate_link import Esp32GateLink
from voice import VoiceAnnouncer
from ui_extensions import (
    StatsPage, SettingsPage, attach_whitelist_buttons, NAV_BTN_STYLE
)
from space_visual_page import SpaceVisualPage
from PyQt6.QtGui import QColor, QKeySequence
from PyQt6.QtGui import QShortcut
import ui_modern
from ui_modern import show_toast, CommandPalette, FileDropHandler, animate_label_value, px_font

PLATE_COLOR_OPTIONS = ('蓝色', '绿色', '黄色', '白色', '黑色', '未知')
PLATE_BADGE_COLORS = {
    '蓝色': ('#dbeafe', '#1e40af'),
    '绿色': ('#dcfce7', '#15803d'),
    '黄色': ('#fef9c3', '#a16207'),
    '白色': ('#f1f5f9', '#475569'),
    '黑色': ('#1e293b', '#ffffff'),
    '未知': ('#f1f5f9', '#64748b'),
}
REGISTERED_TABLE_HEADERS = [
    '序号', '车辆牌照', '车牌颜色', '车辆照片', '登记日期', '截止日期',
    '固定车位', '业主姓名', '业主电话', '业主住址', '修改时间'
]
DM_SEQ, DM_PLATE, DM_COLOR, DM_PHOTO, DM_START, DM_END, DM_FIXED, DM_OWNER, DM_PHONE, DM_ADDR, DM_UPDATED = range(11)
RC_SEQ, RC_PLATE, RC_COLOR, RC_ENTRY, RC_EXIT, RC_TYPE, RC_SPACE, RC_DUR, RC_FEE = range(9)
EDITABLE_FLAGS = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable
READONLY_FLAGS = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled

os.makedirs('logs', exist_ok=True)
logger = logging.getLogger('parking')
if not logger.handlers:
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s')
    file_handler = RotatingFileHandler('logs/app.log', maxBytes=5 * 1024 * 1024, backupCount=3, encoding='utf-8')
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
logger.propagate = False

class RecognitionPage(QWidget, Ui_RecForm):
    def __init__(self):
        super().__init__()
        self.setupUi(self)


class InfoEntryPage(QWidget, Ui_InfoEntryForm):
    def __init__(self):
        super().__init__()
        self.setupUi(self)

class DataManagePage(QWidget, Ui_DataManageForm):
    def __init__(self):
        super().__init__()
        self.setupUi(self)

class RecRecordPage(QWidget, Ui_recRecordFrom):
    def __init__(self):
        super().__init__()
        self.setupUi(self)
        
        # 绑定按钮事件
        self.searchBtn.clicked.connect(self.search_btn_clicked)
        self.showAllBtn.clicked.connect(self.show_all_btn_clicked)
        self.delBtn.clicked.connect(self.del_btn_clicked)
        self.saveBtn.clicked.connect(self.save_btn_clicked)
    
    def search_btn_clicked(self):
        # 这里会在MainWindow中通过连接到record_search函数处理
        pass
    
    def show_all_btn_clicked(self):
        # 这里会在MainWindow中通过连接到show_all_rec_dada函数处理
        pass
    
    def del_btn_clicked(self):
        # 这里会在MainWindow中通过连接到del_row_rec_data函数处理
        pass
    
    def save_btn_clicked(self):
        # 这里会在MainWindow中通过连接到save_rec_data_change函数处理
        pass

class AboutPage(QWidget, Ui_aboutForm):
    def __init__(self):
        super().__init__()
        self.setupUi(self)

class UDPServer(QObject):
    """UDP服务端，用于与舵机控制器通信"""

    # 定义信号，用于在GUI线程中更新界面
    gate_status_changed = pyqtSignal(str, bool)  # 闸门状态变化信号 (车牌号, 是否开启)
    command_sent = pyqtSignal(str, str)  # 指令发送信号 (指令, 目标地址)

    def __init__(self, server_ip=None, server_port=None, client_ip=None, client_port=None):
        super().__init__()
        self.server_ip = server_ip if server_ip is not None else Config.UDP_SERVER_IP
        self.server_port = server_port if server_port is not None else Config.UDP_SERVER_PORT
        self.client_ip = client_ip if client_ip is not None else Config.UDP_CLIENT_IP
        self.client_port = client_port if client_port is not None else Config.UDP_CLIENT_PORT
        self.socket = None
        self.is_running = False
        self.server_thread = None

    def start_server(self):
        """启动UDP服务端"""
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.bind((self.server_ip, self.server_port))
            self.socket.settimeout(1.0)  # 设置超时以便可以检查停止标志

            self.is_running = True
            self.server_thread = threading.Thread(target=self._listen_loop, daemon=True)
            self.server_thread.start()
            print(f"UDP服务端已启动，监听 {self.server_ip}:{self.server_port}")
            return True
        except Exception as e:
            print(f"启动UDP服务端失败: {e}")
            return False

    def stop_server(self):
        """停止UDP服务端并等待监听线程退出"""
        self.is_running = False
        if self.socket:
            try:
                self.socket.close()
            except OSError:
                pass
        if self.server_thread and self.server_thread.is_alive() and threading.current_thread() != self.server_thread:
            self.server_thread.join(timeout=2.0)
        print("UDP服务端已停止")

    def _listen_loop(self):
        """监听循环"""
        while self.is_running:
            try:
                data, addr = self.socket.recvfrom(1024)
                if data:
                    message = data.decode('utf-8').strip()
                    self._handle_message(message, addr)
            except socket.timeout:
                continue
            except OSError:
                # socket 关闭时立即退出循环
                break
            except Exception as e:
                if self.is_running:  # 只在运行状态下打印错误
                    print(f"UDP接收错误: {e}")

    def _handle_message(self, message, addr):
        """处理接收到的消息"""
        try:
            print(f"收到来自 {addr} 的消息: {message}")
            message = message.replace('\x00','')
            # 处理来自UDP客户端的消息
            if message == "GATE_OPEN":
                print("收到闸门开启指令")
                self.gate_status_changed.emit("", True)
                # 发送确认回复
                response = "GATE_OPEN_RECEIVED"
                self.socket.sendto(response.encode('utf-8'), addr)
                print(f"已回复给 {addr}: {response}")
            elif message == "GATE_CLOSE":
                print("收到闸门关闭指令")
                self.gate_status_changed.emit("", False)
                # 发送确认回复
                response = "GATE_CLOSE_RECEIVED"
                self.socket.sendto(response.encode('utf-8'), addr)
                print(f"已回复给 {addr}: {response}")
            elif message == "GATE_OPEN_SUCCESS":
                print("闸门开启成功反馈")
                self.gate_status_changed.emit("", True)
            elif message == "GATE_CLOSE_SUCCESS":
                print("闸门关闭成功反馈")
                self.gate_status_changed.emit("", False)
            elif message == "GATE_STOP_SUCCESS":
                print("闸门停止成功反馈")
                # 停止状态可以视为关闭状态
                self.gate_status_changed.emit("", False)
            elif message.startswith("STATUS:"):
                # 处理状态报告
                status_info = message[7:]  # 去掉"STATUS:"前缀
                print(f"收到状态报告: {status_info}")
            else:
                # 对于其他消息，发送确认回复
                response = f"服务端收到: {message}"
                self.socket.sendto(response.encode('utf-8'), addr)
                print(f"已回复给 {addr}: {response}")

        except Exception as e:
            print(f"处理UDP消息错误: {e}")

    def send_command(self, command, plate_number="", additional_data=None,parking_duration=""):
        """发送控制指令到舵机控制器"""
        try:
            if not self.socket:
                print("UDP socket未初始化")
                return False
            time_value=parking_duration if parking_duration else ""
            # 构建指令消息
            message_data = {
                "command": command,
                "plate_number": plate_number,
                "timestamp": time_value,
                "data": additional_data or {}
            }

            message = json.dumps(message_data, ensure_ascii=False)
            self.socket.sendto(message.encode('gb2312'), (self.client_ip, self.client_port))

            print(f"已发送指令到 {self.client_ip}:{self.client_port}: {command} - 车牌: {plate_number}")
            self.command_sent.emit(command, f"{self.client_ip}:{self.client_port}")
            return True

        except Exception as e:
            print(f"发送UDP指令失败: {e}")
            return False

    def open_gate(self, plate_number="",parking_duration=""):
        """发送开启闸门指令"""
        return self.send_command(Config.GATE_OPEN_CMD, plate_number,parking_duration=parking_duration)

    def close_gate(self, plate_number="",parking_duration=""):
        """发送关闭闸门指令"""
        return self.send_command(Config.GATE_CLOSE_CMD, plate_number,parking_duration=parking_duration)

    def stop_gate(self, plate_number=""):
        """发送停止闸门指令"""
        return self.send_command(Config.GATE_STOP_CMD, plate_number)

class VehicleEditDialog(QDialog):
    """车辆资料编辑对话框：一次修改单辆车的颜色、有效期与业主信息（车牌号只读展示）"""

    def __init__(self, record, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"编辑车辆资料 - {record.get('plate_number', '')}")
        self.setMinimumWidth(440)
        self.setSizeGripEnabled(True)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        plate_label = QLabel(str(record.get('plate_number', '')))
        font = QFont('Microsoft YaHei UI', 12)
        font.setBold(True)
        plate_label.setFont(font)
        form.addRow('车牌号码（不可改）', plate_label)

        self.color_combo = QComboBox()
        self.color_combo.addItems(PLATE_COLOR_OPTIONS)
        cur_color = str(record.get('plate_color') or '蓝色')
        if cur_color not in PLATE_COLOR_OPTIONS:
            self.color_combo.addItem(cur_color)
        self.color_combo.setCurrentText(cur_color)
        form.addRow('车牌颜色', self.color_combo)

        def make_date_edit(text, fallback):
            de = QDateEdit()
            de.setCalendarPopup(True)
            de.setDisplayFormat('yyyy-MM-dd')
            try:
                d = datetime.datetime.strptime(str(text or '').strip(), '%Y-%m-%d').date()
                de.setDate(QDate(d.year, d.month, d.day))
            except ValueError:
                de.setDate(fallback)
            return de

        today = QDate.currentDate()
        self.start_edit = make_date_edit(record.get('register_date'), today)
        self.end_edit = make_date_edit(record.get('expire_date'), today.addYears(1))
        form.addRow('登记日期', self.start_edit)
        form.addRow('截止日期', self.end_edit)

        self.fixed_space_edit = QLineEdit(str(record.get('fixed_space_no') or ''))
        self.fixed_space_edit.setPlaceholderText('如 B1-A-001，留空表示不绑定固定车位')
        form.addRow('固定车位', self.fixed_space_edit)

        self.owner_edit = QLineEdit(str(record.get('owner_name') or ''))
        self.phone_edit = QLineEdit(str(record.get('owner_phone') or ''))
        self.addr_edit = QLineEdit(str(record.get('owner_address') or ''))
        form.addRow('业主姓名', self.owner_edit)
        form.addRow('业主电话', self.phone_edit)
        form.addRow('业主住址', self.addr_edit)
        layout.addLayout(form)

        hint = QLabel('提示：固定车位绑定后，该车未在场时车位保留给本车使用（月租预留）；车牌号码不可直接修改。')
        hint.setStyleSheet('color: #666; font-size: 12px;')
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=self)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('确定保存')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {
            '车牌颜色': self.color_combo.currentText().strip(),
            '登记日期': self.start_edit.date().toString('yyyy-MM-dd'),
            '截止日期': self.end_edit.date().toString('yyyy-MM-dd'),
            '固定车位': self.fixed_space_edit.text().strip().upper(),
            '业主姓名': self.owner_edit.text().strip(),
            '业主电话': self.phone_edit.text().strip(),
            '业主地址': self.addr_edit.text().strip(),
        }


class _EntryModelPanel(QFrame):
    """录入页模型选择面板：确保内部布局在任意 resize 后严格占满 contentsRect（规避 Qt 内嵌布局未刷新问题）"""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        lay = self.layout()
        if lay is not None:
            lay.setGeometry(self.contentsRect())
            lay.activate()


class MainWindow(QMainWindow,Ui_MainWindow):
    def __init__(self, parent=None):
        super(QMainWindow, self).__init__(parent)
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        # 初始化界面
        self.initMain()
        
        # 访问控制设置
        self.access_control_enabled = True

        # 初始化语音引擎
        self.init_voice_engine()

        self.signalconnect()
        #初始化UDP服务端（读取设置中的网络参数）
        udp_cfg = self.settings_mgr.settings
        self.udp_server = UDPServer(
            server_ip=udp_cfg['udp_server_ip'], server_port=udp_cfg['udp_server_port'],
            client_ip=udp_cfg['udp_client_ip'], client_port=udp_cfg['udp_client_port'],
        )
        self.init_udp_server()
        # ESP32 道闸（OLED + SG90）串口桥接；未插板时自动离线，不影响主程序
        self.esp32 = Esp32GateLink(
            port=udp_cfg.get('esp32_port', ''),
            enabled=udp_cfg.get('esp32_enabled', True),
        )
        if self.esp32.online:
            self.statusBar().showMessage(f'ESP32 道闸已连接: {self.esp32.port}', 8000)
        else:
            logger.info('ESP32 道闸未在线（未插板或串口未配置），可在系统设置页配置 COM 口。')
        # 连接算法切换信号
        self.setup_algorithm_switching()
        # 加载css渲染效果
        style_file = 'UIProgram/style.css'
        qssStyleSheet = QSSLoader.read_qss_file(style_file)
        self.setStyleSheet(qssStyleSheet)

    def init_udp_server(self):
        """初始化UDP服务端"""
        # 连接UDP信号
        self.udp_server.gate_status_changed.connect(self.on_gate_status_changed)
        self.udp_server.command_sent.connect(self.on_command_sent)

        # 启动UDP服务端
        if not self.udp_server.start_server():
            QMessageBox.warning(self, "UDP服务", "UDP服务端启动失败，闸门控制功能将不可用")

    def on_gate_status_changed(self, plate_number, is_open):
        """闸门状态变化回调"""
        status_text = "开启" if is_open else "关闭"
        print(f"闸门状态更新: {status_text}")

        # 在界面上显示闸门状态
        if hasattr(self.recognition_page, 'gate_status_label'):
            self.recognition_page.gate_status_label.setText(f"闸门状态: {status_text}")
            
            # 根据状态设置不同的样式
            if is_open:
                # 开启状态 - 柔和绿徽章
                style = "color: #047857; background-color: #d1fae5; border: 1px solid #6ee7b7; border-radius: 8px; padding: 0px 8px; font-weight: bold; font-size: 12px;"
            else:
                # 关闭状态 - 柔和红徽章
                style = "color: #b91c1c; background-color: #fee2e2; border: 1px solid #fca5a5; border-radius: 8px; padding: 0px 8px; font-weight: bold; font-size: 12px;"
            
            self.recognition_page.gate_status_label.setStyleSheet(style)
            
            # 记录状态变化时间
            import datetime
            timestamp = datetime.datetime.now().strftime("%H:%M:%S")
            print(f"[{timestamp}] GUI闸门状态已更新为: {status_text}")
            
            # 显示状态变化通知（可选）
            if plate_number:
                print(f"车牌 {plate_number} 触发闸门{status_text}")
            else:
                print(f"手动控制闸门{status_text}")

    def on_command_sent(self, command, target):
        """指令发送回调"""
        print(f"指令 {command} 已发送到 {target}")

    def manual_open_gate(self):
        """手动开启闸门"""
        try:
            # 获取当前识别的车牌号，如果没有则使用空字符串
            current_plate = getattr(self, 'res', '') or ''
            success = self.udp_server.open_gate(current_plate)
            try:
                esp32 = getattr(self, 'esp32', None)
                if esp32 is not None and esp32.open_gate(current_plate):
                    self.statusBar().showMessage(f'ESP32 道闸({esp32.port})手动抬杆', 5000)
            except Exception:
                logger.exception("ESP32 手动抬杆失败")
            if success:
                print(f"手动开启闸门指令已发送，车牌: {current_plate}")
                self.show_gate_control_message("开启闸门指令已发送", f"车牌号: {current_plate if current_plate else '无'}", "information")
            else:
                self.show_gate_control_message("发送开启闸门指令失败！", "", "warning")
        except Exception as e:
            print(f"手动开启闸门失败: {e}")
            self.show_gate_control_message("开启闸门失败", str(e), "critical")

    def manual_close_gate(self):
        """手动关闭闸门"""
        try:
            # 获取当前识别的车牌号，如果没有则使用空字符串
            current_plate = getattr(self, 'res', '') or ''
            success = self.udp_server.close_gate(current_plate)
            try:
                esp32 = getattr(self, 'esp32', None)
                if esp32 is not None and esp32.close_gate(current_plate):
                    self.statusBar().showMessage(f'ESP32 道闸({esp32.port})手动落杆', 5000)
            except Exception:
                logger.exception("ESP32 手动落杆失败")
            if success:
                print(f"手动关闭闸门指令已发送，车牌: {current_plate}")
                self.show_gate_control_message("关闭闸门指令已发送", f"车牌号: {current_plate if current_plate else '无'}", "information")
            else:
                self.show_gate_control_message("发送关闭闸门指令失败！", "", "warning")
        except Exception as e:
            print(f"手动关闭闸门失败: {e}")
            self.show_gate_control_message("关闭闸门失败", str(e), "critical")

    def manual_stop_gate(self):
        """手动停止闸门"""
        try:
            # 获取当前识别的车牌号，如果没有则使用空字符串
            current_plate = getattr(self, 'res', '') or ''
            success = self.udp_server.stop_gate(current_plate)
            try:
                esp32 = getattr(self, 'esp32', None)
                if esp32 is not None and esp32.stop_gate():
                    self.statusBar().showMessage(f'ESP32 道闸({esp32.port})停止保持', 5000)
            except Exception:
                logger.exception("ESP32 停止道闸失败")
            if success:
                print(f"手动停止闸门指令已发送，车牌: {current_plate}")
                self.show_gate_control_message("停止闸门指令已发送", f"车牌号: {current_plate if current_plate else '无'}", "information")
            else:
                self.show_gate_control_message("发送停止闸门指令失败！", "", "warning")
        except Exception as e:
            print(f"手动停止闸门失败: {e}")
            self.show_gate_control_message("停止闸门失败", str(e), "critical")

    def show_gate_control_message(self, title, message, msg_type="information"):
        """显示闸门控制消息（统一走自适应弹窗，文字完整显示且支持自由缩放）"""
        full_text = f"{title}\n\n{message}" if message else str(title)
        fn = getattr(QMessageBox, msg_type, None)
        if not callable(fn):
            fn = QMessageBox.information
        fn(self, "闸门控制系统", full_text)

    def setup_algorithm_switching(self):
        """设置算法切换功能"""
        try:
            if hasattr(self.recognition_page, 'algorithm_combobox'):
                self.recognition_page.algorithm_combobox.currentIndexChanged.connect(self.on_algorithm_changed)
                print("算法切换功能已启用")
        except Exception as e:
            print(f"算法切换功能设置失败: {e}")
    
    def on_algorithm_changed(self, index):
        """算法切换回调函数"""
        algorithm_map = {
            0: "YOLO+LPRNet",
            1: "HyperLPR (基础版)", 
            2: "Chinese LPR Transformer",
            3: "YOLO-OBB 旋转框 + LPRNet"
        }
        selected_algorithm = algorithm_map.get(index, "YOLO-OBB 旋转框 + LPRNet")
        print(f"\n=== 算法切换 ===")
        print(f"已切换到: {selected_algorithm}")
        print(f"切换时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("算法切换成功！\n")
        
        # 切换算法后清掉上一帧的四角点缓存，避免把旧算法的框留在新画面上
        self.last_quad = None
        self.boxes = None
    
    def get_selected_algorithm(self):
        """获取当前选择的识别算法"""
        try:
            current_index = self.recognition_page.algorithm_combobox.currentIndex()
            algorithm_map = {
                0: "YOLO+LPRNet",
                1: "HyperLPR", 
                2: "Chinese LPR Transformer",
                3: "YOLO-OBB+LPRNet"
            }
            return algorithm_map.get(current_index, "YOLO-OBB+LPRNet")
        except:
            # 如果获取失败，返回默认 OBB 算法
            return "YOLO-OBB+LPRNet"

    def init_voice_engine(self):
        """初始化单线程语音队列引擎"""
        try:
            self.voice_announcer = VoiceAnnouncer()
        except Exception as e:
            logger.exception(f"语音引擎初始化失败: {e}")
            self.voice_announcer = None

    def speak_text(self, text, repeat_times=1):
        """将语音文本投递到独立语音线程队列（非阻塞）"""
        if getattr(self, 'voice_announcer', None) is not None:
            self.voice_announcer.speak(text, repeat_times)

    def check_and_announce_vehicle_status(self):
        """检查车辆状态并进行语音播报"""
        if not self.res:
            return

        # 检查车辆是否注册
        lisence_is_register = self.is_register(self.res)
        now_date = datetime.datetime.now().strftime("%Y-%m-%d")

        if self.is_entry:
            # 进入模式
            if self.access_control_enabled and not lisence_is_register[0]:
                # 未注册车辆
                voice_text = f"{self.res}禁行"
                self.speak_text(voice_text)
            elif lisence_is_register[0]:
                # 已注册车辆，检查是否过期
                reg_data = lisence_is_register[1]
                register_date = reg_data.iloc[0].at['截止日期']
                rest_days = self.get_rest_days(register_date, now_date)
                if rest_days <= 0:
                    # 过期车辆
                    voice_text = f"{self.res}禁行"
                    self.speak_text(voice_text)
                else:
                    # 允许通行
                    voice_text = f"{self.res}通行"
                    self.speak_text(voice_text)
            else:
                # 访问控制关闭时，外来车辆也允许通行
                voice_text = f"{self.res}通行"
                self.speak_text(voice_text)

    def center_window(self):
        """使窗口在屏幕中央显示并适应不同尺寸显示器"""
        screen = QApplication.primaryScreen().geometry()
        size = self.geometry()
        # 计算窗口居中的位置
        x = (screen.width() - size.width()) // 2
        y = (screen.height() - size.height()) // 2
        # 移动窗口到居中位置
        self.move(x, y)
        
        # 顶栏标题统一固定像素字体，避免高 DPI 屏 pointSize 二次放大撑爆顶栏
        self.ui.label.setFont(px_font(20, True))

    def signalconnect(self):
        self.info_entry_page.PicBtn.clicked.connect(self.entry_open_img)
        self.info_entry_page.cameraOpenBtn.clicked.connect(self.camera_show)
        self.info_entry_page.photoBtn.clicked.connect(self.photo_img)
        self.info_entry_page.cameraCloseBtn.clicked.connect(self.video_stop)
        self.info_entry_page.saveBtn.clicked.connect(self.save_data)

        self.recognition_page.PicBtn.clicked.connect(self.rec_open_img)
        self.recognition_page.VideoBtn.clicked.connect(self.rec_open_video)
        self.recognition_page.cameraOpenBtn.clicked.connect(self.rec_camera_show)
        self.recognition_page.cameraCloseBtn.clicked.connect(self.video_stop)

        # 闸门控制按钮信号连接
        self.recognition_page.open_gate_btn.clicked.connect(self.manual_open_gate)
        self.recognition_page.close_gate_btn.clicked.connect(self.manual_close_gate)
        self.recognition_page.stop_gate_btn.clicked.connect(self.manual_stop_gate)

        #
        self.data_manage_page.searchBtn.clicked.connect(self.data_search)
        self.data_manage_page.showAllBtn.clicked.connect(self.show_all_dada)
        self.data_manage_page.delBtn.clicked.connect(self.del_row_data)
        self.data_manage_page.saveBtn.clicked.connect(self.save_data_change)
        self.data_manage_page.changeBtn.clicked.connect(self.change_data)
        #
        #
        self.rec_record_page.searchBtn.clicked.connect(self.record_search)
        self.rec_record_page.showAllBtn.clicked.connect(self.show_all_rec_dada)
        self.rec_record_page.delBtn.clicked.connect(self.del_row_rec_data)
        self.rec_record_page.saveBtn.clicked.connect(self.save_rec_data_change)

        # 删除退出按钮的连接

    def _reload_data_caches(self):
        """从 SQLite 重新加载登记与进出缓存 DataFrame，保持既有表格显示接口"""
        self.database_data = self.db.to_legacy_dataframe(self.db.list_registered(), 'registered')
        self.recognition_rec_csv_data = self.db.to_legacy_dataframe(self.db.list_records(), 'records')
        current_index = self.qls.currentIndex()
        if current_index == 2:
            self.data_tabel_info_show(self.database_data)
        elif current_index == 3:
            self.Records_tabel_info_show(self.recognition_rec_csv_data)
        self._update_top_space_pill()

    def _apply_decision(self, decision, source='camera'):
        """统一执行权限决策的界面显示、道闸指令与语音提示（在主线程调用）"""
        self.is_entry = not decision.is_exit
        show_detail = decision.access_granted and decision.is_exit
        fee_text = f"{decision.fee:g} 元" if (show_detail and decision.fee is not None) else None
        self.update_access_control_display(
            decision.plate_number, decision.is_registered, decision.access_granted,
            decision.vehicle_type, decision.remaining_days, decision.plate_color,
            decision.parking_duration_text if show_detail else None,
            fee_text
        )

        udp = getattr(self, 'udp_server', None)
        if udp is not None:
            if decision.access_granted and not decision.is_exit and decision.space_no:
                self.statusBar().showMessage(
                    f'已分配车位：{decision.space_no}（{decision.zone_name}）', 8000
                )
            if decision.should_open_gate:
                duration_arg = str(decision.duration_minutes) if decision.is_exit else ""
                udp.open_gate(decision.plate_number, duration_arg)
            elif decision.should_close_gate:
                udp.close_gate(decision.plate_number)

        # 同步决策到 ESP32 道闸（OLED 显示 + 舵机抬落杆）
        try:
            esp32 = getattr(self, 'esp32', None)
            if esp32 is not None:
                ok = esp32.send_decision(decision)
                if ok:
                    self.statusBar().showMessage(f'ESP32 道闸({esp32.port})已同步: {decision.plate_number}', 5000)
        except Exception:
            logger.exception("下发 ESP32 道闸失败")

        self.speak_text(decision.voice_text)
        self._reload_data_caches()
        if getattr(self, 'space_page', None) is not None and self.space_page.isVisible():
            self.space_page.refresh(preserve=True)

        if source == 'image':
            if not decision.access_granted:
                QMessageBox.warning(self, '访问拒绝', decision.message or f'车牌号 {decision.plate_number} 禁止通行')

    def update_access_control_status_for_video(self, plate_number, plate_color, is_entry=None):
        """兼容入口：委托给统一业务服务处理"""
        if not plate_number:
            return
        if plate_color and plate_color != '未知':
            self.current_detected_color = plate_color
        if is_entry is None:
            is_entry = self.recognition_page.entry_radioButton.isChecked()
        try:
            decision = self.service.process_plate(plate_number, plate_color, is_entry)
            self._apply_decision(decision, source='video')
        except Exception as e:
            logger.exception(f"更新访问控制状态异常: {e}")

    def display_plate_correction_immediate(self, boxes, corrected_plate, plate_number, plate_color, original_plate=None, comparison_image=None):
        """
        立即显示车牌矫正对比，提高响应速度
        """
        # 强制显示车牌矫正区域
        if hasattr(self.recognition_page, 'plate_correction_group'):
            self.recognition_page.plate_correction_group.show()
            
        # 直接设置显示内容
        if hasattr(self.recognition_page, 'comparison_label'):
            self.recognition_page.comparison_label.show()
            
            # 车牌号显示已移至右侧识别结果区域，这里不再需要设置

            # 设置车牌颜色显示 - 以右侧检测结果为准
            # 直接从右侧显示区域获取当前显示的颜色
            right_side_color = None
            if hasattr(self.recognition_page, 'vehicle_color_label'):
                right_text = self.recognition_page.vehicle_color_label.text()
                if "车牌颜色:" in right_text:
                    right_side_color = right_text.replace("车牌颜色:", "").strip()
                    if right_side_color == "--":
                        right_side_color = None
            
            # 优先使用右侧当前显示的颜色
            final_color = right_side_color
            
            # 如果右侧没有颜色，使用存储的颜色
            if not final_color:
                final_color = getattr(self, 'current_detected_color', None)
            
            # 如果还没有，使用当前检测到的颜色
            if not final_color:
                final_color = plate_color
            
            
            # 车牌颜色显示已移至右侧识别结果区域，这里不再需要设置

            # 显示对比图像
            if comparison_image is not None:
                try:
                    # 调整对比图像大小
                    comparison_resized = cv2.resize(comparison_image, (420, 70))
                    comparison_pix = tools.cvimg_to_qpiximg(comparison_resized)
                    self.recognition_page.comparison_label.setPixmap(comparison_pix)
                    self.recognition_page.comparison_label.setScaledContents(True)
                except Exception as e:
                    print(f"显示对比图像时出错: {e}")

    def rec_open_video(self):
        """视频识别功能 - 选择视频文件进行车牌识别"""
        if self.is_camera_open is True:
            # 关闭摄像头
            self.video_stop()
        
        # 弹出文件选择对话框，选择视频文件
        file_path, _ = QFileDialog.getOpenFileName(None, '打开视频', './', 
                                                 "Video files (*.mp4 *.avi *.mov *.mkv *.flv *.wmv)")
        if not file_path:
            return
        
        # 设置路径显示
        self.recognition_page.VideolineEdit.setText(file_path)
        
        # 清空访问控制状态显示
        self.clear_access_control_display()
        
        # 打开视频文件并优化性能
        self.cap = cv2.VideoCapture(file_path)
        if not self.cap.isOpened():
            QMessageBox.about(self, '错误', '无法打开视频文件，请检查文件格式！')
            return
        
        # 设置视频缓冲区大小，减少延迟
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        
        # 初始化性能优化变量
        self.frame_skip_count = 0
        self.skip_frames = 2  # 每3帧处理一次识别，提高性能
        self.last_detection_time = 0
        
        self.is_camera_open = True
        # 开始视频播放和识别
        self.video_start()
        QMessageBox.about(self, '提示', '视频已加载，开始播放和识别！')

    def initMain(self):
        # 1. 配置、SQLite 数据库与业务服务（自动执行旧 CSV 迁移与备份）
        self.settings_mgr = SettingsManager('data/settings.json')
        self.db = DatabaseManager('data/parking.db')
        try:
            self.db.migrate_from_csv_if_needed(
                Config.data_path, Config.clock_on_records_file, self.settings_mgr.settings
            )
        except Exception as e:
            logger.exception(f"历史 CSV 数据迁移异常: {e}")
        self.service = ParkingService(self.db, self.settings_mgr)

        self.data_path = Config.data_path
        self.show_width = 500
        self.show_height = 350
        self.crop_img_width = 340
        self.crop_img_height = 190

        self.is_camera_open = False
        self.cap = None
        self.is_entry = True
        self.res = None
        self.boxes = None
        self.corrected_plate = None
        self.plate_color = '未知'
        self.pre_lisence = None
        self.last_voice_plate = None
        self.last_voice_time = 0
        self.voice_interval = 2
        self.lisence_is_register = (False, None)
        self.access_control_enabled = self.settings_mgr.settings['access_control_enabled']
        self.org_photo_img = None
        self.plate_cooldowns = {}
        self._entry_img_file_path = ''

        # 2. 后台推理工作线程（模型懒加载，不再阻塞启动）
        self.infer_manager = RecognitionThreadManager(self)
        self.infer_manager.finished_signal.connect(self._on_recognition_done)
        self.infer_manager.error_signal.connect(self._on_recognition_error)
        self.infer_manager.status_signal.connect(lambda msg: self.statusBar().showMessage(msg, 5000))

        # 3. 数据缓存（统一从 SQLite 读取，兼容既有表格渲染）
        self.data_info_csv_header = ['序号', '车辆牌照', '车牌颜色', '照片路径', '登记日期', '截止日期', '业主姓名', '业主电话', '业主地址', '修改时间']
        self.recognition_info_csv_header = list(RECORD_COLUMNS)
        self.database_data = self.db.to_legacy_dataframe(self.db.list_registered(), 'registered')
        self.recognition_rec_csv_data = self.db.to_legacy_dataframe(self.db.list_records(), 'records')

        self.timeshow_timer = QTimer()
        self.timer_camera = QTimer(self)
        self.rec_time_camera = QTimer(self)
        self.rec_info_timer = QTimer(self)

        self.recognition_page = RecognitionPage()
        self.info_entry_page = InfoEntryPage()
        self.data_manage_page = DataManagePage()
        self.rec_record_page = RecRecordPage()
        self.about_page = AboutPage()
        self.stats_page = StatsPage(self.db, self.settings_mgr)
        self.settings_page = SettingsPage(self.settings_mgr, on_saved=self._on_settings_saved, db=self.db)
        self.space_page = SpaceVisualPage(
            self.db, self.settings_mgr, service=self.service,
            on_data_changed=self._on_space_data_changed
        )

        self.qls = QStackedLayout(self.ui.show_frame)
        self.qls.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.qls.addWidget(self.recognition_page)      # 0
        self.qls.addWidget(self.info_entry_page)       # 1
        self.qls.addWidget(self.data_manage_page)      # 2
        self.qls.addWidget(self.rec_record_page)       # 3
        self.qls.addWidget(self.about_page)            # 4
        self.qls.addWidget(self.stats_page)            # 5
        self.qls.addWidget(self.settings_page)         # 6
        self.qls.addWidget(self.space_page)            # 7

        # 在运行时向左侧导航栏插入新按钮（不重新生成手写修改过的 MainPro.py）
        self.stats_btn = self._create_nav_button('statsBtn', '📊  运营统计')
        self.settings_btn = self._create_nav_button('settingsBtn', '⚙️  系统设置')
        self.space_btn = self._create_nav_button('spaceBtn', '🅿️  车位可视化')
        self.ui.verticalLayout.insertWidget(4, self.space_btn)
        self.ui.verticalLayout.insertWidget(5, self.stats_btn)
        self.ui.verticalLayout.insertWidget(6, self.settings_btn)

        nav_buttons = [
            self.ui.RecBtn, self.ui.infoEntryBtn, self.ui.dataManageBtn, self.ui.recRecordBtn,
            self.space_btn, self.stats_btn, self.settings_btn,
        ]
        for btn in nav_buttons:
            btn.clicked.connect(self.buttonIsClicked)
            btn.clicked.connect(self.btn_click)

        self._setup_tables()
        attach_whitelist_buttons(self.db, self.data_manage_page, on_changed=self._reload_data_caches)
        self._setup_p0_toolbars()
        self._setup_responsive_layout()
        self._setup_modern_ui_hooks()

        # 应用默认算法偏好（默认 3 = YOLO-OBB）
        default_alg_idx = int(self.settings_mgr.settings.get('default_algorithm_index', 3))
        if default_alg_idx not in (0, 1, 2, 3):
            default_alg_idx = 3
        if hasattr(self.recognition_page, 'algorithm_combobox'):
            self.recognition_page.algorithm_combobox.setCurrentIndex(default_alg_idx)

        self.qls.setCurrentIndex(1)

    def _create_nav_button(self, obj_name, text):
        btn = QPushButton(text, self.ui.layoutWidget)
        btn.setObjectName(obj_name)
        btn.setMinimumHeight(52)
        btn.setMaximumHeight(56)
        font = QFont('Microsoft YaHei UI')
        font.setPixelSize(16)
        font.setBold(True)
        btn.setFont(font)
        btn.setStyleSheet(NAV_BTN_STYLE)
        return btn

    def _setup_tables(self):
        """表格样式与列设置（支持双击/按键编辑允许列，整行选中，所有列可见且随宽度自适应）"""
        edit_triggers = QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed

        rec_t = self.rec_record_page.tableWidget
        rec_t.setColumnCount(len(RECORD_COLUMNS))
        rec_t.setHorizontalHeaderLabels(RECORD_COLUMNS)
        rec_t.setFont(QFont('Microsoft YaHei UI'))
        rec_t.setWordWrap(False)
        rec_t.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        rec_t.verticalHeader().setDefaultSectionSize(36)
        rheader = rec_t.horizontalHeader()
        rheader.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        rheader.setSectionsMovable(True)
        rheader.setStretchLastSection(False)
        for col_idx, w in enumerate([52, 108, 68, 158, 158, 92, 104, 108, 78]):
            rec_t.setColumnHidden(col_idx, False)
            rec_t.setColumnWidth(col_idx, w)
        rec_t.setEditTriggers(edit_triggers)
        rec_t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        rec_t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        rec_t.verticalHeader().setVisible(False)
        rec_t.setAlternatingRowColors(True)
        self.rec_record_page.saveBtn.setText('💾 保存修改')
        self.rec_record_page.saveBtn.setToolTip('保存表格中修改的颜色与进出时间，并自动重算停车时长和费用')

        dm_t = self.data_manage_page.tableWidget
        dm_t.setColumnCount(len(REGISTERED_TABLE_HEADERS))
        dm_t.setHorizontalHeaderLabels(REGISTERED_TABLE_HEADERS)
        dm_t.setFont(QFont('Microsoft YaHei UI'))
        dm_t.setWordWrap(False)
        dm_t.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        dm_t.verticalHeader().setDefaultSectionSize(74)
        dheader = dm_t.horizontalHeader()
        dheader.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        dheader.setSectionsMovable(True)
        dheader.setStretchLastSection(False)
        for col_idx, w in enumerate([40, 90, 60, 66, 105, 105, 92, 58, 114, 78, 146]):
            dm_t.setColumnHidden(col_idx, False)
            dm_t.setColumnWidth(col_idx, w)
        dm_t.setEditTriggers(edit_triggers)
        dm_t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        dm_t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        dm_t.verticalHeader().setVisible(False)
        dm_t.setAlternatingRowColors(True)
        self.data_manage_page.changeBtn.setText('✏️ 编辑选中')
        self.data_manage_page.changeBtn.setToolTip('弹出编辑对话框修改当前选中车辆的完整资料')
        self.data_manage_page.saveBtn.setText('💾 保存修改')
        self.data_manage_page.saveBtn.setToolTip('保存表格内直接编辑的颜色、日期、固定车位、业主信息（双击单元格即可编辑）')
        self._apply_table_column_layout(dm_t, REGISTERED_TABLE_HEADERS, [40, 90, 60, 66, 105, 105, 92, 58, 114, 78, 146])
        self._apply_table_column_layout(rec_t, RECORD_COLUMNS, [52, 108, 68, 158, 158, 92, 104, 108, 78])
        self._dm_hdr_state = dm_t.horizontalHeader().saveState()
        self._rec_hdr_state = rec_t.horizontalHeader().saveState()
        dm_t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        rec_t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        dm_t.customContextMenuRequested.connect(lambda pos: self._show_table_context_menu(dm_t, pos))
        rec_t.customContextMenuRequested.connect(lambda pos: self._show_table_context_menu(rec_t, pos))
        self.setObjectName("MainWindow")

    def _apply_table_column_layout(self, table, headers, col_widths):
        """统一表头与单元格为 13px 像素字（不受 200% DPI 放大影响），固定合理列宽并放开所有列"""
        from PyQt6.QtGui import QFont
        hfont = QFont('Microsoft YaHei UI')
        hfont.setPixelSize(13)
        hfont.setBold(True)
        hdr = table.horizontalHeader()
        hdr.setFont(hfont)
        for c, text in enumerate(headers):
            table.setColumnHidden(c, False)
            hi = table.horizontalHeaderItem(c)
            if hi is not None:
                hi.setText(str(text))
                hi.setFont(hfont)
                hi.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            table.setColumnWidth(c, col_widths[c])

    def _setup_p0_toolbars(self):
        """第二行辅助工具栏：避免主按钮栏被塞入过多按钮导致挤压，提供明确操作提示与维护入口"""
        from PyQt6.QtWidgets import QLabel, QCheckBox
        btn_small_style = 'padding: 4px 10px; font-size: 12px;'

        # 车辆管理第二行：把白名单导入/导出按钮移入第二行，并给出可编辑说明
        dm_page = self.data_manage_page
        dm_row2_widget = QWidget(dm_page.groupBox)
        dm_row2_widget.setObjectName('dmRow2Widget')
        dm_row2_widget.setGeometry(30, 94, 851, 32)
        self.dm_row2_widget = dm_row2_widget
        from PyQt6.QtWidgets import QHBoxLayout
        dm_row2 = QHBoxLayout(dm_row2_widget)
        dm_row2.setContentsMargins(0, 0, 0, 0)
        dm_row2.setSpacing(8)
        # 把白名单导入/导出按钮移入第二行（移动位置而不改变其信号连接）
        layout = dm_page.horizontalLayout_2
        to_move = []
        for i in range(layout.count()):
            item = layout.itemAt(i)
            w = item.widget() if item else None
            if isinstance(w, QPushButton) and w.text() in ('导入白名单', '导出白名单', '下载导入模板'):
                to_move.append(w)
        for w in to_move:
            layout.removeWidget(w)
            w.setStyleSheet(btn_small_style)
            dm_row2.addWidget(w)
        from PyQt6.QtWidgets import QSizePolicy
        dm_tip = QLabel('提示：双击单元格改资料后点“保存修改”生效')
        dm_tip.setStyleSheet('color: #666; font-size: 12px;')
        dm_tip.setMinimumWidth(0)
        dm_tip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        dm_row2.addWidget(dm_tip, 1)
        dm_page.tableWidget.setGeometry(30, 134, 851, 526)

        # 出入记录第二行：仅看在场筛选、导出CSV、清理历史超时未出场记录
        rec_page = self.rec_record_page
        rec_row2_widget = QWidget(rec_page.groupBox)
        rec_row2_widget.setObjectName('recRow2Widget')
        rec_row2_widget.setGeometry(30, 94, 851, 32)
        self.rec_row2_widget = rec_row2_widget
        rec_row2 = QHBoxLayout(rec_row2_widget)
        rec_row2.setContentsMargins(0, 0, 0, 0)
        rec_row2.setSpacing(10)
        self.only_in_park_check = QCheckBox('仅看在场车辆')
        self.only_in_park_check.toggled.connect(self._on_only_in_park_toggled)
        rec_row2.addWidget(self.only_in_park_check)
        self.export_rec_btn = QPushButton('导出CSV')
        self.export_rec_btn.setStyleSheet(btn_small_style)
        self.export_rec_btn.clicked.connect(self.export_records_csv)
        rec_row2.addWidget(self.export_rec_btn)
        self.archive_stale_btn = QPushButton('清理超时未出场记录')
        self.archive_stale_btn.setStyleSheet(btn_small_style)
        self.archive_stale_btn.setToolTip('将超过24小时未出场的历史遗留记录补全出场时间归档（操作前自动备份数据库）')
        self.archive_stale_btn.clicked.connect(self.archive_stale_records_ui)
        rec_row2.addWidget(self.archive_stale_btn)
        rec_row2.addSpacing(6)
        date_lbl = QLabel('入场日期')
        date_lbl.setStyleSheet('color: #475569; font-size: 12px; border: none;')
        rec_row2.addWidget(date_lbl)
        self.rec_date_start = QDateEdit()
        self.rec_date_start.setCalendarPopup(True)
        self.rec_date_start.setDisplayFormat('yyyy-MM-dd')
        self.rec_date_start.setDate(QDate.currentDate().addMonths(-1))
        self.rec_date_start.setFont(px_font(12))
        self.rec_date_start.setFixedHeight(28)
        rec_row2.addWidget(self.rec_date_start)
        to_lbl = QLabel('至')
        to_lbl.setStyleSheet('color: #475569; font-size: 12px; border: none;')
        rec_row2.addWidget(to_lbl)
        self.rec_date_end = QDateEdit()
        self.rec_date_end.setCalendarPopup(True)
        self.rec_date_end.setDisplayFormat('yyyy-MM-dd')
        self.rec_date_end.setDate(QDate.currentDate())
        self.rec_date_end.setFont(px_font(12))
        self.rec_date_end.setFixedHeight(28)
        rec_row2.addWidget(self.rec_date_end)
        self.rec_date_filter_active = False
        self.btn_rec_date = QPushButton('筛选')
        self.btn_rec_date.setFixedHeight(28)
        self.btn_rec_date.setStyleSheet('padding: 2px 10px; font-size: 12px; background-color: #2563eb; color: white; border: none;')
        self.btn_rec_date.clicked.connect(self.apply_rec_date_filter)
        rec_row2.addWidget(self.btn_rec_date)
        self.btn_rec_date_reset = QPushButton('重置')
        self.btn_rec_date_reset.setFixedHeight(28)
        self.btn_rec_date.setMinimumWidth(54)
        self.btn_rec_date_reset.setMinimumWidth(54)
        self.rec_date_start.setFixedWidth(112)
        self.rec_date_end.setFixedWidth(112)
        self.btn_rec_date_reset.setStyleSheet('padding: 2px 10px; font-size: 12px;')
        self.btn_rec_date_reset.clicked.connect(self.reset_rec_date_filter)
        rec_row2.addWidget(self.btn_rec_date_reset)
        rec_row2.addStretch(1)
        rec_page.tableWidget.setGeometry(30, 134, 851, 526)

    def _setup_responsive_layout(self):
        """解除顶层固定几何：主窗口可自由缩放/最大化；右侧页面自适应铺满，窗口过窄时出滚动条而不挤压控件。"""
        from PyQt6.QtGui import QFont as _QFont

        cw = self.ui.centralwidget
        top_lay = cw.layout() or QVBoxLayout(cw)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(0)
        self.ui.frame_2.setMinimumHeight(64)
        self.ui.frame_2.setMaximumHeight(64)
        self.ui.frame_2.setStyleSheet('#frame_2 { background-color: #0f172a; border: none; border-radius: 0px; }')
        topbar_lay = QHBoxLayout(self.ui.frame_2)
        topbar_lay.setContentsMargins(20, 0, 20, 0)
        topbar_lay.setSpacing(12)
        self.ui.label.setText('智慧停车场管理系统')
        self.ui.label.setFont(px_font(20, True))
        self.ui.label.setStyleSheet('color: #f8fafc; background: transparent; border: none;')
        self.ui.label.setFixedHeight(32)
        topbar_lay.addWidget(self.ui.label, 0, Qt.AlignmentFlag.AlignVCenter)
        sub_lbl = QLabel('YOLO-OBB × LPRNet')
        sub_lbl.setFont(px_font(11, True))
        sub_lbl.setFixedHeight(24)
        sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub_lbl.setStyleSheet('color: #93c5fd; background-color: #172554; border: 1px solid #1e40af; border-radius: 12px; padding: 0 10px; font-weight: bold;')
        topbar_lay.addWidget(sub_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        topbar_lay.addSpacing(10)
        topbar_lay.addStretch(1)

        self.top_space_pill = QLabel('')
        self.top_space_pill.setFont(px_font(12, True))
        self.top_space_pill.setFixedHeight(28)
        self.top_space_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.top_space_pill.setStyleSheet('color: #6ee7b7; background-color: rgba(6,78,59,0.65); border: 1px solid rgba(16,185,129,0.35); border-radius: 14px; padding: 0 12px;')
        topbar_lay.addWidget(self.top_space_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        self.cmdk_btn = QPushButton('🔍  快速搜索 / 指令   Ctrl + K')
        self.cmdk_btn.setFont(px_font(12))
        self.cmdk_btn.setFixedHeight(34)
        self.cmdk_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmdk_btn.setStyleSheet(
            'QPushButton { background-color: #1e293b; color: #cbd5e1; border: 1px solid #334155; border-radius: 8px; padding: 0 12px; font-size: 12px; }'
            'QPushButton:hover { background-color: #334155; color: #ffffff; border-color: #60a5fa; }'
        )
        self.cmdk_btn.clicked.connect(self.open_command_palette)
        topbar_lay.addWidget(self.cmdk_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        top_lay.addWidget(self.ui.frame_2)
        top_lay.addWidget(self.ui.Mainframe, 1)

        body_lay = QHBoxLayout(self.ui.Mainframe)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        self.ui.frame.setFixedWidth(244)
        self.ui.frame.setStyleSheet('#frame { background-color: #0f172a; border: none; }')
        body_lay.addWidget(self.ui.frame)

        # 工作区直接挂载到主体布局：去掉外层 QScrollArea 包装。
        # 原 QScrollArea 会以所有子页面 maximum(minimumSizeHint) 强制拉伸 show_frame，
        # 导致可视高度被多撑出数十像素、把页面底部按钮挤出可视区。
        self.ui.show_frame.setStyleSheet('background-color: #f1f5f9;')
        self.ui.show_frame.setMinimumSize(700, 480)
        self.ui.show_frame.setMaximumSize(16777215, 16777215)
        body_lay.addWidget(self.ui.show_frame, 1)
        self.right_scroll = None

        sb_lay = QVBoxLayout(self.ui.frame)
        sb_lay.setContentsMargins(12, 10, 12, 12)
        sb_lay.addWidget(self.ui.groupBox, 1)
        gb_lay = QVBoxLayout(self.ui.groupBox)
        gb_lay.setContentsMargins(2, 24, 2, 4)
        self.ui.groupBox.setTitle('功能导航  MENU')
        self.ui.groupBox.setStyleSheet(
            '#groupBox { background: transparent; border: none; }'
            '#groupBox::title { color: #64748b; font-size: 11px; font-weight: bold; subcontrol-position: top left; left: 10px; top: 4px; }'
        )
        gb_lay.addWidget(self.ui.layoutWidget, 1)
        self.ui.verticalLayout.setSpacing(6)
        self.ui.verticalLayout.setContentsMargins(0, 0, 0, 0)
        self.ui.verticalLayout.addStretch(1)
        for btn in self.ui.groupBox.findChildren(QPushButton):
            btn.setMinimumWidth(0)
            btn.setMaximumWidth(16777215)
            btn.setMinimumHeight(46)
            btn.setMaximumHeight(48)
            btn.setFont(px_font(15, True))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(ui_modern.NAV_ITEM_BASE)

        brand_card = QLabel('智慧停车实训平台\nOBB 旋转框 + LPRNet 深度学习')
        brand_card.setFont(px_font(11))
        brand_card.setStyleSheet(
            'background-color: #1e293b; color: #94a3b8; border: 1px solid #334155; border-radius: 8px; padding: 10px 12px;'
        )
        self.ui.verticalLayout.insertWidget(max(0, self.ui.verticalLayout.count() - 1), brand_card)
        self._current_nav_btn = self.ui.infoEntryBtn
        self._refresh_nav_styles(self.ui.infoEntryBtn)

        for page, row2 in ((self.data_manage_page, self.dm_row2_widget),
                           (self.rec_record_page, self.rec_row2_widget)):
            p_lay = QVBoxLayout(page)
            p_lay.setContentsMargins(8, 8, 8, 8)
            p_lay.setSpacing(0)
            p_lay.addWidget(page.groupBox)
            g_lay = QVBoxLayout(page.groupBox)
            page.groupBox.setFont(px_font(14, True))
            g_lay.setContentsMargins(14, 32, 14, 14)
            g_lay.setSpacing(10)
            row1 = page.layoutWidget
            row1.setMinimumHeight(38)
            row1.setMaximumHeight(48)
            g_lay.addWidget(row1)
            row2.setMinimumHeight(34)
            row2.setMaximumHeight(44)
            g_lay.addWidget(row2)
            page.tableWidget.setMinimumHeight(180)
            g_lay.addWidget(page.tableWidget, 1)

        ie = self.info_entry_page
        self._build_entry_page_ui(ie)
        if hasattr(ie, 'fixedSpaceEdit'):
            ie.fixedSpaceEdit.setPlaceholderText('选填，如 B1-A-001')

        # 回车快捷搜索 + 鼠标点击照片预览大图（双击照片列）
        self.data_manage_page.lineEdit.returnPressed.connect(self.data_search)
        self.rec_record_page.lineEdit.returnPressed.connect(self.record_search)

    ENTRY_MODEL_OPTIONS = (
        ('YOLO+LPRNet', 'YOLO+LPRNet', '水平框检测 + LPRNet 字符识别：经典方案、推理速度快，适合车牌角度较正的场景。'),
        ('HyperLPR (基础版)', 'HyperLPR', 'HyperLPR 端到端轻量识别：无需单独训练、CPU 上响应快，可作为轻量基线方案使用。'),
        ('Chinese LPR Transformer', 'Chinese LPR Transformer', 'Chinese LPR Transformer：基于自注意力序列建模的中文车牌识别方案，首次切换需加载模型。'),
        ('YOLO-OBB 旋转框 + LPRNet（推荐）', 'YOLO-OBB+LPRNet', 'YOLO-OBB 旋转四边框 + 四点透视矫正 + LPRNet：抗倾斜畸变能力最强，18.1 万张数据集微调，默认推荐。'),
    )

    def _build_entry_page_ui(self, ie):
        """构建信息录入页双栏卡片布局：
        左卡片顶部放「识别模型」下拉框（与识别页双向同步）+ 大图预览 + 图片/摄像头两种采集方式；
        右卡片放车牌矫正预览与 8 行车辆信息表单，所有图像框忽略 pixmap 尺寸提示，防止图片撑乱布局。
        """
        from PyQt6.QtWidgets import QSizePolicy
        ie._entry_model_key_map = [k for (_, k, _) in self.ENTRY_MODEL_OPTIONS]
        arrow_png = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'UIProgram', 'icons', 'combo_arrow_down.png')).replace('\\', '/')

        ie.setStyleSheet('QWidget#InfoEntryForm { background-color: #f1f5f9; }')
        ie.frame.setStyleSheet('background: transparent; border: none;')
        ie.frame_2.setStyleSheet('background: transparent; border: none;')
        ie.frame_2.setMinimumWidth(0)

        ie_l = ie.layout() or QVBoxLayout(ie)
        ie_l.setContentsMargins(0, 0, 0, 0)
        if ie_l.indexOf(ie.frame) < 0:
            ie_l.addWidget(ie.frame)
        f_l = ie.frame.layout() or QVBoxLayout(ie.frame)
        f_l.setContentsMargins(0, 0, 0, 0)
        if f_l.indexOf(ie.frame_2) < 0:
            f_l.addWidget(ie.frame_2)

        f2_l = ie.frame_2.layout() or QHBoxLayout(ie.frame_2)
        f2_l.setContentsMargins(10, 10, 10, 10)
        f2_l.setSpacing(12)

        group_style = (
            'QGroupBox { background-color: #ffffff; border: 1px solid #dbe4ef; border-radius: 10px; '
            'margin-top: 12px; font-family: "Microsoft YaHei UI"; font-size: 15px; font-weight: bold; color: #1e293b; }'
            'QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 12px; top: 0px; '
            'background-color: #ffffff; padding: 0 4px; }'
        )
        sub_style = (
            'QGroupBox { background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; '
            'margin-top: 8px; font-family: "Microsoft YaHei UI"; font-size: 12px; font-weight: 600; color: #475569; }'
            'QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 10px; top: 0px; '
            'background-color: #f8fafc; padding: 0 4px; }'
        )

        # ===== 左卡片：车辆图片采集与模型选择 =====
        ie.groupBox_2.setFont(px_font(15, True))
        ie.groupBox_2.setStyleSheet(group_style)
        ie.groupBox_2.setMinimumWidth(370)
        left_g_l = ie.groupBox_2.layout() or QVBoxLayout(ie.groupBox_2)
        left_g_l.setContentsMargins(12, 26, 12, 12)
        left_g_l.setSpacing(8)

        model_panel = getattr(ie, 'model_panel', None)
        if model_panel is None:
            model_panel = _EntryModelPanel(ie.groupBox_2)
            model_panel.setObjectName('entryModelPanel')
            ie.model_panel = model_panel
        model_panel.setStyleSheet(
            'QFrame#entryModelPanel { background-color: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px; }'
            'QLabel { background: transparent; border: none; }'
        )
        from PyQt6.QtWidgets import QGridLayout
        mp_lay = model_panel.layout()
        if mp_lay is None:
            mp_lay = QGridLayout(model_panel)
        mp_lay.setContentsMargins(12, 8, 12, 8)
        mp_lay.setHorizontalSpacing(8)
        mp_lay.setVerticalSpacing(4)
        mp_lay.setColumnStretch(0, 0)
        mp_lay.setColumnStretch(1, 1)

        combo = getattr(ie, 'algorithm_combobox', None)
        if combo is None:
            combo = QComboBox(model_panel)
            combo.setObjectName('entryAlgorithmComboBox')
            ie.algorithm_combobox = combo
        combo.clear()
        for text, _, _ in self.ENTRY_MODEL_OPTIONS:
            combo.addItem(text)
        combo.setFont(px_font(13, True))
        combo.setMinimumHeight(32)
        combo.setMaximumHeight(34)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        combo.setStyleSheet(
            'QComboBox#entryAlgorithmComboBox { background-color: #ffffff; color: #1e293b; '
            'border: 1.5px solid #60a5fa; border-radius: 6px; padding: 0px 28px 0px 10px; min-height: 0px; }'
            'QComboBox#entryAlgorithmComboBox:hover { border-color: #2563eb; background-color: #f8fbff; }'
            'QComboBox#entryAlgorithmComboBox:focus { border-color: #2563eb; }'
            'QComboBox#entryAlgorithmComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; '
            'width: 26px; border: none; background: transparent; }'
            'QComboBox#entryAlgorithmComboBox::down-arrow { image: url(' + arrow_png + '); width: 14px; height: 14px; }'
            'QComboBox#entryAlgorithmComboBox QAbstractItemView { background-color: #ffffff; color: #1e293b; '
            'border: 1px solid #bfdbfe; padding: 4px; outline: none; '
            'selection-background-color: #2563eb; selection-color: #ffffff; }'
            'QComboBox#entryAlgorithmComboBox QAbstractItemView::item { min-height: 30px; padding: 2px 8px; }'
        )
        combo.setToolTip('点击选择录入页使用的车牌识别模型（与识别页自动同步；已选图片会自动用新模型重识别）')

        row_lbl = getattr(ie, 'entry_model_title_label', None)
        if row_lbl is None:
            row_lbl = QLabel('识别模型：', model_panel)
            ie.entry_model_title_label = row_lbl
        row_lbl.setFont(px_font(13, True))
        row_lbl.setStyleSheet('color: #1e40af; background: transparent; border: none;')
        row_lbl.setFixedWidth(76)

        hint_lbl = getattr(ie, 'model_hint_label', None)
        if hint_lbl is None:
            hint_lbl = QLabel('', model_panel)
            hint_lbl.setObjectName('entryModelHintLabel')
            ie.model_hint_label = hint_lbl
        hint_lbl.setWordWrap(True)
        hint_lbl.setFont(px_font(12))
        hint_lbl.setStyleSheet('color: #334155; background: transparent; border: none;')

        # 单层 QGridLayout 直接管理三个子控件，杜绝嵌套子布局几何不同步
        mp_lay.removeWidget(row_lbl)
        mp_lay.removeWidget(combo)
        mp_lay.removeWidget(hint_lbl)
        mp_lay.addWidget(row_lbl, 0, 0)
        mp_lay.addWidget(combo, 0, 1)
        mp_lay.addWidget(hint_lbl, 1, 0, 1, 2)
        model_panel.setMinimumHeight(96)
        model_panel.setMaximumHeight(112)
        mp_lay.activate()

        # 初始索引跟随识别页当前选择，信号在设完初始值后再连接，避免误触发
        init_idx = self.recognition_page.algorithm_combobox.currentIndex()
        combo.blockSignals(True)
        combo.setCurrentIndex(init_idx)
        combo.blockSignals(False)

        # 大图预览框：忽略 pixmap 宽度提示，绝不被大图撑大撑乱布局
        ie.show_label.setMinimumHeight(180)
        ie.show_label.setMinimumWidth(0)
        ie.show_label.setMaximumWidth(16777215)
        ie.show_label.setScaledContents(False)
        ie.show_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ie.show_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        ie.show_label.setStyleSheet(
            'QLabel { border: 2px dashed #93c5fd; border-radius: 10px; background-color: #f8fbff; '
            'color: #64748b; font-size: 14px; font-weight: normal; padding: 6px; }'
        )
        ie.show_label.setText('📷 等待车辆图片输入\n可点击「选择图片」、拖拽图片到此处，或开启摄像头')

        # 方式一：图片采集
        ie.groupBox_3.setFont(px_font(12, True))
        ie.groupBox_3.setStyleSheet(sub_style)
        ie.groupBox_3.setMinimumHeight(76)
        ie.groupBox_3.setMaximumHeight(82)
        ie.groupBox_3.setTitle('方式一：上传图片自动识别')
        gb3_l = ie.groupBox_3.layout() or QHBoxLayout(ie.groupBox_3)
        gb3_l.setContentsMargins(10, 20, 10, 8)
        if gb3_l.indexOf(ie.layoutWidget2) < 0:
            gb3_l.addWidget(ie.layoutWidget2)
        ie.layoutWidget2.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        ie.horizontalLayout.setSpacing(8)
        ie.horizontalLayout.setContentsMargins(0, 0, 0, 0)
        ie.label_2.setText('本地图片')
        ie.label_2.setFont(px_font(12))
        ie.label_2.setMinimumWidth(50)
        ie.label_2.setMaximumWidth(58)
        ie.label_2.setStyleSheet('background: transparent; border: none;')
        ie.PicBtn.setText('选择图片')
        ie.PiclineEdit.setFont(px_font(12))
        ie.PiclineEdit.setReadOnly(True)
        ie.PiclineEdit.setPlaceholderText('未选择图片（也可直接拖入图片到上方预览框）')
        ie.PiclineEdit.setMinimumHeight(30)
        ie.PiclineEdit.setMaximumHeight(34)
        ie.PiclineEdit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # 方式二：摄像头采集（去掉原布局中把按钮拉得过散的固定 spacer，改为紧凑靠左排列）
        ie.groupBox_4.setFont(px_font(12, True))
        ie.groupBox_4.setStyleSheet(sub_style)
        ie.groupBox_4.setMinimumHeight(76)
        ie.groupBox_4.setMaximumHeight(82)
        ie.groupBox_4.setTitle('方式二：摄像头拍照识别')
        gb4_l = ie.groupBox_4.layout() or QHBoxLayout(ie.groupBox_4)
        gb4_l.setContentsMargins(10, 20, 10, 8)
        if gb4_l.indexOf(ie.layoutWidget3) < 0:
            gb4_l.addWidget(ie.layoutWidget3)
        ie.layoutWidget3.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        h2 = ie.horizontalLayout_2
        for b in (ie.cameraOpenBtn, ie.photoBtn, ie.cameraCloseBtn):
            h2.removeWidget(b)
        while h2.count() > 0:
            it = h2.takeAt(0)
            del it
        h2.setSpacing(10)
        h2.setContentsMargins(0, 0, 0, 0)
        for b in (ie.cameraOpenBtn, ie.photoBtn, ie.cameraCloseBtn):
            b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            h2.addWidget(b, 0)
        h2.addStretch(1)
        ie.cameraOpenBtn.setText('开启摄像头')
        ie.photoBtn.setText('拍照识别')
        ie.cameraCloseBtn.setText('关闭')

        # 按 stretch 顺序重新组织左卡片子项（兼容重复初始化）
        for w in (model_panel, ie.show_label, ie.groupBox_3, ie.groupBox_4):
            if left_g_l.indexOf(w) >= 0:
                left_g_l.removeWidget(w)
        left_g_l.addWidget(model_panel, 0)
        left_g_l.addWidget(ie.show_label, 1)
        left_g_l.addWidget(ie.groupBox_3, 0)
        left_g_l.addWidget(ie.groupBox_4, 0)

        # ===== 右卡片：车辆信息表单与矫正预览 =====
        ie.groupBox.setFont(px_font(15, True))
        ie.groupBox.setStyleSheet(group_style)
        ie.groupBox.setTitle('信息录入')
        ie.groupBox.setMinimumWidth(330)
        right_g_l = ie.groupBox.layout() or QVBoxLayout(ie.groupBox)
        right_g_l.setContentsMargins(12, 26, 12, 12)
        right_g_l.setSpacing(6)
        for w in (ie.label_5, ie.img_crop_label, ie.layoutWidget, ie.saveBtn):
            if right_g_l.indexOf(w) >= 0:
                right_g_l.removeWidget(w)
        # 移除旧保存按钮包装布局（含左右 stretch），统一用新按钮行
        old_btn_layout = getattr(ie, '_entry_btn_row_layout', None)
        if old_btn_layout is None:
            old_btn_layout = QHBoxLayout()
            ie._entry_btn_row_layout = old_btn_layout

        ie.label_5.setText('车牌识别图（矫正预览）')
        ie.label_5.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        ie.label_5.setFont(px_font(12, True))
        ie.label_5.setStyleSheet('color: #475569; background: transparent; border: none;')
        ie.label_5.setMinimumHeight(22)
        ie.label_5.setMaximumHeight(22)
        ie.label_5.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        ie.img_crop_label.setMinimumHeight(96)
        ie.img_crop_label.setMaximumHeight(136)
        ie.img_crop_label.setMinimumWidth(0)
        ie.img_crop_label.setScaledContents(False)
        ie.img_crop_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ie.img_crop_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        ie.img_crop_label.setText('🚗 识别后在此显示矫正后的车牌图')

        form_lay = ie.verticalLayout
        form_lay.setContentsMargins(0, 2, 0, 2)
        form_lay.setSpacing(8)
        label_font = px_font(14)
        input_font_px = px_font(13)
        input_qss = (
            'QLineEdit { background-color: #ffffff; color: #1e293b; border: 1px solid #cbd5e1; '
            'border-radius: 6px; padding: 0px 8px; min-height: 0px; }'
            'QLineEdit:hover { border-color: #93c5fd; }'
            'QLineEdit:focus { border-color: #2563eb; }'
        )
        date_qss = (
            'QDateEdit { background-color: #ffffff; color: #1e293b; border: 1px solid #cbd5e1; '
            'border-radius: 6px; padding: 0px 8px; min-height: 0px; }'
            'QDateEdit:hover { border-color: #93c5fd; }'
            'QDateEdit:focus { border-color: #2563eb; }'
            'QDateEdit::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 24px; border: none; background: transparent; }'
            'QDateEdit::down-arrow { image: url(' + arrow_png + '); width: 14px; height: 14px; }'
        )
        for row_idx in range(form_lay.count()):
            item = form_lay.itemAt(row_idx)
            hbox = item.layout() if item is not None else None
            if hbox is None or hbox.count() < 2:
                continue
            lbl = hbox.itemAt(0).widget()
            wgt = hbox.itemAt(1).widget()
            if lbl is not None:
                lbl.setFont(label_font)
                lbl.setFixedWidth(120)
                lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                lbl.setStyleSheet('background: transparent; border: none; color: #1e293b;')
            if wgt is not None:
                wgt.setFont(input_font_px)
                wgt.setMinimumWidth(100)
                wgt.setMinimumHeight(31)
                wgt.setMaximumHeight(34)
                wgt.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                from PyQt6.QtWidgets import QDateEdit as _QDE, QComboBox as _QCB
                if isinstance(wgt, _QDE):
                    wgt.setStyleSheet(date_qss)
                elif not isinstance(wgt, _QCB):
                    wgt.setStyleSheet(input_qss)
            hbox.setSpacing(8)
            hbox.setStretch(0, 0)
            hbox.setStretch(1, 1)
        ie.plateColorComboBox.setStyleSheet(
            'QComboBox { background-color: #ffffff; color: #1e293b; border: 1px solid #cbd5e1; '
            'border-radius: 6px; padding: 0px 26px 0px 10px; min-height: 0px; }'
            'QComboBox:hover { border-color: #93c5fd; }'
            'QComboBox:focus { border-color: #2563eb; }'
            'QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: center right; width: 24px; border: none; background: transparent; }'
            'QComboBox::down-arrow { image: url(' + arrow_png + '); width: 14px; height: 14px; }'
            'QComboBox QAbstractItemView { background-color: #ffffff; color: #1e293b; border: 1px solid #e2e8f0; '
            'selection-background-color: #2563eb; selection-color: #ffffff; outline: none; }'
        )
        ie.layoutWidget.setMinimumHeight(0)
        ie.layoutWidget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        while old_btn_layout.count() > 0:
            it = old_btn_layout.takeAt(0)
            del it
        ie.saveBtn.setText('保存')
        ie.saveBtn.setMinimumHeight(40)
        ie.saveBtn.setMaximumHeight(42)
        ie.saveBtn.setMinimumWidth(150)
        ie.saveBtn.setMaximumWidth(210)
        old_btn_layout.addStretch(1)
        old_btn_layout.addWidget(ie.saveBtn, 0)
        old_btn_layout.addStretch(1)

        right_g_l.addWidget(ie.label_5, 0)
        right_g_l.addSpacing(6)
        right_g_l.addWidget(ie.img_crop_label, 0)
        right_g_l.addSpacing(12)
        right_g_l.addWidget(ie.layoutWidget, 1)
        right_g_l.addLayout(old_btn_layout, 0)

        # 左右分栏重新组织（保证左采集右表单比例稳定）
        for w in (ie.groupBox_2, ie.groupBox):
            if f2_l.indexOf(w) >= 0:
                f2_l.removeWidget(w)
        f2_l.addWidget(ie.groupBox_2, 5)
        f2_l.addWidget(ie.groupBox, 4)

        # 模型切换双向同步信号
        combo.currentIndexChanged.connect(self._on_entry_algorithm_combo_changed)
        self.recognition_page.algorithm_combobox.currentIndexChanged.connect(self._on_rec_algorithm_combo_sync_entry)
        self._update_entry_model_hint(combo.currentIndex())

        # 监听两个预览框尺寸变化以自动等比重绘缓存图像
        self._entry_preview_cvimg = getattr(self, '_entry_preview_cvimg', None)
        self._entry_crop_cvimg = getattr(self, '_entry_crop_cvimg', None)
        ie.show_label.installEventFilter(self)
        ie.img_crop_label.installEventFilter(self)
        # 立即激活各层布局，保证即使窗口尚未 show 也能获得正确的控件几何尺寸
        for lay in (right_g_l, left_g_l, f2_l, f_l, ie_l):
            if lay is not None:
                lay.invalidate()
                lay.activate()
        mp_lay.setGeometry(model_panel.contentsRect())
        mp_lay.activate()

    def _entry_model_label_by_key(self, algo_key):
        for text, key, _ in self.ENTRY_MODEL_OPTIONS:
            if key == algo_key:
                return text
        return str(algo_key or '')

    def _update_entry_model_hint(self, index):
        ie = getattr(self, 'info_entry_page', None)
        if ie is None or not hasattr(ie, 'model_hint_label'):
            return
        idx = int(index)
        if 0 <= idx < len(self.ENTRY_MODEL_OPTIONS):
            ie.model_hint_label.setText(self.ENTRY_MODEL_OPTIONS[idx][2])

    def _on_rec_algorithm_combo_sync_entry(self, index):
        """识别页下拉框或性能面板模型按钮切换时，同步录入页模型下拉框显示（不重入识别）"""
        ie = getattr(self, 'info_entry_page', None)
        if ie is None or not hasattr(ie, 'algorithm_combobox'):
            return
        c = ie.algorithm_combobox
        if c.currentIndex() != index:
            c.blockSignals(True)
            c.setCurrentIndex(index)
            c.blockSignals(False)
        self._update_entry_model_hint(index)

    def _on_entry_algorithm_combo_changed(self, index):
        """录入页用户主动切换识别模型：与识别页同步，并在已有待识别图片时立即用新模型重识别"""
        ie = getattr(self, 'info_entry_page', None)
        if ie is None or not hasattr(ie, 'algorithm_combobox'):
            return
        rec_combo = self.recognition_page.algorithm_combobox
        if rec_combo.currentIndex() != index:
            rec_combo.setCurrentIndex(index)
        self._update_entry_model_hint(index)
        self.boxes = None
        self.last_quad = None
        path = getattr(self, '_entry_img_file_path', '') or ''
        if self.qls.currentIndex() == 1 and path and os.path.exists(path):
            self.entry_load_image_path(path, is_reinfer=True)

    @staticmethod
    def _entry_plate_input_qss(invalid=False):
        if invalid:
            return ('background-color: #fef2f2; color: #b91c1c; border: 1.5px solid #ef4444; '
                    'border-radius: 6px; padding: 0px 8px; min-height: 0px;')
        return ('background-color: #ffffff; color: #1e293b; border: 1px solid #cbd5e1; '
                'border-radius: 6px; padding: 0px 8px; min-height: 0px;')

    @staticmethod
    def _set_label_pixmap_fit(label, pixmap):
        """按 label 实际尺寸等比缩放显示图片（保持宽高比、不拉伸变形、不撑大布局）"""
        if pixmap is None or pixmap.isNull():
            return
        label.setScaledContents(False)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tw = max(40, label.width() - 8)
        th = max(40, label.height() - 8)
        scaled = pixmap.scaled(tw, th, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        label.setText('')
        label.setPixmap(scaled)

    def _render_entry_preview(self):
        ie = self.info_entry_page
        img = getattr(self, '_entry_preview_cvimg', None)
        if img is not None:
            self._set_label_pixmap_fit(ie.show_label, tools.cvimg_to_qpiximg(img))

    def _render_entry_crop(self):
        ie = self.info_entry_page
        img = getattr(self, '_entry_crop_cvimg', None)
        if img is not None:
            self._set_label_pixmap_fit(ie.img_crop_label, tools.cvimg_to_qpiximg(img))

    def _reset_entry_image_views(self):
        self._entry_preview_cvimg = None
        self._entry_crop_cvimg = None
        page = self.info_entry_page
        page.img_crop_label.clear()
        page.img_crop_label.setText('🚗 识别后在此显示矫正后的车牌图')
        page.show_label.setPixmap(QPixmap())
        page.show_label.setText('📷 等待车辆图片输入\n可点击「选择图片」、拖拽图片到此处，或开启摄像头')

    def eventFilter(self, obj, event):
        try:
            from PyQt6.QtCore import QEvent
            if event.type() == QEvent.Type.Resize:
                ie = getattr(self, 'info_entry_page', None)
                if ie is not None:
                    if obj is ie.show_label:
                        if getattr(self, '_entry_preview_cvimg', None) is not None:
                            self._render_entry_preview()
                    elif obj is ie.img_crop_label:
                        if getattr(self, '_entry_crop_cvimg', None) is not None:
                            self._render_entry_crop()
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def _on_settings_saved(self, old_settings, new_settings):
        self.access_control_enabled = new_settings['access_control_enabled']
        if hasattr(self.recognition_page, 'algorithm_combobox'):
            self.recognition_page.algorithm_combobox.setCurrentIndex(int(new_settings.get('default_algorithm_index', 3)))
        self.stats_page.refresh()
        # ESP32 串口参数保存后立即热重连，无需重启软件
        esp32 = getattr(self, 'esp32', None)
        if esp32 is not None:
            try:
                esp32.reconfigure(
                    port=new_settings.get('esp32_port', ''),
                    enabled=new_settings.get('esp32_enabled', True),
                )
                if esp32.online:
                    self.statusBar().showMessage(f'ESP32 道闸已连接: {esp32.port}', 8000)
                elif new_settings.get('esp32_enabled', True):
                    self.statusBar().showMessage('ESP32 道闸未连接，请检查 COM 口与 USB 连接', 8000)
            except Exception as e:
                logger.exception(f"ESP32 串口重连异常: {e}")

    def time_show_fun(self):
        pass

    def _on_space_data_changed(self):
        """车位可视化页手动模拟进出场/改容量后，同步刷新缓存表格、运营统计与设置页"""
        self._reload_data_caches()
        if hasattr(self, 'stats_page'):
            self.stats_page.refresh()
        if hasattr(self, 'settings_page'):
            self.settings_page.load_from_settings()

    def buttonIsClicked(self):
        sender_widget = self.sender()
        sender = sender_widget.objectName() if sender_widget is not None else ""
        dic = {
            "RecBtn": 0,
            "infoEntryBtn": 1,
            "dataManageBtn": 2,
            "recRecordBtn": 3,
            "statsBtn": 5,
            "settingsBtn": 6,
            "spaceBtn": 7,
        }
        index = dic.get(sender, 0)
        self.qls.setCurrentIndex(index)

        if sender != "RecBtn":
            self.clear_plate_correction_display()
            self.clear_access_control_display()
        self.clear_rec_show_info()
        self.recognition_page.PiclineEdit.clear()
        self.recognition_page.show_label.clear()

        if index == 0:
            self.pre_lisence = None
        # 录入页草稿（车牌、照片缓存、车主信息、日期）切页时保留，仅在保存成功后统一清空，
        # 杜绝“切回来看到旧车牌号但照片已被清掉”的不一致状态。

        self._reload_data_caches()
        if index == 5:
            self.stats_page.refresh(animate_mode='from_zero')
        elif index == 6:
            self.settings_page.load_from_settings()
        elif index == 7:
            self.space_page.refresh(preserve=True)

        if self.is_camera_open is True:
            self.video_stop()
        if sender_widget is not None and sender_widget in self._nav_button_list():
            self._current_nav_btn = sender_widget
        self._refresh_nav_styles(getattr(self, '_current_nav_btn', None) or sender_widget)

    def _nav_button_list(self):
        candidates = [getattr(self.ui, n, None) for n in ('RecBtn', 'infoEntryBtn', 'dataManageBtn', 'recRecordBtn')]
        candidates += [getattr(self, n, None) for n in ('space_btn', 'stats_btn', 'settings_btn')]
        return [b for b in candidates if b is not None]

    def _refresh_nav_styles(self, active_btn=None):
        if active_btn is not None and active_btn in self._nav_button_list():
            self._current_nav_btn = active_btn
        active = getattr(self, '_current_nav_btn', None)
        for b in self._nav_button_list():
            b.setStyleSheet(ui_modern.NAV_ITEM_ACTIVE if b is active else ui_modern.NAV_ITEM_BASE)
        try:
            import qt6_fluent_polish
            qt6_fluent_polish.update_nav_icons(self)
        except Exception:
            pass

    def btn_click(self, active_btn=None):
        sender = active_btn if isinstance(active_btn, QPushButton) else self.sender()
        if sender not in self._nav_button_list():
            sender = getattr(self, '_current_nav_btn', None) or self.ui.infoEntryBtn
        self._refresh_nav_styles(sender)

    def _update_top_space_pill(self):
        pill = getattr(self, 'top_space_pill', None)
        if pill is None:
            return
        try:
            summary = self.db.get_overall_space_summary()
            pill.setText(f'● 空闲车位 {summary["free_count"]} / {summary["total_capacity"]}')
        except Exception:
            pass

    def _setup_modern_ui_hooks(self):
        self._toast_mgr = ui_modern.ToastManager(self)
        self._cmd_palette = None
        sc = QShortcut(QKeySequence('Ctrl+K'), self)
        sc.activated.connect(self.open_command_palette)
        self._cmdk_shortcut = sc

        FileDropHandler(
            self.info_entry_page.show_label, ('.jpg', '.jpeg', '.png', '.bmp'),
            self.entry_load_image_path
        )
        FileDropHandler(
            self.recognition_page.show_label, ('.jpg', '.jpeg', '.png', '.bmp'),
            self.rec_load_image_path
        )
        self.info_entry_page.show_label.setToolTip('支持点击按钮选择图片，或将图片文件直接拖入此处自动识别')
        self.recognition_page.show_label.setToolTip('支持点击按钮选择图片，或将图片文件直接拖入此处自动识别')

        self.settings_page.on_demo_cleaned = self._on_space_data_changed
        self._update_top_space_pill()
        try:
            import qt6_fluent_polish
            qt6_fluent_polish.apply_qt6_fluent_polish(self)
        except Exception as _polish_err:
            print('Fluent polish skipped:', _polish_err)
        self.statusBar().showMessage('提示：Ctrl+K 快速搜索页面/车牌/车位；支持将车辆图片直接拖入录入页或识别页', 10000)

        # P4 演示护航模拟器 + 识别页深度学习性能面板（放在 Fluent polish 之后以免样式被覆盖）
        self.demo_sim_ctrl = None
        self._rec_perf_enhancer = None
        try:
            from ui_p4 import DemoSimController, DemoSimBar, RecPagePerfEnhancer
            self.demo_sim_ctrl = DemoSimController(self)
            sp_root = self.space_page.layout()
            if sp_root is not None:
                self.space_demo_bar = DemoSimBar(self.demo_sim_ctrl, self.space_page)
                sp_root.insertWidget(1, self.space_demo_bar)
            st_root = self.stats_page.layout()
            if st_root is not None:
                self.stats_demo_bar = DemoSimBar(self.demo_sim_ctrl, self.stats_page)
                st_root.insertWidget(2, self.stats_demo_bar)
            self.demo_sim_ctrl.data_changed.connect(self._on_demo_sim_message)
            self._rec_perf_enhancer = RecPagePerfEnhancer(self.recognition_page, self)
            self.recognition_page.algorithm_combobox.currentIndexChanged.connect(
                lambda _idx: QTimer.singleShot(0, self._rec_perf_enhancer.relayout_inner)
            )
        except Exception as _p4_err:
            print('P4 enhancements skipped:', _p4_err)

        # P3 停车小助手（悬浮球 + 本地问答 + 语音 + 2D 路线导览）
        try:
            from assistant.widget import AssistantWidget
            self.assistant_widget = AssistantWidget(self, db=self.db, settings_mgr=getattr(self, 'settings_mgr', None))
        except Exception as _asst_err:
            self.assistant_widget = None
            print('Assistant widget skipped:', _asst_err)

        # 全局 UI 动效：原生按钮悬停颜色渐变/按压回弹、卡片悬停浮起、页面切换淡入
        try:
            from ui_animations import install_global_motion
            self._global_motion = install_global_motion(self)
        except Exception as _anim_err:
            self._global_motion = None
            print('Global motion install skipped:', _anim_err)

    def _on_demo_sim_message(self, msg):
        try:
            show_toast(self, msg, level='info', title='演示护航', duration_ms=3500)
        except Exception:
            pass
        self.statusBar().showMessage(msg, 8000)

    def open_command_palette(self, initial_query=''):
        dlg = CommandPalette(self)
        if initial_query:
            dlg.search_edit.setText(initial_query)
        if QApplication.instance().platformName() != 'offscreen':
            dlg.exec()
        return dlg

    def _show_table_context_menu(self, table, pos):
        menu = QMenu(self)
        act_reset = menu.addAction('恢复默认列宽与列顺序')
        act_select_all = menu.addAction('全选当前表格行')
        chosen = menu.exec(table.viewport().mapToGlobal(pos))
        if chosen is act_reset:
            self._reset_table_header_state(table)
        elif chosen is act_select_all:
            table.selectAll()

    def _reset_table_header_state(self, table):
        state = self._dm_hdr_state if table is self.data_manage_page.tableWidget else self._rec_hdr_state
        table.horizontalHeader().restoreState(state)

    def apply_rec_date_filter(self):
        d1 = self.rec_date_start.date()
        d2 = self.rec_date_end.date()
        if d1 > d2:
            show_toast(self, '起始日期不能晚于结束日期，请重新选择。', level='warning', title='日期范围有误')
            return
        self.rec_date_filter_active = True
        self.record_search()

    def reset_rec_date_filter(self):
        self.rec_date_filter_active = False
        self.show_all_rec_dada()

    def Records_tabel_info_show(self, pd_dada):
        """填充出入记录表：第0列显示连续序号（真实记录ID存UserRole），颜色与时间可编辑"""
        table = self.rec_record_page.tableWidget
        table.blockSignals(True)
        try:
            table.setColumnCount(len(RECORD_COLUMNS))
            table.setHorizontalHeaderLabels(RECORD_COLUMNS)
            for col_idx in range(len(RECORD_COLUMNS)):
                table.setColumnHidden(col_idx, False)
            table.setRowCount(0)
            table.clearContents()

            for seq, (_, row) in enumerate(pd_dada.iterrows(), start=1):
                row_count = table.rowCount()
                table.insertRow(row_count)
                real_id = int(row['序号'])

                item_seq = QTableWidgetItem(str(seq))
                item_seq.setData(Qt.ItemDataRole.UserRole, real_id)
                item_seq.setFlags(READONLY_FLAGS)

                item_plate = QTableWidgetItem(str(row.get('车辆牌照', '') or ''))
                item_plate.setFlags(READONLY_FLAGS)

                plate_color = row.get('车牌颜色', '未知') or '未知'
                item_color = QTableWidgetItem(str(plate_color))
                item_color.setFlags(EDITABLE_FLAGS)

                item_entry = QTableWidgetItem(str(row.get('进入时间', '') or ''))
                item_entry.setFlags(EDITABLE_FLAGS)

                exit_raw = row.get('外出时间', '')
                is_open = exit_raw is None or (isinstance(exit_raw, float) and pd.isna(exit_raw)) or str(exit_raw).strip() in ('', 'None', 'nan')
                item_exit = QTableWidgetItem('在场中' if is_open else str(exit_raw))
                item_exit.setFlags(EDITABLE_FLAGS)
                if is_open:
                    item_exit.setToolTip('该车尚未出场；可双击填入外出时间（格式 YYYY-MM-DD HH:MM:SS），保存后计费')

                item_type = QTableWidgetItem(str(row.get('车辆类型', '') or ''))
                item_type.setFlags(EDITABLE_FLAGS)

                item_space = QTableWidgetItem(str(row.get('车位号', '') or ''))
                item_space.setFlags(READONLY_FLAGS)
                item_space.setToolTip('入场时系统自动分配的车位号；出场后自动释放')

                dur_val = row.get('停车时长(分)', '')
                fee_val = row.get('费用', '')
                item_dur = QTableWidgetItem('' if pd.isna(dur_val) else str(dur_val))
                item_fee = QTableWidgetItem('' if pd.isna(fee_val) else str(fee_val))
                for it in (item_dur, item_fee):
                    it.setFlags(READONLY_FLAGS)
                    it.setToolTip('由进入时间和外出时间自动计算，修改时间并保存后自动更新')

                items = [item_seq, item_plate, item_color, item_entry, item_exit, item_type, item_space, item_dur, item_fee]
                cell_font = QFont('Microsoft YaHei UI')
                cell_font.setPixelSize(13)
                for col_idx, it in enumerate(items):
                    it.setFont(cell_font)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
                    if col_idx == RC_COLOR:
                        bg, fg = PLATE_BADGE_COLORS.get(str(plate_color), PLATE_BADGE_COLORS['未知'])
                        it.setBackground(QColor(bg))
                        it.setForeground(QColor(fg))
                    elif col_idx == RC_EXIT:
                        if is_open:
                            it.setBackground(QColor('#eff6ff'))
                            it.setForeground(QColor('#1d4ed8'))
                    table.setItem(row_count, col_idx, it)
        finally:
            table.blockSignals(False)
        self._apply_table_column_layout(table, RECORD_COLUMNS, [52, 108, 68, 158, 158, 92, 104, 108, 78])

    def data_tabel_info_show(self, pd_data):
        """填充车辆登记表：连续序号+UserRole存真实ID，颜色/日期/业主信息均可编辑保存"""
        table = self.data_manage_page.tableWidget
        table.blockSignals(True)
        try:
            table.setColumnCount(len(REGISTERED_TABLE_HEADERS))
            table.setHorizontalHeaderLabels(REGISTERED_TABLE_HEADERS)
            for col_idx in range(len(REGISTERED_TABLE_HEADERS)):
                table.setColumnHidden(col_idx, False)
            table.setRowCount(0)
            table.clearContents()
            table.setIconSize(QSize(64, 64))

            for seq, (_, row) in enumerate(pd_data.iterrows(), start=1):
                row_count = table.rowCount()
                table.insertRow(row_count)
                real_id = int(row['序号'])

                item_seq = QTableWidgetItem(str(seq))
                item_seq.setData(Qt.ItemDataRole.UserRole, real_id)
                item_seq.setFlags(READONLY_FLAGS)

                item_plate = QTableWidgetItem(str(row.get('车辆牌照', '') or ''))
                item_plate.setFlags(READONLY_FLAGS)

                plate_color = row.get('车牌颜色', '未知') or '未知'
                item_color = QTableWidgetItem(str(plate_color))
                item_color.setFlags(EDITABLE_FLAGS)
                item_color.setToolTip(f'可选：{"、".join(PLATE_COLOR_OPTIONS)}')

                photo_path = str(row.get('照片路径', '') or '')
                item_pic = QTableWidgetItem('无照片' if not photo_path else '')
                item_pic.setData(Qt.ItemDataRole.UserRole, photo_path)
                if photo_path and os.path.exists(photo_path):
                    item_pic.setIcon(QIcon(photo_path))
                    item_pic.setToolTip(photo_path)
                else:
                    item_pic.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
                    item_pic.setToolTip('未上传照片（录入时照片为选填）')
                item_pic.setFlags(READONLY_FLAGS)

                def _edit_item(val, tip=''):
                    it = QTableWidgetItem('' if val is None else str(val))
                    it.setFlags(EDITABLE_FLAGS)
                    if tip:
                        it.setToolTip(tip)
                    return it

                item_start = _edit_item(row.get('登记日期', ''), '格式：YYYY-MM-DD')
                item_end = _edit_item(row.get('截止日期', ''), '格式：YYYY-MM-DD，需晚于登记日期')
                item_fixed = _edit_item(row.get('固定车位', ''), '月租固定车位号（如 B1-A-001），留空不绑定；固定车位不会被其他车辆抢占')
                item_owner = _edit_item(row.get('业主姓名', ''))
                item_phone = _edit_item(row.get('业主电话', ''))
                item_addr = _edit_item(row.get('业主地址', ''))

                item_upd = QTableWidgetItem(str(row.get('修改时间', '') or ''))
                item_upd.setFlags(READONLY_FLAGS)

                items = [item_seq, item_plate, item_color, item_pic, item_start, item_end,
                         item_fixed, item_owner, item_phone, item_addr, item_upd]
                cell_font = QFont('Microsoft YaHei UI')
                cell_font.setPixelSize(13)
                for col_idx, it in enumerate(items):
                    it.setFont(cell_font)
                    if col_idx != DM_PHOTO or item_pic.text():
                        it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
                    if col_idx == DM_COLOR:
                        bg, fg = PLATE_BADGE_COLORS.get(str(plate_color), PLATE_BADGE_COLORS['未知'])
                        it.setBackground(QColor(bg))
                        it.setForeground(QColor(fg))
                    table.setItem(row_count, col_idx, it)
        finally:
            table.blockSignals(False)
        self._apply_table_column_layout(table, REGISTERED_TABLE_HEADERS, [40, 90, 60, 66, 105, 105, 92, 58, 114, 78, 146])


    def entry_open_img(self):
        file_path, _ = QFileDialog.getOpenFileName(None, '打开图片', './', "Image files (*.jpg *.jpeg *.png *.bmp)")
        if file_path:
            self.entry_load_image_path(file_path)

    def entry_load_image_path(self, file_path, is_reinfer=False):
        if not is_reinfer and self.is_camera_open is True:
            self.video_stop()
        self.org_path = file_path
        img = tools.img_cvread(file_path)
        if img is None:
            show_toast(self, '无法读取该图片，请换一张试试！', level='warning', title='图片读取失败')
            return False
        self.cv_img = img
        self.org_photo_img = img.copy()
        self._entry_img_file_path = file_path
        # 选图后立即显示原图预览，无需等待后台推理完成
        self._entry_preview_cvimg = img.copy()
        self._entry_crop_cvimg = None
        self.info_entry_page.PiclineEdit.setText(file_path)
        self.info_entry_page.PiclineEdit.setCursorPosition(0)
        self.info_entry_page.img_crop_label.clear()
        self.info_entry_page.img_crop_label.setText('识别中，矫正图即将显示…')
        self._render_entry_preview()

        algo = self.get_selected_algorithm()
        ok = self.infer_manager.submit(img, algo, source='entry', is_entry=True, file_path=file_path, force=True)
        if not ok:
            self.info_entry_page.img_crop_label.setText('推理正忙，请稍后重试')
            show_toast(self, '识别服务正忙，请稍候再试一次。', level='warning', title='请稍候')
            return False
        self.statusBar().showMessage(f'正在使用 [{self._entry_model_label_by_key(algo)}] 识别图片：{os.path.basename(file_path)}', 6000)
        if is_reinfer:
            show_toast(self, f'已切换至「{self._entry_model_label_by_key(algo)}」，正在重新识别当前图片…', level='info', title='切换识别模型')
        return True

    def set_plate_color_combobox(self, detected_color):
        """
        根据检测到的车牌颜色设置下拉框的值
        :param detected_color: 检测到的车牌颜色
        """
        # 颜色映射，将检测到的颜色映射到下拉框选项
        color_mapping = {
            '蓝色': '蓝色',
            '黄色': '黄色', 
            '绿色': '绿色',
            '白色': '白色',
            '黑色': '黑色',
            # 处理可能的其他颜色名称
            'blue': '蓝色',
            'yellow': '黄色',
            'green': '绿色',
            'white': '白色',
            'black': '黑色'
        }
        
        # 获取映射后的颜色
        mapped_color = color_mapping.get(detected_color, '蓝色')  # 默认为蓝色
        
        # 在下拉框中查找并设置对应的颜色
        index = self.info_entry_page.plateColorComboBox.findText(mapped_color)
        if index >= 0:
            self.info_entry_page.plateColorComboBox.setCurrentIndex(index)
        else:
            # 如果没找到，默认设置为蓝色
            self.info_entry_page.plateColorComboBox.setCurrentIndex(0)

    def camera_show(self):
        self.is_camera_open = True
        self.cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        # 优化摄像头设置以减少延迟
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        self.video_start()

    def video_start(self):
        # 定时器开启，每隔一段时间，读取一帧
        self.timer_camera.start(30)
        self.timer_camera.timeout.connect(self.open_frame)

    def _draw_live_overlay(self, frame):
        """实时预览叠加框：选 OBB 算法时画旋转四边框，其它算法保持原水平框"""
        if self.get_selected_algorithm() == 'YOLO-OBB+LPRNet':
            q = getattr(self, 'last_quad', None)
            if q is not None:
                label = str(self.res) if getattr(self, 'res', None) else ""
                return tools.draw_obb_plate(frame, q, label=label)
            return frame

        preview_img = frame
        if getattr(self, 'boxes', None) is not None and getattr(self, 'res', None):
            preview_img = frame.copy()
            b = self.boxes
            cv2.rectangle(preview_img, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 255, 0), 2)
        return preview_img

    def open_frame(self):
        """统一视频/录入摄像头取帧循环：主线程只负责显示，模型推理交给后台线程"""
        if self.cap is None:
            return
        ret, frame = self.cap.read()
        if not ret:
            self.video_stop()
            return
        self.cv_img = frame

        current_index = self.qls.currentIndex()
        # 录入页相机在预览上直接绘制最近识别到的框，识别页视频同样如此
        preview_img = self._draw_live_overlay(frame)

        img_width, img_height = self.get_resize_size(preview_img)
        resize_cvimg = cv2.resize(preview_img, (img_width, img_height))
        pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
        if current_index == 0:
            self.recognition_page.show_label.setPixmap(pix_img)
            self.recognition_page.show_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            self.info_entry_page.show_label.setPixmap(pix_img)
            self.info_entry_page.show_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        if current_index == 0:
            algorithm = self.get_selected_algorithm()
            is_entry = self.recognition_page.entry_radioButton.isChecked()
            self.infer_manager.submit(frame, algorithm, source='video', is_entry=is_entry)
        elif current_index == 1:
            self.infer_manager.submit(frame, self.get_selected_algorithm(), source='entry_camera', is_entry=True)

    def photo_img(self):
        """录入页拍照识别：取当前帧按当前所选模型提交后台完整识别，异步自动回填车牌号/颜色/矫正图。
        不再复用上一帧缓存 boxes，也不会把整张未识别原图误塞进车牌小图框。
        """
        if not self.is_camera_open:
            show_toast(self, '请先点击「开启摄像头」，待画面出现后再点击拍照识别。', level='warning', title='摄像头未开启')
            return
        if self.cv_img is None:
            show_toast(self, '摄像头尚未采集到画面，请稍候再拍照！', level='warning', title='无摄像头画面')
            return
        frame = self.cv_img.copy()
        self.org_photo_img = frame.copy()
        self._entry_preview_cvimg = frame.copy()
        self._entry_crop_cvimg = None
        self._entry_img_file_path = ''
        self.info_entry_page.PiclineEdit.clear()
        self.info_entry_page.img_crop_label.clear()
        self.info_entry_page.img_crop_label.setText('正在拍照识别…')
        self._render_entry_preview()

        algo = self.get_selected_algorithm()
        self.infer_manager.submit(frame, algo, source='entry', is_entry=True, file_path='', force=True)
        self.statusBar().showMessage(f'正在使用 [{self._entry_model_label_by_key(algo)}] 识别拍照画面…', 5000)

    def video_stop(self):
        """
        关闭摄像头或者视频
        :return:
        """
        self.is_camera_open = False
        if self.cap is not None:
            self.cap.release()
        self.timer_camera.stop()
        self.rec_time_camera.stop()
        self.rec_info_timer.stop()

        # 清空label
        self.info_entry_page.show_label.clear()
        self.recognition_page.show_label.clear()

        self.clear_rec_show_info()


    @staticmethod
    def _qdate_edit_text(widget):
        """QDateEdit 优先用 date().toString 获取标准 YYYY-MM-DD，避免显示格式差异"""
        try:
            return widget.date().toString('yyyy-MM-dd')
        except Exception:
            return widget.text().strip()

    def save_data(self):
        """保存车辆登记信息：照片选填、车牌格式校验、读取下拉框颜色、重复车牌确认后覆盖更新"""
        page = self.info_entry_page
        lisence = ''.join(page.lineEdit_2.text().split()).upper()
        start_date = self._qdate_edit_text(page.startdateEdit)
        end_date = self._qdate_edit_text(page.enddateEdit)
        plate_color_selected = page.plateColorComboBox.currentText().strip()
        owner_name = page.ownerNameEdit.text().strip() if hasattr(page, 'ownerNameEdit') else ''
        owner_phone = page.ownerPhoneEdit.text().strip() if hasattr(page, 'ownerPhoneEdit') else ''
        owner_address = page.ownerAddressEdit.text().strip() if hasattr(page, 'ownerAddressEdit') else ''
        fixed_space_no = page.fixedSpaceEdit.text().strip().upper() if hasattr(page, 'fixedSpaceEdit') else ''

        if not lisence:
            page.lineEdit_2.setStyleSheet(self._entry_plate_input_qss(invalid=True))
            QMessageBox.warning(self, '录入失败', '车牌号不能为空，请填写或先识别车牌！')
            return
        if not validate_plate(lisence):
            page.lineEdit_2.setStyleSheet(self._entry_plate_input_qss(invalid=True))
            QMessageBox.warning(self, '车牌格式不正确', f'车牌「{lisence}」不合法：{plate_reason(lisence)}\n请核对后重新输入。')
            return
        page.lineEdit_2.setStyleSheet(self._entry_plate_input_qss(invalid=False))

        date1 = datetime.datetime.strptime(start_date, '%Y-%m-%d').date()
        date2 = datetime.datetime.strptime(end_date, '%Y-%m-%d').date()
        if date2 <= date1:
            QMessageBox.warning(self, '日期有误', f'截止日期（{end_date}）必须晚于登记日期（{start_date}）！')
            return

        # 先在内存编码照片（若有），确保编码成功后再动数据库，避免留下半截文件
        photo_bytes = None
        if self.org_photo_img is not None:
            ok, buf = cv2.imencode('.jpg', self.org_photo_img)
            if not ok:
                QMessageBox.warning(self, '照片保存失败', '照片编码失败，请重新拍摄或选择图片。')
                return
            photo_bytes = buf.tobytes()

        existing = self.db.get_registered(lisence)
        if existing:
            reply = QMessageBox.question(
                self, '车牌已存在',
                f'车牌 {lisence} 已在白名单中（当前有效期至 {existing.get("expire_date") or "未填写"}）。\n'
                f'是否用当前填写的颜色、日期、车主信息{"和新照片" if photo_bytes is not None else ""}覆盖更新原资料？'
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        photo_path = existing.get('photo_path', '') if existing else ''
        if photo_bytes is not None:
            photo_path = os.path.join(Config.img_path, f'{lisence}.jpg').replace('\\', '/')

        fields = {
            '车牌颜色': plate_color_selected,
            '登记日期': start_date,
            '截止日期': end_date,
            '固定车位': fixed_space_no,
            '业主姓名': owner_name,
            '业主电话': owner_phone,
            '业主地址': owner_address,
            '照片路径': photo_path,
        }
        try:
            if existing:
                self.db.update_registered(lisence, fields)
                action_text = '更新'
            else:
                self.db.add_registered(
                    plate_number=lisence, plate_color=plate_color_selected,
                    photo_path=photo_path, register_date=start_date, expire_date=end_date,
                    owner_name=owner_name, owner_phone=owner_phone, owner_address=owner_address,
                    fixed_space_no=fixed_space_no,
                )
                action_text = '登记'
        except ValueError as e:
            QMessageBox.warning(self, '保存失败', str(e))
            return
        except Exception as e:
            logger.exception(f"保存登记信息失败: {e}")
            QMessageBox.critical(self, '保存失败', f'写入数据库失败：{e}')
            return

        photo_saved_note = ''
        if photo_bytes is not None:
            try:
                os.makedirs(Config.img_path, exist_ok=True)
                with open(photo_path, 'wb') as fp:
                    fp.write(photo_bytes)
            except OSError as e:
                logger.exception(f'保存登记照片失败: {e}')
                photo_saved_note = '\n（注意：数据库已保存，但照片文件写入磁盘失败，请检查目录权限）'

        self._reload_data_caches()
        self.clear_entry_show_info()
        self.statusBar().showMessage(f'{lisence} {action_text}成功（{plate_color_selected}）', 5000)
        show_toast(self, f'{lisence} 车辆信息{action_text}成功！颜色：{plate_color_selected}，有效期：{start_date} 至 {end_date}{photo_saved_note}', level='success' if not photo_saved_note else 'warning', title='保存成功', duration_ms=4500)


    def get_resize_size(self, img):
        _img = img.copy()
        img_height, img_width, depth = _img.shape
        ratio = img_width / img_height
        if ratio >= self.show_width / self.show_height:
            self.img_width = self.show_width
            self.img_height = int(self.img_width / ratio)
        else:
            self.img_height = self.show_height
            self.img_width = int(self.img_height * ratio)
        return self.img_width, self.img_height

    def is_register(self, name):
        """判断车辆是否已登记（直接查询 SQLite）"""
        try:
            rec = self.db.get_registered(str(name).strip())
            if rec is None:
                return False, None
            df = self.db.to_legacy_dataframe([rec], 'registered')
            # 兼容旧代码读取 '截止日期' 列
            return True, df
        except Exception as e:
            logger.exception(f"is_register 查询异常: {e}")
            return False, None

    def get_entry_out_time(self, lisense):
        """
        查找车辆的最近一次进入记录（没有对应外出记录的）
        :param lisense:
        :return:
        """
        try:
            # 确保记录数据存在
            if not hasattr(self, 'recognition_rec_csv_data') or self.recognition_rec_csv_data is None:
                print("车辆记录数据为空或不存在")
                return False, None

            # 检查数据库是否为空
            if len(self.recognition_rec_csv_data) == 0:
                print("车辆记录数据为空")
                return False, None

            # 检查是否有车辆牌照列
            if '车辆牌照' not in self.recognition_rec_csv_data.columns:
                print("记录数据中没有车辆牌照列")
                return False, None

            # 使用更安全的查询方式，查找最近的进入记录（外出时间为空）
            try:
                # 转换为字符串进行比较，避免类型不匹配
                lisense_str = str(lisense).strip()

                # 查找所有匹配的车牌记录
                matching_records = []
                for index, row in self.recognition_rec_csv_data.iterrows():
                    if str(row['车辆牌照']).strip() == lisense_str:
                        matching_records.append((index, row))

                if not matching_records:
                    print(f"未找到车牌 {lisense_str} 的任何记录")
                    return False, None

                # 查找最近的进入记录（外出时间为空或NaN）
                latest_entry_record = None
                latest_entry_time = None

                for index, row in matching_records:
                    # 检查是否是进入记录（有进入时间，外出时间为空）
                    entry_time = row.get('进入时间', '')
                    out_time = row.get('外出时间', '')

                    # 判断是否为有效的进入记录
                    if (entry_time and str(entry_time).strip() and
                        (not out_time or str(out_time).strip() == '' or str(out_time).strip().lower() == 'nan')):

                        try:
                            # 解析进入时间
                            entry_time_clean = ' '.join(str(entry_time).strip().split())
                            entry_datetime = datetime.datetime.strptime(entry_time_clean, "%Y-%m-%d %H:%M:%S")

                            # 找到最近的进入记录
                            if latest_entry_time is None or entry_datetime > latest_entry_time:
                                latest_entry_time = entry_datetime
                                latest_entry_record = (index, row)
                        except Exception as time_parse_e:
                            print(f"解析进入时间失败: {time_parse_e}, entry_time={entry_time}")
                            continue

                if latest_entry_record is None:
                    print(f"未找到车牌 {lisense_str} 的有效进入记录（可能都已外出）")
                    return False, None

                # 返回最近的进入记录
                index, row = latest_entry_record
                result_df = self.recognition_rec_csv_data.iloc[[index]]

                return True, result_df

            except Exception as inner_e:
                print(f"记录数据查询内部异常: {inner_e}")
                return False, None

        except Exception as e:
            print(f"get_entry_out_time函数异常: {e}")
            return False, None


    def get_stop_hours(self, entry_time, out_time):
        """
        给定两个时间字符串，格式2023-4-3 12:30:30，返回时间差：小时与分种
        :param entry_time:
        :param out_time:
        :return:
        """
        try:
            # 清理时间字符串，处理多余的空格
            entry_time_clean = ' '.join(entry_time.strip().split())
            out_time_clean = ' '.join(out_time.strip().split())

            st_time = datetime.datetime.strptime(entry_time_clean, "%Y-%m-%d %H:%M:%S")
            end_time = datetime.datetime.strptime(out_time_clean, "%Y-%m-%d %H:%M:%S")

            delta_time = end_time - st_time

            # 检查时间差是否合理（不能是负数，也不能超过30天）
            if delta_time.total_seconds() < 0:
                print(f"警告：时间计算错误，外出时间早于进入时间")
                return 0, 0

            if delta_time.days > 30:
                print(f"警告：停车时间过长（{delta_time.days}天），可能数据有误")
                return 0, 0

            all_seconds = delta_time.total_seconds()
            float_hours = all_seconds / 3600
            int_hour = int(float_hours)
            minutes = int((float_hours - int_hour) * 60)

            return int_hour, minutes
        except Exception as e:
            print(f"时间计算错误: {e}, entry_time={entry_time}, out_time={out_time}")
            return 0, 0

    def get_rest_days(self, out_time, entry_time):
        """
        计算已登记车辆的剩余天数
        给定两个时间字符串，格式2023-4-3，返回天数
        :param entry_time: 车辆进入时间
        :param out_time: 车辆过期日期
        :return:
        """
        st_time = datetime.datetime.strptime(entry_time, "%Y-%m-%d")
        end_time = datetime.datetime.strptime(out_time, "%Y-%m-%d")
        delta_time = end_time - st_time
        days = delta_time.days
        if days <= 0:
            days = 0
        return days

    def display_plate_correction(self, boxes, corrected_plate, plate_number, plate_color=None, original_plate=None, comparison_image=None):
        """
        显示车牌矫正对比 - 持续显示直到用户进入下一步操作
        :param boxes: 车牌边界框
        :param corrected_plate: 矫正后的车牌图像
        :param plate_number: 识别的车牌号
        :param plate_color: 车牌颜色
        :param original_plate: 原始车牌图像
        :param comparison_image: 对比图像
        """
        # 确保控件存在
        if not hasattr(self.recognition_page, 'comparison_label'):
            print("车牌矫正显示控件不存在")
            return

        # 强制显示车牌矫正区域
        self.recognition_page.plate_correction_group.show()
        self.recognition_page.comparison_label.show()
        self.recognition_page.plate_number_label.show()

        # 显示增强前后对比图像
        if comparison_image is not None and comparison_image.size > 0:
            try:
                # 调整对比图像大小以适应显示区域 (420x60)
                comparison_resized = cv2.resize(comparison_image, (420, 60))
                comparison_pixmap = tools.cvimg_to_qpiximg(comparison_resized)
                self.recognition_page.comparison_label.setPixmap(comparison_pixmap)
                self.recognition_page.comparison_label.setScaledContents(True)
            except Exception as e:
                self.recognition_page.comparison_label.setText("增强前后对比")
        elif original_plate is not None and corrected_plate is not None:
            # 如果没有现成的对比图像，创建一个
            try:
                comparison_img = self.create_comparison_image(original_plate, corrected_plate)
                comparison_resized = cv2.resize(comparison_img, (420, 60))
                comparison_pixmap = tools.cvimg_to_qpiximg(comparison_resized)
                self.recognition_page.comparison_label.setPixmap(comparison_pixmap)
                self.recognition_page.comparison_label.setScaledContents(True)
            except Exception as e:
                self.recognition_page.comparison_label.setText("增强前后对比")
        elif boxes is not None and len(boxes) >= 4 and corrected_plate is not None:
            # 从原图中提取原始车牌并创建对比
            try:
                x1, y1, x2, y2 = int(boxes[0]), int(boxes[1]), int(boxes[2]), int(boxes[3])
                if hasattr(self, 'cv_img') and self.cv_img is not None:
                    h, w = self.cv_img.shape[:2]
                    x1 = max(0, min(x1, w-1))
                    y1 = max(0, min(y1, h-1))
                    x2 = max(x1+1, min(x2, w))
                    y2 = max(y1+1, min(y2, h))

                    original_plate_roi = self.cv_img[y1:y2, x1:x2]
                    if original_plate_roi.size > 0:
                        comparison_img = self.create_comparison_image(original_plate_roi, corrected_plate)
                        comparison_resized = cv2.resize(comparison_img, (420, 60))
                        comparison_pixmap = tools.cvimg_to_qpiximg(comparison_resized)
                        self.recognition_page.comparison_label.setPixmap(comparison_pixmap)
                        self.recognition_page.comparison_label.setScaledContents(True)
                    else:
                        self.recognition_page.comparison_label.setText("增强前后对比")
                else:
                    self.recognition_page.comparison_label.setText("增强前后对比")
            except Exception as e:
                self.recognition_page.comparison_label.setText("增强前后对比")
        else:
            self.recognition_page.comparison_label.setText("增强前后对比")
        
        # 车牌号和颜色显示已移至右侧识别结果区域，这里不再需要设置

    def delayed_display_plate_correction(self):
        """
        延迟显示车牌矫正对比，避免被其他代码覆盖
        """
        if hasattr(self, 'delayed_plate_correction_data'):
            # 支持多种数据格式
            if len(self.delayed_plate_correction_data) == 6:
                boxes, corrected_plate, plate_number, plate_color, original_plate, comparison_image = self.delayed_plate_correction_data
            elif len(self.delayed_plate_correction_data) == 4:
                boxes, corrected_plate, plate_number, plate_color = self.delayed_plate_correction_data
                original_plate, comparison_image = None, None
            else:
                boxes, corrected_plate, plate_number = self.delayed_plate_correction_data
                plate_color, original_plate, comparison_image = None, None, None
            
            # 强制显示车牌矫正区域
            if hasattr(self.recognition_page, 'plate_correction_group'):
                self.recognition_page.plate_correction_group.show()
                self.recognition_page.plate_correction_group.raise_()  # 置顶显示
                
            # 直接设置显示内容，不调用display_plate_correction避免递归
            if hasattr(self.recognition_page, 'comparison_label'):
                self.recognition_page.comparison_label.show()
                
                # 车牌号显示已移至右侧识别结果区域

                # 设置车牌颜色显示 - 以右侧检测结果为准
                # 直接从右侧显示区域获取当前显示的颜色
                right_side_color = None
                if hasattr(self.recognition_page, 'vehicle_color_label'):
                    right_text = self.recognition_page.vehicle_color_label.text()
                    if "车牌颜色:" in right_text:
                        right_side_color = right_text.replace("车牌颜色:", "").strip()
                        if right_side_color == "--":
                            right_side_color = None
                
                # 优先使用右侧当前显示的颜色
                final_color = right_side_color
                
                # 如果右侧没有颜色，使用存储的颜色
                if not final_color:
                    final_color = getattr(self, 'current_detected_color', None)
                
                # 如果还没有，使用当前检测到的颜色
                if not final_color:
                    final_color = plate_color
                
                # 如果都没有，才使用推断
                if not final_color or final_color == '未知':
                    final_color = self.infer_plate_color_from_number(plate_number)
                
                # 车牌颜色显示已移至右侧识别结果区域
                    
                # 显示增强前后对比图像
                if comparison_image is not None and comparison_image.size > 0:
                    try:
                        # 调整对比图像大小以适应显示区域 (420x60)
                        comparison_resized = cv2.resize(comparison_image, (420, 60))
                        comparison_pixmap = tools.cvimg_to_qpiximg(comparison_resized)
                        self.recognition_page.comparison_label.setPixmap(comparison_pixmap)
                        self.recognition_page.comparison_label.setScaledContents(True)
                    except Exception as e:
                        self.recognition_page.comparison_label.setText("增强前后对比")
                elif boxes is not None and len(boxes) >= 4 and corrected_plate is not None:
                    # 从原图中提取原始车牌并创建对比
                    try:
                        x1, y1, x2, y2 = int(boxes[0]), int(boxes[1]), int(boxes[2]), int(boxes[3])
                        if hasattr(self, 'cv_img') and self.cv_img is not None:
                            h, w = self.cv_img.shape[:2]
                            x1 = max(0, min(x1, w-1))
                            y1 = max(0, min(y1, h-1))
                            x2 = max(x1+1, min(x2, w))
                            y2 = max(y1+1, min(y2, h))

                            original_plate = self.cv_img[y1:y2, x1:x2]
                            if original_plate.size > 0:
                                comparison_img = self.create_comparison_image(original_plate, corrected_plate)
                                comparison_resized = cv2.resize(comparison_img, (420, 60))
                                comparison_pixmap = tools.cvimg_to_qpiximg(comparison_resized)
                                self.recognition_page.comparison_label.setPixmap(comparison_pixmap)
                                self.recognition_page.comparison_label.setScaledContents(True)
                            else:
                                self.recognition_page.comparison_label.setText("增强前后对比")
                        else:
                            self.recognition_page.comparison_label.setText("增强前后对比")
                    except Exception as e:
                        self.recognition_page.comparison_label.setText("增强前后对比")
                else:
                    self.recognition_page.comparison_label.setText("增强前后对比")
        
        # 同时更新访问控制显示 - 但不覆盖外出时的停车信息
        if hasattr(self, 'delayed_access_control_data') and self.delayed_access_control_data:
            # 检查是否是外出模式且已经显示了停车信息
            if (not getattr(self, 'is_entry', True) and
                hasattr(self.recognition_page, 'parking_duration_label') and
                self.recognition_page.parking_duration_label.text() != "停车时长: --"):
                # 外出模式且已显示停车信息，不要覆盖
                pass
            else:
                # 支持新旧两种数据格式
                if len(self.delayed_access_control_data) == 6:
                    plate_number, is_registered, access_granted, vehicle_type, remaining_days, plate_color = self.delayed_access_control_data
                else:
                    plate_number, is_registered, access_granted, vehicle_type, remaining_days = self.delayed_access_control_data
                    plate_color = None
                self.update_access_control_display(plate_number, is_registered, access_granted, vehicle_type, remaining_days, plate_color)

    def update_access_control_display(self, plate_number, is_registered, access_granted, vehicle_type="", remaining_days=0, plate_color=None, parking_duration=None, parking_fee=None):
        """
        更新访问控制状态显示
        :param plate_number: 车牌号
        :param is_registered: 是否已注册
        :param access_granted: 是否允许访问
        :param vehicle_type: 车辆类型
        :param remaining_days: 剩余天数
        :param plate_color: 车牌颜色
        :param parking_duration: 停车时长（仅外出时使用）
        :param parking_fee: 停车费用（仅外出时使用）
        """

        now_time = datetime.datetime.now().strftime("%H:%M:%S")

        # 更新车辆类型（包含车牌号）
        if is_registered:
            self.recognition_page.vehicle_type_label.setText(f"车辆类型: 已注册车辆 ({vehicle_type})")
            self.recognition_page.remaining_days_label.setText(f"剩余天数: {remaining_days}天")
        else:
            self.recognition_page.vehicle_type_label.setText("车辆类型: 未注册车辆")
            self.recognition_page.remaining_days_label.setText("剩余天数: --")

        # 更新访问状态（包含车牌号和状态）
        # 通过是否传入停车时长和费用来判断是进入还是外出模式
        is_exit_mode = (parking_duration is not None or parking_fee is not None)
        
        if not is_exit_mode:
            # 进入模式
            if access_granted:
                status_text = f"{plate_number}: 通行"
                self.recognition_page.access_status_label.setText(f"访问状态: {status_text}")
                self.recognition_page.access_status_label.setStyleSheet("color: #166534; background-color: #dcfce7; border: 1px solid #86efac; border-radius: 8px; padding: 0px 10px; font-weight: bold;")
            else:
                status_text = f"{plate_number}: 禁行"
                self.recognition_page.access_status_label.setText(f"访问状态: {status_text}")
                self.recognition_page.access_status_label.setStyleSheet("color: #b91c1c; background-color: #fee2e2; border: 1px solid #fca5a5; border-radius: 8px; padding: 0px 10px; font-weight: bold;")

            # 进入模式时隐藏停车时长和收费信息
            if hasattr(self.recognition_page, 'parking_duration_label'):
                self.recognition_page.parking_duration_label.setText("停车时长: --")
            if hasattr(self.recognition_page, 'parking_fee_label'):
                self.recognition_page.parking_fee_label.setText("收费: --")
        else:
            # 外出模式
            if access_granted:
                status_text = f"{plate_number}: 通行"
                self.recognition_page.access_status_label.setText(f"访问状态: {status_text}")
                self.recognition_page.access_status_label.setStyleSheet("color: #1d4ed8; background-color: #dbeafe; border: 1px solid #93c5fd; border-radius: 8px; padding: 0px 10px; font-weight: bold;")
            else:
                status_text = f"{plate_number}: 禁行"
                self.recognition_page.access_status_label.setText(f"访问状态: {status_text}")
                self.recognition_page.access_status_label.setStyleSheet("color: #b91c1c; background-color: #fee2e2; border: 1px solid #fca5a5; border-radius: 8px; padding: 0px 10px; font-weight: bold;")

            # 外出模式时显示停车时长和收费信息
            if hasattr(self.recognition_page, 'parking_duration_label'):
                if parking_duration and access_granted:
                    self.recognition_page.parking_duration_label.setText(f"停车时长: {parking_duration}")
                else:
                    self.recognition_page.parking_duration_label.setText("停车时长: --")

            if hasattr(self.recognition_page, 'parking_fee_label'):
                if parking_fee is not None and access_granted:
                    self.recognition_page.parking_fee_label.setText(f"收费: {parking_fee}")
                    # 根据费用设置颜色
                    if parking_fee == "0 元":
                        self.recognition_page.parking_fee_label.setStyleSheet("color: #16a34a; background: transparent; border: none; padding: 0px; font-weight: bold;")
                    else:
                        self.recognition_page.parking_fee_label.setStyleSheet("color: #dc2626; background: transparent; border: none; padding: 0px; font-weight: bold;")
                else:
                    self.recognition_page.parking_fee_label.setText("收费: --")
                    self.recognition_page.parking_fee_label.setStyleSheet("color: #475569; background: transparent; border: none; padding: 0px; font-weight: bold;")

        # 更新进入时间
        if access_granted and self.is_entry:
            self.recognition_page.entry_time_display.setText(f"进入时间: {now_time}")
        elif not self.is_entry:
            self.recognition_page.entry_time_display.setText(f"外出时间: {now_time}")
        else:
            self.recognition_page.entry_time_display.setText("进入时间: --")

        # 更新车牌颜色显示 - 确保与左侧显示一致
        if plate_color:
            # 将白色显示为蓝色
            display_color = "蓝色" if plate_color == "白色" else plate_color
        else:
            display_color = "--"
        if hasattr(self.recognition_page, 'vehicle_color_label'):
            self.recognition_page.vehicle_color_label.setText(f"车牌颜色: {display_color}")


    def force_update_plate_correction(self, plate_number, plate_color):
        """强制更新车牌矫正显示，确保不被其他显示覆盖"""
        try:


            # 强制显示车牌矫正区域
            if hasattr(self.recognition_page, 'plate_correction_group'):
                self.recognition_page.plate_correction_group.show()
                self.recognition_page.plate_correction_group.raise_()  # 置顶显示

            # 车牌号和颜色显示已移至右侧识别结果区域，这里不再需要设置

            # 显示增强前后对比图像
            if hasattr(self.recognition_page, 'comparison_label'):
                self.recognition_page.comparison_label.show()
                comparison_image = getattr(self, 'comparison_image', None)
                if comparison_image is not None and comparison_image.size > 0:
                    try:
                        comparison_resized = cv2.resize(comparison_image, (420, 60))
                        comparison_pixmap = tools.cvimg_to_qpiximg(comparison_resized)
                        self.recognition_page.comparison_label.setPixmap(comparison_pixmap)
                        self.recognition_page.comparison_label.setScaledContents(True)
                        print("强制显示增强前后对比图像")
                    except Exception as e:
                        print(f"强制显示对比图像失败: {e}")
                        self.recognition_page.comparison_label.setText("增强前后对比")
                else:
                    self.recognition_page.comparison_label.setText("增强前后对比")

        except Exception as e:
            print(f"强制更新车牌矫正显示失败: {e}")

    def infer_plate_color_from_number(self, plate_number):
        """
        从车牌号推断车牌颜色（备用方法）
        """
        if not plate_number or len(plate_number) < 2:
            return None

        # 根据车牌号的特征推断颜色
        # 新能源车牌（绿色）：8位车牌且第二位是D或F
        if len(plate_number) == 8:
            second_char = plate_number[1] if len(plate_number) > 1 else ''
            if second_char in ['D', 'F']:  # 新能源车牌标识
                return '绿色'
        
        # 7位车牌中，第二位是D或F的也可能是新能源车牌
        elif len(plate_number) == 7:
            second_char = plate_number[1] if len(plate_number) > 1 else ''
            if second_char in ['D', 'F']:
                return '绿色'

        # 大型车辆（黄色）：通常车牌号较大或特定格式
        # 这里可以根据实际需求添加更多规则

        # 默认推断为蓝色（最常见的民用车牌）
        return '蓝色'

    def rec_open_img(self):
        """选择单张图片识别：投递到后台推理线程，结果在 _on_recognition_done 处理"""
        file_path, _ = QFileDialog.getOpenFileName(None, '打开图片', './', "Image files (*.jpg *.jpeg *.png *.bmp)")
        if file_path:
            self.rec_load_image_path(file_path)

    def rec_load_image_path(self, file_path):
        if self.is_camera_open is True:
            self.video_stop()
        self.clear_access_control_display()
        self.org_path = file_path
        img = tools.img_cvread(file_path)
        if img is None:
            show_toast(self, '无法读取该图片，请检查文件！', level='warning', title='图片读取失败')
            return False
        self.cv_img = img
        self.org_photo_img = img.copy()
        self._entry_img_file_path = file_path
        self.recognition_page.PiclineEdit.setText(file_path)

        is_entry = self.recognition_page.entry_radioButton.isChecked()
        self.is_entry = is_entry
        selected_algorithm = self.get_selected_algorithm()
        self.infer_manager.submit(img, selected_algorithm, source='image', is_entry=is_entry, file_path=file_path)
        self.statusBar().showMessage(f'正在识别图片：{os.path.basename(file_path)}', 5000)
        return True



    def clear_plate_correction_display(self):
        """
        清空车牌矫正显示 - 仅在切换页面时调用
        :return:
        """
        if hasattr(self.recognition_page, 'comparison_label'):
            self.recognition_page.comparison_label.clear()
            self.recognition_page.comparison_label.setText("增强前后对比")
        # 车牌号和颜色显示已移至右侧识别结果区域，这里不再需要清空

    def clear_access_control_display(self):
        """
        清空访问控制状态显示 - 仅在切换页面时调用
        :return:
        """
        # 只在切换页面时清空访问控制状态显示
        if hasattr(self.recognition_page, 'vehicle_type_label'):
            self.recognition_page.vehicle_type_label.setText("车辆类型: --")
        if hasattr(self.recognition_page, 'access_status_label'):
            self.recognition_page.access_status_label.setText("访问状态: --")
            self.recognition_page.access_status_label.setStyleSheet("color: #475569; background-color: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 8px; padding: 0px 10px; font-weight: bold;")
        if hasattr(self.recognition_page, 'entry_time_display'):
            self.recognition_page.entry_time_display.setText("进入时间: --")
        if hasattr(self.recognition_page, 'remaining_days_label'):
            self.recognition_page.remaining_days_label.setText("剩余天数: --")
        if hasattr(self.recognition_page, 'vehicle_color_label'):
            self.recognition_page.vehicle_color_label.setText("车牌颜色: --")
        if hasattr(self.recognition_page, 'parking_duration_label'):
            self.recognition_page.parking_duration_label.setText("停车时长: --")
        if hasattr(self.recognition_page, 'parking_fee_label'):
            self.recognition_page.parking_fee_label.setText("收费: --")
            self.recognition_page.parking_fee_label.setStyleSheet("color: #666; font-weight: bold;")

    def clear_rec_show_info(self):
        """
        清除识别界面的详细信息
        :return:
        """
        # 不清空任何显示内容，保持车牌矫正和访问控制显示
        pass

    def clear_entry_show_info(self):
        """重置录入表单（保存成功后或手动清空时调用，保证文本、照片缓存与显示区同步清空）"""
        page = self.info_entry_page
        page.lineEdit_2.setText('')
        page.lineEdit_2.setStyleSheet(self._entry_plate_input_qss(invalid=False))
        page.PiclineEdit.clear()
        if hasattr(page, 'ownerNameEdit'):
            page.ownerNameEdit.clear()
            page.ownerPhoneEdit.clear()
            page.ownerAddressEdit.clear()
        if hasattr(page, 'fixedSpaceEdit'):
            page.fixedSpaceEdit.clear()
        page.plateColorComboBox.setCurrentIndex(0)
        today = QDate.currentDate()
        try:
            page.startdateEdit.setDate(today)
            page.enddateEdit.setDate(today.addYears(1))
        except Exception:
            pass
        self._reset_entry_image_views()
        self.org_photo_img = None
        self.org_path = ''
        self._entry_img_file_path = ''


    def rec_camera_show(self):
        self.is_camera_open = True
        self.cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        # 优化摄像头设置以减少延迟
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.cap.set(cv2.CAP_PROP_FPS, 30)
        self.rec_camera_start()


    def rec_camera_start(self):
        self.rec_time_camera.start(30)
        self.rec_time_camera.timeout.connect(self.rec_open_frame)

        # 更新界面识别信息
        self.rec_info_timer.start(1000)
        self.rec_info_timer.timeout.connect(self.rec_info_update_camera)

    def rec_open_frame(self):
        """识别页摄像头循环：主线程只拉流显示，推理与业务处理在后台线程完成后回调"""
        if self.cap is None:
            return
        ret, frame = self.cap.read()
        if not ret:
            self.video_stop()
            return
        self.cv_img = frame

        preview_img = self._draw_live_overlay(frame)

        self.img_width, self.img_height = self.get_resize_size(preview_img)
        resize_cvimg = cv2.resize(preview_img, (self.img_width, self.img_height))
        pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
        self.recognition_page.show_label.setPixmap(pix_img)
        self.recognition_page.show_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        algorithm = self.get_selected_algorithm()
        is_entry = self.recognition_page.entry_radioButton.isChecked()
        self.infer_manager.submit(frame, algorithm, source='camera', is_entry=is_entry)

    def rec_info_update_camera(self):
        """保留兼容入口：摄像头业务处理已统一在 _on_recognition_done 中触发"""
        pass

    def _on_recognition_error(self, message):
        logger.error(f"后台识别异常: {message}")
        self.statusBar().showMessage(f'识别异常: {message}', 8000)

    def _on_recognition_done(self, payload):
        """接收后台识别结果并更新界面（在 UI 主线程执行）"""
        source = payload.get('source', '')
        plate = payload.get('plate')
        boxes = payload.get('boxes')
        color = payload.get('color', '未知') or '未知'
        drawn_image = payload.get('drawn_image')
        if drawn_image is None:
            drawn_image = payload.get('image')
        if drawn_image is None and source in ('entry', 'entry_camera'):
            drawn_image = self.cv_img
        if drawn_image is None:
            return

        current_index = self.qls.currentIndex()
        # 录入摄像头预览只在没有切换页面时更新录入图片缓存
        if source == 'entry_camera' and current_index != 1:
            return
        if source in ('video', 'camera') and current_index != 0:
            return

        self.res = plate
        self.boxes = boxes
        self.last_quad = payload.get('quad')
        self.corrected_plate = payload.get('corrected')
        self.plate_color = color
        self.original_plate = payload.get('original_plate')
        self.comparison_image = payload.get('comparison')

        if source in ('image', 'entry'):
            target_label = self.recognition_page.show_label if source == 'image' else self.info_entry_page.show_label
            img_width, img_height = self.get_resize_size(drawn_image)
            resize_cvimg = cv2.resize(drawn_image, (img_width, img_height))
            target_label.setPixmap(tools.cvimg_to_qpiximg(resize_cvimg))
            target_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

            if source == 'entry':
                if drawn_image is not None:
                    self._entry_preview_cvimg = drawn_image.copy()
                    self._render_entry_preview()
                if payload.get('image') is not None:
                    self.org_photo_img = payload.get('image')
                if plate:
                    self.info_entry_page.lineEdit_2.setText(plate)
                    self.info_entry_page.lineEdit_2.setStyleSheet(self._entry_plate_input_qss(invalid=False))
                if self.corrected_plate is not None or boxes:
                    self._show_entry_crop(boxes, self.corrected_plate, self.org_photo_img)
                else:
                    self._entry_crop_cvimg = None
                    self.info_entry_page.img_crop_label.clear()
                    self.info_entry_page.img_crop_label.setText('未识别到清晰车牌图')
                if color and color != '未知' and (boxes or plate):
                    self.set_plate_color_combobox(color)
                saved_fp = payload.get('file_path') or self._entry_img_file_path
                if saved_fp:
                    self.info_entry_page.PiclineEdit.setText(saved_fp)
                    self.info_entry_page.PiclineEdit.setCursorPosition(0)
                algo_used = payload.get('algorithm') or self.get_selected_algorithm()
                if plate:
                    show_toast(self, f'[{self._entry_model_label_by_key(algo_used)}] 识别到车牌：{plate}，已自动填入，请核对后保存。', level='success', title='识别完成')
                else:
                    show_toast(self, '当前模型未识别到清晰车牌，可在左侧切换「识别模型」自动重试，或手动输入车牌号。', level='warning', title='未识别到车牌')
                return

            # source == 'image' 识别页单图结果
            if self._entry_img_file_path:
                self.recognition_page.PiclineEdit.setText(self._entry_img_file_path)
            if getattr(self, '_rec_perf_enhancer', None) is not None:
                try:
                    self._rec_perf_enhancer.update_from_payload(payload, plate)
                except Exception:
                    pass
            if not plate:
                show_toast(self, '未识别到车牌，请重新选择图片！', level='warning', title='未识别到车牌')
                return
            if boxes is not None:
                self.display_plate_correction_immediate(
                    boxes, self.corrected_plate, plate, color, self.original_plate, self.comparison_image
                )
            is_entry = self.recognition_page.entry_radioButton.isChecked()
            decision = self.service.process_plate(plate, color, is_entry)
            self._apply_decision(decision, source='image')
            return

        # 摄像头/视频流来源
        if plate and boxes is not None:
            if current_index == 0:
                self.display_plate_correction_immediate(
                    boxes, self.corrected_plate, plate, color, self.original_plate, self.comparison_image
                )
                if getattr(self, '_rec_perf_enhancer', None) is not None:
                    try:
                        self._rec_perf_enhancer.update_from_payload(payload, plate)
                    except Exception:
                        pass
                is_entry = self.recognition_page.entry_radioButton.isChecked()
                now_ts = time.time()
                cooldown = float(self.settings_mgr.settings.get('recognition_cooldown_seconds', 10))
                last_ts = self.plate_cooldowns.get(plate, 0)
                if now_ts - last_ts >= cooldown:
                    self.plate_cooldowns[plate] = now_ts
                    self.pre_lisence = plate
                    try:
                        decision = self.service.process_plate(plate, color, is_entry)
                        self._apply_decision(decision, source=source)
                    except Exception as e:
                        logger.exception(f"车辆通行处理异常: {e}")

    def _show_entry_crop(self, boxes, corrected_plate, src_img):
        if corrected_plate is not None:
            crop_src = corrected_plate
        elif boxes is not None and src_img is not None:
            x1, y1 = int(boxes[0]), int(boxes[1])
            x2, y2 = int(boxes[2]) + 12, int(boxes[3]) + 12
            h, w = src_img.shape[:2]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            crop_src = src_img[y1:y2, x1:x2] if (y2 > y1 and x2 > x1) else src_img
        else:
            return
        if crop_src is None or getattr(crop_src, 'size', 0) == 0:
            return
        self._entry_crop_cvimg = crop_src.copy()
        self._render_entry_crop()

    def closeEvent(self, event):
        """关闭窗口时释放摄像头、后台推理线程、语音线程与 UDP 监听"""
        try:
            if getattr(self, 'demo_sim_ctrl', None) is not None:
                self.demo_sim_ctrl.cleanup()
        except Exception:
            pass
        try:
            self.video_stop()
        except Exception:
            pass
        try:
            if hasattr(self, 'infer_manager'):
                self.infer_manager.stop()
        except Exception as e:
            logger.warning(f"停止推理线程异常: {e}")
        try:
            if getattr(self, 'assistant_widget', None) is not None:
                self.assistant_widget.cleanup()
        except Exception:
            pass
        try:
            if getattr(self, 'voice_announcer', None) is not None:
                self.voice_announcer.stop()
        except Exception:
            pass
        try:
            if hasattr(self, 'udp_server'):
                self.udp_server.stop_server()
        except Exception:
            pass
        try:
            if getattr(self, 'esp32', None) is not None:
                self.esp32.close()
        except Exception:
            pass
        event.accept()


    @staticmethod
    def _selected_id_pairs(table):
        """返回选中行对应的 (row_index, 真实数据库ID) 列表；真实 ID 优先从第0列 UserRole 读取"""
        items = table.selectionModel().selectedRows(0)
        if not items and table.currentItem() is not None:
            it0 = table.item(table.currentRow(), 0)
            if it0 is not None:
                items = [it0]
        pairs = []
        for it in items:
            if it is None:
                continue
            rid = it.data(Qt.ItemDataRole.UserRole)
            if rid is None:
                try:
                    rid = int(it.text())
                except (TypeError, ValueError):
                    continue
            pairs.append((it.row(), int(rid)))
        seen = set()
        out = []
        for r, rid in sorted(pairs):
            if rid not in seen:
                seen.add(rid)
                out.append((r, rid))
        return out

    @staticmethod
    def _cell_text(table, row, col):
        it = table.item(row, col)
        return it.text().strip() if it is not None else ''

    def record_search(self):
        search_text = self.rec_record_page.lineEdit.text().strip()
        only_in_park = bool(getattr(self, 'only_in_park_check', None) and self.only_in_park_check.isChecked())
        date_active = bool(getattr(self, 'rec_date_filter_active', False))
        if not search_text and not only_in_park and not date_active:
            self.show_all_rec_dada()
            return
        rows = self.db.search_records(search_text) if search_text else self.db.list_records()
        if only_in_park:
            rows = [r for r in rows if not r.get('exit_time')]
        if date_active:
            d1 = self.rec_date_start.date().toString('yyyy-MM-dd')
            d2 = self.rec_date_end.date().toString('yyyy-MM-dd')
            rows = [r for r in rows if r.get('entry_time') and d1 <= str(r.get('entry_time'))[:10] <= d2]
        data = self.db.to_legacy_dataframe(rows, 'records')
        self.Records_tabel_info_show(data)
        self.statusBar().showMessage(f'出入记录查询：显示 {len(rows)} 条', 4000)

    def _on_only_in_park_toggled(self, checked):
        self.record_search() if (self.rec_record_page.lineEdit.text().strip() or checked) else self.show_all_rec_dada()

    def show_all_rec_dada(self):
        self.rec_date_filter_active = False
        if getattr(self, 'only_in_park_check', None) is not None and self.only_in_park_check.isChecked():
            self.only_in_park_check.blockSignals(True)
            self.only_in_park_check.setChecked(False)
            self.only_in_park_check.blockSignals(False)
        self._reload_data_caches()
        self.Records_tabel_info_show(self.recognition_rec_csv_data)

    def del_row_rec_data(self):
        table = self.rec_record_page.tableWidget
        pairs = self._selected_id_pairs(table)
        if not pairs:
            QMessageBox.about(self, '提示', '请先在表格中选中要删除的记录（点击数据行即可选中整行）。')
            return
        ids = [rid for _, rid in pairs]
        recs = self.db.get_records_by_ids(ids)
        open_cnt = sum(1 for r in recs if not r.get('exit_time') and r.get('entry_time'))
        msg = f'确定要删除选中的 {len(ids)} 条出入记录吗？\n（删除后立即生效，不可恢复）'
        if open_cnt:
            msg += f'\n\n注意：其中有 {open_cnt} 条为车辆尚未出场的记录，删除后其占用的车位将同步释放！'
        reply = QMessageBox.question(self, '确认删除', msg)
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.db.delete_records_by_ids(ids)
        self._reload_data_caches()
        self.Records_tabel_info_show(self.recognition_rec_csv_data)
        self.statusBar().showMessage(f'已删除 {len(ids)} 条出入记录', 4000)
        show_toast(self, f'已删除 {len(ids)} 条出入记录，相关车位状态已同步释放。', level='success', title='删除成功')

    def save_rec_data_change(self):
        """保存表格内修改的颜色、进出时间、车辆类型；自动重算时长与费用，逐行校验时间合法性"""
        table = self.rec_record_page.tableWidget
        saved = 0
        errors = []
        for r in range(table.rowCount()):
            id_item = table.item(r, DM_SEQ)
            if id_item is None:
                continue
            real_id = id_item.data(Qt.ItemDataRole.UserRole)
            if real_id is None:
                continue
            plate = self._cell_text(table, r, RC_PLATE)
            try:
                color = self._cell_text(table, r, RC_COLOR) or '未知'
                if color not in PLATE_COLOR_OPTIONS:
                    raise ValueError(f'车牌颜色「{color}」不在可选范围（{"、".join(PLATE_COLOR_OPTIONS)}）')
                entry_t = self._cell_text(table, r, RC_ENTRY)
                exit_t = self._cell_text(table, r, RC_EXIT)
                if exit_t in ('在场中', '未出场'):
                    exit_t = ''
                self.db.update_record_with_recalc(int(real_id), {
                    '车牌颜色': color,
                    '进入时间': entry_t,
                    '外出时间': exit_t,
                    '车辆类型': self._cell_text(table, r, RC_TYPE) or '外来车辆',
                }, settings=self.settings_mgr.settings)
                saved += 1
            except Exception as e:
                errors.append(f'{plate}(ID:{real_id}): {e}')

        self._reload_data_caches()
        self.Records_tabel_info_show(self.recognition_rec_csv_data)
        if errors:
            detail = '\n'.join(errors[:5])
            if len(errors) > 5:
                detail += f'\n……另有 {len(errors) - 5} 行错误'
            QMessageBox.warning(self, '部分保存失败', f'成功保存 {saved} 条，{len(errors)} 条未保存：\n\n{detail}')
        else:
            show_toast(self, f'已保存全部 {saved} 条记录，修改过时间的记录已自动重算停车时长和费用。', level='success', title='保存成功')

    def export_records_csv(self):
        """将当前出入记录表格中显示的数据导出为 Excel 可直接打开的 UTF-8 CSV"""
        table = self.rec_record_page.tableWidget
        if table.rowCount() == 0:
            QMessageBox.about(self, '提示', '当前表格没有可导出的记录。')
            return
        default_name = f"停车出入记录_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        path, _ = QFileDialog.getSaveFileName(self, '导出出入记录', default_name, 'CSV 文件 (*.csv)')
        if not path:
            return
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(RECORD_COLUMNS)
                for r in range(table.rowCount()):
                    writer.writerow([self._cell_text(table, r, c) for c in range(len(RECORD_COLUMNS))])
        except OSError as e:
            QMessageBox.critical(self, '导出失败', f'无法写入文件：{e}')
            return
        show_toast(self, f'已导出 {table.rowCount()} 条记录到：{path}', level='success', title='导出成功', duration_ms=4800)

    def archive_stale_records_ui(self):
        """一键归档超过24小时未出场的历史遗留记录，操作前自动备份数据库"""
        reply = QMessageBox.question(
            self, '清理超时未出场记录',
            '此操作会将“入场时间距今超过 24 小时、但一直没有出场时间”的历史遗留记录归档闭合，\n'
            '不再计入“当前在场车辆/剩余车位”。\n\n'
            '操作前会自动备份数据库，是否继续？'
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            backup_path = self.db.backup_database()
            n = self.db.archive_stale_open_entries(older_than_hours=24, settings=self.settings_mgr.settings)
        except Exception as e:
            logger.exception(f'归档历史未出场记录失败: {e}')
            QMessageBox.critical(self, '操作失败', f'归档失败：{e}')
            return
        self._reload_data_caches()
        show_toast(self, f'已归档 {n} 条超时未出场记录，当前实际在场 {self.db.count_in_park()} 辆。备份已保存。', level='success', title='处理完成', duration_ms=5200)

    def data_search(self):
        search_text = self.data_manage_page.lineEdit.text().strip()
        if not search_text:
            self.show_all_dada()
            return
        data = self.db.to_legacy_dataframe(self.db.search_registered(search_text), 'registered')
        self.data_tabel_info_show(data)
        self.statusBar().showMessage(f'车辆管理查询「{search_text}」：显示 {data.shape[0]} 条', 4000)

    def show_all_dada(self):
        self._reload_data_caches()
        self.data_tabel_info_show(self.database_data)

    def _remove_orphan_photo_files(self, photo_paths):
        """删除已不在任何登记记录中引用、且位于项目照片目录内的照片文件，防止误删外部图片"""
        photo_dir = os.path.abspath(Config.img_path)
        all_remaining = {str(r.get('photo_path') or '') for r in self.db.list_registered()}
        removed = 0
        for p in photo_paths or []:
            if not p or p in all_remaining:
                continue
            try:
                abs_p = os.path.abspath(p)
                if os.path.commonpath([photo_dir, abs_p]) != photo_dir:
                    continue
                if os.path.isfile(abs_p):
                    os.remove(abs_p)
                    removed += 1
            except OSError:
                pass
        return removed

    def del_row_data(self):
        table = self.data_manage_page.tableWidget
        pairs = self._selected_id_pairs(table)
        if not pairs:
            QMessageBox.about(self, '提示', '请先在表格中选中要删除的车辆（点击数据行即可选中整行）。')
            return
        ids = [rid for _, rid in pairs]
        plates = [self._cell_text(table, r, DM_PLATE) for r, _ in pairs]
        preview = '、'.join(plates[:5]) + ('……' if len(plates) > 5 else '')
        reply = QMessageBox.question(
            self, '确认删除',
            f'确定要删除以下 {len(ids)} 辆车的登记信息吗？\n{preview}\n（删除后立即生效，关联照片一并清理）'
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        photo_paths = self.db.get_registered_photo_paths(ids)
        self.db.delete_registered_by_ids(ids)
        removed_photos = self._remove_orphan_photo_files(photo_paths)
        self._reload_data_caches()
        self.data_tabel_info_show(self.database_data)
        self.statusBar().showMessage(f'已删除 {len(ids)} 辆登记车辆', 4000)
        show_toast(self, f'已删除 {len(ids)} 条车辆登记信息，同步清理 {removed_photos} 张照片文件。', level='success', title='删除成功')

    def save_data_change(self):
        """保存表格中编辑的全部字段：车牌颜色、登记/截止日期、业主姓名、电话、住址"""
        table = self.data_manage_page.tableWidget
        saved = 0
        errors = []
        for r in range(table.rowCount()):
            id_item = table.item(r, DM_SEQ)
            if id_item is None:
                continue
            real_id = id_item.data(Qt.ItemDataRole.UserRole)
            if real_id is None:
                continue
            plate = self._cell_text(table, r, DM_PLATE)
            try:
                color = self._cell_text(table, r, DM_COLOR) or '蓝色'
                if color not in PLATE_COLOR_OPTIONS:
                    raise ValueError(f'车牌颜色「{color}」无效（可选：{"、".join(PLATE_COLOR_OPTIONS)}）')
                start_d = normalize_date_text(self._cell_text(table, r, DM_START))
                end_d = normalize_date_text(self._cell_text(table, r, DM_END))
                if not start_d or not end_d:
                    raise ValueError('登记日期和截止日期均不能为空')
                if end_d <= start_d:
                    raise ValueError(f'截止日期({end_d})必须晚于登记日期({start_d})')
                self.db.update_registered_by_id(int(real_id), {
                    '车牌颜色': color,
                    '登记日期': start_d,
                    '截止日期': end_d,
                    '固定车位': self._cell_text(table, r, DM_FIXED).upper(),
                    '业主姓名': self._cell_text(table, r, DM_OWNER),
                    '业主电话': self._cell_text(table, r, DM_PHONE),
                    '业主地址': self._cell_text(table, r, DM_ADDR),
                })
                saved += 1
            except Exception as e:
                errors.append(f'{plate}: {e}')

        self._reload_data_caches()
        self.data_tabel_info_show(self.database_data)
        if errors:
            detail = '\n'.join(errors[:5])
            if len(errors) > 5:
                detail += f'\n……另有 {len(errors) - 5} 行错误'
            QMessageBox.warning(self, '部分保存失败', f'成功保存 {saved} 行，{len(errors)} 行未保存：\n\n{detail}')
        else:
            show_toast(self, f'已将 {saved} 行车辆资料（颜色、日期、固定车位、业主信息）保存到数据库。', level='success', title='保存成功')

    def change_data(self):
        """弹出编辑对话框修改当前选中的一辆车辆完整资料"""
        table = self.data_manage_page.tableWidget
        pairs = self._selected_id_pairs(table)
        if not pairs:
            QMessageBox.about(self, '提示', '请先点击选中一行车辆，再点击“编辑选中”。')
            return
        if len(pairs) > 1:
            QMessageBox.about(self, '提示', f'当前选中了 {len(pairs)} 行。“编辑选中”每次修改一辆车；如需批量修改请直接在表格中编辑后点“保存修改”。')
            return
        real_id = pairs[0][1]
        rec = self.db.get_registered_by_id(real_id)
        if not rec:
            QMessageBox.warning(self, '提示', '该车辆记录已不存在，请刷新列表。')
            self._reload_data_caches()
            return
        dlg = VehicleEditDialog(rec, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        try:
            start_d = normalize_date_text(vals['登记日期'])
            end_d = normalize_date_text(vals['截止日期'])
            if end_d <= start_d:
                raise ValueError(f'截止日期({end_d})必须晚于登记日期({start_d})')
            self.db.update_registered_by_id(real_id, vals)
        except ValueError as e:
            QMessageBox.warning(self, '输入有误', str(e))
            return
        except Exception as e:
            logger.exception('编辑车辆资料失败')
            QMessageBox.critical(self, '错误', f'更新数据库失败：{e}')
            return

        self._reload_data_caches()
        show_toast(self, f'{rec.get("plate_number")} 的资料已更新保存！', level='success', title='保存成功')


if __name__ == "__main__":
    from PyQt6 import QtWidgets, QtGui, QtCore

    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
