# -*- coding: utf-8 -*-
"""P3 停车小助手专项测试：意图识别、Dijkstra 路径与转向、实时查库问答、计费一致性、ASR 降级与离线识别"""
import datetime
import json
import os
import re
import sys
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtTest import QTest

from db_manager import DatabaseManager
from settings import SettingsManager, calculate_parking_fee
from assistant.intents import classify_intent, extract_zone_codes, extract_plate, extract_duration_hours
from assistant.parking_map import ParkingMapGraph
from assistant.engine import AssistantEngine
from assistant.asr import AsrController, VoskEngineCore, find_model_dir, resample_to_16k

DEFAULT_ZONES = [{'code': f'{fl}-{c}', 'floor': fl, 'zone_name': f'{fl}层{c}区'}
                 for fl in ('B1', 'B2') for c in ('A', 'B', 'C', 'D')]


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.known = [z['code'] for z in DEFAULT_ZONES]

    def test_colloquial_intents(self):
        cases = [
            ('现在第一层还有哪些空位', 'free_total'),
            ('B1层A区还有位置吗', 'zone_free'),
            ('地下二层B区怎么走', 'navigate'),
            ('怎么去最近的空位', 'navigate'),
            ('从B2到B1-A', 'navigate'),
            ('停车两小时多少钱', 'fee_rule'),
            ('今天收了多少钱', 'today_stats'),
            ('哪个区域车位最紧张', 'tight_zones'),
            ('帮我打开车辆录入', 'guide_page'),
            ('湘A88888停在哪', 'find_my_car'),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                intent, _ = classify_intent(text, self.known)
                self.assertEqual(intent, expected)

    def test_slots_and_duration(self):
        _, s = classify_intent('从B2到B1-A怎么走', self.known)
        self.assertEqual(s['zone_code'], 'B1-A')
        self.assertEqual(s['start_floor'], 'B2')

        self.assertEqual(extract_zone_codes('地下一层A区', self.known), ['B1-A'])
        self.assertEqual(extract_plate('我的车牌是湘A66666，停哪了'), '湘A66666')
        self.assertEqual(extract_duration_hours('停车两小时多少钱'), 2.0)
        self.assertEqual(extract_duration_hours('停了半小时多少钱'), 0.5)
        self.assertEqual(extract_duration_hours('一个半小时多少钱'), 1.5)


class MapGraphTests(unittest.TestCase):
    def test_dijkstra_and_points_include_destination(self):
        zones = DEFAULT_ZONES
        g = ParkingMapGraph(zones)
        r = g.build_route('B1', 'B1-A', '地下一层A区', 50, '充足')
        self.assertTrue(r.ok)
        self.assertGreater(r.total_meters, 0)
        self.assertEqual(r.start_floor, 'B1')
        self.assertEqual(r.end_floor, 'B1')
        # 终点坐标必须被包含在路线折线末端
        end_pt = g.nodes[g.find_node_for_zone('B1-A')]
        self.assertEqual(r.points_by_floor['B1'][-1], end_pt)
        self.assertGreaterEqual(len(r.points_by_floor['B1']), 4)
        # 从正北转向正西为左转
        self.assertIn('左转', r.text)

    def test_cross_floor_route_and_ramp(self):
        g = ParkingMapGraph(DEFAULT_ZONES)
        r = g.build_route('B2', 'B1-A', '地下一层A区', 30, '充足')
        self.assertTrue(r.ok)
        self.assertEqual(r.start_floor, 'B2')
        self.assertEqual(r.end_floor, 'B1')
        self.assertIn('B1', r.points_by_floor)
        self.assertIn('B2', r.points_by_floor)
        self.assertIn('坡道', r.text)
        self.assertEqual(r.points_by_floor['B1'][-1], g.nodes[g.find_node_for_zone('B1-A')])


class EngineQueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp = self.tmp_ctx.name
        self.db = DatabaseManager(os.path.join(self.tmp, 'parking.db'))
        self.sm = SettingsManager(os.path.join(self.tmp, 'settings.json'))
        self.t0 = datetime.datetime(2026, 12, 20, 8, 0, 0)
        self.eng = AssistantEngine(self.db, self.sm)

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def test_free_total_matches_db_exactly(self):
        # 占用几个车位后再问，回复数字必须与数据库实时统计一致
        free_spaces = self.db.list_spaces(zone_code='B1-A', status='free')
        self.db.create_entry('湘A10001', '蓝色', self.t0, space_no=free_spaces[0]['space_no'])
        self.db.create_entry('湘A10002', '蓝色', self.t0, space_no=free_spaces[1]['space_no'])
        expected_free = self.db.get_overall_space_summary()['free_count']

        r = self.eng.ask('现在还有哪些空位')
        self.assertEqual(r.intent, 'free_total')
        m = re.search(r'共有\s*(\d+)\s*个空闲车位', r.text)
        self.assertIsNotNone(m, r.text)
        self.assertEqual(int(m.group(1)), expected_free)

    def test_zone_free_and_find_car(self):
        target = self.db.list_spaces(zone_code='B1-A', status='free')[0]
        self.db.create_entry('湘A88888', '蓝色', self.t0, space_no=target['space_no'])
        z_sum = next(z for z in self.db.get_zone_summary() if z['code'] == 'B1-A')
        r1 = self.eng.ask('B1层A区还有位置吗')
        self.assertEqual(r1.intent, 'zone_free')
        self.assertIn(f'剩余 {z_sum["free_count"]} 个', r1.text)
        self.assertEqual(r1.map_highlight_zone, 'B1-A')

        r2 = self.eng.ask('湘A88888停在哪')
        self.assertEqual(r2.intent, 'find_my_car')
        self.assertIn(target['space_no'], r2.text)
        self.assertEqual(r2.action['type'], 'focus_space')

    def test_fee_answer_consistent_with_calculate_fee(self):
        cfg = self.sm.all() if hasattr(self.sm, 'all') else dict(self.sm.settings)
        base = datetime.datetime(2026, 1, 1, 8, 0, 0)
        _h, _m, expected = calculate_parking_fee(base, base + datetime.timedelta(hours=2), cfg)
        r = self.eng.ask('停车两小时多少钱')
        self.assertEqual(r.intent, 'fee_rule')
        self.assertIn(f'需缴纳停车费 {expected:g} 元', r.text)

        r_half = self.eng.ask('停车半小时多少钱')
        self.assertIn('需缴纳停车费 0 元', r_half.text)

    def test_cross_floor_navigation_reply(self):
        r = self.eng.ask('从B2到B1-A怎么走')
        self.assertEqual(r.intent, 'navigate')
        self.assertEqual(r.map_floor, 'B1')
        self.assertEqual(r.alt_map_floor, 'B2')
        self.assertTrue(len(r.map_route_points) >= 2)
        self.assertTrue(len(r.alt_route_points) >= 1)
        self.assertIn('坡道', r.text)

    def test_switch_page_action(self):
        r = self.eng.ask('帮我打开车辆录入')
        self.assertEqual(r.intent, 'guide_page')
        self.assertEqual(r.action['type'], 'switch_page')
        self.assertEqual(r.action['page_key'], 'entry')


class AsrTests(unittest.TestCase):
    def test_missing_model_degrades_gracefully(self):
        ctrl = AsrController(model_dir=os.path.join(tempfile.gettempdir(), 'nonexistent_vosk_dir_123'))
        errs = []
        ctrl.error_occurred.connect(errs.append)
        with unittest.mock.patch('assistant.asr.check_environment', return_value=(False, '未找到中文语音模型')):
            ok = ctrl.start()
        self.assertFalse(ok)
        self.assertEqual(len(errs), 1)
        self.assertIn('打字提问', errs[0])
        ctrl.cleanup()

    def test_resample_ratio(self):
        import numpy as np
        src = np.arange(44100, dtype=np.int16)
        out = resample_to_16k(src, 44100)
        self.assertAlmostEqual(len(out), 16000, delta=5)

    def test_offline_synthesized_speech_recognition(self):
        model_dir = find_model_dir()
        if not model_dir:
            self.skipTest('本机未下载 Vosk 模型，跳过真实语音识别测试')
        tmp = tempfile.mkdtemp()
        wav_path = os.path.join(tmp, 'asr_sample.wav')
        import pythoncom
        pythoncom.CoInitialize()
        try:
            import win32com.client
            voice = win32com.client.Dispatch('SAPI.SpVoice')
            stream = win32com.client.Dispatch('SAPI.SpFileStream')
            stream.Open(wav_path, 3, False)
            voice.AudioOutputStream = stream
            voice.Rate = 0
            voice.Speak('现在第一层还有哪些空车位', 0)
            stream.Close()
        finally:
            pythoncom.CoUninitialize()
            stream = None
            voice = None

        import wave
        with wave.open(wav_path, 'rb') as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            pcm = wf.readframes(wf.getnframes())
        if ch == 2:
            import numpy as np
            arr = np.frombuffer(pcm, dtype=np.int16).reshape(-1, 2).mean(axis=1).astype(np.int16)
            pcm = arr.tobytes()

        core = VoskEngineCore(model_dir)
        text = core.recognize_pcm(pcm, sr)
        print(f'\n[Vosk ASR 实测识别结果] {text} (采样率 {sr}Hz)')
        self.assertTrue(len(text) >= 4, f'识别结果过短: {text}')
        self.assertTrue(('车位' in text) or ('空' in text), f'识别语义偏离预期: {text}')


import unittest.mock  # noqa: E402

if __name__ == '__main__':
    unittest.main()
