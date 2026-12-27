# -*- coding: utf-8 -*-
"""车位可视化与闭环操作专项测试（全部使用临时隔离数据库与配置，不触碰真实 data/parking.db）"""
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from PyQt6.QtWidgets import QApplication, QMessageBox

from db_manager import DatabaseManager
from settings import SettingsManager
from business_service import ParkingService
from space_visual_page import SpaceVisualPage
from test_p0_fixes import _DummyUDP


class TestSpaceVisualPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)
        cls.tmp_root = tempfile.TemporaryDirectory()
        cls.case_idx = 0
        cls.page = None
        cls._msg_patches = [
            mock.patch.object(QMessageBox, 'about', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'information', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'warning', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'critical', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Yes),
        ]
        for p in cls._msg_patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls._msg_patches):
            p.stop()
        if cls.page is not None:
            cls.page._timer.stop()
            cls.page.close()
            cls.page.deleteLater()
        cls.tmp_root.cleanup()

    def setUp(self):
        TestSpaceVisualPage.case_idx += 1
        case_dir = os.path.join(self.tmp_root.name, f'case_{self.case_idx}')
        os.makedirs(case_dir, exist_ok=True)
        self.db = DatabaseManager(os.path.join(case_dir, 'parking.db'))
        self.sm = SettingsManager(os.path.join(case_dir, 'settings.json'))
        self.service = ParkingService(self.db, self.sm)
        if self.page is None:
            self.page = SpaceVisualPage(self.db, self.sm, service=self.service)
            self.page._timer.stop()
        else:
            self.page.db = self.db
            self.page.settings_mgr = self.sm
            self.page.service = self.service
            self.page.on_data_changed = None
        self.page.current_floor = None
        self.page.selected_space_no = None
        self.page.highlight_space_no = None
        self.page.status_filter_combo.setCurrentIndex(0)
        self.page.plate_input.clear()
        self.page.search_plate_edit.clear()
        self.page.refresh(preserve=False)

    def test_01_floor_switch_and_overview_counts(self):
        p = self.page
        self.assertEqual(p.current_floor, 'B1')
        self.assertIn('', p.floor_buttons)
        self.assertIn('B1', p.floor_buttons)
        self.assertIn('B2', p.floor_buttons)
        b1_visible_cards = sum(1 for info in p.zone_cards.values() if not info['card'].isHidden())
        self.assertEqual(b1_visible_cards, 4)
        self.assertEqual(len(p.space_buttons), 400)
        self.assertEqual(p.card_labels['total'].text(), '400')
        self.assertEqual(p.card_labels['free'].text(), '400')

        # 切到全部楼层后，即使触发自动刷新逻辑也保持全部楼层不弹回
        p.select_floor('')
        self.assertEqual(p.current_floor, '')
        self.assertTrue(all(not info['card'].isHidden() for info in p.zone_cards.values()))
        p.refresh(preserve=True)
        self.assertEqual(p.current_floor, '')

        # 筛选只看空闲/只看占用
        self.db.create_entry('湘B11111', '蓝色', vehicle_type='外来车辆', space_no='B1-A-001', allocate_space=True)
        p.refresh(preserve=True)
        p.status_filter_combo.setCurrentIndex(2)  # 只看已占用
        visible_occ = [s for s, b in p.space_buttons.items() if not b.isHidden() and b.property('status') == 'occupied']
        self.assertEqual(visible_occ, ['B1-A-001'])

    def test_02_park_leave_billing_loop_consistent_with_reconcile(self):
        p = self.page
        p.select_space('B1-A-005')
        self.assertTrue(p.btn_park.isEnabled())
        self.assertFalse(p.btn_leave.isEnabled())
        p.plate_input.setText('湘C56789')
        self.assertTrue(p.park_selected_space())

        sp = self.db.get_space('B1-A-005')
        self.assertEqual(sp['status'], 'occupied')
        self.assertEqual(sp['plate_number'], '湘C56789')
        self.assertGreater(int(sp['record_id']), 0)
        rec = self.db.get_record_by_id(sp['record_id'])
        self.assertIsNone(rec['exit_time'])
        self.assertEqual(rec['space_no'], 'B1-A-005')
        self.assertIn('湘C56789', p.space_buttons['B1-A-005'].text())
        self.assertIn('#e74c3c', p.space_buttons['B1-A-005'].styleSheet())
        self.assertFalse(p.btn_park.isEnabled())
        self.assertTrue(p.btn_leave.isEnabled())
        # B1-A 区剩余 49
        self.assertIn('剩余车位：49 / 50', p.zone_cards['B1-A']['free_big_lbl'].text())

        # 重复停入同一占用中车位应失败保护
        self.assertTrue(self._create_should_fail('B1-A-005', '湘C56789'))

        # 驶离结算：闭合出入记录、计算费用、释放车位
        self.assertTrue(p.leave_selected_space())
        sp_after = self.db.get_space('B1-A-005')
        self.assertEqual(sp_after['status'], 'free')
        rec_after = self.db.get_record_by_id(rec['id'])
        self.assertIsNotNone(rec_after['exit_time'])
        self.assertGreaterEqual(float(rec_after['fee']), 0.0)
        # 对账后不回跳（闭环一致的核心验证）
        self.db.reconcile_spaces()
        self.assertEqual(self.db.get_space('B1-A-005')['status'], 'free')

    def _create_should_fail(self, space_no, plate):
        try:
            self.db.create_entry(plate, '蓝色', vehicle_type='模拟车辆', space_no=space_no, allocate_space=True)
            return False
        except ValueError:
            return True

    def test_03_reserved_and_fault_protection(self):
        self.db.add_registered('湘D00001', '蓝色', register_date='2026-12-01', expire_date='2027-12-01',
                               fixed_space_no='B1-A-010')
        p = self.page
        p.refresh(preserve=True)
        p.select_space('B1-A-010')
        self.assertEqual(p.space_buttons['B1-A-010'].property('status'), 'reserved')
        self.assertIn('#8e44ad', p.space_buttons['B1-A-010'].styleSheet())
        self.assertFalse(p.btn_park.isEnabled())
        # 非绑定车占月租预留位被拒绝
        self.assertTrue(self._create_should_fail('B1-A-010', '湘Z99999'))

        # 空闲车位设故障 -> 不可停入 -> 恢复空闲
        p.select_space('B1-A-020')
        self.assertTrue(p.toggle_fault_selected_space())
        self.assertEqual(self.db.get_space('B1-A-020')['status'], 'fault')
        self.assertIn('#7f8c8d', p.space_buttons['B1-A-020'].styleSheet())
        p.plate_input.setText('湘E22222')
        self.assertFalse(p.park_selected_space())
        self.assertTrue(p.toggle_fault_selected_space())
        self.assertEqual(self.db.get_space('B1-A-020')['status'], 'free')

        # 占用中车位不可直接设故障
        self.db.create_entry('湘F33333', '蓝色', vehicle_type='外来车辆', space_no='B1-A-021', allocate_space=True)
        p.refresh(preserve=True)
        p.select_space('B1-A-021')
        self.assertFalse(p.btn_fault.isEnabled())
        self.assertFalse(p.toggle_fault_selected_space())

    def test_04_cross_floor_find_car_and_recommend_free(self):
        p = self.page
        self.assertEqual(p.current_floor, 'B1')
        self.db.create_entry('湘G77777', '绿色', vehicle_type='外来车辆', space_no='B2-C-018', allocate_space=True)
        p.refresh(preserve=True)
        self.assertTrue(p.find_car_by_plate('湘g77777'))
        self.assertEqual(p.current_floor, 'B2')
        self.assertEqual(p.selected_space_no, 'B2-C-018')
        self.assertEqual(p.highlight_space_no, 'B2-C-018')
        self.assertIn('B2-C-018', p.guide_label.text())
        self.assertIn('寻车路线参考', p.guide_label.text())
        self.assertIn('#f1c40f', p.space_buttons['B2-C-018'].styleSheet())

        self.assertFalse(p.find_car_by_plate('湘ZZZZZ'))
        rec = p.recommend_free_space()
        self.assertTrue(rec)
        self.assertEqual(self.db.get_space(rec)['status'], 'free')

    def test_05_zone_capacity_create_delete_and_settings_sync(self):
        p = self.page
        # 调整容量 +10
        p.zone_cards['B1-A']['cap_spin'].setValue(60)
        self.assertTrue(p.apply_zone_capacity('B1-A'))
        self.assertEqual(len(self.db.list_spaces(zone_code='B1-A')), 60)
        self.assertEqual(self.db.get_total_space_capacity(), 410)
        self.assertEqual(int(self.sm.settings['total_spaces']), 410)

        # 缩减到覆盖非空闲车位时保护拒绝（先占用 B1-A-058）
        self.db.create_entry('湘H55555', '蓝色', vehicle_type='外来车辆', space_no='B1-A-058', allocate_space=True)
        p.zone_cards['B1-A']['cap_spin'].setValue(50)
        self.assertFalse(p.apply_zone_capacity('B1-A'))
        self.assertEqual(len(self.db.list_spaces(zone_code='B1-A')), 60)
        self.assertEqual(p.zone_cards['B1-A']['cap_spin'].value(), 60)

        # 新增 B3 层 C 区 20 个车位，楼层按钮自动出现 B3 且切到 B3
        self.assertTrue(p.create_zone('B3-C', 'B3', '', 20))
        self.assertIn('B3', p.floor_buttons)
        self.assertEqual(p.current_floor, 'B3')
        self.assertFalse(p.zone_cards['B3-C']['card'].isHidden())
        self.assertTrue(p.zone_cards['B1-A']['card'].isHidden())
        self.assertEqual(self.db.get_total_space_capacity(), 430)
        self.assertEqual(int(self.sm.settings['total_spaces']), 430)

        # 重复编码创建失败
        self.assertFalse(p.create_zone('B3-C', 'B3', '', 10))
        # 非法编码失败
        self.assertFalse(p.create_zone('错误编码!', 'B4', '', 10))

        # 空闲区可删除
        self.assertTrue(p.delete_zone('B3-C', confirm=False))
        self.assertEqual(self.db.get_total_space_capacity(), 410)
        self.assertNotIn('B3', p.floor_buttons)

    def test_06_batch_simulation_never_touches_real_records(self):
        real_id = self.db.create_entry('湘A12345', '蓝色', vehicle_type='登记车辆', allocate_space=True)
        self.page.refresh(preserve=True)
        entered = self.page.simulate_batch_entry(5)
        self.assertEqual(len(entered), 5)
        exited = self.page.simulate_batch_exit(5)
        self.assertEqual(len(exited), 5)
        # 模拟车全部闭合出场
        for p in entered:
            open_rec = self.db.find_open_entry(p)
            self.assertIsNone(open_rec)
        # 真实登记车辆记录完全未被触碰，仍保持未闭合在场
        real_rec = self.db.get_record_by_id(real_id)
        self.assertIsNone(real_rec['exit_time'])
        self.assertEqual(self.db.find_open_entry('湘A12345')['id'], real_id)

    def test_07_zone_create_dialog_values(self):
        from space_visual_page import ZoneCreateDialog
        dlg = ZoneCreateDialog(['B1', 'B2'])
        dlg.floor_combo.setCurrentText('B3')
        dlg.zone_code_edit.setText('a')
        dlg.zone_name_edit.setText('')
        dlg.capacity_spin.setValue(35)
        code, floor, name, cap = dlg.values()
        self.assertEqual(code, 'B3-A')
        self.assertEqual(floor, 'B3')
        self.assertTrue(name)
        self.assertEqual(cap, 35)
        dlg.close()
        dlg.deleteLater()


class TestSpacePageMainWindowIntegration(unittest.TestCase):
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
        cls.app.processEvents()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.space_page._timer.stop()
            cls.win.close()
        except Exception:
            pass
        for p in reversed(cls._patches):
            p.stop()
        cls.tmp_ctx.cleanup()

    def test_01_nav_integration_and_decision_sync(self):
        win = self.win
        self.assertIs(win.qls.widget(7), win.space_page)
        self.assertIs(win.qls.widget(0), win.recognition_page)
        self.assertIs(win.qls.widget(2), win.data_manage_page)
        self.assertIs(win.qls.widget(3), win.rec_record_page)
        self.assertIs(win.qls.widget(5), win.stats_page)
        self.assertIs(win.qls.widget(6), win.settings_page)

        # 模拟点击侧边导航按钮切换到车位可视化
        win.space_btn.click()
        self.app.processEvents()
        self.assertEqual(win.qls.currentIndex(), 7)

        # 手动停入一辆车后同步刷新出入记录缓存（模拟车位页数据变动回调）
        win.space_page.select_space('B1-A-003')
        win.space_page.plate_input.setText('湘J66666')
        self.assertTrue(win.space_page.park_selected_space())
        rec_plates = list(win.recognition_rec_csv_data['车辆牌照']) if '车辆牌照' in win.recognition_rec_csv_data else []
        self.assertIn('湘J66666', rec_plates)

        # 模拟识别业务决策触发联动刷新（_apply_decision 不抛异常）
        from business_service import Decision
        d = Decision(
            plate_number='湘J66666', plate_color='蓝色', vehicle_type='外来车辆',
            is_registered=False, access_granted=True, should_open_gate=False,
            message='已停入', space_no='B1-A-003', zone_name='地下一层A区'
        )
        win.space_page.show()
        win._apply_decision(d, source='video')
        self.assertIn('湘J66666', win.space_page.space_buttons['B1-A-003'].text())


if __name__ == '__main__':
    unittest.main()
