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
    '固定车位', '业主姓名', '业主电话', '业主地址', '修改时间'
]
RECORD_COLUMNS = [
    '序号', '车辆牌照', '车牌颜色', '进入时间', '外出时间', '车辆类型',
    '车位号', '停车时长(分)', '费用'
]

SPACE_STATUS_LABELS = {
    'free': '空闲',
    'occupied': '已占用',
    'reserved': '月租预留',
    'fault': '故障维护',
}

# 默认停车场布局：地下2层(B1/B2) x 每层4个区(A/B/C/D)，每区50个车位，共400个
DEFAULT_ZONE_SPECS = [
    ('B1-A', 'B1', '地下一层A区', 50),
    ('B1-B', 'B1', '地下一层B区', 50),
    ('B1-C', 'B1', '地下一层C区', 50),
    ('B1-D', 'B1', '地下一层D区', 50),
    ('B2-A', 'B2', '地下二层A区', 50),
    ('B2-B', 'B2', '地下二层B区', 50),
    ('B2-C', 'B2', '地下二层C区', 50),
    ('B2-D', 'B2', '地下二层D区', 50),
]

_REGISTERED_FIELD_MAP = {
    '车牌颜色': 'plate_color', 'plate_color': 'plate_color',
    '照片路径': 'photo_path', 'photo_path': 'photo_path',
    '登记日期': 'register_date', 'register_date': 'register_date',
    '截止日期': 'expire_date', 'expire_date': 'expire_date',
    '固定车位': 'fixed_space_no', 'fixed_space_no': 'fixed_space_no',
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
    '车位号': 'space_no', 'space_no': 'space_no',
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


def _validate_fixed_space_in_conn(conn, space_no, exclude_plate=None):
    space_no = _clean_text(space_no).upper()
    if not space_no:
        return ''
    row = conn.execute('SELECT space_no FROM parking_spaces WHERE space_no=?', (space_no,)).fetchone()
    if not row:
        raise ValueError(f'固定车位号「{space_no}」不存在，请检查格式（如 B1-A-001）')
    q = 'SELECT plate_number FROM registered_vehicles WHERE fixed_space_no=?'
    params = [space_no]
    if exclude_plate:
        q += ' AND plate_number != ?'
        params.append(exclude_plate)
    other = conn.execute(q, params).fetchone()
    if other:
        raise ValueError(f'车位 {space_no} 已被车牌 {other[0]} 绑定为固定车位')
    return space_no


def _sync_reserved_spaces(conn):
    """保持月租预留状态一致：已绑定固定车位且空闲 -> reserved；不再绑定固定车位且仍为预留 -> free"""
    now_text = _now_str()
    conn.execute('''
        UPDATE parking_spaces SET status='free', updated_at=?
        WHERE status='reserved'
          AND space_no NOT IN (SELECT fixed_space_no FROM registered_vehicles WHERE fixed_space_no != '')
    ''', (now_text,))
    conn.execute('''
        UPDATE parking_spaces SET status='reserved', updated_at=?
        WHERE status='free'
          AND space_no IN (SELECT fixed_space_no FROM registered_vehicles WHERE fixed_space_no != '')
    ''', (now_text,))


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
                        fixed_space_no TEXT NOT NULL DEFAULT '',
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
                        space_no TEXT NOT NULL DEFAULT '',
                        duration_minutes INTEGER,
                        fee REAL NOT NULL DEFAULT 0
                    )
                ''')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_records_plate_exit ON parking_records(plate_number, exit_time)')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_records_entry_time ON parking_records(entry_time)')
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS parking_zones (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        code TEXT NOT NULL UNIQUE,
                        floor TEXT NOT NULL,
                        zone_name TEXT NOT NULL,
                        capacity INTEGER NOT NULL,
                        sort_order INTEGER NOT NULL DEFAULT 0
                    )
                ''')
                conn.execute('''
                    CREATE TABLE IF NOT EXISTS parking_spaces (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        space_no TEXT NOT NULL UNIQUE,
                        zone_id INTEGER NOT NULL,
                        status TEXT NOT NULL DEFAULT 'free',
                        plate_number TEXT DEFAULT '',
                        record_id INTEGER,
                        updated_at TEXT
                    )
                ''')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_spaces_zone_status ON parking_spaces(zone_id, status)')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_spaces_record ON parking_spaces(record_id)')
                conn.execute('CREATE INDEX IF NOT EXISTS idx_spaces_plate ON parking_spaces(plate_number)')

                # 平滑升级已有数据库（已有行不受影响，仅新增带默认值的列）
                self._ensure_column(conn, 'registered_vehicles', 'fixed_space_no', "TEXT NOT NULL DEFAULT ''")
                self._ensure_column(conn, 'parking_records', 'space_no', "TEXT NOT NULL DEFAULT ''")
                conn.execute('CREATE INDEX IF NOT EXISTS idx_records_space ON parking_records(space_no)')
                self._seed_default_zones_in_conn(conn)

    @staticmethod
    def _ensure_column(conn, table, column, ddl_type):
        cols = [r[1] for r in conn.execute(f'PRAGMA table_info({table})').fetchall()]
        if column not in cols:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl_type}')

    @staticmethod
    def _seed_default_zones_in_conn(conn):
        cnt = conn.execute('SELECT COUNT(*) FROM parking_zones').fetchone()[0]
        if cnt > 0:
            return
        now_text = _now_str()
        for sort_idx, (code, floor, zone_name, capacity) in enumerate(DEFAULT_ZONE_SPECS):
            cur = conn.execute(
                'INSERT OR IGNORE INTO parking_zones (code, floor, zone_name, capacity, sort_order) VALUES (?, ?, ?, ?, ?)',
                (code, floor, zone_name, int(capacity), sort_idx)
            )
            row = conn.execute('SELECT id FROM parking_zones WHERE code=?', (code,)).fetchone()
            zone_id = row[0]
            for i in range(1, int(capacity) + 1):
                space_no = f'{code}-{i:03d}'
                conn.execute('''
                    INSERT OR IGNORE INTO parking_spaces
                    (space_no, zone_id, status, plate_number, record_id, updated_at)
                    VALUES (?, ?, 'free', '', NULL, ?)
                ''', (space_no, zone_id, now_text))

    # ---------------- 登记车辆（白名单） ----------------

    def add_registered(self, plate_number, plate_color='蓝色', photo_path='',
                       register_date='', expire_date='', owner_name='',
                       owner_phone='', owner_address='', fixed_space_no='', updated_at=None):
        plate = _clean_text(plate_number).upper()
        if not plate:
            raise ValueError('车牌号不能为空')
        reg_date = _normalize_date_text(register_date) if _clean_text(register_date) else ''
        exp_date = _normalize_date_text(expire_date) if _clean_text(expire_date) else ''
        now_text = updated_at or _now_str()
        with closing(self._connect()) as conn:
            with conn:
                fixed_no = _validate_fixed_space_in_conn(conn, fixed_space_no, exclude_plate=plate)
                try:
                    cur = conn.execute('''
                        INSERT INTO registered_vehicles
                        (plate_number, plate_color, photo_path, register_date, expire_date,
                         owner_name, owner_phone, owner_address, fixed_space_no, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (plate, _clean_text(plate_color) or '未知', _clean_text(photo_path),
                          reg_date, exp_date, _clean_text(owner_name),
                          _clean_text(owner_phone), _clean_text(owner_address), fixed_no, now_text))
                    _sync_reserved_spaces(conn)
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
        with closing(self._connect()) as conn:
            with conn:
                cur_plate_row = conn.execute(
                    f'SELECT plate_number FROM registered_vehicles WHERE {where_sql}=?', (where_param,)
                ).fetchone()
                cur_plate = cur_plate_row[0] if cur_plate_row else None
                if 'fixed_space_no' in updates:
                    updates['fixed_space_no'] = _validate_fixed_space_in_conn(
                        conn, updates['fixed_space_no'], exclude_plate=cur_plate
                    )
                set_clause = ', '.join(f'{col}=?' for col in updates)
                params = list(updates.values()) + [where_param]
                cur = conn.execute(
                    f'UPDATE registered_vehicles SET {set_clause} WHERE {where_sql}=?', params
                )
                _sync_reserved_spaces(conn)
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
                _sync_reserved_spaces(conn)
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
                    WHERE plate_number LIKE ? OR owner_name LIKE ? OR fixed_space_no LIKE ?
                    ORDER BY id DESC
                ''', (like, like, like)).fetchall()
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

    @staticmethod
    def _pick_space_no_in_conn(conn, plate, manual_space_no=None):
        """在事务内为入场车辆挑选车位号：显式指定优先，其次月租固定车位，最后按区域顺序取空闲车位"""
        plate = _clean_text(plate).upper()
        if manual_space_no:
            space_no = _clean_text(manual_space_no).upper()
            row = conn.execute('SELECT * FROM parking_spaces WHERE space_no=?', (space_no,)).fetchone()
            if not row:
                raise ValueError(f'车位 {space_no} 不存在')
            status = row['status']
            if status == 'fault':
                raise ValueError(f'车位 {space_no} 处于故障维护状态，不可停放')
            if status == 'occupied':
                raise ValueError(f'车位 {space_no} 已被车辆 {row["plate_number"]} 占用')
            if status == 'reserved':
                bound = conn.execute(
                    'SELECT 1 FROM registered_vehicles WHERE fixed_space_no=? AND plate_number=?',
                    (space_no, plate)
                ).fetchone()
                if not bound:
                    raise ValueError(f'车位 {space_no} 是其他车辆的月租固定车位，不可占用')
            return space_no

        fixed_row = conn.execute('SELECT fixed_space_no FROM registered_vehicles WHERE plate_number=?', (plate,)).fetchone()
        if fixed_row and fixed_row[0]:
            fs_no = fixed_row[0]
            fs = conn.execute('SELECT status, plate_number FROM parking_spaces WHERE space_no=?', (fs_no,)).fetchone()
            if fs and (fs['status'] in ('free', 'reserved') or (fs['status'] == 'occupied' and fs['plate_number'] == plate)):
                return fs_no

        row = conn.execute('''
            SELECT s.space_no FROM parking_spaces s
            JOIN parking_zones z ON z.id = s.zone_id
            WHERE s.status='free'
            ORDER BY z.sort_order ASC, s.space_no ASC
            LIMIT 1
        ''').fetchone()
        return row['space_no'] if row else ''

    def create_entry(self, plate_number, plate_color='未知', entry_time=None, vehicle_type='外来车辆',
                     space_no=None, allocate_space=True):
        plate = _clean_text(plate_number).upper()
        entry_text = normalize_datetime_text(entry_time) if entry_time else _now_str()
        with closing(self._connect()) as conn:
            with conn:
                dup_open = conn.execute(
                    "SELECT 1 FROM parking_records WHERE plate_number=? "
                    "AND (exit_time IS NULL OR exit_time='') LIMIT 1",
                    (plate,)
                ).fetchone()
                if dup_open:
                    raise ValueError(f'车辆 {plate} 当前已有未出场记录（仍在场内），请勿重复入场')
                chosen_space = ''
                if space_no or allocate_space:
                    chosen_space = self._pick_space_no_in_conn(conn, plate, space_no)
                cur = conn.execute('''
                    INSERT INTO parking_records
                    (plate_number, plate_color, entry_time, exit_time, vehicle_type, space_no, duration_minutes, fee)
                    VALUES (?, ?, ?, NULL, ?, ?, NULL, 0)
                ''', (plate, _clean_text(plate_color) or '未知', entry_text, _clean_text(vehicle_type), chosen_space))
                record_id = cur.lastrowid
                if chosen_space:
                    conn.execute('''
                        UPDATE parking_spaces
                        SET status='occupied', plate_number=?, record_id=?, updated_at=?
                        WHERE space_no=?
                    ''', (plate, record_id, _now_str(), chosen_space))
                return record_id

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
                if cur.rowcount > 0:
                    conn.execute('''
                        UPDATE parking_spaces
                        SET status='free', plate_number='', record_id=NULL, updated_at=?
                        WHERE record_id=? AND status='occupied'
                    ''', (_now_str(), int(record_id)))
                    _sync_reserved_spaces(conn)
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
                    SELECT * FROM parking_records WHERE plate_number LIKE ? OR space_no LIKE ?
                    ORDER BY id DESC
                ''', (like, like)).fetchall()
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
                # 同步释放这些记录绑定的占用中车位，避免残留僵尸占用
                conn.execute(f'''
                    UPDATE parking_spaces
                    SET status='free', plate_number='', record_id=NULL, updated_at=?
                    WHERE record_id IN ({placeholders}) AND status='occupied'
                ''', [_now_str()] + ids)
                _sync_reserved_spaces(conn)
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
                # 同步维护车位占用状态：补填外出时间->释放车位；清空外出时间->重新绑定原车位
                row_after = conn.execute('SELECT space_no FROM parking_records WHERE id=?', (int(record_id),)).fetchone()
                sp_no = (row_after['space_no'] or '') if row_after else ''
                if exit_text is not None:
                    conn.execute('''
                        UPDATE parking_spaces
                        SET status='free', plate_number='', record_id=NULL, updated_at=?
                        WHERE record_id=? AND status='occupied'
                    ''', (_now_str(), int(record_id)))
                    _sync_reserved_spaces(conn)
                elif entry_text is not None and sp_no:
                    plate_now = rec.get('plate_number')
                    sp = conn.execute('SELECT status, plate_number FROM parking_spaces WHERE space_no=?', (sp_no,)).fetchone()
                    if sp:
                        if sp['status'] == 'fault':
                            raise ValueError(f'无法恢复为在场：原车位 {sp_no} 当前处于故障维护状态')
                        if sp['status'] == 'occupied' and (sp['plate_number'] or '') != plate_now:
                            raise ValueError(f'无法恢复为在场：原车位 {sp_no} 当前已被其他车辆 {sp["plate_number"]} 占用')
                        if sp['status'] == 'reserved':
                            bound = conn.execute(
                                'SELECT 1 FROM registered_vehicles WHERE fixed_space_no=? AND plate_number=?',
                                (sp_no, plate_now)
                            ).fetchone()
                            if not bound:
                                raise ValueError(f'无法恢复为在场：车位 {sp_no} 是其他车辆的月租固定车位')
                    conn.execute('''
                        UPDATE parking_spaces
                        SET status='occupied', plate_number=?, record_id=?, updated_at=?
                        WHERE space_no=?
                    ''', (plate_now, int(record_id), _now_str(), sp_no))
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
        archived_ids = []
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
                    if cur.rowcount:
                        count += cur.rowcount
                        archived_ids.append(int(r['id']))
                if archived_ids:
                    ph = ','.join('?' for _ in archived_ids)
                    conn.execute(f'''
                        UPDATE parking_spaces
                        SET status='free', plate_number='', record_id=NULL, updated_at=?
                        WHERE record_id IN ({ph}) AND status='occupied'
                    ''', [_now_str()] + archived_ids)
                    _sync_reserved_spaces(conn)
        return count

    # ---------------- 车位与区域管理（P1） ----------------

    @staticmethod
    def _space_row_dict(row):
        d = dict(row)
        d['status_label'] = SPACE_STATUS_LABELS.get(d.get('status'), d.get('status') or '')
        return d

    def get_record_by_id(self, record_id):
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT * FROM parking_records WHERE id=?', (int(record_id),)).fetchone()
            return dict(row) if row else None

    def get_open_record_map(self):
        """返回 {record_id: 未闭合记录dict}，供车位可视化一次性批量关联入场时间，避免逐车位查询"""
        with closing(self._connect()) as conn:
            rows = conn.execute('''
                SELECT * FROM parking_records
                WHERE entry_time IS NOT NULL AND entry_time != ''
                      AND (exit_time IS NULL OR exit_time='')
            ''').fetchall()
            return {int(r['id']): dict(r) for r in rows}

    def list_zones(self):
        with closing(self._connect()) as conn:
            rows = conn.execute('SELECT * FROM parking_zones ORDER BY sort_order ASC').fetchall()
            return [dict(r) for r in rows]

    def get_zone_summary(self):
        """各区域车位统计与状态判定（空闲=可直接分配给普通临停；紧张阈值：空闲率<20%；已满：空闲=0）"""
        with closing(self._connect()) as conn:
            rows = conn.execute('''
                SELECT z.id, z.code, z.floor, z.zone_name, z.capacity, z.sort_order,
                       COUNT(s.id) AS actual_count,
                       SUM(CASE WHEN s.status='free' THEN 1 ELSE 0 END) AS free_count,
                       SUM(CASE WHEN s.status='occupied' THEN 1 ELSE 0 END) AS occupied_count,
                       SUM(CASE WHEN s.status='reserved' THEN 1 ELSE 0 END) AS reserved_count,
                       SUM(CASE WHEN s.status='fault' THEN 1 ELSE 0 END) AS fault_count
                FROM parking_zones z
                LEFT JOIN parking_spaces s ON s.zone_id = z.id
                GROUP BY z.id
                ORDER BY z.sort_order ASC, z.code ASC
            ''').fetchall()
        result = []
        for r in rows:
            d = dict(r)
            cap = max(0, int(d['capacity'] or 0))
            free_cnt = int(d['free_count'] or 0)
            occ_cnt = int(d['occupied_count'] or 0)
            d['capacity'] = cap
            d['free_count'] = free_cnt
            d['occupied_count'] = occ_cnt
            d['reserved_count'] = int(d['reserved_count'] or 0)
            d['fault_count'] = int(d['fault_count'] or 0)
            d['available_count'] = free_cnt
            d['usage_rate'] = round(occ_cnt / cap * 100, 1) if cap > 0 else 0.0
            if free_cnt == 0:
                d['level'] = '已满'
            elif cap > 0 and free_cnt / cap < 0.2:
                d['level'] = '紧张'
            else:
                d['level'] = '充足'
            result.append(d)
        return result

    def get_overall_space_summary(self):
        zones = self.get_zone_summary()
        total_cap = sum(z['capacity'] for z in zones)
        total_occ = sum(z['occupied_count'] for z in zones)
        total_free = sum(z['free_count'] for z in zones)
        total_res = sum(z['reserved_count'] for z in zones)
        total_fault = sum(z['fault_count'] for z in zones)
        return {
            'total_capacity': total_cap,
            'occupied_count': total_occ,
            'free_count': total_free,
            'reserved_count': total_res,
            'fault_count': total_fault,
            'available_count': total_free,
            'in_park_count': self.count_in_park(),
            'usage_rate': round(total_occ / total_cap * 100, 1) if total_cap > 0 else 0.0,
        }

    def get_total_space_capacity(self):
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT COALESCE(SUM(capacity), 0) FROM parking_zones').fetchone()
            return int(row[0] or 0)

    def count_free_spaces(self):
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) FROM parking_spaces WHERE status='free'").fetchone()
            return int(row[0] or 0)

    def has_usable_fixed_space(self, plate_number):
        plate = _clean_text(plate_number).upper()
        if not plate:
            return False
        with closing(self._connect()) as conn:
            row = conn.execute('''
                SELECT s.status FROM parking_spaces s
                JOIN registered_vehicles r ON r.fixed_space_no = s.space_no
                WHERE r.plate_number=? AND s.status IN ('free', 'reserved')
            ''', (plate,)).fetchone()
            return row is not None

    def get_space(self, space_no):
        space_no = _clean_text(space_no).upper()
        with closing(self._connect()) as conn:
            row = conn.execute('''
                SELECT s.*, z.code AS zone_code, z.floor, z.zone_name
                FROM parking_spaces s JOIN parking_zones z ON z.id = s.zone_id
                WHERE s.space_no=?
            ''', (space_no,)).fetchone()
            return self._space_row_dict(row) if row else None

    def list_spaces(self, zone_code=None, floor=None, status=None):
        clauses, params = [], []
        if _clean_text(zone_code):
            clauses.append('z.code=?')
            params.append(_clean_text(zone_code).upper())
        if _clean_text(floor):
            clauses.append('z.floor=?')
            params.append(_clean_text(floor).upper())
        if _clean_text(status):
            clauses.append('s.status=?')
            params.append(_clean_text(status))
        where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
        with closing(self._connect()) as conn:
            rows = conn.execute(f'''
                SELECT s.*, z.code AS zone_code, z.floor, z.zone_name
                FROM parking_spaces s JOIN parking_zones z ON z.id = s.zone_id
                {where}
                ORDER BY z.sort_order ASC, s.space_no ASC
            ''', params).fetchall()
            return [self._space_row_dict(r) for r in rows]

    def find_space_for_plate(self, plate_number):
        plate = _clean_text(plate_number).upper()
        with closing(self._connect()) as conn:
            row = conn.execute('''
                SELECT s.*, z.code AS zone_code, z.floor, z.zone_name
                FROM parking_spaces s JOIN parking_zones z ON z.id = s.zone_id
                WHERE s.plate_number=? AND s.status='occupied'
                ORDER BY (CASE WHEN s.record_id IS NOT NULL AND s.record_id > 0 THEN 0 ELSE 1 END), s.updated_at DESC
                LIMIT 1
            ''', (plate,)).fetchone()
            return self._space_row_dict(row) if row else None

    def occupy_space_manually(self, space_no, plate_number='模拟车辆'):
        """手动模拟某车位被占用（record_id=-1 标记为模拟占用，不产生计费出入记录）"""
        space_no = _clean_text(space_no).upper()
        plate = _clean_text(plate_number) or '模拟车辆'
        with closing(self._connect()) as conn:
            with conn:
                row = conn.execute('SELECT * FROM parking_spaces WHERE space_no=?', (space_no,)).fetchone()
                if not row:
                    raise ValueError(f'车位 {space_no} 不存在')
                if row['status'] == 'fault':
                    raise ValueError(f'车位 {space_no} 处于故障维护状态，不可占用')
                if row['status'] == 'reserved':
                    raise ValueError(f'车位 {space_no} 为月租预留固定车位，不可被普通临停占用')
                if row['status'] == 'occupied' and (row['plate_number'] or '') != plate:
                    raise ValueError(f'车位 {space_no} 已被车辆 {row["plate_number"]} 占用')
                conn.execute('''
                    UPDATE parking_spaces
                    SET status='occupied', plate_number=?, record_id=-1, updated_at=?
                    WHERE space_no=?
                ''', (plate, _now_str(), space_no))
                return True

    def release_space_manually(self, space_no):
        space_no = _clean_text(space_no).upper()
        with closing(self._connect()) as conn:
            with conn:
                cur = conn.execute('''
                    UPDATE parking_spaces
                    SET status='free', plate_number='', record_id=NULL, updated_at=?
                    WHERE space_no=?
                ''', (_now_str(), space_no))
                if cur.rowcount == 0:
                    raise ValueError(f'车位 {space_no} 不存在')
                _sync_reserved_spaces(conn)
                return True

    def set_space_fault(self, space_no, fault=True):
        space_no = _clean_text(space_no).upper()
        with closing(self._connect()) as conn:
            with conn:
                row = conn.execute('SELECT status, plate_number FROM parking_spaces WHERE space_no=?', (space_no,)).fetchone()
                if not row:
                    raise ValueError(f'车位 {space_no} 不存在')
                if fault and row['status'] == 'occupied':
                    raise ValueError(f'车位 {space_no} 当前有车辆占用，不能设为故障')
                target_status = 'fault' if fault else 'free'
                conn.execute('''
                    UPDATE parking_spaces
                    SET status=?, plate_number='', record_id=NULL, updated_at=?
                    WHERE space_no=?
                ''', (target_status, _now_str(), space_no))
                _sync_reserved_spaces(conn)
                return True

    def set_zone_capacity(self, zone_code, new_capacity):
        zone_code = _clean_text(zone_code).upper()
        new_capacity = int(new_capacity)
        if new_capacity < 1:
            raise ValueError('区域容量必须大于等于 1')
        with closing(self._connect()) as conn:
            with conn:
                z = conn.execute('SELECT id, capacity FROM parking_zones WHERE code=?', (zone_code,)).fetchone()
                if not z:
                    raise ValueError(f'区域 {zone_code} 不存在')
                spaces = conn.execute(
                    'SELECT space_no, status FROM parking_spaces WHERE zone_id=? ORDER BY space_no ASC',
                    (z['id'],)
                ).fetchall()
                if len(spaces) > new_capacity:
                    to_remove = spaces[new_capacity:]
                    bad = [s['space_no'] for s in to_remove if s['status'] != 'free']
                    if bad:
                        raise ValueError(f'缩减范围内存在非空闲车位（如 {bad[0]}），无法缩减容量')
                    ph = ','.join('?' for _ in to_remove)
                    conn.execute(
                        f"DELETE FROM parking_spaces WHERE space_no IN ({ph})",
                        [s['space_no'] for s in to_remove]
                    )
                elif len(spaces) < new_capacity:
                    for i in range(len(spaces) + 1, new_capacity + 1):
                        space_no = f'{zone_code}-{i:03d}'
                        conn.execute('''
                            INSERT OR IGNORE INTO parking_spaces
                            (space_no, zone_id, status, plate_number, record_id, updated_at)
                            VALUES (?, ?, 'free', '', NULL, ?)
                        ''', (space_no, z['id'], _now_str()))
                conn.execute('UPDATE parking_zones SET capacity=? WHERE id=?', (new_capacity, z['id']))
                _sync_reserved_spaces(conn)
                return True

    def add_parking_zone(self, code, floor, zone_name='', capacity=50):
        """新增停车区域（可属于新楼层），自动生成 code-001..N 车位并同步预留状态，返回区域 id"""
        import re
        code = _clean_text(code).upper()
        floor = _clean_text(floor).upper()
        zone_name = _clean_text(zone_name)
        capacity = int(capacity)
        if not code or not re.match(r'^[A-Z0-9][A-Z0-9\-]*$', code):
            raise ValueError('区域编码只能包含字母、数字和短横线（如 B1-A、F1-B）')
        if not floor or len(floor) > 20:
            raise ValueError('楼层不能为空且长度不超过 20 个字符')
        if capacity < 1 or capacity > 2000:
            raise ValueError('区域车位容量须在 1~2000 之间')
        if not zone_name:
            zone_name = f'{floor}层 {code.split("-")[-1]} 区'
        now_text = _now_str()
        with closing(self._connect()) as conn:
            with conn:
                exists = conn.execute('SELECT 1 FROM parking_zones WHERE code=?', (code,)).fetchone()
                if exists:
                    raise ValueError(f'区域编码 {code} 已存在')
                max_order = conn.execute('SELECT COALESCE(MAX(sort_order), -1) FROM parking_zones').fetchone()[0]
                cur = conn.execute(
                    'INSERT INTO parking_zones (code, floor, zone_name, capacity, sort_order) VALUES (?, ?, ?, ?, ?)',
                    (code, floor, zone_name, capacity, int(max_order) + 1)
                )
                zone_id = cur.lastrowid
                conn.executemany('''
                    INSERT OR IGNORE INTO parking_spaces
                    (space_no, zone_id, status, plate_number, record_id, updated_at)
                    VALUES (?, ?, 'free', '', NULL, ?)
                ''', [(f'{code}-{i:03d}', zone_id, now_text) for i in range(1, capacity + 1)])
                _sync_reserved_spaces(conn)
                return zone_id

    def delete_parking_zone(self, code):
        """删除区域：仅当区内所有车位空闲且无人绑定固定车位时允许删除"""
        code = _clean_text(code).upper()
        with closing(self._connect()) as conn:
            with conn:
                z = conn.execute('SELECT id FROM parking_zones WHERE code=?', (code,)).fetchone()
                if not z:
                    raise ValueError(f'区域 {code} 不存在')
                non_free = conn.execute(
                    "SELECT COUNT(*) FROM parking_spaces WHERE zone_id=? AND status != 'free'", (z['id'],)
                ).fetchone()[0]
                if non_free:
                    raise ValueError('该区域还有占用、月租预留或故障车位，请先释放并恢复空闲后再删除')
                bound = conn.execute(
                    'SELECT COUNT(*) FROM registered_vehicles WHERE substr(fixed_space_no, 1, ?) = ?',
                    (len(code) + 1, code + '-')
                ).fetchone()[0]
                if bound:
                    raise ValueError('该区域存在绑定固定车位的登记车辆，请先解绑固定车位后再删除')
                conn.execute('DELETE FROM parking_spaces WHERE zone_id=?', (z['id'],))
                conn.execute('DELETE FROM parking_zones WHERE id=?', (z['id'],))
                return True

    def reconcile_spaces(self):
        """将车位表与未闭合出入记录对齐（清理孤儿占用、补绑记录车位），返回统计 dict"""
        with closing(self._connect()) as conn:
            with conn:
                open_rows = [dict(r) for r in conn.execute('''
                    SELECT id, plate_number, space_no FROM parking_records
                    WHERE entry_time IS NOT NULL AND entry_time != ''
                          AND (exit_time IS NULL OR exit_time='')
                    ORDER BY id ASC
                ''').fetchall()]
                open_ids = {r['id'] for r in open_rows}
                expected = {}
                for r in open_rows:
                    sp_no = _clean_text(r['space_no']).upper()
                    if sp_no and sp_no not in expected:
                        sp = conn.execute('SELECT space_no FROM parking_spaces WHERE space_no=?', (sp_no,)).fetchone()
                        if sp:
                            expected[sp_no] = r

                released = 0
                now_t = _now_str()
                occupied_rows = conn.execute(
                    "SELECT space_no, record_id FROM parking_spaces WHERE status='occupied' AND record_id IS NOT NULL AND record_id != -1"
                ).fetchall()
                for row in occupied_rows:
                    exp = expected.get(row['space_no'])
                    if exp is None or exp['id'] != row['record_id']:
                        conn.execute('''
                            UPDATE parking_spaces
                            SET status='free', plate_number='', record_id=NULL, updated_at=?
                            WHERE space_no=?
                        ''', (now_t, row['space_no']))
                        released += 1

                bound = 0
                for sp_no, rec in expected.items():
                    cur = conn.execute('''
                        UPDATE parking_spaces
                        SET status='occupied', plate_number=?, record_id=?, updated_at=?
                        WHERE space_no=? AND (status != 'occupied' OR record_id IS NULL OR record_id != ?)
                    ''', (rec['plate_number'], rec['id'], now_t, sp_no, rec['id']))
                    if cur.rowcount:
                        bound += cur.rowcount
                _sync_reserved_spaces(conn)
                return {'released': released, 'bound': bound, 'open_records': len(open_ids)}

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
                    '固定车位': r.get('fixed_space_no') or '',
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
                '车位号': r.get('space_no') or '',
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
                    rec_id = self.create_entry(plate, color, entry_raw, vtype, allocate_space=False)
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
