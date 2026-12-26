# -*- coding: utf-8 -*-
from PyQt5.QtWidgets import QApplication , QMainWindow, QFileDialog, \
    QMessageBox,QWidget,QHeaderView,QTableWidgetItem, QAbstractItemView, QStackedLayout,QDateEdit
from PyQt5.QtCore import QCoreApplication, QTimer, Qt, QThread, pyqtSignal,QSize, QDate
from PyQt5.QtGui import QIcon, QGuiApplication
import sys
import os
import socket
import threading
import json
from PyQt5.QtCore import QObject, pyqtSignal
# 添加高DPI支持，确保在不同显示设备上正常显示
if hasattr(Qt, 'AA_EnableHighDpiScaling'):
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
if hasattr(Qt, 'AA_UseHighDpiPixmaps'):
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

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
from PyQt5.QtWidgets import QPushButton
from PyQt5.QtGui import QFont
from UIProgram.QssLoader import QSSLoader
import threading

from settings import SettingsManager
from db_manager import DatabaseManager, RECORD_COLUMNS
from business_service import ParkingService
from inference_worker import RecognitionThreadManager
from voice import VoiceAnnouncer
from ui_extensions import (
    StatsPage, SettingsPage, attach_whitelist_buttons, NAV_BTN_STYLE
)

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
                # 开启状态 - 绿色
                style = """
                    color: white; 
                    background-color: #4CAF50; 
                    border: 2px solid #45a049; 
                    border-radius: 8px; 
                    padding: 2px; 
                    font-weight: bold;
                """
            else:
                # 关闭状态 - 红色
                style = """
                    color: white; 
                    background-color: #F44336; 
                    border: 2px solid #da190b; 
                    border-radius: 8px; 
                    padding: 2px; 
                    font-weight: bold;
                """
            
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
            if success:
                print(f"手动停止闸门指令已发送，车牌: {current_plate}")
                self.show_gate_control_message("停止闸门指令已发送", f"车牌号: {current_plate if current_plate else '无'}", "information")
            else:
                self.show_gate_control_message("发送停止闸门指令失败！", "", "warning")
        except Exception as e:
            print(f"手动停止闸门失败: {e}")
            self.show_gate_control_message("停止闸门失败", str(e), "critical")

    def show_gate_control_message(self, title, message, msg_type="information"):
        """显示闸门控制消息的自定义对话框"""
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle("闸门控制系统")
        
        # 设置消息类型和图标
        if msg_type == "information":
            msg_box.setIcon(QMessageBox.Information)
        elif msg_type == "warning":
            msg_box.setIcon(QMessageBox.Warning)
        elif msg_type == "critical":
            msg_box.setIcon(QMessageBox.Critical)
        
        # 设置消息内容
        if message:
            msg_box.setText(f"{title}\n\n{message}")
        else:
            msg_box.setText(title)
        
        # 设置对话框大小和字体
        msg_box.setMinimumSize(400, 200)
        msg_box.setStyleSheet("""
            QMessageBox {
                font-family: "Microsoft YaHei UI";
                font-size: 14px;
                background-color: #f8f9fa;
            }
            QMessageBox QLabel {
                font-size: 14px;
                color: #333333;
                padding: 10px;
                min-width: 300px;
            }
            QMessageBox QPushButton {
                font-size: 12px;
                padding: 8px 16px;
                min-width: 80px;
                background-color: #007bff;
                color: white;
                border: none;
                border-radius: 4px;
            }
            QMessageBox QPushButton:hover {
                background-color: #0056b3;
            }
        """)
        
        msg_box.exec_()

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
        screen = QApplication.desktop().screenGeometry()
        size = self.geometry()
        # 计算窗口居中的位置
        x = (screen.width() - size.width()) // 2
        y = (screen.height() - size.height()) // 2
        # 移动窗口到居中位置
        self.move(x, y)
        
        # 针对不同尺寸的显示器进行布局调整
        ratio = screen.width() / 1920.0  # 假设设计基准是1920宽度
        if ratio < 0.8 or ratio > 1.5:
            # 如果分辨率差异较大，调整部分控件的字体大小
            font = self.ui.label.font()
            if ratio < 0.8:
                font.setPointSize(int(font.pointSize() * 0.9))
            elif ratio > 1.5:
                font.setPointSize(int(font.pointSize() * 1.1))
            self.ui.label.setFont(font)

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
            if decision.should_open_gate:
                duration_arg = str(decision.duration_minutes) if decision.is_exit else ""
                udp.open_gate(decision.plate_number, duration_arg)
            elif decision.should_close_gate:
                udp.close_gate(decision.plate_number)

        self.speak_text(decision.voice_text)
        self._reload_data_caches()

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
        self.settings_page = SettingsPage(self.settings_mgr, on_saved=self._on_settings_saved)

        self.qls = QStackedLayout(self.ui.show_frame)
        self.qls.addWidget(self.recognition_page)      # 0
        self.qls.addWidget(self.info_entry_page)       # 1
        self.qls.addWidget(self.data_manage_page)      # 2
        self.qls.addWidget(self.rec_record_page)       # 3
        self.qls.addWidget(self.about_page)            # 4
        self.qls.addWidget(self.stats_page)            # 5
        self.qls.addWidget(self.settings_page)         # 6

        # 在运行时向左侧导航栏插入新按钮（不重新生成手写修改过的 MainPro.py）
        self.stats_btn = self._create_nav_button('statsBtn', '📊  运营统计')
        self.settings_btn = self._create_nav_button('settingsBtn', '⚙️  系统设置')
        self.ui.verticalLayout.insertWidget(4, self.stats_btn)
        self.ui.verticalLayout.insertWidget(5, self.settings_btn)

        nav_buttons = [
            self.ui.RecBtn, self.ui.infoEntryBtn, self.ui.dataManageBtn, self.ui.recRecordBtn,
            self.stats_btn, self.settings_btn,
        ]
        for btn in nav_buttons:
            btn.clicked.connect(self.buttonIsClicked)
            btn.clicked.connect(self.btn_click)

        self._setup_tables()
        attach_whitelist_buttons(self.db, self.data_manage_page, on_changed=self._reload_data_caches)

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
        btn.setMinimumHeight(60)
        btn.setMaximumHeight(60)
        font = QFont('Microsoft YaHei UI', 14)
        font.setBold(True)
        btn.setFont(font)
        btn.setStyleSheet(NAV_BTN_STYLE)
        return btn

    def _setup_tables(self):
        """表格样式与列设置（修复原先位于 time_show_fun 中不可达的初始化代码）"""
        self.rec_record_page.tableWidget.setColumnCount(len(RECORD_COLUMNS))
        self.rec_record_page.tableWidget.setHorizontalHeaderLabels(RECORD_COLUMNS)
        self.rec_record_page.tableWidget.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.rec_record_page.tableWidget.verticalHeader().setDefaultSectionSize(60)
        self.rec_record_page.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.rec_record_page.tableWidget.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.rec_record_page.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rec_record_page.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rec_record_page.tableWidget.verticalHeader().setVisible(False)
        self.rec_record_page.tableWidget.setAlternatingRowColors(True)

        self.data_manage_page.tableWidget.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.data_manage_page.tableWidget.verticalHeader().setDefaultSectionSize(100)
        self.data_manage_page.tableWidget.setColumnWidth(0, 60)
        self.data_manage_page.tableWidget.setColumnWidth(1, 120)
        self.data_manage_page.tableWidget.setColumnWidth(2, 80)
        self.data_manage_page.tableWidget.setColumnWidth(3, 150)
        self.data_manage_page.tableWidget.setColumnWidth(4, 130)
        self.data_manage_page.tableWidget.setColumnWidth(5, 130)
        self.data_manage_page.tableWidget.setColumnWidth(9, 150)
        self.data_manage_page.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.data_manage_page.tableWidget.verticalHeader().setVisible(False)
        self.data_manage_page.tableWidget.setAlternatingRowColors(True)
        self.setObjectName("MainWindow")

    def _on_settings_saved(self, old_settings, new_settings):
        self.access_control_enabled = new_settings['access_control_enabled']
        if hasattr(self.recognition_page, 'algorithm_combobox'):
            self.recognition_page.algorithm_combobox.setCurrentIndex(int(new_settings.get('default_algorithm_index', 3)))
        self.stats_page.refresh()

    def time_show_fun(self):
        pass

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
        }
        index = dic.get(sender, 0)
        self.qls.setCurrentIndex(index)

        if sender != "RecBtn":
            self.clear_plate_correction_display()
            self.clear_access_control_display()
        self.clear_rec_show_info()
        self.recognition_page.PiclineEdit.clear()
        self.recognition_page.show_label.clear()

        self.clear_entry_show_info()
        self.info_entry_page.PiclineEdit.clear()
        self.info_entry_page.show_label.clear()

        if index == 0:
            self.pre_lisence = None
        if index == 1:
            self.org_photo_img = None

        self._reload_data_caches()
        if index == 5:
            self.stats_page.refresh()
        elif index == 6:
            self.settings_page.load_from_settings()

        if self.is_camera_open is True:
            self.video_stop()

    def btn_click(self):
        """
        将激活的按钮颜色变为绿色
        :return:
        """
        sender = self.sender()
        btns = [self.ui.RecBtn, self.ui.infoEntryBtn, self.ui.dataManageBtn, self.ui.recRecordBtn,
                self.stats_btn, self.settings_btn]
        for btn in btns:
            if btn == sender:
                btn.setStyleSheet("background-color: lawngreen")
            else:
                btn.setStyleSheet("background-color: lightgray")

    def Records_tabel_info_show(self, pd_dada):
        # 删除表格所有行
        self.rec_record_page.tableWidget.setColumnCount(len(RECORD_COLUMNS))
        self.rec_record_page.tableWidget.setHorizontalHeaderLabels(RECORD_COLUMNS)
        self.rec_record_page.tableWidget.setRowCount(0)
        self.rec_record_page.tableWidget.clearContents()

        for index, row in pd_dada.iterrows():
            row_count = self.rec_record_page.tableWidget.rowCount()  # 返回当前行数(尾部)
            self.rec_record_page.tableWidget.insertRow(row_count)  # 尾部插入一行

            item_num = QTableWidgetItem(str(row['序号']))  # 序号
            item_num.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_num.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_name = QTableWidgetItem(row["车辆牌照"])
            item_name.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_name.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            # 车牌颜色显示
            plate_color = row.get('车牌颜色', '未知') if '车牌颜色' in row else '未知'
            item_color = QTableWidgetItem(str(plate_color))
            item_color.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            item_color.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_entry_time = QTableWidgetItem(str(row['进入时间']))
            item_entry_time.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            item_entry_time.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_out_time = QTableWidgetItem(str(row['外出时间']))
            item_out_time.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_out_time.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_type = QTableWidgetItem(row['车辆类型'])
            item_type.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_type.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            self.rec_record_page.tableWidget.setItem(row_count, 0, item_num)
            self.rec_record_page.tableWidget.setItem(row_count, 1, item_name)
            self.rec_record_page.tableWidget.setItem(row_count, 2, item_color)
            self.rec_record_page.tableWidget.setItem(row_count, 3, item_entry_time)
            self.rec_record_page.tableWidget.setItem(row_count, 4, item_out_time)
            self.rec_record_page.tableWidget.setItem(row_count, 5, item_type)
            dur_val = row.get('停车时长(分)', '')
            fee_val = row.get('费用', '')
            item_dur = QTableWidgetItem('' if pd.isna(dur_val) else str(dur_val))
            item_fee = QTableWidgetItem('' if pd.isna(fee_val) else str(fee_val))
            for it in (item_dur, item_fee):
                it.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
                it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
            self.rec_record_page.tableWidget.setItem(row_count, 6, item_dur)
            self.rec_record_page.tableWidget.setItem(row_count, 7, item_fee)
            # self.rec_record_page.tableWidget.scrollToBottom()

    def data_tabel_info_show(self, pd_data):
        """
        显示登记的数据库信息
        :param csv_data:
        :return:
        """
        # 清空表格所有行
        self.data_manage_page.tableWidget.setRowCount(0)
        self.data_manage_page.tableWidget.clearContents()   #清空表格内容，不含表头

        self.data_manage_page.tableWidget.setIconSize(QSize(120, 120))  # 设置图片大小
        for index, row in pd_data.iterrows():
            row_count = self.data_manage_page.tableWidget.rowCount()  # 返回当前行数(尾部)
            self.data_manage_page.tableWidget.insertRow(row_count)  # 尾部插入一行

            item_id = QTableWidgetItem(str(row['序号']))  # 序号
            item_id.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_id.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_lisence = QTableWidgetItem(row['车辆牌照'])
            item_lisence.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_lisence.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            # 车牌颜色显示
            plate_color = row.get('车牌颜色', '未知') if '车牌颜色' in row else '未知'
            item_color = QTableWidgetItem(str(plate_color))
            item_color.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            item_color.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_pic = QTableWidgetItem()
            icon = QIcon(row['照片路径'])
            item_pic.setIcon(QIcon(icon))
            item_pic.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_pic.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            # 创建日期文本显示项（可编辑）
            start_date = row['登记日期']
            item_start_date = QTableWidgetItem(str(start_date))
            item_start_date.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_start_date.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable)  # 设置可编辑
            # 设置较小的字体
            font = item_start_date.font()
            font.setFamily("Microsoft YaHei UI")
            font.setPointSize(10)  # 小字体
            item_start_date.setFont(font)

            end_date = row['截止日期']
            item_end_date = QTableWidgetItem(str(end_date))
            item_end_date.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_end_date.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable)  # 设置可编辑
            # 设置较小的字体
            font = item_end_date.font()
            font.setFamily("Microsoft YaHei UI")
            font.setPointSize(10)  # 小字体
            item_end_date.setFont(font)

            item_name = QTableWidgetItem(str(row['业主姓名']))
            item_name.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            # item_name.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑
            item_phonenum = QTableWidgetItem(str(row['业主电话']))
            item_phonenum.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            # item_phonenum.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_address = QTableWidgetItem(str(row['业主地址']))
            item_address.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            # item_address.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            item_save_time = QTableWidgetItem(str(row['修改时间']))
            item_save_time.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # 设置文本居中
            item_save_time.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)  # 设置不可编辑

            self.data_manage_page.tableWidget.setItem(row_count, 0, item_id)
            self.data_manage_page.tableWidget.setItem(row_count, 1, item_lisence)
            self.data_manage_page.tableWidget.setItem(row_count, 2, item_color)
            self.data_manage_page.tableWidget.setItem(row_count, 3, item_pic)
            self.data_manage_page.tableWidget.setItem(row_count, 4, item_start_date)
            self.data_manage_page.tableWidget.setItem(row_count, 5, item_end_date)
            self.data_manage_page.tableWidget.setItem(row_count, 6, item_name)
            self.data_manage_page.tableWidget.setItem(row_count, 7, item_phonenum)
            self.data_manage_page.tableWidget.setItem(row_count, 8, item_address)
            self.data_manage_page.tableWidget.setItem(row_count, 9, item_save_time)


    def entry_open_img(self):
        if self.is_camera_open is True:
            self.video_stop()

        file_path, _ = QFileDialog.getOpenFileName(None, '打开图片', './', "Image files (*.jpg *.jpeg *.png)")
        if not file_path:
            return

        self.org_path = file_path
        self.cv_img = tools.img_cvread(self.org_path)
        if self.cv_img is None:
            QMessageBox.about(self, '提示', '无法读取该图片，请换一张试试！')
            return
        self.org_photo_img = self.cv_img.copy()
        self._entry_img_file_path = file_path
        self.info_entry_page.PiclineEdit.setText(file_path)
        self.info_entry_page.img_crop_label.clear()

        # 投递到后台线程识别，结果通过 _on_recognition_done 回填
        self.infer_manager.submit(self.cv_img, self.get_selected_algorithm(), source='entry', is_entry=True, file_path=file_path)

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
            self.recognition_page.show_label.setAlignment(Qt.AlignCenter)
        else:
            self.info_entry_page.show_label.setPixmap(pix_img)
            self.info_entry_page.show_label.setAlignment(Qt.AlignCenter)

        if current_index == 0:
            algorithm = self.get_selected_algorithm()
            is_entry = self.recognition_page.entry_radioButton.isChecked()
            self.infer_manager.submit(frame, algorithm, source='video', is_entry=is_entry)
        elif current_index == 1:
            self.infer_manager.submit(frame, self.get_selected_algorithm(), source='entry_camera', is_entry=True)

    def photo_img(self):
        if not self.is_camera_open:
            QMessageBox.about(self, '提示', '请先打开摄像头！')
            return
        # 保存拍照时刻的照片
        self.org_photo_img = self.cv_img.copy()

        if self.boxes is None:
            resize_cvimg = cv2.resize(self.cv_img, (self.crop_img_width, self.crop_img_height))
            pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
            self.info_entry_page.img_crop_label.setPixmap(pix_img)
            self.info_entry_page.img_crop_label.setAlignment(Qt.AlignCenter)
            QMessageBox.about(self, '提示', '未检测到车牌，请重新拍照或手动录入车牌号！')
            return


        # 显示矫正后的车牌图像
        if hasattr(self, 'corrected_plate') and self.corrected_plate is not None:
            resize_crop_area = cv2.resize(self.corrected_plate, (self.crop_img_width, self.crop_img_height))
            crop_pix_img = tools.cvimg_to_qpiximg(resize_crop_area)
            self.info_entry_page.img_crop_label.setPixmap(crop_pix_img)
        else:
            # 如果矫正失败，使用原始裁剪方法
            x1, y1, x2, y2 = self.boxes[0], self.boxes[1], self.boxes[2] + 12, self.boxes[3] + 12
            crop_face = self.cv_img[y1:y2, x1:x2]
            resize_crop_area = cv2.resize(crop_face, (self.crop_img_width, self.crop_img_height))
            crop_pix_img = tools.cvimg_to_qpiximg(resize_crop_area)
            self.info_entry_page.img_crop_label.setPixmap(crop_pix_img)

        # 设置车牌号
        self.info_entry_page.lineEdit_2.setText(self.res)
        # 设置车牌颜色
        if hasattr(self, 'plate_color') and self.plate_color and self.plate_color != '未知':
            self.set_plate_color_combobox(self.plate_color)
        QMessageBox.about(self, '提示', '车牌采集成功:{}, 已自动填入，请检查是否正确！'.format(self.res))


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


    def save_data(self):
        """保存车辆登记信息到 SQLite 并保存车辆照片"""
        lisence = self.info_entry_page.lineEdit_2.text().strip().upper()
        start_date = self.info_entry_page.startdateEdit.text().strip()
        end_date = self.info_entry_page.enddateEdit.text().strip()
        plate_color_selected = self.info_entry_page.plateColorComboBox.currentText()

        if self.org_photo_img is None:
            QMessageBox.about(self, '提示', '图片未上传，请上传车辆图片！')
            return
        if not lisence:
            QMessageBox.about(self, '提示', '车牌号不能为空！')
            return

        try:
            date1 = datetime.datetime.strptime(start_date, "%Y-%m-%d").date()
            date2 = datetime.datetime.strptime(end_date, "%Y-%m-%d").date()
        except ValueError:
            QMessageBox.about(self, '提示', '日期格式错误，应为 YYYY-MM-DD！')
            return
        if (date2 - date1).days <= 0:
            QMessageBox.about(self, '提示', '截止日期必须大于登记日期！')
            return

        os.makedirs(Config.img_path, exist_ok=True)
        photo_name = f"{lisence}.jpg"
        photo_path = f"{Config.img_path}/{photo_name}"
        try:
            self.db.add_registered(
                plate_number=lisence, plate_color=plate_color_selected,
                photo_path=photo_path, register_date=start_date, expire_date=end_date,
            )
            cv2.imencode('.jpg', self.org_photo_img)[1].tofile(photo_path)
        except ValueError as e:
            QMessageBox.about(self, '提示', str(e))
            return
        except Exception as e:
            logger.exception(f"保存登记信息失败: {e}")
            QMessageBox.about(self, '提示', f'保存失败：{e}')
            return

        QMessageBox.about(self, '提示', '{}车辆信息保存成功！'.format(lisence))
        self._reload_data_caches()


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
                self.recognition_page.access_status_label.setStyleSheet("color: green; background-color: #e8f5e8; border: 1px solid green; border-radius: 5px; padding: 5px;")
            else:
                status_text = f"{plate_number}: 禁行"
                self.recognition_page.access_status_label.setText(f"访问状态: {status_text}")
                self.recognition_page.access_status_label.setStyleSheet("color: red; background-color: #ffe8e8; border: 1px solid red; border-radius: 5px; padding: 5px;")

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
                self.recognition_page.access_status_label.setStyleSheet("color: blue; background-color: #e8f0ff; border: 1px solid blue; border-radius: 5px; padding: 5px;")
            else:
                status_text = f"{plate_number}: 禁行"
                self.recognition_page.access_status_label.setText(f"访问状态: {status_text}")
                self.recognition_page.access_status_label.setStyleSheet("color: red; background-color: #ffe8e8; border: 1px solid red; border-radius: 5px; padding: 5px;")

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
                        self.recognition_page.parking_fee_label.setStyleSheet("color: green; font-weight: bold;")
                    else:
                        self.recognition_page.parking_fee_label.setStyleSheet("color: #d32f2f; font-weight: bold;")
                else:
                    self.recognition_page.parking_fee_label.setText("收费: --")
                    self.recognition_page.parking_fee_label.setStyleSheet("color: #666; font-weight: bold;")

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
        if self.is_camera_open is True:
            self.video_stop()

        file_path, _ = QFileDialog.getOpenFileName(None, '打开图片', './', "Image files (*.jpg *.jpeg *.png)")
        if not file_path:
            return

        self.clear_access_control_display()
        self.org_path = file_path
        img = tools.img_cvread(file_path)
        if img is None:
            QMessageBox.about(self, '提示', '无法读取该图片，请检查文件！')
            return
        self.cv_img = img
        self.org_photo_img = img.copy()
        self._entry_img_file_path = file_path
        self.recognition_page.PiclineEdit.setText(file_path)

        is_entry = self.recognition_page.entry_radioButton.isChecked()
        self.is_entry = is_entry
        selected_algorithm = self.get_selected_algorithm()
        self.infer_manager.submit(img, selected_algorithm, source='image', is_entry=is_entry, file_path=file_path)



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
            self.recognition_page.access_status_label.setStyleSheet("")  # 清除样式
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
        """
        清除录入界面的详细信息
        :return:
        """
        # 只清除车牌号输入框，业主信息字段已删除
        self.info_entry_page.lineEdit_2.setText('')
        self.info_entry_page.img_crop_label.clear()
        # 重置车牌颜色下拉框为默认值（蓝色）
        self.info_entry_page.plateColorComboBox.setCurrentIndex(0)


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
        self.recognition_page.show_label.setAlignment(Qt.AlignCenter)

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
            target_label.setAlignment(Qt.AlignCenter)

            if source == 'entry':
                self.org_photo_img = payload.get('image')
                if plate:
                    self.info_entry_page.lineEdit_2.setText(plate)
                if boxes:
                    self._show_entry_crop(boxes, self.corrected_plate, self.org_photo_img)
                    self.set_plate_color_combobox(color)
                if self._entry_img_file_path:
                    self.info_entry_page.PiclineEdit.setText(self._entry_img_file_path)
                if plate:
                    QMessageBox.about(self, '提示', f'车牌号为:{plate}, 已自动填入，请检查是否正确！')
                else:
                    QMessageBox.about(self, '提示', '未检测到车牌，请手动录入车牌号！')
                return

            # source == 'image' 识别页单图结果
            if self._entry_img_file_path:
                self.recognition_page.PiclineEdit.setText(self._entry_img_file_path)
            if not plate:
                QMessageBox.about(self, '提示', '未识别到车牌，请重新选择图片！')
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
        else:
            x1, y1, x2, y2 = int(boxes[0]), int(boxes[1]), int(boxes[2]) + 12, int(boxes[3]) + 12
            h, w = src_img.shape[:2]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            crop_src = src_img[y1:y2, x1:x2] if (y2 > y1 and x2 > x1) else src_img
        resize_crop_area = cv2.resize(crop_src, (self.crop_img_width, self.crop_img_height))
        crop_pix_img = tools.cvimg_to_qpiximg(resize_crop_area)
        self.info_entry_page.img_crop_label.setPixmap(crop_pix_img)

    def closeEvent(self, event):
        """关闭窗口时释放摄像头、后台推理线程、语音线程与 UDP 监听"""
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
            if getattr(self, 'voice_announcer', None) is not None:
                self.voice_announcer.stop()
        except Exception:
            pass
        try:
            if hasattr(self, 'udp_server'):
                self.udp_server.stop_server()
        except Exception:
            pass
        event.accept()


    def record_search(self):
        search_text = self.rec_record_page.lineEdit.text().strip()
        if not search_text:
            return
        data = self.db.to_legacy_dataframe(self.db.search_records(search_text), 'records')
        self.Records_tabel_info_show(data)

    def show_all_rec_dada(self):
        self._reload_data_caches()
        self.Records_tabel_info_show(self.recognition_rec_csv_data)

    def del_row_rec_data(self):
        row_num = self.rec_record_page.tableWidget.currentIndex().row()
        if row_num == -1:
            return
        id_item = self.rec_record_page.tableWidget.item(row_num, 0)
        if id_item is None:
            return
        reply = QMessageBox.question(self, '确认删除', '确定要删除选中的这条出入记录吗？\n（删除将立即生效）')
        if reply != QMessageBox.Yes:
            return
        self.db.delete_records_by_ids([int(id_item.text())])
        self._reload_data_caches()
        QMessageBox.about(self, '提示', '数据已删除并保存！')

    def save_rec_data_change(self):
        """将表格中当前的行内容按记录 ID 参数化写回 SQLite"""
        table = self.rec_record_page.tableWidget
        errors = 0
        for r in range(table.rowCount()):
            id_item = table.item(r, 0)
            if id_item is None:
                continue
            try:
                def cell_text(c):
                    it = table.item(r, c)
                    return it.text().strip() if it else ''
                self.db.update_record(int(id_item.text()), {
                    '车牌颜色': cell_text(2),
                    '进入时间': cell_text(3),
                    '外出时间': cell_text(4),
                    '车辆类型': cell_text(5),
                })
            except Exception:
                errors += 1
        self._reload_data_caches()
        if errors:
            QMessageBox.warning(self, '部分保存失败', f'已保存可正常解析的行，{errors} 行存在时间格式错误被跳过。')
        else:
            QMessageBox.about(self, '提示', '数据已保存到数据库！')

    def data_search(self):
        search_text = self.data_manage_page.lineEdit.text().strip()
        if not search_text:
            return
        data = self.db.to_legacy_dataframe(self.db.search_registered(search_text), 'registered')
        self.data_tabel_info_show(data)

    def show_all_dada(self):
        self._reload_data_caches()
        self.data_tabel_info_show(self.database_data)

    def del_row_data(self):
        row_num = self.data_manage_page.tableWidget.currentIndex().row()
        if row_num == -1:
            return
        id_item = self.data_manage_page.tableWidget.item(row_num, 0)
        if id_item is None:
            return
        reply = QMessageBox.question(self, '确认删除', '确定要删除选中的车辆登记信息吗？\n（删除将立即生效）')
        if reply != QMessageBox.Yes:
            return
        self.db.delete_registered_by_ids([int(id_item.text())])
        self._reload_data_caches()
        QMessageBox.about(self, '提示', '数据已删除并保存！')

    def save_data_change(self):
        """将表格中的登记日期/截止日期修改批量参数化保存到 SQLite"""
        table = self.data_manage_page.tableWidget
        errors = 0
        for r in range(table.rowCount()):
            plate_item = table.item(r, 1)
            start_item = table.item(r, 4)
            end_item = table.item(r, 5)
            if plate_item is None or start_item is None or end_item is None:
                continue
            try:
                self.db.update_registered(plate_item.text(), {
                    '登记日期': start_item.text(),
                    '截止日期': end_item.text(),
                })
            except Exception:
                errors += 1
        self._reload_data_caches()
        if errors:
            QMessageBox.warning(self, '部分保存失败', f'{errors} 行日期格式有误（应为 YYYY-MM-DD），未能保存。')
        else:
            QMessageBox.about(self, '提示', '数据已保存到数据库！')

    def change_data(self):
        row_num = self.data_manage_page.tableWidget.currentIndex().row()
        if row_num == -1:
            return

        try:
            lisence_item = self.data_manage_page.tableWidget.item(row_num, 1)
            start_date_item = self.data_manage_page.tableWidget.item(row_num, 4)
            end_date_item = self.data_manage_page.tableWidget.item(row_num, 5)
            color_item = self.data_manage_page.tableWidget.item(row_num, 2)

            if lisence_item is None or start_date_item is None or end_date_item is None:
                QMessageBox.warning(self, '错误', '无法获取完整车牌或日期信息！')
                return
            lisence = lisence_item.text().strip()
            login_date = start_date_item.text().strip()
            end_date = end_date_item.text().strip()

            self.db.update_registered(lisence, {
                '登记日期': login_date,
                '截止日期': end_date,
                '车牌颜色': color_item.text().strip() if color_item else '蓝色',
            })
        except ValueError as e:
            QMessageBox.warning(self, '日期格式错误', str(e))
            return
        except Exception as e:
            QMessageBox.critical(self, '错误', f'更新数据库时发生错误：{str(e)}')
            return

        self._reload_data_caches()
        QMessageBox.about(self, '提示', '数据修改已保存到数据库！')


if __name__ == "__main__":
    from PyQt5 import QtWidgets, QtGui, QtCore

    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling)  # 自适应分辨率
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())
