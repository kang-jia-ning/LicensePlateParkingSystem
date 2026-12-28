# -*- coding: utf-8 -*-
"""纯 Python 构建的运营统计页、系统设置页与白名单批量导入导出辅助（不修改 .ui 文件）"""
import datetime
import random
from ui_modern import OtpInputWidget, animate_label_value, show_toast, px_font

import pandas as pd
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QLineEdit,
    QSpinBox, QDoubleSpinBox, QCheckBox, QPushButton, QGroupBox, QComboBox,
    QFileDialog, QMessageBox, QGridLayout, QFrame, QSizePolicy
)

import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei']
matplotlib.rcParams['axes.unicode_minus'] = False
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as _BaseFigureCanvas
from PyQt6.QtCore import QSize


class _StatsFigureCanvas(_BaseFigureCanvas):
    """修复 matplotlib Qt 后端 sizeHint() 返回当前画布像素尺寸导致的
    「sizeHint → 布局分配更高 → figure 再变大 → sizeHint 更大」正反馈问题，
    固定返回合理逻辑尺寸建议，由外层布局与 QScrollArea 分配实际可视高度。"""

    def sizeHint(self):
        return QSize(900, 300)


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


def _create_modern_kpi_card(title, accent, tint, tag_text, subtitle):
    """现代 SaaS 风 KPI 卡片：白底圆角 + 左上主题色胶囊条 + 胶囊标签 + 大数字 + 底部说明"""
    from PyQt6.QtWidgets import QFrame, QSizePolicy

    card = QFrame()
    card.setObjectName('kpiCard')
    card.setMinimumHeight(106)
    card.setMaximumHeight(118)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    card.setStyleSheet(
        'QFrame#kpiCard { background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; }'
        'QFrame#kpiCard QLabel { border: none; background: transparent; }'
    )
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 11, 14, 10)
    lay.setSpacing(4)

    accent_bar = QFrame(card)
    accent_bar.setFixedSize(30, 4)
    accent_bar.setStyleSheet(f'background-color: {accent}; border: none; border-radius: 2px;')
    lay.addWidget(accent_bar)

    top_row = QHBoxLayout()
    top_row.setSpacing(6)
    title_lbl = QLabel(title)
    title_lbl.setStyleSheet('font-family: "Microsoft YaHei UI"; font-size: 12.5px; font-weight: 600; color: #64748b;')
    tag_lbl = QLabel(tag_text)
    tag_lbl.setStyleSheet(
        f'font-family: "Microsoft YaHei UI"; font-size: 10px; font-weight: 600; color: {accent}; '
        f'background-color: {tint}; border-radius: 8px; padding: 1px 7px;'
    )
    top_row.addWidget(title_lbl)
    top_row.addStretch(1)
    top_row.addWidget(tag_lbl)
    lay.addLayout(top_row)

    val_label = QLabel('0')
    val_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    val_label.setStyleSheet('font-family: "Microsoft YaHei UI"; font-size: 29px; font-weight: bold; color: #0f172a;')
    lay.addWidget(val_label)

    sub_lbl = QLabel(subtitle)
    sub_lbl.setStyleSheet('font-family: "Microsoft YaHei UI"; font-size: 10.5px; color: #94a3b8;')
    lay.addWidget(sub_lbl)
    return card, val_label


class StatsPage(QWidget):
    """停车场运营概览页：KPI 数字滚动增长 + 近 7 日柱状图错峰生长/折线渐显 + 卡片悬停浮起"""

    KPI_SPEC = [
        ('in_park', '当前在场车辆', '#2563eb', '#eff6ff', '实时', '场内未出场车辆（去重）', 0),
        ('remaining_spaces', '剩余车位', '#10b981', '#ecfdf5', '可分配', '物理空闲 · 不含预留故障', 0),
        ('today_entry', '今日进场车次', '#0ea5e9', '#f0f9ff', '累计', '自今日 00:00 累计入场', 0),
        ('today_exit', '今日出场车次', '#22c55e', '#f0fdf4', '累计', '自今日 00:00 累计出场', 0),
        ('today_income', '今日实收(元)', '#f59e0b', '#fffbeb', '金额', '按停车计费规则实时汇总', 2),
    ]

    def __init__(self, db, settings_mgr, parent=None):
        super().__init__(parent)
        from ui_animations import ChartGrowthAnimator, attach_hover_lift, animate_number
        self._animate_number = animate_number
        self.attach_hover_lift = attach_hover_lift

        self.db = db
        self.settings_mgr = settings_mgr
        self._last_sig = None
        self._last_play_mode = None
        self._last_play_ts = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        header_row = QHBoxLayout()
        header = QLabel('停车场运营概览')
        header.setStyleSheet('font-family: "Microsoft YaHei UI"; font-size: 18px; font-weight: bold; color: #0f172a;')
        tip = QLabel('切页进入自动播放增长动画 · 数据每 5 秒静默同步')
        tip.setStyleSheet('font-family: "Microsoft YaHei UI"; font-size: 11px; color: #94a3b8;')
        header_row.addWidget(header)
        header_row.addStretch(1)
        header_row.addWidget(tip)
        root.addLayout(header_row)

        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(12)
        self.card_boxes = {}
        self.card_labels = {}
        for key, title, accent, tint, tag_text, subtitle, _dec in self.KPI_SPEC:
            box, val_lbl = _create_modern_kpi_card(title, accent, tint, tag_text, subtitle)
            self.card_boxes[key] = box
            self.card_labels[key] = val_lbl
            attach_hover_lift(box, hover_blur=26, hover_dy=7)
            cards_layout.addWidget(box)
        root.addLayout(cards_layout)

        self.card_boxes['remaining_spaces'].setToolTip('剩余车位 = 物理可分配空闲车位数（月租预留及故障车位不计入）')

        # 图表放在独立白色圆角卡片中
        chart_card = QFrame(self)
        chart_card.setObjectName('chartCard')
        chart_card.setStyleSheet(
            'QFrame#chartCard { background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; }'
        )
        chart_lay = QVBoxLayout(chart_card)
        chart_lay.setContentsMargins(10, 6, 10, 6)

        self.figure = Figure(figsize=(8, 2.8), dpi=100)
        self.canvas = _StatsFigureCanvas(self.figure)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.canvas.setMinimumHeight(200)
        chart_lay.addWidget(self.canvas, stretch=1)
        root.addWidget(chart_card, stretch=1)
        self.chart_card = chart_card
        self._chart_anim = ChartGrowthAnimator(
            self.figure, self.canvas, title='近 7 日进出车次与费用趋势', parent=self
        )

        bottom_bar = QHBoxLayout()
        self.btn_refresh = QPushButton('刷新数据')
        self.btn_refresh.setToolTip('重新拉取最新统计数据，并播放从 0 开始的数字滚动与柱状图增长动画')
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setStyleSheet(ACTION_BTN_STYLE)
        # lambda 吞掉 clicked(checked) 的 bool 参数，防止被当作 animate_mode
        self.btn_refresh.clicked.connect(lambda: self.refresh(animate_mode='from_zero'))
        self.btn_refresh.setFixedHeight(34)
        self.btn_export = QPushButton('导出近30日记录 CSV')
        self.btn_export.setFixedHeight(34)
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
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
        self.refresh(animate_mode='from_current')

    def showEvent(self, event):
        super().showEvent(event)
        from ui_animations import is_motion_enabled, is_offscreen
        if is_motion_enabled() and not is_offscreen():
            QTimer.singleShot(70, self._replay_entrance)

    def _replay_entrance(self):
        if self.isVisible():
            self.refresh(animate_mode='from_zero')

    def _auto_refresh(self):
        if self.isVisible():
            self.refresh(animate_mode='auto')

    def refresh(self, animate_mode='from_current'):
        """刷新运营统计与图表。

        animate_mode:
          - 'from_zero'：KPI 从 0 滚动增长、柱子从 0 错峰长高（点开页面 / 点刷新按钮）；
          - 'from_current'：从当前显示值平滑过渡到最新值（模拟连续进出 / 实时出入场）；
          - 'auto'：后台静默检查，数据没变完全不重绘，有变化走 from_current。
        """
        import time as _time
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

        daily = self.db.daily_stats(7)
        labels = [d['date'][5:] for d in daily]
        entries = [d['entry_count'] for d in daily]
        exits = [d['exit_count'] for d in daily]
        incomes = [round(float(d['income']), 2) for d in daily]

        vals = {
            'in_park': in_park,
            'remaining_spaces': remaining,
            'today_entry': summary['entry_count'],
            'today_exit': summary['exit_count'],
            'today_income': summary['income'],
        }
        sig = (in_park, remaining, int(summary['entry_count']), int(summary['exit_count']),
               round(float(summary['income']), 2), tuple(entries), tuple(exits), tuple(incomes))

        if animate_mode == 'auto' and sig == self._last_sig:
            self._last_sig = sig
            return  # 数据无变化，绝不重画图表，彻底消除 5 秒一次的画面闪烁

        from ui_animations import is_offscreen, is_motion_enabled
        if is_offscreen() or not is_motion_enabled():
            for key, _t, _a, _ti, _tag, _s, dec in self.KPI_SPEC:
                self._animate_number(self.card_labels[key], vals[key], decimals=dec)
            self._chart_anim.play(labels, entries, exits, incomes, from_zero=False)
            self._last_sig = sig
            return

        if animate_mode == 'auto':
            animate_mode = 'from_current'

        now = _time.monotonic()
        if animate_mode == 'from_zero':
            # 防止 showEvent 与导航按钮槽函数 70ms 内双触发重启动画
            if self._last_play_mode == 'from_zero' and (now - self._last_play_ts) < 0.35:
                return
        self._last_play_mode = animate_mode
        self._last_play_ts = now

        from_zero = (animate_mode == 'from_zero')
        if from_zero and not is_offscreen() and is_motion_enabled():
            try:
                from ui_animations import stagger_fade_cards
                stagger_fade_cards(list(self.card_boxes.values()), step_ms=45, duration_ms=320, start_opacity=0.3)
            except Exception:
                pass
        for key, _t, _a, _ti, _tag, _s, dec in self.KPI_SPEC:
            self._animate_number(
                self.card_labels[key], vals[key],
                duration_ms=920 if from_zero else 480,
                decimals=dec,
                start_value=0.0 if from_zero else None,
            )
        self._chart_anim.play(
            labels, entries, exits, incomes,
            from_zero=from_zero, duration_ms=1150 if from_zero else 720,
        )
        self._last_sig = sig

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


SETTINGS_CARD_QSS = """
QGroupBox {
    font-family: "Microsoft YaHei UI";
    font-size: 14px;
    font-weight: bold;
    color: #0f172a;
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    margin-top: 22px;
    padding: 14px 16px 12px 16px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    top: 0px;
    padding: 0px 6px;
    color: #0f172a;
    background-color: transparent;
}
"""

_SPIN_ASSET_CACHE = None


def _ensure_spin_assets():
    """用 Qt 绘制并缓存设置页 SpinBox 小三角箭头与复选框白勾图标（绝对路径引用，不依赖启动目录）"""
    global _SPIN_ASSET_CACHE
    if _SPIN_ASSET_CACHE is not None:
        return _SPIN_ASSET_CACHE
    import os
    from PyQt6.QtGui import QPixmap, QPainter, QColor, QPen, QPolygonF, QPainterPath
    from PyQt6.QtCore import QPointF

    icon_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'UIProgram', 'icons')
    os.makedirs(icon_dir, exist_ok=True)
    paths = {}
    for name, is_up in (('spin_up.png', True), ('spin_down.png', False)):
        p = os.path.join(icon_dir, name)
        if not os.path.exists(p):
            pm = QPixmap(24, 24)
            pm.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pm)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#64748b'))
            if is_up:
                poly = QPolygonF([QPointF(6, 15.5), QPointF(18, 15.5), QPointF(12, 8.5)])
            else:
                poly = QPolygonF([QPointF(6, 8.5), QPointF(18, 8.5), QPointF(12, 15.5)])
            painter.drawPolygon(poly)
            painter.end()
            pm.save(p)
        paths[name] = p.replace('\\', '/')

    chk = os.path.join(icon_dir, 'check_white.png')
    if not os.path.exists(chk):
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor('#ffffff'))
        pen.setWidthF(2.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        path = QPainterPath(QPointF(5.5, 12.5))
        path.lineTo(10.2, 17.0)
        path.lineTo(18.8, 7.2)
        painter.drawPath(path)
        painter.end()
        pm.save(chk)
    paths['check_white.png'] = chk.replace('\\', '/')
    _SPIN_ASSET_CACHE = paths
    return paths


SPIN_ARROW_QSS = (
    'QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; '
    'width: 22px; height: 15px; border: none; background: transparent; margin-right: 2px; margin-top: 1px; }'
    'QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; '
    'width: 22px; height: 15px; border: none; background: transparent; margin-right: 2px; margin-bottom: 1px; }'
    'QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(__UP__); width: 10px; height: 10px; }'
    'QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(__DOWN__); width: 10px; height: 10px; }'
)


class SettingsPage(QWidget):
    def __init__(self, settings_mgr, on_saved=None, parent=None, db=None):
        super().__init__(parent)
        self.settings_mgr = settings_mgr
        self.on_saved = on_saved
        self.db = db
        self.on_demo_cleaned = None

        from PyQt6.QtWidgets import QScrollArea
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        self._scroll_area = scroll
        body = QWidget(scroll)
        body.setStyleSheet('background: transparent;')
        root = QVBoxLayout(body)
        root.setContentsMargins(22, 16, 22, 16)
        root.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll)

        # 顶部标题栏：标题+副标题在左，保存/恢复按钮固定在右上角（无需滚到底部）
        header_row = QHBoxLayout()
        header_row.setSpacing(12)
        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        title = QLabel('系统参数设置')
        title.setFont(px_font(20, True))
        title.setStyleSheet('color: #0f172a; font-weight: bold; background: transparent;')
        subtitle = QLabel('配置停车计费、车位容量、通行权限、道闸 UDP 通信与默认识别算法')
        subtitle.setFont(px_font(12))
        subtitle.setStyleSheet('color: #64748b; background: transparent;')
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header_row.addLayout(title_col)
        header_row.addStretch(1)

        self.btn_save = QPushButton('保存设置')
        self.btn_save.setMinimumSize(118, 38)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.save_settings)
        self.btn_reset = QPushButton('恢复默认设置')
        self.btn_reset.setMinimumSize(118, 38)
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self.reset_defaults)
        header_row.addWidget(self.btn_save)
        header_row.addWidget(self.btn_reset)
        root.addLayout(header_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        # 1. 停车收费规则卡片
        fee_box = self._make_card('停车收费规则')
        fee_form = self._make_form(fee_box)
        self.spin_free_minutes = self._prep_input(QSpinBox())
        self.spin_free_minutes.setRange(0, 1440)
        self.spin_hourly_rate = self._prep_input(QDoubleSpinBox())
        self.spin_hourly_rate.setRange(0, 1000)
        self.spin_hourly_rate.setDecimals(2)
        self.spin_daily_cap = self._prep_input(QDoubleSpinBox())
        self.spin_daily_cap.setRange(1, 100000)
        self.spin_daily_cap.setDecimals(2)
        self.spin_hourly_rate.setToolTip('不足 1 小时按 1 小时计费')
        fee_form.addRow(self._make_label('免费停车时长（分钟）'), self.spin_free_minutes)
        fee_form.addRow(self._make_label('每小时收费（元）'), self.spin_hourly_rate)
        fee_form.addRow(self._make_label('单日封顶（元/24小时）'), self.spin_daily_cap)
        self.fee_hint_label = QLabel()
        self.fee_hint_label.setWordWrap(True)
        self.fee_hint_label.setFont(px_font(12))
        self.fee_hint_label.setStyleSheet(
            'background-color: #eff6ff; color: #1d4ed8; border-radius: 6px; padding: 8px 10px; font-weight: normal;'
        )
        fee_form.addRow(self.fee_hint_label)
        grid.addWidget(fee_box, 0, 0)

        # 2. 车位与通行策略卡片
        park_box = self._make_card('车位与通行策略')
        park_form = self._make_form(park_box)
        self.spin_total_spaces = self._prep_input(QSpinBox())
        self.spin_total_spaces.setRange(1, 100000)
        self.spin_cooldown = self._prep_input(QSpinBox())
        self.spin_cooldown.setRange(0, 600)
        self.chk_access_control = QCheckBox('启用登记车辆权限与有效期控制')
        self.chk_allow_unregistered = QCheckBox('允许未登记（外来）车辆自动通行')
        check_url = _ensure_spin_assets()['check_white.png']
        for chk in (self.chk_access_control, self.chk_allow_unregistered):
            chk.setFont(px_font(13))
            chk.setMinimumHeight(28)
            chk.setStyleSheet(
                'QCheckBox { font-family: "Microsoft YaHei UI"; font-size: 13px; color: #1e293b; spacing: 10px; background: transparent; }'
                'QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1.5px solid #94a3b8; background-color: #ffffff; }'
                f'QCheckBox::indicator:checked {{ background-color: #2563eb; border-color: #2563eb; image: url({check_url}); }}'
                'QCheckBox::indicator:hover { border-color: #2563eb; }'
            )
        park_form.addRow(self._make_label('停车场总车位数'), self.spin_total_spaces)
        park_form.addRow(self._make_label('识别冷却时间（秒）'), self.spin_cooldown)
        park_form.addRow(self.chk_access_control)
        park_form.addRow(self.chk_allow_unregistered)
        grid.addWidget(park_box, 0, 1)

        # 3. 道闸硬件通信（UDP）卡片
        net_box = self._make_card('道闸硬件通信（UDP）')
        net_form = self._make_form(net_box)
        self.edit_server_ip = self._prep_input(QLineEdit())
        self.spin_server_port = self._prep_input(QSpinBox())
        self.spin_server_port.setRange(1, 65535)
        self.edit_client_ip = self._prep_input(QLineEdit())
        self.spin_client_port = self._prep_input(QSpinBox())
        self.spin_client_port.setRange(1, 65535)
        net_form.addRow(self._make_label('本机监听 IP'), self.edit_server_ip)
        net_form.addRow(self._make_label('本机监听端口'), self.spin_server_port)
        net_form.addRow(self._make_label('舵机控制器 IP'), self.edit_client_ip)
        net_form.addRow(self._make_label('舵机控制器端口'), self.spin_client_port)
        net_tip = QLabel('提示：修改 UDP 网络参数保存后需重启软件生效。')
        net_tip.setWordWrap(True)
        net_tip.setFont(px_font(12))
        net_tip.setStyleSheet('color: #b45309; background-color: #fffbeb; border-radius: 6px; padding: 6px 10px;')
        net_form.addRow(net_tip)
        grid.addWidget(net_box, 1, 0)

        # 4. 识别偏好卡片
        alg_box = self._make_card('识别偏好')
        alg_form = self._make_form(alg_box)
        self.combo_default_alg = self._prep_input(QComboBox())
        self.combo_default_alg.setMinimumWidth(260)
        self.combo_default_alg.addItem('YOLO+LPRNet')
        self.combo_default_alg.addItem('HyperLPR（轻量基础版）')
        self.combo_default_alg.addItem('Chinese LPR Transformer')
        self.combo_default_alg.addItem('YOLO-OBB 旋转框 + LPRNet（推荐）')
        alg_form.addRow(self._make_label('默认识别算法'), self.combo_default_alg)
        alg_tip = QLabel(
            '说明：保存后自动同步到「车牌识别」页的算法选择框。\n'
            '推荐保持默认的 YOLO-OBB 旋转框 + LPRNet，在斜向、透视变形场景下识别率最高。'
        )
        alg_tip.setWordWrap(True)
        alg_tip.setFont(px_font(12))
        alg_tip.setStyleSheet('color: #64748b; line-height: normal; padding-top: 4px; background: transparent;')
        alg_form.addRow(alg_tip)
        grid.addWidget(alg_box, 1, 1)

        # 5. ESP32 道闸串口卡片（OLED + SG90）
        esp_box = self._make_card('ESP32 道闸联动（USB 串口）')
        esp_form = self._make_form(esp_box)
        self.chk_esp32_enabled = QCheckBox('启用 ESP32 道闸（OLED 显示 + SG90 舵机抬落杆）')
        self.chk_esp32_enabled.setFont(px_font(13))
        self.chk_esp32_enabled.setStyleSheet(
            'QCheckBox { font-family: "Microsoft YaHei UI"; font-size: 13px; color: #1e293b; background: transparent; }'
        )
        self.combo_esp32_port = self._prep_input(QComboBox())
        self.combo_esp32_port.setEditable(True)
        self.btn_esp32_refresh = QPushButton('刷新串口')
        self.btn_esp32_refresh.setMinimumHeight(32)
        self.btn_esp32_refresh.clicked.connect(lambda: self._populate_esp32_ports(self._selected_esp32_port()))
        port_row = QHBoxLayout()
        port_row.setSpacing(8)
        port_row.setContentsMargins(0, 0, 0, 0)
        port_row.addWidget(self.combo_esp32_port, 1)
        port_row.addWidget(self.btn_esp32_refresh)
        port_widget = QWidget()
        port_widget.setStyleSheet('background: transparent;')
        port_widget.setLayout(port_row)
        esp_form.addRow(self.chk_esp32_enabled)
        esp_form.addRow(self._make_label('ESP32 串口'), port_widget)
        esp_tip = QLabel('说明：默认「自动识别」优先匹配 CH340 串口；保存后立即连接生效（不用重启），未插板时自动离线。')
        esp_tip.setWordWrap(True)
        esp_tip.setFont(px_font(12))
        esp_tip.setStyleSheet('color: #64748b; line-height: normal; padding-top: 2px; background: transparent;')
        esp_form.addRow(esp_tip)
        grid.addWidget(esp_box, 2, 0, 1, 2)

        root.addLayout(grid)
        self.cards_grid = grid
        self.fee_box, self.park_box, self.net_box, self.alg_box = fee_box, park_box, net_box, alg_box
        self.esp_box = esp_box
        self._build_demo_clean_panel(root)
        root.addStretch(1)

        self.spin_free_minutes.valueChanged.connect(self._update_fee_hint)
        self.spin_hourly_rate.valueChanged.connect(self._update_fee_hint)
        self.spin_daily_cap.valueChanged.connect(self._update_fee_hint)
        self._is_compact = None
        self._layout_cards(False)
        self._is_compact = self.width() < 960
        if self._is_compact:
            self._layout_cards(True)
        self.load_from_settings()

    @staticmethod
    def _make_card(title_text):
        box = QGroupBox(title_text)
        box.setStyleSheet(SETTINGS_CARD_QSS)
        return box

    @staticmethod
    def _make_form(box):
        form = QFormLayout(box)
        form.setContentsMargins(16, 14, 16, 4)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        return form

    @staticmethod
    def _make_label(text):
        lbl = QLabel(text)
        lbl.setFont(px_font(13))
        lbl.setStyleSheet('color: #334155; font-weight: normal; background: transparent; border: none;')
        return lbl

    @staticmethod
    def _prep_input(widget):
        widget.setMinimumHeight(32)
        widget.setMinimumWidth(180)
        widget.setFont(px_font(13))
        if isinstance(widget, QDoubleSpinBox):
            sel = 'QDoubleSpinBox'
        elif isinstance(widget, QSpinBox):
            sel = 'QSpinBox'
        elif isinstance(widget, QComboBox):
            sel = 'QComboBox'
        else:
            sel = 'QLineEdit'
        base_qss = (
            f'{sel} {{ color: #0f172a; background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px; '
            'padding: 4px 10px; font-family: "Microsoft YaHei UI"; font-size: 13px; }}'
        )
        if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            assets = _ensure_spin_assets()
            arrow_qss = SPIN_ARROW_QSS.replace('__UP__', assets['spin_up.png']).replace('__DOWN__', assets['spin_down.png'])
            widget.setStyleSheet(base_qss + arrow_qss)
        else:
            widget.setStyleSheet(base_qss)
        return widget

    def _layout_cards(self, compact):
        """根据可用宽度在双列网格与单列全宽流式之间切换，保证窄窗口下标签和提示框绝不挤压截断"""
        cards = (self.fee_box, self.park_box, self.net_box, self.alg_box, self.esp_box)
        targets = [(i, 0, 1, 2) for i in range(5)] if compact else [
            (0, 0, 1, 1), (0, 1, 1, 1), (1, 0, 1, 1), (1, 1, 1, 1), (2, 0, 1, 2)
        ]
        for w, (row, col, rs, cs) in zip(cards, targets):
            item = self.cards_grid.itemAtPosition(row, col)
            current = self.cards_grid.getItemPosition(self.cards_grid.indexOf(w)) if self.cards_grid.indexOf(w) >= 0 else None
            if current != (row, col, rs, cs):
                self.cards_grid.addWidget(w, row, col, rs, cs)
        for r in range(7):
            self.cards_grid.setRowStretch(r, 0)
        self.cards_grid.setRowStretch(5 if compact else 3, 1)
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 960
        if getattr(self, '_is_compact', None) != compact and hasattr(self, 'cards_grid'):
            self._is_compact = compact
            self._layout_cards(compact)

    def _build_demo_clean_panel(self, root):
        otp_box = self._make_card('演示数据清理（分段验证码安全授权 · 仅清理模拟车辆）')
        lay = QVBoxLayout(otp_box)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)
        desc = QLabel('说明：用于快速清除“车位可视化”页一键生成的模拟演示进出记录，不影响白名单车辆与真实进出记录。请输入安全授权码确认操作。')
        desc.setWordWrap(True)
        desc.setFont(px_font(12))
        desc.setStyleSheet('color: #64748b; background: transparent;')
        lay.addWidget(desc)

        row1 = QHBoxLayout()
        row1.setSpacing(12)
        self.otp_code_label = QLabel('')
        self.otp_code_label.setFont(px_font(14, True))
        self.otp_code_label.setMinimumHeight(38)
        self.otp_code_label.setStyleSheet('background-color: #eff6ff; color: #1d4ed8; border: 1px dashed #60a5fa; border-radius: 8px; padding: 6px 16px;')
        self.btn_refresh_otp = QPushButton('换一组验证码')
        self.btn_refresh_otp.setFont(px_font(12))
        self.btn_refresh_otp.setMinimumHeight(38)
        self.btn_refresh_otp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_otp.clicked.connect(self.generate_otp)
        row1.addWidget(self.otp_code_label)
        row1.addWidget(self.btn_refresh_otp)
        row1.addStretch(1)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(14)
        self.otp_input = OtpInputWidget(6)
        self.btn_clean_demo = QPushButton('授权并清理模拟演示数据')
        self.btn_clean_demo.setFont(px_font(13, True))
        self.btn_clean_demo.setMinimumHeight(40)
        self.btn_clean_demo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clean_demo.setStyleSheet(
            'QPushButton { background-color: #dc2626; color: #ffffff; border: none; border-radius: 8px; padding: 8px 18px; font-family: "Microsoft YaHei UI"; }'
            'QPushButton:hover { background-color: #b91c1c; }'
        )
        self.btn_clean_demo.clicked.connect(lambda: self.cleanup_demo_records())
        row2.addWidget(self.otp_input)
        row2.addWidget(self.btn_clean_demo)
        row2.addStretch(1)
        lay.addLayout(row2)

        self.otp_feedback = QLabel('')
        self.otp_feedback.setWordWrap(True)
        self.otp_feedback.setFont(px_font(12))
        lay.addWidget(self.otp_feedback)
        root.addWidget(otp_box)
        self.generate_otp()

    def generate_otp(self):
        self._otp_code = ''.join(random.choice('0123456789') for _ in range(6))
        if hasattr(self, 'otp_code_label'):
            self.otp_code_label.setText(f'安全授权码：  {self._otp_code}')
            self.otp_feedback.setText('提示：在任一格内输入数字会自动跳到下一格；也可 Ctrl+V 粘贴整串 6 位数字自动填满。')
            self.otp_feedback.setStyleSheet('color: #64748b;')
        return self._otp_code

    def cleanup_demo_records(self, code=None):
        if self.db is None:
            if hasattr(self, 'otp_feedback'):
                self.otp_feedback.setText('当前未连接数据库，无法执行清理。')
                self.otp_feedback.setStyleSheet('color: #dc2626;')
            return False
        c = str(code).strip() if code is not None else self.otp_input.value().strip()
        if c != getattr(self, '_otp_code', None):
            self.otp_feedback.setText('授权码不匹配，未执行任何清理操作。请核对上方蓝色验证码后重新输入。')
            self.otp_feedback.setStyleSheet('color: #dc2626; font-weight: bold;')
            show_toast(self, '授权码不匹配，已拦截本次操作（未删除任何数据）。', level='warning', title='安全校验未通过')
            return False

        backup_path = ''
        try:
            backup_path = self.db.backup_database()
        except Exception:
            backup_path = '（备份创建失败，已跳过）'
        sim_ids = [int(r['id']) for r in self.db.list_records() if r.get('vehicle_type') == '模拟车辆']
        removed = self.db.delete_records_by_ids(sim_ids) if sim_ids else 0
        try:
            self.db.reconcile_spaces()
        except Exception:
            pass
        if self.on_demo_cleaned is not None:
            try:
                self.on_demo_cleaned()
            except Exception:
                pass
        self.generate_otp()
        self.otp_input.clear()
        self.otp_feedback.setText(f'清理完成：已删除 {removed} 条模拟车辆出入记录并同步释放车位，操作前已自动备份数据库。')
        self.otp_feedback.setStyleSheet('color: #16a34a; font-weight: bold;')
        show_toast(self, f'已清理 {removed} 条模拟演示记录并释放对应车位。', level='success', title='演示数据清理完成')
        return True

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
        self.chk_esp32_enabled.setChecked(bool(s.get('esp32_enabled', True)))
        self._populate_esp32_ports(s.get('esp32_port', ''))
        self._update_fee_hint()

    def _populate_esp32_ports(self, selected=''):
        """刷新串口下拉框，并尽量保持当前选中端口不变。"""
        from esp32_gate_link import list_usb_serial_ports
        selected = (selected or '').strip().upper()
        self.combo_esp32_port.blockSignals(True)
        self.combo_esp32_port.clear()
        self.combo_esp32_port.addItem('自动识别（优先 CH340）', '')
        for dev, desc in list_usb_serial_ports():
            self.combo_esp32_port.addItem(f'{dev}  ({desc})', dev)
        idx = self.combo_esp32_port.findData(selected) if selected else 0
        if idx >= 0:
            self.combo_esp32_port.setCurrentIndex(idx)
        elif selected:
            self.combo_esp32_port.setCurrentIndex(0)
            self.combo_esp32_port.setEditText(selected)
        else:
            self.combo_esp32_port.setCurrentIndex(0)
        self.combo_esp32_port.blockSignals(False)

    def _selected_esp32_port(self):
        cur_text = self.combo_esp32_port.currentText().strip()
        item_text = self.combo_esp32_port.itemText(self.combo_esp32_port.currentIndex()).strip()
        if cur_text and cur_text != item_text:
            # 用户在可编辑下拉框中手动输入（如 COM6）
            token = cur_text.split()[0].upper()
            return token if token.startswith('COM') else ''
        data = self.combo_esp32_port.currentData()
        if data:
            return str(data).strip().upper()
        token = cur_text.split()[0].upper() if cur_text else ''
        return token if token.startswith('COM') else ''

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
            'esp32_enabled': self.chk_esp32_enabled.isChecked(),
            'esp32_port': self._selected_esp32_port(),
        }
        saved = self.settings_mgr.save(new_values)
        if self.on_saved is not None:
            self.on_saved(old, saved)
        self._update_fee_hint()
        QMessageBox.information(self, '设置已保存', '参数已保存并立即生效。\n（ESP32 串口保存后立即连接；UDP 网络参数需重启软件生效）')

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
