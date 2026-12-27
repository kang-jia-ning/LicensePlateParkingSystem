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
from PyQt6.QtGui import QColor, QImage, QPixmap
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
        self._refresh_views()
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
        self._refresh_views()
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

    def _refresh_views(self):
        win = self.win
        # 精准局部刷新，不打断用户在其他页面输入表单或拖动滚动条
        for obj, meth, kw in (
            (getattr(win, 'space_page', None), 'refresh', {'preserve': True}),
            (getattr(win, 'stats_page', None), 'refresh', {}),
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
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(2)
        t = QLabel(title)
        t.setStyleSheet('color: #64748b; font-size: 11px; border: none; background: transparent;')
        self.val = QLabel('--')
        self.val.setStyleSheet(f'color: {value_color}; font-size: 15px; font-weight: bold; border: none; background: transparent;')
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
        rec_page.groupBox_2.setMinimumHeight(356)
        rec_page.res_frame.setMinimumHeight(248)
        rec_page.res_frame.setMaximumHeight(266)
        root.addWidget(rec_page.groupBox_2, 1)
        root.addWidget(rec_page.res_frame, 0)

        self.perf_group = self._build_perf_group(rec_page)
        root.addWidget(self.perf_group, 0)

        # 在左下「车牌识别与处理」组底部添加放大查看按钮
        ag = rec_page.algorithm_selection_group
        self.btn_zoom = QPushButton('放大查看矫正前后对比', ag)
        self.btn_zoom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_zoom.setStyleSheet(
            'QPushButton { background-color: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; '
            'border-radius: 7px; padding: 4px 12px; font-size: 12px; font-weight: 600; }'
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
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(6)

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

    # ---------------- 响应式内部重排 ----------------

    def eventFilter(self, obj, event):
        if obj is self.page and event.type() == QEvent.Type.Resize:
            self.relayout_inner()
        return super().eventFilter(obj, event)

    def relayout_inner(self):
        p = self.page
        # 顶部 groupBox_2：左侧固定宽 326，右侧 show_label 自适应拉伸填满
        gb = p.groupBox_2
        gw, gh = gb.width(), gb.height()
        p.groupBox_5.setGeometry(16, 36, 324, 84)
        p.groupBox_3.setGeometry(16, 126, 324, 84)
        p.groupBox_4.setGeometry(16, 216, 324, 84)
        p.layoutWidget1.setGeometry(16, 308, 324, 34)
        sw = max(240, gw - 368)
        sh = max(250, gh - 50)
        p.show_label.setGeometry(352, 36, sw, sh)

        # 中部 res_frame：左右两个 groupbox 均分宽度并各自内部自适应
        rf = p.res_frame
        avail_w = max(536, rf.width())
        half = max(240, (avail_w - 46) // 2)
        p.algorithm_selection_group.setGeometry(15, 13, half, 232)
        p.access_control_group.setGeometry(31 + half, 13, half, 232)

        # 左组内部
        inner_w = max(240, half - 24)
        p.algorithm_widget.setGeometry(12, 28, inner_w, 38)
        p.algorithm_label.setGeometry(0, 6, 72, 26)
        p.algorithm_combobox.setGeometry(76, 3, max(120, inner_w - 78), 32)

        p.processing_widget.setGeometry(12, 70, inner_w, 104)
        p.correction_title_label.setGeometry(0, 0, 110, 22)
        p.comparison_label.setGeometry(0, 24, inner_w, 76)
        self.btn_zoom.setGeometry(12, 182, inner_w, 34)

        # 右组内部（重排所有标签与闸机按钮，确保 Fluent polish 后的 88px 最小宽也不会重叠）
        ac = p.access_control_group
        rw = max(240, half - 24)
        p.vehicle_type_label.setGeometry(12, 26, rw, 22)
        p.access_status_label.setGeometry(12, 50, rw, 24)
        p.access_status_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        p.entry_time_display.setGeometry(12, 78, rw, 22)
        p.remaining_days_label.setGeometry(12, 102, rw, 22)
        w1 = int(rw * 0.32)
        w2 = int(rw * 0.35)
        p.vehicle_color_label.setGeometry(12, 126, w1, 22)
        p.parking_duration_label.setGeometry(16 + w1, 126, w2, 22)
        p.parking_fee_label.setGeometry(20 + w1 + w2, 126, max(60, rw - w1 - w2 - 12), 22)

        bw = min(110, (rw - 24) // 3)
        gap = max(6, (rw - 3 * bw) // 4)
        for i, btn in enumerate((p.open_gate_btn, p.close_gate_btn, p.stop_gate_btn)):
            btn.setMinimumWidth(0)
            btn.setMaximumWidth(16777215)
            btn.setFixedHeight(30)
            btn.setFixedWidth(bw)
            btn.setGeometry(gap + i * (bw + gap), 156, bw, 30)
        p.gate_status_label.setGeometry(12, 192, rw, 24)
        p.gate_status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        p.gate_status_label.setStyleSheet('color: #475569; font-size: 11px; background: transparent; border: none;')

        # 统一识别页标签字体为微软雅黑（替代原华文楷体在部分机器上的挤压问题）
        for lbl in (p.vehicle_type_label, p.access_status_label, p.entry_time_display, p.remaining_days_label,
                    p.vehicle_color_label, p.parking_duration_label, p.parking_fee_label):
            f = lbl.font()
            f.setFamily('Microsoft YaHei UI')
            f.setPointSize(10)
            lbl.setFont(f)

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

        self.card_det.val.setText(f'{det_conf:.3f}' if isinstance(det_conf, (int, float)) and det_conf > 0 else '--')
        self.card_rec.val.setText(f'{rec_conf:.3f}' if isinstance(rec_conf, (int, float)) and rec_conf > 0 else '--')
        self.card_ms.val.setText(f'{infer_ms:.0f} ms ({device})' if isinstance(infer_ms, (int, float)) else '-- ms')
        self.card_dev.val.setText(f'{device} · {alg_short or "模型"}')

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
