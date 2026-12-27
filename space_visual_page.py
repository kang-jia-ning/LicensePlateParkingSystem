# -*- coding: utf-8 -*-
"""车位可视化与车位管理闭环页面：楼层切换、分区余位引导屏、车位格状态矩阵、反向寻车与车位操作"""
import csv
import datetime
import random
import re

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QCursor
from ui_modern import show_toast, animate_label_value, HoverInfoCard
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QGroupBox, QComboBox, QLineEdit, QSpinBox, QScrollArea, QFrame,
    QMessageBox, QFileDialog, QDialog, QDialogButtonBox, QFormLayout
)

STATUS_STYLE = {
    'free':     {'bg': '#27ae60', 'fg': '#ffffff', 'label': '空闲',   'short': '空闲'},
    'occupied': {'bg': '#e74c3c', 'fg': '#ffffff', 'label': '已占用', 'short': ''},
    'reserved': {'bg': '#8e44ad', 'fg': '#ffffff', 'label': '月租预留', 'short': '预留'},
    'fault':    {'bg': '#7f8c8d', 'fg': '#ffffff', 'label': '故障维护', 'short': '故障'},
}

LEVEL_STYLE = {
    '充足': ('#e8f8f0', '#1e8449', '#27ae60'),
    '紧张': ('#fef5e7', '#b9770e', '#e67e22'),
    '已满': ('#fdedec', '#c0392b', '#e74c3c'),
}

BTN_SMALL = (
    'QPushButton { background-color: #3498db; color: white; border: none; '
    'border-radius: 5px; padding: 5px 10px; font-weight: bold; }'
    'QPushButton:hover { background-color: #2980b9; }'
    'QPushButton:disabled { background-color: #bdc3c7; color: #ecf0f1; }'
)

GREEN_BTN = BTN_SMALL.replace('#3498db', '#27ae60').replace('#2980b9', '#219150')
ORANGE_BTN = BTN_SMALL.replace('#3498db', '#e67e22').replace('#2980b9', '#ca6f1e')
RED_BTN = BTN_SMALL.replace('#3498db', '#e74c3c').replace('#2980b9', '#c0392b')
GRAY_BTN = BTN_SMALL.replace('#3498db', '#7f8c8d').replace('#2980b9', '#616a6b')


def _px_font(size=13, bold=False):
    f = QFont('Microsoft YaHei UI')
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def _floor_sort_key(floor):
    text = str(floor or '').upper().strip()
    m = re.match(r'^([BF])(\d+)$', text)
    if m:
        kind, num = m.group(1), int(m.group(2))
        if kind == 'B':
            return (1, num, text)
        return (0, -num, text)
    return (2, 0, text)


def _floor_cn_desc(floor):
    text = str(floor or '').upper().strip()
    m = re.match(r'^B(\d+)$', text)
    cn_nums = {1: '一', 2: '二', 3: '三', 4: '四', 5: '五', 6: '六'}
    if m:
        n = int(m.group(1))
        cn = cn_nums.get(n, str(n))
        return f'地下{cn}层', n
    m = re.match(r'^(?:F|)(\d+)$', text)
    if m:
        n = int(m.group(1))
        cn = cn_nums.get(n, str(n))
        return ('地面一层' if n == 1 else f'{cn}层'), -max(1, n)
    return f'{text} 层', 0


class ZoneCreateDialog(QDialog):
    def __init__(self, existing_floors, parent=None):
        super().__init__(parent)
        self.setWindowTitle('新增楼层 / 停车区域')
        self.setMinimumWidth(380)
        layout = QFormLayout(self)
        self.floor_combo = QComboBox()
        self.floor_combo.setEditable(True)
        self.floor_combo.addItems(existing_floors)
        self.floor_combo.addItems([x for x in ['B3', 'F1', 'F2'] if x not in existing_floors])
        self.floor_edit = self.floor_combo.lineEdit()
        self.floor_edit.setPlaceholderText('如 B3、F1')
        layout.addRow('所属楼层：', self.floor_combo)

        self.zone_code_edit = QLineEdit()
        self.zone_code_edit.setPlaceholderText('如 B3-A（或填 A 自动拼为 楼层-A）')
        layout.addRow('区域编码：', self.zone_code_edit)

        self.zone_name_edit = QLineEdit()
        self.zone_name_edit.setPlaceholderText('选填，如 地下三层A区（留空自动生成）')
        layout.addRow('区域名称：', self.zone_name_edit)

        self.capacity_spin = QSpinBox()
        self.capacity_spin.setRange(1, 2000)
        self.capacity_spin.setValue(50)
        layout.addRow('车位数量：', self.capacity_spin)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('创建')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        self.setStyleSheet('QLabel { font-size: 13px; } QLineEdit, QComboBox, QSpinBox { padding: 4px; }')

    def values(self):
        floor = self.floor_combo.currentText().strip().upper()
        raw_code = self.zone_code_edit.text().strip().upper()
        if raw_code and '-' not in raw_code:
            code = f'{floor}-{raw_code}'
        else:
            code = raw_code
        name = self.zone_name_edit.text().strip()
        if not name and floor and code:
            desc, _ = _floor_cn_desc(floor)
            suffix = code.split('-')[-1]
            name = f'{desc}{suffix}区' if not desc.endswith('层') else f'{desc}{suffix}区'
        return code, floor, name, self.capacity_spin.value()


def floor_num_from_text(floor):
    m = re.search(r'(\d+)', str(floor or ''))
    return int(m.group(1)) if m else 1


class SpaceVisualPage(QWidget):
    COLS_PER_ROW = 10

    def __init__(self, db, settings_mgr, service=None, on_data_changed=None, parent=None):
        super().__init__(parent)
        self.db = db
        self.settings_mgr = settings_mgr
        self.service = service
        self.on_data_changed = on_data_changed
        self.current_floor = None
        self.selected_space_no = None
        self.highlight_space_no = None
        self.zone_cards = {}
        self.floor_header_labels = {}
        self.space_buttons = {}
        self.floor_buttons = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        title_row = QHBoxLayout()
        title = QLabel('车位可视化与楼层分区管理')
        title.setFont(_px_font(18, True))
        title.setStyleSheet('color: #2c3e50;')
        title_row.addWidget(title)
        title_row.addStretch(1)
        self.btn_refresh = QPushButton('刷新车位图')
        self.btn_refresh.setStyleSheet(BTN_SMALL)
        self.btn_refresh.setFont(_px_font(13))
        self.btn_refresh.clicked.connect(self.refresh)
        title_row.addWidget(self.btn_refresh)
        self.btn_export = QPushButton('导出车位状态 CSV')
        self.btn_export.setStyleSheet(GRAY_BTN)
        self.btn_export.setFont(_px_font(13))
        self.btn_export.clicked.connect(self.export_spaces_csv)
        title_row.addWidget(self.btn_export)
        root.addLayout(title_row)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(8)
        self.card_labels = {}
        for key, text, color in [
            ('total', '车位总数', '#2c3e50'),
            ('free', '空闲可分配', '#27ae60'),
            ('occupied', '已占用(在场)', '#e74c3c'),
            ('reserved', '月租预留', '#8e44ad'),
            ('fault', '故障维护', '#7f8c8d'),
        ]:
            box = QGroupBox(text)
            box.setFont(_px_font(12, True))
            box.setStyleSheet(
                'QGroupBox { border: 1px solid #d5dbdb; border-radius: 6px; margin-top: 10px; '
                'padding-top: 12px; font-weight: bold; background: #fbfcfc; }'
                'QGroupBox::title { left: 8px; top: -2px; }'
            )
            lay = QVBoxLayout(box)
            lay.setContentsMargins(4, 2, 4, 4)
            lbl = QLabel('0')
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFont(_px_font(22, True))
            lbl.setStyleSheet(f'color: {color}; border: none;')
            lay.addWidget(lbl)
            self.card_labels[key] = lbl
            try:
                from ui_animations import attach_hover_lift
                attach_hover_lift(box, hover_blur=22, hover_dy=5)
            except Exception:
                pass
            cards_row.addWidget(box)
        root.addLayout(cards_row)

        self.floor_bar_widget = QWidget()
        self.floor_bar_layout = QHBoxLayout(self.floor_bar_widget)
        self.floor_bar_layout.setContentsMargins(0, 2, 0, 2)
        self.floor_bar_layout.setSpacing(8)
        root.addWidget(self.floor_bar_widget)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        flbl = QLabel('状态筛选:')
        flbl.setFont(_px_font(13))
        filter_row.addWidget(flbl)
        self.status_filter_combo = QComboBox()
        self.status_filter_combo.setFont(_px_font(13))
        for label, val in [('全部状态', 'all'), ('只看空闲', 'free'), ('只看已占用', 'occupied'),
                           ('只看月租预留', 'reserved'), ('只看故障维护', 'fault')]:
            self.status_filter_combo.addItem(label, val)
        self.status_filter_combo.setMinimumHeight(32)
        self.status_filter_combo.currentIndexChanged.connect(self._apply_status_filter)
        filter_row.addWidget(self.status_filter_combo)

        self.search_plate_edit = QLineEdit()
        self.search_plate_edit.setPlaceholderText('输入车牌反向寻车')
        self.search_plate_edit.setFont(_px_font(13))
        self.search_plate_edit.setMinimumHeight(32)
        self.search_plate_edit.setMaximumWidth(160)
        self.search_plate_edit.returnPressed.connect(self._on_search_button)
        filter_row.addWidget(self.search_plate_edit)
        self.btn_find_car = QPushButton('查找车位')
        self.btn_find_car.setStyleSheet(BTN_SMALL)
        self.btn_find_car.setFont(_px_font(13))
        self.btn_find_car.clicked.connect(self._on_search_button)
        filter_row.addWidget(self.btn_find_car)

        self.btn_find_free = QPushButton('找就近空闲位')
        self.btn_find_free.setStyleSheet(GREEN_BTN)
        self.btn_find_free.setFont(_px_font(13))
        self.btn_find_free.clicked.connect(self.recommend_free_space)
        filter_row.addWidget(self.btn_find_free)

        self.btn_add_zone = QPushButton('新增楼层/区域')
        self.btn_add_zone.setStyleSheet(BTN_SMALL)
        self.btn_add_zone.setFont(_px_font(13))
        self.btn_add_zone.clicked.connect(self.open_create_zone_dialog)
        filter_row.addWidget(self.btn_add_zone)

        self.btn_sim_in = QPushButton('模拟5车入场')
        self.btn_sim_in.setStyleSheet(ORANGE_BTN)
        self.btn_sim_in.setFont(_px_font(13))
        self.btn_sim_in.clicked.connect(lambda: self.simulate_batch_entry(5))
        filter_row.addWidget(self.btn_sim_in)

        self.btn_sim_out = QPushButton('模拟5车出场')
        self.btn_sim_out.setStyleSheet(RED_BTN)
        self.btn_sim_out.setFont(_px_font(13))
        self.btn_sim_out.clicked.connect(lambda: self.simulate_batch_exit(5))
        filter_row.addWidget(self.btn_sim_out)
        filter_row.addStretch(1)
        root.addLayout(filter_row)

        self.guide_label = QLabel('图例：绿=空闲可停　红=已占用(显示车牌)　紫=月租预留　灰=故障维护。点击任意车位格，可在下方查看详情并进行停入、驶离或故障维护操作。')
        self.guide_label.setWordWrap(True)
        self.guide_label.setFont(_px_font(13))
        self.guide_label.setStyleSheet(
            'background: #ebf5fb; color: #21618c; border: 1px solid #aed6f1; '
            'border-radius: 6px; padding: 6px 10px;'
        )
        root.addWidget(self.guide_label)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setStyleSheet('QScrollArea { background: #f7f9f9; border: 1px solid #e5e8e8; }')
        self.zones_container = QWidget()
        self.zones_container.setStyleSheet('background: #f7f9f9;')
        self.zones_layout = QVBoxLayout(self.zones_container)
        self.zones_layout.setContentsMargins(4, 4, 4, 4)
        self.zones_layout.setSpacing(10)
        self.zones_layout.addStretch(1)
        self.scroll_area.setWidget(self.zones_container)
        root.addWidget(self.scroll_area, 1)

        self.action_box = self._build_action_box()
        root.addWidget(self.action_box)

        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self._auto_refresh)
        self._timer.start()

        self._hover_card = None
        self._hover_target_no = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(180)
        self._hover_timer.timeout.connect(self._show_hover_card_now)

        self.refresh()

    def _build_action_box(self):
        box = QGroupBox('选中车位详情与闭环操作')
        box.setFont(_px_font(13, True))
        box.setStyleSheet(
            'QGroupBox { border: 1px solid #d5dbdb; border-radius: 6px; margin-top: 8px; '
            'padding-top: 12px; font-weight: bold; background: #ffffff; }'
            'QGroupBox::title { left: 10px; top: 0px; }'
        )
        lay = QHBoxLayout(box)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)

        self.detail_label = QLabel('请点击上方车位格查看车位详情（当前未选中车位）')
        self.detail_label.setWordWrap(True)
        self.detail_label.setFont(_px_font(13))
        self.detail_label.setMinimumWidth(300)
        self.detail_label.setStyleSheet('color: #2c3e50;')
        lay.addWidget(self.detail_label, 5)

        right_col = QVBoxLayout()
        right_col.setSpacing(6)
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        plbl = QLabel('停入车牌:')
        plbl.setFont(_px_font(13))
        row1.addWidget(plbl)
        self.plate_input = QLineEdit()
        self.plate_input.setFont(_px_font(13))
        self.plate_input.setPlaceholderText('留空自动生成模拟车牌')
        self.plate_input.setMaximumWidth(160)
        self.plate_input.returnPressed.connect(self.park_selected_space)
        row1.addWidget(self.plate_input)
        self.btn_park = QPushButton('模拟停入此车位')
        self.btn_park.setStyleSheet(GREEN_BTN)
        self.btn_park.setFont(_px_font(13))
        self.btn_park.clicked.connect(self.park_selected_space)
        row1.addWidget(self.btn_park)

        self.btn_leave = QPushButton('驶离结算 / 释放')
        self.btn_leave.setStyleSheet(BTN_SMALL)
        self.btn_leave.setFont(_px_font(13))
        self.btn_leave.clicked.connect(self.leave_selected_space)
        row1.addWidget(self.btn_leave)
        right_col.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.btn_fault = QPushButton('设为故障维护')
        self.btn_fault.setStyleSheet(ORANGE_BTN)
        self.btn_fault.setFont(_px_font(13))
        self.btn_fault.clicked.connect(self.toggle_fault_selected_space)
        row2.addWidget(self.btn_fault)

        hint = QLabel('提示：有未出场记录的车驶离会自动计费结算。')
        hint.setWordWrap(False)
        hint.setFont(_px_font(12))
        hint.setStyleSheet('color: #7f8c8d;')
        row2.addWidget(hint, 1)
        right_col.addLayout(row2)

        lay.addLayout(right_col, 6)
        return box

    def _auto_refresh(self):
        if self.isVisible():
            self.refresh(preserve=True)

    def _sync_total_spaces_setting(self):
        total_cap = self.db.get_total_space_capacity()
        if hasattr(self.settings_mgr, 'save') and total_cap > 0:
            cur = int(getattr(self.settings_mgr, 'settings', {}).get('total_spaces', 0) or 0)
            if cur != total_cap:
                self.settings_mgr.save({'total_spaces': total_cap})

    def _notify_data_changed(self):
        self._sync_total_spaces_setting()
        if callable(self.on_data_changed):
            try:
                self.on_data_changed()
            except Exception:
                pass

    def _rebuild_floor_buttons_if_needed(self, zones):
        floors = sorted({z['floor'] for z in zones}, key=_floor_sort_key)
        summary = self.db.get_overall_space_summary()
        wanted_keys = [''] + floors
        if set(self.floor_buttons.keys()) != set(wanted_keys):
            for btn in list(self.floor_buttons.values()):
                self.floor_bar_layout.removeWidget(btn)
                btn.deleteLater()
            self.floor_buttons.clear()
            for key in wanted_keys:
                btn = QPushButton()
                btn.setCheckable(False)
                btn.setFont(_px_font(13, True))
                btn.setMinimumHeight(46)
                btn.setMinimumWidth(86)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                if key == '':
                    btn.clicked.connect(lambda _=False, k='': self.select_floor(k))
                else:
                    btn.clicked.connect(lambda _=False, k=key: self.select_floor(k))
                self.floor_bar_layout.addWidget(btn)
                self.floor_buttons[key] = btn
            self.floor_bar_layout.addStretch(1)

        zone_summaries = self.db.get_zone_summary()
        floor_free = {}
        floor_cap = {}
        for z in zone_summaries:
            floor_free[z['floor']] = floor_free.get(z['floor'], 0) + z['free_count']
            floor_cap[z['floor']] = floor_cap.get(z['floor'], 0) + z['capacity']

        for key, btn in self.floor_buttons.items():
            if key == '':
                btn.setText(f'全部楼层\n余 {summary["free_count"]}/{summary["total_capacity"]}')
                sub_free, sub_cap = summary['free_count'], summary['total_capacity']
            else:
                f_free, f_cap = floor_free.get(key, 0), floor_cap.get(key, 0)
                desc, _ = _floor_cn_desc(key)
                btn.setText(f'{key} 层\n余 {f_free}/{f_cap}')
                btn.setToolTip(f'{desc}（{key}）剩余 {f_free} 个车位，共 {f_cap} 个')
                sub_free, sub_cap = f_free, f_cap
            active = (key == self.current_floor)
            if sub_cap > 0 and sub_free == 0:
                bg, fg, border = '#e74c3c', '#ffffff', '#c0392b'
            elif sub_cap > 0 and sub_free / sub_cap < 0.2 and not active:
                bg, fg, border = '#f39c12', '#ffffff', '#d68910'
            elif active:
                bg, fg, border = '#2980b9', '#ffffff', '#1a5276'
            else:
                bg, fg, border = '#ffffff', '#2c3e50', '#d5dbdb'
            if active and sub_cap > 0 and sub_free < sub_cap * 0.2:
                bg, fg, border = '#e67e22', '#ffffff', '#ca6f1e'
            btn.setStyleSheet(
                f'QPushButton {{ background: {bg}; color: {fg}; border: 2px solid {border}; '
                f'border-radius: 6px; padding: 3px 10px; text-align: center; }}'
            )

    def select_floor(self, floor_key):
        self.current_floor = str(floor_key or '')
        self.refresh(preserve=True)

    def _ensure_zone_card(self, z):
        code = z['code']
        if code in self.zone_cards:
            return self.zone_cards[code]

        card = QGroupBox()
        card.setStyleSheet(
            'QGroupBox { background: #ffffff; border: 1px solid #d5dbdb; border-radius: 8px; '
            'margin-top: 4px; padding: 6px; }'
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        title_lbl = QLabel()
        title_lbl.setFont(_px_font(14, True))
        title_lbl.setStyleSheet('color: #2c3e50; border: none;')
        head.addWidget(title_lbl)

        badge_lbl = QLabel()
        badge_lbl.setFont(_px_font(12, True))
        badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_lbl.setMinimumWidth(56)
        badge_lbl.setFixedHeight(26)
        head.addWidget(badge_lbl)

        free_big_lbl = QLabel()
        free_big_lbl.setFont(_px_font(15, True))
        free_big_lbl.setStyleSheet('border: none;')
        head.addWidget(free_big_lbl)
        head.addStretch(1)

        cap_lbl = QLabel('车位容量:')
        cap_lbl.setFont(_px_font(12))
        cap_lbl.setStyleSheet('border: none;')
        head.addWidget(cap_lbl)
        cap_spin = QSpinBox()
        cap_spin.setRange(1, 2000)
        cap_spin.setFont(_px_font(12))
        cap_spin.setFixedWidth(72)
        head.addWidget(cap_spin)
        btn_cap = QPushButton('应用容量')
        btn_cap.setStyleSheet(BTN_SMALL)
        btn_cap.setFont(_px_font(12))
        btn_cap.clicked.connect(lambda _=False, c=code: self.apply_zone_capacity(c))
        head.addWidget(btn_cap)

        btn_del = QPushButton('删除区域')
        btn_del.setStyleSheet(RED_BTN)
        btn_del.setFont(_px_font(12))
        btn_del.clicked.connect(lambda _=False, c=code: self.delete_zone(c))
        head.addWidget(btn_del)
        lay.addLayout(head)

        detail_lbl = QLabel()
        detail_lbl.setFont(_px_font(12))
        detail_lbl.setStyleSheet('color: #5d6d7e; border: none;')
        lay.addWidget(detail_lbl)

        grid_host = QWidget()
        grid_host.setStyleSheet('background: transparent;')
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setSpacing(5)
        lay.addWidget(grid_host)

        self.zones_layout.insertWidget(self.zones_layout.count() - 1, card)
        info = {
            'card': card, 'title_lbl': title_lbl, 'badge_lbl': badge_lbl,
            'free_big_lbl': free_big_lbl, 'detail_lbl': detail_lbl,
            'cap_spin': cap_spin, 'grid': grid, 'grid_host': grid_host,
            'space_nos': [],
        }
        self.zone_cards[code] = info
        return info

    def _ensure_space_buttons(self, card_info, space_rows):
        new_nos = [r['space_no'] for r in space_rows]
        if card_info['space_nos'] == new_nos:
            return
        grid = card_info['grid']
        wanted = set(new_nos)
        for sp_no in list(card_info['space_nos']):
            if sp_no not in wanted:
                btn = self.space_buttons.pop(sp_no, None)
                if btn is not None:
                    grid.removeWidget(btn)
                    btn.deleteLater()
        for idx, sp_no in enumerate(new_nos):
            btn = self.space_buttons.get(sp_no)
            if btn is None:
                btn = QPushButton()
                btn.setProperty('space_no', sp_no)
                btn.setFixedSize(88, 52)
                btn.setFont(_px_font(11))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(self._on_space_button_clicked)
                btn.setToolTip('')
                btn.installEventFilter(self)
                self.space_buttons[sp_no] = btn
            grid.addWidget(btn, idx // self.COLS_PER_ROW, idx % self.COLS_PER_ROW)
        card_info['space_nos'] = new_nos

    def _on_space_button_clicked(self):
        btn = self.sender()
        if btn is None:
            return
        sp_no = btn.property('space_no')
        if sp_no:
            self.select_space(sp_no)

    def select_space(self, space_no):
        self.selected_space_no = space_no
        self.highlight_space_no = None
        self._update_space_button_styles()
        self._update_detail_panel()

    def _update_space_button_styles(self):
        for sp_no, btn in self.space_buttons.items():
            st = btn.property('status') or 'free'
            style = STATUS_STYLE.get(st, STATUS_STYLE['free'])
            border = '2px solid rgba(0,0,0,0.15)'
            if sp_no == self.highlight_space_no:
                border = '3px solid #f1c40f'
            elif sp_no == self.selected_space_no:
                border = '3px solid #1b4f72'
            btn.setStyleSheet(
                f'QPushButton {{ background-color: {style["bg"]}; color: {style["fg"]}; '
                f'border: {border}; border-radius: 5px; font-weight: bold; font-size: 11px; padding: 1px 0px; }}'
            )

    def refresh(self, preserve=True):
        zones = self.db.list_zones()
        zone_summaries = {z['code']: z for z in self.db.get_zone_summary()}
        all_spaces = self.db.list_spaces()
        open_rec_map = self.db.get_open_record_map()

        valid_floors = {z['floor'] for z in zones}
        if self.current_floor is None or (self.current_floor != '' and self.current_floor not in valid_floors):
            self.current_floor = zones[0]['floor'] if zones else ''

        overall = self.db.get_overall_space_summary()
        from ui_animations import animate_number
        animate_number(self.card_labels['total'], overall['total_capacity'], duration_ms=520)
        animate_number(self.card_labels['free'], overall['free_count'], duration_ms=520)
        animate_number(self.card_labels['occupied'], overall['occupied_count'], duration_ms=520)
        animate_number(self.card_labels['reserved'], overall['reserved_count'], duration_ms=520)
        animate_number(self.card_labels['fault'], overall['fault_count'], duration_ms=520)

        self._rebuild_floor_buttons_if_needed(zones)

        active_zone_codes = set()
        spaces_by_zone = {}
        for r in all_spaces:
            spaces_by_zone.setdefault(r['zone_code'], []).append(r)

        for z in zones:
            code = z['code']
            active_zone_codes.add(code)
            zs = zone_summaries.get(code, z)
            card_info = self._ensure_zone_card(z)
            card_info['title_lbl'].setText(f'{zs["zone_name"]}（{code}）')
            level = zs.get('level', '充足')
            bg, fg, border = LEVEL_STYLE.get(level, LEVEL_STYLE['充足'])
            card_info['badge_lbl'].setText(level)
            card_info['badge_lbl'].setStyleSheet(
                f'background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 4px;'
            )
            card_info['free_big_lbl'].setText(f'剩余车位：{zs["free_count"]} / {zs["capacity"]}')
            card_info['free_big_lbl'].setStyleSheet(f'color: {fg}; border: none;')
            card_info['detail_lbl'].setText(
                f'车位状态明细：空闲可停 {zs["free_count"]}　|　已占用 {zs["occupied_count"]}　|　'
                f'月租预留 {zs["reserved_count"]}　|　故障维护 {zs["fault_count"]}　（利用率 {zs["usage_rate"]}%）'
            )
            if not card_info['cap_spin'].hasFocus():
                card_info['cap_spin'].setValue(int(zs['capacity']))

            card_info['card'].setVisible(self.current_floor in ('', None) or self.current_floor == z['floor'])
            rows = spaces_by_zone.get(code, [])
            self._ensure_space_buttons(card_info, rows)
            for r in rows:
                btn = self.space_buttons.get(r['space_no'])
                if btn is None:
                    continue
                st = r['status']
                btn.setProperty('status', st)
                seq = r['space_no'].split('-')[-1]
                style = STATUS_STYLE.get(st, STATUS_STYLE['free'])
                if st == 'occupied':
                    plate = (r.get('plate_number') or '有车').strip()
                    line2 = plate if len(plate) <= 7 else plate[-6:]
                else:
                    line2 = style['short']
                btn.setText(f'{seq}\n{line2}')
                rec = open_rec_map.get(r.get('record_id') or -999)
                entry_text = rec.get('entry_time', '') if rec else ''
                tip = f'车位编号：{r["space_no"]}\n所在位置：{r["zone_name"]}（{r["floor"]} 层）\n当前状态：{r["status_label"]}'
                if r.get('plate_number'):
                    tip += f'\n车牌号码：{r["plate_number"]}'
                if entry_text:
                    tip += f'\n入场时间：{entry_text}'
                btn.setToolTip('')
                btn.setProperty('hover_tip', tip)

        for code, info in list(self.zone_cards.items()):
            if code not in active_zone_codes:
                for sp_no in info['space_nos']:
                    btn = self.space_buttons.pop(sp_no, None)
                    if btn is not None:
                        btn.deleteLater()
                self.zones_layout.removeWidget(info['card'])
                info['card'].deleteLater()
                del self.zone_cards[code]

        self._apply_status_filter()
        self._update_space_button_styles()
        self._update_detail_panel(open_rec_map=open_rec_map)

    def _apply_status_filter(self):
        flt = self.status_filter_combo.currentData() if hasattr(self, 'status_filter_combo') else 'all'
        for btn in self.space_buttons.values():
            st = btn.property('status') or 'free'
            btn.setVisible(flt in ('all', None) or st == flt)

    def _update_detail_panel(self, open_rec_map=None):
        sp_no = self.selected_space_no
        if not sp_no:
            self.detail_label.setText('请点击上方车位格查看车位详情（当前未选中车位）')
            self.btn_park.setEnabled(False)
            self.btn_leave.setEnabled(False)
            self.btn_fault.setEnabled(False)
            self.btn_fault.setText('设为故障维护')
            return
        sp = self.db.get_space(sp_no)
        if not sp:
            self.selected_space_no = None
            self.detail_label.setText('该车位的记录已不存在（可能已被删除或缩减容量）')
            self.btn_park.setEnabled(False)
            self.btn_leave.setEnabled(False)
            self.btn_fault.setEnabled(False)
            return
        st = sp['status']
        lines = [
            f'车位编号：{sp["space_no"]} | {sp["floor"]}层·{sp["zone_name"]} | 状态：{sp["status_label"]}'
        ]
        rec = None
        rid = sp.get('record_id')
        if rid and int(rid) > 0:
            rec = self.db.get_record_by_id(rid)
        if sp.get('plate_number'):
            extra = ''
            if rec and rec.get('entry_time') and not rec.get('exit_time'):
                lines.append(f'当前车牌：{sp["plate_number"]}　｜　入场时间：{rec["entry_time"]}')
                try:
                    edt = datetime.datetime.strptime(rec['entry_time'], '%Y-%m-%d %H:%M:%S')
                    mins = max(0, int((datetime.datetime.now() - edt).total_seconds() // 60))
                    lines.append(f'已停放时长：约 {mins // 60} 小时 {mins % 60} 分钟　（关联出入记录 #{rec["id"]}）')
                except ValueError:
                    pass
            else:
                lines.append(f'当前车牌/绑定信息：{sp["plate_number"]}　（无未闭合计费记录）')
        elif st == 'reserved':
            owner = ''
            lines.append('该车位已绑定为月租固定车位，优先供绑定车辆使用（可在车辆管理中查看绑定车牌）。')

        self.detail_label.setText('\n'.join(lines))
        self.btn_park.setEnabled(st in ('free',))
        self.btn_leave.setEnabled(st == 'occupied')
        self.btn_fault.setEnabled(st in ('free', 'fault'))
        self.btn_fault.setText('解除故障恢复' if st == 'fault' else '设为故障维护')

    def _next_sim_plate(self):
        while True:
            p = '湘A' + str(random.randint(10000, 99999))
            if self.db.find_open_entry(p) is None:
                return p

    def _on_operation_error(self, title, exc):
        QMessageBox.warning(self, title, str(exc))

    def park_selected_space(self):
        sp_no = self.selected_space_no
        if not sp_no:
            return False
        plate = self.plate_input.text().strip().upper() or self._next_sim_plate()
        try:
            self.db.create_entry(plate, '蓝色', vehicle_type='模拟车辆', space_no=sp_no, allocate_space=True)
        except Exception as e:
            self._on_operation_error('停入失败', e)
            self.refresh(preserve=True)
            return False
        self.plate_input.clear()
        self._notify_data_changed()
        self.refresh(preserve=True)
        self.statusBar_tip(f'车辆 {plate} 已停入车位 {sp_no}（可在“车辆出入记录”中查看该条模拟记录）')
        return True

    def leave_selected_space(self):
        sp_no = self.selected_space_no
        if not sp_no:
            return False
        sp = self.db.get_space(sp_no)
        if not sp or sp['status'] != 'occupied':
            return False
        plate = sp.get('plate_number') or ''
        rid = sp.get('record_id')
        rec = self.db.get_record_by_id(rid) if (rid and int(rid) > 0) else None
        if rec and rec.get('plate_number') and not rec.get('exit_time'):
            target_plate = rec['plate_number']
            color = rec.get('plate_color') or '蓝色'
            try:
                if self.service is not None:
                    self.service.process_plate(target_plate, color, is_entry=False)
                else:
                    import settings as _st
                    edt = datetime.datetime.strptime(rec['entry_time'], '%Y-%m-%d %H:%M:%S')
                    now = datetime.datetime.now()
                    mins = max(0, int((now - edt).total_seconds() // 60))
                    s_obj = getattr(self.settings_mgr, 'settings', self.settings_mgr)
                    _h, _m, fee = _st.calculate_parking_fee(edt, now, s_obj)
                    self.db.close_entry(rec['id'], now, mins, fee)
            except Exception as e:
                self._on_operation_error('驶离结算失败', e)
                return False
            msg = f'车辆 {target_plate} 已办理出场结算，车位 {sp_no} 已释放。'
        else:
            try:
                self.db.release_space_manually(sp_no)
            except Exception as e:
                self._on_operation_error('释放车位失败', e)
                return False
            msg = f'车位 {sp_no} 已手动释放（无未闭合计费记录）。'
        self._notify_data_changed()
        self.refresh(preserve=True)
        self.statusBar_tip(msg)
        return True

    def toggle_fault_selected_space(self):
        sp_no = self.selected_space_no
        if not sp_no:
            return False
        sp = self.db.get_space(sp_no)
        if not sp:
            return False
        make_fault = (sp['status'] != 'fault')
        try:
            self.db.set_space_fault(sp_no, make_fault)
        except Exception as e:
            self._on_operation_error('状态修改失败', e)
            return False
        self._notify_data_changed()
        self.refresh(preserve=True)
        self.statusBar_tip(f'车位 {sp_no} 已{"设为故障维护" if make_fault else "恢复空闲可用"}')
        return True

    def statusBar_tip(self, text):
        self.guide_label.setText(text)
        level = 'warning' if any(k in str(text)[:12] for k in ('请输入', '失败', '无法', '没有空闲')) else 'info'
        show_toast(self, text, level=level, title='车位动态', duration_ms=3000)
        win = self.window()
        if win is not None and hasattr(win, 'statusBar'):
            try:
                win.statusBar().showMessage(text, 8000)
            except Exception:
                pass

    def focus_space(self, space_no):
        """供 Ctrl+K 命令面板定位车位：自动切到所在楼层、清除状态筛选并选中高亮"""
        sp = self.db.get_space(space_no)
        if not sp:
            return False
        self.current_floor = sp.get('floor') or ''
        if hasattr(self, 'status_filter_combo') and self.status_filter_combo.currentData() != 'all':
            idx = self.status_filter_combo.findData('all')
            if idx >= 0:
                self.status_filter_combo.setCurrentIndex(idx)
        self.selected_space_no = space_no
        self.highlight_space_no = space_no
        self.refresh(preserve=True)
        btn = self.space_buttons.get(space_no)
        if btn is not None:
            try:
                self.scroll_area.ensureWidgetVisible(btn, 40, 40)
            except Exception:
                pass
        return True

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        sp_no = obj.property('space_no') if hasattr(obj, 'property') else None
        if sp_no:
            if event.type() == QEvent.Type.Enter:
                self._hover_target_no = sp_no
                self._hover_timer.start()
            elif event.type() in (QEvent.Type.Leave, QEvent.Type.MouseButtonPress):
                self._hover_timer.stop()
                self._hover_target_no = None
                if self._hover_card is not None:
                    self._hover_card.hide_card()
        return super().eventFilter(obj, event)

    def hideEvent(self, event):
        self._hover_timer.stop()
        if self._hover_card is not None:
            self._hover_card.hide_card()
        super().hideEvent(event)

    def _show_hover_card_now(self):
        sp_no = self._hover_target_no
        if not sp_no:
            return
        r = self.db.get_space(sp_no)
        if not r:
            return
        st = r.get('status', 'free')
        st_style = STATUS_STYLE.get(st, STATUS_STYLE['free'])
        entry_text = ''
        if r.get('record_id'):
            recs = self.db.get_records_by_ids([int(r['record_id'])])
            if recs:
                entry_text = str(recs[0].get('entry_time') or '')
        if not entry_text:
            recs = [x for x in self.db.get_open_record_map().values() if x.get('space_no') == sp_no]
            if recs:
                entry_text = str(recs[0].get('entry_time') or '')
        lines = [
            f'位置：{r.get("zone_name")}（{r.get("floor")} 层）',
            f'车牌：{r.get("plate_number") or "—（当前无车辆占用）"}',
        ]
        if entry_text:
            lines.append(f'入场时间：{entry_text}')
        if st == 'free':
            lines.append('提示：点击格子选中后可模拟停入')
        elif st == 'occupied':
            lines.append('提示：点击格子选中后可驶离结算')
        elif st == 'fault':
            lines.append('提示：故障维护中，修复后可恢复空闲')
        if self._hover_card is None:
            self._hover_card = HoverInfoCard()
        self._hover_card.show_card(QCursor.pos(), f'车位  {sp_no}', r.get('status_label') or st_style['label'], st_style['bg'], lines)

    def apply_zone_capacity(self, zone_code):
        info = self.zone_cards.get(zone_code)
        if info is None:
            return False
        new_cap = info['cap_spin'].value()
        try:
            self.db.set_zone_capacity(zone_code, new_cap)
        except Exception as e:
            self._on_operation_error('调整区域容量失败', e)
            zs = {z['code']: z for z in self.db.get_zone_summary()}.get(zone_code)
            if zs:
                info['cap_spin'].setValue(int(zs['capacity']))
            return False
        self._notify_data_changed()
        self.refresh(preserve=True)
        self.statusBar_tip(f'区域 {zone_code} 车位容量已调整为 {new_cap} 个，停车场总车位同步更新为 {self.db.get_total_space_capacity()} 个。')
        return True

    def create_zone(self, code, floor, zone_name='', capacity=50):
        try:
            self.db.add_parking_zone(code, floor, zone_name, capacity)
        except Exception as e:
            self._on_operation_error('新增区域失败', e)
            return False
        self.current_floor = str(floor).strip().upper()
        self._notify_data_changed()
        self.refresh(preserve=False)
        return True

    def delete_zone(self, zone_code, confirm=True):
        info = self.zone_cards.get(zone_code)
        if confirm and info is not None:
            ans = QMessageBox.question(
                self, '确认删除区域',
                f'确定删除区域 {zone_code} 吗？（仅当区内车位全部空闲且无固定车位绑定时才会删除）',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False
        try:
            self.db.delete_parking_zone(zone_code)
        except Exception as e:
            self._on_operation_error('删除区域失败', e)
            return False
        valid_floors = {z['floor'] for z in self.db.list_zones()}
        if self.current_floor not in (None, '') and self.current_floor not in valid_floors:
            self.current_floor = None
        self._notify_data_changed()
        self.refresh(preserve=False)
        self.statusBar_tip(f'区域 {zone_code} 已删除。')
        return True

    def open_create_zone_dialog(self):
        floors = sorted({z['floor'] for z in self.db.list_zones()}, key=_floor_sort_key)
        dlg = ZoneCreateDialog(floors, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            code, floor, name, cap = dlg.values()
            if self.create_zone(code, floor, name, cap):
                self.statusBar_tip(f'已创建区域 {code}（{floor} 层），共 {cap} 个车位。')

    def simulate_batch_entry(self, count=5):
        entered = []
        for _ in range(int(count)):
            p = self._next_sim_plate()
            try:
                self.db.create_entry(p, '蓝色', vehicle_type='模拟车辆', allocate_space=True)
                entered.append(p)
            except ValueError:
                break
        self._notify_data_changed()
        self.refresh(preserve=True)
        self.statusBar_tip(
            f'本次模拟入场 {len(entered)} 辆车，已自动分配车位：' + ('、'.join(entered[:5]) + ('…' if len(entered) > 5 else '') if entered else '（车位已满或未分配）')
        )
        return entered

    def simulate_batch_exit(self, count=5):
        recs = self.db.list_records() if hasattr(self.db, 'list_records') else []
        candidates = []
        for r in recs:
            exit_t = str(r.get('exit_time') or '').strip()
            entry_t = str(r.get('entry_time') or '').strip()
            if entry_t and not exit_t and r.get('vehicle_type') == '模拟车辆':
                candidates.append(r)
        exited = []
        for r in candidates[:int(count)]:
            p = r['plate_number']
            try:
                if self.service is not None:
                    d = self.service.process_plate(p, r.get('plate_color') or '蓝色', is_entry=False)
                    if d.access_granted:
                        exited.append(p)
                else:
                    self.db.release_space_manually(r.get('space_no') or '')
                    exited.append(p)
            except Exception:
                continue
        self._notify_data_changed()
        self.refresh(preserve=True)
        self.statusBar_tip(f'本次模拟出场 {len(exited)} 辆模拟车辆，对应车位已自动释放。')
        return exited

    def _on_search_button(self):
        plate = self.search_plate_edit.text().strip().upper()
        if not plate:
            self.statusBar_tip('请输入要查找的车牌号，或点击“找就近空闲位”推荐空闲车位。')
            return False
        return self.find_car_by_plate(plate)

    def find_car_by_plate(self, plate):
        plate = str(plate or '').strip().upper()
        sp = self.db.find_space_for_plate(plate) if plate else None
        if sp is None and plate:
            open_rec = self.db.find_open_entry(plate)
            if open_rec and open_rec.get('space_no'):
                sp = self.db.get_space(open_rec['space_no'])
        if sp is None:
            self.guide_label.setStyleSheet(
                'background: #fdedec; color: #c0392b; border: 1px solid #f5b7b1; border-radius: 6px; padding: 6px 10px;'
            )
            self.guide_label.setText(f'未找到车辆「{plate}」的停放位置：该车当前不在场内，或未分配车位。')
            self.highlight_space_no = None
            self._update_space_button_styles()
            return False

        self.current_floor = sp['floor']
        self.status_filter_combo.setCurrentIndex(0)
        self.selected_space_no = sp['space_no']
        self.highlight_space_no = sp['space_no']
        self.refresh(preserve=True)

        floor_desc, _ = _floor_cn_desc(sp['floor'])
        is_underground = str(sp['floor']).upper().startswith('B')
        depth = abs(floor_num_from_text(sp['floor']))
        seq = int(sp['space_no'].split('-')[-1]) if sp['space_no'].split('-')[-1].isdigit() else 1
        meters = 15 + seq * 2
        if not is_underground:
            dist = max(1, depth) * 40
            route = f'从停车场入口直行约 {dist} 米至地面通道 → 按楼层指示牌驶入 {floor_desc}（{sp["floor"]}）→ {sp["zone_name"]} → 区内通道前行约 {meters} 米到达车位 {sp["space_no"]}。'
        else:
            route = f'从停车场入口沿坡道下行至 {sp["floor"]} 层（{floor_desc}，坡道及通道约 {max(1, depth) * 90} 米）→ 沿主车道指示牌进入 {sp["zone_name"]} → 区内通道前行约 {meters} 米，留意右侧车位号 {sp["space_no"]} 即可找到爱车。'
        self.guide_label.setStyleSheet(
            'background: #fef9e7; color: #7d6608; border: 2px solid #f39c12; border-radius: 6px; padding: 6px 10px;'
        )
        self.guide_label.setText(
            f'已定位车辆「{plate}」：当前停放在 {sp["floor"]} 层（{floor_desc}）· {sp["zone_name"]} · 车位 {sp["space_no"]}（金色边框已标出）。\n寻车路线参考：{route}'
        )
        btn = self.space_buttons.get(sp['space_no'])
        if btn is not None:
            self.scroll_area.ensureWidgetVisible(btn, 40, 40)
        self._update_detail_panel()
        return True

    def recommend_free_space(self):
        zones = self.db.list_zones()
        zones_sorted = sorted(zones, key=lambda z: (_floor_sort_key(z['floor']), z['sort_order']))
        free_rows = self.db.list_spaces(status='free')
        if self.current_floor:
            in_floor = [r for r in free_rows if r['floor'] == self.current_floor]
            if in_floor:
                free_rows = in_floor
        if not free_rows:
            self.statusBar_tip('当前范围内没有空闲可分配车位（可能已满位），可切换“全部楼层”查看其他楼层。')
            return None
        target = free_rows[0]['space_no']
        self.selected_space_no = target
        self.highlight_space_no = target
        self.refresh(preserve=True)
        sp = self.db.get_space(target)
        self.statusBar_tip(f'为您推荐空闲车位：{sp["floor"]} 层 · {sp["zone_name"]} · 车位 {target}（已在车位图中金色标出）。')
        btn = self.space_buttons.get(target)
        if btn is not None:
            self.scroll_area.ensureWidgetVisible(btn, 40, 40)
        return target

    def export_spaces_csv(self):
        default_name = f'车位状态表_{self.current_floor or "全部"}_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        path, _ = QFileDialog.getSaveFileName(self, '导出车位状态', default_name, 'CSV 文件 (*.csv)')
        if not path:
            return ''
        rows = self.db.list_spaces(floor=self.current_floor or None)
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['车位编号', '楼层', '区域编码', '区域名称', '状态', '当前车牌', '更新时间'])
            for r in rows:
                writer.writerow([r['space_no'], r['floor'], r['zone_code'], r['zone_name'],
                                 r['status_label'], r.get('plate_number') or '', r.get('updated_at') or ''])
        self.statusBar_tip(f'已导出 {len(rows)} 条车位状态记录到：{path}')
        return path
