# -*- coding: utf-8 -*-
"""统一自适应消息弹窗（基于干净的 QDialog 实现，替代原生 QMessageBox 私有布局）。

解决痛点：
- 原生 QMessageBox 继承全局样式后文字被横向切半、图标与留白比例异常
- 放开 QMessageBox 内部 SetFixedSize 约束后，其内部 QDialogButtonBox 定位错乱导致按钮不显示
- 固定正文宽度 + heightForWidth 精确行高 + 固定标签高度：任何长度文字完整显示，绝不截断
- 弹窗外框可拖动边框、右下角尺寸柄自由缩放（最小尺寸锁为内容完整所需尺寸，最大不限）
- 按钮全部为中文语义标签（确定/取消/是/否…），返回值与 QMessageBox 标准按钮枚举完全一致
"""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QMessageBox, QLabel, QPushButton, QHBoxLayout, QVBoxLayout,
    QLayout, QStyle, QSizePolicy,
)
from PyQt6.QtGui import QFont

_BTN_NORMAL_QSS = """
QPushButton {
    background-color: #eef2f6;
    color: #1f2d3d;
    border: 1px solid #b8c4d0;
    border-radius: 5px;
    padding: 4px 16px;
    font-size: 14px;
    font-weight: bold;
}
QPushButton:hover { background-color: #dcebfb; border-color: #3498db; }
QPushButton:pressed { background-color: #cde3fb; }
"""

_BTN_PRIMARY_QSS = """
QPushButton {
    background-color: #3498db;
    color: #ffffff;
    border: 1px solid #2980b9;
    border-radius: 5px;
    padding: 4px 16px;
    font-size: 14px;
    font-weight: bold;
}
QPushButton:hover { background-color: #2980b9; }
QPushButton:pressed { background-color: #2471a3; }
QPushButton:default { outline: none; }
"""

_BTN_META = [
    (QMessageBox.StandardButton.Yes, '是'), (QMessageBox.StandardButton.No, '否'), (QMessageBox.StandardButton.Ok, '确定'),
    (QMessageBox.StandardButton.Save, '保存'), (QMessageBox.StandardButton.Cancel, '取消'), (QMessageBox.StandardButton.Discard, '不保存'),
    (QMessageBox.StandardButton.Apply, '应用'), (QMessageBox.StandardButton.Retry, '重试'), (QMessageBox.StandardButton.Ignore, '忽略'),
    (QMessageBox.StandardButton.Close, '关闭'), (QMessageBox.StandardButton.Abort, '中止'), (QMessageBox.StandardButton.Help, '帮助'),
    (QMessageBox.StandardButton.Open, '打开'),
]

_ICON_MAP = {
    QMessageBox.Icon.Information: QStyle.StandardPixmap.SP_MessageBoxInformation,
    QMessageBox.Icon.Warning: QStyle.StandardPixmap.SP_MessageBoxWarning,
    QMessageBox.Icon.Critical: QStyle.StandardPixmap.SP_MessageBoxCritical,
    QMessageBox.Icon.Question: QStyle.StandardPixmap.SP_MessageBoxQuestion,
}

_originals = {}
_installed = False


class _AppMsgDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._clicked_value = int(QMessageBox.StandardButton.Ok)
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

    def _on_button(self, value):
        self._clicked_value = int(value)
        self.done(int(value))

    def reject(self):
        # Esc / 点右上角关闭时保持 _clicked_value（由外部按语义初始化为 Ok 或默认按钮）
        self.done(0)


def _build_box(parent, title, text, icon, buttons, defaultButton=QMessageBox.StandardButton.NoButton, close_value=QMessageBox.StandardButton.Ok):
    text = '' if text is None else str(text)
    box = _AppMsgDialog(parent)
    if parent is not None and parent.windowIcon() and not parent.windowIcon().isNull():
        box.setWindowIcon(parent.windowIcon())
    box.setWindowTitle(str(title or '提示'))
    box._clicked_value = int(close_value)

    outer = QVBoxLayout(box)
    outer.setContentsMargins(20, 20, 20, 16)
    outer.setSpacing(16)

    top_row = QHBoxLayout()
    top_row.setContentsMargins(0, 2, 0, 0)
    top_row.setSpacing(14)
    if icon != QMessageBox.Icon.NoIcon and icon in _ICON_MAP:
        icon_lbl = QLabel(box)
        icon_lbl.setObjectName('appMsgIconLabel')
        pm = box.style().standardIcon(_ICON_MAP[icon]).pixmap(36, 36)
        icon_lbl.setPixmap(pm)
        icon_lbl.setFixedSize(38, 40)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet('background: transparent; border: none;')
        top_row.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

    msg_lbl = QLabel(box)
    msg_lbl.setObjectName('appMsgLabel')
    f = QFont('Microsoft YaHei UI')
    f.setPixelSize(15)
    msg_lbl.setFont(f)
    msg_lbl.setTextFormat(Qt.TextFormat.PlainText)
    msg_lbl.setText(text)
    msg_lbl.setWordWrap(True)
    msg_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
    msg_lbl.setStyleSheet('color: #1f2d3d; background: transparent; border: none; padding: 0px;')
    msg_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    fm = msg_lbl.fontMetrics()
    lines = text.splitlines() or ['']
    longest_px = max((fm.horizontalAdvance(line) for line in lines), default=0)
    content_w = min(580, max(280, longest_px + 28))
    msg_lbl.setFixedWidth(content_w)
    msg_lbl.setFixedHeight(max(24, msg_lbl.heightForWidth(content_w) + 10))
    top_row.addWidget(msg_lbl, 1)
    outer.addLayout(top_row)

    btn_row = QHBoxLayout()
    btn_row.setContentsMargins(0, 0, 0, 0)
    btn_row.setSpacing(10)
    btn_row.addStretch(1)
    if defaultButton == QMessageBox.StandardButton.NoButton:
        if buttons & QMessageBox.StandardButton.Ok:
            defaultButton = QMessageBox.StandardButton.Ok
        elif buttons & QMessageBox.StandardButton.Yes:
            defaultButton = QMessageBox.StandardButton.Yes

    for val, label_text in _BTN_META:
        if int(val) & int(buttons):
            b = QPushButton(label_text, box)
            b.setMinimumSize(78, 34)
            b.setMaximumSize(180, 46)
            bf = QFont('Microsoft YaHei UI')
            bf.setPixelSize(14)
            bf.setBold(True)
            b.setFont(bf)
            is_primary = (int(val) == int(defaultButton))
            b.setDefault(is_primary)
            b.setStyleSheet(_BTN_PRIMARY_QSS if is_primary else _BTN_NORMAL_QSS)
            b.clicked.connect(lambda checked=False, v=int(val): box._on_button(v))
            btn_row.addWidget(b)
    outer.addLayout(btn_row)

    # 按内容精确自适应初始尺寸，同时允许用户任意拉大窗口（最小尺寸锁定为完整文字与按钮所需尺寸）
    box.layout().setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
    box.adjustSize()
    box.setMaximumSize(16777215, 16777215)
    box.setMinimumSize(max(360, box.minimumSizeHint().width()), max(130, box.minimumSizeHint().height()))
    box.resize(max(360, box.sizeHint().width()), max(130, box.sizeHint().height()))
    return box


def _exec_info(icon):
    def handler(parent, title, text, buttons=QMessageBox.StandardButton.Ok, defaultButton=QMessageBox.StandardButton.NoButton):
        box = _build_box(parent, title, text, icon, buttons, defaultButton=defaultButton,
                         close_value=QMessageBox.StandardButton.Ok)
        box.exec()
        return int(box._clicked_value)
    return staticmethod(handler)


def _question(parent, title, text, buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, defaultButton=QMessageBox.StandardButton.NoButton):
    eff_default = defaultButton if defaultButton != QMessageBox.StandardButton.NoButton else (
        QMessageBox.StandardButton.No if (buttons & QMessageBox.StandardButton.No) else QMessageBox.StandardButton.Yes
    )
    box = _build_box(parent, title, text, QMessageBox.Icon.Question, buttons, defaultButton=eff_default,
                     close_value=eff_default)
    box.exec()
    return int(box._clicked_value)


def install():
    """全局替换 QMessageBox 静态弹窗方法（幂等，可重复调用）"""
    global _installed
    if _installed:
        return
    _originals.update({
        'about': QMessageBox.about,
        'information': QMessageBox.information,
        'warning': QMessageBox.warning,
        'critical': QMessageBox.critical,
        'question': QMessageBox.question,
    })
    QMessageBox.about = _exec_info(QMessageBox.Icon.NoIcon)
    QMessageBox.information = _exec_info(QMessageBox.Icon.Information)
    QMessageBox.warning = _exec_info(QMessageBox.Icon.Warning)
    QMessageBox.critical = _exec_info(QMessageBox.Icon.Critical)
    QMessageBox.question = staticmethod(_question)
    _installed = True
