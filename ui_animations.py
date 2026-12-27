# -*- coding: utf-8 -*-
"""
全局 UI 动效引擎（PyQt6）

设计参考与开源借鉴：
1. Qt 官方 Animation Framework（QPropertyAnimation / QVariantAnimation / QEasingCurve）：
   基于真实时钟插值，掉帧也不会拖慢动画总时长。
2. QFluentWidgets 动效理念（qfluentwidgets.common.animation）：
   - EntranceTransition / FadeInOut：页面入场淡入过渡（这里用轻量透明度动画而非整页截图快照，
     避免识别页摄像头/视频流每帧抓图造成卡顿）；
   - DropShadowAnimation / BackgroundAnimationWidget：卡片悬停阴影扩散浮起、按钮背景色平滑过渡。
3. pyqtcountup / countUp.js（https://pypi.org/project/pyqtcountup/）：
   数字滚动递增（CountUp），支持起止值、小数位、千分位、前后缀与缓动曲线。
4. ECharts 入场动画理念：
   柱状图各柱带错峰延迟从底部“拔地而起”，收入折线与圆点同步爬升，柱顶数值标签后半程渐显；
   动画全程固定坐标轴范围，杜绝刻度跳动。

测试友好约定：offscreen 平台或未开启全局动效时默认同步写入最终值；
如需在测试中验证中间帧，可传 force=True 并使用 seek/setCurrentTime 精确推进。
"""
import math
import random
import re
import time

from PyQt6.QtCore import (
    QObject, QEvent, QTimer, QVariantAnimation, QPropertyAnimation,
    QEasingCurve, pyqtProperty, QPointF, Qt,
)
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication, QPushButton, QGraphicsOpacityEffect, QGraphicsDropShadowEffect,
)

import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei']
matplotlib.rcParams['axes.unicode_minus'] = False

MOTION_ENABLED = True


def set_motion_enabled(enabled):
    global MOTION_ENABLED
    MOTION_ENABLED = bool(enabled)


def is_motion_enabled():
    return bool(MOTION_ENABLED)


def is_offscreen():
    app = QApplication.instance()
    return (app.platformName() if app else 'offscreen') == 'offscreen'


def _clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def ease_out_cubic(t):
    t = _clamp(t)
    return 1.0 - (1.0 - t) ** 3


def ease_out_quart(t):
    t = _clamp(t)
    return 1.0 - (1.0 - t) ** 4


def ease_in_out_cubic(t):
    t = _clamp(t)
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def _lerp_color(c0, c1, t):
    t = _clamp(t)
    return QColor(
        int(round(c0.red() + (c1.red() - c0.red()) * t)),
        int(round(c0.green() + (c1.green() - c0.green()) * t)),
        int(round(c0.blue() + (c1.blue() - c0.blue()) * t)),
        int(round(c0.alpha() + (c1.alpha() - c0.alpha()) * t)),
    )


# ---------------------------------------------------------------------------
# 1. 数字滚动动画（CountUp）
# ---------------------------------------------------------------------------

def fmt_number(val, decimals=0, thousands=True, prefix='', suffix=''):
    try:
        v = float(val)
    except (TypeError, ValueError):
        return f'{prefix}{val}{suffix}'
    if decimals <= 0:
        s = f'{int(round(v)):,}' if thousands else f'{int(round(v))}'
    else:
        s = f'{v:,.{decimals}f}' if thousands else f'{v:.{decimals}f}'
    return f'{prefix}{s}{suffix}'


def _parse_current_number(text):
    raw = re.sub(r'[^0-9.\-]', '', text or '')
    try:
        return float(raw) if raw not in ('', '-', '.') else None
    except ValueError:
        return None


def animate_number(label, target, duration_ms=850, decimals=0, start_value=None,
                   thousands=True, prefix='', suffix='', force=False,
                   easing_curve=QEasingCurve.Type.OutQuart):
    """让 QLabel 数字从起始值平滑滚动到目标值。

    - start_value 显式传入时（例如进入页面传 0）即使 label 已有终值也会完整播放；
    - start_value 为 None 时自动解析 label 当前值做平滑过渡，值未变则不重播；
    - 带 token 防串扰：连续触发时旧动画的 finished 回调不会覆盖新动画文本。
    返回动画对象（同步落终值时返回 None）。
    """
    if label is None:
        return None
    final_text = fmt_number(target, decimals=decimals, thousands=thousands, prefix=prefix, suffix=suffix)

    can_anim = force or (is_motion_enabled() and not is_offscreen() and label.isVisible())
    if start_value is None and label.text() == final_text and not force:
        label.setText(final_text)
        return None

    start_f = float(start_value) if start_value is not None else _parse_current_number(label.text())
    if start_f is None:
        start_f = 0.0 if start_value is not None else float(target or 0)
    target_f = float(target)

    if not can_anim or abs(start_f - target_f) < 1e-6:
        label.setText(final_text)
        return None

    # 先递增 token 令旧动画回调失效，再停止旧动画
    seq = getattr(label, '_num_anim_seq', 0) + 1
    label._num_anim_seq = seq
    old_anim = getattr(label, '_num_anim_obj', None)
    if old_anim is not None:
        try:
            old_anim.stop()
        except RuntimeError:
            pass

    anim = QVariantAnimation(label)
    anim.setStartValue(float(start_f))
    anim.setEndValue(float(target_f))
    anim.setDuration(int(duration_ms))
    anim.setEasingCurve(easing_curve)

    def on_val(v):
        try:
            if getattr(label, '_num_anim_seq', 0) == seq:
                label.setText(fmt_number(float(v), decimals=decimals, thousands=thousands,
                                         prefix=prefix, suffix=suffix))
        except RuntimeError:
            pass

    def on_done():
        try:
            if getattr(label, '_num_anim_seq', 0) == seq:
                label.setText(final_text)
                label._num_anim_obj = None
        except RuntimeError:
            pass

    anim.valueChanged.connect(on_val)
    anim.finished.connect(on_done)
    label._num_anim_obj = anim
    anim.start()
    return anim


# ---------------------------------------------------------------------------
# 2. 透明度淡入 / 错峰点亮（自动清理 GraphicsEffect 不残留影响性能）
# ---------------------------------------------------------------------------

class _FadeRunner(QObject):
    """轻量淡入执行器：动画结束后彻底移除 QGraphicsOpacityEffect，恢复原生绘制路径"""

    def __init__(self, widget, duration_ms, start_opacity, delay_ms):
        super().__init__(widget)
        self.widget = widget
        self.duration_ms = duration_ms
        self.start_opacity = start_opacity
        self.seq = getattr(widget, '_fade_seq', 0) + 1
        widget._fade_seq = self.seq
        # 若上一个淡入还在跑，先让它失效并清理它的 effect
        old_runner = getattr(widget, '_fade_runner', None)
        if old_runner is not None and old_runner is not self:
            old_runner.cancel()
        widget._fade_runner = self
        if delay_ms > 0:
            QTimer.singleShot(int(delay_ms), self.start)
        else:
            self.start()

    def cancel(self):
        try:
            self.setParent(None)
        except RuntimeError:
            return
        w = self.widget
        try:
            if getattr(w, '_fade_runner', None) is self:
                w._fade_seq = getattr(w, '_fade_seq', 0) + 1
                w._fade_runner = None
                eff = w.graphicsEffect()
                if isinstance(eff, QGraphicsOpacityEffect):
                    w.setGraphicsEffect(None)
        except RuntimeError:
            pass
        self.deleteLater()

    def start(self):
        w = self.widget
        try:
            if not w.isVisible():
                w.setGraphicsEffect(None)
                self.deleteLater()
                return
            seq = self.seq
            eff = QGraphicsOpacityEffect(w)
            eff.setOpacity(float(self.start_opacity))
            w.setGraphicsEffect(eff)
            anim = QPropertyAnimation(eff, b'opacity', self)
            anim.setDuration(int(self.duration_ms))
            anim.setStartValue(float(self.start_opacity))
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)

            def cleanup():
                try:
                    if getattr(w, '_fade_seq', 0) == seq and w.graphicsEffect() is eff:
                        w.setGraphicsEffect(None)
                    if getattr(w, '_fade_runner', None) is self:
                        w._fade_runner = None
                except RuntimeError:
                    pass
                self.deleteLater()

            anim.finished.connect(cleanup)
            self._anim = anim
            anim.start()
        except RuntimeError:
            self.deleteLater()


def fade_in_widget(widget, duration_ms=260, start_opacity=0.0, delay_ms=0, force=False):
    if widget is None:
        return None
    if not (force or (is_motion_enabled() and not is_offscreen())):
        return None
    return _FadeRunner(widget, duration_ms, start_opacity, delay_ms)


def stagger_fade_cards(widgets, step_ms=65, duration_ms=280, start_opacity=0.35):
    if not (is_motion_enabled() and not is_offscreen()):
        return []
    runners = []
    for i, w in enumerate(widgets or []):
        r = fade_in_widget(w, duration_ms=duration_ms, start_opacity=start_opacity, delay_ms=i * step_ms)
        if r is not None:
            runners.append(r)
    return runners


# ---------------------------------------------------------------------------
# 3. 卡片悬停浮起（阴影扩散 + 轻微光晕，参考 QFluentWidgets DropShadowAnimation）
# ---------------------------------------------------------------------------

class _CardHoverLiftFilter(QObject):
    """卡片悬停浮起：仅在悬停期间挂载 QGraphicsDropShadowEffect，鼠标移出动画结束后卸载，
    平时不留任何离屏效果器，保证 matplotlib 动画与表格重绘满速运行。"""

    def __init__(self, widget, base_blur=6, hover_blur=28, base_dy=1, hover_dy=7, accent_color=None):
        super().__init__(widget)
        self.widget = widget
        self.base_blur = base_blur
        self.hover_blur = hover_blur
        self.base_dy = base_dy
        self.hover_dy = hover_dy
        self.base_color = QColor(15, 23, 42, 14)
        self.hover_color = QColor(37, 99, 235, 42)
        self.accent_color = accent_color
        self._seq = 0
        self._anim = None

    def eventFilter(self, obj, event):
        et = event.type()
        if is_offscreen() or not is_motion_enabled():
            return False
        if et == QEvent.Type.Enter:
            self._animate_to(self.hover_blur, self.hover_dy, self.hover_color, remove_at_end=False)
        elif et == QEvent.Type.Leave:
            self._animate_to(self.base_blur, self.base_dy, self.base_color, remove_at_end=True)
        return False

    def _animate_to(self, blur, dy, color, remove_at_end=False):
        w = self.widget
        try:
            eff = w.graphicsEffect()
            if not isinstance(eff, QGraphicsDropShadowEffect):
                eff = QGraphicsDropShadowEffect(w)
                eff.setBlurRadius(0)
                eff.setOffset(0, 0)
                eff.setColor(QColor(15, 23, 42, 0))
                w.setGraphicsEffect(eff)
        except RuntimeError:
            return
        self._seq += 1
        seq = self._seq
        anim = QVariantAnimation(w)
        anim.setDuration(200)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        b0 = float(eff.blurRadius())
        dy0 = float(eff.offset().y())
        c0 = eff.color()

        def on_val(t):
            try:
                if self._seq != seq:
                    return
                eff.setBlurRadius(max(0.0, b0 + (blur - b0) * t))
                eff.setOffset(0, int(round(dy0 + (dy - dy0) * t)))
                eff.setColor(_lerp_color(c0, color, t))
            except RuntimeError:
                pass

        def on_done():
            if self._seq != seq:
                return
            self._anim = None
            if remove_at_end:
                try:
                    if w.graphicsEffect() is eff:
                        w.setGraphicsEffect(None)
                except RuntimeError:
                    pass

        anim.valueChanged.connect(on_val)
        anim.finished.connect(on_done)
        old = self._anim
        self._anim = anim
        if old is not None:
            old.stop()
        anim.start()


def attach_hover_lift(widget, base_blur=12, hover_blur=28, base_dy=2, hover_dy=7, accent_color=None):
    if widget is None:
        return None
    f = _CardHoverLiftFilter(widget, base_blur, hover_blur, base_dy, hover_dy, accent_color)
    widget._hover_lift_filter = f
    widget.installEventFilter(f)
    return f


# ---------------------------------------------------------------------------
# 4. 全局按钮微交互（颜色平滑渐变 + 按压回弹脉冲 + 小手光标）
# ---------------------------------------------------------------------------

_TWEEN_MARK = '/*_MOTION_TWEEN_*/'


def _split_qss_rules(qss):
    """把 QSS 拆成 [(selectors_str, body_str), ...]"""
    rules = []
    for chunk in (qss or '').split('}'):
        if '{' not in chunk:
            continue
        sel, body = chunk.split('{', 1)
        sel = sel.replace(_TWEEN_MARK, '').strip()
        # 去掉注释行
        sel = re.sub(r'/\*.*?\*/', '', sel, flags=re.S).strip()
        if sel:
            rules.append((sel, body))
    return rules


def _extract_bg_from_rules(rules, mode='base'):
    for sel, body in rules:
        # 跳过带状态或伪类的规则来找基准色
        parts = [p.strip() for p in sel.split(',') if p.strip()]
        has_hover = any(':hover' in p for p in parts)
        has_other_pseudo = any(
            (':' in p) and (':hover' not in p)
            for p in parts
        )
        # 排除 ::indicator 之类的子控件样式
        is_button_sel = any(('QPushButton' in p or 'Button' in p) and '::' not in p for p in parts)
        if not is_button_sel:
            continue
        if mode == 'base' and (has_hover or has_other_pseudo):
            continue
        if mode == 'hover' and not has_hover:
            continue
        m = re.search(r'background(?:-color)?\s*:\s*([^;]+)', body, flags=re.I)
        if m:
            val = m.group(1).strip()
            c = QColor(val)
            if c.isValid():
                return c
    return None


class ButtonMotionFilter(QObject):
    """全局原生 QPushButton 动效过滤器（不破坏原有 QSS、不干预车位格与动态选中态）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._press_anims = {}

    def _can_tween_color(self, btn):
        if not isinstance(btn, QPushButton):
            return False
        if btn.isCheckable() or not btn.isEnabled():
            return False
        if btn.property('space_no'):  # 车位格颜色代表业务状态，绝不变色
            return False
        for prop in ('nav_motion_skip', 'motion_no_color', 'chip_motion_skip'):
            if btn.property(prop):
                return False
        qss = btn.styleSheet() or ''
        clean = qss if _TWEEN_MARK not in qss else getattr(btn, '_motion_clean_qss', qss)
        rules = _split_qss_rules(clean)
        base_c = _extract_bg_from_rules(rules, 'base')
        return base_c is not None

    def _safe_set_qss(self, btn, qss_text):
        btn._in_style_set = True
        try:
            btn.setStyleSheet(qss_text)
        finally:
            btn._in_style_set = False

    def _start_color_tween(self, btn, target_mode):
        # 防重入：setStyleSheet 触发的 Qt 内部同步事件不得再次进入本函数
        if getattr(btn, '_starting_tween', False) or getattr(btn, '_in_style_set', False):
            return
        btn._starting_tween = True
        try:
            raw = btn.styleSheet() or ''
            clean = getattr(btn, '_motion_clean_qss', None)
            if clean is None or _TWEEN_MARK not in raw:
                clean = raw
                btn._motion_clean_qss = clean
            rules = _split_qss_rules(clean)
            base_c = _extract_bg_from_rules(rules, 'base')
            hover_c = _extract_bg_from_rules(rules, 'hover')
            if base_c is None:
                return
            if hover_c is None:
                if base_c.lightness() < 150:
                    hover_c = base_c.darker(114)
                else:
                    hover_c = base_c.darker(105)

            cur_c = getattr(btn, '_motion_cur_color', None)
            start_c = cur_c if isinstance(cur_c, QColor) and cur_c.isValid() else base_c
            end_c = hover_c if target_mode == 'in' else base_c
            if abs(start_c.red() - end_c.red()) + abs(start_c.green() - end_c.green()) + abs(start_c.blue() - end_c.blue()) < 2:
                if target_mode == 'out':
                    self._restore_clean_qss(btn, clean)
                return

            seq = getattr(btn, '_motion_seq', 0) + 1
            btn._motion_seq = seq
            btn._motion_mode = target_mode

            old = getattr(btn, '_motion_anim', None)
            btn._motion_anim = None
            if old is not None:
                try:
                    old.stop()
                except RuntimeError:
                    pass

            anim = QVariantAnimation(btn)
            anim.setDuration(155 if target_mode == 'in' else 180)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)

            def on_val(t):
                try:
                    if getattr(btn, '_motion_seq', 0) != seq:
                        return
                    c = _lerp_color(start_c, end_c, float(t))
                    btn._motion_cur_color = c
                    self._safe_set_qss(
                        btn,
                        f'{clean}\n{_TWEEN_MARK}\n'
                        f'QPushButton {{ background-color: {c.name()}; }}\n'
                        f'QPushButton:hover {{ background-color: {c.name()}; }}\n'
                    )
                except RuntimeError:
                    pass

            def on_done():
                try:
                    if getattr(btn, '_motion_seq', 0) != seq:
                        return
                    btn._motion_anim = None
                    if target_mode == 'out':
                        # 移出渐变完成后彻底还原原始 QSS，鼠标若仍在按钮内也由 clean 的 hover 接管
                        self._restore_clean_qss(btn, clean)
                except RuntimeError:
                    pass

            anim.valueChanged.connect(on_val)
            anim.finished.connect(on_done)
            btn._motion_anim = anim
            btn._motion_cur_color = start_c
            on_val(0.0)
            anim.start()
        finally:
            btn._starting_tween = False

    def _restore_clean_qss(self, btn, clean):
        btn._motion_cur_color = None
        cur = btn.styleSheet() or ''
        if _TWEEN_MARK in cur:
            self._safe_set_qss(btn, clean)

    def _play_press_pulse(self, btn):
        if is_offscreen() or not is_motion_enabled() or not btn.isEnabled():
            return
        if btn.property('space_no') or btn.property('motion_no_press'):
            return
        # 若按钮上已有非本次脉冲的图形效果（如页面淡入中），不抢占以免冲突
        eff = btn.graphicsEffect()
        running = self._press_anims.get(btn)
        if running is not None:
            try:
                running.stop()
            except RuntimeError:
                pass
            self._press_anims.pop(btn, None)
            eff = btn.graphicsEffect()
        elif eff is not None:
            return

        eff = QGraphicsOpacityEffect(btn)
        eff.setOpacity(1.0)
        btn.setGraphicsEffect(eff)

        anim = QVariantAnimation(btn)
        anim.setDuration(190)
        # 用关键帧实现 1.0 -> 0.74 -> 1.0 的按压回弹曲线
        anim.setStartValue(1.0)
        anim.setKeyValueAt(0.34, 0.74)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def on_val(v):
            try:
                eff.setOpacity(float(v))
            except RuntimeError:
                pass

        def on_done():
            self._press_anims.pop(btn, None)
            try:
                if btn.graphicsEffect() is eff:
                    btn.setGraphicsEffect(None)
            except RuntimeError:
                pass

        anim.valueChanged.connect(on_val)
        anim.finished.connect(on_done)
        self._press_anims[btn] = anim
        anim.start()

    def eventFilter(self, obj, event):
        if isinstance(obj, QPushButton):
            if getattr(obj, '_in_style_set', False) or getattr(obj, '_starting_tween', False):
                return False
            et = event.type()
            if et == QEvent.Type.Enter:
                if obj.isEnabled():
                    obj.setCursor(Qt.CursorShape.PointingHandCursor)
                if not (is_offscreen() or not is_motion_enabled()) and self._can_tween_color(obj):
                    # 已经在朝 hover 色渐变或已停在 hover 色时忽略重复 Enter，避免重启动画
                    if getattr(obj, '_motion_mode', None) == 'in':
                        anim = getattr(obj, '_motion_anim', None)
                        if anim is not None:
                            return False
                    self._start_color_tween(obj, 'in')
            elif et == QEvent.Type.Leave:
                if not (is_offscreen() or not is_motion_enabled()):
                    # 只要当前颜色被动画接管或正在渐变，移出时平滑退回基准色
                    has_tween_qss = bool(obj.styleSheet() and _TWEEN_MARK in obj.styleSheet())
                    anim = getattr(obj, '_motion_anim', None)
                    if getattr(obj, '_motion_mode', None) == 'out' and anim is not None:
                        return False
                    if has_tween_qss or anim is not None or isinstance(getattr(obj, '_motion_cur_color', None), QColor):
                        self._start_color_tween(obj, 'out')
            elif et == QEvent.Type.MouseButtonPress:
                try:
                    if event.button() == Qt.MouseButton.LeftButton:
                        self._play_press_pulse(obj)
                except Exception:
                    pass
            elif et in (QEvent.Type.Hide, QEvent.Type.DeferredDelete):
                # 控件隐藏/销毁前若有未结束的颜色动画，立即还原 QSS 防残留
                if getattr(obj, '_motion_anim', None) is not None or (
                    obj.styleSheet() and _TWEEN_MARK in obj.styleSheet()
                ):
                    try:
                        obj._motion_seq = getattr(obj, '_motion_seq', 0) + 1
                        a = getattr(obj, '_motion_anim', None)
                        obj._motion_anim = None
                        obj._motion_mode = None
                        obj._motion_cur_color = None
                        if a is not None:
                            a.stop()
                        clean = getattr(obj, '_motion_clean_qss', obj.styleSheet())
                        clean = clean.split(_TWEEN_MARK)[0]
                        self._safe_set_qss(obj, clean)
                    except RuntimeError:
                        pass
        return False


# ---------------------------------------------------------------------------
# 5. 切页淡入过渡（监听页面 Show 事件，兼容所有 qls.setCurrentIndex 调用路径）
# ---------------------------------------------------------------------------

class PageEntranceFilter(QObject):
    def __init__(self, pages, duration_ms=250, parent=None):
        super().__init__(parent)
        self.duration_ms = duration_ms
        self._pages = list(pages)
        for p in self._pages:
            p.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and obj in self._pages:
            # 含 matplotlib 画布 / 视频预览 / 大量车位按钮的页面若挂整页 QGraphicsOpacityEffect，
            # 会触发离屏位图缓存导致画布发灰、前几帧画面冻结。这类页面走原生绘制 + 自身 KPI/图表生长动效。
            if obj.property('page_native_motion'):
                return False
            if is_motion_enabled() and not is_offscreen() and obj.isVisible():
                fade_in_widget(obj, duration_ms=self.duration_ms, start_opacity=0.0)
        return False


def install_global_motion(win):
    """在主窗口上安装全局动效：按钮微交互 + 页面切换淡入。返回句柄对象便于生命周期管理。"""
    holder = QObject(win)
    holder.setObjectName('GlobalMotionHolder')
    app = QApplication.instance()
    btn_filter = ButtonMotionFilter(app)
    if app is not None:
        app.installEventFilter(btn_filter)
        win.destroyed.connect(lambda: app.removeEventFilter(btn_filter))

    # 左侧顶部导航按钮自带选中态样式刷新，跳过悬停背景插值以免干扰选中色
    try:
        for b in win._nav_button_list():
            b.setProperty('nav_motion_skip', True)
    except Exception:
        pass

    pages = []
    qls = getattr(win, 'qls', None)
    if qls is not None:
        try:
            pages = [qls.widget(i) for i in range(qls.count()) if qls.widget(i) is not None]
        except Exception:
            pages = []
    # 含 matplotlib 画布 / 视频流 / 大规模网格页改走原生重绘 + 内部组件/KPI 动效，避免离屏缓存发灰卡帧
    for attr in ('stats_page', 'recognition_page', 'space_page'):
        page_obj = getattr(win, attr, None)
        if page_obj is not None:
            try:
                page_obj.setProperty('page_native_motion', True)
            except RuntimeError:
                pass
    page_filter = PageEntranceFilter(pages, duration_ms=250, parent=holder)
    holder.btn_filter = btn_filter
    holder.page_filter = page_filter
    return holder


# ---------------------------------------------------------------------------
# 6. matplotlib 柱状图 + 收入折线增长动画器（ECharts 入场效果风格）
# ---------------------------------------------------------------------------

class ChartGrowthAnimator(QObject):
    """驱动 FigureCanvas 的柱状图错峰生长与折线同步爬升动画。

    动画全程只更新 artist 数据（set_height / set_data / set_alpha），
    不重复 figure.clear()，不修改已固定的坐标轴上下限，因此画面稳定不闪烁、刻度不跳动。
    """

    def __init__(self, figure, canvas, title='近 7 日进出车次与费用趋势', parent=None):
        super().__init__(parent)
        self.figure = figure
        self.canvas = canvas
        self.title = title

        self.labels = []
        self.target_e = []
        self.target_x = []
        self.target_inc = []

        self._start_e = []
        self._start_x = []
        self._start_inc = []
        self._cur_e = []
        self._cur_x = []
        self._cur_inc = []

        self.ax = None
        self.ax2 = None
        self._bars_in = []
        self._bars_out = []
        self._line_inc = None
        self._texts_in = []
        self._texts_out = []
        self._built_labels = None
        self.y_max = 4.0
        self.income_ymax = 10.0

        self.is_animating = False
        self.duration_ms = 1050
        self._t0 = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._on_tick)

    # ---- 构建一次静态图形元素（只在首次或日期标签变化时重建） ----
    def _build_artists(self):
        from matplotlib.ticker import MaxNLocator, FuncFormatter

        labels = self.labels
        n = len(labels)
        x = list(range(n))
        self.width = 0.34

        self.figure.clear()
        try:
            self.figure.patch.set_facecolor('#ffffff')
        except Exception:
            pass
        ax = self.figure.add_subplot(111)
        ax.set_facecolor('#ffffff')
        ax2 = ax.twinx()

        self._bars_in = ax.bar([i - self.width / 2 for i in x], [0] * n, self.width,
                               label='进场车次', color='#3498db', edgecolor='none', zorder=3)
        self._bars_out = ax.bar([i + self.width / 2 for i in x], [0] * n, self.width,
                                label='出场车次', color='#2ecc71', edgecolor='none', zorder=3)
        self._line_inc, = ax2.plot([], [], color='#e67e22', linestyle='--', linewidth=2.2,
                                   marker='o', markersize=6, markerfacecolor='#ffffff',
                                   markeredgewidth=1.8, label='收入(元)', zorder=4)

        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=10, color='#475569')
        ax.set_ylabel('车次 (辆)', color='#475569', fontsize=10, labelpad=6)
        ax.tick_params(axis='y', labelsize=9, colors='#64748b')
        ax.yaxis.set_major_locator(MaxNLocator(integer=True, min_n_ticks=4))
        ax.grid(axis='y', linestyle='--', linewidth=0.8, alpha=0.35, color='#94a3b8')
        ax.set_axisbelow(True)

        ax2.set_ylabel('收入 (元)', color='#d97706', fontsize=10, labelpad=8)
        ax2.tick_params(axis='y', labelsize=9, colors='#d97706')
        ax2.yaxis.set_major_formatter(FuncFormatter(
            lambda v, _p: f'{v:.0f}' if abs(v - round(v)) < 1e-6 else f'{v:.1f}'
        ))

        # 去除顶部边框，现代极简风
        ax.spines['top'].set_visible(False)
        ax2.spines['top'].set_visible(False)
        for sp in ('left', 'right', 'bottom'):
            ax.spines[sp].set_color('#cbd5e1')
        ax2.spines['right'].set_color('#f5d0a9')
        ax.spines['left'].set_color('#e2e8f0')
        ax.spines['bottom'].set_color('#e2e8f0')

        ax.set_title(self.title, fontsize=13, fontweight='bold', color='#0f172a', pad=14)

        h1, l1 = ax.get_legend_handles_labels()
        h2, l2 = ax2.get_legend_handles_labels()
        ax.legend(h1 + h2, l1 + l2, loc='upper left', ncol=3, frameon=True, fontsize=9,
                  facecolor='#ffffff', edgecolor='#e2e8f0', framealpha=0.95,
                  borderpad=0.6, columnspacing=1.5, handlelength=1.8)

        # 柱顶数值标签（默认隐藏，动画后半程渐显）
        self._texts_in = []
        self._texts_out = []
        for i in range(n):
            t1 = ax.text(i - self.width / 2, 0, '', ha='center', va='bottom',
                         fontsize=9, fontweight='bold', color='#2563eb', alpha=0.0, zorder=5)
            t2 = ax.text(i + self.width / 2, 0, '', ha='center', va='bottom',
                         fontsize=9, fontweight='bold', color='#16a34a', alpha=0.0, zorder=5)
            self._texts_in.append(t1)
            self._texts_out.append(t2)

        self.ax = ax
        self.ax2 = ax2
        self._built_labels = list(labels)
        # 固定比例边距替代一次性 tight_layout：任意窗口尺寸/DPI 下标题、图例、轴刻度均完整不溢出
        self.figure.subplots_adjust(left=0.065, right=0.935, top=0.83, bottom=0.13)

    def _update_axis_limits_for_target(self):
        max_v = max(list(self.target_e) + list(self.target_x) + [1.0])
        self.y_max = float(max(4, math.ceil(max_v * 1.32)))
        max_inc = max(list(self.target_inc) + [0.0])
        # 收入全为 0 时给 10 元量程，虚线贴合底部 0 刻度（不再悬空误导）
        self.income_ymax = float(max(max_inc * 1.35, 10.0))
        self.ax.set_ylim(0, self.y_max)
        self.ax2.set_ylim(0, self.income_ymax)

    def _render_at(self, t):
        """渲染全局进度 t(0~1) 对应的一帧（纯 artist 更新，坐标轴固定不动）"""
        n = len(self.labels)
        if n == 0 or self.ax is None:
            return
        t = _clamp(t)
        stagger = 0.20  # 错峰窗口占总时长 20%：高峰柱第 1 帧立即起跑，其余波浪式依次跟上
        span = 1.0 - stagger
        # 起跑顺序按当天目标车次总量从高到低排序（相同则按日期从左到右），
        # 避免前几天为 0 时唯一有数据的最后那天被排到最后起跑，造成开场前 300ms 像静止卡住。
        order = sorted(range(n), key=lambda i: (-(self.target_e[i] + self.target_x[i]), i))
        delay_of = [0.0] * n
        for rank, idx in enumerate(order):
            delay_of[idx] = (rank / max(1, n - 1)) * stagger

        cur_e, cur_x, cur_inc = [], [], []
        for i in range(n):
            lt = _clamp((t - delay_of[i]) / span)
            e = ease_out_quart(lt)

            h_in = self._start_e[i] + (self.target_e[i] - self._start_e[i]) * e
            h_x = self._start_x[i] + (self.target_x[i] - self._start_x[i]) * e
            v_inc = self._start_inc[i] + (self.target_inc[i] - self._start_inc[i]) * e
            cur_e.append(h_in)
            cur_x.append(h_x)
            cur_inc.append(v_inc)

            self._bars_in[i].set_height(max(0.0, h_in))
            self._bars_out[i].set_height(max(0.0, h_x))

            # 柱顶数值标签：柱子长到 50% 以上开始渐显终值文本
            alpha = _clamp((lt - 0.5) / 0.5)
            self._texts_in[i].set_position((i - self.width / 2, max(0.0, h_in) + self.y_max * 0.015))
            self._texts_out[i].set_position((i + self.width / 2, max(0.0, h_x) + self.y_max * 0.015))
            self._texts_in[i].set_text(str(int(round(self.target_e[i]))) if self.target_e[i] >= 1 and alpha > 0.01 else '')
            self._texts_out[i].set_text(str(int(round(self.target_x[i]))) if self.target_x[i] >= 1 and alpha > 0.01 else '')
            self._texts_in[i].set_alpha(alpha)
            self._texts_out[i].set_alpha(alpha)

        self._line_inc.set_data(list(range(n)), cur_inc)
        self._cur_e, self._cur_x, self._cur_inc = cur_e, cur_x, cur_inc

    def play(self, labels, entries, exits, incomes, from_zero=True, duration_ms=1050, force=False):
        """播放增长动画。

        from_zero=True：从 0 拔地而起（进入页面/点击刷新数据时使用）；
        from_zero=False：从当前屏幕数值平滑过渡到新值（数据实时变化时使用，不跌回 0）。
        offscreen 或未启用动效时同步落终值。
        """
        self.labels = [str(s) for s in labels]
        self.target_e = [float(v or 0) for v in entries]
        self.target_x = [float(v or 0) for v in exits]
        self.target_inc = [float(v or 0) for v in incomes]

        need_build = (self.ax is None or self._built_labels != self.labels or len(self._bars_in) != len(self.labels))
        if need_build:
            self._timer.stop()
            self.is_animating = False
            self._build_artists()

        self._update_axis_limits_for_target()
        n = len(self.labels)

        can_anim = force or (is_motion_enabled() and not is_offscreen())
        if not can_anim or n == 0:
            self._timer.stop()
            self.is_animating = False
            self._start_e, self._start_x, self._start_inc = list(self.target_e), list(self.target_x), list(self.target_inc)
            self._render_at(1.0)
            # 精确终值文本（保证终值完全精确）
            for i in range(n):
                self._bars_in[i].set_height(self.target_e[i])
                self._bars_out[i].set_height(self.target_x[i])
            self._line_inc.set_data(list(range(n)), self.target_inc)
            self._cur_e, self._cur_x, self._cur_inc = list(self.target_e), list(self.target_x), list(self.target_inc)
            self.canvas.draw()
            return

        # 记录起点值（从 0 或当前屏幕高度）
        if from_zero:
            self._start_e = [0.0] * n
            self._start_x = [0.0] * n
            self._start_inc = [0.0] * n
        else:
            ce = self._cur_e if len(self._cur_e) == n else [0.0] * n
            cx = self._cur_x if len(self._cur_x) == n else [0.0] * n
            ci = self._cur_inc if len(self._cur_inc) == n else [0.0] * n
            self._start_e, self._start_x, self._start_inc = list(ce), list(cx), list(ci)

        self.duration_ms = int(duration_ms)
        self._render_at(0.0)
        self.canvas.draw_idle()

        self._t0 = time.monotonic()
        self.is_animating = True
        self._timer.start()

    def _on_tick(self):
        elapsed_ms = (time.monotonic() - self._t0) * 1000.0
        self.seek_ms(elapsed_ms)

    def seek_ms(self, ms):
        """推进动画到指定毫秒；到达终点后精确落终值并停止定时器（测试也可手动调用）。"""
        t = _clamp(float(ms) / max(1, self.duration_ms))
        if ms >= self.duration_ms:
            self._timer.stop()
            self.is_animating = False
            self._render_at(1.0)
            # 终值精确化，消除浮点误差
            n = len(self.labels)
            for i in range(n):
                self._bars_in[i].set_height(self.target_e[i])
                self._bars_out[i].set_height(self.target_x[i])
            self._line_inc.set_data(list(range(n)), self.target_inc)
            self._cur_e, self._cur_x, self._cur_inc = list(self.target_e), list(self.target_x), list(self.target_inc)
            self.canvas.draw_idle()
            return
        self._render_at(t)
        self.canvas.draw_idle()

    def stop(self):
        """停止动画并直接定格到最终统计值"""
        self._timer.stop()
        self.is_animating = False
        if self.ax is None or not self.labels:
            return
        self._render_at(1.0)
        self.canvas.draw_idle()

    def current_heights(self):
        """返回当前画面上的 (进场柱高度列表, 出场柱高度列表, 收入点值列表)，供测试/外部读取"""
        if self._bars_in:
            e = [b.get_height() for b in self._bars_in]
            x = [b.get_height() for b in self._bars_out]
            inc = list(self._cur_inc)
            return e, x, inc
        return [], [], []
