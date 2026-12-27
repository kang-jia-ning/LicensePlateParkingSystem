# coding:utf-8
import sqlite3

import sys
sys.path.append('UIProgram')

from login_functions import Loginfunctions
from UIProgram.LoginWin import Ui_LoginWin
from PyQt6.QtWidgets import QMainWindow, QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QLineEdit
from PyQt6.QtCore import Qt
import os
import Config
import user_auth
from main import MainWindow
import ui_dialogs
ui_dialogs.install()
from ui_modern import PromoCarousel, px_font
from PyQt6 import QtCore


class LoginMainWin(QMainWindow, Ui_LoginWin):
    def __init__(self):
        super(LoginMainWin, self).__init__()
        self.dbPath = Config.users_database_path
        self.database_init()
        self.ui = Ui_LoginWin()
        self.ui.setupUi(self)
        self.main_win = MainWindow()

        self._build_modern_login_ui()

        self.loginfunctions = Loginfunctions(self.dbPath, self.conn, self.cur, self.ui, self)
        self.ui.registerBtn.clicked.connect(self.loginfunctions.user_register)
        self.ui.loginBtn.clicked.connect(self.loginfunctions.user_login)

    def _build_modern_login_ui(self):
        self.setWindowTitle('车牌识别与停车场管理系统 - 登录')
        self.resize(1080, 620)
        self.setMinimumSize(980, 560)
        self.setStyleSheet('QMainWindow { background-color: #ffffff; }')

        # 隐藏旧版横幅/装饰框/旧表单框，仅复用其输入框与按钮控件对象以保持 loginfunctions 引用不变
        for old_w in (self.ui.frame, self.ui.frame_2, self.ui.frame_3):
            old_w.setVisible(False)
        self.ui.label.setVisible(False)
        self.ui.label_2.setVisible(False)
        self.ui.label_3.setVisible(False)
        self.ui.layoutWidget.setVisible(False)
        self.ui.layoutWidget1.setVisible(False)

        central = self.ui.centralwidget
        root = central.layout() or QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.promo_carousel = PromoCarousel(auto_play=True)
        root.addWidget(self.promo_carousel, 11)

        right_panel = QWidget()
        right_panel.setStyleSheet('background-color: #ffffff; border: none;')
        right_panel.setMinimumWidth(410)
        right_panel.setMaximumWidth(460)
        r_lay = QVBoxLayout(right_panel)
        r_lay.setContentsMargins(46, 40, 46, 36)
        r_lay.setSpacing(10)
        r_lay.addStretch(1)

        tag = QLabel('AI PARKING · 智慧停车实训平台')
        tag.setFont(px_font(11, True))
        tag.setFixedHeight(26)
        tag.setMaximumWidth(240)
        tag.setStyleSheet('background-color: #eff6ff; color: #2563eb; border-radius: 13px; padding: 0 12px; font-weight: bold;')
        r_lay.addWidget(tag)

        title = QLabel('欢迎回来')
        title.setFont(px_font(28, True))
        title.setStyleSheet('color: #0f172a; font-weight: bold;')
        r_lay.addWidget(title)

        sub = QLabel('登录车牌识别与停车场管理系统，开启智能车位调度')
        sub.setWordWrap(True)
        sub.setFont(px_font(13))
        sub.setStyleSheet('color: #64748b;')
        r_lay.addWidget(sub)
        r_lay.addSpacing(18)

        lbl_u = QLabel('用户名')
        lbl_u.setFont(px_font(13, True))
        lbl_u.setStyleSheet('color: #334155; font-weight: bold;')
        r_lay.addWidget(lbl_u)
        r_lay.addWidget(self._style_input(self.ui.lineEditUserName, '请输入用户名'))

        r_lay.addSpacing(4)
        lbl_p = QLabel('登录密码')
        lbl_p.setFont(px_font(13, True))
        lbl_p.setStyleSheet('color: #334155; font-weight: bold;')
        r_lay.addWidget(lbl_p)
        r_lay.addWidget(self._style_input(self.ui.lineEditPassword, '请输入密码'))
        self.ui.lineEditPassword.setEchoMode(QLineEdit.EchoMode.Password)
        self.ui.lineEditPassword.returnPressed.connect(self.ui.loginBtn.click)

        self.chk_show_pwd = QCheckBox('显示密码')
        self.chk_show_pwd.setFont(px_font(12))
        self.chk_show_pwd.setStyleSheet('color: #64748b; border: none; background: transparent;')
        self.chk_show_pwd.toggled.connect(self._toggle_pwd_echo)
        r_lay.addWidget(self.chk_show_pwd)
        r_lay.addSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        self.ui.loginBtn.setFont(px_font(15, True))
        self.ui.loginBtn.setMinimumHeight(44)
        self.ui.loginBtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ui.loginBtn.setStyleSheet(
            'QPushButton { background-color: #2563eb; color: #ffffff; border: none; border-radius: 8px; font-size: 15px; font-weight: bold; }'
            'QPushButton:hover { background-color: #1d4ed8; } QPushButton:pressed { background-color: #1e40af; }'
        )
        self.ui.registerBtn.setFont(px_font(14, True))
        self.ui.registerBtn.setMinimumHeight(44)
        self.ui.registerBtn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ui.registerBtn.setStyleSheet(
            'QPushButton { background-color: #ffffff; color: #2563eb; border: 1px solid #93c5fd; border-radius: 8px; font-size: 14px; font-weight: bold; }'
            'QPushButton:hover { background-color: #eff6ff; }'
        )
        btn_row.addWidget(self.ui.loginBtn, 3)
        btn_row.addWidget(self.ui.registerBtn, 2)
        r_lay.addLayout(btn_row)

        r_lay.addSpacing(18)
        foot = QLabel('支持 YOLO-OBB 旋转框车牌检测 · 车位可视化引导 · Ctrl+K 快捷指令')
        foot.setWordWrap(True)
        foot.setFont(px_font(11))
        foot.setStyleSheet('color: #94a3b8;')
        r_lay.addWidget(foot)
        r_lay.addStretch(1)
        root.addWidget(right_panel, 9)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(max(0, (screen.width() - self.width()) // 2 + screen.left()),
                  max(0, (screen.height() - self.height()) // 2 + screen.top()))

    def _style_input(self, edit, placeholder):
        edit.setParent(None)
        edit.setVisible(True)
        edit.setFont(px_font(14))
        edit.setPlaceholderText(placeholder)
        edit.setMinimumHeight(42)
        edit.setMaximumHeight(44)
        edit.setStyleSheet(
            'QLineEdit { background-color: #f8fafc; color: #0f172a; border: 1.5px solid #e2e8f0; border-radius: 8px; padding: 0 12px; font-size: 14px; }'
            'QLineEdit:focus { border-color: #2563eb; background-color: #ffffff; }'
        )
        return edit

    def _toggle_pwd_echo(self, checked):
        self.ui.lineEditPassword.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def closeEvent(self, event):
        try:
            self.conn.close()
        except Exception:
            pass
        super().closeEvent(event)

    def database_init(self):
        if not os.path.exists(self.dbPath):
            # '''创建一个数据库，文件名'''
            self.conn = sqlite3.connect(self.dbPath)
            # '''创建游标'''
            self.cur = self.conn.cursor()
            # 建用户表
            sql = '''create table users (
                    id integer primary key autoincrement,
                    username varchar(15) not null,
                    password varchar(15) not null)'''
            self.cur.execute(sql)
        else:
            self.conn = sqlite3.connect(self.dbPath)
            # '''创建游标'''
            self.cur = self.conn.cursor()
        self.conn.commit()
        user_auth.ensure_passwords_hashed(self.dbPath)


if __name__ == "__main__":
    QtCore.QCoreApplication.setAttribute(QtCore.Qt.ApplicationAttribute.AA_EnableHighDpiScaling)  # 自适应分辨率
    app = QApplication(sys.argv)
    win = LoginMainWin()
    win.show()
    sys.exit(app.exec())
