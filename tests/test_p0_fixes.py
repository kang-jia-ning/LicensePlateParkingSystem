# -*- coding: utf-8 -*-
"""P0 修复专项测试：数据库层逻辑 + 隔离环境完整 MainWindow 按钮级测试"""
import csv
import datetime
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))

from PyQt6.QtWidgets import QApplication, QMessageBox, QFileDialog
from PyQt6.QtCore import Qt, QObject, pyqtSignal

from db_manager import DatabaseManager
from settings import SettingsManager
from business_service import ParkingService


class _DummyUDP(QObject):
    gate_status_changed = pyqtSignal(str, bool)
    command_sent = pyqtSignal(str, str)

    def __init__(self, *a, **kw):
        super().__init__()

    def start_server(self):
        return True

    def stop_server(self):
        pass

    def open_gate(self, *a, **kw):
        return True

    def close_gate(self, *a, **kw):
        return True

    def stop_gate(self, *a, **kw):
        return True


class P0DatabaseLogicTests(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp = self.tmp_ctx.name
        self.db = DatabaseManager(os.path.join(self.tmp, 'parking.db'))
        self.sm = SettingsManager(os.path.join(self.tmp, 'settings.json'))
        self.service = ParkingService(self.db, self.sm)
        self.t0 = datetime.datetime(2026, 12, 20, 8, 0, 0)

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def test_expired_registered_and_unregistered_exit_always_allowed(self):
        self.db.add_registered('湘A11111', '蓝色', '', '2025-01-01', '2026-01-01')  # 已过期
        d_in = self.service.process_plate('湘A11111', '蓝色', True, now=self.t0 - datetime.timedelta(days=30))
        # 过期车辆不允许入场，模拟其早期已在场内的记录
        self.db.create_entry('湘A11111', '蓝色', self.t0, '登记车辆')
        d_out = self.service.process_plate('湘A11111', '蓝色', False, now=self.t0 + datetime.timedelta(hours=2))
        self.assertTrue(d_out.access_granted)
        self.assertTrue(d_out.should_open_gate)
        self.assertFalse(d_out.should_close_gate)
        self.assertIn('登记已到期', d_out.message)
        self.assertEqual(d_out.fee, 10.0)  # 120 分钟 -> 2 小时 * 5 元
        self.assertIsNone(self.db.find_open_entry('湘A11111'))

        # 未登记车辆出场同样放行并按临时车提示
        self.service.settings_mgr.save({'allow_unregistered_entry': True})
        self.service.process_plate('粤B22222', '蓝色', True, now=self.t0)
        self.service.settings_mgr.save({'allow_unregistered_entry': False})
        d2 = self.service.process_plate('粤B22222', '蓝色', False, now=self.t0 + datetime.timedelta(minutes=45))
        self.assertTrue(d2.access_granted)
        self.assertEqual(d2.fee, 5.0)
        self.assertIn('未登记车辆', d2.message)

    def test_update_record_with_recalc_and_invalid_time(self):
        rec_id = self.db.create_entry('湘C33333', '蓝色', '2026-12-20 08:00:00', '登记车辆')
        self.db.close_entry(rec_id, '2026-12-20 10:00:00', 120, 20.0)

        self.db.update_record_with_recalc(rec_id, {'外出时间': '2026-12-20 12:00:00'}, self.sm.settings)
        rec = self.db.get_records_by_ids([rec_id])[0]
        self.assertEqual(rec['duration_minutes'], 240)
        self.assertEqual(rec['fee'], 20.0)  # 4小时=20元，单日封顶20元

        # 外出早于进入：抛错且不污染数据库原值
        with self.assertRaises(ValueError):
            self.db.update_record_with_recalc(rec_id, {'外出时间': '2026-12-20 07:00:00'}, self.sm.settings)
        rec_after = self.db.get_records_by_ids([rec_id])[0]
        self.assertEqual(rec_after['exit_time'], '2026-12-20 12:00:00')

        # 清空外出时间代表恢复为在场
        self.db.update_record_with_recalc(rec_id, {'外出时间': ''}, self.sm.settings)
        rec_open = self.db.get_records_by_ids([rec_id])[0]
        self.assertIsNone(rec_open['exit_time'])
        self.assertEqual(self.db.count_in_park(), 1)

    def test_archive_stale_open_entries_and_backup(self):
        old_dt = datetime.datetime.now() - datetime.timedelta(days=200)
        self.db.create_entry('川A00001', '蓝色', old_dt, '外来车辆')
        self.db.create_entry('川A00002', '蓝色', old_dt + datetime.timedelta(minutes=5), '外来车辆')
        recent_id = self.db.create_entry('川A00003', '蓝色', datetime.datetime.now(), '外来车辆')
        self.assertEqual(self.db.count_in_park(), 3)

        # 备份后修改主库，备份文件应保留原数据
        bak = self.db.backup_database()
        self.assertTrue(os.path.isfile(bak))
        import sqlite3
        bconn = sqlite3.connect(bak)
        try:
            bcnt = bconn.execute('SELECT COUNT(*) FROM parking_records').fetchone()[0]
        finally:
            bconn.close()
        self.assertEqual(bcnt, 3)

        archived = self.db.archive_stale_open_entries(older_than_hours=24, settings=self.sm.settings)
        self.assertEqual(archived, 2)
        self.assertEqual(self.db.count_in_park(), 1)
        self.assertIsNotNone(self.db.find_open_entry('川A00003'))
        self.assertIsNone(self.db.find_open_entry('川A00001'))


class P0MainWindowUITests(unittest.TestCase):
    """隔离完整窗口测试：临时库、Mock UDP、关闭语音、拦截弹窗"""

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
            mock.patch.object(QMessageBox, 'question', lambda *a, **kw: cls.question_reply),
        ]
        cls.question_reply = QMessageBox.StandardButton.Yes
        for p in cls._patches:
            p.start()
        cls.win = m.MainWindow()
        cls.win._reload_data_caches()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
        except Exception:
            pass
        for p in reversed(cls._patches):
            p.stop()
        cls.m.Config.img_path = cls._orig_img_path
        cls.tmp_ctx.cleanup()

    def setUp(self):
        P0MainWindowUITests.question_reply = QMessageBox.StandardButton.Yes
        db = self.win.db
        db.delete_registered_by_ids([r['id'] for r in db.list_registered()])
        db.delete_records_by_ids([r['id'] for r in db.list_records()])
        self.win.qls.setCurrentIndex(2)
        self.win.show_all_dada()
        self.win.qls.setCurrentIndex(3)
        self.win.show_all_rec_dada()
        self.win.clear_entry_show_info()
        self.win.qls.setCurrentIndex(2)

    # ---------------- 车辆录入 ----------------

    def test_entry_without_photo_and_green_color(self):
        p = self.win.info_entry_page
        self.win.qls.setCurrentIndex(1)
        p.lineEdit_2.setText('湘a88888')  # 小写也应自动转大写入库
        p.plateColorComboBox.setCurrentText('绿色')
        p.ownerNameEdit.setText('王五')
        p.ownerPhoneEdit.setText('13900001111')
        p.ownerAddressEdit.setText('张家界')
        self.win.org_photo_img = None
        self.win.save_data()

        rec = self.win.db.get_registered('湘A88888')
        self.assertIsNotNone(rec)
        self.assertEqual(rec['plate_color'], '绿色')
        self.assertEqual(rec['owner_name'], '王五')
        self.assertEqual(rec['owner_phone'], '13900001111')
        self.assertEqual(rec['photo_path'], '')
        # 保存成功后表单清空
        self.assertEqual(p.lineEdit_2.text(), '')

        # 同步到车辆管理页检查显示
        self.win.qls.setCurrentIndex(2)
        self.win.show_all_dada()
        t = self.win.data_manage_page.tableWidget
        self.assertEqual(t.rowCount(), 1)
        self.assertEqual(t.item(0, 0).text(), '1')  # 连续序号
        self.assertEqual(t.item(0, 2).text(), '绿色')
        self.assertEqual(t.item(0, self.m.DM_OWNER).text(), '王五')

    def test_entry_invalid_plate_rejected(self):
        p = self.win.info_entry_page
        for bad in ('非法123', '湘A123', 'A123456'):
            self.win.org_photo_img = None
            p.lineEdit_2.setText(bad)
            self.win.save_data()
            self.assertEqual(len(self.win.db.list_registered()), 0, f'非法车牌 {bad} 不应入库')

    def test_entry_duplicate_confirm_updates_existing(self):
        p = self.win.info_entry_page
        p.lineEdit_2.setText('湘B66666')
        self.win.save_data()
        old_id = self.win.db.get_registered('湘B66666')['id']

        p.lineEdit_2.setText('湘B66666')
        p.plateColorComboBox.setCurrentText('黄色')
        P0MainWindowUITests.question_reply = QMessageBox.StandardButton.Yes
        self.win.save_data()
        rec = self.win.db.get_registered('湘B66666')
        self.assertEqual(rec['id'], old_id)
        self.assertEqual(rec['plate_color'], '黄色')
        self.assertEqual(len(self.win.db.list_registered()), 1)

        # 选择 No 不更新
        p.lineEdit_2.setText('湘B66666')
        p.plateColorComboBox.setCurrentText('黑色')
        P0MainWindowUITests.question_reply = QMessageBox.StandardButton.No
        self.win.save_data()
        self.assertEqual(self.win.db.get_registered('湘B66666')['plate_color'], '黄色')

    def test_entry_draft_preserved_across_navigation(self):
        self.win.qls.setCurrentIndex(1)
        self.win.info_entry_page.lineEdit_2.setText('湘D55555')
        import numpy as np
        self.win.org_photo_img = np.zeros((100, 200, 3), dtype=np.uint8)
        # 模拟点击导航切换（sender 为按钮时检查草稿保留）
        self.win.qls.setCurrentIndex(0)
        self.win._reload_data_caches()
        self.win.qls.setCurrentIndex(1)
        self.assertEqual(self.win.info_entry_page.lineEdit_2.text(), '湘D55555')
        self.assertIsNotNone(self.win.org_photo_img)

    # ---------------- 车辆管理 ----------------

    def test_management_inline_save_all_fields_and_continuous_seq(self):
        self.win.db.add_registered('湘A11111', '蓝色', '', '2026-01-01', '2027-01-01')
        self.win.db.add_registered('湘A22222', '蓝色', '', '2026-01-01', '2027-01-01')
        self.win.db.add_registered('湘A33333', '蓝色', '', '2026-01-01', '2027-01-01')
        self.win.db.delete_registered_by_ids([self.win.db.get_registered('湘A11111')['id']])
        self.win.db.delete_registered_by_ids([self.win.db.get_registered('湘A22222')['id']])
        # 删除前两条后第三条 id 非1，测试序号与ID解耦
        self.win.data_manage_page.lineEdit.clear()
        self.win.data_search()  # 空搜索自动恢复全部
        t = self.win.data_manage_page.tableWidget
        self.assertEqual(t.item(0, 0).text(), '1')

        t.item(0, 2).setText('绿色')
        t.item(0, self.m.DM_OWNER).setText('张三')
        t.item(0, self.m.DM_PHONE).setText('13800138000')
        t.item(0, self.m.DM_ADDR).setText('怀化市')
        t.item(0, 5).setText('2028-05-01')
        self.win.save_data_change()

        rec = self.win.db.get_registered('湘A33333')
        self.assertEqual(rec['plate_color'], '绿色')
        self.assertEqual(rec['owner_name'], '张三')
        self.assertEqual(rec['owner_phone'], '13800138000')
        self.assertEqual(rec['owner_address'], '怀化市')
        self.assertEqual(rec['expire_date'], '2028-05-01')

        # 颜色非法校验失败且不写库
        t.item(0, 2).setText('彩虹色')
        self.win.save_data_change()
        self.assertEqual(self.win.db.get_registered('湘A33333')['plate_color'], '绿色')

    def test_management_delete_correct_row_and_photo_cleanup(self):
        os.makedirs(self.m.Config.img_path, exist_ok=True)
        db = self.win.db
        ids = []
        photo_paths = []
        for plate in ('湘C10001', '湘C10002', '湘C10003'):
            pp = os.path.join(self.m.Config.img_path, f'{plate}.jpg')
            with open(pp, 'wb') as f:
                f.write(b'fake-jpg')
            db.add_registered(plate, '蓝色', pp.replace('\\', '/'), '2026-01-01', '2027-01-01')
            ids.append(db.get_registered(plate)['id'])
            photo_paths.append(pp)
        # 再删除首个车辆制造跳号 ID 场景
        self.win.show_all_dada()
        t = self.win.data_manage_page.tableWidget
        # 列表按 id DESC 排列：第 0 行应为湘C10003，第 1 行应为湘C10002
        self.assertEqual(t.item(0, 1).text(), '湘C10003')
        t.clearSelection()
        t.selectRow(1)  # 选中第二行：湘C10002
        P0MainWindowUITests.question_reply = QMessageBox.StandardButton.Yes
        self.win.del_row_data()

        self.assertIsNone(db.get_registered('湘C10002'))
        self.assertIsNotNone(db.get_registered('湘C10001'))
        self.assertIsNotNone(db.get_registered('湘C10003'))
        self.assertFalse(os.path.exists(photo_paths[1]), '被删车辆的照片应一并清理')
        self.assertTrue(os.path.exists(photo_paths[0]))

    def test_management_edit_dialog_saves_owner_and_color(self):
        db = self.win.db
        db.add_registered('湘E88888', '蓝色', '', '2026-01-01', '2027-01-01')
        self.win.show_all_dada()
        t = self.win.data_manage_page.tableWidget
        t.selectRow(0)

        orig_exec = self.m.VehicleEditDialog.exec
        def fake_exec(dlg_self):
            dlg_self.color_combo.setCurrentText('绿色')
            dlg_self.owner_edit.setText('李四')
            dlg_self.phone_edit.setText('13712345678')
            return self.m.QDialog.DialogCode.Accepted
        with mock.patch.object(self.m.VehicleEditDialog, 'exec', fake_exec):
            self.win.change_data()
        rec = db.get_registered('湘E88888')
        self.assertEqual(rec['plate_color'], '绿色')
        self.assertEqual(rec['owner_name'], '李四')
        self.assertEqual(rec['owner_phone'], '13712345678')

    # ---------------- 出入记录 ----------------

    def test_records_edit_time_recalc_fee_and_search_empty_restores_all(self):
        db = self.win.db
        db.create_entry('湘F00001', '蓝色', '2026-12-20 08:00:00', '登记车辆')
        rid1 = db.find_open_entry('湘F00001')['id']
        db.close_entry(rid1, '2026-12-20 10:00:00', 120, 10.0)
        db.create_entry('湘F00002', '蓝色', '2026-12-21 08:00:00', '登记车辆')
        self.win.qls.setCurrentIndex(3)
        self.win.show_all_rec_dada()
        t = self.win.rec_record_page.tableWidget
        self.assertEqual(t.rowCount(), 2)
        self.assertEqual(t.item(0, 4).text(), '在场中')  # 未出场记录明确标识

        # 改已出场记录的外出时间
        target_row = None
        for r in range(t.rowCount()):
            if t.item(r, 1).text() == '湘F00001':
                target_row = r
                break
        t.item(target_row, 4).setText('2026-12-20 13:00:00')
        self.win.save_rec_data_change()
        rec = [x for x in db.list_records() if x['id'] == rid1][0]
        self.assertEqual(rec['exit_time'], '2026-12-20 13:00:00')
        self.assertEqual(rec['duration_minutes'], 300)
        self.assertEqual(rec['fee'], 20.0)
        # 刷新后表格显示的时长与费用同步更新
        self.assertEqual(t.item(target_row, self.m.RC_DUR).text(), '300')

        # 搜索过滤后，留空点搜索恢复全部
        self.win.rec_record_page.lineEdit.setText('湘F00001')
        self.win.record_search()
        self.assertEqual(t.rowCount(), 1)
        self.win.rec_record_page.lineEdit.clear()
        self.win.record_search()
        self.assertEqual(t.rowCount(), 2)

    def test_records_only_in_park_filter_export_and_archive_ui(self):
        db = self.win.db
        db.create_entry('湘G00001', '蓝色', '2026-12-20 08:00:00', '登记车辆')  # 7天前的超时未出场
        db.create_entry('湘G00002', '蓝色', datetime.datetime.now(), '登记车辆')  # 刚入场的正常在场
        self.win.show_all_rec_dada()
        t = self.win.rec_record_page.tableWidget
        self.assertEqual(t.rowCount(), 2)

        # 导出CSV
        csv_path = os.path.join(self.tmp, 'export_test.csv')
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(csv_path, '')):
            self.win.export_records_csv()
        with open(csv_path, encoding='utf-8-sig') as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 3)  # 表头 + 2行

        # 仅看在场筛选（当前2条都在场）
        self.win.only_in_park_check.setChecked(True)
        self.assertEqual(t.rowCount(), 2)
        self.win.show_all_rec_dada()
        self.assertFalse(self.win.only_in_park_check.isChecked())

        # 界面点击清理超时未出场：先备份再归档
        P0MainWindowUITests.question_reply = QMessageBox.StandardButton.Yes
        self.win.archive_stale_records_ui()
        self.assertEqual(db.count_in_park(), 1)
        self.assertIsNone(db.find_open_entry('湘G00001'))
        self.assertIsNotNone(db.find_open_entry('湘G00002'))
        backup_dir = os.path.join(os.path.dirname(db.db_path), 'backup')
        self.assertTrue(os.path.isdir(backup_dir) and len(os.listdir(backup_dir)) >= 1)


if __name__ == '__main__':
    unittest.main()
