# -*- coding: utf-8 -*-
"""PyQt6 + QFluentWidgets 视觉精修层
基于微软 QFluentWidgets 官方 FluentIcon 矢量图标库与 Fluent/shadcn 设计令牌：
- 侧栏导航与工具栏按钮统一使用线性矢量图标（随深浅背景自动切换白色/灰蓝色）
- 按钮分级收敛：主操作蓝底、次操作白底细描边、危险操作柔和红、警示操作琥珀色，消除彩虹按钮
- TanStack 风表格净化：关闭斑马纹，保留白底与状态色块徽章
"""
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QPushButton, QAbstractItemView
from qfluentwidgets import FluentIcon, setThemeColor, Theme, setTheme

BTN_QSS = {
    'primary': (
        'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #2563eb; color: #ffffff; border: 1px solid #2563eb; '
        'border-radius: 6px; padding: 5px 14px; font-weight: 600; font-size: 13px; }'
        'QPushButton:hover { background-color: #1d4ed8; border-color: #1d4ed8; }'
        'QPushButton:pressed { background-color: #1e40af; }'
        'QPushButton:disabled { background-color: #93c5fd; border-color: #93c5fd; color: #eff6ff; }'
    ),
    'secondary': (
        'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; '
        'border-radius: 6px; padding: 5px 12px; font-weight: 500; font-size: 13px; }'
        'QPushButton:hover { background-color: #f8fafc; border-color: #2563eb; color: #1d4ed8; }'
        'QPushButton:pressed { background-color: #eff6ff; }'
        'QPushButton:disabled { background-color: #f8fafc; color: #94a3b8; border-color: #e2e8f0; }'
    ),
    'destructive': (
        'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #fef2f2; color: #dc2626; border: 1px solid #fecaca; '
        'border-radius: 6px; padding: 5px 14px; font-weight: 600; font-size: 13px; }'
        'QPushButton:hover { background-color: #fee2e2; border-color: #f87171; }'
        'QPushButton:pressed { background-color: #fecaca; }'
        'QPushButton:disabled { background-color: #fef2f2; color: #fca5a5; border-color: #fee2e2; }'
    ),
    'warning': (
        'QPushButton { font-family: "Microsoft YaHei UI"; background-color: #fffbeb; color: #b45309; border: 1px solid #fde68a; '
        'border-radius: 6px; padding: 5px 12px; font-weight: 600; font-size: 13px; }'
        'QPushButton:hover { background-color: #fef3c7; border-color: #f59e0b; }'
        'QPushButton:disabled { background-color: #fefce8; color: #d4a373; border-color: #fde68a; }'
    ),
}

ICON_COLOR_FOR_KIND = {
    'primary': '#ffffff',
    'secondary': '#475569',
    'destructive': '#dc2626',
    'warning': '#b45309',
}

NAV_ICON_DEFS = {
    'infoEntryBtn': FluentIcon.FOLDER_ADD,
    'RecBtn': FluentIcon.CAMERA,
    'dataManageBtn': FluentIcon.CAR,
    'recRecordBtn': FluentIcon.HISTORY,
    'space_btn': FluentIcon.VIEW,
    'stats_btn': FluentIcon.PIE_SINGLE,
    'settings_btn': FluentIcon.SETTING,
}


def _clean_label(text):
    s = str(text or '').strip()
    # 去掉开头的 emoji 与装饰符号，只保留中英文/数字起始的清晰文案
    while s and not (s[0].isalnum() or '\u4e00' <= s[0] <= '\u9fff'):
        s = s[1:].lstrip()
    return s


def style_btn(btn, kind='secondary', fi=None, text=None, icon_px=16):
    if btn is None:
        return
    qss = BTN_QSS.get(kind, BTN_QSS['secondary'])
    btn.setStyleSheet(qss)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if text is not None:
        btn.setText(text)
    if fi is not None:
        color = QColor(ICON_COLOR_FOR_KIND.get(kind, '#475569'))
        btn.setIcon(fi.icon(color=color))
        btn.setIconSize(QSize(icon_px, icon_px))


def update_nav_icons(win):
    """按当前选中状态刷新侧栏 FluentIcon 图标颜色（选中白、未选浅灰蓝）"""
    active = getattr(win, '_current_nav_btn', None)
    for attr, fi in NAV_ICON_DEFS.items():
        btn = getattr(win, attr, None) or getattr(getattr(win, 'ui', None), attr, None)
        if btn is None:
            continue
        # 清理原始按钮文本中的 emoji（保留纯中文导航名）
        cleaned = _clean_label(btn.text())
        if cleaned != btn.text():
            btn.setText(cleaned)
        color = QColor('#ffffff' if btn is active else '#cbd5e1')
        btn.setIcon(fi.icon(color=color))
        btn.setIconSize(QSize(19, 19))


def apply_qt6_fluent_polish(win):
    """主窗口初始化完成后统一调用：接入 Fluent 视觉体系"""
    setTheme(Theme.LIGHT)
    setThemeColor('#2563eb')

    # 1. 侧栏导航按钮补内边距与图标间距，并挂上 FluentIcon
    from ui_modern import NAV_ITEM_BASE, NAV_ITEM_ACTIVE
    # 给导航样式加图标间距，保留 #2563eb 等颜色断言
    for b in win._nav_button_list():
        s = b.styleSheet()
        if 'spacing:' not in s:
            b.setStyleSheet(s.replace('padding: 8px 14px;', 'padding: 8px 14px; spacing: 10px;'))
    update_nav_icons(win)

    # 顶栏命令面板按钮图标化
    cmdk = getattr(win, 'cmdk_btn', None)
    if cmdk is not None:
        cmdk.setText('快速搜索 / 指令   Ctrl + K')
        cmdk.setIcon(FluentIcon.SEARCH.icon(color=QColor('#93c5fd')))
        cmdk.setIconSize(QSize(15, 15))

    # 2. 表格去斑马纹（不在 QTableWidget 上写内联 QSS，以免触发 QStyleSheetStyle 接管 item 背景/前景色）
    for table in (win.data_manage_page.tableWidget, win.rec_record_page.tableWidget):
        table.setAlternatingRowColors(False)
        table.horizontalHeader().setHighlightSections(False)
        table.setShowGrid(True)

    # 3. 车辆信息录入页
    ie = win.info_entry_page
    style_btn(getattr(ie, 'saveBtn', None), 'primary', FluentIcon.SAVE, '保存')
    style_btn(getattr(ie, 'cameraOpenBtn', None), 'secondary', FluentIcon.CAMERA, '开启摄像头')
    style_btn(getattr(ie, 'photoBtn', None), 'primary', FluentIcon.CAMERA, '拍照识别')
    style_btn(getattr(ie, 'cameraCloseBtn', None), 'secondary', FluentIcon.CANCEL, '关闭')
    pic_btn = getattr(ie, 'PicBtn', None)
    if pic_btn is not None:
        style_btn(pic_btn, 'primary', FluentIcon.FOLDER_ADD, '选择图片', icon_px=16)
        pic_btn.setToolTip('选择本地车辆图片（支持直接将图片拖入上方预览区）')
    for _b in (pic_btn, getattr(ie, 'cameraOpenBtn', None), getattr(ie, 'photoBtn', None),
               getattr(ie, 'cameraCloseBtn', None)):
        if _b is not None:
            _b.setStyleSheet(_b.styleSheet().replace('padding: 5px 14px;', 'padding: 0 10px;').replace('padding: 5px 12px;', 'padding: 0 10px;'))
            _b.setMinimumHeight(32)
            _b.setMaximumHeight(36)
    if pic_btn is not None:
        pic_btn.setMinimumWidth(112)
        pic_btn.setMaximumWidth(136)
    for _b, _mnw, _mxw in ((getattr(ie, 'cameraOpenBtn', None), 116, 136),
                           (getattr(ie, 'photoBtn', None), 108, 126),
                           (getattr(ie, 'cameraCloseBtn', None), 76, 92)):
        if _b is not None:
            _b.setMinimumWidth(_mnw)
            _b.setMaximumWidth(_mxw)

    # 4. 车牌识别页
    rp = win.recognition_page
    style_btn(getattr(rp, 'cameraOpenBtn', None), 'secondary', FluentIcon.CAMERA)
    style_btn(getattr(rp, 'cameraCloseBtn', None), 'secondary', FluentIcon.CANCEL)
    style_btn(getattr(rp, 'photoBtn', None), 'primary', FluentIcon.CAMERA)
    pic_r = getattr(rp, 'PicBtn', None)
    if pic_r is not None:
        style_btn(pic_r, 'secondary', FluentIcon.FOLDER_ADD, '', icon_px=18)
        pic_r.setMinimumWidth(42)
        pic_r.setMaximumWidth(46)
    vid_r = getattr(rp, 'VideoBtn', None)
    if vid_r is not None:
        style_btn(vid_r, 'secondary', FluentIcon.VIEW)
        vid_r.setText(_clean_label(vid_r.text()))
    style_btn(getattr(rp, 'open_gate_btn', None), 'primary', FluentIcon.ACCEPT)
    style_btn(getattr(rp, 'close_gate_btn', None), 'secondary')
    style_btn(getattr(rp, 'stop_gate_btn', None), 'warning')
    for name in ('open_gate_btn', 'close_gate_btn', 'stop_gate_btn'):
        b = getattr(rp, name, None)
        if b is not None:
            b.setMinimumWidth(88)

    # 5. 车辆管理页（收敛橙色“显示全部”等按钮）
    dm = win.data_manage_page
    style_btn(getattr(dm, 'searchBtn', None), 'primary', FluentIcon.SEARCH, '搜索')
    style_btn(getattr(dm, 'changeBtn', None), 'secondary', FluentIcon.EDIT, '编辑选中')
    style_btn(getattr(dm, 'delBtn', None), 'destructive', FluentIcon.DELETE, '删除')
    style_btn(getattr(dm, 'saveBtn', None), 'primary', FluentIcon.SAVE, '保存修改')
    style_btn(getattr(dm, 'showAllBtn', None), 'secondary', FluentIcon.SYNC, '显示全部')
    dm_row2 = getattr(win, 'dm_row2_widget', None)
    if dm_row2 is not None:
        for b in dm_row2.findChildren(QPushButton):
            style_btn(b, 'secondary')

    # 6. 出入记录页
    rc = win.rec_record_page
    style_btn(getattr(rc, 'searchBtn', None), 'primary', FluentIcon.SEARCH, '搜索')
    style_btn(getattr(rc, 'delBtn', None), 'destructive', FluentIcon.DELETE, '删除')
    style_btn(getattr(rc, 'saveBtn', None), 'primary', FluentIcon.SAVE, '保存修改')
    style_btn(getattr(rc, 'showAllBtn', None), 'secondary', FluentIcon.SYNC, '全部信息')
    style_btn(getattr(win, 'export_rec_btn', None), 'secondary', FluentIcon.DOWNLOAD, '导出CSV')
    style_btn(getattr(win, 'archive_stale_btn', None), 'warning', None, '清理超时未出场记录')
    style_btn(getattr(win, 'btn_rec_date', None), 'primary', None, '筛选')
    style_btn(getattr(win, 'btn_rec_date_reset', None), 'secondary', None, '重置')

    # 7. 车位可视化页（工具栏收敛彩虹色按钮；不动车位格状态色样式）
    sp = win.space_page
    style_btn(getattr(sp, 'btn_refresh', None), 'secondary', FluentIcon.SYNC)
    style_btn(getattr(sp, 'btn_export', None), 'secondary', FluentIcon.DOWNLOAD)
    style_btn(getattr(sp, 'btn_find_car', None), 'primary', FluentIcon.SEARCH)
    style_btn(getattr(sp, 'btn_find_free', None), 'secondary', FluentIcon.VIEW)
    style_btn(getattr(sp, 'btn_add_zone', None), 'secondary', FluentIcon.ADD)
    style_btn(getattr(sp, 'btn_sim_in', None), 'secondary', FluentIcon.CAR)
    style_btn(getattr(sp, 'btn_sim_out', None), 'secondary', FluentIcon.SYNC)
    style_btn(getattr(sp, 'btn_park', None), 'primary', FluentIcon.ACCEPT)
    style_btn(getattr(sp, 'btn_leave', None), 'secondary')
    style_btn(getattr(sp, 'btn_fault', None), 'warning')
    for b in sp.findChildren(QPushButton):
        t = b.text().strip()
        if t == '应用容量':
            style_btn(b, 'secondary')
        elif t == '删除区域':
            style_btn(b, 'destructive')
    from PyQt6.QtWidgets import QSpinBox, QLabel, QLineEdit, QComboBox
    for sb in sp.findChildren(QSpinBox):
        sb.setStyleSheet('QSpinBox { color: #1e293b; background-color: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 3px 8px; }')

    # 7.5 系统参数设置页：按钮分级与 Fluent 矢量图标
    st = getattr(win, 'settings_page', None)
    if st is not None:
        style_btn(st.btn_save, 'primary', FluentIcon.SAVE, '保存设置')
        style_btn(st.btn_reset, 'secondary', FluentIcon.SYNC, '恢复默认设置')
        style_btn(st.btn_refresh_otp, 'secondary', FluentIcon.SYNC, '换一组验证码')
        style_btn(st.btn_clean_demo, 'destructive', FluentIcon.DELETE, '授权并清理模拟演示数据')
        st.btn_save.setMinimumHeight(38)
        st.btn_reset.setMinimumHeight(38)
        st.btn_refresh_otp.setMinimumHeight(38)
        st.btn_clean_demo.setMinimumHeight(38)

    # 8. 出入记录日期框加宽，确保 yyyy-MM-dd 十位数字完整显示
    for dname in ('rec_date_start', 'rec_date_end'):
        de = getattr(win, dname, None)
        if de is not None:
            de.setFixedWidth(132)
            from ui_modern import px_font
            de.setFont(px_font(12))
            de.setStyleSheet('padding: 2px 4px;')

    # 9. 将原 Qt Designer 遗留的华文楷体控件统一替换为现代微软雅黑（保留原字号比例）
    from PyQt6.QtWidgets import QLabel as _QLabel, QLineEdit as _QLineEdit, QComboBox as _QComboBox, QCheckBox as _QCheckBox, QGroupBox as _QGroupBox
    for widget in win.findChildren((_QLabel, _QLineEdit, _QComboBox, _QCheckBox, _QGroupBox)):
        fam = widget.font().family() or ''
        if '楷' in fam or 'KaiTi' in fam.lower():
            f = widget.font()
            f.setFamily('Microsoft YaHei UI')
            f.setStyleName('Regular')
            widget.setFont(f)
