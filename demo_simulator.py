# -*- coding: utf-8 -*-
"""P4 演示场景模拟器（纯数据逻辑层，不依赖 Qt，可独立单测）

设计原则：
- 所有模拟进出场均写入 parking_records 并打上 vehicle_type='演示模拟' 专属标记，车位表记录真实流水 ID。
- 计费完全调用 settings.calculate_parking_fee，出入场时同步占用/释放 parking_spaces，业务结果与真实车辆一致。
- 「清除模拟恢复真实」只删除带 '演示模拟' 标记的记录（含已出场的模拟流水，使今日营收/车次完全还原）
  及对应占用的模拟车位，绝不动真实登记车与真实出入记录。
"""
import datetime
import random
import sqlite3
from contextlib import closing

from settings import calculate_parking_fee

SIM_VEHICLE_TYPE = '演示模拟'
SIM_PLATE_PREFIX = '沪D9'   # 演示专用号段：沪D90000 ~ 沪D99999（普通蓝牌合法格式）


class DemoSimulator:
    def __init__(self, db, settings_mgr=None):
        self.db = db
        self.settings_mgr = settings_mgr

    def _connect(self):
        conn = sqlite3.connect(self.db.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _now_str(self, dt=None):
        return (dt or datetime.datetime.now()).strftime('%Y-%m-%d %H:%M:%S')

    def _settings_dict(self):
        if self.settings_mgr is not None and hasattr(self.settings_mgr, 'settings'):
            return dict(self.settings_mgr.settings)
        return {}

    # ---------------- 查询辅助 ----------------

    def has_simulated_data(self):
        with closing(self._connect()) as conn:
            row = conn.execute(
                'SELECT COUNT(*) AS c FROM parking_records WHERE vehicle_type=?', (SIM_VEHICLE_TYPE,)
            ).fetchone()
            return int(row['c'] or 0) > 0

    def list_sim_open_plates(self):
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, plate_number, entry_time, space_no FROM parking_records "
                "WHERE vehicle_type=? AND (exit_time IS NULL OR exit_time='') ORDER BY id ASC",
                (SIM_VEHICLE_TYPE,),
            ).fetchall()
            return [dict(r) for r in rows]

    def _plate_in_use(self, conn, plate):
        r = conn.execute(
            "SELECT 1 FROM parking_records WHERE plate_number=? AND (exit_time IS NULL OR exit_time='') LIMIT 1",
            (plate,),
        ).fetchone()
        return r is not None

    def _next_sim_plate(self, conn):
        """优先在 沪D90000~沪D99999 演示号段中挑选未在场且未占车位的合法车牌"""
        for lo, hi in ((90000, 99999), (10000, 89999)):
            for n in range(lo, hi + 1):
                cand = f'沪D{n:05d}'
                if not self._plate_in_use(conn, cand):
                    r2 = conn.execute(
                        "SELECT 1 FROM parking_spaces WHERE plate_number=? AND status='occupied' LIMIT 1", (cand,)
                    ).fetchone()
                    if r2 is None:
                        return cand
        raise RuntimeError('演示车牌号段已用尽')

    def _insert_sim_entry_in_conn(self, conn, plate, space_no, entry_dt):
        entry_str = self._now_str(entry_dt)
        cur = conn.execute('''
            INSERT INTO parking_records
            (plate_number, plate_color, entry_time, exit_time, vehicle_type, space_no, duration_minutes, fee)
            VALUES (?, '蓝色', ?, NULL, ?, ?, NULL, 0)
        ''', (plate, entry_str, SIM_VEHICLE_TYPE, space_no))
        rec_id = cur.lastrowid
        conn.execute('''
            UPDATE parking_spaces SET status='occupied', plate_number=?, record_id=?, updated_at=?
            WHERE space_no=?
        ''', (plate, rec_id, self._now_str(entry_dt), space_no))
        return rec_id

    def _do_sim_exit_in_conn(self, conn, rec_row, exit_dt):
        entry_dt = datetime.datetime.strptime(rec_row['entry_time'], '%Y-%m-%d %H:%M:%S')
        hours, minutes, fee = calculate_parking_fee(entry_dt, exit_dt, self._settings_dict())
        dur = max(0, int((exit_dt - entry_dt).total_seconds() // 60))
        conn.execute('''
            UPDATE parking_records SET exit_time=?, duration_minutes=?, fee=? WHERE id=?
        ''', (self._now_str(exit_dt), dur, float(fee), rec_row['id']))
        sp_no = rec_row['space_no']
        if sp_no:
            conn.execute('''
                UPDATE parking_spaces SET status='free', plate_number='', record_id=NULL, updated_at=?
                WHERE space_no=? AND record_id=?
            ''', (self._now_str(exit_dt), sp_no, rec_row['id']))
        return float(fee), dur

    # ---------------- 场景一：早高峰场景 ----------------

    def generate_peak_scenario(self):
        """让 B1 层 A/B 区占用率达约 95%（紧张）、B2 层 D 区只剩少量车位，全部标记为演示数据"""
        now = datetime.datetime.now()
        added_records = 0
        occupied_zones_detail = {}

        # 先清理上一轮演示数据，保证幂等可重复点击
        self.clear_simulated_data()

        with closing(self._connect()) as conn:
            with conn:
                targets = [
                    ('B1-A', 0.95),  # 目标占用率 95%
                    ('B1-B', 0.95),
                    ('B2-D', 0.90),  # B2-D 只剩约 10% 少量车位
                ]
                rng = random.Random(42)
                for code, target_rate in targets:
                    zrow = conn.execute('SELECT id, capacity FROM parking_zones WHERE code=?', (code,)).fetchone()
                    if not zrow:
                        continue
                    cap = int(zrow['capacity'] or 0)
                    occ_now = conn.execute(
                        "SELECT COUNT(*) AS c FROM parking_spaces WHERE zone_id=? AND status='occupied'", (zrow['id'],)
                    ).fetchone()['c']
                    target_occ = int(round(cap * target_rate))
                    need = max(0, target_occ - int(occ_now or 0))

                    free_rows = conn.execute(
                        "SELECT space_no FROM parking_spaces WHERE zone_id=? AND status='free' ORDER BY space_no ASC",
                        (zrow['id'],),
                    ).fetchall()
                    picked = [r['space_no'] for r in free_rows[:need]]
                    for sp_no in picked:
                        plate = self._next_sim_plate(conn)
                        # 模拟这些车是在 15~210 分钟前进场的，方便演示出场计费非零
                        minutes_ago = rng.randint(40, 210)
                        entry_dt = now - datetime.timedelta(minutes=minutes_ago)
                        self._insert_sim_entry_in_conn(conn, plate, sp_no, entry_dt)
                        added_records += 1
                    occupied_zones_detail[code] = {'added': len(picked), 'target_occ': target_occ}

        summaries = self.db.get_zone_summary()
        tight_names = [f"{z['zone_name']}（剩 {z['free_count']} 个，{z['level']}）"
                       for z in summaries if z['level'] in ('紧张', '已满')]
        return {
            'added_records': added_records,
            'zones': occupied_zones_detail,
            'tight_zones': [z for z in summaries if z['level'] in ('紧张', '已满')],
            'summary_text': '；'.join(tight_names) if tight_names else '各区域占用已提升',
        }

    # ---------------- 场景二：单步随机进出（定时器每 3 秒调用一次） ----------------

    def step_once(self, force_direction=None):
        """模拟一辆车入场或出场一次；返回描述 dict 或 None"""
        now = datetime.datetime.now()
        open_sims = self.list_sim_open_plates()

        # 决定方向：有车在场时 45% 出场，否则入场；全满时强制出场
        overall = self.db.get_overall_space_summary()
        if force_direction:
            direction = force_direction
        elif overall.get('free_count', 0) <= 0 and open_sims:
            direction = 'out'
        elif len(open_sims) >= 2 and random.random() < 0.45:
            direction = 'out'
        else:
            direction = 'in'

        if direction == 'out' and open_sims:
            chosen = random.choice(open_sims)
            with closing(self._connect()) as conn:
                with conn:
                    row = conn.execute(
                        'SELECT id, plate_number, entry_time, space_no FROM parking_records WHERE id=?',
                        (chosen['id'],),
                    ).fetchone()
                    if row:
                        fee, dur = self._do_sim_exit_in_conn(conn, row, now)
                        return {
                            'direction': 'out', 'plate': row['plate_number'],
                            'space_no': row['space_no'] or '', 'fee': fee, 'duration_min': dur,
                        }
            return None

        # 入场分支：找空闲车位（避开故障/预留，优先剩余空位多的区域）
        with closing(self._connect()) as conn:
            with conn:
                row = conn.execute('''
                    SELECT s.space_no FROM parking_spaces s
                    WHERE s.status='free'
                    ORDER BY RANDOM() LIMIT 1
                ''').fetchone()
                if not row:
                    return None
                sp_no = row['space_no']
                plate = self._next_sim_plate(conn)
                self._insert_sim_entry_in_conn(conn, plate, sp_no, now)
                return {
                    'direction': 'in', 'plate': plate,
                    'space_no': sp_no, 'fee': 0.0, 'duration_min': 0,
                }

    # ---------------- 一键还原真实状态 ----------------

    def clear_simulated_data(self, make_backup=True):
        """删除全部 '演示模拟' 流水并释放对应车位，返回清理统计"""
        if make_backup:
            try:
                self.db.backup_database(keep=5)
            except Exception:
                pass
        with closing(self._connect()) as conn:
            cur_ids = [r[0] for r in conn.execute(
                'SELECT id FROM parking_records WHERE vehicle_type=?', (SIM_VEHICLE_TYPE,)
            ).fetchall()]
            with conn:
                if cur_ids:
                    qmarks = ','.join('?' for _ in cur_ids)
                    freed = conn.execute(
                        f"UPDATE parking_spaces SET status='free', plate_number='', record_id=NULL, updated_at=? "
                        f"WHERE record_id IN ({qmarks}) AND status='occupied'",
                        [self._now_str()] + cur_ids,
                    ).rowcount
                    deleted = conn.execute(
                        'DELETE FROM parking_records WHERE vehicle_type=?', (SIM_VEHICLE_TYPE,)
                    ).rowcount
                else:
                    freed, deleted = 0, 0
                # 兜底释放任何遗留的演示号段无记录占用（record_id=-1 且车牌为演示号段）
                freed2 = conn.execute(
                    "UPDATE parking_spaces SET status='free', plate_number='', record_id=NULL, updated_at=? "
                    "WHERE status='occupied' AND record_id=-1 AND plate_number LIKE '沪D9%'",
                    (self._now_str(),),
                ).rowcount

        # 对齐真实未闭合记录与车位状态
        try:
            self.db.reconcile_spaces()
        except Exception:
            pass

        return {
            'deleted_records': int(deleted or 0),
            'freed_spaces': int(freed or 0) + int(freed2 or 0),
        }
