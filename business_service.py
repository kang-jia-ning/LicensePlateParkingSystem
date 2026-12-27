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
    space_no: str = ''
    zone_name: str = ''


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

            # 满位拦截：已在场车辆不重复计入车位；同时校验物理空闲车位与容量上限
            existing_open = self.db.find_open_entry(plate)
            if existing_open is None:
                zone_total_cap = self.db.get_total_space_capacity()
                limit = min(max(1, total_spaces), zone_total_cap) if zone_total_cap > 0 else max(1, total_spaces)
                in_park_cnt = self.db.count_in_park()
                fixed_usable = self.db.has_usable_fixed_space(plate) if zone_total_cap > 0 else False
                no_free_space = (zone_total_cap > 0 and self.db.count_free_spaces() == 0 and not fixed_usable)
                if in_park_cnt >= limit or no_free_space:
                    return base_decision(
                        False, f'{plate}，车位已满，禁止入场',
                        should_close_gate=True, message='停车场车位已满，禁止入场'
                    )

            sp_no = ''
            zone_name = ''
            if existing_open is not None:
                record_id = existing_open['id']
                sp_no = existing_open.get('space_no') or ''
            else:
                record_id = self.db.create_entry(plate, color, now, vehicle_type)
                rec_new = self.db.get_record_by_id(record_id) if record_id else None
                if rec_new and rec_new.get('space_no'):
                    sp_no = rec_new['space_no']

            if sp_no:
                sp_info = self.db.get_space(sp_no)
                if sp_info:
                    zone_name = sp_info['zone_name']
            msg = f'允许通行（车位 {sp_no}）' if sp_no else '允许通行'

            return base_decision(
                True, f'{plate}，允许通行',
                should_open_gate=True, record_updated=True,
                open_record_id=record_id, message=msg,
                space_no=sp_no, zone_name=zone_name,
            )

        # 外出模式
        open_rec = self.db.find_open_entry(plate)
        if open_rec is None:
            return base_decision(
                False, f'{plate}禁行', is_exit=True,
                message='未找到该车进入记录！'
            )

        # 出场规则（P0 修正）：已经在场内的车辆一律允许出场开闸，不再因“未登记/权限中途关闭/登记过期”锁死在闸内。
        # 白名单权限与有效期校验只作用于入场；出场正常计费闭合，并在消息里注明特殊身份状态便于收费员人工处理。
        entry_time_str = open_rec.get('entry_time')
        entry_dt = datetime.datetime.strptime(entry_time_str, '%Y-%m-%d %H:%M:%S')
        duration_min = max(0, int((now - entry_dt).total_seconds() // 60))
        hours, minutes, fee = calculate_parking_fee(entry_dt, now, settings)
        time_text = f'{hours}小时{minutes}分'
        fee_text = f'{fee:g} 元'

        notes = []
        if not is_registered:
            notes.append('未登记车辆按临时车结算')
        elif remaining_days <= 0:
            notes.append('登记已到期按临时车结算')
        note_text = f"（{'，'.join(notes)}）" if notes else ''

        self.db.close_entry(open_rec['id'], now, duration_min, fee)
        exit_sp = open_rec.get('space_no') or ''
        exit_zone = ''
        if exit_sp:
            sp_info = self.db.get_space(exit_sp)
            if sp_info:
                exit_zone = sp_info['zone_name']
        return base_decision(
            True, f'{plate}，停车时长{time_text}，消费{fee_text}',
            should_open_gate=True, is_exit=True,
            parking_duration_text=time_text, fee=fee,
            duration_minutes=duration_min, record_updated=True,
            open_record_id=open_rec['id'],
            message=f'停车时长 {time_text}，费用 {fee_text}{note_text}',
            space_no=exit_sp, zone_name=exit_zone,
        )
