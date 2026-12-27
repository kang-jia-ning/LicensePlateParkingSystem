# -*- coding: utf-8 -*-
"""界面修复专项测试：弹窗文字完整不截断+自由缩放、管理表第7列固定车位显示、主窗口与页面自适应缩放"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from PyQt6.QtWidgets import QApplication, QMessageBox, QLabel, QLayout, QPushButton
from PyQt6.QtCore import Qt, QRect

import ui_dialogs
ui_dialogs.install()

from test_p0_fixes import _DummyUDP


class TestUiScalingAndDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)
        cls.tmp_ctx = tempfile.TemporaryDirectory()
        cls.tmp = cls.tmp_ctx.name

        import Config
        cls._orig_img_path = Config.img_path
        Config.img_path = os.path.join(cls.tmp, 'photos')

        import main as m
        cls.m = m
        orig_db_cls = m.DatabaseManager
        orig_sm_cls = m.SettingsManager

        class TestDB(orig_db_cls):
            def __init__(self, _=None):
                super().__init__(os.path.join(cls.tmp, 'parking.db'))

        class TestSM(orig_sm_cls):
            def __init__(self, _=None):
                super().__init__(os.path.join(cls.tmp, 'settings.json'))

        cls._patches = [
            mock.patch.object(m, 'DatabaseManager', TestDB),
            mock.patch.object(m, 'SettingsManager', TestSM),
            mock.patch.object(m, 'UDPServer', _DummyUDP),
            mock.patch.object(m.MainWindow, 'init_voice_engine', lambda self: setattr(self, 'voice_announcer', None)),
            mock.patch.object(m, 'migrate_from_csv_if_needed', lambda *a, **kw: False, create=True),
            mock.patch.object(m.DatabaseManager, 'migrate_from_csv_if_needed', lambda *a, **kw: False),
            mock.patch.object(QMessageBox, 'about', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'information', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'warning', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'critical', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Yes),
        ]
        for p in cls._patches:
            p.start()
        cls.win = m.MainWindow()
        # 构造结束后恢复真实弹窗函数（ui_dialogs.install 安装的包装函数），用于测试真实弹窗尺寸
        for p in cls._patches[-5:]:
            p.stop()
        cls.win._reload_data_caches()
        cls.win.show()
        cls.app.processEvents()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
        except Exception:
            pass
        for p in reversed(cls._patches):
            try:
                p.stop()
            except Exception:
                pass
        cls.m.Config.img_path = cls._orig_img_path
        cls.tmp_ctx.cleanup()

    def test_1_all_management_columns_visible_and_col7_fixed_space(self):
        self.win.db.add_registered('湘A12345', '蓝色', '', '2026-12-27', '2028-01-12', fixed_space_no='B1-A-001')
        self.win.qls.setCurrentIndex(2)
        self.win.show_all_dada()

        t = self.win.data_manage_page.tableWidget
        self.assertEqual(t.columnCount(), 11)
        for c in range(11):
            self.assertFalse(t.isColumnHidden(c), f'第 {c+1} 列不应被隐藏')
        headers = [t.horizontalHeaderItem(c).text() for c in range(11)]
        self.assertEqual(headers[6], '固定车位')
        self.assertEqual(headers[7], '业主姓名')
        self.assertEqual(headers[8], '业主电话')
        self.assertEqual(t.item(0, 6).text(), 'B1-A-001')

        rt = self.win.rec_record_page.tableWidget
        self.win.show_all_rec_dada()
        self.assertEqual(rt.columnCount(), 9)
        for c in range(9):
            self.assertFalse(rt.isColumnHidden(c), f'记录表第 {c+1} 列不应被隐藏')
        self.assertIn('车位', rt.horizontalHeaderItem(6).text())

    def test_2_main_window_freely_resizable(self):
        self.assertGreaterEqual(self.win.maximumWidth(), 10000)
        self.assertGreaterEqual(self.win.maximumHeight(), 10000)
        self.assertLess(self.win.minimumWidth(), 1250)
        for w, h in ((1500, 950), (1050, 700), (1300, 820)):
            self.win.resize(w, h)
            self.app.processEvents()
            self.assertEqual(self.win.width(), w)
            self.assertEqual(self.win.height(), h)
            self.assertGreater(self.win.data_manage_page.tableWidget.width(), 200)

    def test_3_info_entry_form_no_overlap_and_resizes(self):
        ie = self.win.info_entry_page
        self.win.qls.setCurrentIndex(1)
        self.win.resize(1600, 950)
        self.app.processEvents()
        self.assertGreater(ie.width(), 900)

        form_lay = ie.verticalLayout
        rows_geom = []
        for r in range(form_lay.count()):
            hbox = form_lay.itemAt(r).layout()
            self.assertIsNotNone(hbox, f'第 {r} 行缺少表单布局')
            lbl = hbox.itemAt(0).widget()
            wgt = hbox.itemAt(1).widget()
            self.assertGreater(wgt.width(), 70)
            rows_geom.append((lbl.geometry(), wgt.geometry()))
        for i in range(len(rows_geom) - 1):
            self.assertLess(rows_geom[i][0].bottom(), rows_geom[i + 1][0].top(),
                            f'第 {i+1} 行与第 {i+2} 行标签发生重叠')

        self.win.resize(self.win.minimumWidth(), self.win.minimumHeight())
        self.app.processEvents()
        self.assertLess(ie.layoutWidget.geometry().bottom(), ie.saveBtn.geometry().top() + 1)

    def test_4_messagebox_text_fits_and_resizable(self):
        long_text = (
            '湘A12345 车辆信息登记成功！\n'
            '颜色：蓝色\n'
            '有效期：2026-12-27 至 2028-01-12\n'
            '导出路径：C:\\Users\\kjn\\Downloads\\白名单导出文件名称很长的一段测试路径_2026-12-27_154500.xlsx'
        )
        box = ui_dialogs._build_box(self.win, '保存成功', long_text, QMessageBox.Icon.Information, QMessageBox.StandardButton.Ok)
        box.layout().activate()
        self.app.processEvents()
        lbl = box.findChild(QLabel, 'appMsgLabel')
        self.assertIsNotNone(lbl)
        # 自定义弹窗里标签高度必须 >= heightForWidth(当前宽度)，完整装下所有换行文字
        self.assertGreaterEqual(lbl.height(), lbl.heightForWidth(lbl.width()))
        # 按钮存在且可见区域足够（不再有按钮跑出窗口外的情况）
        from PyQt6.QtWidgets import QPushButton
        btns = box.findChildren(QPushButton)
        self.assertTrue(len(btns) >= 1)
        for b in btns:
            self.assertLess(b.geometry().bottom(), box.height())
            self.assertGreaterEqual(b.width(), 70)
        icon_lbl = box.findChild(QLabel, 'appMsgIconLabel')
        if icon_lbl is not None:
            self.assertLess(icon_lbl.height(), 48)
        self.assertNotEqual(box.layout().sizeConstraint(), QLayout.SizeConstraint.SetFixedSize)
        self.assertTrue(box.isSizeGripEnabled())
        box.resize(700, 500)
        self.app.processEvents()
        self.assertEqual(box.width(), 700)
        self.assertEqual(box.height(), 500)
        box.close()
        box.deleteLater()

    def test_5_static_question_and_info_return_semantics(self):
        orig_exec = ui_dialogs._AppMsgDialog.exec
        def fake_exec(qbox):
            btns = qbox.findChildren(QPushButton)
            for b in btns:
                if b.text() == '是':
                    b.click()
                    return 1
            for b in btns:
                if b.text() == '确定':
                    b.click()
                    return 1
            return 0
        ui_dialogs._AppMsgDialog.exec = fake_exec
        try:
            r1 = QMessageBox.question(None, '确认语义', '确定要执行吗？', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            self.assertEqual(int(r1), int(QMessageBox.StandardButton.Yes))
            r2 = QMessageBox.information(None, '提示', '操作完成')
            self.assertEqual(int(r2), int(QMessageBox.StandardButton.Ok))
        finally:
            ui_dialogs._AppMsgDialog.exec = orig_exec


if __name__ == '__main__':
    unittest.main()
