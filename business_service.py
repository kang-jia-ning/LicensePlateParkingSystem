# -*- coding: utf-8 -*-
"""车辆进出、权限核验与计费统一业务逻辑"""
import datetime
from dataclasses import dataclass

from settings import calculate_parking_fee


@dataclass
class Decision:
    plate_number: str
    plate_color: str
    vehicle_type: str
    is_registered: bool
    access_granted: bool
    remaining_days: int = 0
    should_open_gate: bool = False
    should_close_gate: bool = False
    parking_duration_text: str = ''
    fee: float = None
    duration_minutes: int = 0
    is_exit: bool = False
    record_updated: bool = False
    message: str = ''
    voice_text: str = ''
    open_record_id: int = None


class ParkingService:
    def __init__(self, db, settings_mgr):
        self.db = db
        self.settings_mgr = settings_mgr

    def _settings(self):
        return getattr(self.settings_mgr, 'settings', self.settings_mgr)

    @staticmethod
    def _remaining_days(reg_info, now_date_str):
        expire_text = str(reg_info.get('expire_date') or '').strip()
        try:
            exp_date = datetime.datetime.strptime(expire_text, '%Y-%m-%d').date()
            today = datetime.datetime.strptime(now_date_str, '%Y-%m-%d').date()
            days_left = (exp_date - today).days
            return max(0, days_left)
        except ValueError:
            return 0

    def process_plate(self, plate_number, plate_color='未知', is_entry=True, now=None):
        now = now or datetime.datetime.now()
        now_date = now.strftime('%Y-%m-%d')
        settings = self._settings()
        plate = str(plate_number or '').strip().upper()
        color = plate_color or '未知'
        access_control = bool(settings.get('access_control_enabled', True))
        allow_unregistered = bool(settings.get('allow_unregistered_entry', False))
        total_spaces = int(settings.get('total_spaces', 1000))

        reg_info = self.db.get_registered(plate)
        is_registered = reg_info is not None
        vehicle_type = '登记车辆' if is_registered else '外来车辆'
        remaining_days = self._remaining_days(reg_info, now_date) if is_registered else 0

        def base_decision(granted, voice, **kwargs):
            params = dict(
                plate_number=plate, plate_color=color, vehicle_type=vehicle_type,
                is_registered=is_registered, access_granted=granted,
                remaining_days=remaining_days, voice_text=voice,
            )
            params.update(kwargs)
            return Decision(**params)

        if is_entry:
            # 权限判断
            if access_control:
                if not is_registered and not allow_unregistered:
                    return base_decision(
                        False, f'{plate}，未录入系统，禁止入场',
                        should_close_gate=True, message='未录入系统的车辆禁止入场'
                    )
                if is_registered and remaining_days <= 0:
                    return base_decision(
                        False, f'{plate}，已过期，禁止入场',
                        message='车辆登记已过期，禁止入场'
                    )
            elif not is_registered and not allow_unregistered:
                # 兼容访问控制关闭时外来车辆可通行的旧策略
                pass

            # 满位拦截：已在场车辆不重复计入车位
            existing_open = self.db.find_open_entry(plate)
            if existing_open is None and self.db.count_in_park() >= total_spaces:
                return base_decision(
                    False, f'{plate}，车位已满，禁止入场',
                    should_close_gate=True, message='停车场车位已满，禁止入场'
                )

            if existing_open is not None:
                record_id = existing_open['id']
            else:
                record_id = self.db.create_entry(plate, color, now, vehicle_type)

            return base_decision(
                True, f'{plate}，允许通行',
                should_open_gate=True, record_updated=True,
                open_record_id=record_id, message='允许通行'
            )

        # 外出模式
        open_rec = self.db.find_open_entry(plate)
        if open_rec is None:
            return base_decision(
                False, f'{plate}禁行', is_exit=True,
                message='未找到该车进入记录！'
            )

        if access_control:
            if not is_registered and not allow_unregistered:
                return base_decision(
                    False, f'{plate}禁行', is_exit=True,
                    open_record_id=open_rec['id'],
                    message='未登记车辆禁止出场'
                )
            if is_registered and remaining_days <= 0:
                return base_decision(
                    False, f'{plate}禁行', is_exit=True,
                    open_record_id=open_rec['id'],
                    message='登记已过期的车辆禁止出场'
                )

        entry_time_str = open_rec.get('entry_time')
        entry_dt = datetime.datetime.strptime(entry_time_str, '%Y-%m-%d %H:%M:%S')
        duration_min = max(0, int((now - entry_dt).total_seconds() // 60))
        hours, minutes, fee = calculate_parking_fee(entry_dt, now, settings)
        time_text = f'{hours}小时{minutes}分'
        fee_text = f'{fee:g} 元'

        self.db.close_entry(open_rec['id'], now, duration_min, fee)
        return base_decision(
            True, f'{plate}，停车时长{time_text}，消费{fee_text}',
            should_open_gate=True, is_exit=True,
            parking_duration_text=time_text, fee=fee,
            duration_minutes=duration_min, record_updated=True,
            open_record_id=open_rec['id'],
            message=f'停车时长 {time_text}，费用 {fee_text}'
        )
