# -*- coding: utf-8 -*-
"""停车场道路网格图模型 + Dijkstra 最短路径 + 方位/左右转中文导航文本 + 2D 导览路线绘制控件

坐标约定（数学坐标系，便于方位与左右转计算完全无歧义）：
- x 向东（正右）增大；y 向北（正上）增大。
- 屏幕上绘制时 screen_y = oy - y * scale（上下翻转，保持地图「上北下南左西右东」）。
"""
import heapq
import math
from dataclasses import dataclass, field

from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QPainter, QPen, QBrush, QFont, QPolygonF
from PyQt6.QtWidgets import QWidget

# 标准层内节点偏移（相对于层内主入口 ENT(0,0)，单位：米）
STD_OFFSETS = {
    'ENT': (0, 0),      # 层入口通道
    'JS': (0, 40),      # 南十字口
    'JN': (0, 110),     # 北十字口
    'A': (-70, 110),    # 西北 A 区通道口
    'B': (70, 110),     # 东北 B 区通道口
    'C': (-70, 40),     # 西南 C 区通道口
    'D': (70, 40),      # 东南 D 区通道口
    'RAMP': (140, 40),  # 东侧坡道点
}

# 层内无向连接关系（边权按欧氏距离四舍五入取整，单位：米）
STD_EDGES = [
    ('ENT', 'JS'), ('JS', 'JN'), ('JN', 'A'), ('JN', 'B'),
    ('JS', 'C'), ('JS', 'D'), ('D', 'RAMP'), ('C', 'A'), ('B', 'D'),
]

RAMP_METERS = 55  # 坡道长度估计（米）

CN_NUM = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6}


def _floor_depth(floor):
    """楼层深度：地面层 F1 为 0，地下 B1 为 1、B2 为 2（数值越大越深）"""
    f = str(floor or '').strip().upper()
    if f.startswith('B') and f[1:].isdigit():
        return int(f[1:])
    if f.startswith('F') and f[1:].isdigit():
        return -int(f[1:])
    return 1


def floor_cn_desc(floor):
    f = str(floor or '').strip().upper()
    if f.startswith('B') and f[1:].isdigit():
        cn = {1: '一', 2: '二', 3: '三'}.get(int(f[1:]), f[1:])
        return f'地下{cn}层（{f}）'
    if f.startswith('F') and f[1:].isdigit():
        return f'{f} 层（地上{f[1:]}层）'
    return f'{floor} 层'


def _cardinal(p1, p2):
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    if abs(dy) >= abs(dx):
        return '北' if dy > 0 else '南'
    return '东' if dx > 0 else '西'


def _turn_direction(prev_dir, next_dir):
    vec = {'北': (0, 1), '南': (0, -1), '东': (1, 0), '西': (-1, 0)}
    dx1, dy1 = vec[prev_dir]
    dx2, dy2 = vec[next_dir]
    cross = dx1 * dy2 - dy1 * dx2
    if cross > 0:
        return '左转'
    if cross < 0:
        return '右转'
    return '直行'


@dataclass
class RouteResult:
    ok: bool
    start_floor: str = ''
    end_floor: str = ''
    end_zone_code: str = ''
    end_zone_name: str = ''
    node_ids: list = field(default_factory=list)
    points_by_floor: dict = field(default_factory=dict)  # {floor: [(x, y), ...]}
    total_meters: int = 0
    segments: list = field(default_factory=list)  # [{'type':'dir','dir':'北','dist':40,'turn':'', 'floor':'B1'}, ...]
    text: str = ''


class ParkingMapGraph:
    """根据数据库真实区域列表构建多楼层道路节点图（默认 B1/B2 各 A/B/C/D 四区，支持动态新增楼层区域）"""

    def __init__(self, zones=None):
        self.nodes = {}       # node_id -> (x, y)
        self.node_floor = {}  # node_id -> floor
        self.adj = {}         # node_id -> list[(neighbor_id, weight, kind)]
        self.zone_to_node = {}  # zone_code -> node_id
        self.floors = []
        self._build(zones or [])

    def _add_node(self, nid, x, y, floor):
        self.nodes[nid] = (float(x), float(y))
        self.node_floor[nid] = floor
        self.adj.setdefault(nid, [])

    def _add_edge(self, a, b, kind='road', weight=None):
        if weight is None:
            ax, ay = self.nodes[a]
            bx, by = self.nodes[b]
            weight = int(round(math.hypot(bx - ax, by - ay)))
        self.adj[a].append((b, weight, kind))
        self.adj[b].append((a, weight, kind))

    def _build(self, zones):
        floors = sorted({str(z.get('floor') or '').upper() for z in zones if z.get('floor')}, key=_floor_depth)
        if not floors:
            floors = ['B1', 'B2']
        self.floors = floors
        for f in floors:
            for key, (x, y) in STD_OFFSETS.items():
                self._add_node(f'{f}:{key}', x, y, f)
            for a, b in STD_EDGES:
                self._add_edge(f'{f}:{a}', f'{f}:{b}')

        # 跨层坡道连接：相邻层 RAMP 节点相连
        for i in range(len(floors) - 1):
            f1, f2 = floors[i], floors[i + 1]
            self._add_edge(f'{f1}:RAMP', f'{f2}:RAMP', kind='ramp', weight=RAMP_METERS)

        # 将数据库区域映射到通道节点（标准 A/B/C/D 直接映射，自定义区域映射到本层最近空闲通道或新建节点）
        floor_letters = {'A', 'B', 'C', 'D'}
        for z in sorted(zones, key=lambda item: item.get('sort_order', 0)):
            zc = str(z.get('code') or '').strip().upper()
            f = str(z.get('floor') or '').strip().upper()
            if not zc or f not in floors:
                continue
            parts = zc.split('-')
            suffix = parts[-1] if parts else ''
            if suffix in floor_letters:
                nid = f'{f}:{suffix}'
            else:
                # 自定义区域名：在该层外环创建一个通道口节点接入主路，保证也能生成导航
                letter_idx = len([k for k in self.zone_to_node if self.zone_to_node[k].startswith(f'{f}:')])
                angle_x = -140 if letter_idx % 2 == 0 else 210
                angle_y = 40 if (letter_idx // 2) % 2 == 0 else 110
                nid = f'{f}:ZONE_{suffix}'
                if nid not in self.nodes:
                    self._add_node(nid, angle_x, angle_y, f)
                    anchor = f'{f}:C' if angle_x < 0 else f'{f}:D'
                    self._add_edge(anchor, nid)
            self.zone_to_node[zc] = nid

    def find_node_for_zone(self, zone_code):
        zc = str(zone_code or '').strip().upper()
        if zc in self.zone_to_node:
            return self.zone_to_node[zc]
        return None

    def shortest_path(self, start_id, end_id):
        """标准 Dijkstra（heapq），返回 (node_id_list, total_meters)"""
        if start_id not in self.nodes or end_id not in self.nodes:
            return [], 0
        dist = {start_id: 0}
        prev = {}
        pq = [(0, start_id)]
        visited = set()
        while pq:
            d, u = heapq.heappop(pq)
            if u in visited:
                continue
            visited.add(u)
            if u == end_id:
                break
            for v, w, _kind in self.adj.get(u, []):
                nd = d + w
                if nd < dist.get(v, float('inf')):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(pq, (nd, v))
        if end_id not in dist:
            return [], 0
        path = [end_id]
        cur = end_id
        while cur in prev:
            cur = prev[cur]
            path.append(cur)
        path.reverse()
        return path, dist[end_id]

    def edge_kind(self, u, v):
        for nb, _w, kind in self.adj.get(u, []):
            if nb == v:
                return kind
        return 'road'

    def build_route(self, start_floor, zone_code, zone_name='', free_count=None, level='', start_zone_code='', start_label=''):
        """从起点层主入口（或指定起点区域通道）到目标区域的最短路径与中文方位导航文本"""
        zc = str(zone_code or '').strip().upper()
        end_node = self.find_node_for_zone(zc)
        if end_node is None:
            return RouteResult(ok=False, text=f'暂未在地图上找到区域 {zone_code} 的通道坐标。')
        end_floor = self.node_floor[end_node]
        start_floor = str(start_floor or self.floors[0]).strip().upper()
        if start_floor not in self.floors:
            start_floor = self.floors[0]
        szc = str(start_zone_code or '').strip().upper()
        start_node = self.find_node_for_zone(szc) if szc else None
        if start_node is None:
            start_node = f'{start_floor}:ENT'
        real_start_floor = self.node_floor.get(start_node, start_floor)
        node_ids, total_m = self.shortest_path(start_node, end_node)
        if not node_ids:
            return RouteResult(ok=False, text=f'暂时无法规划到 {zone_code} 的路线。')

        # 1) 将路径切成结构化路段（同层共线合并，跨层插入坡道段）
        segments = []
        points_by_floor = {}
        i = 0
        n = len(node_ids)
        while i < n - 1:
            u, v = node_ids[i], node_ids[i + 1]
            fu, fv = self.node_floor[u], self.node_floor[v]
            ux, uy = self.nodes[u]
            vx, vy = self.nodes[v]
            if not points_by_floor.get(fu) or points_by_floor[fu][-1] != (ux, uy):
                points_by_floor.setdefault(fu, []).append((ux, uy))
            if self.edge_kind(u, v) == 'ramp' or fu != fv:
                if not points_by_floor.get(fv) or points_by_floor[fv][-1] != (vx, vy):
                    points_by_floor.setdefault(fv, []).append((vx, vy))
                # 计算坡道距离
                step_d = int(round(math.hypot(vx - ux, vy - uy))) or RAMP_METERS
                # 坡道段记录水平行走分量 + 跨层（坡道权重记 RAMP_METERS）
                segments.append({'type': 'ramp', 'to_floor': fv, 'dist': RAMP_METERS})
                i += 1
                continue
            d = _cardinal((ux, uy), (vx, vy))
            step_dist = int(round(math.hypot(vx - ux, vy - uy)))
            # 合并同层同方向连续路段
            last = segments[-1] if segments else None
            if last is not None and last['type'] == 'dir' and last['floor'] == fu and last['dir'] == d:
                last['dist'] += step_dist
            else:
                segments.append({'type': 'dir', 'floor': fu, 'dir': d, 'dist': step_dist, 'turn': ''})
            i += 1

        # 循环内只追加了每条边的起点，最后把终点区域坐标补齐，保证蓝色路线画到终点
        last_id = node_ids[-1]
        last_f = self.node_floor[last_id]
        last_xy = self.nodes[last_id]
        if last_f in points_by_floor and points_by_floor[last_f][-1] != last_xy:
            points_by_floor[last_f].append(last_xy)
        elif last_f not in points_by_floor:
            points_by_floor[last_f] = [last_xy]

        # 计算每一段相对前一段的左右转（跨层坡道后重新计方向，不与上一层朝向比较）
        prev_dir = None
        after_ramp = False
        for seg in segments:
            if seg['type'] == 'ramp':
                prev_dir = None
                after_ramp = True
            elif seg['type'] == 'dir':
                if prev_dir is not None:
                    t = _turn_direction(prev_dir, seg['dir'])
                    seg['turn'] = '' if t == '直行' else t
                if after_ramp:
                    seg['after_ramp'] = True
                    after_ramp = False
                prev_dir = seg['dir']

        text = self._render_text(
            segments, real_start_floor, end_floor, zc, zone_name, free_count, level, start_label=start_label
        )
        return RouteResult(
            ok=True, start_floor=real_start_floor, end_floor=end_floor,
            end_zone_code=zc, end_zone_name=zone_name or zc,
            node_ids=node_ids, points_by_floor=points_by_floor,
            total_meters=total_m, segments=segments, text=text,
        )

    @staticmethod
    def _render_text(segments, start_floor, end_floor, zc, zone_name, free_count, level, start_label=''):
        if start_label:
            parts = [f'您当前在 {start_label} 附近。']
        else:
            parts = [f'您当前在 {start_floor} 层主入口通道。']
        for idx, seg in enumerate(segments):
            if seg['type'] == 'ramp':
                # 坡道方向：深度增大为下行，减小为上行
                before_floor = None
                for prev in reversed(segments[:idx]):
                    if prev['type'] == 'dir':
                        before_floor = prev['floor']
                        break
                before_floor = before_floor or start_floor
                act = '下行' if _floor_depth(seg['to_floor']) > _floor_depth(before_floor) else '上行'
                parts.append(f'随后通过坡道{act}至 {seg["to_floor"]} 层（坡道约 {seg["dist"]} 米）')
            else:
                d = seg['dir']
                dist = seg['dist']
                if seg.get('after_ramp'):
                    parts.append(f'出坡道后请向{d}行驶约 {dist} 米')
                elif idx == 0:
                    parts.append(f'请向{d}直行约 {dist} 米')
                elif seg.get('turn'):
                    parts.append(f'在路口{seg["turn"]}（向{d}）行驶约 {dist} 米')
                else:
                    parts.append(f'继续向{d}行驶约 {dist} 米')

        joiner = '，'
        body = joiner.join(parts[1:]) if len(parts) > 1 else ''
        target_name = zone_name or f'{zc} 停车区'
        tail = f'即可到达 {target_name}。'
        if free_count is not None:
            tail += f'该区域目前剩余 {free_count} 个空闲车位'
            if level:
                tail += f'，车位{level}'
            tail += '。'
        return parts[0] + body + tail


# ---------------- 2D 导览与路线高亮绘制控件 ----------------

_ZONE_POS = {
    'A': (-96, 110), 'B': (96, 110),
    'C': (-96, 40),  'D': (96, 40),
}


class ParkingMapCanvas(QWidget):
    """浅色现代风 2D 停车场导览图：道路网格 + 各区域剩余车位状态色块 + 导航路线箭头高亮"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.floor = 'B1'
        self.zones = []             # 当前层的 zone summary 列表
        self.route_points = []      # [(x, y), ...]
        self.highlight_zone = ''    # 高亮的区域 code（如 B1-A）
        self.map_title = ''
        self.space_label = ''

    def set_scene(self, floor, zone_summaries=None, route_points=None, highlight_zone='', title='', space_label=''):
        self.floor = str(floor or 'B1')
        self.zones = [dict(z) for z in (zone_summaries or [])]
        self.route_points = [(float(x), float(y)) for x, y in (route_points or [])]
        self.highlight_zone = str(highlight_zone or '').upper()
        self.map_title = title or f'{self.floor} 层导览图'
        self.space_label = str(space_label or '')
        self.update()

    def _mapper(self, w, h):
        # 逻辑视野：x ∈ [-150, 175]，y ∈ [-15, 155]，逻辑中心 (12.5, 70)
        span_x, span_y = 325.0, 170.0
        s = min((w - 36) / span_x, (h - 44) / span_y)
        cx, cy = 12.5, 70.0
        ox = w / 2.0 - cx * s
        oy = h / 2.0 + cy * s + 8.0

        def to_px(pt):
            return QPointF(ox + pt[0] * s, oy - pt[1] * s)

        return to_px, s

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        painter.setPen(QPen(QColor('#e2e8f0'), 1))
        painter.setBrush(QColor('#ffffff'))
        painter.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 10, 10)

        to_px, s = self._mapper(w, h)

        # 标题
        painter.setPen(QColor('#0f172a'))
        painter.setFont(QFont('Microsoft YaHei UI', 9, QFont.Weight.Bold))
        painter.drawText(QRectF(12, 6, w - 24, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.map_title)

        road_pen = QPen(QColor('#e2e8f0'), max(6, int(14 * s)))
        road_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(road_pen)
        # 画道路（按该层标准网格节点绘制）
        for a, b in STD_EDGES:
            p1, p2 = to_px(STD_OFFSETS[a]), to_px(STD_OFFSETS[b])
            painter.drawLine(p1, p2)
        # 道路中心虚线
        dash_pen = QPen(QColor('#ffffff'), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(dash_pen)
        for a, b in STD_EDGES:
            painter.drawLine(to_px(STD_OFFSETS[a]), to_px(STD_OFFSETS[b]))

        # 1) 先绘制蓝色导航路线与行进方向箭头（画在道路上，末端由区域色块自然收口）
        if len(self.route_points) >= 2:
            pts = [to_px(p) for p in self.route_points]
            glow_pen = QPen(QColor(37, 99, 235, 55), 11)
            glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            glow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(glow_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for i in range(len(pts) - 1):
                painter.drawLine(pts[i], pts[i + 1])

            line_pen = QPen(QColor('#2563eb'), 3.5)
            line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            line_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(line_pen)
            for i in range(len(pts) - 1):
                painter.drawLine(pts[i], pts[i + 1])

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#1d4ed8'))
            for i in range(len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                dx, dy = b.x() - a.x(), b.y() - a.y()
                seg_len = math.hypot(dx, dy)
                if seg_len < 12:
                    continue
                mx, my = (a.x() + b.x()) / 2, (a.y() + b.y()) / 2
                ux, uy = dx / seg_len, dy / seg_len
                nx, ny = -uy, ux
                tip = QPointF(mx + ux * 5, my + uy * 5)
                left = QPointF(mx - ux * 3 + nx * 4.5, my - uy * 3 + ny * 4.5)
                right = QPointF(mx - ux * 3 - nx * 4.5, my - uy * 3 - ny * 4.5)
                painter.drawPolygon(QPolygonF([tip, left, right]))

        # 2) 再绘制区域色块卡片（盖在路线末端之上，避免线条压住文字）
        zmap = {str(z.get('code', '')).upper(): z for z in self.zones}
        painter.setFont(QFont('Microsoft YaHei UI', 9, QFont.Weight.Bold))
        zone_rects = {}
        for letter in ('A', 'B', 'C', 'D'):
            zc = f'{self.floor}-{letter}'
            z = zmap.get(zc)
            center = _ZONE_POS[letter]
            rect_w = max(56.0, 46.0 * s)
            rect_h = max(34.0, 34.0 * s)
            cpx = to_px(center)
            rect = QRectF(cpx.x() - rect_w / 2, cpx.y() - rect_h / 2, rect_w, rect_h)
            zone_rects[letter] = rect
            free = int(z.get('free_count', 50)) if z else 50
            lvl = z.get('level', '充足') if z else '充足'
            if lvl == '已满':
                bg, bd = '#fee2e2', '#f87171'
            elif lvl == '紧张':
                bg, bd = '#fef3c7', '#fbbf24'
            else:
                bg, bd = '#dcfce7', '#4ade80'
            is_hl = (zc == self.highlight_zone)
            if is_hl:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor('#2563eb'), 3))
                painter.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 8, 8)
            painter.setBrush(QColor(bg))
            painter.setPen(QPen(QColor(bd), 1.5))
            painter.drawRoundedRect(rect, 6, 6)
            painter.setPen(QColor('#1e293b'))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, f'{letter}区 剩{free}')

        # 入口与坡道标记
        ent_p = to_px(STD_OFFSETS['ENT'])
        painter.setBrush(QColor('#2563eb'))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(ent_p, 5, 5)
        painter.setPen(QColor('#475569'))
        painter.setFont(QFont('Microsoft YaHei UI', 8))
        painter.drawText(QRectF(ent_p.x() - 30, ent_p.y() + 6, 60, 18), Qt.AlignmentFlag.AlignCenter, '主入口')

        ramp_p = to_px(STD_OFFSETS['RAMP'])
        painter.setBrush(QColor('#64748b'))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRect(QRectF(ramp_p.x() - 4, ramp_p.y() - 4, 8, 8))
        painter.setPen(QColor('#475569'))
        painter.setFont(QFont('Microsoft YaHei UI', 8))
        painter.drawText(QRectF(ramp_p.x() - 30, ramp_p.y() + 6, 60, 18), Qt.AlignmentFlag.AlignCenter, '坡道')

        # 3) 最后画「起」「终」标记：若端点位于色块内，沿射线方向偏移到色块外侧，绝不遮挡文字
        if len(self.route_points) >= 2:
            pts = [to_px(p) for p in self.route_points]

            def _edge_point(pt_inner, pt_outer):
                for r in zone_rects.values():
                    if r.adjusted(-4, -4, 4, 4).contains(pt_inner):
                        dx, dy = pt_outer.x() - pt_inner.x(), pt_outer.y() - pt_inner.y()
                        ln = math.hypot(dx, dy) or 1.0
                        ux, uy = dx / ln, dy / ln
                        t = min((r.width() / 2) / max(abs(ux), 1e-6), (r.height() / 2) / max(abs(uy), 1e-6))
                        return QPointF(pt_inner.x() + ux * (t + 10), pt_inner.y() + uy * (t + 10))
                return pt_inner

            start_pos = _edge_point(pts[0], pts[1])
            end_pos = _edge_point(pts[-1], pts[-2])

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#2563eb'))
            painter.drawEllipse(start_pos, 8, 8)
            painter.setPen(QColor('#ffffff'))
            painter.setFont(QFont('Microsoft YaHei UI', 7, QFont.Weight.Bold))
            painter.drawText(QRectF(start_pos.x() - 8, start_pos.y() - 8, 16, 16), Qt.AlignmentFlag.AlignCenter, '起')

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#ef4444'))
            painter.drawEllipse(end_pos, 9, 9)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(QRectF(end_pos.x() - 9, end_pos.y() - 9, 18, 18), Qt.AlignmentFlag.AlignCenter, '终')

        # 4) 绘制推荐具体车位编号标签：有路线时连虚线指向「终」；无路线（同区）时挂在高亮区上方
        if self.space_label:
            lbl = f'车位 {self.space_label}'
            painter.setFont(QFont('Microsoft YaHei UI', 8, QFont.Weight.Bold))
            lw = max(82.0, painter.fontMetrics().horizontalAdvance(lbl) + 18.0)
            lh = 22.0

            if len(self.route_points) >= 2:
                # 锚点取终点红点 end_pos（若存在），否则取折线末点
                anchor = end_pos
                lx = anchor.x() + 14.0
                ly = anchor.y() - lh - 14.0
                box = QRectF(lx, ly, lw, lh)
                for r in zone_rects.values():
                    if r.adjusted(-4, -4, 4, 4).intersects(box):
                        ly = r.top() - lh - 10.0
                        box.moveTop(ly)
                        break
                if box.right() > w - 10:
                    lx = anchor.x() - lw - 14.0
                    box.moveLeft(max(10.0, lx))
                if box.left() < 10:
                    box.moveLeft(10.0)
                if box.top() < 30:
                    box.moveTop(min(h - lh - 10, anchor.y() + 16.0))
                # 细虚线连接标签与终点圆点，明确指向关系
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor('#2563eb'), 1.3, Qt.PenStyle.DashLine))
                target_line_pt = QPointF(box.center().x(), box.top() if box.top() > anchor.y() else box.bottom())
                if box.top() < anchor.y():
                    target_line_pt = QPointF(min(max(anchor.x(), box.left() + 8), box.right() - 8), box.bottom())
                else:
                    target_line_pt = QPointF(min(max(anchor.x(), box.left() + 8), box.right() - 8), box.top())
                painter.drawLine(target_line_pt, QPointF(anchor.x(), anchor.y()))
                painter.setBrush(QColor('#ffffff'))
                painter.setPen(QPen(QColor('#2563eb'), 1.5))
                painter.drawRoundedRect(box, 6, 6)
                painter.setPen(QColor('#1d4ed8'))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, lbl)
            else:
                hl_letter = str(self.highlight_zone or '').split('-')[-1].upper()
                r = zone_rects.get(hl_letter)
                if r is not None:
                    lx = r.center().x() - lw / 2.0
                    lx = min(max(10.0, lx), w - lw - 10.0)
                    above = (r.top() - 20.0 - 5.0) >= 30.0
                    lh_s = 20.0
                    ly = (r.top() - lh_s - 5.0) if above else (r.bottom() + 6.0)
                    box = QRectF(lx, ly, lw, lh_s)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor('#2563eb'), 1.3, Qt.PenStyle.DashLine))
                    painter.drawLine(QPointF(box.center().x(), box.bottom() if above else box.top()),
                                     QPointF(box.center().x(), r.top() if above else r.bottom()))
                    painter.setBrush(QColor('#ffffff'))
                    painter.setPen(QPen(QColor('#2563eb'), 1.5))
                    painter.drawRoundedRect(box, 6, 6)
                    painter.setPen(QColor('#1d4ed8'))
                    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, lbl)
