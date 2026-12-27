# -*- coding: utf-8 -*-
"""UI 全局动效专项测试：数字滚动、错峰图表增长、防串扰、按钮动效规则、统计页静默刷新与主窗口集成"""
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))

from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QMessageBox, QWidget
from PyQt6.QtCore import QObject, pyqtSignal

from matplotlib.figure import Figure
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas

from db_manager import DatabaseManager
from settings import SettingsManager
from ui_animations import (
    fmt_number, animate_number, ChartGrowthAnimator, ButtonMotionFilter,
    _split_qss_rules, _extract_bg_from_rules, is_offscreen,
)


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


class NumberAnimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_fmt_number_formats(self):
        self.assertEqual(fmt_number(1234.6, decimals=0, thousands=True), '1,235')
        self.assertEqual(fmt_number(1234.567, decimals=2, thousands=False), '1234.57')
        self.assertEqual(fmt_number(86.0, decimals=0, thousands=False, suffix=' ms (CPU)'), '86 ms (CPU)')
        self.assertEqual(fmt_number(0, decimals=3, thousands=False), '0.000')

    def test_offscreen_sync_write(self):
        lbl = QLabel('0')
        ret = animate_number(lbl, 398, duration_ms=900)
        self.assertIsNone(ret)
        self.assertEqual(lbl.text(), '398')

    def test_force_animation_progress_and_easing(self):
        lbl = QLabel('0')
        anim = animate_number(lbl, 1000, duration_ms=800, start_value=0, force=True, thousands=True)
        self.assertIsNotNone(anim)
        anim.setCurrentTime(0)
        self.assertEqual(lbl.text(), '0')
        # OutQuart 在 1/4 时间处进度约 68%，明显高于线性 25%（先快后慢缓动生效）
        anim.setCurrentTime(200)
        mid_val = int(lbl.text().replace(',', ''))
        self.assertGreater(mid_val, 600)
        self.assertLess(mid_val, 800)
        anim.setCurrentTime(800)
        self.assertEqual(lbl.text(), '1,000')

    def test_stale_animation_finished_cannot_overwrite_newer(self):
        lbl = QLabel('0')
        a1 = animate_number(lbl, 500, duration_ms=800, start_value=0, force=True)
        a2 = animate_number(lbl, 900, duration_ms=800, start_value=0, force=True)
        self.assertIsNotNone(a1)
        self.assertIsNotNone(a2)
        # 模拟已被停止的旧动画晚到 finished 回调：因 token 过期，绝不允许把新动画文本改回 500
        a1.finished.emit()
        a2.setCurrentTime(400)
        self.assertNotEqual(lbl.text(), '500')
        a2.setCurrentTime(800)
        self.assertEqual(lbl.text(), '900')


class ChartAnimatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def _make_anim(self):
        fig = Figure(figsize=(8, 3.4), dpi=100)
        canvas = FigureCanvas(fig)
        return ChartGrowthAnimator(fig, canvas)

    def test_stagger_growth_fixed_axis_integer_ticks_and_final(self):
        anim = self._make_anim()
        labels = ['12-21', '12-22', '12-23', '12-24', '12-25', '12-26', '12-27']
        entries = [4, 3, 2, 5, 4, 6, 8]
        exits = [2, 2, 1, 3, 3, 2, 5]
        incomes = [10, 5, 0, 12, 8, 6, 20]
        anim.play(labels, entries, exits, incomes, from_zero=True, duration_ms=1000, force=True)
        self.assertTrue(anim.is_animating)

        ylim0 = anim.ax.get_ylim()
        ylim2 = anim.ax2.get_ylim()
        self.assertEqual(ylim2[0], 0.0)

        anim.seek_ms(0)
        e, x, _inc = anim.current_heights()
        self.assertTrue(all(abs(v) < 1e-6 for v in e))

        # 错峰起跑验证（高峰优先）：第 7 天总量 8+5=13 最高，第 1 帧后立即起跑；100ms 时高于后续起跑的低柱
        anim.seek_ms(100)
        e_mid, x_mid, _ = anim.current_heights()
        # 高峰柱（第 7 根，delay=0）在 100ms 已明显长高
        self.assertGreater(e_mid[-1], 1.0)
        # 最低柱（第 3 根 2+1=3，delay 最大）在 100ms 时尚未起跑
        self.assertEqual(e_mid[2], 0.0)
        self.assertEqual(x_mid[2], 0.0)
        # 动画中途坐标轴范围固定不动，刻度绝不乱跳
        self.assertEqual(anim.ax.get_ylim(), ylim0)
        self.assertEqual(anim.ax2.get_ylim(), ylim2)
        # 左轴刻度全部为整数（修掉旧版 0.25 车次小数刻度）
        for tick in anim.ax.get_yticks():
            self.assertAlmostEqual(tick, round(tick), places=6)

        anim.seek_ms(1000)
        self.assertFalse(anim.is_animating)
        e_fin, x_fin, _ = anim.current_heights()
        for got, exp in zip(e_fin, entries):
            self.assertAlmostEqual(got, exp, places=5)
        for got, exp in zip(x_fin, exits):
            self.assertAlmostEqual(got, exp, places=5)
        ydata = list(anim._line_inc.get_ydata())
        for got, exp in zip(ydata, incomes):
            self.assertAlmostEqual(got, exp, places=5)
        # 柱顶数值标签最终显示终值且完全可见
        self.assertEqual(anim._texts_in[0].get_text(), '4')
        self.assertAlmostEqual(anim._texts_in[0].get_alpha(), 1.0, places=5)
        self.assertEqual(anim.ax.get_ylim(), ylim0)

    def test_from_current_does_not_drop_to_zero_and_zero_income_floor(self):
        anim = self._make_anim()
        labels = ['a', 'b']
        anim.play(labels, [4, 6], [2, 3], [0, 0], from_zero=False, duration_ms=500, force=True)
        anim.seek_ms(500)
        # 全 0 收入时右轴下限为 0，虚线值贴合底部 0 不悬空
        self.assertEqual(anim.ax2.get_ylim()[0], 0.0)
        self.assertTrue(all(abs(v) < 1e-9 for v in anim._line_inc.get_ydata()))

        anim.play(labels, [8, 10], [5, 7], [20, 30], from_zero=False, duration_ms=600, force=True)
        e0, x0, _ = anim.current_heights()
        self.assertAlmostEqual(e0[0], 4, places=4)  # 从当前 4 平滑涨向 8，不跌回 0
        self.assertAlmostEqual(e0[1], 6, places=4)
        anim.seek_ms(300)
        em, _, _ = anim.current_heights()
        self.assertTrue(4 < em[0] < 8)
        anim.seek_ms(600)
        ef, _, _ = anim.current_heights()
        self.assertAlmostEqual(ef[0], 8, places=5)
        self.assertAlmostEqual(ef[1], 10, places=5)

    def test_offscreen_play_is_synchronous(self):
        anim = self._make_anim()
        self.assertTrue(is_offscreen())
        anim.play(['a', 'b'], [3, 7], [1, 2], [5, 10], from_zero=True)
        self.assertFalse(anim.is_animating)
        e, _, _ = anim.current_heights()
        self.assertEqual(e, [3.0, 7.0])


class ButtonAndCardMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_extract_qss_colors_and_filter_rules(self):
        qss = 'QPushButton { background-color: #3498db; color: white; border-radius: 6px; } QPushButton:hover { background-color: #2980b9; }'
        rules = _split_qss_rules(qss)
        self.assertEqual(_extract_bg_from_rules(rules, 'base').name(), '#3498db')
        self.assertEqual(_extract_bg_from_rules(rules, 'hover').name(), '#2980b9')

        f = ButtonMotionFilter()
        b1 = QPushButton('普通')
        b1.setStyleSheet(qss)
        self.assertTrue(f._can_tween_color(b1))

        b2 = QPushButton('勾选')
        b2.setCheckable(True)
        b2.setStyleSheet(qss)
        self.assertFalse(f._can_tween_color(b2))

        b3 = QPushButton('车位格')
        b3.setProperty('space_no', 'B1-A-001')
        b3.setStyleSheet(qss)
        self.assertFalse(f._can_tween_color(b3))

        b4 = QPushButton('导航')
        b4.setProperty('nav_motion_skip', True)
        b4.setStyleSheet(qss)
        self.assertFalse(f._can_tween_color(b4))

        b5 = QPushButton('渐变背景')
        b5.setStyleSheet('QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #3498db, stop:1 #2980b9); }')
        self.assertFalse(f._can_tween_color(b5))

    def test_press_pulse_offscreen_noop(self):
        f = ButtonMotionFilter()
        b = QPushButton('测试')
        f._play_press_pulse(b)
        self.assertIsNone(b.graphicsEffect())

    def test_color_tween_state_machine_and_reentry_guard(self):
        import re
        f = ButtonMotionFilter()
        qss = ('QPushButton { background-color: #3498db; color: white; border-radius: 6px; } '
               'QPushButton:hover { background-color: #2980b9; }')
        b = QPushButton('按钮')
        b.setStyleSheet(qss)
        f._can_tween_color(b)

        # 直接驱动内部颜色插值（offscreen 下手动创建动画验证曲线，不受平台分支限制）
        b._motion_clean_qss = qss
        b._motion_cur_color = None

        # 重入锁测试：_in_style_set=True 时调用不得启动动画
        b._in_style_set = True
        f._start_color_tween(b, 'in')
        b._in_style_set = False
        self.assertIsNone(getattr(b, '_motion_anim', None))

        f._start_color_tween(b, 'in')
        anim = b._motion_anim
        self.assertIsNotNone(anim)
        anim.setCurrentTime(0)
        c_start = b._motion_cur_color
        self.assertEqual(c_start.name(), '#3498db')
        anim.setCurrentTime(80)
        c_mid = b._motion_cur_color
        self.assertNotEqual(c_mid.name(), '#3498db')
        self.assertNotEqual(c_mid.name(), '#2980b9')
        anim.setCurrentTime(155)
        self.assertEqual(b._motion_cur_color.name(), '#2980b9')
        self.assertIn('_MOTION_TWEEN_', b.styleSheet())
        # 悬停期间 QSS 仍处于接管态（不提前闪回），Leave 后渐变回原色并完全还原 clean QSS
        f._start_color_tween(b, 'out')
        anim_out = b._motion_anim
        anim_out.setCurrentTime(180)
        self.assertEqual(b.styleSheet(), qss)
        self.assertIsNone(b._motion_cur_color)


class StatsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        tmp = self.tmp_ctx.name
        self.db = DatabaseManager(os.path.join(tmp, 'parking.db'))
        self.sm = SettingsManager(os.path.join(tmp, 'settings.json'))
        from ui_extensions import StatsPage
        self.page = StatsPage(self.db, self.sm)

    def tearDown(self):
        self.page._timer.stop()
        self.page.deleteLater()
        self.tmp_ctx.cleanup()

    def test_kpi_labels_and_income_decimals_sync(self):
        self.db.create_entry('湘A10001', '蓝色', vehicle_type='外来车辆')
        self.page.refresh(animate_mode='from_zero')
        self.assertEqual(self.page.card_labels['in_park'].text(), str(self.db.count_in_park()))
        self.assertEqual(self.page.card_labels['remaining_spaces'].text(), fmt_number(self.db.count_free_spaces(), decimals=0))
        income_txt = self.page.card_labels['today_income'].text()
        self.assertRegex(income_txt, r'^\d+\.\d{2}$')  # 实收保留两位小数，不丢角分

    def test_auto_refresh_unchanged_data_never_clears_figure(self):
        self.db.create_entry('湘A10002', '蓝色', vehicle_type='外来车辆')
        self.page.refresh(animate_mode='auto')
        with mock.patch.object(self.page.figure, 'clear', wraps=self.page.figure.clear) as mclear:
            self.page.refresh(animate_mode='auto')  # 数据未变
            mclear.assert_not_called()
            # 业务发生变化后再走 auto：会更新数值与图表数据
            self.db.create_entry('湘A10003', '蓝色', vehicle_type='外来车辆')
            self.page.refresh(animate_mode='auto')
            self.assertEqual(self.page.card_labels['in_park'].text(), str(self.db.count_in_park()))
            self.assertEqual(int(self.page.card_labels['today_entry'].text()), self.db.today_summary()['entry_count'])


class MainWindowMotionIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_main_window_motion_hook_and_perf_cards(self):
        import main as m
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, 'parking.db')
            cfg_path = os.path.join(tmp, 'settings.json')
            TestDB = type('TestDB', (DatabaseManager,), {'__init__': lambda s, p=None: DatabaseManager.__init__(s, db_path)})
            TestSM = type('TestSM', (SettingsManager,), {'__init__': lambda s, p=None: SettingsManager.__init__(s, cfg_path)})
            with mock.patch.object(m, 'DatabaseManager', TestDB), \
                 mock.patch.object(m, 'SettingsManager', TestSM), \
                 mock.patch.object(DatabaseManager, 'migrate_from_csv_if_needed', return_value=0), \
                 mock.patch.object(m, 'UDPServer', _DummyUDP), \
                 mock.patch.object(m.Config, 'img_path', tmp), \
                 mock.patch.object(m.QMessageBox, 'about', return_value=QMessageBox.StandardButton.Ok), \
                 mock.patch.object(m.QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes), \
                 mock.patch('ui_dialogs._AppMsgDialog.exec', return_value=0):
                win = m.MainWindow()
                try:
                    self.assertIsNotNone(win._global_motion)
                    win.qls.setCurrentIndex(5)
                    win.stats_page.refresh(animate_mode='from_zero')
                    self.assertEqual(win.stats_page.card_labels['remaining_spaces'].text(),
                                     fmt_number(win.db.count_free_spaces(), decimals=0))

                    enh = win._rec_perf_enhancer
                    self.assertIsNotNone(enh)
                    payload = {
                        'perf': {
                            'algorithm': 'YOLO-OBB+LPRNet', 'device': 'CPU',
                            'det_conf': 0.93, 'rec_conf': 0.96, 'infer_ms': 86.0,
                        },
                        'original_plate': None, 'corrected': None, 'comparison': None,
                    }
                    enh._last_perf_ui_ts = 0.0  # 强制走单张图片非高频分支
                    enh.update_from_payload(payload, plate='湘A12345')
                    self.assertEqual(enh.card_ms.val.text(), '86 ms (CPU)')
                    self.assertEqual(enh.card_det.val.text(), '0.930')
                    self.assertEqual(enh.card_rec.val.text(), '0.960')
                    # 紧邻的高频视频帧更新直接写终值不闪烁
                    enh.update_from_payload(payload, plate='湘A12345')
                    self.assertEqual(enh.card_ms.val.text(), '86 ms (CPU)')
                finally:
                    win.close()
                    win.deleteLater()


if __name__ == '__main__':
    unittest.main()
