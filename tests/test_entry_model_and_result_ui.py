# -*- coding: utf-8 -*-
"""车辆信息录入页模型选择与自动识别回填 + 识别结果卡片排版专项测试（遵循官方离屏隔离模式）"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'UIProgram'))

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QObject, pyqtSignal, QThread, Qt
import numpy as np

from db_manager import DatabaseManager
from settings import SettingsManager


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


class TestEntryModelAndResultUI(unittest.TestCase):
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
        self.win.voice_announcer = None
        self.win.resize(1360, 860)
        self.win.qls.setCurrentIndex(1)
        self.win.info_entry_page.algorithm_combobox.setCurrentIndex(3)
        self.win.info_entry_page.lineEdit_2.clear()
        self.win._entry_img_file_path = ''
        self.app.processEvents()
        self.addCleanup(self._close_win)

    def _close_win(self):
        try:
            self.win.is_camera_open = False
            if getattr(self.win, 'demo_sim_ctrl', None) is not None:
                self.win.demo_sim_ctrl.stop_continuous(emit_signal=False)
            self.win.close()
            self.win.deleteLater()
            self.app.processEvents()
        except Exception:
            pass

    def _fake_cv_img(self):
        img = np.full((240, 420, 3), 40, dtype=np.uint8)
        img[100:140, 120:300] = (0, 210, 230)
        return img

    def test_01_entry_model_combobox_exists_and_syncs_both_ways(self):
        ie = self.win.info_entry_page
        rp = self.win.recognition_page
        self.assertTrue(hasattr(ie, 'algorithm_combobox'))
        self.assertEqual(ie.algorithm_combobox.count(), 4)
        self.assertEqual(rp.algorithm_combobox.count(), 4)
        self.assertFalse(ie.model_panel.isHidden())

        expected_keys = ['YOLO+LPRNet', 'HyperLPR', 'Chinese LPR Transformer', 'YOLO-OBB+LPRNet']
        for idx, key in enumerate(expected_keys):
            ie.algorithm_combobox.setCurrentIndex(idx)
            self.app.processEvents()
            self.assertEqual(rp.algorithm_combobox.currentIndex(), idx, '录入页切换模型应同步识别页')
            self.assertEqual(self.win.get_selected_algorithm(), key, 'get_selected_algorithm 应返回录入页所选模型')
            self.assertTrue(ie.model_hint_label.text())

        enhancer = self.win._rec_perf_enhancer
        self.assertIsNotNone(enhancer)
        for idx in (1, 3):
            enhancer.chips[idx].click()
            self.app.processEvents()
            self.assertEqual(ie.algorithm_combobox.currentIndex(), idx, '点击性能面板模型按钮后录入页下拉框应同步')
            self.assertEqual(ie.algorithm_combobox.currentIndex(), rp.algorithm_combobox.currentIndex())

    def test_02_entry_controls_visible_and_not_overlapped(self):
        ie = self.ie if hasattr(self, 'ie') else self.win.info_entry_page
        self.assertIn('选择图片', ie.PicBtn.text())
        self.assertIn('开启摄像头', ie.cameraOpenBtn.text())
        self.assertIn('拍照识别', ie.photoBtn.text())
        for btn in (ie.PicBtn, ie.cameraOpenBtn, ie.photoBtn, ie.cameraCloseBtn, ie.saveBtn):
            self.assertFalse(btn.isHidden(), f'{btn.objectName()} 不应被隐藏')

        for w, h in ((1440, 860), (1280, 800), (1100, 740)):
            self.win.resize(w, h)
            self.app.processEvents()
            gb_left = ie.groupBox_2.geometry()
            gb_right = ie.groupBox.geometry()
            self.assertLess(gb_left.right(), gb_right.left(), f'w={w} 左采集卡片与右表单卡片不应重叠')
            self.assertGreater(gb_left.width(), 300, f'w={w} 左采集卡片宽度应足够可见')
            self.assertGreater(ie.algorithm_combobox.width(), 140, f'w={w} 模型下拉框宽度应足够')
            cb_bottom_in_gb2 = ie.algorithm_combobox.mapTo(ie.groupBox_2, ie.algorithm_combobox.rect().bottomLeft()).y()
            self.assertLess(cb_bottom_in_gb2, ie.groupBox_3.geometry().top())
            self.assertLessEqual(ie.PicBtn.height(), 36)
            self.assertLess(ie.PicBtn.mapTo(ie.groupBox_3, ie.PicBtn.rect().bottomLeft()).y(), ie.groupBox_3.height())

    def test_03_select_image_recognizes_and_autofills_with_selected_model(self):
        import detect_tools as tools
        import cv2
        ie = self.win.info_entry_page
        rp = self.win.recognition_page
        fake = self._fake_cv_img()

        def fake_detect(img, algorithm):
            plate_map = {
                'YOLO-OBB+LPRNet': '京E51619',
                'YOLO+LPRNet': '京A12345',
                'HyperLPR': '沪B23456',
                'Chinese LPR Transformer': '粤C34567',
            }
            plate = plate_map.get(algorithm, '京Z99999')
            color = '黄色' if algorithm == 'YOLO-OBB+LPRNet' else '蓝色'
            crop = img[100:140, 120:300].copy()
            drawn = img.copy()
            return (drawn, plate, (120, 100, 300, 140), crop, color, crop, crop, None)

        tmp_img_path = os.path.join(self.tmp, 'entry_test_car.jpg')
        cv2.imwrite(tmp_img_path, fake)

        with mock.patch.object(tools, 'detect_plate_with_algorithm', side_effect=fake_detect):
            ie.algorithm_combobox.setCurrentIndex(3)
            self.app.processEvents()
            self.assertTrue(self.win.entry_load_image_path(tmp_img_path))
            self.assertIsNotNone(ie.show_label.pixmap())
            self.assertFalse(ie.show_label.pixmap().isNull(), '选图后应立即预览原图')

            deadline = time.time() + 5.0
            while time.time() < deadline and ie.lineEdit_2.text() != '京E51619':
                self.app.processEvents()
                time.sleep(0.05)
            self.assertEqual(ie.lineEdit_2.text(), '京E51619', '选图后应按所选模型自动识别并填入车辆牌照')
            self.assertEqual(ie.plateColorComboBox.currentText(), '黄色', '车牌颜色应同步自动选择')
            self.assertIsNotNone(ie.img_crop_label.pixmap())
            self.assertFalse(ie.img_crop_label.pixmap().isNull(), '车牌矫正小图应有预览')

            ie.algorithm_combobox.setCurrentIndex(1)
            deadline = time.time() + 5.0
            while time.time() < deadline and ie.lineEdit_2.text() != '沪B23456':
                self.app.processEvents()
                time.sleep(0.05)
            self.assertEqual(ie.lineEdit_2.text(), '沪B23456', '切换模型后应自动重新识别并回填对应模型的结果')
            self.assertEqual(rp.algorithm_combobox.currentIndex(), 1)
            self.assertEqual(ie.plateColorComboBox.currentText(), '蓝色')

            ie.algorithm_combobox.setCurrentIndex(0)
            deadline = time.time() + 5.0
            while time.time() < deadline and ie.lineEdit_2.text() != '京A12345':
                self.app.processEvents()
                time.sleep(0.05)
            self.assertEqual(ie.lineEdit_2.text(), '京A12345')

    def test_04_photo_img_submits_async_recognition_and_fills(self):
        import detect_tools as tools
        ie = self.win.info_entry_page
        fake = self._fake_cv_img()
        self.win.is_camera_open = True
        self.win.cv_img = fake.copy()
        self.win.boxes = (5, 5, 50, 25)
        self.win.res = 'OLD123'

        def fake_detect(img, algorithm):
            crop = img[100:140, 120:300].copy()
            return (img.copy(), '湘A88888', (120, 100, 300, 140), crop, '绿色', crop, crop, None)

        with mock.patch.object(tools, 'detect_plate_with_algorithm', side_effect=fake_detect):
            self.win.photo_img()
            deadline = time.time() + 5.0
            while time.time() < deadline and ie.lineEdit_2.text() != '湘A88888':
                self.app.processEvents()
                time.sleep(0.05)
            self.assertEqual(ie.lineEdit_2.text(), '湘A88888', '拍照识别应按所选模型回填车牌')
            self.assertEqual(ie.plateColorComboBox.currentText(), '绿色')

    def test_05_worker_force_submit_not_dropped_when_busy(self):
        import inference_worker as iw
        import detect_tools as tools

        done_payloads = []
        fake_img = self._fake_cv_img()
        call_algos = []

        def slow_detect(img, algorithm):
            call_algos.append(algorithm)
            time.sleep(0.2)
            return (img.copy(), algorithm, (10, 10, 100, 40), img[10:40, 10:100].copy(), '蓝色', None, None, None)

        th = QThread()
        worker = iw.PlateRecognitionWorker()
        worker.moveToThread(th)
        worker.task_requested.connect(worker._run_task, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(lambda p: done_payloads.append(p))
        try:
            with mock.patch.object(tools, 'detect_plate_with_algorithm', side_effect=slow_detect):
                th.start()
                self.assertTrue(worker.submit(fake_img, 'ALG_FIRST', 'entry', force=True))
                time.sleep(0.06)
                self.assertFalse(worker.submit(fake_img, 'ALG_DROP_FRAME', 'entry_camera', force=False), '非强制连续帧在忙时应丢弃')
                self.assertTrue(worker.submit(fake_img, 'ALG_PENDING_A', 'entry', force=True))
                self.assertTrue(worker.submit(fake_img, 'ALG_FINAL', 'entry', force=True))

                deadline = time.time() + 6.0
                while time.time() < deadline and len(done_payloads) < 2:
                    self.app.processEvents()
                    time.sleep(0.03)
                self.assertEqual(len(done_payloads), 2, '繁忙期间 force 提交的任务必须被执行并回调，不能静默丢失')
                self.assertEqual(done_payloads[-1]['algorithm'], 'ALG_FINAL')
                self.assertEqual(call_algos, ['ALG_FIRST', 'ALG_FINAL'])
        finally:
            th.quit()
            th.wait(3000)
            worker.deleteLater()

    def test_06_recognition_result_card_no_overlap_no_clipping_all_sizes(self):
        rp = self.win.recognition_page
        enhancer = self.win._rec_perf_enhancer
        self.assertIsNotNone(enhancer)
        self.win.qls.setCurrentIndex(0)
        self.app.processEvents()

        for w, h in ((1360, 860), (1280, 820), (1060, 760), (900, 680)):
            self.win.resize(w, h)
            self.app.processEvents()
            enhancer.relayout_inner()
            self.app.processEvents()

            rp.access_status_label.setText('访问状态: 京A12345: 通行')
            rp.access_status_label.setStyleSheet(
                'color: #166534; background-color: #dcfce7; border: 1px solid #86efac; border-radius: 8px; padding: 5px;'
            )
            enhancer.relayout_inner()
            self.app.processEvents()

            ac_h = rp.access_control_group.height()
            r1 = rp.vehicle_type_label.geometry()
            st = rp.access_status_label.geometry()
            r2 = rp.entry_time_display.geometry()
            r3 = rp.remaining_days_label.geometry()
            c1 = rp.vehicle_color_label.geometry()
            c2 = rp.parking_duration_label.geometry()
            c3 = rp.parking_fee_label.geometry()
            b1 = rp.open_gate_btn.geometry()
            b2 = rp.close_gate_btn.geometry()
            b3 = rp.stop_gate_btn.geometry()
            gate = rp.gate_status_label.geometry()

            pairs = [
                (r1.bottom(), st.top()),
                (st.bottom(), r2.top()),
                (r2.bottom(), r3.top()),
                (max(c1.bottom(), c2.bottom(), c3.bottom()), b1.top()),
                (max(b1.bottom(), b2.bottom(), b3.bottom()), gate.top()),
            ]
            for btm, nxt_top in pairs:
                self.assertLess(btm, nxt_top, f'w={w},h={h} 时识别结果卡片内相邻行重叠: {btm} >= {nxt_top}')

            self.assertLess(c1.right(), c2.left())
            self.assertLess(c2.right(), c3.left())
            self.assertGreaterEqual(st.height(), 26)
            self.assertNotIn('padding: 5px', rp.access_status_label.styleSheet())
            for lbl in (rp.vehicle_type_label, rp.entry_time_display, rp.remaining_days_label):
                self.assertIn('border: none', lbl.styleSheet())

            for b in (b1, b2, b3):
                self.assertLess(b.bottom(), ac_h)
            self.assertLess(gate.bottom(), ac_h)


if __name__ == '__main__':
    unittest.main()