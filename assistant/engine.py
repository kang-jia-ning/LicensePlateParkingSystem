# -*- coding: utf-8 -*-
"""停车小助手问答大脑：所有空位/营收/费用数字均实时查自数据库，路线由 Dijkstra 实时规划，零幻觉"""
from dataclasses import dataclass, field

from settings import calculate_parking_fee
from assistant.parking_map import ParkingMapGraph
from assistant.intents import classify_intent, extract_plate, PAGE_GUIDES


@dataclass
class AssistantReply:
    text: str
    intent: str = ''
    voice_text: str = ''
    map_floor: str = ''
    map_highlight_zone: str = ''
    map_route_points: list = field(default_factory=list)
    route: object = None
    alt_route_points: list = field(default_factory=list)
    alt_map_floor: str = ''
    action: dict = None


def _brief_for_voice(text, max_len=140):
    """将回复文字精简为适合语音播报的版本（去掉括号注释与换行，避免念两遍代号）"""
    import re
    v = re.sub(r'（[^）]*）', '', text)
    v = v.replace('\n', '，')
    v = re.sub(r'[ \t]+', ' ', v).strip('， ')
    if len(v) > max_len:
        # 尽量在句号或分号处截断，保证播报完整通顺
        cut = max(v.rfind('。', 0, max_len), v.rfind('；', 0, max_len))
        v = v[:cut + 1] if cut > 20 else v[:max_len] + '。'
    return v


class AssistantEngine:
    def __init__(self, db, settings_mgr=None, last_plate_getter=None):
        self.db = db
        self.settings_mgr = settings_mgr
        self.last_plate_getter = last_plate_getter
        self._graph = None
        self._zones_signature = None
        self._last_plate = ''

    def _get_zones(self):
        return self.db.list_zones()

    def _get_graph(self, zones):
        sig = tuple((z.get('code'), z.get('floor'), z.get('sort_order', 0)) for z in zones)
        if self._graph is None or sig != self._zones_signature:
            self._graph = ParkingMapGraph(zones)
            self._zones_signature = sig
        return self._graph

    def _settings_dict(self):
        if self.settings_mgr is None:
            return {}
        return getattr(self.settings_mgr, 'settings', self.settings_mgr) if isinstance(self.settings_mgr, dict) or hasattr(self.settings_mgr, 'settings') else {}

    def _nearest_free_zone(self, graph, summaries, start_floor):
        """从主入口出发按真实路网距离选最近的非满空位区域（优先充足，再考虑紧张但有空位的）"""
        candidates = [z for z in summaries if int(z.get('free_count', 0)) > 0]
        if not candidates:
            return None
        start_node = f'{start_floor}:ENT'
        scored = []
        for z in candidates:
            target_node = graph.find_node_for_zone(z['code'])
            if not target_node:
                continue
            _path, dist_m = graph.shortest_path(start_node, target_node)
            level_rank = 0 if z.get('level') == '充足' else 1
            scored.append((level_rank, dist_m, -int(z.get('free_count', 0)), z))
        if not scored:
            return None
        scored.sort(key=lambda t: (t[0], t[1], t[2]))
        return scored[0][3]

    def ask(self, text):
        s = str(text or '').strip()
        if not s:
            return AssistantReply(text='请输入您想咨询的问题，例如：现在还有哪些空位？', intent='empty')
        zones_list = self._get_zones()
        summaries = self.db.get_zone_summary()
        sum_map = {str(z['code']).upper(): z for z in summaries}
        known_codes = [z.get('code', '').upper() for z in zones_list]
        graph = self._get_graph(zones_list)
        intent, slots = classify_intent(s, known_codes)

        reply = self._dispatch(intent, slots, s, graph, summaries, sum_map)
        reply.intent = intent
        if not reply.voice_text:
            reply.voice_text = _brief_for_voice(reply.text)
        return reply

    def _dispatch(self, intent, slots, raw_text, graph, summaries, sum_map):
        if intent == 'free_total':
            return self._answer_free_total(graph, summaries, sum_map)
        if intent == 'zone_free':
            return self._answer_zone_free(slots['zone_code'], summaries, sum_map, intent_note='')
        if intent == 'tight_zones':
            return self._answer_tight(slots.get('zone_code', ''), summaries, sum_map)
        if intent == 'navigate':
            return self._answer_navigate(slots, graph, summaries, sum_map)
        if intent == 'find_my_car':
            return self._answer_find_car(slots.get('plate', ''), sum_map)
        if intent == 'fee_rule':
            return self._answer_fee(slots.get('hours'))
        if intent == 'today_stats':
            ts = self.db.today_summary()
            ov = self.db.get_overall_space_summary()
            text = (
                f'今日运营简报：今天累计进场 {ts["entry_count"]} 辆次、出场 {ts["exit_count"]} 辆次，'
                f'今日实收停车费 {ts["income"]:.2f} 元。当前场内共有 {ov["in_park_count"]} 辆车在停。'
            )
            return AssistantReply(text=text)
        if intent == 'guide_page':
            return self._answer_guide(slots)
        return AssistantReply(text=self._fallback_text(), intent='fallback')

    def _answer_free_total(self, graph, summaries, sum_map):
        ov = self.db.get_overall_space_summary()
        free_total = int(ov['free_count'])
        text = (
            f'目前全场共有 {free_total} 个空闲车位（总车位 {ov["total_capacity"]} 个，'
            f'当前在场 {ov["in_park_count"]} 辆，整体占用率 {ov["usage_rate"]}%）。'
        )
        avail = [z for z in summaries if int(z.get('free_count', 0)) > 0]
        best = None
        if avail:
            ranked = sorted(avail, key=lambda z: (-int(z['free_count']), z.get('sort_order', 0)))
            top = ranked[:3]
            descs = [f'{z["zone_name"]}（{z["code"]}）剩 {z["free_count"]} 个（车位{z["level"]}）' for z in top]
            text += ' 推荐您优先去以下区域：' + '；'.join(descs) + '。'
            best = top[0]
        else:
            text += ' 目前各区域均已满位，请稍候或联系管理人员疏导车辆。'
        return AssistantReply(
            text=text,
            map_floor=best['floor'] if best else (summaries[0]['floor'] if summaries else ''),
            map_highlight_zone=best['code'] if best else '',
        )

    def _answer_zone_free(self, zone_code, summaries, sum_map, intent_note=''):
        zc = str(zone_code or '').upper()
        z = sum_map.get(zc)
        if z is None:
            sample = '、'.join(list(sum_map.keys())[:8])
            return AssistantReply(text=f'目前停车场没有查到区域「{zc}」。当前已设置的区域有：{sample}。您可以换个区域代号再问。')
        cap = int(z['capacity'])
        free = int(z['free_count'])
        occ = int(z['occupied_count'])
        text = (
            f'{z["zone_name"]}（{zc}）当前剩余 {free} 个空闲车位，总容量 {cap} 个'
            f'（已停 {occ} 辆，占用率 {z["usage_rate"]}%，状态：车位{z["level"]}）。'
        )
        if z['level'] in ('紧张', '已满'):
            peers = [p for p in summaries if p['code'] != zc and int(p['free_count']) > 0 and p['level'] == '充足']
            peers.sort(key=lambda p: (-int(p['free_count']), 0 if p['floor'] == z['floor'] else 1))
            if peers:
                text += f' 该区域车位{ z["level"] }，建议您改去 {peers[0]["zone_name"]}（{peers[0]["code"]}），那里还剩 {peers[0]["free_count"]} 个空位。'
        return AssistantReply(text=text, map_floor=z['floor'], map_highlight_zone=zc)

    def _answer_tight(self, zone_code, summaries, sum_map):
        if zone_code and zone_code in sum_map:
            z = sum_map[zone_code]
            status_txt = '目前车位充足，无需担心' if z['level'] == '充足' else f'车位{ z["level"] }'
            text = f'{z["zone_name"]}（{zone_code}）{status_txt}，剩余 {z["free_count"]} / {z["capacity"]} 个车位（占用率 {z["usage_rate"]}%）。'
            return AssistantReply(text=text, map_floor=z['floor'], map_highlight_zone=zone_code)

        tight = [z for z in summaries if z['level'] in ('紧张', '已满')]
        if not tight:
            top_used = sorted(summaries, key=lambda z: -z['usage_rate'])[:1]
            extra = f'其中占用率相对较高的是 {top_used[0]["zone_name"]}（{top_used[0]["usage_rate"]}%，剩 {top_used[0]["free_count"]} 个）' if top_used else ''
            return AssistantReply(
                text=f'目前所有区域车位都很充足，没有紧张或满位的区域。{extra}。' if extra else '目前所有区域车位充足。',
                map_floor=summaries[0]['floor'] if summaries else '',
            )
        parts = [f'{z["zone_name"]}（{z["code"]}）：{z["level"]}，仅剩 {z["free_count"]} 个空位（占用率 {z["usage_rate"]}%）' for z in tight[:4]]
        free_ok = sorted([z for z in summaries if z['level'] == '充足'], key=lambda z: -int(z['free_count']))
        text = '当前车位紧张的区域有：' + '；'.join(parts) + '。'
        if free_ok:
            text += f' 建议引导车辆前往 {free_ok[0]["zone_name"]}（{free_ok[0]["code"]}，剩余 {free_ok[0]["free_count"]} 个空位）。'
        first = tight[0]
        return AssistantReply(text=text, map_floor=first['floor'], map_highlight_zone=first['code'])

    def _answer_navigate(self, slots, graph, summaries, sum_map):
        zc = slots.get('zone_code') or ''
        szc = slots.get('start_zone_code') or ''
        target = sum_map.get(zc) if zc else None
        if zc and target is None:
            return AssistantReply(text=f'没有找到目标区域「{zc}」，请确认楼层和区域代号是否正确（例如 B1-A、B2-D）。')

        start_floor = summaries[0]['floor'] if summaries else 'B1'
        if slots.get('start_floor'):
            start_floor = slots['start_floor']
        if szc and szc in sum_map:
            start_floor = sum_map[szc]['floor']

        if target is None:
            # 默认找距离最近的可用空位区域
            target = self._nearest_free_zone(graph, summaries, start_floor)
            if target is None:
                return AssistantReply(text='很抱歉，目前全场车位已饱和（或仅剩故障车位），暂时没有可推荐的空闲车位。')

        start_label = ''
        if szc and szc in sum_map and graph.find_node_for_zone(szc):
            start_label = sum_map[szc]['zone_name']

        r = graph.build_route(
            start_floor=start_floor,
            zone_code=target['code'],
            zone_name=target['zone_name'],
            free_count=int(target['free_count']),
            level=target['level'],
            start_zone_code=szc,
            start_label=start_label,
        )
        if not r.ok:
            return AssistantReply(text=r.text)
        pts_main = r.points_by_floor.get(r.end_floor, [])
        # 若起点层与终点层不同，附一份起点层路线用于切换预览
        alt_floor, alt_pts = '', []
        if r.start_floor != r.end_floor and len(r.points_by_floor.get(r.start_floor, [])) >= 2:
            alt_floor = r.start_floor
            alt_pts = r.points_by_floor[r.start_floor]
        return AssistantReply(
            text=r.text,
            map_floor=r.end_floor,
            map_highlight_zone=target['code'],
            map_route_points=pts_main,
            alt_map_floor=alt_floor,
            alt_route_points=alt_pts,
            route=r,
            action={'type': 'goto_zone', 'floor': target['floor'], 'zone_code': target['code']},
        )

    def _answer_find_car(self, plate, sum_map):
        p = (plate or '').strip().upper()
        if not p and self.last_plate_getter is not None:
            try:
                p = str(self.last_plate_getter() or '').strip().upper()
            except Exception:
                p = ''
        if not p:
            p = self._last_plate
        if not p:
            return AssistantReply(text='请问您的车牌号是多少？您可以直接告诉我，例如：湘A88888 停在哪？')
        self._last_plate = p

        sp = self.db.find_space_for_plate(p)
        if sp is not None:
            space_no = sp.get('space_no', '')
            zone_name = sp.get('zone_name', '')
            floor = sp.get('floor', '')
            zc = sp.get('zone_code', '')
            text = f'查到车辆 {p} 当前停放在 {zone_name}（{floor} 层）的 {space_no} 号车位，目前状态为占用中。点击下方按钮可直接在车位图中定位这辆车。'
            return AssistantReply(
                text=text, map_floor=floor, map_highlight_zone=zc,
                action={'type': 'focus_space', 'space_no': space_no, 'floor': floor, 'zone_code': zc},
            )
        open_rec = self.db.find_open_entry(p) if hasattr(self.db, 'find_open_entry') else None
        if open_rec:
            return AssistantReply(text=f'车辆 {p} 有未闭合的入场记录，但暂未绑定到具体车位号，您可以在「车位可视化」页按区域查找。')
        return AssistantReply(text=f'目前没有查到车辆 {p} 在场停放的记录，它可能已经离场或尚未入场。')

    def _answer_fee(self, hours):
        import datetime
        cfg = dict(self._settings_dict())
        free_min = float(cfg.get('free_minutes', 30))
        hourly = float(cfg.get('hourly_rate', 5))
        cap = float(cfg.get('daily_cap', 20))
        text = f'当前收费标准：停车不超过 {free_min:g} 分钟免费；超出后每小时 {hourly:g} 元（不足 1 小时按 1 小时计），每满 24 小时最高收取 {cap:g} 元封顶。'
        if hours is not None and hours >= 0:
            minutes = max(0, int(round(hours * 60)))
            base = datetime.datetime(2026, 1, 1, 8, 0, 0)
            _h, _m, fee = calculate_parking_fee(base, base + datetime.timedelta(minutes=minutes), cfg)
            text = f'按当前费率，停车 {hours:g} 小时（{minutes} 分钟）需缴纳停车费 {fee:g} 元。' + text
        return AssistantReply(text=text)

    def _answer_guide(self, slots):
        pk = slots.get('page_key') or ''
        if pk and pk in PAGE_GUIDES:
            label, _kws, desc = PAGE_GUIDES[pk]
            if slots.get('action_switch'):
                text = f'好的，正在为您切换到「{label}」页面。{desc}'
                return AssistantReply(text=text, action={'type': 'switch_page', 'page_key': pk, 'label': label})
            return AssistantReply(text=desc)
        return AssistantReply(text=self._fallback_text())

    @staticmethod
    def _fallback_text():
        return (
            '我是停车场本地小助手，断网也能实时查询车位和算路线。您可以问我：\n'
            '1. 现在还有哪些空位？ / B1 层 A 区还有位置吗？\n'
            '2. 哪个区域车位紧张？\n'
            '3. 怎么去最近的空位？ / 从主入口到 B2 层 D 区怎么走？\n'
            '4. 我的车停在哪？ / 湘A88888 停哪个车位？\n'
            '5. 停车一小时多少钱？ / 今天收了多少钱？\n'
            '也可以说「帮我打开车辆录入」让我直接带您去对应页面。'
        )
