import re
# -*- coding: utf-8 -*-
"""停车小助手问答大脑：所有空位/营收/费用数字均实时查自数据库，路线由 Dijkstra 实时规划，零幻觉"""
from dataclasses import dataclass, field

from settings import calculate_parking_fee
from assistant.parking_map import ParkingMapGraph, floor_cn_desc, _ZONE_POS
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
    start_zone_code: str = ''
    target_space_no: str = ''
    start_map_title: str = ''
    sim_full_floor: str = ''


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
        self._current_zone = ''     # 多轮对话记忆的车主当前所在区域（如 B1-A）
        self._current_floor = ''    # 多轮对话记忆的车主当前所在楼层（如 B1）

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

    def _nearest_free_zone(self, graph, summaries, start_floor, start_node=None):
        """按真实路网距离选最近的非满空位区域（优先距离近；距离相同时优先本层、再优先空位多）"""
        candidates = [z for z in summaries if int(z.get('free_count', 0)) > 0]
        if not candidates:
            return None
        start_node = start_node or f'{start_floor}:ENT'
        scored = []
        for z in candidates:
            target_node = graph.find_node_for_zone(z['code'])
            if not target_node:
                continue
            _path, dist_m = graph.shortest_path(start_node, target_node)
            same_floor_rank = 0 if str(z.get('floor')) == str(start_floor) else 1
            scored.append((dist_m, same_floor_rank, -int(z.get('free_count', 0)), z))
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

        # 假设情景模拟：「假设地下一层满了/假如B1停满了」——只在本次对话内存视图模拟，绝不写库
        sim_floor = ''
        if re.search(r'假设|假如|如果|假定|要是|假装|万一', s) and re.search(r'满|没车位|没有车位|没有空位|没位置|无车位|停满', s):
            b_m = re.search(r'\bB([1-4])\b', s, re.IGNORECASE)
            f_m = re.search(r'(?:地下|负)([一二两三四1-4])层?', s)
            if b_m:
                sim_floor = 'B' + b_m.group(1)
            elif f_m:
                sim_floor = 'B' + {'一': '1', '二': '2', '两': '2', '三': '3', '四': '4', '1': '1', '2': '2', '3': '3', '4': '4'}[f_m.group(1)]
            elif slots.get('start_floor') and re.search(r'本层|这层|这楼|当前层', s):
                sim_floor = str(slots['start_floor']).upper()
        if sim_floor:
            slots['simulate_full_floor'] = sim_floor

        # 记忆车主当前位置：用户主动说「我在XX」时更新（未说的区域/楼层不残留旧值）
        if slots.get('user_declared_loc') or intent == 'set_location':
            sz = str(slots.get('start_zone_code') or '').strip().upper()
            sf = str(slots.get('start_floor') or '').strip().upper()
            if sz:
                self._current_zone = sz
                self._current_floor = sz.split('-')[0]
            elif sf:
                self._current_zone = ''
                self._current_floor = sf

        if sim_floor and intent in ('free_total', 'zone_free', 'tight_zones', 'fallback'):
            intent = 'park_assist'
            slots['start_zone_code'] = str(slots.get('start_zone_code') or self._current_zone or ('B1-A' if sim_floor == 'B1' else ''))
            slots['start_floor'] = str(slots.get('start_floor') or sim_floor)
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
        if intent == 'park_assist':
            return self._answer_park_assist(slots, raw_text, graph, summaries, sum_map)
        if intent == 'set_location':
            return self._answer_set_location(slots, summaries, sum_map)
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
        if target is not None and int(target.get('free_count', 0)) <= 0:
            # 显式指定的目标已满：自动告知并改推最近有空位的区域与具体车位
            return self._answer_park_assist(dict(slots), '', graph, summaries, sum_map)

        start_floor = summaries[0]['floor'] if summaries else 'B1'
        if slots.get('start_floor'):
            start_floor = slots['start_floor']
        if szc and szc in sum_map:
            start_floor = sum_map[szc]['floor']

        if target is None:
            # 未指定具体目标区域（如「怎么去最近的空位」）：走统一的就近找剩余车位+分步带路逻辑
            merged_slots = dict(slots)
            merged_slots.setdefault('user_declared_loc', False)
            return self._answer_park_assist(merged_slots, '', graph, summaries, sum_map)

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
            start_zone_code=szc,
            voice_text=r.text,
        )

    @staticmethod
    def _floor_plain(floor):
        f = str(floor or '').strip().upper()
        cn_map = {1: '一', 2: '二', 3: '三', 4: '四', 5: '五', 6: '六'}
        if f.startswith('B') and f[1:].isdigit():
            n = int(f[1:])
            return f'地下{cn_map.get(n, str(n))}层'
        if f.startswith('F') and f[1:].isdigit():
            n = int(f[1:])
            return f'地上{cn_map.get(n, str(n))}层'
        return f'{f}层'

    @staticmethod
    def _render_dir_steps(dir_segs):
        parts = []
        for i, seg in enumerate(dir_segs):
            d = seg.get('dir', '')
            dist = int(seg.get('dist', 0))
            if dist <= 0:
                continue
            if not parts:
                parts.append(f'向{d}开约 {dist} 米')
            elif seg.get('turn'):
                parts.append(f'在路口{seg["turn"]}（向{d}）再开约 {dist} 米')
            else:
                parts.append(f'接着向{d}直走约 {dist} 米')
        if not parts:
            return ''
        if len(parts) == 1:
            return parts[0]
        if len(parts) == 2:
            return parts[0] + '，然后' + parts[1]
        return '，'.join(parts[:-1]) + '，最后' + parts[-1]

    def _pick_space_and_xy(self, graph, target_zone_code):
        """从数据库实时挑选目标区域一个具体空闲车位（优先序号靠前、离区域入口近的），并估算其在地图上的落点"""
        free_list = self.db.list_spaces(zone_code=target_zone_code, status='free') or []
        if not free_list:
            return '', None
        free_list.sort(key=lambda s: str(s.get('space_no', '')))
        space_no = str(free_list[0].get('space_no', '')).strip()
        import re as _re
        m = _re.search(r'(\d+)$', space_no)
        num = int(m.group(1)) if m else 1
        letter = str(target_zone_code).split('-')[-1].upper()
        cx, cy = _ZONE_POS.get(letter, graph.nodes.get(graph.find_node_for_zone(target_zone_code), (0, 0)))
        dx = ((num - 1) % 5 - 2) * 4.0
        dy = (((num - 1) // 5) % 3 - 1) * 5.0
        return space_no, (float(cx + dx), float(cy + dy))

    def _space_voice_num(self, space_no):
        """只取尾号转成自然中文数字（如 001 -> 1号），用于前面已说过区域名的句子，避免重复啰嗦"""
        import re as _re
        m2 = _re.search(r'(\d+)$', str(space_no or ''))
        return f'{int(m2.group(1))}号' if m2 else str(space_no or '')

    def _answer_set_location(self, slots, summaries, sum_map):
        zc = str(slots.get('start_zone_code') or '').strip().upper()
        fl = str(slots.get('start_floor') or (zc.split('-')[0] if zc else '')).strip().upper()
        floor_free = sum(int(z.get('free_count', 0)) for z in summaries if z.get('floor') == fl)
        if zc and zc in sum_map:
            z = sum_map[zc]
            text = (
                f'好的，已记住您现在在{z["zone_name"]}（{zc}）。'
                f'这里当前剩余{int(z["free_count"])}个空位，整个{self._floor_plain(fl)}共剩{floor_free}个空位。'
                f'接下来您直接说「帮我找个最近的空位怎么去」或「带我去 XX 区」，我就从这里给您带路。'
            )
            return AssistantReply(
                text=text,
                map_floor=fl,
                map_highlight_zone=zc,
                start_zone_code=zc,
            )
        text = (
            f'好的，已记住您现在在 {self._floor_plain(fl)}（{fl}）。'
            f'当前这一层还剩 {floor_free} 个空闲车位。'
            f'想找最近空位直接说「帮我找个近的空位带我去」即可。'
        )
        return AssistantReply(text=text, map_floor=fl, start_zone_code=zc)

    def _answer_park_assist(self, slots, raw_text, graph, summaries, sum_map):
        # 0) 假设情景（如「假设地下一层满了」）：只在内存视图里把指定楼层空位置 0，绝不写库
        sim_floor = str(slots.get('simulate_full_floor') or '').strip().upper()
        if sim_floor:
            summaries = [dict(z, free_count=0, level='已满') if str(z.get('floor', '')).upper() == sim_floor else z for z in summaries]
            sum_map = {z['code']: z for z in summaries}
        # 1) 起点位置：本轮显式声明/指定 > 对话记忆 > 默认本层主入口
        szc = str(slots.get('start_zone_code') or '').strip().upper()
        sfl = str(slots.get('start_floor') or '').strip().upper()
        if not szc and not sfl:
            szc = self._current_zone
            sfl = self._current_floor
        if not slots.get('start_zone_code') and not slots.get('user_declared_loc') and slots.get('start_floor'):
            szc = ''
            sfl = str(slots['start_floor']).upper()

        start_node = graph.find_node_for_zone(szc) if szc else None
        if start_node is None:
            szc = ''
            floors_avail = [str(z.get('floor', '')).upper() for z in summaries]
            start_floor = sfl if sfl in floors_avail else (summaries[0]['floor'] if summaries else 'B1')
            start_node = f'{start_floor}:ENT'
        else:
            start_floor = graph.node_floor.get(start_node, szc.split('-')[0])

        if szc:
            self._current_zone = szc
            self._current_floor = start_floor
        elif slots.get('user_declared_loc') or sfl:
            self._current_zone = ''
            self._current_floor = start_floor

        # 2) 实时剩余车位数字
        ov = self.db.get_overall_space_summary()
        total_free = sum(int(z.get('free_count', 0)) for z in summaries)
        floor_free = sum(int(z.get('free_count', 0)) for z in summaries if z.get('floor') == start_floor)
        start_zone_obj = sum_map.get(szc) if szc else None
        cur_zone_free = int(start_zone_obj['free_count']) if start_zone_obj else None
        start_fl_cn = self._floor_plain(start_floor)

        # 3) 目标区域：显式目标优先；若指定目标已满则明确告知并自动就近改推
        zc = slots.get('zone_code') or ''
        target = sum_map.get(zc) if zc else None
        is_user_target = bool(zc and target is not None and int(target.get('free_count', 0)) > 0)
        prefix_note = ''
        v_prefix = ''
        if zc and target is None:
            return AssistantReply(text=f'没有找到目标区域「{zc}」，请确认楼层和区域代号是否正确（例如 B1-A、B2-D）。')
        if target is not None and int(target.get('free_count', 0)) <= 0:
            prefix_note = f'您想去的{target["zone_name"]}（{target["code"]}）已经停满了（剩余 0 个空位）。'
            v_prefix = f'您想去的{target["zone_name"]}已经满了。'
            target = None

        if target is None:
            target = self._nearest_free_zone(graph, summaries, start_floor, start_node=start_node)
        if target is None:
            text = (prefix_note + ' ' if prefix_note else '') + (
                f'很抱歉，目前全场 {ov["total_capacity"]} 个车位都已停满（或仅余预留/维护车位），暂时没有可推荐的空闲车位，请稍候再试或联系现场管理人员疏导。'
            )
            return AssistantReply(text=text, voice_text=v_prefix + text)

        t_floor = str(target['floor']).upper()
        t_code = target['code']
        t_free = int(target['free_count'])
        t_name = target['zone_name']
        t_letter = t_code.split('-')[-1]
        space_no, end_xy = self._pick_space_and_xy(graph, t_code)
        space_disp = space_no if space_no else f'{t_name}内的空闲车位'
        v_num = self._space_voice_num(space_no) if space_no else '空闲'

        start_label = start_zone_obj['zone_name'] if start_zone_obj else ''
        r = graph.build_route(
            start_floor=start_floor,
            zone_code=t_code,
            zone_name=t_name,
            free_count=t_free,
            level=target['level'],
            start_zone_code=szc if szc in sum_map else '',
            start_label=start_label,
        )
        if not r.ok:
            return AssistantReply(text=r.text)

        pts_end = list(r.points_by_floor.get(t_floor, []))
        if end_xy is not None:
            pts_end.append(end_xy)
        cross_floor = (r.start_floor != r.end_floor)
        action = {'type': 'focus_space', 'space_no': space_no, 'floor': t_floor, 'zone_code': t_code} if space_no else {
            'type': 'goto_zone', 'floor': t_floor, 'zone_code': t_code,
        }

        # ================= 同层路线 =================
        if not cross_floor:
            same_zone = bool(szc and szc == t_code)
            dir_segs = [s for s in r.segments if s.get('type') == 'dir']
            route_txt = self._render_dir_steps(dir_segs)

            if same_zone:
                status_txt = f'您所在的{t_name}当前剩余{cur_zone_free}个空位，整个{start_fl_cn}还剩{floor_free}个空位。'
                body = (
                    f'最近的剩余车位就在您本区内，推荐您停{space_disp}号车位。'
                    f'不用跑出这个区域，沿本区内部通道找悬挂编号牌为{space_disp}的车位就能停（下方地图已为您高亮本区并标出推荐车位编号）。'
                )
                voice = f'{start_fl_cn}本区还剩{cur_zone_free}个空位，最近的空位就在您所在的{t_name}里，推荐您停{v_num}车位，沿本区通道找对应编号牌就能停。'
                full_text = prefix_note + status_txt + body
                return AssistantReply(
                    text=full_text, voice_text=v_prefix + voice,
                    map_floor=t_floor, map_highlight_zone=t_code, map_route_points=pts_end,
                    route=r, action=action, start_zone_code=szc, target_space_no=space_no,
                )

            why = '本区虽已停满，但同一层不用下楼就有空位。' if (start_zone_obj and cur_zone_free == 0) else ''
            status_txt = (
                f'您所在的{start_label}剩余{cur_zone_free}个空位，整个{start_fl_cn}还剩{floor_free}个空位。'
                if start_zone_obj else f'当前{start_fl_cn}还剩{floor_free}个空闲车位（全场共剩{total_free}个）。'
            )
            if is_user_target:
                rec_line = f'按您指定的目的地，为您规划前往{t_name}（该区域剩{t_free}个空位）的路线，推荐车位编号是{space_disp}（全程约{r.total_meters}米）。'
            else:
                rec_line = f'为您推荐距离最近的{t_name}（剩{t_free}个空位），车位编号是{space_disp}（全程约{r.total_meters}米）。'
            body = f'{why}{rec_line}'
            if route_txt:
                body += f'怎么走：从当前位置出发，{route_txt}，就能进入{t_name}；在区内找到{space_disp}号车位停放即可。'
            else:
                body += f'目标车位就在{t_name}内，找到{space_disp}号车位停放即可。'
            body += '下方地图蓝线已标出具体走法和车位位置。'

            v_zone_free_part = f'本区还剩{cur_zone_free}个空位，' if start_zone_obj and cur_zone_free > 0 else (f'本区停满了，不过{start_fl_cn}还有空位。' if start_zone_obj else '')
            voice = (
                f'{v_zone_free_part}离您最近的空位在{t_name}，推荐{v_num}车位，全程约{r.total_meters}米。'
                + (f'从当前位置{route_txt}，进入{t_name}后找到编号为{v_num}的车位就能停。' if route_txt else f'直接进入{t_name}找编号为{v_num}的车位就能停。')
            )
            return AssistantReply(
                text=prefix_note + status_txt + body, voice_text=v_prefix + voice,
                map_floor=t_floor, map_highlight_zone=t_code, map_route_points=pts_end,
                route=r, action=action, start_zone_code=szc, target_space_no=space_no,
            )

        # ================= 跨层路线 =================
        from assistant.parking_map import _floor_depth
        start_dir_segs, mid_ramps, end_dir_segs = [], [], []
        phase = 'start'
        for seg in r.segments:
            if seg.get('type') == 'ramp':
                phase = 'after_ramp'
                mid_ramps.append(seg)
            elif seg.get('type') == 'dir':
                if phase == 'start' and seg.get('floor') == r.start_floor:
                    start_dir_segs.append(seg)
                else:
                    end_dir_segs.append(seg)

        start_dir_txt = self._render_dir_steps(start_dir_segs)
        end_dir_txt = self._render_dir_steps(end_dir_segs)
        ramp_m = sum(int(s.get('dist', 55)) for s in mid_ramps) or 55
        act_word = '下行' if _floor_depth(t_floor) > _floor_depth(start_floor) else '上行'
        t_fl_cn = self._floor_plain(t_floor)
        last_ramp_floor = mid_ramps[-1]['to_floor'] if mid_ramps else t_floor

        sim_prefix = f'【假设演示：按您的假设暂将{start_fl_cn}模拟为满位，数据库未做任何改动】' + '\n' if sim_floor and floor_free == 0 else ''
        v_sim_prefix = f'按假设情景，模拟{start_fl_cn}停满车位。' if sim_floor and floor_free == 0 else ''

        # 先交代当前区域/本层剩余车位情况
        if floor_free == 0 and cur_zone_free is not None:
            status_txt = f'您所在的{start_label}剩余{cur_zone_free}个车位，整个{start_fl_cn}也已经没有剩余车位了（本层剩余0个，全场目前共剩{total_free}个空位）。'
            v_status = f'{start_fl_cn}已经没有剩余车位了。'
        elif floor_free == 0:
            status_txt = f'您当前所在的{start_fl_cn}已经没有剩余车位了（本层剩余0个，全场目前共剩{total_free}个空位）。'
            v_status = f'{start_fl_cn}已经没有剩余车位了。'
        elif cur_zone_free is not None and cur_zone_free == 0:
            status_txt = f'您所在的{start_label}已停满（剩余0个），{start_fl_cn}其他区虽还有{floor_free}个空位，但按路线指引您需前往{t_fl_cn}：'
            v_status = f'当前区域已停满。'
        else:
            where_txt = f'您所在的{start_label}还剩{cur_zone_free}个空位' if start_label else f'您当前在{start_fl_cn}主通道附近'
            status_txt = f'{where_txt}（本层共剩{floor_free}个空位），下面为您指到{t_fl_cn}的目标车位。'
            v_status = ''

        if is_user_target:
            rec_txt = f'按您指定的目的地，为您规划到{t_name}（{t_code}）的路线，建议停{space_disp}号车位（该区域目前剩{t_free}个空位，全程约{r.total_meters}米）。'
        else:
            rec_txt = f'为您推荐距离最近的空位：{t_name}（{t_code}）的{space_disp}号车位（该区域目前剩{t_free}个空位，全程约{r.total_meters}米）。'
        v_rec = f'最近的空位在{t_name}，推荐{v_num}车位。'

        step1 = f'第1步（在{start_fl_cn}怎么去坡道）：从{start_label or (start_fl_cn + "主入口")}出发，'
        if start_dir_txt:
            step1 += f'{start_dir_txt}，就能看到东侧标有「坡道」标识的通道口。'
        else:
            step1 += '您已在坡道附近，直接前往东侧标有「坡道」标识的通道口即可。'

        step2 = f'第2步（怎么换层）：沿{act_word}坡道行驶约{ramp_m}米（留意现场「{t_fl_cn}/{last_ramp_floor}」指示牌），{act_word}至{t_fl_cn}。'

        step3 = f'第3步（到了{t_fl_cn}之后怎么走）：'
        if end_dir_txt:
            step3 += f'从坡道出口出来，{end_dir_txt}，即可进入{t_name}；'
        else:
            step3 += f'从坡道出口出来就是{t_name}入口；'
        step3 += f'沿区内通道找到编号牌为{space_disp}的车位停进去就可以了（下方地图已标出该车位位置）。'

        tip_txt = f'地图操作：下方默认显示「① {start_floor}层：当前位置→坡道」；想看后半段点「② {t_floor}层：出坡道→车位」，也可以点下方按钮直接在车位图里定位{space_disp}。'

        # 语音稿干练版：四句话把当前情况、目标车位、三层走法完整说完
        v_step1 = f'怎么走呢？第一步，从您现在的位置{start_dir_txt}，前往东侧坡道口。' if start_dir_txt else f'怎么走呢？第一步，从您现在的位置直接前往东侧坡道口。'
        v_step2 = f'第二步，沿坡道{act_word}约{ramp_m}米，到{t_fl_cn}。'
        v_step3 = (
            f'第三步，出坡道后{end_dir_txt}，进入{t_letter}区，找到编号为{v_num}的车位停好就行。'
            if end_dir_txt else
            f'第三步，出坡道后直接进{t_letter}区，找到编号为{v_num}的车位停好就行。'
        )
        full_text = sim_prefix + prefix_note + status_txt + '\n' + rec_txt + '\n' + step1 + '\n' + step2 + '\n' + step3 + '\n' + tip_txt
        voice = v_sim_prefix + v_prefix + v_status + v_rec + v_step1 + v_step2 + v_step3

        alt_floor = r.start_floor
        alt_pts = r.points_by_floor.get(r.start_floor, [])
        return AssistantReply(
            text=full_text, voice_text=voice,
            map_floor=t_floor, map_highlight_zone=t_code, map_route_points=pts_end,
            alt_map_floor=alt_floor, alt_route_points=alt_pts,
            route=r, action=action,
            start_zone_code=szc, target_space_no=space_no,
            start_map_title=f'第①步 · {start_floor}层：从您当前位置（{start_label or start_floor}）开往东侧坡道',
            sim_full_floor=sim_floor if sim_floor and floor_free == 0 else '',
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
