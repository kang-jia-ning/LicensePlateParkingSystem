# -*- coding: utf-8 -*-
"""P4 专项测试：早高峰场景、连续进出、真实数据隔离与一键还原、识别性能面板与模型切换标签、响应式不重叠"""
import datetime
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QObject, pyqtSignal

import numpy as np

from db_manager import DatabaseManager
from settings import SettingsManager
from demo_simulator import DemoSimulator, SIM_VEHICLE_TYPE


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


class DemoSimulatorLogicTests(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp = self.tmp_ctx.name
        self.db = DatabaseManager(os.path.join(self.tmp, 'parking.db'))
        self.sm = SettingsManager(os.path.join(self.tmp, 'settings.json'))
        self.sim = DemoSimulator(self.db, self.sm)

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def _raw_counts(self):
        conn = sqlite3.connect(self.db.db_path)
        try:
            total_rec = conn.execute('SELECT COUNT(*) FROM parking_records').fetchone()[0]
            sim_rec = conn.execute('SELECT COUNT(*) FROM parking_records WHERE vehicle_type=?', (SIM_VEHICLE_TYPE,)).fetchone()[0]
            return total_rec, sim_rec
        finally:
            conn.close()

    def test_peak_scenario_triggers_tight_zones_and_assistant(self):
        self.db.create_entry('湘A11111', '蓝色', vehicle_type='外来车辆')
        before_total, _ = self._raw_counts()
        before_free = self.db.count_free_spaces()
        before_summary = self.db.today_summary()
        before_park = self.db.count_in_park()

        res = self.sim.generate_peak_scenario()
        self.assertGreater(res['added_records'], 100)

        zmap = {z['code']: z for z in self.db.get_zone_summary()}
        self.assertEqual(zmap['B1-A']['level'], '紧张')
        self.assertEqual(zmap['B1-B']['level'], '紧张')
        self.assertGreaterEqual(zmap['B1-A']['usage_rate'], 90.0)
        self.assertEqual(zmap['B2-D']['level'], '紧张')
        self.assertTrue(3 <= zmap['B2-D']['free_count'] <= 8)

        # 小助手在早高峰场景下能答出「紧张区域」预警
        from assistant.engine import AssistantEngine
        eng = AssistantEngine(self.db, self.sm)
        reply = eng.ask('哪个区域车位最紧张')
        self.assertEqual(reply.intent, 'tight_zones')
        self.assertIn('紧张', reply.text)
        self.assertNotIn('没有紧张', reply.text)

        # 一键还原：模拟数据 0 残留，真实指标与真实在场车完全不受影响
        clean = self.sim.clear_simulated_data(make_backup=False)
        self.assertEqual(clean['deleted_records'], res['added_records'])
        total_after, sim_after = self._raw_counts()
        self.assertEqual(sim_after, 0)
        self.assertEqual(total_after, before_total)
        self.assertEqual(self.db.count_free_spaces(), before_free)
        self.assertEqual(self.db.count_in_park(), before_park)
        self.assertEqual(self.db.today_summary(), before_summary)
        self.assertIsNotNone(self.db.find_open_entry('湘A11111'))

    def test_continuous_steps_write_real_records_and_restore(self):
        entry_before = self.db.today_summary()['entry_count']
        # 确定性测试：先连续入场 5 辆，再出场 3 辆
        ins = [self.sim.step_once(force_direction='in') for _ in range(5)]
        for x in ins:
            self.assertIsNotNone(x)
            self.assertEqual(x['direction'], 'in')
            self.assertIsNotNone(self.db.find_space_for_plate(x['plate']))
        outs = [self.sim.step_once(force_direction='out') for _ in range(3)]
        for x in outs:
            self.assertEqual(x['direction'], 'out')
            self.assertGreaterEqual(x['fee'], 0.0)
            self.assertIsNone(self.db.find_space_for_plate(x['plate']))

        self.assertGreater(self.db.today_summary()['entry_count'], entry_before)
        _, sim_rec_total = self._raw_counts()
        self.assertEqual(sim_rec_total, 5)  # 出场更新原记录不新增行，总模拟流水仍为 5
        conn = sqlite3.connect(self.db.db_path)
        try:
            sim_open = conn.execute(
                'SELECT COUNT(*) FROM parking_records WHERE vehicle_type=? AND exit_time IS NULL',
                (SIM_VEHICLE_TYPE,)
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(sim_open, 2)  # 5 辆入场 - 3 辆出场 = 2 辆在场

        self.sim.clear_simulated_data(make_backup=False)
        self.assertEqual(self.db.today_summary()['entry_count'], entry_before)
        self.assertEqual(self._raw_counts()[1], 0)


class P4MainWindowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        import main as m
        self.m = m
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp = self.tmp_ctx.name
        db_path = os.path.join(self.tmp, 'parking.db')
        cfg_path = os.path.join(self.tmp, 'settings.json')
        TestDB = type('TestDB', (DatabaseManager,), {'__init__': lambda s, p=None: DatabaseManager.__init__(s, db_path)})
        TestSM = type('TestSM', (SettingsManager,), {'__init__': lambda s, p=None: SettingsManager.__init__(s, cfg_path)})

        patchers = [
            mock.patch.object(m, 'DatabaseManager', TestDB),
            mock.patch.object(m, 'SettingsManager', TestSM),
            mock.patch.object(DatabaseManager, 'migrate_from_csv_if_needed', return_value=0),
            mock.patch.object(m, 'UDPServer', _DummyUDP),
            mock.patch.object(m.Config, 'img_path', self.tmp),
            mock.patch.object(m.QMessageBox, 'about', return_value=QMessageBox.StandardButton.Ok),
            mock.patch.object(m.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes),
            mock.patch.object(m.QMessageBox, 'warning', return_value=QMessageBox.StandardButton.Ok),
            mock.patch.object(m.QMessageBox, 'information', return_value=QMessageBox.StandardButton.Ok),
            mock.patch('ui_dialogs._AppMsgDialog.exec', return_value=1),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp_ctx.cleanup)

        self.win = m.MainWindow()
        self.win.resize(1280, 820)
        self.addCleanup(self._close_win)

    def _close_win(self):
        try:
            if getattr(self.win, 'demo_sim_ctrl', None) is not None:
                self.win.demo_sim_ctrl.stop_continuous(emit_signal=False)
            self.win.close()
            self.win.deleteLater()
        except Exception:
            pass

    def test_demo_bars_shared_controller_and_peak_clear(self):
        ctrl = self.win.demo_sim_ctrl
        self.assertIsNotNone(ctrl)
        self.assertIs(self.win.space_demo_bar.ctrl, ctrl)
        self.assertIs(self.win.stats_demo_bar.ctrl, ctrl)

        # 真实库隔离：模拟器写入的是临时库
        base_free = self.win.db.count_free_spaces()
        ctrl.generate_peak()
        self.assertEqual(ctrl.is_running, False)
        self.assertEqual(self.win.space_demo_bar.badge.text(), '含演示数据')
        self.assertLess(self.win.db.count_free_spaces(), base_free)
        self.assertEqual(self.win.assistant_widget.engine.ask('现在还有哪些空位').intent, 'free_total')

        # 连续进出定时器启停
        ctrl.toggle_continuous()
        self.assertTrue(ctrl.is_running)
        self.assertEqual(self.win.space_demo_bar.btn_cont.text(), '停止模拟进出')
        ctrl.stop_continuous()
        self.assertFalse(ctrl.is_running)

        # 清除恢复
        ctrl.clear_all()
        self.assertEqual(self.win.db.count_free_spaces(), base_free)
        self.assertEqual(self.win.space_demo_bar.badge.text(), '演示护航')
        self.assertEqual(self.win.stats_demo_bar.badge.text(), '演示护航')

    def test_perf_panel_update_chips_and_non_overlap(self):
        enhancer = self.win._rec_perf_enhancer
        self.assertIsNotNone(enhancer)
        rp = self.win.recognition_page

        fake_comparison = np.full((60, 400, 3), 220, dtype=np.uint8)
        payload = {
            'perf': {'det_conf': 0.9312, 'rec_conf': 0.968, 'infer_ms': 86.4, 'device': 'CPU', 'algorithm': 'YOLO-OBB+LPRNet'},
            'comparison': fake_comparison,
        }
        enhancer.update_from_payload(payload, '湘A12345')
        self.assertEqual(enhancer.card_det.val.text(), '0.931')
        self.assertEqual(enhancer.card_rec.val.text(), '0.968')
        self.assertEqual(enhancer.card_ms.val.text(), '86 ms (CPU)')

        # 点击四个模型切换 chip：真实同步 algorithm_combobox 与 get_selected_algorithm
        expected_names = ['YOLO+LPRNet', 'HyperLPR', 'Chinese LPR Transformer', 'YOLO-OBB+LPRNet']
        for idx, name in enumerate(expected_names):
            enhancer.chips[idx].click()
            self.app.processEvents()
            self.assertEqual(rp.algorithm_combobox.currentIndex(), idx)
            self.assertEqual(self.win.get_selected_algorithm(), name)
            self.assertTrue(enhancer.desc_lbl.text())

        # 不同窗口宽度下：左右卡片、闸机按钮、文字标签互不重叠
        for w, h in ((1280, 820), (1060, 760), (900, 680)):
            self.win.resize(w, h)
            self.app.processEvents()
            enhancer.relayout_inner()
            self.app.processEvents()

            ag = rp.algorithm_selection_group.geometry()
            ac = rp.access_control_group.geometry()
            self.assertLess(ag.right(), ac.left(), f'w={w} 时左右卡片重叠')
            self.assertLess(ac.right(), rp.res_frame.width(), f'w={w} 时右卡片超出 res_frame')

            btns = [rp.open_gate_btn, rp.close_gate_btn, rp.stop_gate_btn]
            for b in btns:
                self.assertLess(b.geometry().bottom(), rp.access_control_group.height())
            self.assertFalse(btns[0].geometry().intersects(btns[1].geometry()))
            self.assertFalse(btns[1].geometry().intersects(btns[2].geometry()))

            # show_label 不覆盖左侧输入框组
            self.assertLess(rp.groupBox_3.geometry().right(), rp.show_label.geometry().left())


if __name__ == '__main__':
    unittest.main()
