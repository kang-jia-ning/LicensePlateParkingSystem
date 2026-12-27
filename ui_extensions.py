# -*- coding: utf-8 -*-
"""纯 Python 构建的运营统计页、系统设置页与白名单批量导入导出辅助（不修改 .ui 文件）"""
import datetime

import pandas as pd
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QSpinBox, QDoubleSpinBox, QCheckBox, QPushButton, QGroupBox, QComboBox,
    QFileDialog, QMessageBox, QGridLayout
)

import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei']
matplotlib.rcParams['axes.unicode_minus'] = False
from matplotlib.figure import Figure
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas


NAV_BTN_STYLE = """
    QPushButton {
        background-color: #3498db;
        color: white;
        border: none;
        border-radius: 8px;
        padding: 10px 20px;
        text-align: left;
        font-weight: bold;
    }
    QPushButton:hover {
        background-color: #2980b9;
    }
    QPushButton:pressed {
        background-color: #21618c;
    }
"""

ACTION_BTN_STYLE = """
    QPushButton {
        background-color: #3498db;
        color: white;
        border: none;
        border-radius: 6px;
        padding: 6px 14px;
        font-weight: bold;
    }
    QPushButton:hover { background-color: #2980b9; }
"""


def _create_card(title):
    box = QGroupBox(title)
    box.setStyleSheet('QGroupBox { font-weight: bold; font-size: 13px; border: 1px solid #d0d7de; border-radius: 8px; margin-top: 10px; padding-top: 12px; }')
    layout = QVBoxLayout(box)
    value_label = QLabel('0')
    value_label.setAlignment(Qt.AlignCenter)
    value_label.setStyleSheet('font-size: 28px; font-weight: bold; color: #2c3e50;')
    layout.addWidget(value_label)
    return box, value_label


class StatsPage(QWidget):
    def __init__(self, db, settings_mgr, parent=None):
        super().__init__(parent)
        self.db = db
        self.settings_mgr = settings_mgr

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        header = QLabel('停车场运营概览')
        header.setStyleSheet('font-size: 18px; font-weight: bold; color: #2c3e50;')
        root.addWidget(header)

        cards_layout = QHBoxLayout()
        self.card_boxes = {}
        self.card_labels = {}
        for key, title in [
            ('in_park', '当前在场车辆'),
            ('remaining_spaces', '剩余车位'),
            ('today_entry', '今日进场车次'),
            ('today_exit', '今日出场车次'),
            ('today_income', '今日实收(元)'),
        ]:
            box, val_lbl = _create_card(title)
            self.card_boxes[key] = box
            self.card_labels[key] = val_lbl
            cards_layout.addWidget(box)
        root.addLayout(cards_layout)

        self.card_boxes['remaining_spaces'].setToolTip('剩余车位 = 总车位数 - 当前在场数（在场数按未闭合进场记录的去重车牌统计）')

        self.figure = Figure(figsize=(6, 3.2), dpi=100)
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setMinimumHeight(300)
        root.addWidget(self.canvas, stretch=1)

        bottom_bar = QHBoxLayout()
        self.btn_refresh = QPushButton('刷新数据')
        self.btn_refresh.setStyleSheet(ACTION_BTN_STYLE)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_export = QPushButton('导出近30日记录 CSV')
        self.btn_export.setStyleSheet(ACTION_BTN_STYLE)
        self.btn_export.clicked.connect(self.export_recent_records)
        bottom_bar.addWidget(self.btn_refresh)
        bottom_bar.addWidget(self.btn_export)
        bottom_bar.addStretch(1)
        root.addLayout(bottom_bar)

        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self._auto_refresh)
        self._timer.start()
        self.refresh()

    def _auto_refresh(self):
        if self.isVisible():
            self.refresh()

    def refresh(self):
        settings = self.settings_mgr.settings
        total_spaces = int(settings.get('total_spaces', 1000))
        in_park = self.db.count_in_park()
        zone_total = self.db.get_total_space_capacity()
        if zone_total > 0:
            total_spaces = min(total_spaces, zone_total) if total_spaces > 0 else zone_total
            remaining = self.db.count_free_spaces()
            self.card_labels['remaining_spaces'].setToolTip(
                f'物理可分配空闲车位：{remaining} / {zone_total}\n（月租预留车位及故障车位不计入临停空闲车位）'
            )
        else:
            remaining = max(0, total_spaces - in_park)
        summary = self.db.today_summary()

        self.card_labels['in_park'].setText(str(in_park))
        self.card_labels['remaining_spaces'].setText(str(remaining))
        self.card_labels['today_entry'].setText(str(summary['entry_count']))
        self.card_labels['today_exit'].setText(str(summary['exit_count']))
        self.card_labels['today_income'].setText(f"{summary['income']:.0f}")

        daily = self.db.daily_stats(7)
        labels = [d['date'][5:] for d in daily]
        entries = [d['entry_count'] for d in daily]
        exits = [d['exit_count'] for d in daily]
        incomes = [d['income'] for d in daily]

        self.figure.clear()
        ax = self.figure.add_subplot(111)
        x = list(range(len(labels)))
        width = 0.35
        ax.bar([i - width / 2 for i in x], entries, width, label='进场车次', color='#3498db')
        ax.bar([i + width / 2 for i in x], exits, width, label='出场车次', color='#2ecc71')
        ax.set_xticks(x)
        ax.set_xticklabels(labels)
        ax.set_ylabel('车次')
        ax.set_title('近 7 日进出车次与费用趋势（虚线为每日收入）')
        ax.legend(loc='upper left', fontsize=8)
        ax.grid(axis='y', linestyle='--', alpha=0.3)

        ax2 = ax.twinx()
        ax2.plot(x, incomes, color='#e67e22', linestyle='--', marker='o', label='收入(元)')
        ax2.set_ylabel('收入(元)')
        self.figure.tight_layout()
        self.canvas.draw()

    def export_recent_records(self):
        cutoff = (datetime.datetime.now() - datetime.timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')
        df = self.db.to_legacy_dataframe(self.db.list_records(), 'records')
        if not df.empty:
            mask = (df['进入时间'] >= cutoff) | (df['外出时间'] >= cutoff)
            df = df[mask]
        path, _ = QFileDialog.getSaveFileName(self, '导出近30日出入记录', 'parking_records_recent30.csv', 'CSV (*.csv)')
        if not path:
            return
        try:
            df.to_csv(path, index=False, encoding='utf-8-sig')
            QMessageBox.information(self, '导出成功', f'已导出 {len(df)} 条记录到：\n{path}')
        except Exception as e:
            QMessageBox.critical(self, '导出失败', str(e))


class SettingsPage(QWidget):
    def __init__(self, settings_mgr, on_saved=None, parent=None):
        super().__init__(parent)
        self.settings_mgr = settings_mgr
        self.on_saved = on_saved

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(10)

        title = QLabel('系统参数设置')
        title.setStyleSheet('font-size: 18px; font-weight: bold; color: #2c3e50;')
        root.addWidget(title)

        fee_box = QGroupBox('停车收费规则')
        fee_form = QFormLayout(fee_box)
        self.spin_free_minutes = QSpinBox()
        self.spin_free_minutes.setRange(0, 1440)
        self.spin_hourly_rate = QDoubleSpinBox()
        self.spin_hourly_rate.setRange(0, 1000)
        self.spin_hourly_rate.setDecimals(2)
        self.spin_daily_cap = QDoubleSpinBox()
        self.spin_daily_cap.setRange(1, 100000)
        self.spin_daily_cap.setDecimals(2)
        fee_form.addRow('免费停车时长（分钟）', self.spin_free_minutes)
        fee_form.addRow('每小时收费（元，不足1小时按1小时）', self.spin_hourly_rate)
        fee_form.addRow('单日封顶金额（元/24小时）', self.spin_daily_cap)
        self.fee_hint_label = QLabel()
        self.fee_hint_label.setStyleSheet('color: #555; font-size: 12px;')
        fee_form.addRow(self.fee_hint_label)
        root.addWidget(fee_box)

        park_box = QGroupBox('车位与通行策略')
        park_form = QFormLayout(park_box)
        self.spin_total_spaces = QSpinBox()
        self.spin_total_spaces.setRange(1, 100000)
        self.chk_access_control = QCheckBox('启用登记车辆权限与有效期控制（默认开启）')
        self.chk_allow_unregistered = QCheckBox('允许未登记（外来）车辆自动识别通行')
        self.spin_cooldown = QSpinBox()
        self.spin_cooldown.setRange(0, 600)
        park_form.addRow('停车场总车位数', self.spin_total_spaces)
        park_form.addRow('同车识别冷却时间（秒）', self.spin_cooldown)
        park_form.addRow(self.chk_access_control)
        park_form.addRow(self.chk_allow_unregistered)
        root.addWidget(park_box)

        net_box = QGroupBox('道闸硬件通信（UDP）')
        net_form = QFormLayout(net_box)
        self.edit_server_ip = QLineEdit()
        self.spin_server_port = QSpinBox()
        self.spin_server_port.setRange(1, 65535)
        self.edit_client_ip = QLineEdit()
        self.spin_client_port = QSpinBox()
        self.spin_client_port.setRange(1, 65535)
        net_form.addRow('本机监听 IP', self.edit_server_ip)
        net_form.addRow('本机监听端口', self.spin_server_port)
        net_form.addRow('舵机控制器 IP', self.edit_client_ip)
        net_form.addRow('舵机控制器端口', self.spin_client_port)
        net_tip = QLabel('提示：修改 UDP 网络参数保存后需重启软件生效。')
        net_tip.setStyleSheet('color: #c0392b; font-size: 12px;')
        net_form.addRow(net_tip)
        root.addWidget(net_box)

        alg_box = QGroupBox('识别偏好')
        alg_form = QFormLayout(alg_box)
        self.combo_default_alg = QComboBox()
        self.combo_default_alg.addItem('YOLO+LPRNet')
        self.combo_default_alg.addItem('HyperLPR（轻量基础版）')
        self.combo_default_alg.addItem('Chinese LPR Transformer')
        self.combo_default_alg.addItem('YOLO-OBB 旋转框 + LPRNet（推荐）')
        alg_form.addRow('默认识别算法', self.combo_default_alg)
        root.addWidget(alg_box)

        btn_bar = QHBoxLayout()
        self.btn_save = QPushButton('保存设置')
        self.btn_save.setStyleSheet(ACTION_BTN_STYLE)
        self.btn_save.clicked.connect(self.save_settings)
        self.btn_reset = QPushButton('恢复默认设置')
        self.btn_reset.clicked.connect(self.reset_defaults)
        btn_bar.addWidget(self.btn_save)
        btn_bar.addWidget(self.btn_reset)
        btn_bar.addStretch(1)
        root.addLayout(btn_bar)
        root.addStretch(1)

        self.spin_free_minutes.valueChanged.connect(self._update_fee_hint)
        self.spin_hourly_rate.valueChanged.connect(self._update_fee_hint)
        self.spin_daily_cap.valueChanged.connect(self._update_fee_hint)
        self.load_from_settings()

    def _update_fee_hint(self):
        self.fee_hint_label.setText(
            f'当前规则：停车不超过 {self.spin_free_minutes.value()} 分钟免费；'
            f'超出后每小时 {self.spin_hourly_rate.value():g} 元（不足 1 小时按 1 小时计），'
            f'每满 24 小时最高 {self.spin_daily_cap.value():g} 元。'
        )

    def load_from_settings(self):
        s = self.settings_mgr.settings
        self.spin_free_minutes.setValue(int(s['free_minutes']))
        self.spin_hourly_rate.setValue(float(s['hourly_rate']))
        self.spin_daily_cap.setValue(float(s['daily_cap']))
        self.spin_total_spaces.setValue(int(s['total_spaces']))
        self.chk_access_control.setChecked(bool(s['access_control_enabled']))
        self.chk_allow_unregistered.setChecked(bool(s['allow_unregistered_entry']))
        self.spin_cooldown.setValue(int(s['recognition_cooldown_seconds']))
        self.edit_server_ip.setText(str(s['udp_server_ip']))
        self.spin_server_port.setValue(int(s['udp_server_port']))
        self.edit_client_ip.setText(str(s['udp_client_ip']))
        self.spin_client_port.setValue(int(s['udp_client_port']))
        self.combo_default_alg.setCurrentIndex(int(s.get('default_algorithm_index', 3)))
        self._update_fee_hint()

    def save_settings(self):
        old = dict(self.settings_mgr.settings)
        new_values = {
            'free_minutes': self.spin_free_minutes.value(),
            'hourly_rate': self.spin_hourly_rate.value(),
            'daily_cap': self.spin_daily_cap.value(),
            'total_spaces': self.spin_total_spaces.value(),
            'access_control_enabled': self.chk_access_control.isChecked(),
            'allow_unregistered_entry': self.chk_allow_unregistered.isChecked(),
            'recognition_cooldown_seconds': self.spin_cooldown.value(),
            'udp_server_ip': self.edit_server_ip.text().strip(),
            'udp_server_port': self.spin_server_port.value(),
            'udp_client_ip': self.edit_client_ip.text().strip(),
            'udp_client_port': self.spin_client_port.value(),
            'default_algorithm_index': self.combo_default_alg.currentIndex(),
        }
        saved = self.settings_mgr.save(new_values)
        if self.on_saved is not None:
            self.on_saved(old, saved)
        self._update_fee_hint()
        QMessageBox.information(self, '设置已保存', '参数已保存并立即生效。\n（若修改了 UDP 网络参数，请重启软件使通信端口生效）')

    def reset_defaults(self):
        self.settings_mgr.reset_defaults()
        self.load_from_settings()
        saved = self.settings_mgr.settings
        if self.on_saved is not None:
            self.on_saved({}, saved)
        QMessageBox.information(self, '已恢复默认', '已恢复默认参数。若需修改 UDP 端口，重启后恢复默认网络设置。')


def import_whitelist_dialog(parent, db):
    path, _ = QFileDialog.getOpenFileName(
        parent, '选择白名单文件', './', '数据文件 (*.csv *.xlsx);;CSV (*.csv);;Excel (*.xlsx)'
    )
    if not path:
        return False

    try:
        if path.lower().endswith('.xlsx'):
            df = pd.read_excel(path, keep_default_na=False)
        else:
            df = None
            for enc in ('utf-8-sig', 'utf-8', 'gbk', 'gb18030'):
                try:
                    df = pd.read_csv(path, encoding=enc, keep_default_na=False)
                    break
                except Exception:
                    continue
            if df is None:
                raise ValueError('CSV 编码无法识别，请使用 UTF-8 或 GBK 编码')

        if '车辆牌照' not in df.columns:
            raise ValueError("文件缺少必需列 '车辆牌照'。模板列：车辆牌照,车牌颜色,登记日期,截止日期")

        rows = df.to_dict(orient='records')
        result = db.upsert_registered_batch(rows)
        inserted, updated, errors = result['inserted'], result['updated'], result['errors']
        msg = f'导入完成：\n新增 {inserted} 条，更新 {updated} 条，跳过/失败 {len(errors)} 条。'
        if errors:
            preview = '\n'.join(errors[:5])
            msg += f'\n\n部分错误明细：\n{preview}'
        QMessageBox.information(parent, '白名单导入结果', msg)
        return True
    except Exception as e:
        QMessageBox.critical(parent, '导入失败', f'导入白名单时发生错误：\n{e}')
        return False


def export_whitelist_dialog(parent, db):
    path, _ = QFileDialog.getSaveFileName(
        parent, '导出白名单', 'whitelist_export.xlsx', 'Excel (*.xlsx);;CSV (*.csv)'
    )
    if not path:
        return False

    rows = db.list_registered()
    records = []
    for r in rows:
        records.append({
            '车辆牌照': r.get('plate_number') or '',
            '车牌颜色': r.get('plate_color') or '',
            '登记日期': r.get('register_date') or '',
            '截止日期': r.get('expire_date') or '',
            '业主姓名': r.get('owner_name') or '',
            '业主电话': r.get('owner_phone') or '',
            '业主地址': r.get('owner_address') or '',
        })
    df = pd.DataFrame(records, columns=['车辆牌照', '车牌颜色', '登记日期', '截止日期', '业主姓名', '业主电话', '业主地址'])
    try:
        if path.lower().endswith('.xlsx'):
            df.to_excel(path, index=False)
        else:
            df.to_csv(path, index=False, encoding='utf-8-sig')
        QMessageBox.information(parent, '导出成功', f'已导出 {len(df)} 条白名单到：\n{path}')
        return True
    except Exception as e:
        QMessageBox.critical(parent, '导出失败', f'导出白名单失败：\n{e}')
        return False


def attach_whitelist_buttons(db, data_manage_page, on_changed=None):
    """在车辆信息管理页底部按钮栏追加“导入白名单”和“导出白名单”按钮"""
    layout = getattr(data_manage_page, 'horizontalLayout_2', None)
    if layout is None:
        return

    btn_import = QPushButton('导入白名单')
    btn_import.setStyleSheet(ACTION_BTN_STYLE)
    btn_export = QPushButton('导出白名单')
    btn_export.setStyleSheet(ACTION_BTN_STYLE)
    btn_template = QPushButton('下载导入模板')
    btn_template.clicked.connect(lambda: _download_template(data_manage_page))
    btn_template.setStyleSheet(ACTION_BTN_STYLE)

    def do_import():
        if import_whitelist_dialog(data_manage_page, db) and on_changed:
            on_changed()

    def do_export():
        export_whitelist_dialog(data_manage_page, db)

    btn_import.clicked.connect(do_import)
    btn_export.clicked.connect(do_export)
    layout.addWidget(btn_import)
    layout.addWidget(btn_export)
    layout.addWidget(btn_template)


def _download_template(parent):
    path, _ = QFileDialog.getSaveFileName(parent, '保存导入模板', 'whitelist_template.xlsx', 'Excel (*.xlsx);;CSV (*.csv)')
    if not path:
        return
    df = pd.DataFrame([
        {'车辆牌照': '京A12345', '车牌颜色': '蓝色', '登记日期': '2026-01-01', '截止日期': '2027-01-01'},
        {'车辆牌照': '沪AD12345', '车牌颜色': '绿色', '登记日期': '2026-01-01', '截止日期': '2027-01-01'},
    ])
    try:
        if path.lower().endswith('.xlsx'):
            df.to_excel(path, index=False)
        else:
            df.to_csv(path, index=False, encoding='utf-8-sig')
        QMessageBox.information(parent, '模板已生成', f'模板已保存到：\n{path}')
    except Exception as e:
        QMessageBox.critical(parent, '模板保存失败', str(e))
