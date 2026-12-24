# coding:utf-8
from PyQt5 import QtWidgets as qw

import user_auth


class Loginfunctions():
    def __init__(self, dbPath, conn, cursor, ui, MainWindow):
        self.dbPath = dbPath
        self.conn = conn
        self.cursor = cursor
        self.ui = ui
        self.MainWindow = MainWindow

    def _info(self, text):
        qw.QMessageBox.information(self.MainWindow, '消息', text)

    def _close_conn(self):
        try:
            if self.cursor:
                self.cursor.close()
            if self.conn:
                self.conn.close()
        except Exception:
            pass

    def user_register(self):
        user_name = self.ui.lineEditUserName.text()
        user_pwd = self.ui.lineEditPassword.text()
        try:
            ok, msg = user_auth.register_user(self.dbPath, user_name, user_pwd)
            if ok:
                # 插入后刷新连接游标以保证句柄有效
                self._close_conn()
                self._reopen_conn()
            self._info(msg)
        except Exception:
            self._info('注册失败，请稍后重试')

    def password_changer(self):
        user_name = self.ui.lineEditUserName.text()
        user_pwd = self.ui.lineEditPassword.text()
        try:
            _, msg = user_auth.change_password(self.dbPath, user_name, user_pwd)
            self._info(msg)
        except Exception:
            self._info('密码修改失败')

    def user_deleter(self):
        user_name = self.ui.lineEditUserName.text()
        user_pwd = self.ui.lineEditPassword.text()
        try:
            _, msg = user_auth.delete_user(self.dbPath, user_name, user_pwd)
            self._info(msg)
        except Exception:
            self._info('用户注销失败')

    def user_login(self):
        user_name = self.ui.lineEditUserName.text()
        user_pwd = self.ui.lineEditPassword.text()
        try:
            ok, msg = user_auth.verify_login(self.dbPath, user_name, user_pwd)
        except Exception:
            ok, msg = False, '登录校验出现异常，请重试'
        if ok:
            self._close_conn()
            self.MainWindow.close()
            self.MainWindow.main_win.show()
        else:
            self._info(msg)

    def _reopen_conn(self):
        import sqlite3
        self.conn = sqlite3.connect(self.dbPath)
        self.cursor = self.conn.cursor()
        self.MainWindow.conn = self.conn
        self.MainWindow.cur = self.cursor
