# -*- coding: utf-8 -*-
"""停车小助手交互组件：可拖动悬浮球 FloatingOrb + 圆角聊天面板 + 内嵌 2D 导览路线卡片"""
from PyQt6.QtCore import Qt, QObject, QPoint, QRectF, QTimer, QEvent, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QBrush, QPen
from PyQt6.QtWidgets import (
    QWidget, QFrame, QPushButton, QLabel, QLineEdit, QVBoxLayout, QHBoxLayout,
    QGridLayout, QScrollArea, QGraphicsDropShadowEffect, QSizePolicy
)
from qfluentwidgets import FluentIcon

from ui_modern import px_font, show_toast
from assistant.engine import AssistantEngine
from assistant.asr import AsrController, check_environment
from assistant.parking_map import ParkingMapCanvas


ORB_QSS = """
QPushButton {
    background-color: #2563eb;
    border: 2px solid #bfdbfe;
    border-radius: 25px;
}
QPushButton:hover { background-color: #1d4ed8; border-color: #93c5fd; }
QPushButton:pressed { background-color: #1e40af; }
"""


class FloatingOrb(QPushButton):
    """支持鼠标拖动且区分点击/拖动的圆形悬浮球"""

    orb_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(52, 52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('停车小助手（点击打开对话，按住可拖动位置）')
        self.setIcon(FluentIcon.ROBOT.icon(color=QColor('#ffffff')))
        from PyQt6.QtCore import QSize
        self.setIconSize(QSize(26, 26))
        self.setStyleSheet(ORB_QSS)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(37, 99, 235, 95))
        self.setGraphicsEffect(shadow)

        self._press_global = None
        self._orig_pos = None
        self._moved = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._orig_pos = self.pos()
            self._moved = False
            self.setDown(True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_global is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            cur = event.globalPosition().toPoint()
            delta = cur - self._press_global
            if abs(delta.x()) > 6 or abs(delta.y()) > 6:
                self._moved = True
            if self._moved and self.parent() is not None:
                np = self._orig_pos + delta
                px = max(0, min(self.parent().width() - self.width(), np.x()))
                py = max(0, min(self.parent().height() - self.height(), np.y()))
                self.move(px, py)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._press_global is not None:
            self.setDown(False)
            was_moved = self._moved
            self._press_global = None
            self._moved = False
            if not was_moved:
                self.orb_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class AssistantWidget(QObject):
    """挂接到主窗口的小助手控制器：管理悬浮球、聊天面板、语音问答与页面联动"""

    PANEL_WIDTH = 414

    def __init__(self, main_window, db=None, settings_mgr=None):
        super().__init__(main_window)
        self.main_win = main_window
        self.db = db if db is not None else main_window.db
        self.settings_mgr = settings_mgr if settings_mgr is not None else getattr(main_window, 'settings_mgr', None)
        self.engine = AssistantEngine(self.db, self.settings_mgr, last_plate_getter=self._last_recognized_plate)
        self.asr = AsrController(parent=self)
        self.voice_enabled = True

        self.orb = FloatingOrb(main_window)
        self.orb.orb_clicked.connect(self.toggle_panel)

        self.panel = self._build_panel(main_window)
        self._panel_open = False
        self._orb_dragged = False

        # 连接语音识别信号
        self.asr.state_changed.connect(self._on_asr_state)
        self.asr.partial_text.connect(self._on_asr_partial)
        self.asr.final_text.connect(self._on_asr_final)
        self.asr.error_occurred.connect(self._on_asr_error)

        main_window.installEventFilter(self)
        self._position_defaults(force=True)
        self.orb.show()
        self.orb.raise_()

        # 环境静态检测（毫秒级，不预加载模型）
        env_ok, env_info = check_environment()
        if not env_ok:
            self.asr_notice.setText(f'语音输入不可用（{env_info}），您可以直接打字提问，所有问答功能正常。')
            self.asr_notice.setVisible(True)
            self.status_pill.setText('文字模式 · 离线可用')
            self.status_pill.setStyleSheet('background-color: #fffbeb; color: #b45309; border-radius: 9px; padding: 2px 8px; font-size: 11px;')

        # 欢迎消息
        self._add_assistant_bubble_only(
            '您好！我是停车小助手（本地离线运行，数据实时查自车位数据库）。\n'
            '可以直接打字提问，或点击下方快捷问题、右侧「说话」按钮语音提问。'
        )

    def _last_recognized_plate(self):
        p = getattr(self.main_win, 'pre_lisence', '') or getattr(self.main_win, 'last_voice_plate', '')
        return str(p or '').strip().upper()

    def _build_panel(self, parent):
        panel = QFrame(parent)
        panel.setObjectName('assistantPanel')
        panel.setFixedWidth(self.PANEL_WIDTH)
        panel.setStyleSheet(
            '#assistantPanel { background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 14px; }'
        )
        shadow = QGraphicsDropShadowEffect(panel)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(15, 23, 42, 45))
        panel.setGraphicsEffect(shadow)

        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)

        # 1. 顶部标题栏
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        hdr_icon = QLabel()
        hdr_icon.setPixmap(FluentIcon.ROBOT.icon(color=QColor('#2563eb')).pixmap(20, 20))
        hdr_icon.setFixedWidth(22)
        title = QLabel('停车小助手')
        title.setFont(px_font(14, True))
        title.setStyleSheet('color: #0f172a; background: transparent;')
        self.status_pill = QLabel('本地离线可用')
        self.status_pill.setStyleSheet('background-color: #ecfdf5; color: #047857; border-radius: 9px; padding: 2px 8px; font-size: 11px;')
        self.btn_voice = QPushButton('播报开')
        self.btn_voice.setFont(px_font(11))
        self.btn_voice.setCheckable(True)
        self.btn_voice.setChecked(True)
        self.btn_voice.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_voice.setIcon(FluentIcon.VOLUME.icon(color=QColor('#2563eb')))
        self.btn_voice.setFixedHeight(28)
        self.btn_voice.setStyleSheet(
            'QPushButton { background-color: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 6px; padding: 2px 6px; }'
            'QPushButton:checked { background-color: #eff6ff; color: #1d4ed8; }'
        )
        self.btn_voice.clicked.connect(self._toggle_voice)

        btn_close = QPushButton()
        btn_close.setIcon(FluentIcon.CLOSE.icon(color=QColor('#64748b')))
        btn_close.setFixedSize(26, 26)
        btn_close.setToolTip('收起小助手')
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet('QPushButton { background: transparent; border: none; border-radius: 6px; } QPushButton:hover { background: #f1f5f9; }')
        btn_close.clicked.connect(self.hide_panel)

        hdr.addWidget(hdr_icon)
        hdr.addWidget(title)
        hdr.addWidget(self.status_pill)
        hdr.addStretch(1)
        hdr.addWidget(self.btn_voice)
        hdr.addWidget(btn_close)
        lay.addLayout(hdr)

        # 2. 语音不可用温和提示条（默认隐藏）
        self.asr_notice = QLabel('')
        self.asr_notice.setWordWrap(True)
        self.asr_notice.setStyleSheet('background-color: #fffbeb; color: #92400e; border-radius: 6px; padding: 5px 8px; font-size: 11px;')
        self.asr_notice.setVisible(False)
        lay.addWidget(self.asr_notice)

        # 3. 对话滚动区
        self.scroll = QScrollArea(panel)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet('QScrollArea { background-color: #f8fafc; border: 1px solid #f1f5f9; border-radius: 8px; }')
        self.msg_widget = QWidget()
        self.msg_widget.setStyleSheet('background-color: #f8fafc;')
        self.msg_lay = QVBoxLayout(self.msg_widget)
        self.msg_lay.setContentsMargins(8, 8, 8, 8)
        self.msg_lay.setSpacing(10)
        self.msg_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.msg_widget)
        lay.addWidget(self.scroll, 1)

        # 4. 快捷提问 chips（2x2）
        chips_grid = QGridLayout()
        chips_grid.setHorizontalSpacing(6)
        chips_grid.setVerticalSpacing(6)
        chips = [
            ('我在地下一层A区', '我在B1 A区'),
            ('剩余车位还有多少，帮我找个最近的怎么去', '就近空位+带路'),
            ('怎么去最近的空位', '最近空位路线'),
            ('B1层A区还有位置吗', 'B1 A区空位'),
        ]
        for i, (q, short) in enumerate(chips):
            b = QPushButton(short)
            b.setFont(px_font(11))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                'QPushButton { background-color: #ffffff; color: #2563eb; border: 1px solid #bfdbfe; border-radius: 12px; padding: 3px 6px; }'
                'QPushButton:hover { background-color: #eff6ff; border-color: #60a5fa; }'
            )
            b.clicked.connect(lambda checked=False, text=q: self.submit_question(text))
            chips_grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(chips_grid)

        # 5. 底部输入栏
        row = QHBoxLayout()
        row.setSpacing(6)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText('输入问题，或点「说话」语音提问…')
        self.input_edit.setFont(px_font(12))
        self.input_edit.setFixedHeight(34)
        self.input_edit.setStyleSheet('QLineEdit { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 4px 10px; color: #0f172a; } QLineEdit:focus { border-color: #2563eb; }')
        self.input_edit.returnPressed.connect(self._on_send_clicked)

        self.btn_mic = QPushButton('说话')
        self.btn_mic.setFont(px_font(11))
        self.btn_mic.setFixedSize(58, 34)
        self.btn_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mic.setStyleSheet(
            'QPushButton { background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; border-radius: 8px; padding: 0px; }'
            'QPushButton:hover { border-color: #2563eb; color: #2563eb; }'
        )
        self.btn_mic.clicked.connect(self._toggle_mic)

        self.btn_send = QPushButton('发送')
        self.btn_send.setFont(px_font(11, True))
        self.btn_send.setFixedSize(56, 34)
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setStyleSheet('QPushButton { background-color: #2563eb; color: #ffffff; border: none; border-radius: 8px; padding: 0px; } QPushButton:hover { background-color: #1d4ed8; }')
        self.btn_send.clicked.connect(self._on_send_clicked)

        row.addWidget(self.input_edit, 1)
        row.addWidget(self.btn_mic)
        row.addWidget(self.btn_send)
        lay.addLayout(row)

        panel.hide()
        return panel

    # ---------------- 展开与位置管理 ----------------

    def _position_defaults(self, force=False):
        mw = self.main_win.width()
        mh = self.main_win.height()
        panel_h = max(460, min(600, mh - 170))
        self.panel.setFixedHeight(panel_h)
        if force or not self._orb_dragged:
            ox = mw - self.orb.width() - 20
            oy = mh - self.orb.height() - 34
            self.orb.move(max(8, ox), max(8, oy))
        px = min(mw - self.panel.width() - 12, self.orb.x() + self.orb.width() - self.panel.width())
        px = max(8, px)
        py = self.orb.y() - self.panel.height() - 12
        if py < 8:
            py = max(8, self.orb.y() + self.orb.height() + 10)
        self.panel.move(px, py)

    def eventFilter(self, obj, event):
        if obj is self.main_win:
            if event.type() == QEvent.Type.Resize:
                self._position_defaults(force=False)
                if self._panel_open:
                    self._position_defaults(force=False)
            elif event.type() == QEvent.Type.Close:
                self.cleanup()
        return super().eventFilter(obj, event)

    def toggle_panel(self):
        if self._panel_open:
            self.hide_panel()
        else:
            self.show_panel()

    def show_panel(self):
        self._position_defaults(force=False)
        self._panel_open = True
        self.panel.show()
        self.panel.raise_()
        self.orb.raise_()
        self.input_edit.setFocus()

    def hide_panel(self):
        self._panel_open = False
        self.panel.hide()
        self.orb.raise_()

    def _toggle_voice(self, checked):
        self.voice_enabled = bool(checked)
        self.btn_voice.setText('播报开' if checked else '播报关')
        self.btn_voice.setIcon(FluentIcon.VOLUME.icon(color=QColor('#2563eb' if checked else '#64748b')))

    # ---------------- 消息渲染与交互 ----------------

    def _scroll_bottom(self):
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _add_assistant_bubble_only(self, text):
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setMaximumWidth(330)
        lbl.setFont(px_font(12))
        lbl.setStyleSheet('background-color: #ffffff; color: #1e293b; border: 1px solid #e2e8f0; border-radius: 10px; padding: 8px 11px;')
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(lbl)
        row.addStretch(1)
        self.msg_lay.addLayout(row)
        QTimer.singleShot(20, self._scroll_bottom)
        return lbl

    def _add_user_bubble(self, text):
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setMaximumWidth(300)
        lbl.setFont(px_font(12))
        lbl.setStyleSheet('background-color: #2563eb; color: #ffffff; border-radius: 10px; padding: 8px 11px;')
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(lbl)
        self.msg_lay.addLayout(row)
        QTimer.singleShot(20, self._scroll_bottom)

    def _add_route_map_card(self, reply):
        card = QFrame()
        card.setStyleSheet('QFrame { background-color: #ffffff; border: 1px solid #dbeafe; border-radius: 10px; }')
        lay = QVBoxLayout(card)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        canvas = ParkingMapCanvas(card)
        canvas.setFixedHeight(212)

        def _summaries_for(floor):
            zs = []
            sim_fl = getattr(reply, 'sim_full_floor', '')
            for z in self.db.get_zone_summary():
                if z.get('floor') != floor:
                    continue
                if sim_fl and sim_fl == floor:
                    z = dict(z, free_count=0, level='已满')
                zs.append(z)
            return zs

        def _btn_style(active):
            if active:
                return ('QPushButton { background-color: #2563eb; color: #ffffff; border: 1px solid #2563eb; '
                        'border-radius: 5px; padding: 4px 8px; font-weight: bold; }')
            return ('QPushButton { background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 5px; '
                    'padding: 4px 8px; color: #334155; } QPushButton:hover { border-color: #2563eb; color: #2563eb; }')

        is_cross = bool(reply.alt_route_points and reply.alt_map_floor)

        def _show_end():
            same_zone_only = bool(
                (not is_cross) and reply.start_zone_code
                and reply.start_zone_code == reply.map_highlight_zone
            )
            if same_zone_only:
                title_txt = f'就近推荐 · {reply.start_zone_code} 本区车位 {reply.target_space_no}'
            elif is_cross and reply.target_space_no:
                title_txt = f'第②步 · {reply.map_floor}层：出坡道后到车位 {reply.target_space_no}'
            elif reply.target_space_no:
                title_txt = f'{reply.map_floor} 层导览（蓝线至车位 {reply.target_space_no}）'
            else:
                title_txt = f'{reply.map_floor} 层车位分布'
            canvas.set_scene(
                reply.map_floor, _summaries_for(reply.map_floor),
                route_points=[] if same_zone_only else reply.map_route_points,
                highlight_zone=reply.map_highlight_zone,
                title=title_txt,
                space_label=reply.target_space_no if reply.target_space_no else '',
            )

        def _show_start():
            canvas.set_scene(
                reply.alt_map_floor, _summaries_for(reply.alt_map_floor),
                route_points=reply.alt_route_points,
                highlight_zone=reply.start_zone_code or '',
                title=reply.start_map_title or f'第①步 · {reply.alt_map_floor} 层：从当前位置到坡道',
                space_label='',
            )

        if is_cross:
            switch_row = QHBoxLayout()
            switch_row.setSpacing(6)
            b_first = QPushButton(f'① {reply.alt_map_floor}层：当前位置→坡道')
            b_second = QPushButton(f'② {reply.map_floor}层：出坡道→车位')
            b_first.setFont(px_font(10))
            b_second.setFont(px_font(10))
            for b in (b_first, b_second):
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setMinimumHeight(28)

            def _click_first():
                b_first.setStyleSheet(_btn_style(True))
                b_second.setStyleSheet(_btn_style(False))
                _show_start()

            def _click_second():
                b_first.setStyleSheet(_btn_style(False))
                b_second.setStyleSheet(_btn_style(True))
                _show_end()

            b_first.clicked.connect(_click_first)
            b_second.clicked.connect(_click_second)
            b_first.setStyleSheet(_btn_style(True))
            b_second.setStyleSheet(_btn_style(False))
            switch_row.addWidget(b_first, 1)
            switch_row.addWidget(b_second, 1)
            lay.addWidget(canvas)
            lay.addLayout(switch_row)
            _show_start()
        else:
            lay.addWidget(canvas)
            _show_end()

        act = reply.action or {}
        act_type = act.get('type')
        if act_type in ('goto_zone', 'focus_space', 'switch_page'):
            if act_type == 'goto_zone':
                btn_text = f'在车位可视化页查看 {act.get("floor", "")} 层 →'
            elif act_type == 'focus_space':
                if reply.target_space_no:
                    btn_text = f'在车位可视化页定位推荐车位 {act.get("space_no", "")} →'
                else:
                    btn_text = f'在车位可视化页定位车位 {act.get("space_no", "")} →'
            else:
                btn_text = f'前往「{act.get("label", "对应页面")}」→'
            go_btn = QPushButton(btn_text)
            go_btn.setFont(px_font(11, True))
            go_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            go_btn.setFixedHeight(30)
            go_btn.setStyleSheet('QPushButton { background-color: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 6px; } QPushButton:hover { background-color: #dbeafe; }')
            go_btn.clicked.connect(lambda checked=False, a=act: self.handle_action(a))
            lay.addWidget(go_btn)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 16, 0)
        row.addWidget(card)
        self.msg_lay.addLayout(row)

    def _on_send_clicked(self):
        text = self.input_edit.text().strip()
        if text:
            self.submit_question(text)

    def submit_question(self, text):
        text = str(text or '').strip()
        if not text:
            return
        self.input_edit.clear()
        self._add_user_bubble(text)
        reply = self.engine.ask(text)
        self._add_assistant_bubble_only(reply.text)
        if reply.map_floor:
            self._add_route_map_card(reply)
        QTimer.singleShot(60, self._scroll_bottom)

        if self.voice_enabled:
            self.speak_reply(reply.voice_text or reply.text)
        return reply

    def speak_reply(self, voice_text):
        ann = getattr(self.main_win, 'voice_announcer', None)
        if ann is not None and voice_text:
            try:
                if hasattr(ann, 'clear_queue'):
                    ann.clear_queue()
            except Exception:
                pass
            ann.speak(voice_text)

    def handle_action(self, action):
        mw = self.main_win
        t = action.get('type')
        try:
            if t == 'switch_page':
                pk = action.get('page_key')
                btn_map = {
                    'recognition': getattr(mw.ui, 'RecBtn', None),
                    'entry': getattr(mw.ui, 'infoEntryBtn', None),
                    'manage': getattr(mw.ui, 'dataManageBtn', None),
                    'records': getattr(mw.ui, 'recRecordBtn', None),
                    'space': getattr(mw, 'space_btn', None),
                    'stats': getattr(mw, 'stats_btn', None),
                    'settings': getattr(mw, 'settings_btn', None),
                }
                btn = btn_map.get(pk)
                self.hide_panel()
                if btn is not None:
                    btn.click()
                    show_toast(mw, f'已切换到「{action.get("label", "")}」', level='info')
            elif t in ('goto_zone', 'focus_space'):
                sp_page = getattr(mw, 'space_page', None)
                space_btn = getattr(mw, 'space_btn', None)
                self.hide_panel()
                if space_btn is not None:
                    space_btn.click()
                if t == 'focus_space' and sp_page is not None and hasattr(sp_page, 'focus_space'):
                    sp_page.focus_space(action.get('space_no', ''))
                    show_toast(mw, f'已在车位可视化图中定位车位 {action.get("space_no", "")}', level='success')
                elif sp_page is not None and hasattr(sp_page, 'select_floor'):
                    fl = action.get('floor') or ''
                    sp_page.select_floor(fl)
                    show_toast(mw, f'已切换到车位可视化页 {fl} 层', level='info')
                # 切页后等布局稳定再补一次定位滚动，确保目标车位居中可见
                if t == 'focus_space' and sp_page is not None and hasattr(sp_page, 'focus_space'):
                    sp_no = action.get('space_no', '')
                    QTimer.singleShot(100, lambda: sp_page.focus_space(sp_no))
        except Exception as e:
            show_toast(mw, f'跳转失败：{e}', level='warning')

    # ---------------- 语音识别状态回调 ----------------

    def _toggle_mic(self):
        if self.asr.is_recording:
            self.asr.stop()
        else:
            self.input_edit.clear()
            self.asr.start()

    def _on_asr_state(self, state):
        if state == 'loading_model':
            self.status_pill.setText('语音模型加载中…')
            self.status_pill.setStyleSheet('background-color: #eff6ff; color: #1d4ed8; border-radius: 9px; padding: 2px 8px; font-size: 11px;')
        elif state == 'listening':
            self.status_pill.setText('正在聆听，说完稍等即可')
            self.status_pill.setStyleSheet('background-color: #fef2f2; color: #dc2626; border-radius: 9px; padding: 2px 8px; font-size: 11px;')
            self.btn_mic.setText('停止')
            self.btn_mic.setStyleSheet('QPushButton { background-color: #fee2e2; color: #dc2626; border: 1px solid #fca5a5; border-radius: 8px; padding: 0px; }')
        elif state == 'recognizing':
            self.status_pill.setText('识别中…')
        else:
            self.status_pill.setText('本地离线可用')
            self.status_pill.setStyleSheet('background-color: #ecfdf5; color: #047857; border-radius: 9px; padding: 2px 8px; font-size: 11px;')
            self.btn_mic.setText('说话')
            self.btn_mic.setStyleSheet(
                'QPushButton { background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; border-radius: 8px; padding: 0px; }'
                'QPushButton:hover { border-color: #2563eb; color: #2563eb; }'
            )

    def _on_asr_partial(self, text):
        if self.asr.is_recording:
            self.input_edit.setText(text)

    def _on_asr_final(self, text):
        self.input_edit.clear()
        if text:
            self.submit_question(text)

    def _on_asr_error(self, message):
        self._add_assistant_bubble_only(message)

    def cleanup(self):
        try:
            self.asr.cleanup()
        except Exception:
            pass
        try:
            self.panel.hide()
            self.orb.hide()
        except Exception:
            pass
