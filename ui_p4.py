# -*- coding: utf-8 -*-
"""P4 演示护航与深度学习模型亮点展示 UI 组件

包含：
1. DemoSimController + DemoSimBar：车位可视化页与运营统计页共享的一键演示模拟器控制条
2. RecPagePerfEnhancer：识别页流式响应式布局（消除绝对定位挤压/按钮重叠）+ 深度学习推理性能面板
   + 四模型一键切换对比说明 + 矫正前后对比放大弹窗
"""
import datetime

import cv2
import numpy as np
from PyQt6.QtCore import QObject, Qt, QTimer, QEvent, pyqtSignal, QRectF
from PyQt6.QtGui import QColor, QImage, QPixmap, QFont
from PyQt6.QtWidgets import (
    QWidget, QFrame, QPushButton, QLabel, QVBoxLayout, QHBoxLayout, QGroupBox,
    QButtonGroup, QDialog, QSizePolicy,
)

from demo_simulator import DemoSimulator


def bgr_to_qpixmap(img):
    if img is None or not isinstance(img, np.ndarray) or img.size == 0:
        return QPixmap()
    arr = img
    if arr.ndim == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    elif arr.shape[2] == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    qimg = QImage(arr.data, w, h, 3 * w, QImage.Format.Format_BGR888).copy()
    return QPixmap.fromImage(qimg)


def scaled_pixmap(img, w, h):
    pm = bgr_to_qpixmap(img)
    if pm.isNull():
        return pm
    return pm.scaled(max(1, int(w)), max(1, int(h)), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


# ============================================================================
# 1. 演示场景模拟器控制器与控制条（车位页 / 运营统计页共用同一数据源与定时器）
# ============================================================================

class DemoSimController(QObject):
    data_changed = pyqtSignal(str)
    state_changed = pyqtSignal()

    def __init__(self, main_window):
        super().__init__(main_window)
        self.win = main_window
        self.sim = DemoSimulator(main_window.db, getattr(main_window, 'settings_mgr', None))
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self._on_tick)
        self.last_summary = ''

    @property
    def is_running(self):
        return self.timer.isActive()

    def generate_peak(self):
        self.stop_continuous(emit_signal=False)
        res = self.sim.generate_peak_scenario()
        self.last_summary = (
            f"已生成早高峰演示场景：新增 {res['added_records']} 条演示车辆记录。"
            f"当前紧张区域：{res['summary_text'] or '无'}"
        )
        self._refresh_views(stats_mode='from_zero')
        ann = getattr(self.win, 'voice_announcer', None)
        if ann is not None:
            try:
                if hasattr(ann, 'clear_queue'):
                    ann.clear_queue()
            except Exception:
                pass
            ann.speak('已进入早高峰演示场景，地下一层A区和B区车位紧张，建议引导车辆前往地下一层C区或地下二层停车。')
        self.data_changed.emit(self.last_summary)
        self.state_changed.emit()
        return res

    def toggle_continuous(self):
        if self.is_running:
            self.stop_continuous()
        else:
            self.timer.start(3000)
            self.last_summary = '连续进出模拟进行中（每 3 秒模拟一辆车入场或出场）'
            self.state_changed.emit()
            # 立即先跑一步，点击后马上看到画面变化
            self._on_tick()

    def start_continuous(self):
        if not self.is_running:
            self.toggle_continuous()

    def stop_continuous(self, emit_signal=True):
        was_active = self.timer.isActive()
        self.timer.stop()
        if emit_signal and was_active:
            self.last_summary = '已暂停连续进出模拟'
            self.state_changed.emit()

    def _on_tick(self):
        info = self.sim.step_once()
        if not info:
            return
        direction = info['direction']
        plate = info['plate']
        sp_no = info['space_no']
        if direction == 'in':
            msg = f'【模拟入场】车辆 {plate} 驶入 {sp_no} 车位'
            voice = f'演示：车辆 {plate} 入场，分配车位 {sp_no}'
        else:
            msg = f'【模拟出场】车辆 {plate} 驶离 {sp_no} 车位，停车 {info["duration_min"]} 分钟，收费 {info["fee"]:.2f} 元'
            voice = f'演示：车辆 {plate} 出场，收费 {info["fee"]:.0f} 元'
        self.last_summary = msg
        ann = getattr(self.win, 'voice_announcer', None)
        if ann is not None:
            try:
                if hasattr(ann, 'clear_queue'):
                    ann.clear_queue()
            except Exception:
                pass
            ann.speak(voice)
        self._refresh_views(stats_mode='from_current')
        self.data_changed.emit(msg)

    def clear_all(self):
        self.stop_continuous(emit_signal=False)
        res = self.sim.clear_simulated_data(make_backup=True)
        self.last_summary = (
            f"已清除全部演示模拟数据（删除 {res['deleted_records']} 条模拟流水、恢复 {res['freed_spaces']} 个车位），"
            f"已还原真实运营状态"
        )
        self._refresh_views()
        ann = getattr(self.win, 'voice_announcer', None)
        if ann is not None:
            try:
                if hasattr(ann, 'clear_queue'):
                    ann.clear_queue()
            except Exception:
                pass
            ann.speak('已清除全部演示模拟数据，恢复真实车位与运营数据。')
        self.data_changed.emit(self.last_summary)
        self.state_changed.emit()
        return res

    def _refresh_views(self, stats_mode='from_current'):
        win = self.win
        # 精准局部刷新，不打断用户在其他页面输入表单或拖动滚动条
        for obj, meth, kw in (
            (getattr(win, 'space_page', None), 'refresh', {'preserve': True}),
            (getattr(win, 'stats_page', None), 'refresh', {'animate_mode': stats_mode}),
        ):
            if obj is not None and hasattr(obj, meth):
                try:
                    getattr(obj, meth)(**kw)
                except Exception:
                    try:
                        getattr(obj, meth)()
                    except Exception:
                        pass
        for fn_name in ('_update_top_space_pill', '_reload_data_caches'):
            fn = getattr(win, fn_name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
        # 若当前正停留在出入记录页，实时刷新表格让新模拟流水立刻出现
        try:
            if getattr(win, 'qls', None) is not None and win.qls.currentIndex() == 3 and hasattr(win, 'show_all_rec_dada'):
                win.show_all_rec_dada()
        except Exception:
            pass

    def cleanup(self):
        self.timer.stop()


class DemoSimBar(QFrame):
    """浅蓝高亮演示护航工具条：明确标记「演示模拟数据」状态，支持一键生成高峰/连续进出/一键还原"""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.ctrl = controller
        self.setObjectName('demoSimBar')
        self.setStyleSheet(
            '#demoSimBar { background-color: #eff6ff; border: 1px solid #bfdbfe; border-radius: 10px; }'
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(8)

        self.badge = QLabel('演示护航')
        self.badge.setStyleSheet(
            'background-color: #2563eb; color: #ffffff; border-radius: 5px; padding: 3px 8px; font-weight: bold; font-size: 12px;'
        )
        self.badge.setFixedHeight(24)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_lbl = QLabel('')
        self.status_lbl.setStyleSheet('color: #1e3a8a; font-size: 12px; background: transparent; border: none;')
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setMinimumHeight(24)

        self.btn_peak = QPushButton('生成早高峰场景')
        self.btn_peak.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_peak.setMinimumSize(132, 32)
        self.btn_peak.setStyleSheet(self._btn_qss('primary'))
        self.btn_peak.clicked.connect(self.ctrl.generate_peak)

        self.btn_cont = QPushButton('模拟连续进出')
        self.btn_cont.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cont.setMinimumSize(132, 32)
        self.btn_cont.clicked.connect(self.ctrl.toggle_continuous)

        self.btn_clear = QPushButton('清除模拟恢复真实')
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setMinimumSize(144, 32)
        self.btn_clear.setStyleSheet(self._btn_qss('danger'))
        self.btn_clear.clicked.connect(self.ctrl.clear_all)

        lay.addWidget(self.badge)
        lay.addWidget(self.status_lbl, 1)
        lay.addWidget(self.btn_peak)
        lay.addWidget(self.btn_cont)
        lay.addWidget(self.btn_clear)

        self.ctrl.state_changed.connect(self._sync_state)
        self._sync_state()

    @staticmethod
    def _btn_qss(kind):
        if kind == 'primary':
            return (
                'QPushButton { background-color: #2563eb; color: #ffffff; border: 1px solid #2563eb; '
                'border-radius: 7px; padding: 4px 10px; font-weight: 600; font-size: 12px; }'
                'QPushButton:hover { background-color: #1d4ed8; }'
            )
        if kind == 'danger':
            return (
                'QPushButton { background-color: #fef2f2; color: #dc2626; border: 1px solid #fecaca; '
                'border-radius: 7px; padding: 4px 10px; font-weight: 600; font-size: 12px; }'
                'QPushButton:hover { background-color: #fee2e2; border-color: #f87171; }'
            )
        return (
            'QPushButton { background-color: #ffffff; color: #1d4ed8; border: 1px solid #93c5fd; '
            'border-radius: 7px; padding: 4px 10px; font-weight: 600; font-size: 12px; }'
            'QPushButton:hover { background-color: #dbeafe; }'
        )

    def _sync_state(self):
        if self.ctrl.is_running:
            self.btn_cont.setText('停止模拟进出')
            self.btn_cont.setStyleSheet(
                'QPushButton { background-color: #f59e0b; color: #ffffff; border: 1px solid #d97706; '
                'border-radius: 7px; padding: 4px 10px; font-weight: 700; font-size: 12px; }'
            )
            self.badge.setText('演示进行中')
            self.badge.setStyleSheet('background-color: #d97706; color: #ffffff; border-radius: 5px; padding: 3px 8px; font-weight: bold; font-size: 12px;')
            self.status_lbl.setText(self.ctrl.last_summary or '正在定时模拟车辆进出（含演示标记，可一键还原）')
        else:
            self.btn_cont.setText('模拟连续进出')
            self.btn_cont.setStyleSheet(self._btn_qss('normal'))
            has_sim = self.ctrl.sim.has_simulated_data()
            if has_sim:
                self.badge.setText('含演示数据')
                self.badge.setStyleSheet('background-color: #ea580c; color: #ffffff; border-radius: 5px; padding: 3px 8px; font-weight: bold; font-size: 12px;')
                self.status_lbl.setText(
                    f'当前显示含【演示模拟数据】{self.ctrl.last_summary and "｜" + self.ctrl.last_summary[:48] or ""}，点击「清除模拟恢复真实」即可还原'
                )
            else:
                self.badge.setText('演示护航')
                self.badge.setStyleSheet('background-color: #2563eb; color: #ffffff; border-radius: 5px; padding: 3px 8px; font-weight: bold; font-size: 12px;')
                self.status_lbl.setText('当前为真实运营数据。需要演示高峰/车流时点击右侧按钮（所有模拟数据均带标记，一键清除不污染真实账）')


# ============================================================================
# 2. 识别页深度学习性能面板与矫正对比增强
# ============================================================================

MODEL_COMPARISON_INFO = [
    (
        'YOLOv8n + LPRNet',
        '水平外接框检测 + LPRNet 字符识别：经典两阶段方案、推理速度快；水平框在大角度斜停场景需额外做角度矫正，适合正对车道镜头。',
    ),
    (
        'HyperLPR（基础版）',
        '轻量开源端到端中文车牌识别方案：部署依赖少、纯 CPU 即可快速推理；可作为轻量级方案与深度学习自定义训练模型的横向对比基准。',
    ),
    (
        'Chinese LPR Transformer',
        '基于视觉 Transformer 的中文车牌识别方案：用自注意力机制建模字符序列依赖，架构先进；首次切换需加载模型，适合答辩展示架构演进对比。',
    ),
    (
        'YOLO-OBB + LPRNet（推荐）',
        '旋转四边框检测（带角度参数）引导四点透视矫正 + LPRNet 识别：直接消除车牌倾斜畸变；本模型已在 18.1 万张中文车牌 OBB 数据集上完成训练微调，为系统默认主力方案。',
    ),
]


class ComparisonZoomDialog(QDialog):
    """矫正前后对比放大查看窗口：保持宽高比高清放大，不拉伸变形"""

    def __init__(self, main_win, parent=None):
        super().__init__(parent or main_win)
        self.main_win = main_win
        self.setWindowTitle('车牌透视矫正前后对比放大（YOLO-OBB 旋转框 + LPRNet）')
        self.resize(1020, 640)
        self.setMinimumSize(820, 520)
        self.setStyleSheet('QDialog { background-color: #f1f5f9; } QLabel { color: #0f172a; }')

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        title = QLabel('车牌矫正前后高清对比（旋转框四点透视变换）')
        title.setStyleSheet('font-size: 17px; font-weight: bold; color: #0f172a;')
        root.addWidget(title)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)
        self.before_label = self._make_image_card(cards_row, '矫正前（原始车牌区域裁剪）')
        self.after_label = self._make_image_card(cards_row, '矫正后（四点透视矫正 + 图像增强）')
        root.addLayout(cards_row, 1)

        self.extra_box = QLabel('')
        self.extra_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.extra_box.setMinimumHeight(90)
        self.extra_box.setMaximumHeight(150)
        self.extra_box.setStyleSheet('background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; color: #475569;')
        self.extra_box.setVisible(False)
        root.addWidget(self.extra_box)

        self.meta_label = QLabel('')
        self.meta_label.setWordWrap(True)
        self.meta_label.setStyleSheet('font-size: 13px; color: #1e3a8a; background: #eff6ff; border-radius: 8px; padding: 8px 12px;')
        root.addWidget(self.meta_label)

        bottom_row = QHBoxLayout()
        bottom_row.addStretch(1)
        btn_close = QPushButton('关闭窗口')
        btn_close.setMinimumSize(120, 36)
        btn_close.setStyleSheet(
            'QPushButton { background-color: #2563eb; color: #ffffff; border: none; border-radius: 7px; font-weight: 600; padding: 6px 16px; }'
        )
        btn_close.clicked.connect(self.accept)
        bottom_row.addWidget(btn_close)
        root.addLayout(bottom_row)

        self._before_img = None
        self._after_img = None
        self._extra_img = None
        self._load_images()

    def _make_image_card(self, parent_layout, caption):
        box = QFrame()
        box.setStyleSheet('QFrame { background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 10px; }')
        v = QVBoxLayout(box)
        v.setContentsMargins(12, 10, 12, 12)
        cap = QLabel(caption)
        cap.setStyleSheet('font-weight: bold; font-size: 14px; color: #1e293b; border: none;')
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl = QLabel('暂无图像（请先识别一张车牌图片）')
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setMinimumSize(360, 220)
        lbl.setStyleSheet('background-color: #f8fafc; border: 1px dashed #cbd5e1; border-radius: 8px; color: #64748b; font-size: 13px;')
        v.addWidget(cap)
        v.addWidget(lbl, 1)
        parent_layout.addWidget(box, 1)
        lbl._is_img_target = True
        return lbl

    def _load_images(self):
        win = self.main_win
        raw = getattr(win, 'original_plate', None)
        corrected = getattr(win, 'corrected_plate', None)
        comparison = getattr(win, 'comparison_image', None)

        # 若 original_plate 不是有效图像数组，则从原图按 boxes 外接框裁剪兜底
        if not isinstance(raw, np.ndarray) or raw.size == 0:
            cv_img = getattr(win, 'cv_img', None)
            boxes = getattr(win, 'boxes', None)
            if isinstance(cv_img, np.ndarray) and boxes is not None and len(boxes) >= 4:
                try:
                    x1, y1, x2, y2 = [int(round(float(v))) for v in boxes[:4]]
                    x1, y1 = max(0, x1), max(0, y1)
                    raw = cv_img[y1:max(y1 + 1, y2), x1:max(x1 + 1, x2)]
                except Exception:
                    raw = None

        self._before_img = raw
        self._after_img = corrected
        self._extra_img = comparison
        self._render_images()

        perf = getattr(win, 'last_perf_stats', None) or {}
        plate = getattr(win, 'res', None) or '--'
        det_conf = perf.get('det_conf')
        rec_conf = perf.get('rec_conf')
        ms = perf.get('infer_ms')
        conf_str = f"{det_conf:.3f}" if isinstance(det_conf, (int, float)) and det_conf else '--'
        rec_str = f"{rec_conf:.3f}" if isinstance(rec_conf, (int, float)) and rec_conf else '--'
        ms_str = f"{ms:.0f} ms ({perf.get('device', 'CPU')})" if isinstance(ms, (int, float)) else '--'
        self.meta_label.setText(
            f"识别车牌：{plate}    |    OBB 检测置信度：{conf_str}    |    字符识别置信度：{rec_str}    |    "
            f"单帧推理耗时：{ms_str}\n"
            f"技术要点：YOLO-OBB 输出带旋转角的四顶点坐标，按目标四角点做透视矩阵变换（warpPerspective），将倾斜车牌拉正为规范矩形供 LPRNet 识别。"
        )
        if isinstance(comparison, np.ndarray) and comparison.size > 0 and comparison.shape[0] > 60:
            self.extra_box.setVisible(True)
            self._render_extra()

    def _render_images(self):
        for img, lbl in ((self._before_img, self.before_label), (self._after_img, self.after_label)):
            if isinstance(img, np.ndarray) and img.size > 0:
                pm = scaled_pixmap(img, lbl.width() - 14, lbl.height() - 14)
                lbl.setPixmap(pm)

    def _render_extra(self):
        if self.extra_box.isVisible():
            pm = scaled_pixmap(self._extra_img, self.extra_box.width() - 16, self.extra_box.height() - 12)
            if not pm.isNull():
                self.extra_box.setPixmap(pm)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, '_before_img', None) is not None:
            self._render_images()
            self._render_extra()


class _PerfCard(QFrame):
    def __init__(self, title, value_color='#0f172a', parent=None):
        super().__init__(parent)
        self.setStyleSheet('QFrame { background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; }')
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 3, 10, 3)
        lay.setSpacing(0)
        t = QLabel(title)
        t.setStyleSheet('color: #64748b; font-size: 11px; border: none; background: transparent;')
        self.val = QLabel('--')
        self.val.setStyleSheet(f'color: {value_color}; font-size: 14px; font-weight: bold; border: none; background: transparent;')
        lay.addWidget(t)
        lay.addWidget(self.val)


class RecPagePerfEnhancer(QObject):
    """挂载到 RecognitionPage：重排为响应式布局并挂载性能面板、算法对比标签与放大对比功能"""

    def __init__(self, rec_page, main_win):
        super().__init__(rec_page)
        self.page = rec_page
        self.win = main_win
        self.zoom_dialog = None
        self._chips_updating = False

        # 1. 外层重排：接管 groupBox_2 与 res_frame，底部新增性能面板
        rec_page.frame.hide()
        rec_page.groupBox_2.setParent(rec_page)
        rec_page.res_frame.setParent(rec_page)

        root = QVBoxLayout(rec_page)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)
        # 高度由 relayout_inner 根据页面真实可用高度确定性分配（总和恒等于可用高，零重叠）
        root.addWidget(rec_page.groupBox_2, 0)
        root.addWidget(rec_page.res_frame, 0)

        self.perf_group = self._build_perf_group(rec_page)
        self.perf_group.setFixedHeight(134)
        root.addWidget(self.perf_group, 0)

        self._polish_left_and_titles()

        # 在左下「车牌识别与处理」组底部添加放大查看按钮
        ag = rec_page.algorithm_selection_group
        self.btn_zoom = QPushButton('放大查看矫正前后对比', ag)
        self.btn_zoom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_zoom.setStyleSheet(
            'QPushButton { background-color: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; '
            'border-radius: 7px; padding: 0px 10px; min-height: 0px; font-size: 12px; font-weight: 600; }'
            'QPushButton:hover { background-color: #dbeafe; }'
        )
        self.btn_zoom.clicked.connect(self.open_zoom_dialog)

        # 对比图保持原比例显示，不横向拉伸变形
        rec_page.comparison_label.setScaledContents(False)

        # 四模型 chips 与下拉框双向同步（点击 chip 即真实切换识别算法）
        self._sync_chips(rec_page.algorithm_combobox.currentIndex())
        rec_page.algorithm_combobox.currentIndexChanged.connect(self._on_combo_changed)

        rec_page.installEventFilter(self)
        QTimer.singleShot(0, self.relayout_inner)

    def _build_perf_group(self, parent):
        grp = QGroupBox('深度学习模型推理性能与四方案对比')
        grp.setStyleSheet(
            'QGroupBox { background-color: #ffffff; border: 1px solid #bfdbfe; border-radius: 10px; '
            'margin-top: 14px; padding-top: 10px; font-size: 13px; font-weight: bold; color: #1e3a8a; }'
            'QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 12px; top: 0px; '
            'background-color: #ffffff; padding: 0 6px; }'
        )
        lay = QVBoxLayout(grp)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.card_det = _PerfCard('OBB 检测置信度', '#2563eb')
        self.card_rec = _PerfCard('字符识别置信度', '#059669')
        self.card_ms = _PerfCard('单帧推理耗时', '#d97706')
        self.card_dev = _PerfCard('运行设备 · 当前算法', '#7c3aed')
        for c in (self.card_det, self.card_rec, self.card_ms, self.card_dev):
            row1.addWidget(c, 1)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        lbl = QLabel('模型一键切换对比：')
        lbl.setStyleSheet('font-size: 12px; font-weight: bold; color: #334155; border: none; background: transparent;')
        row2.addWidget(lbl)
        self.chip_group = QButtonGroup(grp)
        self.chip_group.setExclusive(True)
        self.chips = []
        chip_labels = ['YOLOv8n+LPRNet', 'HyperLPR', 'LPR Transformer', 'YOLO-OBB+LPRNet ★']
        for idx, text in enumerate(chip_labels):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(self._chip_qss(False))
            b.clicked.connect(lambda checked=False, i=idx: self._on_chip_clicked(i))
            self.chip_group.addButton(b, idx)
            self.chips.append(b)
            row2.addWidget(b, 1)
        lay.addLayout(row2)

        self.desc_lbl = QLabel('')
        self.desc_lbl.setWordWrap(True)
        self.desc_lbl.setStyleSheet('font-size: 11.5px; color: #475569; background: transparent; border: none; font-weight: normal;')
        lay.addWidget(self.desc_lbl)
        return grp

    @staticmethod
    def _chip_qss(active):
        if active:
            return (
                'QPushButton { background-color: #2563eb; color: #ffffff; border: 1px solid #2563eb; '
                'border-radius: 13px; padding: 3px 6px; font-size: 11.5px; font-weight: 600; }'
            )
        return (
            'QPushButton { background-color: #f8fafc; color: #475569; border: 1px solid #cbd5e1; '
            'border-radius: 13px; padding: 3px 6px; font-size: 11.5px; }'
            'QPushButton:hover { border-color: #2563eb; color: #2563eb; }'
        )

    def _on_chip_clicked(self, idx):
        self.page.algorithm_combobox.setCurrentIndex(idx)
        self._sync_chips(idx)

    def _on_combo_changed(self, idx):
        self._sync_chips(idx)

    def _sync_chips(self, idx):
        if not (0 <= idx < len(self.chips)):
            return
        for i, b in enumerate(self.chips):
            b.setChecked(i == idx)
            b.setStyleSheet(self._chip_qss(i == idx))
        self.desc_lbl.setText(MODEL_COMPARISON_INFO[idx][1])

    def _polish_left_and_titles(self):
        """统一识别页字体与控件尺寸，消除原华文楷体 14pt 大字挤压、emoji 按钮变怪符号等问题。"""
        from PyQt6.QtGui import QFont
        p = self.page

        def _font(px, bold=False):
            f = QFont('Microsoft YaHei UI')
            f.setPixelSize(px)
            f.setBold(bold)
            return f

        p.groupBox_2.setFont(_font(15, True))
        p.groupBox_2.setStyleSheet(
            'QGroupBox { background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; '
            'margin-top: 14px; font-family: "Microsoft YaHei UI"; font-size: 15px; font-weight: bold; color: #1e293b; }'
            'QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 12px; top: 0px; '
            'background-color: #ffffff; padding: 0 6px; }'
        )
        sub_qss = (
            'QGroupBox { background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; '
            'margin-top: 10px; font-family: "Microsoft YaHei UI"; font-size: 12px; font-weight: 600; color: #475569; }'
            'QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 10px; top: 0px; '
            'background-color: #f8fafc; padding: 0 4px; }'
        )
        for box in (p.groupBox_5, p.groupBox_3, p.groupBox_4):
            box.setFont(_font(12, True))
            box.setStyleSheet(sub_qss)

        for lbl in (p.label_3, p.label_2, p.label_4):
            lbl.setFont(_font(12))
            lbl.setMinimumWidth(0)
            lbl.setMaximumWidth(58)
            lbl.setFixedWidth(58)
            lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            lbl.setStyleSheet('font-size: 12px; color: #334155; background: transparent; font-weight: normal; border: none;')

        # 原 📹 / 🖼️ emoji 在 Qt6 QSS 下回退成方框怪符号，改为清晰的文字按钮
        for btn, text, bg, border in (
            (p.VideoBtn, '选择', '#2563eb', '#1d4ed8'),
            (p.PicBtn, '浏览', '#d97706', '#b45309'),
        ):
            btn.setText(text)
            btn.setFont(_font(12, True))
            btn.setMinimumSize(50, 28)
            btn.setMaximumSize(54, 32)
            btn.setStyleSheet(
                f'QPushButton {{ background-color: {bg}; border: none; border-radius: 6px; color: #ffffff; font-size: 12px; font-weight: 600; padding: 0px; }}'
                f'QPushButton:hover {{ background-color: {border}; }}'
            )
        for btn, bg, hover in ((p.cameraOpenBtn, '#2563eb', '#1d4ed8'), (p.cameraCloseBtn, '#f1f5f9', '#e2e8f0')):
            fg = '#ffffff' if bg == '#2563eb' else '#334155'
            btn.setFont(_font(12, True))
            btn.setMinimumSize(54, 28)
            btn.setMaximumSize(60, 32)
            btn.setStyleSheet(
                f'QPushButton {{ background-color: {bg}; color: {fg}; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 12px; font-weight: 600; padding: 0 4px; }}'
                f'QPushButton:hover {{ background-color: {hover}; }}'
            )
        for le in (p.VideolineEdit, p.PiclineEdit):
            le.setFont(_font(12))
            le.setMinimumSize(0, 28)
            le.setMaximumSize(16777215, 32)
            le.setStyleSheet(
                'QLineEdit { background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 0 8px; font-size: 12px; color: #1e293b; }'
            )
        for h_lay in (p.horizontalLayout_4, p.horizontalLayout, p.horizontalLayout_5):
            h_lay.setSpacing(6)
            h_lay.setContentsMargins(0, 0, 0, 0)

        for box in (p.algorithm_selection_group, p.access_control_group):
            box.setFont(_font(13, True))
            box.setStyleSheet(
                'QGroupBox { background-color: #ffffff; border: 1px solid #dbeafe; border-radius: 9px; '
                'margin-top: 10px; font-family: "Microsoft YaHei UI"; font-size: 13px; font-weight: bold; color: #1e3a8a; }'
                'QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 10px; top: 0px; '
                'background-color: #ffffff; padding: 0 4px; }'
            )
        for lbl in (p.algorithm_label, p.correction_title_label):
            lbl.setFont(_font(12))
            lbl.setStyleSheet('font-size: 12px; color: #334155; background: transparent; border: none; font-weight: normal;')
        from PyQt6.QtGui import QIcon
        for btn in (p.VideoBtn, p.PicBtn, p.cameraOpenBtn, p.cameraCloseBtn):
            btn.setIcon(QIcon())
        for wrap in (p.layoutWidget_7, p.layoutWidget_6, p.layoutWidget_8, p.layoutWidget1,
                     p.algorithm_widget, p.processing_widget):
            wrap.setStyleSheet('background: transparent;')

        # 识别结果卡片：只读标签统一无边框透明底，消除像只读输入框一样的灰框挤压感
        p.access_status_label.setStyleSheet(
            'color: #475569; background-color: #f1f5f9; border: 1px solid #e2e8f0; '
            'border-radius: 8px; padding: 0px 10px; font-weight: bold;'
        )
        p.access_status_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        # 直接监听子容器自身的 Resize：确保拿到布局分配后的真实高度再排子控件，杜绝时序差越界
        p.groupBox_2.installEventFilter(self)
        p.res_frame.installEventFilter(self)

    # ---------------- 响应式内部重排 ----------------

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            if obj is self.page:
                self.relayout_inner()
            elif obj is self.page.groupBox_2:
                self._layout_top_box(self.page.groupBox_2.width(), self.page.groupBox_2.height())
            elif obj is self.page.res_frame:
                self._layout_mid_boxes(self.page.res_frame.width(), self.page.res_frame.height())
        return super().eventFilter(obj, event)

    def relayout_inner(self):
        p = self.page
        # 确定性高度分配：总高恒等于可用高（page_h - margins 16 - spacing 16），
        # 适度收敛顶部采集区与性能面板高度，把更多纵向空间留给「识别结果 / 车牌矫正」卡片。
        page_h = max(380, p.height())
        avail = page_h - 32
        perf_h = 122 if avail >= 560 else max(102, int(avail * 0.19))
        self.perf_group.setFixedHeight(perf_h)
        rest = avail - perf_h
        gb_h = min(284, max(194, int(rest * 0.43)))
        rf_h = rest - gb_h
        if rf_h < 228:
            deficit = 228 - rf_h
            gb_h = max(182, gb_h - deficit)
            rf_h = max(150, rest - gb_h)
        p.groupBox_2.setFixedHeight(gb_h)
        p.res_frame.setFixedHeight(rf_h)
        self._layout_top_box(p.groupBox_2.width(), gb_h)
        self._layout_mid_boxes(p.res_frame.width(), rf_h)

    def _layout_top_box(self, gw, gh):
        p = self.page
        left_w = min(322, max(240, gw // 3))
        top = 25
        entry_h = 24
        entry_y = gh - entry_h - 6
        gap_v = 4 if gh >= 250 else 2
        bh = max(30, (entry_y - 4 - top - 2 * gap_v) // 3)
        for i, box in enumerate((p.groupBox_5, p.groupBox_3, p.groupBox_4)):
            y = top + i * (bh + gap_v)
            box.setGeometry(14, y, left_w, bh)
        row_h = min(26, max(20, bh - 18))
        for wrap in (p.layoutWidget_7, p.layoutWidget_6, p.layoutWidget_8):
            wrap.setGeometry(8, max(16, bh - row_h - 2), left_w - 16, row_h)
        p.layoutWidget1.setGeometry(16, entry_y, left_w, entry_h)
        sw = max(120, gw - left_w - 44)
        sh = max(100, gh - top - 10)
        p.show_label.setGeometry(left_w + 30, top, sw, sh)

    def _layout_mid_boxes(self, rf_w, rf_h):
        p = self.page
        half = max(140, (rf_w - 36) // 2)
        card_h = max(170, rf_h - 14)
        p.algorithm_selection_group.setGeometry(12, 8, half, card_h)
        p.access_control_group.setGeometry(24 + half, 8, half, card_h)

        # 左组内部
        inner_w = max(180, half - 20)
        p.algorithm_widget.setGeometry(10, 26, inner_w, 32)
        p.algorithm_label.setGeometry(0, 4, 66, 24)
        p.algorithm_combobox.setGeometry(70, 2, max(100, inner_w - 72), 28)
        p.algorithm_combobox.setMinimumWidth(0)

        proc_top = 62
        proc_h = max(48, card_h - proc_top - 52)
        p.processing_widget.setGeometry(10, proc_top, inner_w, proc_h)
        p.correction_title_label.setGeometry(0, 0, 120, 20)
        cmp_h = max(24, proc_h - 22)
        p.comparison_label.setGeometry(0, 22, inner_w, cmp_h)
        self.btn_zoom.setGeometry(10, card_h - 42, inner_w, 30)

        # 右组内部：清爽信息层级 + 宽松状态横幅 + 三列指标 + 道闸控制分区
        self._layout_result_box(half, card_h)

        # 统一识别页标签字体为微软雅黑（替代原华文楷体在部分机器上的挤压问题）
        for rb in (p.entry_radioButton, p.out_radioButton):
            rb.setFont(self._small_font())
            rb.setStyleSheet('font-family: "Microsoft YaHei UI"; font-size: 12px; color: #334155; background: transparent;')

    def _layout_result_box(self, half, card_h):
        """识别结果卡片内部确定性排版：
        - 只读字段为透明无边框文本行，去掉输入框式灰框与拥挤感；
        - access_status_label 为独立圆角状态横幅，留足高度且垂直 padding 为 0，绝不裁字；
        - 车牌颜色/停车时长/收费三列按 0.28:0.38:0.34 分宽，长文本也不会互相挤压；
        - 道闸三个按钮独立成行等宽铺满，下方单独一行显示闸门状态，按钮绝不压住文字。
        """
        p = self.page
        pad = 12
        rw = max(160, half - 2 * pad)

        def _pf(px, bold=False):
            f = QFont('Microsoft YaHei UI')
            f.setPixelSize(px)
            f.setBold(bold)
            return f

        # 普通只读信息行：透明无边框，避免被输入框式灰框包围
        plain_qss = 'color: #334155; background: transparent; border: none; padding: 0px; font-weight: normal;'
        for lbl in (p.vehicle_type_label, p.entry_time_display, p.remaining_days_label, p.vehicle_color_label, p.parking_duration_label):
            lbl.setFont(_pf(13))
            lbl.setStyleSheet(plain_qss)
            lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            lbl.setWordWrap(False)
        p.parking_fee_label.setFont(_pf(13, True))
        p.parking_fee_label.setStyleSheet('color: #dc2626; background: transparent; border: none; padding: 0px; font-weight: bold;')
        p.parking_fee_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        p.parking_fee_label.setWordWrap(False)

        p.access_status_label.setFont(_pf(13, True))
        p.access_status_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        p.access_status_label.setWordWrap(False)
        # 若外部动态样式仍带大垂直 padding，仅替换 padding 保留原有前景/背景/边框颜色，防止文字上下被裁
        for lbl in (p.access_status_label, p.gate_status_label):
            ss = lbl.styleSheet() or ''
            ns = (ss.replace('padding: 5px;', 'padding: 0px 10px;')
                    .replace('padding: 2px;', 'padding: 0px 8px;'))
            if ns != ss:
                lbl.setStyleSheet(ns)

        # 三列宽度：0.28 颜色 / 0.38 停车时长 / 0.34 收费
        avail3 = rw - 16
        w1 = max(50, int(avail3 * 0.28))
        w2 = max(50, int(avail3 * 0.38))
        w3 = max(50, avail3 - w1 - w2)

        # 垂直尺寸自适应：先满足最小安全高度，再把多余高度分配给行高与间距
        r_min, s_min, m_min, b_min, g_min = 21, 27, 24, 31, 21
        gaps_min = [2, 3, 1, 4, 5, 4]  # 6 个行间间隙
        base_sum = r_min * 3 + s_min + m_min + b_min + g_min + sum(gaps_min)
        top0 = 25
        avail_inner = max(base_sum, card_h - 6 - top0)
        extra = max(0, avail_inner - base_sum)

        r_h = r_min + min(4, extra // 12)
        s_h = s_min + min(9, max(0, extra - 20) // 6)
        m_h = m_min + min(4, extra // 16)
        b_h = b_min + min(5, max(0, extra - 30) // 8)
        g_h = g_min + min(3, max(0, extra - 40) // 12)
        used_fixed = r_h * 3 + s_h + m_h + b_h + g_h + sum(gaps_min)
        bonus = min(10, max(0, avail_inner - used_fixed) // 6)
        gaps = [g + bonus for g in gaps_min]

        y = top0
        p.vehicle_type_label.setGeometry(pad, y, rw, r_h)
        y += r_h + gaps[0]

        p.access_status_label.setGeometry(pad, y, rw, s_h)
        y += s_h + gaps[1]

        p.entry_time_display.setGeometry(pad, y, rw, r_h)
        y += r_h + gaps[2]

        p.remaining_days_label.setGeometry(pad, y, rw, r_h)
        y += r_h + gaps[3]

        y_mid = y
        p.vehicle_color_label.setGeometry(pad, y_mid, w1, m_h)
        p.parking_duration_label.setGeometry(pad + w1 + 8, y_mid, w2, m_h)
        p.parking_fee_label.setGeometry(pad + w1 + 8 + w2 + 8, y_mid, w3, m_h)
        y = y_mid + m_h + gaps[4]

        btn_gap = 10
        bw = max(44, (rw - 2 * btn_gap) // 3)
        btn_qss = {
            'primary': (
                'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #2563eb; color: #ffffff; '
                'border: 1px solid #2563eb; border-radius: 6px; padding: 0px 6px; min-height: 0px; font-size: 13px; font-weight: 600; }'
                'QPushButton:hover { background-color: #1d4ed8; }'
            ),
            'secondary': (
                'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #ffffff; color: #334155; '
                'border: 1px solid #cbd5e1; border-radius: 6px; padding: 0px 6px; min-height: 0px; font-size: 13px; font-weight: 600; }'
                'QPushButton:hover { background-color: #f8fafc; border-color: #2563eb; }'
            ),
            'warning': (
                'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #fffbeb; color: #b45309; '
                'border: 1px solid #fde68a; border-radius: 6px; padding: 0px 6px; min-height: 0px; font-size: 13px; font-weight: 600; }'
                'QPushButton:hover { background-color: #fef3c7; }'
            ),
        }
        for i, (btn, kind) in enumerate(((p.open_gate_btn, 'primary'), (p.close_gate_btn, 'secondary'), (p.stop_gate_btn, 'warning'))):
            btn.setStyleSheet(btn_qss[kind])
            btn.setMinimumWidth(0)
            btn.setMaximumWidth(16777215)
            btn.setFixedHeight(b_h)
            btn.setGeometry(pad + i * (bw + btn_gap), y, bw, b_h)
        y += b_h + gaps[5]

        p.gate_status_label.setGeometry(pad, y, rw, g_h)
        p.gate_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ss_cur = p.gate_status_label.styleSheet() or ''
        if ('#d1fae5' not in ss_cur) and ('#fee2e2' not in ss_cur):
            p.gate_status_label.setStyleSheet(
                'color: #475569; background-color: #f8fafc; border: 1px solid #e2e8f0; '
                'border-radius: 8px; padding: 0px 10px; font-size: 12px; font-weight: 600;'
            )
        p.gate_status_label.setFont(_pf(12, True))

    @staticmethod
    def _small_font():
        from PyQt6.QtGui import QFont
        f = QFont('Microsoft YaHei UI')
        f.setPixelSize(12)
        return f

    # ---------------- 识别结果更新性能指标 ----------------

    def update_from_payload(self, payload, plate=None):
        self.page.comparison_label.setScaledContents(False)
        perf = payload.get('perf') or {}
        self.win.last_perf_stats = perf
        self.win.last_comparison_payload = {
            'original': payload.get('original_plate'),
            'corrected': payload.get('corrected'),
            'comparison': payload.get('comparison'),
        }
        device = perf.get('device', 'CPU')
        det_conf = perf.get('det_conf')
        rec_conf = perf.get('rec_conf')
        infer_ms = perf.get('infer_ms')
        alg_short = {
            'YOLO-OBB+LPRNet': 'YOLO-OBB', 'YOLO+LPRNet': 'YOLOv8',
            'HyperLPR': 'HyperLPR', 'Chinese LPR Transformer': 'Transformer',
        }.get(perf.get('algorithm', ''), perf.get('algorithm', ''))

        import time as _time
        now = _time.monotonic()
        # 视频/摄像头连续帧（间隔 <0.45s）直接刷新数值防闪烁；单张图片识别时播放从 0 滚动与错峰点亮
        high_freq = (now - getattr(self, '_last_perf_ui_ts', 0.0)) < 0.45
        self._last_perf_ui_ts = now
        dur = 680
        start_v = None if high_freq else 0.0

        from ui_animations import animate_number, stagger_fade_cards
        if isinstance(det_conf, (int, float)) and det_conf > 0:
            animate_number(self.card_det.val, det_conf, duration_ms=dur, decimals=3,
                           thousands=False, start_value=start_v)
        else:
            self.card_det.val.setText('--')

        if isinstance(rec_conf, (int, float)) and rec_conf > 0:
            animate_number(self.card_rec.val, rec_conf, duration_ms=dur, decimals=3,
                           thousands=False, start_value=start_v)
        else:
            self.card_rec.val.setText('--')

        if isinstance(infer_ms, (int, float)):
            animate_number(self.card_ms.val, infer_ms, duration_ms=dur, decimals=0,
                           thousands=False, start_value=start_v, suffix=f' ms ({device})')
        else:
            self.card_ms.val.setText('-- ms')

        self.card_dev.val.setText(f'{device} · {alg_short or "模型"}')
        if not high_freq:
            stagger_fade_cards([self.card_det, self.card_rec, self.card_ms, self.card_dev],
                               step_ms=65, duration_ms=270, start_opacity=0.35)

        # 同步刷新矫正对比缩略图（保持宽高比）
        comp = payload.get('comparison')
        if plate and isinstance(comp, np.ndarray) and comp.size > 0:
            self._last_comp_img = comp
            self._refresh_comp_thumb()

    def _refresh_comp_thumb(self):
        img = getattr(self, '_last_comp_img', None)
        if img is not None:
            lbl = self.page.comparison_label
            pm = scaled_pixmap(img, lbl.width() - 8, lbl.height() - 8)
            if not pm.isNull():
                lbl.setPixmap(pm)

    def open_zoom_dialog(self):
        # 打开前把最近一次 payload 中的原图同步给主窗口属性，确保取到的是最新一帧
        last = getattr(self.win, 'last_comparison_payload', None)
        if last:
            if last.get('original') is not None:
                self.win.original_plate = last['original']
            if last.get('corrected') is not None:
                self.win.corrected_plate = last['corrected']
            if last.get('comparison') is not None:
                self.win.comparison_image = last['comparison']
        if self.zoom_dialog is not None:
            try:
                self.zoom_dialog.close()
            except Exception:
                pass
        self.zoom_dialog = ComparisonZoomDialog(self.win, self.win)
        self.zoom_dialog.show()
