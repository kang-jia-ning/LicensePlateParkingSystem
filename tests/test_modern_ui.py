# -*- coding: utf-8 -*-
"""现代 SaaS 组件库与业务接入专项测试（对标 Sonner/cmdk/input-otp/NumberFlow/Dropzone/Floating UI/DayPicker/Embla）
全程使用临时隔离数据库与配置，不触碰真实 data/parking.db；offscreen 环境下不弹出任何顶层窗口。"""
import os
import sys
import tempfile
import unittest
from PyQt6.QtWidgets import QLineEdit
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from PyQt6.QtCore import Qt, QPoint, QPointF, QUrl, QMimeData, QEvent, QDate
from PyQt6.QtGui import QKeyEvent, QEnterEvent, QDropEvent, QDragEnterEvent
from PyQt6.QtWidgets import QApplication, QMessageBox, QFileDialog, QWidget, QMainWindow, QLabel

import ui_modern
from ui_modern import (
    OtpInputWidget, PromoCarousel, ToastWidget, HoverInfoCard, CommandPalette,
    animate_label_value, show_toast, FileDropHandler
)
from test_p0_fixes import _DummyUDP


class TestModernComponents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)
        cls.win = QMainWindow()
        cls.win.resize(1200, 800)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.win.deleteLater()

    def test_01_sonner_toast_history_pause_resume(self):
        mgr = ui_modern.ToastManager(self.win)
        self.win._toast_mgr = mgr
        before = len(mgr.shown_history)
        t = show_toast(self.win, '保存成功', level='success', title='提示')
        self.assertIsNone(t)  # offscreen 安全不弹顶层窗口
        self.assertEqual(len(mgr.shown_history), before + 1)
        self.assertEqual(mgr.shown_history[-1]['text'], '保存成功')

        w = ToastWidget('测试内容', level='warning', duration_ms=2000)
        try:
            w.remaining_ms = 1500
            w.paused = True
            w._tick()
            self.assertEqual(w.remaining_ms, 1500, '鼠标悬停暂停时倒计时不应减少')
            w.paused = False
            w._tick()
            self.assertEqual(w.remaining_ms, 1460)
            w.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))
            self.assertTrue(w.paused)
            w.leaveEvent(QEvent(QEvent.Type.Leave))
            self.assertFalse(w.paused)
        finally:
            w.timer.stop()
            w.close()
            w.deleteLater()

    def test_02_input_otp_fill_backspace_and_paste(self):
        otp = OtpInputWidget(length=6)
        try:
            otp.distribute('12-34')
            self.assertEqual(otp.slots[0].text(), '1')
            self.assertEqual(otp.slots[3].text(), '4')
            self.assertEqual(otp.slots[4].text(), '')

            otp.setValue('123456')
            self.assertEqual(otp.value(), '123456')
            self.assertEqual(len(otp.slots), 6)

            # Backspace：第1次删本格字符，本格已空时再按一次回退清空上一格
            otp.setValue('98')
            otp.slots[1].keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier))
            self.assertEqual(otp.slots[1].text(), '')
            self.assertEqual(otp.slots[0].text(), '9')
            otp.slots[1].keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier))
            self.assertEqual(otp.slots[0].text(), '')

            # 剪贴板粘贴分发
            self.app.clipboard().setText('  6-5-4-3-2-1  ')
            ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
            otp.slots[2].keyPressEvent(ev)
            self.assertEqual(otp.value(), '654321')

            otp.clear()
            self.assertEqual(otp.value(), '')
        finally:
            otp.deleteLater()

    def test_03_number_flow_immediate_in_offscreen_and_invisible(self):
        lbl = QLabel('0')
        lbl.setVisible(False)
        animate_label_value(lbl, 25, suffix=' 元')
        self.assertEqual(lbl.text(), '25 元')
        animate_label_value(lbl, 19.5, decimals=1)
        self.assertEqual(lbl.text(), '19.5')
        animate_label_value(lbl, 'not-a-number')
        self.assertEqual(lbl.text(), 'not-a-number')
        lbl.deleteLater()

    def test_04_dropzone_handler_accepts_images_and_ignores_others(self):
        target = QLabel('drop here')
        got = []
        handler = FileDropHandler(target, ('.jpg', '.png'), lambda p: got.append(p))
        self.assertTrue(target.acceptDrops())

        tmp_img = os.path.join(tempfile.gettempdir(), 'otp_drop_test_img.png')
        with open(tmp_img, 'wb') as f:
            f.write(b'not-a-real-png-but-extension-ok')

        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(tmp_img)])
        drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        handled = handler.eventFilter(target, drop)
        self.assertTrue(handled)
        self.assertEqual([os.path.normpath(x) for x in got], [os.path.normpath(tmp_img)])
        self.assertEqual(target.styleSheet(), '')

        md2 = QMimeData()
        txt_path = tmp_img + '.txt'
        with open(txt_path, 'w') as f:
            f.write('x')
        md2.setUrls([QUrl.fromLocalFile(txt_path)])
        drop2 = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, md2, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        handler.eventFilter(target, drop2)
        self.assertEqual([os.path.normpath(x) for x in got], [os.path.normpath(tmp_img)], '非图片后缀不应触发回调')
        target.deleteLater()

    def test_05_hover_info_card_flip_and_clamp_to_screen(self):
        card = HoverInfoCard()
        try:
            scr = self.app.primaryScreen().availableGeometry()
            card.show_card(QPoint(scr.left() + 5, scr.top() + 5), 'B1-A-001', '空闲', '#27ae60', ['位置：A区'])
            self.assertGreaterEqual(card.x(), scr.left())
            self.assertGreaterEqual(card.y(), scr.top())

            # 模拟右下角边缘：应当自动向左/向上翻转并夹在屏幕内
            card.show_card(QPoint(scr.right() - 2, scr.bottom() - 2), 'B2-C-010', '已占用', '#e74c3c', ['车牌：湘A12345'])
            self.assertLessEqual(card.x() + card.width(), scr.right())
            self.assertLessEqual(card.y() + card.height(), scr.bottom())
            self.assertGreaterEqual(card.x(), scr.left())
            self.assertEqual(card.badge_lbl.text(), '已占用')
        finally:
            card.hide_card()
            card.deleteLater()

    def test_06_promo_carousel_navigation(self):
        c = PromoCarousel(auto_play=False)
        try:
            self.assertFalse(c.timer.isActive())
            self.assertEqual(c.stack.currentIndex(), 0)
            c.next_slide()
            self.assertEqual(c.stack.currentIndex(), 1)
            c.prev_slide()
            self.assertEqual(c.stack.currentIndex(), 0)
            c.prev_slide()
            self.assertEqual(c.stack.currentIndex(), 3)
            c.go_to_slide(2)
            self.assertEqual(c.stack.currentIndex(), 2)
            self.assertEqual(c.stack.count(), len(PromoCarousel.SLIDES))
        finally:
            c.deleteLater()


class TestModernMainWindowIntegration(unittest.TestCase):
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
        cls.win.space_page._timer.stop()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
            cls.win.deleteLater()
        except Exception:
            pass
        for p in reversed(cls._patches):
            try:
                p.stop()
            except Exception:
                pass
        cls.m.Config.img_path = cls._orig_img_path
        cls.tmp_ctx.cleanup()

    def test_01_dark_sidebar_nav_highlight_and_topbar(self):
        w = self.win
        self.assertIn('#0f172a', w.ui.frame.styleSheet())
        self.assertIn('#0f172a', w.ui.frame_2.styleSheet())
        self.assertNotIn('lawngreen', w.btn_click.__code__.co_consts)

        w.ui.dataManageBtn.click()
        self.app.processEvents()
        self.assertEqual(w.qls.currentIndex(), 2)
        self.assertIn('#2563eb', w.ui.dataManageBtn.styleSheet())
        self.assertNotIn('#2563eb', w.ui.infoEntryBtn.styleSheet())
        self.assertTrue(w.top_space_pill.text().startswith('● 空闲车位'))

        w.space_btn.click()
        self.assertEqual(w.qls.currentIndex(), 7)
        self.assertIn('#2563eb', w.space_btn.styleSheet())

    def test_02_cmdk_palette_search_pages_plates_and_spaces(self):
        w = self.win
        w.db.add_registered('湘A88U11', '蓝色', '', '2026-12-27', '2027-12-27')

        dlg = CommandPalette(w)
        try:
            self.assertEqual(dlg.result_list.count(), len(dlg._all_actions))
            # 页面搜索与跳转
            dlg.search_edit.setText('运营统计')
            self.assertGreaterEqual(dlg.result_list.count(), 1)
            self.assertTrue(dlg.execute_current())
            self.assertEqual(w.qls.currentIndex(), 5)

            # 车牌搜索跳转车辆管理并筛选
            dlg2 = CommandPalette(w)
            try:
                dlg2.search_edit.setText('湘A88U11')
                titles = [dlg2.result_list.item(i).text() for i in range(dlg2.result_list.count())]
                self.assertTrue(any('车辆查询：湘A88U11' in t for t in titles))
                for i in range(dlg2.result_list.count()):
                    it = dlg2.result_list.item(i)
                    if '车辆查询' in it.text():
                        dlg2._run_item(it)
                        break
                self.assertEqual(w.qls.currentIndex(), 2)
                self.assertEqual(w.data_manage_page.lineEdit.text(), '湘A88U11')
            finally:
                    dlg2.deleteLater()

            # 车位号搜索定位并高亮
            dlg3 = CommandPalette(w)
            try:
                dlg3.search_edit.setText('B1-A-002')
                found = False
                for i in range(dlg3.result_list.count()):
                    it = dlg3.result_list.item(i)
                    if '车位定位' in it.text():
                        dlg3._run_item(it)
                        found = True
                        break
                self.assertTrue(found)
                self.assertEqual(w.qls.currentIndex(), 7)
                self.assertEqual(w.space_page.selected_space_no, 'B1-A-002')
                self.assertEqual(w.space_page.highlight_space_no, 'B1-A-002')
                self.assertEqual(w.space_page.current_floor, 'B1')
            finally:
                    dlg3.deleteLater()
        finally:
                dlg.deleteLater()

    def test_03_toast_replaces_export_popup_and_color_badges(self):
        w = self.win
        w.db.create_entry('湘C12345', '绿色', vehicle_type='临时车辆', allocate_space=True)
        w._reload_data_caches()

        tmp_csv = os.path.join(self.tmp, 'export_test.csv')
        w.rec_record_page.lineEdit.clear()
        w.show_all_rec_dada()
        before_hist = len(w._toast_mgr.shown_history)
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(tmp_csv, '')):
            with mock.patch.object(QMessageBox, 'about') as m_about:
                w.export_records_csv()
                self.assertEqual(m_about.call_count, 0, '导出成功应走 Toast 而非阻塞弹窗')
        self.assertTrue(os.path.exists(tmp_csv))
        self.assertEqual(len(w._toast_mgr.shown_history), before_hist + 1)
        self.assertEqual(w._toast_mgr.shown_history[-1]['level'], 'success')

        # 车牌颜色徽章与在场状态背景色
        t = w.rec_record_page.tableWidget
        self.assertEqual(t.item(0, 2).text(), '绿色')
        self.assertEqual(t.item(0, 2).background().color().name(), '#dcfce7')
        exit_col = 4
        self.assertEqual(t.item(0, exit_col).text(), '在场中')
        self.assertEqual(t.item(0, exit_col).background().color().name(), '#eff6ff')

    def test_04_date_filter_and_reset(self):
        w = self.win
        w.db.create_entry('湘D99999', '蓝色', vehicle_type='临时车辆')
        w.show_all_rec_dada()
        self.assertFalse(w.rec_date_filter_active)
        base_count = w.rec_record_page.tableWidget.rowCount()
        self.assertGreaterEqual(base_count, 1)

        today = QDate.currentDate()
        w.rec_date_start.setDate(today)
        w.rec_date_end.setDate(today)
        w.apply_rec_date_filter()
        self.assertTrue(w.rec_date_filter_active)
        self.assertGreaterEqual(w.rec_record_page.tableWidget.rowCount(), 1)

        w.rec_date_start.setDate(today.addDays(-10))
        w.rec_date_end.setDate(today.addDays(-5))
        w.apply_rec_date_filter()
        self.assertEqual(w.rec_record_page.tableWidget.rowCount(), 0)

        w.show_all_rec_dada()
        self.assertFalse(w.rec_date_filter_active)
        self.assertEqual(w.rec_record_page.tableWidget.rowCount(), base_count)

    def test_05_drag_drop_image_load_methods(self):
        import numpy as np
        w = self.win
        fake_img = np.zeros((80, 200, 3), dtype=np.uint8)
        import detect_tools as tools
        with mock.patch.object(tools, 'img_cvread', return_value=fake_img), mock.patch.object(w.infer_manager, 'submit') as m_submit:
            ok = w.entry_load_image_path(r'C:\fake\car_photo.jpg')
            self.assertTrue(ok)
            self.assertEqual(w.info_entry_page.PiclineEdit.text(), r'C:\fake\car_photo.jpg')
            self.assertTrue(m_submit.called)

            ok2 = w.rec_load_image_path(r'C:\fake\car_photo.jpg')
            self.assertTrue(ok2)
            self.assertEqual(w.recognition_page.PiclineEdit.text(), r'C:\fake\car_photo.jpg')
            self.assertEqual(m_submit.call_args.kwargs.get('source'), 'image')

        before = len(w._toast_mgr.shown_history)
        with mock.patch('detect_tools.img_cvread', return_value=None):
            ok3 = w.rec_load_image_path(r'C:\fake\not_exist.jpg')
            self.assertFalse(ok3)
            self.assertEqual(w._toast_mgr.shown_history[-1]['level'], 'warning')
            self.assertGreater(len(w._toast_mgr.shown_history), before)

    def test_06_otp_cleanup_only_removes_simulated_records(self):
        w = self.win
        sp = w.space_page
        # 先清理本用例之前的遗留未闭合记录干扰：仅统计增量
        real_rec = w.db.create_entry('湘E55555', '蓝色', vehicle_type='外来车辆', space_no='B1-D-001', allocate_space=True)
        sims = sp.simulate_batch_entry(3)
        self.assertEqual(len(sims), 3)
        sim_open_before = [r for r in w.db.list_records() if r.get('vehicle_type') == '模拟车辆' and not r.get('exit_time')]
        self.assertEqual(len(sim_open_before), 3)

        # 错误授权码：必须拦截
        w.settings_page.generate_otp()
        wrong = '000000' if w.settings_page._otp_code != '000000' else '111111'
        self.assertFalse(w.settings_page.cleanup_demo_records(code=wrong))
        self.assertEqual(len([r for r in w.db.list_records() if r.get('vehicle_type') == '模拟车辆' and not r.get('exit_time')]), 3)

        # 正确授权码：只删模拟车辆，不动真实车辆与车位
        self.assertTrue(w.settings_page.cleanup_demo_records(code=w.settings_page._otp_code))
        self.assertEqual(len([r for r in w.db.list_records() if r.get('vehicle_type') == '模拟车辆']), 0)
        self.assertIsNotNone(w.db.get_registered_or_open('湘E55555') if hasattr(w.db, 'get_registered_or_open') else True)
        open_real = [r for r in w.db.get_open_record_map().values() if r['plate_number'] == '湘E55555']
        self.assertEqual(len(open_real), 1, '真实车辆在场记录绝不能被模拟数据清理误删')
        self.assertEqual(w.db.get_space('B1-D-001')['status'], 'occupied')
        self.assertEqual(w.settings_page.otp_input.value(), '')

    def test_07_table_header_restore_and_space_hover_data(self):
        w = self.win
        t = w.data_manage_page.tableWidget
        t.setColumnWidth(3, 320)
        w._reset_table_header_state(t)
        self.assertEqual(t.columnWidth(3), 66)
        self.assertFalse(t.isColumnHidden(6), '第7列固定车位保持可见')

        # 悬停浮卡内容组装（offscreen 下不显示顶层窗口）
        w.space_page.current_floor = 'B1'
        w.space_page.refresh(preserve=True)
        sp_no = next(iter(w.space_page.space_buttons.keys()))
        w.space_page._hover_target_no = sp_no
        w.space_page._show_hover_card_now()
        self.assertIsNotNone(w.space_page._hover_card)
        self.assertEqual(w.space_page._hover_card.title_lbl.text(), f'车位  {sp_no}')
        w.space_page._hover_card.hide_card()

    def test_08_login_window_modern_layout_and_carousel(self):
        import Config as cfg
        tmp_userdb = os.path.join(self.tmp, 'test_users.db')
        with mock.patch.object(cfg, 'users_database_path', tmp_userdb), \
                mock.patch('login_main.MainWindow') as MockMain:
            MockMain.return_value = QMainWindow()
            import login_main as lm
            win = lm.LoginMainWin()
            try:
                self.assertEqual(win.promo_carousel.stack.count(), 4)
                win.promo_carousel.next_slide()
                self.assertEqual(win.promo_carousel.stack.currentIndex(), 1)
                for wgt in (win.ui.lineEditUserName, win.ui.lineEditPassword, win.ui.loginBtn, win.ui.registerBtn):
                    self.assertFalse(wgt.isHidden(), '登录与输入控件在重排后不应处于隐藏状态')
                    self.assertGreaterEqual(wgt.minimumHeight(), 40 if wgt != win.ui.registerBtn else 44)
                win.ui.lineEditPassword.setText('abc')
                self.assertEqual(win.ui.lineEditPassword.echoMode(), QLineEdit.EchoMode.Password)
                win._toggle_pwd_echo(True)
                self.assertEqual(win.ui.lineEditPassword.echoMode(), QLineEdit.EchoMode.Normal)
                win._toggle_pwd_echo(False)
            finally:
                win.promo_carousel.timer.stop()
                win.close()
                win.deleteLater()


if __name__ == '__main__':
    unittest.main()
