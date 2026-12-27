# -*- coding: utf-8 -*-
"""现代 SaaS 风格 PyQt6 组件库（对标 Sonner / cmdk / input-otp / NumberFlow / Embla / dnd-kit / DayPicker / Dropzone / TanStack / Floating UI）"""
import datetime
import os
import random
import re

from PyQt6.QtCore import Qt, QTimer, QObject, QPoint, QRect, QSize, QPropertyAnimation, QEasingCurve, QDate
from PyQt6.QtGui import QFont, QCursor, QColor
from PyQt6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QFrame, QProgressBar, QStackedWidget,
    QGraphicsDropShadowEffect, QApplication, QStyle
)


def px_font(size=13, bold=False, family='Microsoft YaHei UI'):
    f = QFont(family)
    f.setPixelSize(size)
    f.setBold(bold)
    return f


# ---------------- 侧边导航样式（深色控制台风） ----------------

NAV_ITEM_BASE = (
    'QPushButton { background-color: transparent; color: #cbd5e1; border: none; '
    'border-radius: 8px; text-align: left; padding: 8px 14px; font-size: 15px; font-weight: bold; }'
    'QPushButton:hover { background-color: #1e293b; color: #ffffff; }'
    'QPushButton:pressed { background-color: #334155; }'
)
NAV_ITEM_ACTIVE = (
    'QPushButton { background-color: #2563eb; color: #ffffff; border: none; '
    'border-radius: 8px; text-align: left; padding: 8px 14px; font-size: 15px; font-weight: bold; }'
    'QPushButton:hover { background-color: #1d4ed8; color: #ffffff; }'
    'QPushButton:pressed { background-color: #1e40af; }'
)


# ---------------- Sonner 风格 Toast 通知 ----------------

TOAST_THEMES = {
    'success': {'bg': '#f0fdf4', 'border': '#bbf7d0', 'accent': '#16a34a', 'icon_bg': '#dcfce7', 'icon': '✓', 'default_title': '操作成功'},
    'info':    {'bg': '#eff6ff', 'border': '#bfdbfe', 'accent': '#2563eb', 'icon_bg': '#dbeafe', 'icon': 'ℹ', 'default_title': '提示'},
    'warning': {'bg': '#fffbeb', 'border': '#fde68a', 'accent': '#d97706', 'icon_bg': '#fef3c7', 'icon': '!', 'default_title': '注意'},
    'error':   {'bg': '#fef2f2', 'border': '#fecaca', 'accent': '#dc2626', 'icon_bg': '#fee2e2', 'icon': '✕', 'default_title': '出错了'},
}


class ToastWidget(QWidget):
    def __init__(self, text, level='info', title=None, duration_ms=3600):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.level = level if level in TOAST_THEMES else 'info'
        theme = TOAST_THEMES[self.level]
        self.duration_ms = max(800, int(duration_ms))
        self.remaining_ms = self.duration_ms
        self.paused = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 10)
        outer.setSpacing(0)

        self.card = QFrame()
        self.card.setObjectName('toastCard')
        self.card.setFixedWidth(352)
        self.card.setStyleSheet(
            f'#toastCard {{ background-color: {theme["bg"]}; border: 1px solid {theme["border"]}; '
            f'border-radius: 10px; }}'
        )
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(15, 23, 42, 48))
        self.card.setGraphicsEffect(shadow)
        outer.addWidget(self.card)

        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(12, 11, 10, 10)
        card_lay.setSpacing(6)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(10)

        icon_lbl = QLabel(theme['icon'])
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setFixedSize(32, 32)
        icon_lbl.setFont(px_font(17, True))
        icon_lbl.setStyleSheet(
            f'background-color: {theme["icon_bg"]}; color: {theme["accent"]}; '
            f'border-radius: 16px; border: none;'
        )
        body_row.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        self.title_lbl = QLabel(title if title else theme['default_title'])
        self.title_lbl.setFont(px_font(13, True))
        self.title_lbl.setStyleSheet(f'color: #0f172a; border: none; background: transparent;')
        text_col.addWidget(self.title_lbl)

        self.msg_lbl = QLabel(str(text))
        self.msg_lbl.setWordWrap(True)
        self.msg_lbl.setFont(px_font(13))
        self.msg_lbl.setStyleSheet('color: #334155; border: none; background: transparent;')
        self.msg_lbl.setFixedWidth(256)
        text_col.addWidget(self.msg_lbl)
        body_row.addLayout(text_col, 1)

        close_btn = QPushButton('×')
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFont(px_font(15, True))
        close_btn.setStyleSheet(
            'QPushButton { background: transparent; border: none; color: #94a3b8; padding: 0px; }'
            'QPushButton:hover { color: #334155; background: #e2e8f0; border-radius: 12px; }'
        )
        close_btn.clicked.connect(self.close)
        body_row.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignTop)

        card_lay.addLayout(body_row)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(3)
        self.progress.setRange(0, 1000)
        self.progress.setValue(1000)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet(
            f'QProgressBar {{ border: none; background: {theme["border"]}; border-radius: 1px; }}'
            f'QProgressBar::chunk {{ background-color: {theme["accent"]}; border-radius: 1px; }}'
        )
        card_lay.addWidget(self.progress)

        self._anim = None
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        if self.paused:
            return
        self.remaining_ms -= 40
        ratio = max(0.0, min(1.0, self.remaining_ms / self.duration_ms))
        self.progress.setValue(int(ratio * 1000))
        if self.remaining_ms <= 0:
            self.timer.stop()
            self.close()

    def enterEvent(self, event):
        self.paused = True
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.paused = False
        super().leaveEvent(event)


class ToastManager(QObject):
    """右上角叠放 Toast 管理器：自动跟随窗口移动缩放、上限堆叠、offscreen 安全记录"""
    MAX_VISIBLE = 4

    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window
        self.toasts = []
        self.shown_history = []
        self.main_window.installEventFilter(self)
        self.main_window.destroyed.connect(self._on_window_destroyed)

    def eventFilter(self, obj, event):
        if obj is self.main_window:
            from PyQt6.QtCore import QEvent
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
                self.reposition()
            elif event.type() == QEvent.Type.WindowStateChange:
                if self.main_window.isMinimized():
                    for t in list(self.toasts):
                        t.hide()
                else:
                    for t in self.toasts:
                        t.show()
                    self.reposition()
        return super().eventFilter(obj, event)

    def _on_window_destroyed(self):
        for t in list(self.toasts):
            try:
                t.close()
                t.deleteLater()
            except RuntimeError:
                pass
        self.toasts = []

    def show(self, text, level='info', title=None, duration_ms=3600):
        self.shown_history.append({'text': str(text), 'level': level, 'title': title})
        plat = QApplication.instance().platformName() if QApplication.instance() else ''
        if plat == 'offscreen':
            return None
        toast = ToastWidget(text, level=level, title=title, duration_ms=duration_ms)
        self.toasts.append(toast)
        while len(self.toasts) > self.MAX_VISIBLE:
            oldest = self.toasts.pop(0)
            oldest.close()
            oldest.deleteLater()
        toast.destroyed.connect(lambda _=None, t=toast: self._drop_ref(t))
        self.reposition(animate_toast=toast)
        toast.show()
        return toast

    def _drop_ref(self, toast):
        if toast in self.toasts:
            self.toasts.remove(toast)
            self.reposition()

    def reposition(self, animate_toast=None):
        if self.main_window is None:
            return
        self.toasts = [t for t in self.toasts if t is not None]
        try:
            origin = self.main_window.mapToGlobal(QPoint(0, 0))
        except RuntimeError:
            return
        y = origin.y() + 72
        for t in self.toasts:
            t.adjustSize()
            target = QPoint(origin.x() + self.main_window.width() - t.width() - 22, y)
            y += t.height() + 10
            if t is animate_toast:
                start = QPoint(target.x() + 44, target.y())
                t.move(start)
                anim = QPropertyAnimation(t, b'pos', t)
                anim.setDuration(240)
                anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                anim.setStartValue(start)
                anim.setEndValue(target)
                anim.start()
                t._pos_anim = anim
            else:
                t.move(target)


def show_toast(widget, text, level='info', title=None, duration_ms=3600):
    win = widget.window() if widget is not None else None
    if win is None:
        return None
    mgr = getattr(win, '_toast_mgr', None)
    if mgr is None:
        mgr = ToastManager(win)
        win._toast_mgr = mgr
    return mgr.show(text, level=level, title=title, duration_ms=duration_ms)


# ---------------- cmdk 风格命令面板 ----------------

class CommandPalette(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle('快速搜索与命令面板')
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 16)
        self.panel = QFrame()
        self.panel.setObjectName('cmdkPanel')
        self.panel.setFixedWidth(580)
        self.panel.setStyleSheet(
            '#cmdkPanel { background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 12px; }'
        )
        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(32)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(15, 23, 42, 70))
        self.panel.setGraphicsEffect(shadow)
        outer.addWidget(self.panel)

        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(0)

        input_wrap = QHBoxLayout()
        input_wrap.setContentsMargins(16, 12, 16, 12)
        icon_lbl = QLabel('🔍')
        icon_lbl.setFont(px_font(16))
        icon_lbl.setStyleSheet('border: none;')
        input_wrap.addWidget(icon_lbl)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('输入功能名称、车牌号或车位号（如：车位可视化 / 湘A / B1-A-001）…')
        self.search_edit.setFont(px_font(14))
        self.search_edit.setStyleSheet(
            'QLineEdit { border: none; background: transparent; font-size: 14px; padding: 4px 0; min-height: 26px; }'
        )
        self.search_edit.textChanged.connect(self._refresh_results)
        self.search_edit.installEventFilter(self)
        input_wrap.addWidget(self.search_edit, 1)
        esc_btn = QPushButton('ESC')
        esc_btn.setFixedSize(42, 24)
        esc_btn.setFont(px_font(11, True))
        esc_btn.setStyleSheet(
            'QPushButton { background: #f1f5f9; color: #64748b; border: 1px solid #e2e8f0; border-radius: 5px; padding: 0; }'
        )
        esc_btn.clicked.connect(self.reject)
        input_wrap.addWidget(esc_btn)
        lay.addLayout(input_wrap)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet('border: none; border-top: 1px solid #e2e8f0;')
        lay.addWidget(sep)

        self.result_list = QListWidget()
        self.result_list.setFixedHeight(320)
        self.result_list.setWordWrap(True)
        self.result_list.setFont(px_font(13))
        self.result_list.setStyleSheet(
            'QListWidget { border: none; outline: none; background: #ffffff; padding: 6px; }'
            'QListWidget::item { padding: 10px 12px; border-radius: 7px; color: #1e293b; }'
            'QListWidget::item:selected { background-color: #2563eb; color: #ffffff; }'
            'QListWidget::item:hover { background-color: #eff6ff; }'
        )
        self.result_list.itemClicked.connect(lambda item: self._run_item(item))
        lay.addWidget(self.result_list)

        foot = QLabel('↑↓ 方向键选择     Enter 进入     Esc 关闭     支持搜索页面 / 车牌 / 车位号')
        foot.setFont(px_font(12))
        foot.setStyleSheet('color: #94a3b8; padding: 6px 14px 0px 14px; border: none;')
        lay.addWidget(foot)

        self._all_actions = self._build_actions()
        self._refresh_results()
        self.search_edit.setFocus()

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent
        if obj is self.search_edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                nxt = min(self.result_list.count() - 1, self.result_list.currentRow() + 1)
                if nxt >= 0:
                    self.result_list.setCurrentRow(nxt)
                return True
            if key == Qt.Key.Key_Up:
                prv = max(0, self.result_list.currentRow() - 1)
                if self.result_list.count() > 0:
                    self.result_list.setCurrentRow(prv)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.execute_current()
                return True
    # noqa: E302
        if obj is self.search_edit and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.reject()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def _build_actions(self):
        actions = []
        page_map = [
            ('车辆信息录入', '录入登记车辆、拍照或上传图片自动识别车牌', getattr(self.win, 'info_entry_page', None), 1),
            ('车牌识别系统', '摄像头实时识别、图片识别与道闸控制', getattr(self.win, 'recognition_page', None), 0),
            ('车辆信息管理', '白名单车辆查询、固定车位绑定与批量导入导出', getattr(self.win, 'data_manage_page', None), 2),
            ('车辆出入记录', '进出历史查询、按日期筛选与费用记录', getattr(self.win, 'rec_record_page', None), 3),
            ('车位可视化', '楼层分区余位看板、车位状态图与反向寻车', getattr(self.win, 'space_page', None), 7),
            ('运营统计', '今日进出车次、收入与近7日趋势统计', getattr(self.win, 'stats_page', None), 5),
            ('系统设置', '费率设置、通行策略与模拟数据清理', getattr(self.win, 'settings_page', None), 6),
        ]
        btn_map = {0: 'RecBtn', 1: 'infoEntryBtn', 2: 'dataManageBtn', 3: 'recRecordBtn',
                   5: 'stats_btn', 6: 'settings_btn', 7: 'space_btn'}
        for name, desc, _, idx in page_map:
            btn_attr = btn_map.get(idx)
            btn = getattr(self.win, btn_attr, None) or getattr(getattr(self.win, 'ui', None), btn_attr, None)
            actions.append({
                'title': f'页面跳转：{name}',
                'subtitle': desc,
                'keywords': f'{name} {desc}',
                'callback': (lambda b=btn, i=idx: (b.click() if b is not None else self.win.qls.setCurrentIndex(i))),
            })
        return actions

    def _refresh_results(self):
        q = self.search_edit.text().strip().upper()
        items = []
        if not q:
            for a in self._all_actions:
                items.append((a['title'], a['subtitle'], a['callback']))
        else:
            for a in self._all_actions:
                hay = (a['title'] + ' ' + a['keywords']).upper()
                if q in hay:
                    score = 0 if q in a['title'].upper() else 1
                    items.append((score, a['title'], a['subtitle'], a['callback']))
            items.sort(key=lambda x: x[0])
            items = [(t, s, c) for _, t, s, c in items]

            if len(q) >= 2 or any(ch.isdigit() for ch in q):
                try:
                    plates = {}
                    for r in self.win.db.list_registered():
                        p = str(r.get('plate_number') or '').upper()
                        if p and q in p:
                            plates[p] = '登记车辆'
                    for rec in self.win.db.get_open_record_map().values():
                        p = str(rec.get('plate_number') or '').upper()
                        if p and q in p:
                            plates[p] = ('登记车辆' if p in plates else '当前在场车辆')
                    for p in sorted(plates)[:8]:
                        def _jump_plate(plate=p):
                            dm_btn = getattr(self.win, 'dataManageBtn', None) or getattr(getattr(self.win, 'ui', None), 'dataManageBtn', None)
                            if dm_btn is not None:
                                dm_btn.click()
                            else:
                                self.win.qls.setCurrentIndex(2)
                            self.win.data_manage_page.lineEdit.setText(plate)
                            self.win.data_search()
                        items.append((f'车辆查询：{p}', f'{plates[p]} · 点击跳转到车辆信息管理并筛选该车牌', _jump_plate))
                except Exception:
                    pass
                try:
                    spaces = self.win.db.list_spaces()
                    matched = [s for s in spaces if q in s['space_no'].upper()][:8]
                    if not matched and q in ('车位', '空车位', '空位', '停车位'):
                        matched = [s for s in spaces if s.get('status') == 'free'][:6]
                    for sp in matched:
                        def _jump_space(sp_no=sp['space_no']):
                            if getattr(self.win, 'space_btn', None) is not None:
                                self.win.space_btn.click()
                            self.win.space_page.focus_space(sp_no)
                        status = sp['status_label']
                        items.append((f'车位定位：{sp["space_no"]}',
                                      f'{sp["zone_name"]} · 当前{status}' + (f' · 车牌 {sp["plate_number"]}' if sp.get('plate_number') else ''),
                                      _jump_space))
                except Exception:
                    pass

        self.result_list.clear()
        for title, sub, cb in items[:20]:
            it = QListWidgetItem(f'{title}\n{sub}')
            it.setData(Qt.ItemDataRole.UserRole, cb)
            it.setSizeHint(QSize(200, 56))
            self.result_list.addItem(it)
        if self.result_list.count() > 0:
            self.result_list.setCurrentRow(0)

    def _run_item(self, item):
        if item is None:
            return False
        cb = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
        if callable(cb):
            cb()
        return True

    def execute_current(self):
        return self._run_item(self.result_list.currentItem())

    def showEvent(self, event):
        super().showEvent(event)
        self.panel.adjustSize()
        self.resize(self.panel.width() + 24, self.panel.height() + 30)
        if self.win is not None:
            geo = self.win.geometry()
            x = geo.center().x() - self.width() // 2
            y = geo.top() + 100
            self.move(x, y)
        QTimer.singleShot(0, self.search_edit.setFocus)


# ---------------- input-otp 风格分段格子验证码输入 ----------------

class _OtpSlotEdit(QLineEdit):
    def __init__(self, parent_widget, idx):
        super().__init__(parent_widget)
        self.parent_widget = parent_widget
        self.idx = idx
        self.setMaxLength(1)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(44, 50)
        self.setFont(px_font(20, True))
        self.setStyleSheet(
            'QLineEdit { background-color: #ffffff; border: 1.5px solid #cbd5e1; border-radius: 8px; color: #0f172a; padding: 0px; }'
            'QLineEdit:focus { border: 2px solid #2563eb; background-color: #eff6ff; }'
        )

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Backspace and not self.text():
            if self.idx > 0:
                prev = self.parent_widget.slots[self.idx - 1]
                prev.clear()
                prev.setFocus()
                event.accept()
                return
        from PyQt6.QtGui import QKeySequence
        if event.matches(QKeySequence.StandardKey.Paste):
            clip = QApplication.clipboard().text().strip()
            if len(clip) >= 2:
                self.parent_widget.distribute(clip)
                event.accept()
                return
        super().keyPressEvent(event)


class OtpInputWidget(QWidget):
    """input-otp 等价实现：多格独立输入、自动跳下一格、Backspace 回退、整串粘贴自动分发"""

    def __init__(self, length=6, parent=None):
        super().__init__(parent)
        self.length = int(length)
        self.slots = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for i in range(self.length):
            ed = _OtpSlotEdit(self, i)
            ed.textEdited.connect(lambda txt, idx=i: self._on_edited(idx, txt))
            lay.addWidget(ed)
            self.slots.append(ed)
        lay.addStretch(1)

    def _on_edited(self, idx, txt):
        if txt and idx + 1 < self.length:
            nxt = self.slots[idx + 1]
            nxt.setFocus()
            nxt.setSelection(0, 1)

    def distribute(self, text):
        clean = re.sub(r'[^0-9A-Za-z]', '', str(text or ''))[:self.length]
        for i, ch in enumerate(clean):
            self.slots[i].setText(ch)
        focus_idx = min(len(clean), self.length - 1)
        self.slots[focus_idx].setFocus()

    def value(self):
        return ''.join(ed.text() for ed in self.slots)

    def setValue(self, text):
        for ed in self.slots:
            ed.clear()
        self.distribute(text)

    def clear(self):
        for ed in self.slots:
            ed.clear()
        if self.slots:
            self.slots[0].setFocus()


# ---------------- NumberFlow 数字滚动动画 ----------------

def animate_label_value(label, target, suffix='', decimals=0, duration_ms=380):
    """可见时从旧值平滑滚到新值；不可见或 offscreen 下直接写入最终值（保证测试同步断言通过）"""
    if label is None:
        return
    try:
        target_f = float(target)
    except (TypeError, ValueError):
        label.setText(str(target))
        return

    if decimals <= 0:
        final_text = f'{int(round(target_f))}{suffix}'
    else:
        final_text = f'{target_f:.{decimals}f}{suffix}'

    plat = QApplication.instance().platformName() if QApplication.instance() else 'offscreen'
    if not label.isVisible() or plat == 'offscreen':
        label.setText(final_text)
        return

    cur_raw = re.sub(r'[^0-9.\-]', '', label.text())
    try:
        cur_f = float(cur_raw) if cur_raw not in ('', '-', '.') else target_f
    except ValueError:
        cur_f = target_f
    if abs(cur_f - target_f) < 1e-6:
        label.setText(final_text)
        return

    old_timer = getattr(label, '_num_anim_timer', None)
    if old_timer is not None:
        try:
            old_timer.stop()
            old_timer.deleteLater()
        except RuntimeError:
            pass

    token = random.randint(1, 99999999)
    label._num_anim_token = token
    steps = max(1, int(duration_ms // 16))
    state = {'i': 0}
    timer = QTimer(label)
    label._num_anim_timer = timer

    def step():
        if getattr(label, '_num_anim_token', None) != token:
            timer.stop()
            return
        state['i'] += 1
        t = min(1.0, state['i'] / steps)
        ease = 1 - (1 - t) ** 3
        val = cur_f + (target_f - cur_f) * ease
        label.setText(f'{int(round(val))}{suffix}' if decimals <= 0 else f'{val:.{decimals}f}{suffix}')
        if state['i'] >= steps:
            label.setText(final_text)
            timer.stop()

    timer.timeout.connect(step)
    timer.start(16)


# ---------------- react-dropzone 风格文件拖拽投放 ----------------

class FileDropHandler(QObject):
    def __init__(self, target_widget, allowed_exts, on_drop_callback, tip_widget=None, tip_text='松开鼠标加载此图片（支持 jpg / png / bmp）'):
        super().__init__(target_widget)
        self.target = target_widget
        self.exts = tuple(e.lower() if str(e).startswith('.') else '.' + str(e).lower() for e in allowed_exts)
        self.callback = on_drop_callback
        self.tip_widget = tip_widget
        self.tip_text = tip_text
        self._orig_tip = None
        self._orig_style = None
        self.target.setAcceptDrops(True)
        self.target.installEventFilter(self)

    def _extract_file(self, event):
        md = event.mimeData()
        if md.hasUrls():
            for url in md.urls():
                local = url.toLocalFile()
                if local and os.path.isfile(local) and local.lower().endswith(self.exts):
                    return local
        return None

    def _set_active(self, active):
        if active:
            if self._orig_style is None:
                self._orig_style = self.target.styleSheet()
            self.target.setStyleSheet(
                (self._orig_style or '') +
                '\nQLabel { border: 2px dashed #2563eb; border-radius: 8px; background-color: #eff6ff; color: #1d4ed8; font-weight: bold; }'
            )
            if self.tip_widget is not None:
                if self._orig_tip is None:
                    self._orig_tip = self.tip_widget.text()
                self.tip_widget.setText(self.tip_text)
        else:
            if self._orig_style is not None:
                self.target.setStyleSheet(self._orig_style)
                self._orig_style = None
            if self.tip_widget is not None and self._orig_tip is not None:
                self.tip_widget.setText(self._orig_tip)
                self._orig_tip = None

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if obj is self.target:
            if event.type() == QEvent.Type.DragEnter:
                if self._extract_file(event):
                    self._set_active(True)
                    event.acceptProposedAction()
                    return True
            elif event.type() == QEvent.Type.DragLeave:
                self._set_active(False)
                return True
            elif event.type() == QEvent.Type.Drop:
                path = self._extract_file(event)
                self._set_active(False)
                if path:
                    event.acceptProposedAction()
                    self.callback(path)
                    return True
        return super().eventFilter(obj, event)


# ---------------- Floating UI 风格悬停信息浮卡 ----------------

class HoverInfoCard(QWidget):
    """跟随光标的浮层信息卡：自动检测屏幕可用边缘，右侧/底部不够时向左/上方翻转（flip）并 clamp 在屏幕内"""

    def __init__(self):
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 8)
        self.card = QFrame()
        self.card.setObjectName('hoverCard')
        self.card.setFixedWidth(276)
        self.card.setStyleSheet(
            '#hoverCard { background-color: #0f172a; border: 1px solid #334155; border-radius: 9px; }'
        )
        outer.addWidget(self.card)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(12, 10, 12, 11)
        lay.setSpacing(6)

        top = QHBoxLayout()
        self.title_lbl = QLabel()
        self.title_lbl.setFont(px_font(13, True))
        self.title_lbl.setStyleSheet('color: #ffffff; border: none;')
        top.addWidget(self.title_lbl, 1)
        self.badge_lbl = QLabel()
        self.badge_lbl.setFont(px_font(11, True))
        self.badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_lbl.setFixedHeight(22)
        top.addWidget(self.badge_lbl)
        lay.addLayout(top)

        self.fields_lbl = QLabel()
        self.fields_lbl.setFont(px_font(12))
        self.fields_lbl.setWordWrap(True)
        self.fields_lbl.setStyleSheet('color: #cbd5e1; border: none;')
        lay.addWidget(self.fields_lbl)

    def show_card(self, global_pos, title, badge_text, badge_color, lines):
        self.title_lbl.setText(str(title))
        self.badge_lbl.setText(str(badge_text))
        bg = badge_color or '#2563eb'
        self.badge_lbl.setStyleSheet(
            f'background-color: {bg}; color: #ffffff; border-radius: 5px; padding: 0 6px; border: none;'
        )
        self.fields_lbl.setText('\n'.join(str(x) for x in lines if x))
        self.adjustSize()
        self.resize(self.card.width() + 8, self.layout().sizeHint().height())

        gx, gy = global_pos.x(), global_pos.y()
        scr = QApplication.screenAt(global_pos)
        if scr is None:
            scr = QApplication.primaryScreen()
        avail = scr.availableGeometry()

        x = gx + 18
        y = gy + 16
        if x + self.width() > avail.right():
            x = gx - self.width() - 18
        if y + self.height() > avail.bottom():
            y = gy - self.height() - 16

        x = max(avail.left() + 4, min(x, avail.right() - self.width() - 4))
        y = max(avail.top() + 4, min(y, avail.bottom() - self.height() - 4))
        self.move(int(x), int(y))

        plat = QApplication.instance().platformName() if QApplication.instance() else 'offscreen'
        if plat != 'offscreen':
            self.show()

    def hide_card(self):
        if self.isVisible():
            self.hide()


# ---------------- Embla Carousel 风格品牌宣传轮播 ----------------

class PromoCarousel(QWidget):
    """用于登录窗左侧的自动轮播品牌宣传组件：QStackedWidget 多页 + 圆点胶囊指示器 + 上一页/下一页"""

    SLIDES = [
        {
            'tag': 'AI PARKING · DEEP LEARNING',
            'title': '智慧停车 · 视觉驱动',
            'desc': '基于 YOLO-OBB 旋转框检测与 LPRNet 字符识别的新一代停车场管理系统',
            'points': ['OBB 四点旋转框精准定位斜停车辆', '透视变换车牌矫正与端到端字符识别', 'PyTorch CUDA 加速实时视频流推理'],
            'grad': 'qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0f172a, stop:0.55 #1e3a8a, stop:1 #3730a3)',
        },
        {
            'tag': 'SMART PARKING GUIDANCE',
            'title': '多楼层 · 多区域车位引导',
            'desc': '电梯式楼层切换、分区余位引导屏与红绿车位状态矩阵一屏掌握全场余位',
            'points': ['地下多层与 A/B/C/D 分区灵活增删', '月租预留 / 占用 / 故障多状态可视化', '车牌反向寻车自动高亮与路线指引'],
            'grad': 'qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0f172a, stop:0.55 #115e59, stop:1 #0d9488)',
        },
        {
            'tag': 'FULL BUSINESS CLOSED LOOP',
            'title': '进出场全业务闭环',
            'desc': '从白名单核验、自动分配车位、道闸联动开闸到离场计费释放完整闭环',
            'points': ['月租固定车位绑定与防抢占保护', '未出场计费闭合与车位同步释放', '语音播报提示与历史超时数据治理'],
            'grad': 'qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0f172a, stop:0.55 #1e40af, stop:1 #2563eb)',
        },
        {
            'tag': 'MODERN INTERACTION EXPERIENCE',
            'title': '现代交互体验',
            'desc': '命令面板、右上角轻提示、拖拽识别与运营数据可视化，实训演示更出彩',
            'points': ['Ctrl+K 命令面板直达页面/车牌/车位', 'Sonner 风轻提示与悬停详情浮卡', '一键模拟进出场与实时运营统计'],
            'grad': 'qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0f172a, stop:0.55 #3730a3, stop:1 #7c3aed)',
        },
    ]

    def __init__(self, parent=None, auto_play=True):
        super().__init__(parent)
        self.setObjectName('promoRoot')
        self.setStyleSheet('#promoRoot { background-color: #0f172a; }')
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet('background: transparent;')
        self._slide_bgs = []
        for s in self.SLIDES:
            page = QWidget()
            page.setStyleSheet(f'QWidget {{ background: {s["grad"]}; }}')
            lay = QVBoxLayout(page)
            lay.setContentsMargins(36, 44, 34, 30)
            lay.setSpacing(14)
            lay.addStretch(1)

            tag = QLabel(s['tag'])
            tag.setFont(px_font(11, True))
            tag.setFixedHeight(26)
            tag.setStyleSheet(
                'background: rgba(255,255,255,0.14); color: #e0e7ff; border-radius: 13px; '
                'padding: 0 12px; font-weight: bold; border: none;'
            )
            tag.setMaximumWidth(280)
            lay.addWidget(tag)

            title = QLabel(s['title'])
            title.setFont(px_font(28, True))
            title.setStyleSheet('color: #ffffff; background: transparent; border: none;')
            lay.addWidget(title)

            desc = QLabel(s['desc'])
            desc.setWordWrap(True)
            desc.setFont(px_font(14))
            desc.setStyleSheet('color: #cbd5e1; background: transparent; border: none;')
            lay.addWidget(desc)

            lay.addSpacing(8)
            for pt in s['points']:
                row = QLabel(f'✓   {pt}')
                row.setWordWrap(True)
                row.setFont(px_font(13))
                row.setStyleSheet(
                    'color: #f8fafc; background: rgba(255,255,255,0.09); border-radius: 8px; '
                    'padding: 9px 12px; border: 1px solid rgba(255,255,255,0.14);'
                )
                lay.addWidget(row)
            lay.addStretch(2)
            self.stack.addWidget(page)
        root.addWidget(self.stack, 1)

        ctrl_bar = QWidget()
        ctrl_bar.setStyleSheet('background-color: #0b1224;')
        ctrl_bar.setFixedHeight(58)
        cb_lay = QHBoxLayout(ctrl_bar)
        cb_lay.setContentsMargins(34, 0, 28, 0)
        self.dot_btns = []
        for i in range(len(self.SLIDES)):
            b = QPushButton()
            b.setFixedHeight(8)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=i: self.go_to_slide(idx))
            cb_lay.addWidget(b)
            self.dot_btns.append(b)
        cb_lay.addStretch(1)
        self.btn_prev = QPushButton('‹')
        self.btn_next = QPushButton('›')
        for btn in (self.btn_prev, self.btn_next):
            btn.setFixedSize(34, 30)
            btn.setFont(px_font(20, True))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                'QPushButton { background: rgba(255,255,255,0.1); color: #ffffff; border: none; border-radius: 7px; padding: 0; }'
                'QPushButton:hover { background: rgba(255,255,255,0.24); }'
            )
        self.btn_prev.clicked.connect(self.prev_slide)
        self.btn_next.clicked.connect(self.next_slide)
        cb_lay.addWidget(self.btn_prev)
        cb_lay.addWidget(self.btn_next)
        root.addWidget(ctrl_bar)

        self.timer = QTimer(self)
        self.timer.setInterval(4500)
        if auto_play:
            self.timer.timeout.connect(self.next_slide)
            self.timer.start()
        self.go_to_slide(0)

    def go_to_slide(self, idx):
        n = len(self.SLIDES)
        idx = int(idx) % n
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.dot_btns):
            if i == idx:
                b.setFixedWidth(24)
                b.setStyleSheet('background: #ffffff; border-radius: 4px; border: none;')
            else:
                b.setFixedWidth(8)
                b.setStyleSheet('background: rgba(255,255,255,0.3); border-radius: 4px; border: none;')

    def next_slide(self):
        self.go_to_slide(self.stack.currentIndex() + 1)

    def prev_slide(self):
        self.go_to_slide(self.stack.currentIndex() - 1)
