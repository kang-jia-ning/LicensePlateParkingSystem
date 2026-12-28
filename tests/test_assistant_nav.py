# -*- coding: utf-8 -*-
"""小助手就近找车位与跨楼层带路专项测试（全部在临时数据库副本上运行，不触碰真实 data/parking.db）"""
import datetime
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtCore import QCoreApplication
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton, QWidget, QVBoxLayout

from db_manager import DatabaseManager
from settings import SettingsManager
from assistant.engine import AssistantEngine
from assistant.widget import AssistantWidget
from assistant.parking_map import ParkingMapCanvas

_QAPP = None


def get_app():
    global _QAPP
    inst = QApplication.instance()
    if inst is not None:
        return inst
    _QAPP = QApplication([])
    return _QAPP


class ParkAssistTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        get_app()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='test_pa_')
        src_db = os.path.join(ROOT, 'data', 'parking.db')
        dst_db = os.path.join(self.tmp, 'parking.db')
        shutil.copy2(src_db, dst_db)
        self.db = DatabaseManager(dst_db)
        self.sm = SettingsManager(os.path.join(self.tmp, 'settings.json'))
        self.engine = AssistantEngine(self.db, self.sm)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def occupy_free(self, zone_code=None, floor=None):
        zones = [z for z in self.db.get_zone_summary()
                 if (zone_code is None or z['code'] == zone_code) and (floor is None or z['floor'] == floor)]
        spaces = []
        for z in zones:
            spaces.extend(self.db.list_spaces(zone_code=z['code'], status='free'))
        base = datetime.datetime.now() - datetime.timedelta(hours=1)
        for i, s in enumerate(spaces):
            plate = f'湘A{(i % 90000) + 10000}'
            self.db.create_entry(plate, '蓝色', base, space_no=s['space_no'])
        return len(spaces)

    def assert_space_truly_free(self, space_no):
        row = self.db.get_space(space_no)
        self.assertIsNotNone(row, f'推荐车位 {space_no} 在数据库中不存在')
        self.assertEqual(row['status'], 'free', f'推荐车位 {space_no} 实际状态是 {row["status"]}，不是空闲')
        return row


class TestParkAssistEngine(ParkAssistTestBase):
    def test_set_location_and_multi_turn_memory(self):
        r1 = self.engine.ask('我在地下一层的A区')
        self.assertEqual(r1.intent, 'set_location')
        self.assertIn('已记住', r1.text)
        self.assertIn('地下一层A区', r1.text)
        self.assertEqual(self.engine._current_zone, 'B1-A')

        # 第二轮不带位置，必须沿用 B1-A 作为起点，推荐本区空闲车位
        r2 = self.engine.ask('当前剩余车位还有多少？帮我找一个比较近的剩余车位，告诉我怎么去')
        self.assertEqual(r2.start_zone_code, 'B1-A')
        self.assertEqual(r2.map_floor, 'B1')
        self.assertEqual(r2.map_highlight_zone, 'B1-A')
        self.assertTrue(r2.target_space_no.startswith('B1-A-'))
        self.assert_space_truly_free(r2.target_space_no)
        self.assertIn('49', r2.text.split('。')[0])  # 当前区剩余49个（真实库已有49）

    def test_compound_one_shot_b1a(self):
        q = '我在地下一层的A区，当前剩余车位还有多少？帮我找一个比较近的剩余车位，然后告诉我怎么去'
        r = self.engine.ask(q)
        self.assertEqual(r.start_zone_code, 'B1-A')
        self.assertEqual(r.map_floor, 'B1')
        self.assertEqual(r.map_highlight_zone, 'B1-A')
        self.assertTrue(r.target_space_no.startswith('B1-A-'))
        self.assert_space_truly_free(r.target_space_no)
        # 回答了剩余车位数（当前区 + 整层）
        self.assertIn('整个地下一层还剩', r.text)
        self.assertIn('49', r.text)
        # 不再从主入口绕路
        self.assertNotIn('主入口', r.text)
        self.assertIsNotNone(r.action)
        self.assertEqual(r.action['type'], 'focus_space')
        self.assertEqual(r.action['space_no'], r.target_space_no)

    def test_location_memory_survives_generic_navigate_intent(self):
        self.engine.ask('我在地下二层B区')
        self.assertEqual(self.engine._current_zone, 'B2-B')
        # 「怎么去最近的空位」走 navigate 标签，但仍应使用记忆位置 B2-B，不跳回 B1 主入口
        r = self.engine.ask('怎么去最近的空位')
        self.assertEqual(r.start_zone_code, 'B2-B')
        self.assertTrue(r.map_highlight_zone.startswith('B2-'))
        self.assert_space_truly_free(r.target_space_no)

    def test_zone_full_but_same_floor_has_space(self):
        n = self.occupy_free(zone_code='B1-A')
        self.assertEqual(n, 49)  # 原本49个空闲全被占满 -> B1-A=0，B1层剩149个
        r = self.engine.ask('我在地下一层A区，剩余车位还有多少？帮我找个最近的怎么去')
        # 同层优先，不去地下二层
        self.assertEqual(r.map_floor, 'B1')
        self.assertNotEqual(r.map_highlight_zone, 'B1-A')
        self.assertTrue(r.map_highlight_zone.startswith('B1-'))
        self.assert_space_truly_free(r.target_space_no)
        self.assertIn('剩余0个空位', r.text)
        self.assertIn('同一层不用下楼', r.text)
        self.assertIn(r.target_space_no, r.text)

    def test_b1_whole_floor_full_cross_floor_guidance(self):
        n = self.occupy_free(floor='B1')
        self.assertGreater(n, 100)
        q = '我在地下一层的A区，当前剩余车位还有多少？帮我找一个比较近的剩余车位，然后告诉我怎么去'
        r = self.engine.ask(q)

        # 1. 明确回答地下一层没车位了
        self.assertIn('地下一层', r.text)
        self.assertIn('已经没有剩余车位了', r.text)
        self.assertIn('200', r.text)  # 全场剩200个

        # 2. 推荐地下二层真实存在的空闲车位
        self.assertEqual(r.map_floor, 'B2')
        self.assertEqual(r.alt_map_floor, 'B1')
        self.assertTrue(r.map_highlight_zone.startswith('B2-'))
        self.assertTrue(r.target_space_no.startswith('B2-'))
        row = self.assert_space_truly_free(r.target_space_no)
        self.assertEqual(row['floor'], 'B2')
        self.assertIn(r.target_space_no, r.text)

        # 3. 三段式指引：本层去坡道 -> 换层 -> 到B2后怎么去具体车位
        self.assertIn('第1步', r.text)
        self.assertIn('第2步', r.text)
        self.assertIn('第3步', r.text)
        idx1 = r.text.index('第1步')
        idx2 = r.text.index('第2步')
        idx3 = r.text.index('第3步')
        self.assertLess(idx1, idx2)
        self.assertLess(idx2, idx3)
        seg1 = r.text[idx1:idx2]
        seg2 = r.text[idx2:idx3]
        seg3 = r.text[idx3:]
        self.assertIn('地下一层', seg1)
        self.assertIn('坡道', seg1)
        self.assertIn('开约', seg1)  # 有具体方向和距离
        self.assertIn('地下二层', seg2)
        self.assertIn('坡道', seg2)
        self.assertIn('地下二层', seg3)
        self.assertIn(r.target_space_no, seg3)

        # 4. 分步地图折线正确：起点层终点到坡道(140,40)，目标层从坡道出发
        self.assertGreaterEqual(len(r.alt_route_points), 2)
        self.assertAlmostEqual(r.alt_route_points[-1][0], 140.0, places=1)
        self.assertAlmostEqual(r.alt_route_points[-1][1], 40.0, places=1)
        self.assertGreaterEqual(len(r.map_route_points), 2)
        self.assertAlmostEqual(r.map_route_points[0][0], 140.0, places=1)
        self.assertAlmostEqual(r.map_route_points[0][1], 40.0, places=1)
        # 终点层折线末端延伸到具体车位坐标
        self.assertNotEqual(r.map_route_points[-1], r.map_route_points[-2])

        # 5. 语音稿不截断：包含第一步、第二步、第三步，完整句号收尾，不超出默认140字硬截断
        self.assertIn('第一步', r.voice_text)
        self.assertIn('第二步', r.voice_text)
        self.assertIn('第三步', r.voice_text)
        self.assertIn('地下一层已经没有剩余车位了', r.voice_text)
        self.assertTrue(r.voice_text.rstrip().endswith('。'))
        self.assertNotIn('...', r.voice_text)

        # 6. 动作按钮能直接定位推荐车位
        self.assertEqual(r.action['type'], 'focus_space')
        self.assertEqual(r.action['space_no'], r.target_space_no)
        self.assertEqual(r.action['floor'], 'B2')

    def test_conditional_fallback_never_goes_to_full_zone(self):
        self.occupy_free(floor='B1')
        r = self.engine.ask('B1-A还有车位吗，没有的话怎么去最近的')
        self.assertNotEqual(r.map_highlight_zone, 'B1-A')
        self.assertTrue(r.map_highlight_zone.startswith('B2-'))
        self.assert_space_truly_free(r.target_space_no)

    def test_explicit_target_full_auto_recommends_other(self):
        self.occupy_free(zone_code='B2-D')
        r = self.engine.ask('我在B1-A，怎么去B2-D')
        self.assertIn('已经停满了', r.text)
        self.assertNotEqual(r.map_highlight_zone, 'B2-D')
        self.assert_space_truly_free(r.target_space_no)

    def test_explicit_target_cross_floor_from_declared_location(self):
        # 用户明确说想去 B2-D（B2-D 有空）：起点应从 B1-A 算，而不是把 B1-A 当成终点
        r = self.engine.ask('我在地下一层A区，怎么去B2-D')
        self.assertEqual(r.start_zone_code, 'B1-A')
        self.assertEqual(r.map_highlight_zone, 'B2-D')
        self.assertEqual(r.map_floor, 'B2')
        self.assertEqual(r.alt_map_floor, 'B1')

    def test_hypothetical_floor_full_does_not_modify_db(self):
        before = {z['code']: z['free_count'] for z in self.db.get_zone_summary()}
        r = self.engine.ask('假设地下一层车位满了，我在A区，帮我找一个最近的剩余车位告诉我怎么去')
        self.assertIn('假设演示', r.text)
        self.assertIn('数据库未做任何改动', r.text)
        self.assertEqual(r.sim_full_floor, 'B1')
        self.assertEqual(r.map_floor, 'B2')
        self.assertEqual(r.alt_map_floor, 'B1')
        self.assertTrue(r.target_space_no.startswith('B2-'))
        self.assert_space_truly_free(r.target_space_no)
        self.assertIn('第1步', r.text)
        self.assertIn('第3步', r.text)
        after = {z['code']: z['free_count'] for z in self.db.get_zone_summary()}
        self.assertEqual(before, after, '假设模拟绝不能修改数据库真实剩余车位数')

    def test_all_park_full_graceful(self):
        self.occupy_free()
        r = self.engine.ask('我在B1的A区，帮我找一个最近的空位告诉我怎么去')
        self.assertIn('已停满', r.text)
        self.assertIn('暂时没有可推荐', r.text)
        self.assertEqual(r.map_route_points, [])


class FakeMainWindow(QWidget):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.ui = None
        self.stack = None
        self.space_page = MagicMock()
        self.space_btn = None
        self.muted_switch = None


class TestParkAssistWidget(ParkAssistTestBase):
    def _make_widget(self):
        win = FakeMainWindow(self.db)
        w = AssistantWidget(win, self.db, self.sm)
        w.voice_enabled = False
        return win, w

    def test_cross_floor_card_switches_steps_and_focuses_space(self):
        self.occupy_free(floor='B1')
        r = self.engine.ask('我在B1的A区，帮我找一个最近的剩余车位告诉我怎么去')
        win, w = self._make_widget()
        w._add_route_map_card(r)

        # 找到卡片内的地图画布与「①」「②」切换按钮
        canvases = [c for c in w.msg_widget.findChildren(ParkingMapCanvas)]
        self.assertGreaterEqual(len(canvases), 1)
        cv = canvases[-1]
        all_btns = w.msg_widget.findChildren(QPushButton)
        step_btns = [b for b in all_btns if b.text().startswith('①') or b.text().startswith('②')][-2:]
        btns = all_btns
        self.assertEqual(len(step_btns), 2)

        # 默认展示第①步（当前位置 B1 开往坡道）
        self.assertEqual(cv.floor, 'B1')
        self.assertTrue(cv.route_points)
        b1, b2 = sorted(step_btns, key=lambda b: b.text())
        b2.click()
        self.assertEqual(cv.floor, 'B2')
        self.assertEqual(cv.space_label, r.target_space_no)
        self.assertIn(r.target_space_no, cv.map_title)

        b1.click()
        self.assertEqual(cv.floor, 'B1')
        self.assertEqual(cv.space_label, '')

        # 点击「在车位可视化页定位推荐车位」按钮触发 focus_space
        go_btns = [b for b in btns if '定位推荐车位' in b.text()]
        self.assertEqual(len(go_btns), 1)
        win.space_page.reset_mock()
        go_btns[0].click()
        QTest.qWait(200)
        self.assertGreaterEqual(win.space_page.focus_space.call_count, 1)
        for call in win.space_page.focus_space.call_args_list:
            self.assertEqual(call.args, (r.target_space_no,))


if __name__ == '__main__':
    unittest.main()
