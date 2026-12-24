# -*- coding: utf-8 -*-
import datetime
import os
import tempfile
import unittest

from settings import SettingsManager, DEFAULT_SETTINGS, calculate_parking_fee


class TestBilling(unittest.TestCase):
    def setUp(self):
        self.entry = datetime.datetime(2026, 6, 10, 8, 0, 0)
        self.s = dict(DEFAULT_SETTINGS)

    def fee_after(self, minutes):
        return calculate_parking_fee(self.entry, self.entry + datetime.timedelta(minutes=minutes), self.s)

    def test_free_period_boundary(self):
        self.assertEqual(self.fee_after(0), (0, 0, 0.0))
        self.assertEqual(self.fee_after(15), (0, 15, 0.0))
        self.assertEqual(self.fee_after(30), (0, 30, 0.0))
        self.assertEqual(self.fee_after(31), (0, 31, 5.0))

    def test_hourly_rounding_and_cap(self):
        self.assertEqual(self.fee_after(60), (1, 0, 5.0))
        self.assertEqual(self.fee_after(61), (1, 1, 10.0))
        h, m, fee = self.fee_after(23 * 60 + 59)
        self.assertEqual((h, m, fee), (23, 59, 20.0))

    def test_daily_cap(self):
        h, m, fee = self.fee_after(1440)
        self.assertEqual((h, m, fee), (24, 0, 20.0))
        h, m, fee = self.fee_after(1470)
        self.assertEqual((h, m, fee), (24, 30, 25.0))
        h, m, fee = self.fee_after(2880)
        self.assertEqual((h, m, fee), (48, 0, 40.0))
        # 跨 49 天零 20 分钟也不应再被 30 天限制清零
        h, m, fee = self.fee_after(49 * 1440 + 20)
        self.assertAlmostEqual(fee, 49 * 20 + 5.0)

    def test_negative_duration_safe(self):
        self.assertEqual(calculate_parking_fee('2026-06-10 10:00:00', '2026-06-10 09:00:00', self.s), (0, 0, 0.0))

    def test_custom_rules(self):
        self.s.update({'free_minutes': 10, 'hourly_rate': 8.0, 'daily_cap': 50.0})
        self.assertEqual(self.fee_after(10)[2], 0.0)
        self.assertEqual(self.fee_after(11)[2], 8.0)
        self.assertEqual(self.fee_after(70)[2], 16.0)
        self.assertEqual(self.fee_after(600)[2], 50.0)  # 10小时按小时8元封顶50元
        self.assertEqual(self.fee_after(1440)[2], 50.0)
        self.assertEqual(self.fee_after(1451)[2], 50.0 + 8.0)

    def test_settings_persistence_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'settings.json')
            mgr = SettingsManager(path)
            mgr.save({'free_minutes': 45, 'hourly_rate': 6.0, 'daily_cap': -5, 'total_spaces': 0})
            mgr2 = SettingsManager(path)
            self.assertEqual(mgr2.settings['free_minutes'], 45)
            self.assertEqual(mgr2.settings['hourly_rate'], 6.0)
            # 非法值回退默认
            self.assertEqual(mgr2.settings['daily_cap'], DEFAULT_SETTINGS['daily_cap'])
            self.assertEqual(mgr2.settings['total_spaces'], DEFAULT_SETTINGS['total_spaces'])
            mgr2.reset_defaults()
            self.assertEqual(mgr2.settings['free_minutes'], DEFAULT_SETTINGS['free_minutes'])


if __name__ == '__main__':
    unittest.main()
