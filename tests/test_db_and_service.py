# -*- coding: utf-8 -*-
import datetime
import os
import tempfile
import unittest

from db_manager import DatabaseManager
from settings import SettingsManager
from business_service import ParkingService


class ParkingServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        self.tmp = self.tmp_ctx.name
        self.db_path = os.path.join(self.tmp, 'parking.db')
        self.db = DatabaseManager(self.db_path)
        self.settings_mgr = SettingsManager(os.path.join(self.tmp, 'settings.json'))
        self.service = ParkingService(self.db, self.settings_mgr)
        self.t0 = datetime.datetime(2026, 6, 10, 8, 0, 0)

    def tearDown(self):
        self.tmp_ctx.cleanup()

    def register(self, plate, expire='2027-01-01', color='蓝色'):
        return self.db.add_registered(
            plate_number=plate, plate_color=color,
            register_date='2026-01-01', expire_date=expire, photo_path=''
        )

    def test_crud_and_search(self):
        self.register('京A11111')
        self.assertIsNotNone(self.db.get_registered('京A11111'))
        self.assertEqual(len(self.db.search_registered('京A')), 1)
        self.assertTrue(self.db.update_registered('京A11111', {'截止日期': '2027-12-31', '车牌颜色': '绿色'}))
        rec = self.db.get_registered('京A11111')
        self.assertEqual(rec['expire_date'], '2027-12-31')
        self.assertEqual(rec['plate_color'], '绿色')
        with self.assertRaises(ValueError):
            self.db.add_registered('京A11111', '蓝色', '', '2026-01-01', '2027-01-01')
        self.assertEqual(self.db.delete_registered_by_ids([rec['id']]), 1)
        self.assertIsNone(self.db.get_registered('京A11111'))

    def test_entry_then_exit_closes_same_record(self):
        self.register('京A22222', expire='2026-12-31')
        d_in = self.service.process_plate('京A22222', '蓝色', is_entry=True, now=self.t0)
        self.assertTrue(d_in.access_granted)
        self.assertTrue(d_in.should_open_gate)
        self.assertFalse(d_in.should_close_gate)
        self.assertEqual(d_in.vehicle_type, '登记车辆')
        self.assertEqual(self.db.count_in_park(), 1)
        self.assertEqual(len(self.db.list_records()), 1)

        # 外出后：必须更新原记录而非新增一行
        d_out = self.service.process_plate('京A22222', '蓝色', is_entry=False, now=self.t0 + datetime.timedelta(minutes=31))
        self.assertTrue(d_out.access_granted)
        self.assertEqual(d_out.open_record_id, d_in.open_record_id)
        self.assertEqual(d_out.fee, 5.0)
        self.assertEqual(d_out.duration_minutes, 31)
        all_records = self.db.list_records()
        self.assertEqual(len(all_records), 1)
        self.assertEqual(all_records[0]['entry_time'], '2026-06-10 08:00:00')
        self.assertEqual(all_records[0]['exit_time'], '2026-06-10 08:31:00')
        self.assertEqual(float(all_records[0]['fee']), 5.0)
        self.assertEqual(self.db.count_in_park(), 0)

        # 已出场后再次外出：无未闭合记录 -> 拒绝
        d_out2 = self.service.process_plate('京A22222', '蓝色', is_entry=False, now=self.t0 + datetime.timedelta(hours=2))
        self.assertFalse(d_out2.access_granted)
        self.assertIn('未找到该车进入记录', d_out2.message)

    def test_duplicate_entry_does_not_duplicate_rows(self):
        self.register('京A33333', expire='2027-01-01')
        d1 = self.service.process_plate('京A33333', '蓝色', True, now=self.t0)
        d2 = self.service.process_plate('京A33333', '蓝色', True, now=self.t0 + datetime.timedelta(minutes=5))
        self.assertTrue(d2.access_granted)
        self.assertEqual(d1.open_record_id, d2.open_record_id)
        self.assertEqual(len(self.db.list_records()), 1)
        self.assertEqual(self.db.count_in_park(), 1)

    def test_unregistered_and_expired_policy(self):
        # 默认不允许未登记车辆进入，且不产生进场记录
        d = self.service.process_plate('苏X99999', '蓝色', True, now=self.t0)
        self.assertFalse(d.access_granted)
        self.assertTrue(d.should_close_gate)
        self.assertEqual(len(self.db.list_records()), 0)

        # 开启允许外来车辆后放行
        self.settings_mgr.save({'allow_unregistered_entry': True})
        d2 = self.service.process_plate('苏X99999', '蓝色', True, now=self.t0)
        self.assertTrue(d2.access_granted)
        self.assertEqual(d2.vehicle_type, '外来车辆')

        # P0 规则修正：外来车辆进场后即便关闭外来权限也必须允许出场（不锁死在闸内），并闭合记录计费
        self.settings_mgr.save({'allow_unregistered_entry': False})
        d3 = self.service.process_plate('苏X99999', '蓝色', False, now=self.t0 + datetime.timedelta(minutes=40))
        self.assertTrue(d3.access_granted)
        self.assertTrue(d3.should_open_gate)
        self.assertIsNone(self.db.find_open_entry('苏X99999'))

        # 过期车辆禁止入场
        self.register('沪X88888', expire='2026-06-10')
        d4 = self.service.process_plate('沪X88888', '蓝色', True, now=self.t0)
        self.assertFalse(d4.access_granted)
        self.assertIn('已过期', d4.voice_text)

    def test_full_capacity_interception(self):
        self.settings_mgr.save({'total_spaces': 1})
        self.register('京F00001', expire='2027-01-01')
        self.register('京F00002', expire='2027-01-01')

        d1 = self.service.process_plate('京F00001', '蓝色', True, now=self.t0)
        self.assertTrue(d1.access_granted)
        self.assertEqual(self.db.count_in_park(), 1)

        # 车位满：第二辆车禁止进入
        d2 = self.service.process_plate('京F00002', '蓝色', True, now=self.t0 + datetime.timedelta(minutes=1))
        self.assertFalse(d2.access_granted)
        self.assertIn('车位已满', d2.voice_text)
        self.assertEqual(len(self.db.list_records()), 1)

        # 已在场车辆重复识别不被满位误伤
        d1_again = self.service.process_plate('京F00001', '蓝色', True, now=self.t0 + datetime.timedelta(minutes=2))
        self.assertTrue(d1_again.access_granted)

        # 第一辆车出场后，第二辆车可正常进入
        self.service.process_plate('京F00001', '蓝色', False, now=self.t0 + datetime.timedelta(minutes=10))
        d2_retry = self.service.process_plate('京F00002', '蓝色', True, now=self.t0 + datetime.timedelta(minutes=11))
        self.assertTrue(d2_retry.access_granted)

    def test_whitelist_batch_import_and_stats(self):
        rows = [
            {'车辆牌照': '京New001', '车牌颜色': '蓝色', '登记日期': '2026-01-01', '截止日期': '2027-01-01'},
            {'车辆牌照': '京New002', '车牌颜色': '绿色', '登记日期': datetime.datetime(2026, 2, 1), '截止日期': datetime.datetime(2027, 2, 1)},
            {'车辆牌照': '', '车牌颜色': '蓝色', '登记日期': '2026-01-01', '截止日期': '2027-01-01'},
            {'车辆牌照': '京Bad01', '车牌颜色': '蓝色', '登记日期': '2027-05-01', '截止日期': '2026-05-01'},
        ]
        r1 = self.db.upsert_registered_batch(rows)
        self.assertEqual(r1['inserted'], 2)
        self.assertEqual(len(r1['errors']), 2)

        # 重复车牌导入 -> 更新有效期而非新增
        r2 = self.db.upsert_registered_batch([
            {'车辆牌照': '京new001', '车牌颜色': '黄色', '登记日期': '2026-01-01', '截止日期': '2028-01-01'}
        ])
        self.assertEqual(r2['updated'], 1)
        self.assertEqual(r2['inserted'], 0)
        self.assertEqual(self.db.get_registered('京New001')['expire_date'], '2028-01-01')
        self.assertEqual(len(self.db.list_registered()), 2)

        self.register('京Stat01', expire='2027-01-01')
        self.service.process_plate('京Stat01', '蓝色', True, now=datetime.datetime.now())
        summary = self.db.today_summary()
        self.assertEqual(summary['entry_count'], 1)
        daily = self.db.daily_stats(7)
        self.assertEqual(len(daily), 7)
        self.assertEqual(daily[-1]['entry_count'], 1)

    def test_csv_migration_pairing_and_backup(self):
        reg_csv = os.path.join(self.tmp, 'register_info.csv')
        rec_csv = os.path.join(self.tmp, 'clock_in_records.csv')
        with open(reg_csv, 'w', encoding='utf-8') as f:
            f.write('序号,车辆牌照,车牌颜色,照片路径,登记日期,截止日期,业主姓名,业主电话,业主地址,修改时间\n')
            f.write('1,苏AD50891,蓝色,data/imgs/a.jpg,2025-10-10,2026-10-10,,,,2025-10-10  16:59:11\n')
            f.write('2,川AA662F,蓝色,,2025-10-01,2027-10-01,,,,2025-10-01 10:00:00\n')
        with open(rec_csv, 'w', encoding='utf-8') as f:
            f.write('序号,车辆牌照,车牌颜色,进入时间,外出时间,车辆类型\n')
            f.write('1,苏AD50891,未知,2025-09-05  14:50:49,,登记车辆\n')
            f.write('2,苏AD50891,未知,,2025-09-05  15:21:49,登记车辆\n')
            f.write('3,川AA662F,未知,2025-09-06  10:00:00,,外来车辆\n')
            f.write('4,孤儿外出车,未知,,2025-09-06  12:00:00,外来车辆\n')
            f.write('5,苏AD50891,未知,2025-09-07  09:00:00,,登记车辆\n')

        migrated = self.db.migrate_from_csv_if_needed(reg_csv, rec_csv, self.settings_mgr.settings)
        self.assertTrue(migrated)

        # 登记数据已迁入
        self.assertIsNotNone(self.db.get_registered('苏AD50891'))
        # 第一次进入与外出配成一条闭合记录，31分钟收费5元
        closed = [r for r in self.db.list_records() if r['plate_number'] == '苏AD50891' and r['exit_time']]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]['entry_time'], '2025-09-05 14:50:49')
        self.assertEqual(closed[0]['exit_time'], '2025-09-05 15:21:49')
        self.assertEqual(float(closed[0]['fee']), 5.0)

        # 川AA662F 的未闭合进入保留为在场，孤儿外出保留 entry_time=None 不计入在场
        in_park_plates = {r['plate_number'] for r in self.db.list_records() if not r['exit_time'] and r['entry_time']}
        self.assertEqual(in_park_plates, {'川AA662F', '苏AD50891'})
        self.assertEqual(self.db.count_in_park(), 2)
        orphans = [r for r in self.db.list_records() if r['plate_number'] == '孤儿外出车']
        self.assertEqual(len(orphans), 1)
        self.assertIsNone(orphans[0]['entry_time'])

        # CSV 已备份
        backups = [d for d in os.listdir(self.tmp) if d.startswith('backup_csv_')]
        self.assertEqual(len(backups), 1)

        # 再次调用不会重复导入（原 5 行 CSV 中首对进出合并为 1 条，共 4 条完整记录）
        self.assertEqual(len(self.db.list_records()), 4)
        self.assertFalse(self.db.migrate_from_csv_if_needed(reg_csv, rec_csv, self.settings_mgr.settings))
        self.assertEqual(len(self.db.list_records()), 4)


if __name__ == '__main__':
    unittest.main()
