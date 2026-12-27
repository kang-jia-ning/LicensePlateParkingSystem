# -*- coding: utf-8 -*-
"""停车场业务 SQLite 数据访问层（替代原业务 CSV 存储）"""
import datetime
import os
import shutil
import sqlite3
from contextlib import closing

import pandas as pd

from settings import calculate_parking_fee

TIME_FMT = '%Y-%m-%d %H:%M:%S'

REGISTERED_COLUMNS = [
    '序号', '车辆牌照', '车牌颜色', '照片路径', '登记日期', '截止日期',
    '业主姓名', '业主电话', '业主地址', '修改时间'
]
RECORD_COLUMNS = [
    '序号', '车辆牌照', '车牌颜色', '进入时间', '外出时间', '车辆类型',
    '停车时长(分)', '费用'
]

_REGISTERED_FIELD_MAP = {
    '车牌颜色': 'plate_color', 'plate_color': 'plate_color',
    '照片路径': 'photo_path', 'photo_path': 'photo_path',
    '登记日期': 'register_date', 'register_date': 'register_date',
    '截止日期': 'expire_date', 'expire_date': 'expire_date',
    '业主姓名': 'owner_name', 'owner_name': 'owner_name',
    '业主电话': 'owner_phone', 'owner_phone': 'owner_phone',
    '业主地址': 'owner_address', 'owner_address': 'owner_address',
    '修改时间': 'updated_at', 'updated_at': 'updated_at',
}

_RECORD_FIELD_MAP = {
    '车牌颜色': 'plate_color', 'plate_color': 'plate_color',
    '进入时间': 'entry_time', 'entry_time': 'entry_time',
    '外出时间': 'exit_time', 'exit_time': 'exit_time',
    '车辆类型': 'vehicle_type', 'vehicle_type': 'vehicle_type',
    '停车时长(分)': 'duration_minutes', 'duration_minutes': 'duration_minutes',
    '费用': 'fee', 'fee': 'fee',
}


def _clean_text(value):
    if value is None:
        return ''
    try:
        if pd.isna(value):
            return ''
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def normalize_datetime_text(value):
    """将时间字符串或 datetime 规范为 'YYYY-MM-DD HH:MM:SS'，空值返回 None，非法抛出 ValueError"""
    if isinstance(value, (datetime.datetime, pd.Timestamp)):
        return value.strftime(TIME_FMT)
    if isinstance(value, datetime.date):
        return datetime.datetime(value.year, value.month, value.day).strftime(TIME_FMT)
    text = ' '.join(_clean_text(value).split())
    if not text or text.lower() in ('nan', 'none', 'null'):
        return None
    for fmt in (TIME_FMT, '%Y-%m-%d %H:%M', '%Y/%m/%d %H:%M:%S', '%Y-%m-%d'):
        try:
            return datetime.datetime.strptime(text, fmt).strftime(TIME_FMT)
        except ValueError:
            continue
    raise ValueError(f'时间格式错误: {value}')


def normalize_date_text(value):
    """将日期字符串/datetime 规范为 'YYYY-MM-DD'，非法抛出 ValueError"""
    if isinstance(value, (datetime.datetime, datetime.date, pd.Timestamp)):
        return value.strftime('%Y-%m-%d')
    text = ' '.join(_clean_text(value).split())
    if not text:
        return None
    for fmt in ('%Y-%m-%d', '%Y/%m/%d', '%Y.%m.%d'):
        try:
            return datetime.datetime.strptime(text, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    raise ValueError(f'日期格式错误(应为YYYY-MM-DD): {value}')


# 兼容旧内部调用名
_normalize_date_text = normalize_date_text


def _now_str():
    return datetime.datetime.now().strftime(TIME_FMT)


class DatabaseManager:
    def __init__(self, db_path='data/parking.db'):
        self.db_path = db_path
        parent = os.path.dirname(os.path.abspath(db_path))
        os.makedirs(parent, exist_ok=True)
        self._init_schema()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self):
        with closing(self._connect()) as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            with conn:
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS registered_vehicles (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        plate_number TEXT NOT NULL UNIQUE,
                        plate_color TEXT,
                        photo_path TEXT,
                        register_date TEXT,
                        expire_date TEXT,
                        owner_name TEXT DEFAULT '',
                        owner_phone TEXT DEFAULT '',
                        owner_address TEXT DEFAULT '',
                        updated_at TEXT
                    )
                ''')
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS parking_records (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        plate_number TEXT NOT NULL,
                        plate_color TEXT,
                        entry_time TEXT,
                        exit_time TEXT,
                        vehicle_type TEXT,
                        duration_minutes INTEGER,
                        fee REAL NOT NULL DEFAULT 0
                    )
                ''')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_records_plate_exit ON parking_records(plate_number, exit_time)')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_records_entry_time ON parking_records(entry_time)')

    # ---------------- 登记车辆（白名单） ----------------

    def add_registered(self, plate_number, plate_color='蓝色', photo_path='',
                       register_date='', expire_date='', owner_name='',
                       owner_phone='', owner_address='', updated_at=None):
        plate = _clean_text(plate_number).upper()
        if not plate:
            raise ValueError('车牌号不能为空')
        reg_date = _normalize_date_text(register_date) if _clean_text(register_date) else ''
        exp_date = _normalize_date_text(expire_date) if _clean_text(expire_date) else ''
        now_text = updated_at or _now_str()
        with closing(self._connect()) as conn:
            with conn:
                try:
                    cur = conn.execute('''
                        INSERT INTO registered_vehicles
                        (plate_number, plate_color, photo_path, register_date, expire_date,
                         owner_name, owner_phone, owner_address, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (plate, _clean_text(plate_color) or '未知', _clean_text(photo_path),
                          reg_date, exp_date, _clean_text(owner_name),
                          _clean_text(owner_phone), _clean_text(owner_address), now_text))
                    return cur.lastrowid
                except sqlite3.IntegrityError as e:
                    raise ValueError(f'车牌号 {plate} 已存在') from e

    def get_registered_by_id(self, reg_id):
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT * FROM registered_vehicles WHERE id=?', (int(reg_id),)).fetchone()
            return dict(row) if row else None

    def get_registered_photo_paths(self, ids):
        ids = [int(i) for i in ids]
        if not ids:
            return []
        placeholders = ','.join('?' for _ in ids)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f'SELECT photo_path FROM registered_vehicles WHERE id IN ({placeholders})', ids
            ).fetchall()
            return [r['photo_path'] for r in rows if r['photo_path']]

    @staticmethod
    def _build_registered_updates(fields_dict):
        updates = {}
        for k, v in (fields_dict or {}).items():
            col = _REGISTERED_FIELD_MAP.get(k)
            if not col:
                continue
            if col in ('register_date', 'expire_date') and _clean_text(v):
                updates[col] = normalize_date_text(v)
            else:
                updates[col] = _clean_text(v)
        if updates:
            updates.setdefault('updated_at', _now_str())
        return updates

    def _execute_registered_update(self, where_sql, where_param, updates):
        if not updates:
            return False
        set_clause = ', '.join(f'{col}=?' for col in updates)
        params = list(updates.values()) + [where_param]
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute(
                    f'UPDATE registered_vehicles SET {set_clause} WHERE {where_sql}=?', params
                )
                return cur.rowcount > 0

    def update_registered(self, plate_number, fields_dict):
        plate = _clean_text(plate_number).upper()
        updates = self._build_registered_updates(fields_dict)
        return self._execute_registered_update('plate_number', plate, updates)

    def update_registered_by_id(self, reg_id, fields_dict):
        updates = self._build_registered_updates(fields_dict)
        return self._execute_registered_update('id', int(reg_id), updates)

    def delete_registered_by_ids(self, ids):
        ids = [int(i) for i in ids]
        if not ids:
            return 0
        placeholders = ','.join('?' for _ in ids)
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute(f'DELETE FROM registered_vehicles WHERE id IN ({placeholders})', ids)
                return cur.rowcount

    def get_registered(self, plate_number):
        plate = _clean_text(plate_number).upper()
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT * FROM registered_vehicles WHERE plate_number=?', (plate,)).fetchone()
            return dict(row) if row else None

    def search_registered(self, keyword=''):
        keyword = _clean_text(keyword)
        with closing(self._connect()) as conn:
            if keyword:
                like = f'%{keyword}%'
                rows = conn.execute('''
                    SELECT * FROM registered_vehicles
                    WHERE plate_number LIKE ? OR owner_name LIKE ?
                    ORDER BY id DESC
                ''', (like, like)).fetchall()
            else:
                rows = conn.execute('SELECT * FROM registered_vehicles ORDER BY id DESC').fetchall()
            return [dict(r) for r in rows]

    def list_registered(self):
        return self.search_registered('')

    def upsert_registered_batch(self, rows):
        """
        批量导入白名单。
        :param rows: dict 列表，键可为中文列名（车辆牌照/车牌颜色/登记日期/截止日期等）
        :return: {'inserted': int, 'updated': int, 'errors': list[str]}
        """
        result = {'inserted': 0, 'updated': 0, 'errors': []}
        now_text = _now_str()
        for idx, row in enumerate(rows, start=2):
            try:
                plate = _clean_text(row.get('车辆牌照', row.get('plate_number', ''))).upper()
                if not plate:
                    raise ValueError('车牌号为空')
                reg_date = _normalize_date_text(row.get('登记日期', row.get('register_date', '')))
                exp_date = _normalize_date_text(row.get('截止日期', row.get('expire_date', '')))
                if not reg_date or not exp_date:
                    raise ValueError('登记日期或截止日期为空')
                if exp_date <= reg_date:
                    raise ValueError('截止日期必须大于登记日期')
                color = _clean_text(row.get('车牌颜色', row.get('plate_color', ''))) or '蓝色'
                name = _clean_text(row.get('业主姓名', ''))
                phone = _clean_text(row.get('业主电话', ''))
                address = _clean_text(row.get('业主地址', ''))

                with closing(self._connect()) as conn:
                    with conn:
                        existing = conn.execute(
                            'SELECT id FROM registered_vehicles WHERE plate_number=?', (plate,)
                        ).fetchone()
                        if existing:
                            conn.execute('''
                                UPDATE registered_vehicles
                                SET plate_color=?, register_date=?, expire_date=?,
                                    owner_name=?, owner_phone=?, owner_address=?, updated_at=?
                                WHERE plate_number=?
                            ''', (color, reg_date, exp_date, name, phone, address, now_text, plate))
                            result['updated'] += 1
                        else:
                            conn.execute('''
                                INSERT INTO registered_vehicles
                                (plate_number, plate_color, photo_path, register_date, expire_date,
                                 owner_name, owner_phone, owner_address, updated_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ''', (plate, color, '', reg_date, exp_date, name, phone, address, now_text))
                            result['inserted'] += 1
            except Exception as e:
                result['errors'].append(f'第{idx}行: {e}')
        return result

    # ---------------- 进出记录 ----------------

    def create_entry(self, plate_number, plate_color='未知', entry_time=None, vehicle_type='外来车辆'):
        plate = _clean_text(plate_number).upper()
        entry_text = normalize_datetime_text(entry_time) if entry_time else _now_str()
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute('''
                    INSERT INTO parking_records
                    (plate_number, plate_color, entry_time, exit_time, vehicle_type, duration_minutes, fee)
                    VALUES (?, ?, ?, NULL, ?, NULL, 0)
                ''', (plate, _clean_text(plate_color) or '未知', entry_text, _clean_text(vehicle_type)))
                return cur.lastrowid

    def _insert_closed_or_orphan_record(self, plate_number, plate_color, entry_time, exit_time, vehicle_type, settings=None):
        plate = _clean_text(plate_number).upper()
        entry_text = normalize_datetime_text(entry_time) if entry_time else None
        exit_text = normalize_datetime_text(exit_time) if exit_time else None
        duration_min = None
        fee = 0.0
        if entry_text and exit_text:
            entry_dt = datetime.datetime.strptime(entry_text, TIME_FMT)
            exit_dt = datetime.datetime.strptime(exit_text, TIME_FMT)
            hours, minutes, fee = calculate_parking_fee(entry_dt, exit_dt, settings)
            duration_min = int((exit_dt - entry_dt).total_seconds() // 60)
            duration_min = max(0, duration_min)
            _ = hours, minutes
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute('''
                    INSERT INTO parking_records
                    (plate_number, plate_color, entry_time, exit_time, vehicle_type, duration_minutes, fee)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (plate, _clean_text(plate_color), entry_text, exit_text,
                      _clean_text(vehicle_type), duration_min, fee))
                return cur.lastrowid

    def find_open_entry(self, plate_number):
        plate = _clean_text(plate_number).upper()
        with closing(self._connect()) as conn:
            row = conn.execute('''
                SELECT * FROM parking_records
                WHERE plate_number=? AND entry_time IS NOT NULL AND entry_time != ''
                      AND (exit_time IS NULL OR exit_time='')
                ORDER BY entry_time DESC, id DESC LIMIT 1
            ''', (plate,)).fetchone()
            return dict(row) if row else None

    def close_entry(self, record_id, exit_time, duration_minutes, fee):
        exit_text = normalize_datetime_text(exit_time)
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute('''
                    UPDATE parking_records
                    SET exit_time=?, duration_minutes=?, fee=?
                    WHERE id=?
                ''', (exit_text, int(duration_minutes), float(fee), int(record_id)))
                return cur.rowcount > 0

    def count_in_park(self):
        with closing(self._connect()) as conn:
            row = conn.execute('''
                SELECT COUNT(DISTINCT plate_number) AS cnt FROM parking_records
                WHERE entry_time IS NOT NULL AND entry_time != ''
                      AND (exit_time IS NULL OR exit_time='')
            ''').fetchone()
            return int(row['cnt']) if row else 0

    def list_records(self):
        return self.search_records('')

    def search_records(self, keyword=''):
        keyword = _clean_text(keyword)
        with closing(self._connect()) as conn:
            if keyword:
                like = f'%{keyword}%'
                rows = conn.execute('''
                    SELECT * FROM parking_records WHERE plate_number LIKE ?
                    ORDER BY id DESC
                ''', (like,)).fetchall()
            else:
                rows = conn.execute('SELECT * FROM parking_records ORDER BY id DESC').fetchall()
            return [dict(r) for r in rows]

    def get_records_by_ids(self, ids):
        ids = [int(i) for i in ids]
        if not ids:
            return []
        placeholders = ','.join('?' for _ in ids)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f'SELECT * FROM parking_records WHERE id IN ({placeholders})', ids
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_records_by_ids(self, ids):
        ids = [int(i) for i in ids]
        if not ids:
            return 0
        placeholders = ','.join('?' for _ in ids)
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute(f'DELETE FROM parking_records WHERE id IN ({placeholders})', ids)
                return cur.rowcount

    def update_record(self, record_id, fields_dict):
        updates = {}
        for k, v in (fields_dict or {}).items():
            col = _RECORD_FIELD_MAP.get(k)
            if not col:
                continue
            if col in ('entry_time', 'exit_time'):
                updates[col] = normalize_datetime_text(v) if _clean_text(v) else None
            elif col == 'duration_minutes':
                text = _clean_text(v)
                updates[col] = int(float(text)) if text else None
            elif col == 'fee':
                text = _clean_text(v)
                updates[col] = float(text) if text else 0.0
            else:
                updates[col] = _clean_text(v)
        if not updates:
            return False
        set_clause = ', '.join(f'{col}=?' for col in updates)
        params = list(updates.values()) + [int(record_id)]
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute(f'UPDATE parking_records SET {set_clause} WHERE id=?', params)
                return cur.rowcount > 0

    def update_record_with_recalc(self, record_id, fields_dict, settings=None):
        """更新出入记录（颜色/进出时间/类型），并在进出时间变化时自动重算时长与费用。

        任何时间格式非法或外出早于进入都会抛 ValueError，且不会写入半截数据。
        若记录原本没有进入时间（历史孤儿外出记录）且本次未改动进入时间，则保留原样仅改其他字段。
        """
        rec = None
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT * FROM parking_records WHERE id=?', (int(record_id),)).fetchone()
            if row:
                rec = dict(row)
        if rec is None:
            raise ValueError(f'记录不存在(id={record_id})')

        updates = {}
        allowed_en = {'plate_color', 'entry_time', 'exit_time', 'vehicle_type'}
        for k, v in (fields_dict or {}).items():
            col = _RECORD_FIELD_MAP.get(k) if _RECORD_FIELD_MAP.get(k) in allowed_en else (k if k in allowed_en else None)
            if col:
                updates[col] = v
        merged = dict(rec)
        merged.update(updates)

        color = _clean_text(merged.get('plate_color')) or '未知'
        vtype = _clean_text(merged.get('vehicle_type')) or '外来车辆'
        entry_text = normalize_datetime_text(merged.get('entry_time')) if _clean_text(merged.get('entry_time')) else None
        exit_text = normalize_datetime_text(merged.get('exit_time')) if _clean_text(merged.get('exit_time')) else None

        duration_min = None
        fee = 0.0
        if entry_text and exit_text:
            entry_dt = datetime.datetime.strptime(entry_text, TIME_FMT)
            exit_dt = datetime.datetime.strptime(exit_text, TIME_FMT)
            if exit_dt < entry_dt:
                raise ValueError(f'外出时间({exit_text})不能早于进入时间({entry_text})')
            hours, minutes, fee = calculate_parking_fee(entry_dt, exit_dt, settings)
            duration_min = max(0, int((exit_dt - entry_dt).total_seconds() // 60))

        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute('''
                    UPDATE parking_records
                    SET plate_color=?, entry_time=?, exit_time=?, vehicle_type=?, duration_minutes=?, fee=?
                    WHERE id=?
                ''', (color, entry_text, exit_text, vtype, duration_min, float(fee), int(record_id)))
                return cur.rowcount > 0

    def backup_database(self, backup_dir=None, keep=10):
        """用 SQLite 在线备份 API 备份数据库（兼容 WAL 模式，保证已提交数据完整）"""
        db_dir = os.path.dirname(os.path.abspath(self.db_path))
        backup_dir = backup_dir or os.path.join(db_dir, 'backup')
        os.makedirs(backup_dir, exist_ok=True)
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:21]
        dest_path = os.path.join(backup_dir, f'parking_{stamp}.db')
        src = self._connect()
        try:
            dst = sqlite3.connect(dest_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()

        # 清理多余旧备份，仅保留最近 keep 份
        try:
            backups = sorted(
                [f for f in os.listdir(backup_dir) if f.startswith('parking_') and f.endswith('.db')],
                reverse=True,
            )
            for old_name in backups[int(keep):]:
                try:
                    os.remove(os.path.join(backup_dir, old_name))
                except OSError:
                    pass
        except OSError:
            pass
        return dest_path

    def archive_stale_open_entries(self, older_than_hours=24, now=None, settings=None):
        """将超过指定时长仍未出场的历史记录归档闭合（释放车位占用），返回归档条数。

        估算外出时间取 min(当前归档截止时间, 入场时间 + 2小时)，费用按正常费率计算，
        不删除历史记录本身，仅补齐出场时间、时长与费用。
        """
        now = now or datetime.datetime.now()
        cutoff_dt = now - datetime.timedelta(hours=float(older_than_hours))
        cutoff_text = cutoff_dt.strftime(TIME_FMT)
        with closing(self._connect()) as conn:
            rows = [dict(r) for r in conn.execute('''
                SELECT id, entry_time FROM parking_records
                WHERE entry_time IS NOT NULL AND entry_time != ''
                      AND (exit_time IS NULL OR exit_time='')
                      AND entry_time <= ?
            ''', (cutoff_text,)).fetchall()]

        count = 0
        with closing(self._connect()) as conn:
            with conn:
                for r in rows:
                    try:
                        entry_dt = datetime.datetime.strptime(r['entry_time'], TIME_FMT)
                    except ValueError:
                        continue
                    exit_dt = min(cutoff_dt, entry_dt + datetime.timedelta(hours=2))
                    exit_text = exit_dt.strftime(TIME_FMT)
                    duration_min = max(0, int((exit_dt - entry_dt).total_seconds() // 60))
                    _, _, fee = calculate_parking_fee(entry_dt, exit_dt, settings)
                    cur = conn.execute('''
                        UPDATE parking_records
                        SET exit_time=?, duration_minutes=?, fee=?
                        WHERE id=? AND (exit_time IS NULL OR exit_time='')
                    ''', (exit_text, duration_min, float(fee), r['id']))
                    count += cur.rowcount
        return count

    def today_summary(self):
        today = datetime.datetime.now().strftime('%Y-%m-%d')
        with closing(self._connect()) as conn:
            entry_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM parking_records WHERE substr(entry_time, 1, 10)=?", (today,)
            ).fetchone()
            exit_row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(fee), 0) AS income FROM parking_records WHERE substr(exit_time, 1, 10)=?",
                (today,)
            ).fetchone()
            return {
                'entry_count': int(entry_row['cnt']) if entry_row else 0,
                'exit_count': int(exit_row['cnt']) if exit_row else 0,
                'income': float(exit_row['income']) if exit_row else 0.0,
            }

    def daily_stats(self, days=7):
        today = datetime.datetime.now().date()
        day_keys = [(today - datetime.timedelta(days=i)).strftime('%Y-%m-%d') for i in range(days - 1, -1, -1)]
        stats = {d: {'date': d, 'entry_count': 0, 'exit_count': 0, 'income': 0.0} for d in day_keys}
        start_date = day_keys[0]
        with closing(self._connect()) as conn:
            for row in conn.execute('''
                SELECT substr(entry_time, 1, 10) AS d, COUNT(*) AS cnt
                FROM parking_records WHERE entry_time IS NOT NULL AND substr(entry_time, 1, 10)>=?
                GROUP BY substr(entry_time, 1, 10)
            ''', (start_date,)).fetchall():
                if row['d'] in stats:
                    stats[row['d']]['entry_count'] = int(row['cnt'])
            for row in conn.execute('''
                SELECT substr(exit_time, 1, 10) AS d, COUNT(*) AS cnt, COALESCE(SUM(fee), 0) AS income
                FROM parking_records WHERE exit_time IS NOT NULL AND substr(exit_time, 1, 10)>=?
                GROUP BY substr(exit_time, 1, 10)
            ''', (start_date,)).fetchall():
                if row['d'] in stats:
                    stats[row['d']]['exit_count'] = int(row['cnt'])
                    stats[row['d']]['income'] = float(row['income'])
        return [stats[d] for d in day_keys]

    # ---------------- DataFrame 适配与 CSV 迁移 ----------------

    @staticmethod
    def to_legacy_dataframe(rows, kind):
        if kind == 'registered':
            records = []
            for r in rows:
                records.append({
                    '序号': r.get('id', 0),
                    '车辆牌照': r.get('plate_number') or '',
                    '车牌颜色': r.get('plate_color') or '',
                    '照片路径': r.get('photo_path') or '',
                    '登记日期': r.get('register_date') or '',
                    '截止日期': r.get('expire_date') or '',
                    '业主姓名': r.get('owner_name') or '',
                    '业主电话': r.get('owner_phone') or '',
                    '业主地址': r.get('owner_address') or '',
                    '修改时间': r.get('updated_at') or '',
                })
            return pd.DataFrame(records, columns=REGISTERED_COLUMNS)

        records = []
        for r in rows:
            duration = r.get('duration_minutes')
            fee = r.get('fee', 0)
            records.append({
                '序号': r.get('id', 0),
                '车辆牌照': r.get('plate_number') or '',
                '车牌颜色': r.get('plate_color') or '',
                '进入时间': r.get('entry_time') or '',
                '外出时间': r.get('exit_time') or '',
                '车辆类型': r.get('vehicle_type') or '',
                '停车时长(分)': int(duration) if duration is not None and not pd.isna(duration) else '',
                '费用': f'{float(fee or 0):.0f}' if fee is not None else '0',
            })
        return pd.DataFrame(records, columns=RECORD_COLUMNS)

    def migrate_from_csv_if_needed(self, register_csv='data/register_info.csv',
                                   records_csv='data/clock_in_records.csv', settings=None):
        """将历史 CSV 一次性迁移到 SQLite（首次自动备份），返回是否执行了迁移"""
        db_dir = os.path.dirname(os.path.abspath(self.db_path))
        marker = os.path.join(db_dir, '.migrated_to_sqlite')
        if os.path.exists(marker):
            return False

        with closing(self._connect()) as conn:
            reg_cnt = conn.execute('SELECT COUNT(*) FROM registered_vehicles').fetchone()[0]
            rec_cnt = conn.execute('SELECT COUNT(*) FROM parking_records').fetchone()[0]
        if reg_cnt > 0 or rec_cnt > 0:
            with open(marker, 'w', encoding='utf-8') as f:
                f.write(datetime.datetime.now().strftime(TIME_FMT))
            return False

        sources = [p for p in (register_csv, records_csv) if p and os.path.exists(p)]
        if not sources:
            with open(marker, 'w', encoding='utf-8') as f:
                f.write(datetime.datetime.now().strftime(TIME_FMT))
            return False

        backup_dir = os.path.join(db_dir, f"backup_csv_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}")
        os.makedirs(backup_dir, exist_ok=True)
        for p in sources:
            shutil.copy2(p, os.path.join(backup_dir, os.path.basename(p)))

        if os.path.exists(register_csv):
            reg_df = self._read_csv_any_encoding(register_csv)
            # 历史 CSV 尽量保留可解析的记录，按车牌去重忽略冲突
            for _, row in reg_df.iterrows():
                plate = _clean_text(row.get('车辆牌照', '')).upper()
                if not plate:
                    continue
                try:
                    photo = _clean_text(row.get('照片路径', ''))
                    updated = normalize_datetime_text(row.get('修改时间', '')) if _clean_text(row.get('修改时间', '')) else None
                    with closing(self._connect()) as conn:
                        with conn:
                            reg_date = ''
                            exp_date = ''
                            try:
                                reg_date = _normalize_date_text(row.get('登记日期', '')) or ''
                            except ValueError:
                                pass
                            try:
                                exp_date = _normalize_date_text(row.get('截止日期', '')) or ''
                            except ValueError:
                                pass
                            conn.execute('''
                                INSERT OR IGNORE INTO registered_vehicles
                                (plate_number, plate_color, photo_path, register_date, expire_date,
                                 owner_name, owner_phone, owner_address, updated_at)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ''', (plate, _clean_text(row.get('车牌颜色', '')) or '未知', photo,
                                  reg_date, exp_date, _clean_text(row.get('业主姓名', '')),
                                  _clean_text(row.get('业主电话', '')), _clean_text(row.get('业主地址', '')),
                                  updated or _now_str()))
                except Exception:
                    continue

        if os.path.exists(records_csv):
            rec_df = self._read_csv_any_encoding(records_csv)
            items = []
            for idx, row in rec_df.iterrows():
                entry_raw = normalize_datetime_text(row.get('进入时间', '')) if _clean_text(row.get('进入时间', '')) else None
                exit_raw = normalize_datetime_text(row.get('外出时间', '')) if _clean_text(row.get('外出时间', '')) else None
                ref_time = entry_raw or exit_raw or '9999-12-31 23:59:59'
                plate = _clean_text(row.get('车辆牌照', '')).upper()
                if not plate:
                    continue
                items.append((ref_time, int(idx) if isinstance(idx, (int, float)) else len(items),
                              plate, _clean_text(row.get('车牌颜色', '')),
                              entry_raw, exit_raw, _clean_text(row.get('车辆类型', ''))))
            items.sort(key=lambda x: (x[0], x[1]))

            open_entries = {}  # plate -> list of (entry_dt_str, record_id)
            for _, _, plate, color, entry_raw, exit_raw, vtype in items:
                if entry_raw and exit_raw:
                    self._insert_closed_or_orphan_record(plate, color, entry_raw, exit_raw, vtype, settings)
                elif entry_raw:
                    rec_id = self.create_entry(plate, color, entry_raw, vtype)
                    open_entries.setdefault(plate, []).append((entry_raw, rec_id))
                elif exit_raw:
                    candidates = [(t, rid) for t, rid in open_entries.get(plate, []) if t <= exit_raw]
                    if candidates:
                        entry_text, rec_id = max(candidates, key=lambda x: x[0])
                        open_entries[plate] = [(t, rid) for t, rid in open_entries[plate] if rid != rec_id]
                        entry_dt = datetime.datetime.strptime(entry_text, TIME_FMT)
                        exit_dt = datetime.datetime.strptime(exit_raw, TIME_FMT)
                        _, _, fee = calculate_parking_fee(entry_dt, exit_dt, settings)
                        duration_min = max(0, int((exit_dt - entry_dt).total_seconds() // 60))
                        self.close_entry(rec_id, exit_raw, duration_min, fee)
                    else:
                        self._insert_closed_or_orphan_record(plate, color, None, exit_raw, vtype, settings)

        with open(marker, 'w', encoding='utf-8') as f:
            f.write(datetime.datetime.now().strftime(TIME_FMT))
        return True

    @staticmethod
    def _read_csv_any_encoding(path):
        for enc in ('utf-8-sig', 'utf-8', 'gbk', 'gb18030'):
            try:
                return pd.read_csv(path, encoding=enc, dtype=str)
            except Exception:
                continue
        return pd.DataFrame()
