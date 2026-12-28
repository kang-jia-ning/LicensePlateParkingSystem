# -*- coding: utf-8 -*-
"""系统运行参数持久化与停车计费纯函数"""
import datetime
import json
import math
import os

import Config

DEFAULT_SETTINGS = {
    'free_minutes': 30,
    'hourly_rate': 5.0,
    'daily_cap': 20.0,
    'total_spaces': getattr(Config, 'total_num', 1000),
    'access_control_enabled': True,
    'allow_unregistered_entry': False,
    'udp_server_ip': getattr(Config, 'UDP_SERVER_IP', '0.0.0.0'),
    'udp_server_port': getattr(Config, 'UDP_SERVER_PORT', 8888),
    'udp_client_ip': getattr(Config, 'UDP_CLIENT_IP', '192.168.181.164'),
    'udp_client_port': getattr(Config, 'UDP_CLIENT_PORT', 65319),
    'recognition_cooldown_seconds': 10,
    'default_algorithm_index': 3,
    'esp32_enabled': True,
    'esp32_port': '',
}

_NON_NEGATIVE_INTS = {'free_minutes', 'recognition_cooldown_seconds'}
_NON_NEGATIVE_FLOATS = {'hourly_rate'}


def _validate_settings(raw):
    validated = dict(DEFAULT_SETTINGS)
    if not isinstance(raw, dict):
        return validated

    for key in _NON_NEGATIVE_INTS:
        if key in raw:
            try:
                value = int(raw[key])
                if value >= 0:
                    validated[key] = value
            except (TypeError, ValueError):
                pass

    for key in _NON_NEGATIVE_FLOATS:
        if key in raw:
            try:
                value = float(raw[key])
                if value >= 0:
                    validated[key] = value
            except (TypeError, ValueError):
                pass

    if 'daily_cap' in raw:
        try:
            value = float(raw['daily_cap'])
            if value > 0:
                validated['daily_cap'] = value
        except (TypeError, ValueError):
            pass

    if 'total_spaces' in raw:
        try:
            value = int(raw['total_spaces'])
            if value >= 1:
                validated['total_spaces'] = value
        except (TypeError, ValueError):
            pass

    for key in ('udp_server_port', 'udp_client_port'):
        if key in raw:
            try:
                value = int(raw[key])
                if 1 <= value <= 65535:
                    validated[key] = value
            except (TypeError, ValueError):
                pass

    for key in ('udp_server_ip', 'udp_client_ip'):
        if key in raw and isinstance(raw[key], str) and raw[key].strip():
            validated[key] = raw[key].strip()

    if 'esp32_port' in raw and isinstance(raw['esp32_port'], str):
        validated['esp32_port'] = raw['esp32_port'].strip().upper()

    for key in ('access_control_enabled', 'allow_unregistered_entry', 'esp32_enabled'):
        if key in raw:
            validated[key] = bool(raw[key])

    if 'default_algorithm_index' in raw:
        try:
            value = int(raw['default_algorithm_index'])
            if value in (0, 1, 2, 3):
                validated['default_algorithm_index'] = value
        except (TypeError, ValueError):
            pass

    return validated


class SettingsManager:
    def __init__(self, path='data/settings.json'):
        self.path = path
        self.settings = self.load()

    def load(self):
        raw = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, 'r', encoding='utf-8') as f:
                    raw = json.load(f)
            except (OSError, ValueError):
                raw = {}
        self.settings = _validate_settings(raw)
        return self.settings

    def save(self, new_settings=None):
        if new_settings is not None:
            merged = dict(self.settings)
            merged.update(new_settings)
            self.settings = _validate_settings(merged)
        else:
            self.settings = _validate_settings(self.settings)

        parent = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(parent, exist_ok=True)
        tmp_path = self.path + '.tmp'
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.path)
        return self.settings

    def reset_defaults(self):
        self.settings = dict(DEFAULT_SETTINGS)
        return self.save()


def _to_datetime(value):
    if isinstance(value, datetime.datetime):
        return value
    text = ' '.join(str(value).strip().split())
    return datetime.datetime.strptime(text, '%Y-%m-%d %H:%M:%S')


def calculate_parking_fee(entry_dt, exit_dt, settings=None):
    """
    计算停车时长与费用。
    规则：free_minutes 分钟内免费，之后不足 1 小时按 1 小时计，每满 24 小时按 daily_cap 封顶。
    :return: (整小时数, 剩余分钟数, 费用float)
    """
    settings = settings or DEFAULT_SETTINGS
    start = _to_datetime(entry_dt)
    end = _to_datetime(exit_dt)
    total_seconds = (end - start).total_seconds()
    if total_seconds < 0:
        return 0, 0, 0.0

    total_minutes = int(total_seconds // 60)
    hours, minutes = divmod(total_minutes, 60)

    free_minutes = int(settings.get('free_minutes', 30))
    hourly_rate = float(settings.get('hourly_rate', 5.0))
    daily_cap = float(settings.get('daily_cap', 20.0))

    if total_minutes <= free_minutes:
        return hours, minutes, 0.0

    full_days, rem_minutes = divmod(total_minutes, 1440)
    if rem_minutes == 0:
        rem_fee = 0.0
    else:
        rem_fee = min(daily_cap, math.ceil(rem_minutes / 60.0) * hourly_rate)
    fee = round(full_days * daily_cap + rem_fee, 2)
    return hours, minutes, fee
