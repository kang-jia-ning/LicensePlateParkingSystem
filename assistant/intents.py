# -*- coding: utf-8 -*-
"""本地意图识别与槽位提取（纯规则 + 正则，零网络请求、毫秒级返回）"""
import re

CN_DIGIT = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}

# 页面功能关键词与引导说明
PAGE_GUIDES = {
    'recognition': ('车牌识别', ['车牌识别', '识别页', '识别系统', '打开摄像头', '摄像头'], '进入左侧「车牌识别系统」，可点击「开启」连接摄像头或点击选图图标选择本地车辆图片进行识别；识别后自动计算停车费并联动道闸。'),
    'entry': ('车辆信息录入', ['车辆信息录入', '录入车辆', '车辆录入', '录入页', '登记车辆'], '进入左侧「车辆信息录入」页，填写车牌号并选择车牌颜色（车主姓名、电话选填，照片可直接拖入预览区），点击「保存」即可入库。'),
    'manage': ('车辆信息管理', ['车辆信息管理', '车辆管理', '白名单', '车主信息'], '进入左侧「车辆信息管理」页，可搜索、修改、删除已登记车辆；双击任意一行会弹出编辑窗口修改车主姓名、电话、有效期等信息。'),
    'records': ('车辆出入记录', ['车辆出入记录', '出入记录', '进出记录', '出入记录页'], '进入左侧「车辆出入记录」页，支持按车牌查询、日期筛选、修改出入时间后自动重算停车费，以及导出 Excel 可直接打开的 CSV 文件。'),
    'space': ('车位可视化', ['车位可视化', '车位管理', '车位图', '车位分布', '车位页'], '进入左侧「车位可视化」页，可按楼层和区域查看实时车位图，悬停查看停放详情，支持跨层寻车与一键模拟车辆进出。'),
    'stats': ('运营统计', ['运营统计', '运营总览', '运营概览', '数据统计', '报表', '统计页'], '进入左侧「运营统计」页，查看当前在场车辆、剩余车位、今日进出车次、今日实收金额与近 7 日趋势图表。'),
    'settings': ('系统设置', ['系统设置', '参数设置', '设置页', '费率设置'], '进入左侧「系统设置」页，可修改免费停车时长、每小时收费、单日封顶金额、车位与通行策略及 UDP 道闸参数，点击右上角「保存设置」生效。'),
}


def extract_zone_codes(text, known_codes=None):
    """从一句话里提取所有提到的区域代号，按出现顺序去重返回，如 ['B1-A', 'B2-D']"""
    s = str(text or '').strip()
    if not s:
        return []
    known = [c.upper() for c in (known_codes or [])]
    found = []

    def _push(code):
        c = str(code or '').strip().upper()
        if c and c not in found:
            found.append(c)

    # 1. 显式字母代号：B1-A / B1A / B1的A区 / b1-a区
    upper = s.upper()
    for m in re.finditer(r'([BF]\d+)\s*(?:[-_]|的)?\s*([A-D])(?:区|停车区)?', upper):
        code = f'{m.group(1)}-{m.group(2)}'
        if not known or code in known:
            _push(code)
        elif m.group(0).endswith('区') or 'B' in m.group(1):
            # 允许提取未在库中的 B 系代号，交由引擎提示该区域不存在
            _push(code)

    # 2. 中文楼层 + 区号：地下一层A区、地下二层 B 区、负二楼C区、一层A区、二楼B区
    pattern_cn = re.compile(
        r'(?:地下|负)?\s*([一二两三四五六七八九\d]+)\s*(?:层|楼)\s*(?:的)?\s*([A-Za-z])\s*(?:区|停车区)?'
    )
    for m in pattern_cn.finditer(s):
        num_s, letter = m.group(1), m.group(2).upper()
        if letter not in ('A', 'B', 'C', 'D'):
            continue
        num = CN_DIGIT.get(num_s, int(num_s) if num_s.isdigit() else 1)
        is_under = ('地下' in m.group(0)) or ('负' in m.group(0))
        if is_under:
            _push(f'B{num}-{letter}')
        else:
            f_code = f'F{num}-{letter}'
            b_code = f'B{num}-{letter}'
            # 方案约定：「一层 A 区」默认归一到地下 B1-A；若库中明确配置了 F 系列地上楼层则优先 F
            if known and f_code in known and b_code not in known:
                _push(f_code)
            else:
                _push(b_code)

    # 3. 若用户只说了「A 区」「B 区」没带楼层：优先匹配当前唯一或无歧义区域的 A 区（默认 B1）
    if not found:
        for m in re.finditer(r'(?<![A-Za-z0-9])([ABCD])\s*区', upper):
            letter = m.group(1)
            cand = f'B1-{letter}'
            if not known or cand in known:
                _push(cand)
                break

    return found


def _cn_floor_to_code(token):
    """把「地下一层」「负二楼」「B1」「二层」等楼层词转为 B1 / B2 / F2 代码"""
    t = str(token or '').strip().upper()
    if not t:
        return ''
    if re.match(r'^[BF]\d+$', t):
        return t
    is_under = ('地下' in t) or ('负' in t)
    m = re.search(r'([一二两三四五六七八九十\d]+)', t)
    if not m:
        return ''
    tok = m.group(1)
    n = CN_DIGIT.get(tok, int(tok) if tok.isdigit() else None)
    if n is None:
        return ''
    if is_under or '层' not in t and '楼' not in t:
        return f'B{n}'
    # 方案约定：单独说「一层」默认指地下 B1（停车场主要在地下），明确带「地上」才是 F
    if '地上' in t:
        return f'F{n}'
    return f'B{n}'


def extract_user_location(text, known_codes=None):
    """提取用户主动声明的当前所在位置（「我在地下一层A区」「我现在在B1」「我位于负二层B区」等）。
    返回 (zone_code, floor_code)：若精确到区域则两者都返回；若只说楼层则 zone_code=''。"""
    s = str(text or '').strip()
    if not s:
        return '', ''
    m = re.search(r'(?:我|咱们|我们)?\s*(?:现在|目前|当前|这会儿)?\s*(?:正)?\s*(?:在|位于|开到|抵达|到了)\s*([^，。！？,?!；;]{1,24})', s)
    if not m:
        return '', ''
    frag = m.group(1)
    # 截掉位置短语后面的动作词，避免把「A区怎么去B2」后半截进去
    frag = re.split(r'(?:想|要|准备|怎么|如何|帮我|麻烦|请问)', frag)[0]
    zc_list = extract_zone_codes(frag, known_codes)
    if zc_list:
        return zc_list[0], zc_list[0].split('-')[0]
    # 没提取到区域字母，尝试楼层（B1 / 地下一层 / 负二楼 / 一层）
    mf = re.search(r'([BF]\d|(?:地下|地上|负)?[一二两三四五六七八九十\d]+[层楼])', frag, re.I)
    if mf:
        fc = _cn_floor_to_code(mf.group(1))
        if fc:
            return '', fc
    return '', ''


def extract_plate(text):
    """提取中国大陆普通/新能源车牌号（如 湘A88888、皖AD50401）"""
    s = str(text or '').upper().replace(' ', '')
    m = re.search(r'[\u4e00-\u9fa5][A-Z][A-Z0-9]{4,6}', s)
    return m.group(0) if m else ''


_CN_DIGIT = {'零': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}


def _cn_num_to_float(token):
    if not token:
        return None
    try:
        return float(token)
    except ValueError:
        pass
    if token == '半':
        return 0.5
    if '半' in token:
        left = token.replace('半', '')
        v = _cn_num_to_float(left)
        return (v + 0.5) if v is not None else None
    if token == '十':
        return 10.0
    if '十' in token:
        a, b = token.split('十', 1)
        tens = _CN_DIGIT.get(a, 1) if a else 1
        ones = _CN_DIGIT.get(b, 0) if b else 0
        return float(tens * 10 + ones)
    if len(token) == 1 and token in _CN_DIGIT:
        return float(_CN_DIGIT[token])
    return None


def extract_duration_hours(text):
    """提取「停3小时」「两小时」「一个半小时」「半小时」等计费时长"""
    s = str(text or '')
    m = re.search(r'(\d+(?:\.\d+)?|[零一二三四五六七八九十两半]+)\s*个?半?\s*小时', s)
    if not m:
        return None
    raw = m.group(0)
    v = _cn_num_to_float(m.group(1))
    if v is not None and '半' in raw and m.group(1) != '半':
        v += 0.5
    return v


def classify_intent(text, known_codes=None):
    """返回 (intent_name, slots_dict)"""
    s = str(text or '').strip()
    zones = extract_zone_codes(s, known_codes)
    plate = extract_plate(s)
    loc_zone, loc_floor = extract_user_location(s, known_codes)
    user_declared_loc = bool(loc_zone or loc_floor)

    # 0. 纯当前位置声明（「我在地下一层A区」「我现在在B2」）：记住位置，不当作去该区的导航
    if user_declared_loc and not re.search(
        r'怎么去|怎么走|怎么开|路线|导航|带我去|帮我找|推荐|找一个|找个|最近|空位|车位|位置|还剩|剩余|多少|还有',
        s,
    ):
        return 'set_location', {
            'start_zone_code': loc_zone,
            'start_floor': loc_floor or (loc_zone.split('-')[0] if loc_zone else ''),
            'user_declared_loc': True,
        }

    # 0b. 就近找剩余车位 + 带路（含「本层没有怎么去最近的」条件句）：先答当前剩余，再推荐最近具体车位并跨层指引
    has_find_kw = bool(re.search(r'帮我找|找一个|找个|找一下|寻找|推荐.*车位|比较近|就近|最近.*车位|附近.*车位', s))
    has_nav_kw = bool(re.search(r'怎么去|怎么走|怎么开过去|怎么过去|告诉我怎么|带我去|怎么开去|怎么停车', s))
    cond_fallback = bool(re.search(r'没有|没了|满了|停满|无车位|没位置', s)) and bool(re.search(r'怎么|去哪|最近|就近|推荐|帮我找|带我去', s))
    if has_find_kw and has_nav_kw or cond_fallback:
        start_zone = loc_zone or (zones[0] if zones and cond_fallback else '')
        start_floor = loc_floor or (start_zone.split('-')[0] if start_zone else '')
        # 若用户明确指定了非起点的目标区域（如「我在B1-A，怎么去B2-D停车」），尊重显式目标
        others = [z for z in zones if z != start_zone]
        explicit_dest = ''
        if not re.search(r'最近|就近|比较近|附近', s):
            for z in others:
                # 确保这个区域出现在「去/到」附近，而不是起点说明的一部分
                if re.search(r'(?:去|到|往)\s*(?:地下|负|[BF])?[^，。]{0,6}?' + re.escape(z.split('-')[1]) + r'区?', s, re.I) or z in s:
                    explicit_dest = z
        return 'park_assist', {
            'start_zone_code': start_zone,
            'start_floor': start_floor,
            'zone_code': explicit_dest,
            'user_declared_loc': user_declared_loc,
        }

    # 1. 路线导航（优先级最高，避免「去 B1 A 区怎么走」被当成查空位）
    from_to_loc = bool(re.search(r'(?:从|在)\s*(?:B\d|F\d|地下[一二三四五六七八九十]+层|[一二三四五六七八九十]层|主入口|入口)[^，。]{0,12}?到', s))
    if from_to_loc or re.search(r'怎么走|怎么去|路线|导航|带我去|怎么开过去|过去怎么走|怎么过去|指路|寻路', s):
        start_floor = ''
        if zones and len(zones) >= 2:
            start_floor = zones[0].split('-')[0]
        else:
            ms = re.search(r'(?:从|在)\s*(B\d|F\d|地下[一二三四五六七八九十]+层|[一二三四五六七八九十]层)\s*(?:出发|层)?', s)
            if ms:
                tok = ms.group(1)
                if re.match(r'^[BF]\d$', tok):
                    start_floor = tok
                else:
                    cn = {'一': 'B1', '二': 'B2', '三': 'B3', '四': 'B4'}
                    cm = re.search(r'([一二三四五六七八九十])层', tok)
                    if cm and cm.group(1) in cn:
                        cand = cn[cm.group(1)]
                        if not known_codes or any(c.startswith(cand + '-') for c in known_codes):
                            start_floor = cand
        if loc_zone:
            others = [z for z in zones if z != loc_zone]
            nav_target = others[-1] if others else ''
            start_zc = loc_zone
            start_floor = loc_floor or loc_zone.split('-')[0]
        else:
            start_zc = zones[0] if len(zones) >= 2 else ''
            nav_target = zones[-1] if zones else (zones[0] if len(zones) == 1 else '')
            if start_floor == '' and start_zc:
                start_floor = start_zc.split('-')[0]
        if loc_floor and not start_zc:
            start_floor = loc_floor
        slots = {
            'zone_code': nav_target,
            'start_zone_code': start_zc,
            'start_floor': start_floor,
            'nearest_free': ('最近' in s or '就近' in s or not nav_target),
            'user_declared_loc': user_declared_loc,
        }
        return 'navigate', slots

    # 2. 查询自己的车停在哪里
    if re.search(r'我的车|停在哪|停哪里|停在哪儿|停哪个车位|车在哪个|在哪个车位|车停在', s) or (plate and re.search(r'车位|位置', s)):
        return 'find_my_car', {'plate': plate}

    # 3. 车位紧张度查询
    if re.search(r'紧张|满了|拥挤|车位少|饱和|满位', s):
        return 'tight_zones', {'zone_code': zones[0] if zones else ''}

    # 4. 今日运营数据（先于费率判断，避免「今天收了多少钱」被误判为费率问题）
    if re.search(r'今日|今天', s) and re.search(r'收入|营收|收了|钱|多少辆|进了|出了|车次|进场|出场|营业额', s):
        return 'today_stats', {}

    # 5. 收费规则 / 计费金额
    if re.search(r'多少钱|收费|费率|免费多久|免费时间|免费停车|封顶|停车费|计费', s):
        return 'fee_rule', {'hours': extract_duration_hours(s)}

    # 6. 指定区域空位查询
    if zones:
        return 'zone_free', {'zone_code': zones[0]}

    # 7. 功能引导与页面切换
    if re.search(r'怎么录入|如何录入|怎么打开|怎么使用|怎么操作|帮我打开|帮我切换|切到|切换到|进入.*页|打开.*页|你能做什么|你会什么|功能介绍|自我介绍', s):
        upper = s.upper()
        matched_key = ''
        for key, (_label, kws, _desc) in PAGE_GUIDES.items():
            if any(kw in s or kw.upper() in upper for kw in kws):
                matched_key = key
                break
        action_switch = bool(re.search(r'帮我打开|帮我切换|切到|切换到|进入|带我去|跳转', s))
        return 'guide_page', {'page_key': matched_key, 'action_switch': action_switch}

    # 8. 全场空位与推荐
    if re.search(r'空位|空车位|哪里好停|哪好停|还有位置|有位置吗|有空位|能停车吗|好停车|推荐.*车位|车位还有|哪里能停', s):
        return 'free_total', {}

    return 'fallback', {}
