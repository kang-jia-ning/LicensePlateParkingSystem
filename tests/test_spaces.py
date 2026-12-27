# -*- coding: utf-8 -*-
"""P1 多层多区域车位闭环专项测试：数据库、业务服务与隔离窗口 UI 联动测试"""
import csv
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

from PyQt6.QtWidgets import QApplication, QMessageBox, QFileDialog
from PyQt6.QtCore import Qt

from db_manager import DatabaseManager
from settings import SettingsManager
from business_service import ParkingService


class SpaceDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_ctx.name, 'parking.db')
        self.db = DatabaseManager(self.db_path)

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def test_schema_seeded_default_layout_and_idempotent(self):
        zones = self.db.list_zones()
        self.assertEqual(len(zones), 8)
        self.assertEqual(zones[0]['code'], 'B1-A')
        self.assertEqual(zones[-1]['code'], 'B2-D')
        self.assertEqual(self.db.get_total_space_capacity(), 400)
        self.assertEqual(self.db.count_free_spaces(), 400)
        self.assertIsNotNone(self.db.get_space('B1-A-001'))
        self.assertIsNotNone(self.db.get_space('B2-D-050'))
        self.assertIsNone(self.db.get_space('B3-A-001'))
        # 重复初始化不重复建区或重复建车位
        db2 = DatabaseManager(self.db_path)
        self.assertEqual(len(db2.list_zones()), 8)
        self.assertEqual(len(db2.list_spaces()), 400)

    def test_legacy_db_upgrade_preserves_existing_rows(self):
        legacy_path = os.path.join(self.tmp_ctx.name, 'legacy.db')
        conn = sqlite3.connect(legacy_path)
        try:
            with conn:
                conn.execute('''CREATE TABLE registered_vehicles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, plate_number TEXT NOT NULL UNIQUE,
                    plate_color TEXT, photo_path TEXT, register_date TEXT, expire_date TEXT,
                    owner_name TEXT DEFAULT '', owner_phone TEXT DEFAULT '',
                    owner_address TEXT DEFAULT '', updated_at TEXT)''')
                conn.execute('''CREATE TABLE parking_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, plate_number TEXT NOT NULL,
                    plate_color TEXT, entry_time TEXT, exit_time TEXT, vehicle_type TEXT,
                    duration_minutes INTEGER, fee REAL NOT NULL DEFAULT 0)''')
                conn.execute("""INSERT INTO registered_vehicles
                    (plate_number, plate_color, register_date, expire_date, owner_name, updated_at)
                    VALUES ('湘OLD001', '蓝色', '2026-01-01', '2027-01-01', '老业主', '2026-01-01 08:00:00')""")
                conn.execute("""INSERT INTO parking_records
                    (plate_number, plate_color, entry_time, exit_time, vehicle_type, duration_minutes, fee)
                    VALUES ('湘OLD001', '蓝色', '2026-12-20 08:00:00', NULL, '登记车辆', NULL, 0)""")
        finally:
            conn.close()

        db = DatabaseManager(legacy_path)
        reg = db.get_registered('湘OLD001')
        self.assertIsNotNone(reg)
        self.assertEqual(reg['owner_name'], '老业主')
        self.assertEqual(reg['fixed_space_no'], '')
        self.assertEqual(db.count_in_park(), 1)
        self.assertEqual(db.get_total_space_capacity(), 400)
        # 新增固定车位字段可正常写入且迁移老库无数据丢失
        db.update_registered('湘OLD001', {'固定车位': 'B1-C-012'})
        self.assertEqual(db.get_registered('湘OLD001')['fixed_space_no'], 'B1-C-012')

    def test_auto_assign_order_and_overflow_zone_level(self):
        self.db.set_zone_capacity('B1-A', 10)
        p1 = self.db.create_entry('川A00001')
        self.assertEqual(self.db.find_space_for_plate('川A00001')['space_no'], 'B1-A-001')
        for i in range(2, 10):
            self.db.create_entry(f'川A{i:05d}')
        # 9/10 已占用，仅剩 1 个（10% < 20%） -> 紧张
        za = [z for z in self.db.get_zone_summary() if z['code'] == 'B1-A'][0]
        self.assertEqual(za['free_count'], 1)
        self.assertEqual(za['level'], '紧张')
        # 第 10 辆把 B1-A 占满 -> 已满
        self.db.create_entry('川A00010')
        za = [z for z in self.db.get_zone_summary() if z['code'] == 'B1-A'][0]
        self.assertEqual(za['level'], '已满')
        self.assertEqual(za['free_count'], 0)
        # 第 11 辆溢出到下一个有空位的区域 B1-B
        self.db.create_entry('川A00011')
        sp11 = self.db.find_space_for_plate('川A00011')
        self.assertEqual(sp11['zone_code'], 'B1-B')
        self.assertEqual(sp11['space_no'], 'B1-B-001')
        self.assertEqual(p1, self.db.find_open_entry('川A00001')['id'])

    def test_exit_releases_space_and_full_lot_blocks(self):
        sm = SettingsManager(os.path.join(self.tmp_ctx.name, 'settings.json'))
        sm.settings.update({'access_control_enabled': False, 'allow_unregistered_entry': True, 'total_spaces': 1000})
        svc = ParkingService(self.db, sm)
        now = datetime.datetime.now()

        for z in self.db.list_zones():
            self.db.set_zone_capacity(z['code'], 1)
        self.assertEqual(self.db.get_total_space_capacity(), 8)

        granted = []
        for i in range(1, 9):
            d = svc.process_plate(f'川B{i:05d}', is_entry=True, now=now)
            self.assertTrue(d.access_granted, f'第{i}辆应放行: {d.message}')
            self.assertTrue(d.space_no)
            granted.append(d.space_no)
        self.assertEqual(len(set(granted)), 8)

        # 第 9 辆车：全部物理车位占满 -> 满位拦截且不产生新入场记录
        d9 = svc.process_plate('川B99999', is_entry=True, now=now)
        self.assertFalse(d9.access_granted)
        self.assertIn('车位已满', d9.message + d9.voice_text)
        self.assertIsNone(self.db.find_open_entry('川B99999'))
        self.assertEqual(self.db.count_in_park(), 8)

        # 已在场的车重复识别入场：不因满位被拦截、也不重复分配车位
        d_dup = svc.process_plate('川B00001', is_entry=True, now=now)
        self.assertTrue(d_dup.access_granted)
        self.assertEqual(d_dup.space_no, granted[0])

        # 第一辆车出场后释放车位，第 9 辆随后可入场
        d_out = svc.process_plate('川B00001', is_entry=False, now=now + datetime.timedelta(hours=2))
        self.assertTrue(d_out.access_granted)
        self.assertEqual(d_out.space_no, granted[0])
        self.assertEqual(self.db.count_free_spaces(), 1)
        d9_after = svc.process_plate('川B99999', is_entry=True, now=now + datetime.timedelta(minutes=5))
        self.assertTrue(d9_after.access_granted)
        self.assertEqual(d9_after.space_no, granted[0])

    def test_fixed_space_binding_reservation_and_no_steal(self):
        self.db.add_registered('川M10001', '蓝色', '', '2026-01-01', '2027-01-01', fixed_space_no='B1-B-010')
        self.assertEqual(self.db.get_space('B1-B-010')['status'], 'reserved')

        # 非存在车位 / 重复绑定同一车位：抛出 ValueError
        with self.assertRaises(ValueError):
            self.db.add_registered('川M99999', fixed_space_no='B9-Z-999')
        with self.assertRaises(ValueError):
            self.db.add_registered('川M10002', fixed_space_no='B1-B-010')
        # 上述失败不写入半截登记数据
        self.assertIsNone(self.db.get_registered('川M99999'))
        self.assertIsNone(self.db.get_registered('川M10002'))

        # 普通临停车即使手动指定也不能抢占别人的固定车位
        with self.assertRaises(ValueError):
            self.db.create_entry('川C99999', space_no='B1-B-010')

        # 缩小 B1-A 容量到 1，普通车先占 B1-A-001，再进的车跳过 B1-B-010（预留）分配 B1-B-001
        self.db.set_zone_capacity('B1-A', 1)
        self.db.create_entry('川C00001')
        self.assertEqual(self.db.find_space_for_plate('川C00001')['space_no'], 'B1-A-001')
        self.db.create_entry('川C00002')
        self.assertEqual(self.db.find_space_for_plate('川C00002')['space_no'], 'B1-B-001')

        # 车主本人进场自动用固定车位；出场后恢复为 reserved 而不是 free
        self.db.create_entry('川M10001')
        self.assertEqual(self.db.find_space_for_plate('川M10001')['space_no'], 'B1-B-010')
        self.assertEqual(self.db.get_space('B1-B-010')['status'], 'occupied')
        open_id = self.db.find_open_entry('川M10001')['id']
        self.db.close_entry(open_id, datetime.datetime.now(), 60, 5.0)
        self.assertEqual(self.db.get_space('B1-B-010')['status'], 'reserved')

        # 车主换绑其他固定车位：旧位释放、新位预留
        self.db.update_registered('川M10001', {'固定车位': 'B1-B-011'})
        self.assertEqual(self.db.get_space('B1-B-010')['status'], 'free')
        self.assertEqual(self.db.get_space('B1-B-011')['status'], 'reserved')

        # 删除登记（车辆不在场）：预留位恢复 free
        reg_id = self.db.get_registered('川M10001')['id']
        self.db.delete_registered_by_ids([reg_id])
        self.assertEqual(self.db.get_space('B1-B-011')['status'], 'free')

    def test_fixed_owner_still_allowed_when_general_spaces_exhausted(self):
        sm = SettingsManager(os.path.join(self.tmp_ctx.name, 'settings.json'))
        sm.settings.update({'access_control_enabled': False, 'allow_unregistered_entry': True, 'total_spaces': 1000})
        svc = ParkingService(self.db, sm)
        now = datetime.datetime.now()

        for z in self.db.list_zones():
            self.db.set_zone_capacity(z['code'], 1)
        # B1-A 扩到 2 个车位，其中 2 号作为月租固定车位预留
        self.db.set_zone_capacity('B1-A', 2)
        self.db.add_registered('川M20001', '蓝色', '', '2026-01-01', '2027-01-01', fixed_space_no='B1-A-002')

        # 普通车占满其余 8 个非预留车位（跳过 B1-A-002）
        for i in range(1, 9):
            d = svc.process_plate(f'川N{i:05d}', is_entry=True, now=now)
            self.assertTrue(d.access_granted)
            self.assertNotEqual(d.space_no, 'B1-A-002')

        self.assertEqual(self.db.count_free_spaces(), 0)
        # 普通车被满位拦截
        d_normal = svc.process_plate('川N99999', is_entry=True, now=now)
        self.assertFalse(d_normal.access_granted)
        # 固定车位车主仍可使用自己的预留车位
        d_owner = svc.process_plate('川M20001', is_entry=True, now=now)
        self.assertTrue(d_owner.access_granted)
        self.assertEqual(d_owner.space_no, 'B1-A-002')

    def test_delete_record_and_recalc_sync_space_state(self):
        # 1) 删除记录同步释放车位
        rid1 = self.db.create_entry('川D00001')
        sp1 = self.db.find_space_for_plate('川D00001')['space_no']
        self.db.delete_records_by_ids([rid1])
        self.assertEqual(self.db.get_space(sp1)['status'], 'free')
        self.assertIsNone(self.db.get_space(sp1)['record_id'])

        # 2) 补填外出时间释放车位；清空外出时间恢复占用
        rid2 = self.db.create_entry('川D00002', entry_time='2026-12-27 08:00:00')
        sp2 = self.db.find_space_for_plate('川D00002')['space_no']
        self.db.update_record_with_recalc(rid2, {'外出时间': '2026-12-27 12:00:00'}, None)
        self.assertEqual(self.db.get_space(sp2)['status'], 'free')
        self.db.update_record_with_recalc(rid2, {'外出时间': ''}, None)
        self.assertEqual(self.db.get_space(sp2)['status'], 'occupied')
        self.assertEqual(self.db.get_space(sp2)['plate_number'], '川D00002')

    def test_record_restore_conflict_rollback_and_archive_releases_space(self):
        rid2 = self.db.create_entry('川D00002', entry_time='2026-12-27 08:00:00')
        sp2 = self.db.find_space_for_plate('川D00002')['space_no']
        self.db.update_record_with_recalc(rid2, {'外出时间': '2026-12-27 12:00:00'}, None)
        # 让别的车占用 sp2
        rid_other = self.db.create_entry('川D00009', space_no=sp2)
        self.assertEqual(self.db.get_space(sp2)['plate_number'], '川D00009')
        # 尝试清空川D00002外出时间恢复在场 -> 抛 ValueError 且数据库 exit_time 未被清空
        with self.assertRaises(ValueError):
            self.db.update_record_with_recalc(rid2, {'外出时间': ''}, None)
        self.assertIsNotNone(self.db.get_record_by_id(rid2)['exit_time'])

        # 归档超时记录同时释放车位
        old_dt = datetime.datetime.now() - datetime.timedelta(days=5)
        rid_old = self.db.create_entry('川D00005', entry_time=old_dt)
        sp_old = self.db.find_space_for_plate('川D00005')['space_no']
        self.assertEqual(self.db.get_space(sp_old)['status'], 'occupied')
        n = self.db.archive_stale_open_entries(older_than_hours=24)
        self.assertEqual(n, 1)
        self.assertEqual(self.db.get_space(sp_old)['status'], 'free')
        self.assertEqual(self.db.get_space(sp_old)['record_id'], None)

    def test_manual_occupy_fault_and_reconcile(self):
        self.db.occupy_space_manually('B2-C-005', '川S99999')
        sp = self.db.get_space('B2-C-005')
        self.assertEqual(sp['status'], 'occupied')
        self.assertEqual(sp['record_id'], -1)
        # reconcile 不清理手动模拟占用
        res = self.db.reconcile_spaces()
        self.assertEqual(res['released'], 0)
        self.assertEqual(self.db.get_space('B2-C-005')['status'], 'occupied')
        self.db.release_space_manually('B2-C-005')
        self.assertEqual(self.db.get_space('B2-C-005')['status'], 'free')

        # 故障车位不进入普通分配
        self.db.set_space_fault('B2-C-006', True)
        with self.assertRaises(ValueError):
            self.db.create_entry('川S88888', space_no='B2-C-006')
        with self.assertRaises(ValueError):
            self.db.occupy_space_manually('B2-C-006')

        # 被真实车辆占用的车位不允许设为故障
        self.db.create_entry('川S77777', space_no='B2-C-007')
        with self.assertRaises(ValueError):
            self.db.set_space_fault('B2-C-007', True)
        self.db.set_space_fault('B2-C-006', False)
        self.assertEqual(self.db.get_space('B2-C-006')['status'], 'free')

        # reconcile 清理孤儿占用（例如直接改了记录的 space_no 导致的错位）
        rid = self.db.find_open_entry('川S77777')['id']
        self.db.update_record(rid, {'车位号': 'B2-C-020'})
        res = self.db.reconcile_spaces()
        self.assertGreaterEqual(res['released'], 1)
        self.assertEqual(self.db.get_space('B2-C-007')['status'], 'free')
        self.assertEqual(self.db.get_space('B2-C-020')['status'], 'occupied')
    def test_random_300_ops_keep_space_invariants_without_reconcile(self):
        import random
        rng = random.Random(20261227)
        sm = SettingsManager(os.path.join(self.tmp_ctx.name, 'rand_settings.json'))
        sm.settings.update({'access_control_enabled': False, 'allow_unregistered_entry': True, 'total_spaces': 1000})
        svc = ParkingService(self.db, sm)
        plates = [f'川R{i:05d}' for i in range(30)]
        base_now = datetime.datetime(2026, 12, 27, 8, 0, 0)
        all_spaces = [s['space_no'] for s in self.db.list_spaces()]

        def assert_invariants():
            recs = self.db.list_records()
            rec_by_id = {r['id']: r for r in recs}
            open_recs = [r for r in recs if not (r['exit_time'] or '').strip()]
            seen_space_no = {}
            for r in open_recs:
                sp_no = r['space_no'] or ''
                if not sp_no:
                    continue
                self.assertNotIn(sp_no, seen_space_no, f'两个在场记录共用车位 {sp_no}')
                seen_space_no[sp_no] = r['id']
                sp = self.db.get_space(sp_no)
                self.assertEqual(sp['status'], 'occupied', f'在场记录车位 {sp_no} 状态非占用')
                self.assertEqual(sp['plate_number'], r['plate_number'])
                self.assertEqual(sp['record_id'], r['id'])
            for sp in self.db.list_spaces():
                if sp['status'] == 'free':
                    self.assertFalse(sp['plate_number'])
                    self.assertIsNone(sp['record_id'])
                rid = sp['record_id']
                if rid is not None and rid > 0:
                    self.assertIn(rid, rec_by_id, f'车位 {sp["space_no"]} 绑定已删除记录 {rid}')
                    rec = rec_by_id[rid]
                    self.assertFalse((rec['exit_time'] or '').strip(), f'车位 {sp["space_no"]} 绑定已出场记录 {rid}')
                    self.assertEqual(rec['space_no'], sp['space_no'])
            self.assertEqual(self.db.count_free_spaces(), len(self.db.list_spaces(status='free')))

        for step in range(300):
            plate = rng.choice(plates)
            op = rng.choices(['entry', 'exit', 'del_rec', 'edit_time', 'manual_occ', 'manual_rel', 'fault'], weights=[36, 26, 6, 8, 8, 6, 10])[0]
            try:
                if op == 'entry':
                    svc.process_plate(plate, is_entry=True, now=base_now + datetime.timedelta(minutes=step))
                elif op == 'exit':
                    svc.process_plate(plate, is_entry=False, now=base_now + datetime.timedelta(minutes=step + 60))
                elif op == 'del_rec':
                    recs = self.db.list_records()
                    if recs:
                        self.db.delete_records_by_ids([rng.choice(recs)['id']])
                elif op == 'edit_time':
                    recs = self.db.list_records()
                    if recs:
                        target = rng.choice(recs)
                        if rng.random() < 0.5:
                            self.db.update_record_with_recalc(target['id'], {'外出时间': '2026-12-28 20:00:00'})
                        else:
                            self.db.update_record_with_recalc(target['id'], {'外出时间': ''})
                elif op == 'manual_occ':
                    free_list = self.db.list_spaces(status='free')
                    if free_list:
                        self.db.occupy_space_manually(rng.choice(free_list)['space_no'])
                elif op == 'manual_rel':
                    manual_list = [s for s in self.db.list_spaces(status='occupied') if s['record_id'] == -1]
                    if manual_list:
                        self.db.release_space_manually(rng.choice(manual_list)['space_no'])
                elif op == 'fault':
                    non_occ = [s for s in self.db.list_spaces() if s['status'] in ('free', 'fault')]
                    if non_occ:
                        s = rng.choice(non_occ)
                        self.db.set_space_fault(s['space_no'], fault=(s['status'] != 'fault'))
            except ValueError:
                # 预期的业务校验拒绝（如恢复原车位已被占用/预留）必须整事务回滚，后续不变量仍须成立
                pass
            assert_invariants()


class SpaceServiceDecisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.db = DatabaseManager(os.path.join(self.tmp_ctx.name, 'parking.db'))
        self.sm = SettingsManager(os.path.join(self.tmp_ctx.name, 'settings.json'))
        self.sm.settings.update({
            'access_control_enabled': False,
            'allow_unregistered_entry': True,
            'total_spaces': 1000,
        })
        self.svc = ParkingService(self.db, self.sm)
        self.now = datetime.datetime.now()

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def test_entry_allocates_distinct_spaces_and_exit_releases_all(self):
        decisions = []
        for i in range(5):
            d = self.svc.process_plate(f'湘J{i:05d}', '蓝色', is_entry=True, now=self.now)
            decisions.append(d)
            self.assertTrue(d.access_granted)
            self.assertEqual(d.zone_name, '地下一层A区')
            self.assertIn(d.space_no, d.message)
        expected_spaces = [f'B1-A-{i:03d}' for i in range(1, 6)]
        self.assertEqual([d.space_no for d in decisions], expected_spaces)
        self.assertEqual(self.db.count_free_spaces(), 395)
        self.assertEqual(self.db.count_in_park(), 5)

        # 重复入场同一辆车：不重复占车位
        d_repeat = self.svc.process_plate('湘J00000', '蓝色', is_entry=True, now=self.now)
        self.assertEqual(d_repeat.space_no, 'B1-A-001')
        self.assertEqual(self.db.count_in_park(), 5)
        self.assertEqual(self.db.count_free_spaces(), 395)

        # 5 辆车依次出场：车位全部释放回 400
        for i in range(5):
            d_out = self.svc.process_plate(
                f'湘J{i:05d}', '蓝色', is_entry=False,
                now=self.now + datetime.timedelta(hours=2, minutes=i)
            )
            self.assertTrue(d_out.access_granted)
            self.assertEqual(d_out.space_no, expected_spaces[i])
        self.assertEqual(self.db.count_in_park(), 0)
        self.assertEqual(self.db.count_free_spaces(), 400)
        # 历史记录里仍保留当时分配的车位号便于追溯
        recs = self.db.list_records()
        self.assertEqual({r['space_no'] for r in recs}, set(expected_spaces))


class P1MainWindowUITests(unittest.TestCase):
    """P1 窗口级测试：录入页固定车位、管理页固定车位列、记录页车位号列、CSV 导出"""

    @classmethod
    def setUpClass(cls):
        from test_p0_fixes import _DummyUDP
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

        cls.warnings = []

        def fake_warning(*args, **kw):
            msg = args[2] if len(args) > 2 else (args[1] if len(args) > 1 else '')
            cls.warnings.append(str(msg))
            return None

        cls.question_reply = QMessageBox.StandardButton.Yes
        cls._patches = [
            mock.patch.object(m, 'DatabaseManager', TestDB),
            mock.patch.object(m, 'SettingsManager', TestSM),
            mock.patch.object(m, 'UDPServer', _DummyUDP),
            mock.patch.object(m.MainWindow, 'init_voice_engine', lambda self: setattr(self, 'voice_announcer', None)),
            mock.patch.object(m, 'migrate_from_csv_if_needed', lambda *a, **kw: False, create=True),
            mock.patch.object(m.DatabaseManager, 'migrate_from_csv_if_needed', lambda *a, **kw: False),
            mock.patch.object(QMessageBox, 'about', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'information', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'warning', fake_warning),
            mock.patch.object(QMessageBox, 'critical', lambda *a, **kw: None),
            mock.patch.object(QMessageBox, 'question', lambda *a, **kw: cls.question_reply),
        ]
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
        P1MainWindowUITests.question_reply = QMessageBox.StandardButton.Yes
        P1MainWindowUITests.warnings.clear()
        db = self.win.db
        db.delete_registered_by_ids([r['id'] for r in db.list_registered()])
        db.delete_records_by_ids([r['id'] for r in db.list_records()])
        for sp in db.list_spaces():
            if sp['status'] != 'free':
                db.release_space_manually(sp['space_no'])
        self.win.settings_mgr.settings.update({
            'access_control_enabled': False,
            'allow_unregistered_entry': True,
            'total_spaces': 400,
        })
        self.win.qls.setCurrentIndex(2)
        self.win.show_all_dada()
        self.win.qls.setCurrentIndex(3)
        self.win.show_all_rec_dada()
        self.win.clear_entry_show_info()

    def test_entry_page_fixed_space_and_management_inline_edit(self):
        m = self.m
        p = self.win.info_entry_page
        self.win.qls.setCurrentIndex(1)
        p.lineEdit_2.setText('湘A55555')
        p.fixedSpaceEdit.setText('b1-a-008')  # 小写自动转大写
        self.win.save_data()
        rec = self.win.db.get_registered('湘A55555')
        self.assertIsNotNone(rec)
        self.assertEqual(rec['fixed_space_no'], 'B1-A-008')
        self.assertEqual(self.win.db.get_space('B1-A-008')['status'], 'reserved')
        self.assertEqual(p.fixedSpaceEdit.text(), '')  # 保存后清空

        # 不存在的车位号录入：提示 warning 且不入库
        p.lineEdit_2.setText('湘A55556')
        p.fixedSpaceEdit.setText('B9-Z-999')
        self.win.save_data()
        self.assertIsNone(self.win.db.get_registered('湘A55556'))
        self.assertTrue(any('B9-Z-999' in w for w in self.warnings))

        # 车辆管理页“固定车位”列直接编辑保存
        self.win.qls.setCurrentIndex(2)
        self.win.show_all_dada()
        t = self.win.data_manage_page.tableWidget
        headers = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        self.assertIn('固定车位', headers)
        t.item(0, m.DM_FIXED).setText('B1-A-009')
        self.win.save_data_change()
        self.assertEqual(self.win.db.get_registered('湘A55555')['fixed_space_no'], 'B1-A-009')
        self.assertEqual(self.win.db.get_space('B1-A-009')['status'], 'reserved')
        self.assertEqual(self.win.db.get_space('B1-A-008')['status'], 'free')

        # 编辑对话框保存固定车位
        t.selectRow(0)
        def fake_exec(dlg_self):
            dlg_self.fixed_space_edit.setText('B2-A-020')
            return m.QDialog.DialogCode.Accepted
        with mock.patch.object(m.VehicleEditDialog, 'exec', fake_exec):
            self.win.change_data()
        self.assertEqual(self.win.db.get_registered('湘A55555')['fixed_space_no'], 'B2-A-020')

    def test_records_table_space_column_and_csv_export_and_restart_consistency(self):
        m = self.m
        svc = self.win.service
        now = datetime.datetime.now()
        d_in = svc.process_plate('湘F22222', '蓝色', is_entry=True, now=now)
        self.assertTrue(d_in.access_granted)

        self.win.qls.setCurrentIndex(3)
        self.win.show_all_rec_dada()
        t = self.win.rec_record_page.tableWidget
        headers = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        self.assertIn('车位号', headers)
        self.assertEqual(t.item(0, m.RC_PLATE).text(), '湘F22222')
        self.assertEqual(t.item(0, m.RC_SPACE).text(), d_in.space_no)

        # 出场后表格车位号保留历史分配信息、物理车位已释放
        svc.process_plate('湘F22222', '蓝色', is_entry=False, now=now + datetime.timedelta(hours=1))
        self.win.show_all_rec_dada()
        self.assertEqual(t.item(0, m.RC_SPACE).text(), d_in.space_no)
        self.assertEqual(self.win.db.get_space(d_in.space_no)['status'], 'free')

        # CSV 导出包含车位号列
        csv_path = os.path.join(self.tmp, 'export_records.csv')
        with mock.patch.object(QFileDialog, 'getSaveFileName', return_value=(csv_path, 'CSV 文件 (*.csv)')):
            self.win.export_records_csv()
        with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
            rows = list(csv.reader(f))
        self.assertIn('车位号', rows[0])
        self.assertEqual(rows[1][rows[0].index('车位号')], d_in.space_no)

        # 模拟软件重启（新建 DatabaseManager 指向同一库文件）：数据与车位一致
        db2 = DatabaseManager(os.path.join(self.tmp, 'parking.db'))
        recs2 = db2.list_records()
        self.assertEqual(len(recs2), 1)
        self.assertEqual(recs2[0]['space_no'], d_in.space_no)
        self.assertIsNotNone(recs2[0]['exit_time'])
        self.assertEqual(db2.count_in_park(), 0)
        self.assertEqual(db2.reconcile_spaces()['released'], 0)


if __name__ == '__main__':
    unittest.main()
