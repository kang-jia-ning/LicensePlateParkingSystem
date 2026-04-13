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
from UIProgram.form_one import Ui_Form_one
from UIProgram.form_two import Ui_Form_two
from UIProgram.form_three import Ui_Form_three
import detect_tools as tools
import cv2
import Config
import datetime
import os
from UIProgram.QssLoader import QSSLoader
import threading

# 尝试导入语音库，优先使用Windows SAPI - 已暂时注释
try:
    import win32com.client
    VOICE_AVAILABLE = True
    VOICE_ENGINE_TYPE = "SAPI"
    print("使用Windows SAPI语音引擎")
except ImportError:
    try:
        import pyttsx3
        VOICE_AVAILABLE = True
        VOICE_ENGINE_TYPE = "pyttsx3"
        print("使用pyttsx3语音引擎")
    except ImportError:
        VOICE_AVAILABLE = False
        VOICE_ENGINE_TYPE = None
        print("语音功能已禁用，请安装 pywin32 或 pyttsx3")

# 语音功能已启用
# VOICE_AVAILABLE 和 VOICE_ENGINE_TYPE 由上面的导入语句设置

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

class FormOne(QWidget, Ui_Form_one):
    def __init__(self):
        super().__init__()
        self.setupUi(self)

class FormTwo(QWidget, Ui_Form_two):
    def __init__(self):
        super().__init__()
        self.setupUi(self)

class FormThree(QWidget, Ui_Form_three):
    def __init__(self):
        super().__init__()
        self.setupUi(self)


class UDPServer(QObject):
    """UDP服务端，用于与舵机控制器通信"""

    # 定义信号，用于在GUI线程中更新界面
    gate_status_changed = pyqtSignal(str, bool)  # 闸门状态变化信号 (车牌号, 是否开启)
    command_sent = pyqtSignal(str, str)  # 指令发送信号 (指令, 目标地址)

    def __init__(self, server_ip=Config.UDP_SERVER_IP, server_port=Config.UDP_SERVER_PORT,
                 client_ip=Config.UDP_CLIENT_IP, client_port=Config.UDP_CLIENT_PORT):
        super().__init__()
        self.server_ip = server_ip
        self.server_port = server_port
        self.client_ip = client_ip
        self.client_port = client_port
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
        """停止UDP服务端"""
        self.is_running = False
        if self.socket:
            self.socket.close()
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

        # 初始化语音引擎 - 已暂时注释
        self.init_voice_engine()

        self.signalconnect()
        #初始化UDP服务端
        self.udp_server = UDPServer()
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
            0: "YOLO+LPRNet (推荐)",
            1: "HyperLPR (基础版)", 
            2: "Chinese LPR Transformer"
        }
        selected_algorithm = algorithm_map.get(index, "YOLO+LPRNet (推荐)")
        print(f"\n=== 算法切换 ===")
        print(f"已切换到: {selected_algorithm}")
        print(f"切换时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print("算法切换成功！\n")
        
        # 可以在这里添加算法切换的具体逻辑
        # 比如重新加载模型等
    
    def get_selected_algorithm(self):
        """获取当前选择的识别算法"""
        try:
            current_index = self.recognition_page.algorithm_combobox.currentIndex()
            algorithm_map = {
                0: "YOLO+LPRNet",
                1: "HyperLPR", 
                2: "Chinese LPR Transformer"
            }
            return algorithm_map.get(current_index, "YOLO+LPRNet")
        except:
            # 如果获取失败，返回默认算法
            return "YOLO+LPRNet"

    def init_voice_engine(self):
        """初始化语音引擎 - 已暂时注释"""
        try:
            print("正在初始化语音引擎...")
    
            if VOICE_ENGINE_TYPE == "SAPI":
                # 使用Windows SAPI语音引擎
                self.voice_engine = win32com.client.Dispatch("SAPI.SpVoice")
    
                # 获取可用语音并设置中文语音
                voices = self.voice_engine.GetVoices()
                print(f"找到{voices.Count}个SAPI语音引擎")
    
                for i in range(voices.Count):
                    voice = voices.Item(i)
                    voice_desc = voice.GetDescription()
                    if 'chinese' in voice_desc.lower() or 'zh' in voice_desc.lower():
                        self.voice_engine.Voice = voice
                        print(f"设置中文语音: {voice_desc}")
                        break
    
                # 设置语音属性
                self.voice_engine.Rate = -2  # 语速 (-10 到 10，负数更慢)
                self.voice_engine.Volume = 90  # 音量 (0 到 100)
                print("SAPI语音引擎初始化成功")
    
            elif VOICE_ENGINE_TYPE == "pyttsx3":
                # 使用pyttsx3语音引擎
                self.voice_engine = pyttsx3.init()
                self.voice_engine.setProperty('rate', 120)
                self.voice_engine.setProperty('volume', 0.9)
    
                voices = self.voice_engine.getProperty('voices')
                print(f"找到{len(voices)}个pyttsx3语音引擎")
                for voice in voices:
                    if 'chinese' in voice.name.lower() or 'zh' in voice.id.lower():
                        self.voice_engine.setProperty('voice', voice.id)
                        print(f"设置中文语音: {voice.name}")
                        break
                print("pyttsx3语音引擎初始化成功")
            else:
                self.voice_engine = None
                print("没有可用的语音引擎")
    
        except Exception as e:
            print(f"语音引擎初始化失败: {e}")
            self.voice_engine = None

    def speak_text(self, text, repeat_times=1):
        """语音播报文本 - 已暂时注释"""
    
        if not VOICE_AVAILABLE:
            return
    
        def speak():
            try:
                import time
    
                if VOICE_ENGINE_TYPE == "SAPI":
                    # 使用Windows SAPI引擎
                    for i in range(repeat_times):
                        if i == 0:
                            current_text = text
                        else:
                            current_text = f"再次提醒，{text}"
    
                        self.voice_engine.Speak(current_text)
    
                        if i < repeat_times - 1:
                            time.sleep(2.0)  # SAPI引擎停顿2秒
    
                elif VOICE_ENGINE_TYPE == "pyttsx3":
                    # 使用pyttsx3引擎（备用方案）
                    for i in range(repeat_times):
                        if i == 0:
                            current_text = text
                        else:
                            current_text = f"再次提醒，{text}"
    
                        # 创建新的引擎实例
                        engine = pyttsx3.init()
                        engine.setProperty('rate', 110)
                        engine.setProperty('volume', 0.95)
    
                        voices = engine.getProperty('voices')
                        for voice in voices:
                            if 'chinese' in voice.name.lower() or 'zh' in voice.id.lower():
                                engine.setProperty('voice', voice.id)
                                break
    
                        engine.say(current_text)
                        engine.runAndWait()
                        engine.stop()
                        del engine
    
                        if i < repeat_times - 1:
                            time.sleep(3.0)
    
            except Exception as e:
                pass  # 静默处理语音播报错误
    
        # 在新线程中播报，避免阻塞UI
        thread = threading.Thread(target=speak)
        thread.daemon = True
        thread.start()
    # 语音功能已启用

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

    def update_access_control_status_for_video(self, plate_number, plate_color):
        """
        为视频识别更新访问控制状态
        """
        if not plate_number:
            return
            
        # 存储右侧检测到的颜色，供左侧使用
        if plate_color and plate_color != '未知':
            self.current_detected_color = plate_color
        
        # 重新加载数据库数据，确保数据是最新的
        try:
            self.database_data = tools.read_csv(self.data_path)
            lisence_is_register = self.is_register(plate_number)
        except Exception as e:
            print(f"车牌注册信息查询异常: {e}")
            lisence_is_register = (False, None)
        
        # 获取当前时间
        now_date = datetime.datetime.now().strftime("%Y-%m-%d")
        now_time = datetime.datetime.now().strftime("%H:%M:%S")
        now_date_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        
        # 获取访问控制设置 - 现在默认启用访问控制
        self.access_control_enabled = True  # 默认启用访问控制
        allow_unregistered_enabled = False  # 默认不允许未注册车辆
        
        # 获取进入/外出状态
        is_entry = self.recognition_page.entry_radioButton.isChecked()
        
        # 处理进入模式
        if is_entry:
            # 进入模式的访问控制判断和语音播报
            vehicle_type = "登记车辆" if lisence_is_register[0] else "外来车辆"
            remaining_days = 0

            if lisence_is_register[0]:
                reg_data = lisence_is_register[1]
                register_date = reg_data.iloc[0].at['截止日期']
                remaining_days = self.get_rest_days(register_date, now_date)
                
                if remaining_days > 0:
                    # 注册车辆且未过期，允许进入
                    self.update_access_control_display(plate_number, True, True, vehicle_type, remaining_days, plate_color)
                    voice_text = f"{plate_number}，允许通行"
                    self.speak_text(voice_text)
                    #发送开启闸门指令
                    self.udp_server.open_gate(plate_number)
                    # 更新进入记录
                    self.update_video_entry_record(plate_number, plate_color)
                else:
                    # 注册车辆但已过期，禁止进入
                    self.update_access_control_display(plate_number, True, False, vehicle_type, remaining_days, plate_color)
                    voice_text = f"{plate_number}，已过期，禁止入场"
                    self.speak_text(voice_text)
            else:
                # 未注册车辆 - 一律禁止通行
                self.update_access_control_display(plate_number, False, False, vehicle_type, remaining_days, plate_color)
                voice_text = f"{plate_number}，未录入系统，禁止入场"
                self.speak_text(voice_text)
                self.udp_server.close_gate(plate_number)
                print(f"视频识别进入模式：未注册车辆 {plate_number} 禁止通行")
            return
        
        # 如果是外出模式，需要计算停车时长和费用
        if not is_entry:
            # 外出模式 - 处理停车时长和收费
            try:
                # 重新读取车辆记录数据，确保数据是最新的
                self.recognition_rec_csv_data = tools.read_csv(Config.clock_on_records_file)
                recognition_res = self.get_entry_out_time(plate_number)
                
                if recognition_res[0]:
                    recognition_time = recognition_res[1]
                    entry_time = recognition_time.iloc[-1].at['进入时间']
                    out_time = recognition_time.iloc[-1].at['外出时间']
                    
                    # 检查是否是有效的进入记录（有进入时间，外出时间为空）
                    import pandas as pd
                    is_out_time_empty = (pd.isna(out_time) or 
                                        str(out_time).lower() in ['nan', '', 'none', 'null'])
                    
                    if is_out_time_empty and entry_time and str(entry_time).strip():
                        # 找到有效的进入记录，现在需要判断是否允许外出
                        remaining_days = 0
                        if lisence_is_register[0]:
                            reg_data = lisence_is_register[1]
                            register_date = reg_data.iloc[0].at['截止日期']
                            remaining_days = self.get_rest_days(register_date, now_date)
                        
                        # 外出访问控制判断
                        access_granted = True
                        vehicle_type = "登记车辆" if lisence_is_register[0] else "外来车辆"
                        
                        if lisence_is_register[0]:
                            # 已注册车辆 - 检查是否过期
                            if remaining_days <= 0:
                                access_granted = False  # 过期车辆禁止外出
                        else:
                            # 未注册车辆 - 一律禁止外出
                            access_granted = False  # 未注册车辆禁止外出
                        
                        if access_granted:
                            # 允许外出 - 计算停车时长和费用
                            stop_hours = self.get_stop_hours(entry_time, now_date_time)
                            
                            # 费用计算：不足半小时免费，超过每小时5元，不足1小时按1小时算，每24小时20元封顶
                            if stop_hours[0] == 0 and stop_hours[1] <= 30:
                                money = 0
                            else:
                                days = int(stop_hours[0] / 24)
                                hours = stop_hours[0] + (1 if stop_hours[1] > 0 else 0) - days * 24
                                money = days * 20 + min(20, hours * 5)

                            # 格式化停车时长和费用
                            time_text = f"{stop_hours[0]}小时{stop_hours[1]}分"
                            
                            # 外出时的收费逻辑：按实际停车时间收费，登记车辆如果停车时间短则可能免费
                            if lisence_is_register[0] and remaining_days > 0 and money == 0:
                                fee_text = "0 元"  # 登记车辆在有效期内且停车时间短（不足半小时）
                            else:
                                fee_text = f"{money} 元"  # 按实际停车时间收费
                            
                            # 显示外出信息（包含停车时长和收费）
                            self.update_access_control_display(plate_number, lisence_is_register[0], True, vehicle_type, remaining_days, plate_color, time_text, fee_text)
                            time_min = str(stop_hours[0]*60+stop_hours[1])
                            # 发送开启闸门指令（外出）
                            self.udp_server.open_gate(plate_number,time_min)
                            print(f"视频识别外出模式：已发送开闸指令给车牌 {plate_number}")
                            
                            # 更新外出数据库记录
                            self.update_video_exit_record(plate_number, plate_color)
                            
                            # 语音播报外出成功（包含停车时长和费用）
                            voice_text = f"{plate_number}，停车时长{time_text}，消费{fee_text}"
                            self.speak_text(voice_text)
                        else:
                            # 禁止外出 - 显示禁行状态
                            self.update_access_control_display(plate_number, lisence_is_register[0], False, vehicle_type, remaining_days, plate_color)
                            
                            # 语音播报禁行
                            voice_text = f"{plate_number}禁行"
                            self.speak_text(voice_text)
                        return
                    else:
                        # 未找到有效的进入记录 - 禁止外出
                        vehicle_type = "登记车辆" if lisence_is_register[0] else "外来车辆"
                        remaining_days = 0
                        if lisence_is_register[0]:
                            reg_data = lisence_is_register[1]
                            register_date = reg_data.iloc[0].at['截止日期']
                            remaining_days = self.get_rest_days(register_date, now_date)
                        self.update_access_control_display(plate_number, lisence_is_register[0], False, vehicle_type, remaining_days, plate_color)
                        
                        # 语音播报禁行
                        voice_text = f"{plate_number}禁行"
                        self.speak_text(voice_text)
                        return
                else:
                    # 未找到该车进入记录 - 禁止外出
                    vehicle_type = "登记车辆" if lisence_is_register[0] else "外来车辆"
                    remaining_days = 0
                    if lisence_is_register[0]:
                        reg_data = lisence_is_register[1]
                        register_date = reg_data.iloc[0].at['截止日期']
                        remaining_days = self.get_rest_days(register_date, now_date)
                    self.update_access_control_display(plate_number, lisence_is_register[0], False, vehicle_type, remaining_days, plate_color)
                    
                    # 语音播报禁行
                    voice_text = f"{plate_number}禁行"
                    self.speak_text(voice_text)
                    return
            except Exception as e:
                print(f"外出模式处理异常: {e}")
                # 发生异常时的默认处理 - 禁止外出
                vehicle_type = "登记车辆" if lisence_is_register[0] else "外来车辆"
                remaining_days = 0
                if lisence_is_register[0]:
                    reg_data = lisence_is_register[1]
                    register_date = reg_data.iloc[0].at['截止日期']
                    remaining_days = self.get_rest_days(register_date, now_date)
                self.update_access_control_display(plate_number, lisence_is_register[0], False, vehicle_type, remaining_days, plate_color)
                
                # 语音播报禁行
                voice_text = f"{plate_number}禁行"
                self.speak_text(voice_text)
                return
        
        # 进入模式的原有逻辑
        if lisence_is_register[0]:
            # 已注册车辆
            reg_data = lisence_is_register[1]
            register_date = reg_data.iloc[0].at['截止日期']
            remaining_days = self.get_rest_days(register_date, now_date)
            
            self.recognition_page.vehicle_type_label.setText(f"车辆类型: 已注册车辆")
            self.recognition_page.remaining_days_label.setText(f"剩余天数: {remaining_days}天")
            
            # 判断访问状态
            if remaining_days <= 0:
                access_status = "已过期，禁止通行"
                status_style = "color: white; background-color: #f44336; border: 1px solid #f44336; border-radius: 5px;"
            else:
                access_status = "允许通行"
                status_style = "color: white; background-color: #2196f3; border: 1px solid #2196f3; border-radius: 5px;"
        else:
            # 未注册车辆
            self.recognition_page.vehicle_type_label.setText("车辆类型: 未注册车辆")
            self.recognition_page.remaining_days_label.setText("剩余天数: --")
            
            # 未注册车辆一律禁止通行
            access_status = "未注册，禁止通行"
            status_style = "color: white; background-color: #f44336; border: 1px solid #f44336; border-radius: 5px;"
        
        # 更新访问状态显示
        self.recognition_page.access_status_label.setText(f"访问状态: {access_status}")
        self.recognition_page.access_status_label.setStyleSheet(status_style)
        
        # 更新进入时间显示
        if is_entry:
            self.recognition_page.entry_time_display.setText(f"进入时间: {now_time}")
        else:
            self.recognition_page.entry_time_display.setText(f"外出时间: {now_time}")
        
        # 更新车牌颜色显示
        if hasattr(self.recognition_page, 'vehicle_color_label'):
            # 将白色显示为蓝色
            display_color = "蓝色" if plate_color == "白色" else plate_color
            self.recognition_page.vehicle_color_label.setText(f"车牌颜色: {display_color}")
        
            
        # 清空停车时长和收费显示（进入模式）
        if hasattr(self.recognition_page, 'parking_duration_label'):
            self.recognition_page.parking_duration_label.setText("停车时长: --")
        if hasattr(self.recognition_page, 'parking_fee_label'):
            self.recognition_page.parking_fee_label.setText("收费: --")

    def update_video_entry_record(self, plate_number, plate_color):
        """
        视频识别模式下的进入记录更新
        """
        try:
            # 重新加载数据库数据，确保数据是最新的
            self.database_data = tools.read_csv(self.data_path)
            self.lisence_is_register = self.is_register(plate_number)
            
            # 更新车牌识别打卡数据
            rec_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
            type_txt = '登记车辆' if self.lisence_is_register[0] else '外来车辆'
            
            # 进入记录：车牌号, 车牌颜色, 进入时间, 外出时间(空), 车辆类型
            line_data = [plate_number, plate_color, rec_time, '', type_txt]
            tools.insert_rows(Config.clock_on_records_file, [line_data], self.recognition_info_csv_header)
            
            # 进入记录更新成功，语音播报已在主逻辑中处理，这里不重复播报
            
        except Exception as e:
            print(f"视频识别进入记录更新异常: {e}")

    def update_video_exit_record(self, plate_number, plate_color):
        """
        视频识别模式下的外出记录更新
        """
        try:
            # 重新加载数据库数据，确保数据是最新的
            self.database_data = tools.read_csv(self.data_path)
            self.lisence_is_register = self.is_register(plate_number)
            
            # 更新车牌识别打卡数据
            rec_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
            type_txt = '登记车辆' if self.lisence_is_register[0] else '外来车辆'
            
            # 外出记录：车牌号, 车牌颜色, 进入时间(空), 外出时间, 车辆类型
            line_data = [plate_number, plate_color, '', rec_time, type_txt]
            tools.insert_rows(Config.clock_on_records_file, [line_data], self.recognition_info_csv_header)
            
            # 外出记录更新成功，语音播报已在主逻辑中处理，这里不重复播报
            
        except Exception as e:
            print(f"视频识别外出记录更新异常: {e}")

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
        self.data_path = Config.data_path

        self.show_width = 500
        self.show_height = 350

        self.crop_img_width = 340
        self.crop_img_height = 190

        self.is_camera_open = False

        self.cap = None

        # 车辆进出模拟标识
        self.is_entry = True

        # 车牌识别结果
        self.res = None

        # 用于控制摄像头识别时,进出车辆显示信息的更新, 每次进入与出来只更新一次信息
        self.pre_lisence = None

        # 用于控制语音播报，记录上次播报的车牌和时间
        self.last_voice_plate = None
        self.last_voice_time = 0
        self.voice_interval = 2  # 同一车牌语音播报间隔（秒）

        # 默认是外来车辆
        self.lisence_is_register = False
        
        # 访问控制开关：True表示只允许已注册车辆进入，False表示允许所有车辆进入
        self.access_control_enabled = True

        # 车辆图片
        self.org_photo_img = None
        
        # 初始化YOLO模型
        try:
            tools.initialize_yolo_lprnet()
        except Exception as e:
            print(f"YOLO模型加载失败: {e}")

        self.data_info_csv_header = ['序号', '车辆牌照', '车牌颜色', '照片路径', '登记日期', '截止日期', '业主姓名', '业主电话', '业主地址', '修改时间']
        self.recognition_info_csv_header = ['序号', '车辆牌照', '车牌颜色', '进入时间', '外出时间', '车辆类型']
        # 数据文件创建
        # 如果不存在文件，则创建文件
        if not os.path.exists(self.data_path):
            tools.creat_csv(self.data_path, self.data_info_csv_header)
        # 读取数据库信息
        try:
            self.database_data = tools.read_csv(self.data_path)
        except Exception:
            tools.creat_csv(self.data_path, self.data_info_csv_header)
            self.database_data = tools.read_csv(self.data_path)

        if not os.path.exists(Config.clock_on_records_file):
            tools.creat_csv(Config.clock_on_records_file, self.recognition_info_csv_header)
        
        # 读取车辆出入记录
        try:
            self.recognition_rec_csv_data = tools.read_csv(Config.clock_on_records_file)
        except Exception:
            tools.creat_csv(Config.clock_on_records_file, self.recognition_info_csv_header)
            self.recognition_rec_csv_data = tools.read_csv(Config.clock_on_records_file)

        self.timeshow_timer = QTimer()

        # 更新视频图像
        self.timer_camera = QTimer()
        self.rec_time_camera = QTimer()

        # 更新车牌识别的结果信息
        self.rec_info_timer = QTimer()

        self.recognition_page = RecognitionPage()
        self.info_entry_page = InfoEntryPage()
        self.data_manage_page = DataManagePage()
        self.rec_record_page = RecRecordPage()
        self.about_page = AboutPage()

        self.qls = QStackedLayout(self.ui.show_frame)
        self.qls.addWidget(self.recognition_page)
        self.qls.addWidget(self.info_entry_page)
        self.qls.addWidget(self.data_manage_page)
        self.qls.addWidget(self.rec_record_page)
        self.qls.addWidget(self.about_page)

        self.ui.RecBtn.clicked.connect(self.buttonIsClicked)
        self.ui.infoEntryBtn.clicked.connect(self.buttonIsClicked)
        self.ui.dataManageBtn.clicked.connect(self.buttonIsClicked)
        self.ui.recRecordBtn.clicked.connect(self.buttonIsClicked)
        self.qls.setCurrentIndex(1)

        # 改变颜色
        self.ui.RecBtn.clicked.connect(self.btn_click)
        self.ui.infoEntryBtn.clicked.connect(self.btn_click)
        self.ui.dataManageBtn.clicked.connect(self.btn_click)
        self.ui.recRecordBtn.clicked.connect(self.btn_click)

        # 删除旧的按钮样式设置，现在使用CSS样式

        # 删除时间显示功能

    def time_show_fun(self):
        # 删除时间显示功能
        pass


        # 打卡信息表格设置
        self.rec_record_page.tableWidget.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.rec_record_page.tableWidget.verticalHeader().setDefaultSectionSize(60) # 设定行高
        self.rec_record_page.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)  # 表格铺满
        self.rec_record_page.tableWidget.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.rec_record_page.tableWidget.setEditTriggers(QAbstractItemView.NoEditTriggers)  # 设置表格不可编辑
        self.rec_record_page.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)  # 设置表格整行选中
        self.rec_record_page.tableWidget.verticalHeader().setVisible(False)  # 隐藏列标题
        self.rec_record_page.tableWidget.setAlternatingRowColors(True) #表格背景交替

        # 数据管理表格设置
        # 设置固定行高为100
        self.data_manage_page.tableWidget.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.data_manage_page.tableWidget.verticalHeader().setDefaultSectionSize(100)
        
        # 设置各列宽度
        self.data_manage_page.tableWidget.setColumnWidth(0, 60)   # 序号列
        self.data_manage_page.tableWidget.setColumnWidth(1, 120)  # 车辆牌照列
        self.data_manage_page.tableWidget.setColumnWidth(2, 80)   # 车牌颜色列
        self.data_manage_page.tableWidget.setColumnWidth(3, 150)  # 车辆照片列
        self.data_manage_page.tableWidget.setColumnWidth(4, 130)  # 登记日期列 - 增加宽度
        self.data_manage_page.tableWidget.setColumnWidth(5, 130)  # 截止日期列 - 增加宽度
        self.data_manage_page.tableWidget.setColumnWidth(9, 150)  # 修改时间列
        
        # 设置表格行为
        self.data_manage_page.tableWidget.setSelectionBehavior(QAbstractItemView.SelectRows)  # 设置表格整行选中
        self.data_manage_page.tableWidget.verticalHeader().setVisible(False)  # 隐藏行标题
        self.data_manage_page.tableWidget.setAlternatingRowColors(True)  # 表格背景交替

        self.clear_rec_show_info() #清空结果显示信息
        # 设置主页背景图片border-image: url(:/icons/ui_imgs/icons/camera.png)
        self.setObjectName("MainWindow")
        # self.setStyleSheet(f"#MainWindow{{background-image:url({Config.mainwin_bg_img})}}")
        # self.setStyleSheet(f"#MainWindow{{border-image:url({Config.mainwin_bg_img})}}")

    def buttonIsClicked(self):
        sender  = self.sender().objectName()
        dic = {
            "RecBtn": 0,
            "infoEntryBtn": 1,
            "dataManageBtn":2,
            "recRecordBtn":3
        }
        index = dic[sender]
        self.qls.setCurrentIndex(index)

        # 只在切换页面时清空显示内容
        if sender != "RecBtn":  # 如果不是识别页面，才清空显示内容
            self.clear_plate_correction_display()
            self.clear_access_control_display()
        self.clear_rec_show_info()
        self.recognition_page.PiclineEdit.clear()
        self.recognition_page.show_label.clear()
        #

        self.clear_entry_show_info()
        self.info_entry_page.PiclineEdit.clear()
        self.info_entry_page.show_label.clear()

        if index == 0:
            self.pre_lisence = None

        if index == 1:
            self.org_photo_img = None

        if index in [0,1,2]:
            # 需重新读取数据库
            self.database_data = tools.read_csv(self.data_path)
        #
        if index == 2:
            self.data_tabel_info_show(self.database_data)

        if index in [0,3] :
            # 识别界面与识别信息管理界面需要读取，识别记录信息数据库
            path = Config.clock_on_records_file
            # 如果不存在文件，则创建文件
            if not os.path.exists(path):
                tools.creat_csv(path, self.recognition_info_csv_header)
            
            # 重新读取车辆出入记录
            try:
                self.recognition_rec_csv_data = tools.read_csv(path)
                # 如果是车辆出入记录页面，显示所有记录
                if index == 3:
                    self.Records_tabel_info_show(self.recognition_rec_csv_data)
            except Exception:
                tools.creat_csv(path, self.recognition_info_csv_header)
                self.recognition_rec_csv_data = tools.read_csv(path)
                if index == 3:
                    self.Records_tabel_info_show(self.recognition_rec_csv_data)

        if self.is_camera_open is True:
            self.video_stop()

    def btn_click(self):
        """
        将激活的按钮颜色变为绿色
        :return:
        """
        sender = self.sender()
        btns = [self.ui.RecBtn, self.ui.infoEntryBtn, self.ui.dataManageBtn, self.ui.recRecordBtn]
        for btn in btns:
            if btn == sender:
                btn.setStyleSheet("background-color: lawngreen")
            else:
                btn.setStyleSheet("background-color: lightgray")

    def Records_tabel_info_show(self, pd_dada):
        # 删除表格所有行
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
            # 关闭摄像头
            self.video_stop()

        # 弹出的窗口名称：'打开图片'
        # 默认打开的目录：'./'
        # 只能打开.jpg与.gif结尾的图片文件
        # file_path, _ = QFileDialog.getOpenFileName(self.ui.centralwidget, '打开图片', './', "Image files (*.jpg *.gif)")
        file_path, _ = QFileDialog.getOpenFileName(None, '打开图片', './', "Image files (*.jpg *.jepg *.png)")
        if not file_path:
            return

        self.org_path = file_path
        self.cv_img = tools.img_cvread(self.org_path)
        self.org_photo_img = self.cv_img.copy()
        
        # 使用YOLO+LPRNet进行车牌识别（包含颜色和增强）
        result = tools.info_entry_detect_yolo_with_color(self.org_photo_img)
        if len(result) == 7:  # 新版本返回7个值
            image, res, boxes, corrected_plate, plate_color, self.original_plate, self.comparison_image = result
        else:  # 兼容旧版本返回5个值
            image, res, boxes, corrected_plate, plate_color = result
            self.original_plate, self.comparison_image = None, None
            
        if boxes is None:
            self.img_width, self.img_height = self.get_resize_size(image)
            resize_cvimg = cv2.resize(image, (self.img_width, self.img_height))
            pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
            self.info_entry_page.show_label.setPixmap(pix_img)
            self.info_entry_page.show_label.setAlignment(Qt.AlignCenter)

            self.info_entry_page.img_crop_label.clear()
            # 设置路径显示
            self.info_entry_page.PiclineEdit.setText(file_path)
            QMessageBox.about(self, '提示', '未检测车牌，请手动录入车牌号！')
            return

        self.img_width, self.img_height = self.get_resize_size(image)
        resize_cvimg = cv2.resize(image, (self.img_width, self.img_height))
        pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
        self.info_entry_page.show_label.setPixmap(pix_img)
        self.info_entry_page.show_label.setAlignment(Qt.AlignCenter)

        # 设置路径显示
        self.info_entry_page.PiclineEdit.setText(file_path)

        # 显示矫正后的车牌图像
        if corrected_plate is not None:
            resize_crop_area = cv2.resize(corrected_plate, (self.crop_img_width, self.crop_img_height))
            crop_pix_img = tools.cvimg_to_qpiximg(resize_crop_area)
            self.info_entry_page.img_crop_label.setPixmap(crop_pix_img)
        else:
            # 如果矫正失败，使用原始裁剪方法
            x1,y1,x2,y2 = boxes[0],boxes[1],boxes[2]+12,boxes[3]+12
            crop_face = self.cv_img[y1:y2, x1:x2]
            resize_crop_area = cv2.resize(crop_face, (self.crop_img_width, self.crop_img_height))
            crop_pix_img = tools.cvimg_to_qpiximg(resize_crop_area)
            self.info_entry_page.img_crop_label.setPixmap(crop_pix_img)

        # 设置车牌号
        self.info_entry_page.lineEdit_2.setText(res)
        # 设置车牌颜色
        if plate_color and plate_color != '未知':
            self.set_plate_color_combobox(plate_color)
        QMessageBox.about(self, '提示', '车牌号为:{}, 已自动填入，请检查是否正确！'.format(res))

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

    def open_frame(self):
        ret, self.cv_img = self.cap.read()
        if ret:
            # 性能优化：跳帧处理，减少计算负担
            if not hasattr(self, 'frame_skip_count'):
                self.frame_skip_count = 0
                self.skip_frames = 2  # 每3帧处理一次
                
            self.frame_skip_count += 1
            should_process = self.frame_skip_count > self.skip_frames
            
            if should_process:
                self.frame_skip_count = 0
                # 使用YOLO+LPRNet进行车牌识别（包含颜色和增强）
                try:
                    result = tools.info_entry_detect_yolo_with_color(self.cv_img)
                    if len(result) == 7:  # 新版本返回7个值
                        image, self.res, self.boxes, corrected_plate, self.plate_color, self.original_plate, self.comparison_image = result
                        # 保存矫正后的车牌图像用于拍照功能
                        self.corrected_plate = corrected_plate
                    else:  # 兼容旧版本返回5个值
                        image, self.res, self.boxes, corrected_plate, self.plate_color = result
                        self.original_plate, self.comparison_image = None, None
                        self.corrected_plate = corrected_plate
                except Exception as e:
                    print(f"车辆信息录入摄像头识别异常: {e}")
                    image = self.cv_img
                    self.res = None
                    self.boxes = None
            else:
                # 不处理识别，只显示当前帧
                image = self.cv_img

            self.img_width, self.img_height = self.get_resize_size(image)
            resize_cvimg = cv2.resize(image, (self.img_width, self.img_height))
            pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
            
            # 根据当前页面显示图像
            current_index = self.qls.currentIndex()
            if current_index == 0:  # 识别页面
                self.recognition_page.show_label.setPixmap(pix_img)
                self.recognition_page.show_label.setAlignment(Qt.AlignCenter)
            else:  # 信息录入页面
                self.info_entry_page.show_label.setPixmap(pix_img)
                self.info_entry_page.show_label.setAlignment(Qt.AlignCenter)

            # 只在识别页面且检测到车牌时进行访问控制处理
            if should_process and current_index == 0 and hasattr(self, 'boxes') and self.boxes is not None and hasattr(self, 'res') and self.res:
                # 直接显示车牌矫正对比，提高响应速度
                self.display_plate_correction_immediate(self.boxes, corrected_plate, self.res, self.plate_color,
                                                      getattr(self, 'original_plate', None),
                                                      getattr(self, 'comparison_image', None))
                
                # 检查是否是新的车牌号，避免重复处理
                if not hasattr(self, 'last_video_plate') or self.last_video_plate != self.res:
                    self.last_video_plate = self.res
                    
                    # 更新访问控制状态（移除防抖动机制，恢复原有性能）
                    self.update_access_control_status_for_video(self.res, self.plate_color)
                    
                    # 根据进入/外出模式更新数据库记录
                    is_entry = self.recognition_page.entry_radioButton.isChecked()
                    if is_entry:
                        # 进入模式 - 更新数据库记录
                        self.update_video_entry_record(self.res, self.plate_color)
                    else:
                        # 外出模式 - 数据库记录更新已在update_access_control_status_for_video中处理
                        pass
        else:
            self.cap.release()
            self.timer_camera.stop()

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
        """
        存储用户信息
        :return:
        """
        lisence = self.info_entry_page.lineEdit_2.text()
        start_date = self.info_entry_page.startdateEdit.text()
        end_date = self.info_entry_page.enddateEdit.text()
        # 从车牌颜色下拉框获取颜色信息
        plate_color_selected = self.info_entry_page.plateColorComboBox.currentText()
        name = ""  # 业主姓名字段已删除
        address = ""  # 业主地址字段已删除
        phone_num = ""  # 业主电话字段已删除

        # 如果不存在文件，则创建文件
        if not os.path.exists(self.data_path):
            tools.creat_csv(self.data_path, self.data_info_csv_header)
        if self.org_photo_img is None:
            QMessageBox.about(self, '提示', '图片未上传，请上传车辆图片！')
            return
        if not lisence:
            QMessageBox.about(self, '提示', '车牌号不能为空！')
            return

        if self.is_register(lisence)[0]:
            QMessageBox.about(self, '提示', f'{lisence}车牌号已存在,请勿重复录入！')
            return

        date1 = datetime.datetime.strptime(start_date, "%Y-%m-%d").date()
        date2 = datetime.datetime.strptime(end_date, "%Y-%m-%d").date()
        delta_days = (date2 - date1).days
        if delta_days <=0:
            QMessageBox.about(self, '提示', '截止日期必须大于登记日期！')
            return

        save_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        photo_name = f"{lisence}.jpg"
        photo_path = f"{Config.img_path}/{photo_name}"

        # ['序号', '车辆牌照', '车牌颜色', '照片路径', '登记日期','截止日期','业主姓名','业主电话','业主地址','修改时间']
        data = []
        data.append(lisence)
        # 使用用户选择的车牌颜色
        data.append(plate_color_selected)
        data.append(photo_path)
        data.append(start_date)
        data.append(end_date)
        data.append(name)
        data.append(phone_num)
        data.append(address)
        data.append(save_time)

        # 存储车辆信息
        tools.insert_rows(self.data_path, [data], self.data_info_csv_header)
        # 存储车辆图片
        cv2.imencode('.jpg', self.org_photo_img)[1].tofile(photo_path)
        QMessageBox.about(self, '提示', '{}车辆信息保存成功！'.format(lisence))

        # 读取更新后的数据库信息
        self.database_data = tools.read_csv(self.data_path)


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
        """
        判断车辆是否是已登记的车辆,并获取登记信息
        :param name: 车牌号
        :return:
        """
        try:
            # 确保数据库数据存在
            if not hasattr(self, 'database_data') or self.database_data is None:
                print("数据库数据为空或不存在")
                return False, None
            
            # 检查数据库是否为空
            if len(self.database_data) == 0:
                print("数据库为空")
                return False, None
                
            # 检查是否有车辆牌照列
            if '车辆牌照' not in self.database_data.columns:
                print("数据库中没有车辆牌照列")
                return False, None
                
            # 使用更安全的查询方式，避免pandas操作卡死
            try:
                # 转换为字符串进行比较，避免类型不匹配
                name_str = str(name).strip()
                
                # 使用iterrows逐行检查，避免pandas向量化操作可能的卡死
                for index, row in self.database_data.iterrows():
                    if str(row['车辆牌照']).strip() == name_str:
                        # 找到匹配项，返回单行DataFrame
                        result_df = self.database_data.iloc[[index]]
                        return True, result_df
                
                # 没有找到匹配项
                return False, None
                
            except Exception as inner_e:
                print(f"数据库查询内部异常: {inner_e}")
                return False, None
                
        except Exception as e:
            print(f"is_register函数异常: {e}")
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
        if self.is_camera_open is True:
            # 关闭摄像头
            self.video_stop()
        # 读取识别记录数据库系数据
        self.recognition_rec_csv_data = tools.read_csv(Config.clock_on_records_file)
        # 弹出的窗口名称：'打开图片'
        # 默认打开的目录：'./'
        # 只能打开.jpg与.gif结尾的图片文件
        # file_path, _ = QFileDialog.getOpenFileName(self.ui.centralwidget, '打开图片', './', "Image files (*.jpg *.gif)")
        file_path, _ = QFileDialog.getOpenFileName(None, '打开图片', './', "Image files (*.jpg *.jepg *.png)")
        if not file_path:
            return
        
        # 只清空访问控制状态显示，保留车牌矫正显示
        self.clear_access_control_display()

        self.org_path = file_path
        self.cv_img = tools.img_cvread(self.org_path)
        self.org_photo_img = self.cv_img.copy()
        
        # 获取选择的算法
        selected_algorithm = self.get_selected_algorithm()
        
        # 使用选择的算法进行车牌识别
        result = tools.detect_plate_with_algorithm(self.org_photo_img, selected_algorithm)
        if len(result) == 7:  # 新版本返回7个值
            image, res, boxes, corrected_plate, plate_color, self.original_plate, self.comparison_image = result
        else:  # 兼容旧版本返回5个值
            image, res, boxes, corrected_plate, plate_color = result
            self.original_plate, self.comparison_image = None, None

        if boxes is None:
            self.img_width, self.img_height = self.get_resize_size(image)
            resize_cvimg = cv2.resize(image, (self.img_width, self.img_height))
            pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
            self.recognition_page.show_label.setPixmap(pix_img)
            self.recognition_page.show_label.setAlignment(Qt.AlignCenter)

            # 设置路径显示
            self.recognition_page.PiclineEdit.setText(file_path)
            QMessageBox.about(self, '提示', '未识别到车牌，请重新选择图片！')
            return

        self.img_width, self.img_height = self.get_resize_size(image)
        resize_cvimg = cv2.resize(image, (self.img_width, self.img_height))
        pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
        self.recognition_page.show_label.setPixmap(pix_img)
        self.recognition_page.show_label.setAlignment(Qt.AlignCenter)

        # 设置路径显示
        self.recognition_page.PiclineEdit.setText(file_path)
        
        # 使用定时器延迟显示车牌矫正对比，避免被其他代码覆盖
        # 确保传递完整的6个参数：boxes, corrected_plate, plate_number, plate_color, original_plate, comparison_image
        self.delayed_plate_correction_data = (boxes, corrected_plate, res, plate_color, self.original_plate, self.comparison_image)
        QTimer.singleShot(100, self.delayed_display_plate_correction)
        
        # 暂存访问控制显示数据，稍后显示
        # self.delayed_access_control_data = None  # 不要清空，让后续逻辑设置
        
        self.is_entry = True if self.recognition_page.entry_radioButton.isChecked() else False
        
        # 添加异常处理，防止系统卡死
        try:
            # 重新加载数据库数据，确保数据是最新的
            self.database_data = tools.read_csv(self.data_path)
            self.lisence_is_register = self.is_register(res)
        except Exception as e:
            print(f"车牌注册信息查询异常: {e}")
            self.lisence_is_register = (False, None)
        
        # 更新访问控制状态 - 现在默认启用
        self.access_control_enabled = True  # 默认启用访问控制


        now_date_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        now_date = datetime.datetime.now().strftime("%Y-%m-%d")
        now_time = datetime.datetime.now().strftime("%H:%M:%S")


        if self.is_entry:
            # 车辆进入时的识别结果
            access_granted = True
            vehicle_type = ""
            remaining_days = 0
            
            if self.lisence_is_register[0]:
                # 已注册车辆，检查是否过期
                try:
                    reg_data = self.lisence_is_register[1]
                    register_date = reg_data.iloc[0].at['截止日期']
                    remaining_days = self.get_rest_days(register_date, now_date)
                    vehicle_type = "登记车辆"
                except Exception as e:
                    print(f"已注册车辆信息处理异常: {e}")
                    remaining_days = 0
                    vehicle_type = "登记车辆"
                
                if remaining_days <= 0:
                    access_granted = False
                    if self.access_control_enabled:
                        # 语音播报过期车辆
                        voice_text = f"{res}，已过期，禁止入场"
                        self.speak_text(voice_text)

                        self.update_access_control_display(res, True, False, vehicle_type, remaining_days, plate_color)
                        # 保存拒绝访问的数据用于延迟显示
                        self.delayed_access_control_data = (res, True, False, vehicle_type, remaining_days, plate_color)
                        QMessageBox.warning(self, '访问拒绝', f'车牌号 {res} 的登记已过期，禁止进入！\n请先到管理处续费。')
                        return
                else:
                    # 使用访问控制显示而不是res_page_three
                    pass
            else:
                # 未注册车辆 - 一律禁止进入
                vehicle_type = "外来车辆"
                access_granted = False
                # 语音播报未注册车辆
                voice_text = f"{res}，未录入系统，禁止入场"
                self.speak_text(voice_text)

                self.update_access_control_display(res, False, False, vehicle_type, 0, plate_color)
                # 保存拒绝访问的数据用于延迟显示
                self.delayed_access_control_data = (res, False, False, vehicle_type, 0, plate_color)
                print(f"图片识别进入模式：未注册车辆 {res} 禁止通行")
                QMessageBox.warning(self, '访问拒绝', f'车牌号 {res} 未注册，禁止进入！\n请先到管理处办理车辆登记手续。')
                return
            
            # 语音播报允许通行的车辆
            if access_granted:
                voice_text = f"{res}，允许通行"
                self.speak_text(voice_text)
                
                # 发送开启闸门指令
                self.udp_server.open_gate(res)
                print(f"图片识别进入模式：已发送开闸指令给车牌 {res}")

            # 更新访问控制显示
            is_registered = self.lisence_is_register[0] if vehicle_type != "外来车辆" else False
            self.update_access_control_display(res, is_registered, access_granted, vehicle_type, remaining_days, plate_color)
            # 保存访问控制数据用于延迟显示
            self.delayed_access_control_data = (res, is_registered, access_granted, vehicle_type, remaining_days, plate_color)
        else:
            # 外出模式
            vehicle_type = ""
            remaining_days = 0
            
            if self.lisence_is_register[0]:
                #登记车辆，计算剩余天数
                try:
                    reg_data = self.lisence_is_register[1]
                    register_date = reg_data.iloc[0].at['截止日期']
                    remaining_days = self.get_rest_days(register_date, now_date)
                    vehicle_type = "登记车辆"
                except Exception as e:
                    print(f"外出模式已注册车辆信息处理异常: {e}")
                    remaining_days = 0
                    vehicle_type = "登记车辆"
            else:
                vehicle_type = "外来车辆"

            # 更新访问控制显示（外出模式）- 暂时不显示，等待外出处理完成
            # self.update_access_control_display(res, self.lisence_is_register[0], True, vehicle_type, remaining_days, plate_color)
            # 保存访问控制数据用于延迟显示
            # self.delayed_access_control_data = (res, self.lisence_is_register[0], True, vehicle_type, remaining_days, plate_color)

            # 确保车牌矫正显示不被访问控制显示覆盖（外出模式）
            if hasattr(self, 'boxes') and self.boxes is not None:
                # 保存当前识别结果到实例变量，确保一致性
                self.current_plate_number = res
                self.current_plate_color = plate_color
                QTimer.singleShot(100, lambda: self.force_update_plate_correction(res, plate_color))

            # 车辆外出识别结果,取最后一条信息
            # 重新读取车辆记录数据，确保数据是最新的
            try:
                self.recognition_rec_csv_data = tools.read_csv(Config.clock_on_records_file)
            except Exception as e:
                print(f"重新读取车辆记录失败: {e}")

            try:
                recognition_res = self.get_entry_out_time(res)
                if recognition_res[0] is False:
                    # 未找到该车进入记录
                    vehicle_type = "登记车辆" if self.lisence_is_register[0] else "外来车辆"
                    self.update_access_control_display(res, self.lisence_is_register[0], False, vehicle_type, remaining_days, plate_color)
                    QMessageBox.about(self, '提示', '未找到该车进入记录！')
                    return
            except Exception as e:
                QMessageBox.about(self, '提示', '查询车辆记录时发生错误！')
                return

            recognition_time = recognition_res[1]
            out_time = recognition_time.iloc[-1].at['外出时间']
            entry_time = recognition_time.iloc[-1].at['进入时间']

            if not (str(out_time)=='nan' and entry_time):
                # 查看数据是否是进入时记录的数据：outtime为nan, 且有进入时间
                vehicle_type = "登记车辆" if self.lisence_is_register[0] else "外来车辆"
                self.update_access_control_display(res, self.lisence_is_register[0], False, vehicle_type, remaining_days, plate_color)

                # 判断是否有该车的进入记录：出去的时间是否为空，且有进入时间
                QMessageBox.about(self, '提示', '未找到该车进入记录！')
                return

            # 计算停车时长:需要查找进入时间
            stop_hours = self.get_stop_hours(entry_time, now_date_time)

            # 费用计算:不足半小时免费，超过每小时5元，不足1小时按1小时算,每24小时20元封顶
            if stop_hours[0] == 0 and stop_hours[1] <= 30:
                money = 0
            else:
                # 小时stop_hours[0]  分钟stop_hours[1]
                days = int(stop_hours[0] / 24)
                hours = stop_hours[0] + (1 if stop_hours[1] > 0 else 0) - days * 24
                money = days * 20 + min(20, hours * 5)

            # 显示外出结果信息
            vehicle_type = "登记车辆" if self.lisence_is_register[0] else "外来车辆"

            # 外出时的收费逻辑：按实际停车时间收费，登记车辆如果停车时间短则可能免费
            if self.lisence_is_register[0] and remaining_days > 0 and money == 0:
                fee_text = "0 元"  # 登记车辆在有效期内且停车时间短（不足半小时）
            else:
                fee_text = f"{money} 元"  # 按实际停车时间收费

            # 格式化停车时长
            time_text = f"{stop_hours[0]}小时{stop_hours[1]}分"

            # 使用访问控制显示区域显示外出信息（包含停车时长和收费）
            self.update_access_control_display(res, self.lisence_is_register[0], True, vehicle_type, remaining_days, plate_color, time_text, fee_text)

            # 发送开启闸门指令（外出）
            self.udp_server.open_gate(res)
            print(f"图片识别外出模式：已发送开闸指令给车牌 {res}")

            # 语音播报外出成功（包含停车时长和费用）
            voice_text = f"{res}，停车时长{time_text}，消费{fee_text}"
            self.speak_text(voice_text)

        # # 更新车牌识别打卡数据
        rec_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        type_txt = '登记车辆' if self.lisence_is_register[0] else '外来车辆'

        # 获取车牌颜色
        plate_color = getattr(self, 'plate_color', '未知') if hasattr(self, 'plate_color') else '未知'

        if self.is_entry:
            line_data = [res, plate_color, rec_time, '', type_txt]
        else:
            line_data = [res, plate_color, '', rec_time, type_txt]
        tools.insert_rows(Config.clock_on_records_file, [line_data] ,self.recognition_info_csv_header)
        
        # 使用定时器多次延迟显示车牌矫正对比和访问控制，确保持续显示
        # 确保传递完整的6个参数，包括原始车牌和对比图像
        original_plate = getattr(self, 'original_plate', None)
        comparison_image = getattr(self, 'comparison_image', None)
        self.delayed_plate_correction_data = (boxes, corrected_plate, res, plate_color, original_plate, comparison_image)
        QTimer.singleShot(200, self.delayed_display_plate_correction)
        QTimer.singleShot(500, self.delayed_display_plate_correction)
        QTimer.singleShot(1000, self.delayed_display_plate_correction)
        QTimer.singleShot(1500, self.delayed_display_plate_correction)
        QTimer.singleShot(2000, self.delayed_display_plate_correction)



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
        ret, self.cv_img = self.cap.read()
        if ret:
            # 添加帧跳过计数器以提升性能
            if not hasattr(self, 'camera_frame_skip_count'):
                self.camera_frame_skip_count = 0
                self.camera_skip_frames = 2  # 每3帧处理一次
            
            self.camera_frame_skip_count += 1
            should_process = self.camera_frame_skip_count > self.camera_skip_frames
            
            if should_process:
                self.camera_frame_skip_count = 0
                # 使用用户选择的算法进行车牌识别
                try:
                    current_algorithm = self.get_selected_algorithm()
                    result = tools.detect_plate_with_algorithm(self.cv_img, current_algorithm)
                    if len(result) == 7:  # 新版本返回7个值
                        image, self.res, self.boxes, corrected_plate, self.plate_color, self.original_plate, self.comparison_image = result
                    else:  # 兼容旧版本返回5个值
                        image, self.res, self.boxes, corrected_plate, self.plate_color = result
                        self.original_plate, self.comparison_image = None, None
                except Exception as e:
                    print(f"摄像头识别处理异常: {e}")
                    image = self.cv_img
                    self.res = None
                    self.boxes = None
            else:
                # 跳过处理，直接使用原图
                image = self.cv_img
                
            self.img_width, self.img_height = self.get_resize_size(image)
            resize_cvimg = cv2.resize(image, (self.img_width, self.img_height))
            pix_img = tools.cvimg_to_qpiximg(resize_cvimg)
            self.recognition_page.show_label.setPixmap(pix_img)
            self.recognition_page.show_label.setAlignment(Qt.AlignCenter)
            
            # 只在处理帧时显示车牌矫正对比
            if should_process and hasattr(self, 'boxes') and self.boxes is not None and self.res:
                self.display_plate_correction_immediate(self.boxes, corrected_plate, self.res, self.plate_color,
                                                      getattr(self, 'original_plate', None),
                                                      getattr(self, 'comparison_image', None))
        else:
            self.cap.release()
            self.rec_time_camera.stop()

    def rec_info_update_camera(self):
        """
        对摄像头识别信息进行界面实时更新，同时将识别记录写入数据库
        :return:
        """
        if not self.res:
            return

        # 防止重复处理同一车牌
        if not hasattr(self, 'last_camera_plate') or self.last_camera_plate != self.res:
            self.last_camera_plate = self.res

            if self.pre_lisence == self.res:
                # 同一车牌，同一时间段，只更新一次界面信息与识别记录信息
                return

            self.pre_lisence = self.res
            # 更新访问控制状态（包含语音播报）
            try:
                self.update_access_control_status_for_video(self.res, getattr(self, 'plate_color', '未知'))
            except Exception as e:
                print(f"摄像头访问控制状态更新异常: {e}")

        # 摄像头识别的数据库记录和访问控制状态更新已在update_access_control_status_for_video中统一处理
        # 这里不再重复处理，避免卡顿和重复操作


    def record_search(self):
        search_text = self.rec_record_page.lineEdit.text()
        if not search_text.strip():
            return
        data = self.recognition_rec_csv_data[self.recognition_rec_csv_data['车辆牌照'].str.contains(str(search_text))]
        self.Records_tabel_info_show(data)

    def show_all_rec_dada(self):
        self.Records_tabel_info_show(self.recognition_rec_csv_data)

    def del_row_rec_data(self):
        if self.rec_record_page.tableWidget.currentIndex().row() == -1:
            return

        # 获取选中行的序号
        xuhao = self.rec_record_page.tableWidget.selectedItems()[0].text()
        row_index = self.recognition_rec_csv_data[self.recognition_rec_csv_data['序号'] == int(xuhao)].index
        self.recognition_rec_csv_data.drop(row_index, inplace=True)
        self.Records_tabel_info_show(self.recognition_rec_csv_data)
        QMessageBox.about(self, '提示', '数据删除成功！点击保存后才会更新数据库！')

    def save_rec_data_change(self):
        """
        将改变后的识别记录信息写入文件
        :return:
        """
        tools.save_csv_data(self.recognition_rec_csv_data, Config.clock_on_records_file)
        QMessageBox.about(self, '提示', '数据保存成功！')

    def data_search(self):
        """
        登记信息搜索
        :return:
        """
        search_text = self.data_manage_page.lineEdit.text()
        if not search_text.strip():
            return
        data = self.database_data[self.database_data['车辆牌照'].str.contains(str(search_text)) |
                                  self.database_data['业主姓名'].str.contains(str(search_text))]
        self.data_tabel_info_show(data)

    def show_all_dada(self):
        """
        显示所有登记信息
        :return:
        """
        self.data_tabel_info_show(self.database_data)


    def del_row_data(self):
        if self.data_manage_page.tableWidget.currentIndex().row() == -1:
            return
        # 获取选中行的序号
        xuhao = self.data_manage_page.tableWidget.selectedItems()[0].text()
        row_index = self.database_data[self.database_data['序号']== int(xuhao)].index
        self.database_data.drop(row_index,inplace=True)
        self.data_tabel_info_show(self.database_data)
        QMessageBox.about(self, '提示', '数据删除成功！点击保存后才会更新数据库！')


    def save_data_change(self):
        # 存储已注册的信息数据
        tools.save_csv_data(self.database_data, self.data_path)
        QMessageBox.about(self, '提示', '数据保存成功！')


    def change_data(self):
        row_num = self.data_manage_page.tableWidget.currentIndex().row()
        if row_num == -1:
            return

        # 获取选中行的数据，注意日期控件在第4列和第5列
        try:
            # 获取车牌号（第1列）
            lisence_item = self.data_manage_page.tableWidget.item(row_num, 1)
            if lisence_item is None:
                QMessageBox.warning(self, '错误', '无法获取车牌号信息！')
                return
            lisence = lisence_item.text()
            
            # 获取日期文本（第4列和第5列）- 现在它们是普通的文本项
            start_date_item = self.data_manage_page.tableWidget.item(row_num, 4)
            end_date_item = self.data_manage_page.tableWidget.item(row_num, 5)
            
            if start_date_item is None or end_date_item is None:
                QMessageBox.warning(self, '错误', '无法获取日期信息！')
                return
                
            login_date = start_date_item.text()
            end_date = end_date_item.text()
            
            # 获取其他信息（第6、7、8列）- 业主信息列已隐藏，但数据仍存在
            # 由于列被隐藏，我们从数据库中获取现有值，保持不变
            current_data = self.database_data[self.database_data['车辆牌照']==lisence]
            if not current_data.empty:
                name = current_data.iloc[0]['业主姓名']
                phone_num = current_data.iloc[0]['业主电话'] 
                address = current_data.iloc[0]['业主地址']
            else:
                name = ""
                phone_num = ""
                address = ""
            change_time = datetime.datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        except Exception as e:
            QMessageBox.critical(self, '错误', f'获取表格数据时发生错误：{str(e)}')
            return

        mask = self.database_data[self.database_data['车辆牌照']==lisence].index
        self.database_data['登记日期'].loc[mask] = login_date
        self.database_data['截止日期'].loc[mask] = end_date
        self.database_data['业主姓名'].loc[mask] = name
        self.database_data['业主电话'].loc[mask] = phone_num
        self.database_data['业主地址'].loc[mask] = address
        self.database_data['修改时间'].loc[mask] = change_time

        QMessageBox.about(self, '提示', '数据修改成功！点击保存后才会更新数据库！')


if __name__ == "__main__":
    from PyQt5 import QtWidgets, QtGui, QtCore

    QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling)  # 自适应分辨率
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_())
