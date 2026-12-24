# -*- coding: utf-8 -*-
"""
车牌号合法性校验
================

LPRNet 是纯 CTC 解码，没有语言模型约束，低质量裁剪下会吐出「皖0LL3V3」「109NV」
这类看着像车牌、其实不是的字符串。这类结果如果进了停车记录，比"未识别"更糟。

实测（CCPD2019 蓝牌 300 张 / CCPD2020 绿牌 300 张）：
    不过滤   精确率 85.33% / 85.00%
    加校验   精确率 92.42% / 92.06%，被误杀的正确结果 0 条

规则：
    1. 长度 7 位（普通）或 8 位（新能源）
    2. 首位必须是省份简称汉字
    3. 第二位必须是字母，且不能是 I / O（车牌不用这两个字母）
    4. 其余位必须是字母或数字
    5. 末尾允许一个特殊后缀字（学/警/挂/领/使/港/澳/试/超），校验时先去掉
"""

PROVINCES = set("京津沪渝冀晋蒙辽吉黑苏浙皖闽赣鲁豫鄂湘粤桂琼川贵云藏陕甘青宁新")

# 车牌字母表：不含 I、O，避免与 1、0 混淆
ALPHABETS = set("ABCDEFGHJKLMNPQRSTUVWXYZ")

# 数字 + 字母（不含 I/O）
CHARSET = ALPHABETS | set("0123456789")

# 特殊用途车牌的后缀字
SPECIAL_SUFFIX = set("学警挂领使港澳试超")


def validate_plate(text, allow_special=True):
    """
    校验车牌号是否合法。

    :param text: 识别出的字符串
    :param allow_special: 是否允许 学/警/挂 等特殊后缀
    :return: bool
    """
    if not text:
        return False

    body = text
    if allow_special and body[-1] in SPECIAL_SUFFIX:
        body = body[:-1]

    if len(body) not in (7, 8):
        return False
    if body[0] not in PROVINCES:
        return False
    if body[1] not in ALPHABETS:
        return False
    return all(ch in CHARSET for ch in body[2:])


def plate_reason(text):
    """返回不合法的原因，便于调试"""
    if not text:
        return "空结果"
    body = text[:-1] if (text[-1] in SPECIAL_SUFFIX) else text
    if len(body) not in (7, 8):
        return f"长度 {len(body)} 不符（应为 7 或 8）"
    if body[0] not in PROVINCES:
        return f"首字「{body[0]}」不是省份简称"
    if body[1] not in ALPHABETS:
        return f"第二位「{body[1]}」不是合法字母"
    bad = [ch for ch in body[2:] if ch not in CHARSET]
    if bad:
        return f"含非法字符 {bad}"
    return "合法"


if __name__ == "__main__":
    for t in ["皖AD50401", "湘A·X7U36", "皖AX7U36", "粤BZ612P", "皖0LL3V3", "109NV",
              "皖A1234学", "京A12345", "沪AD12345"]:
        s = t.replace("·", "")
        print(f"{t:<12} {'通过' if validate_plate(s) else '拒绝':<4} {plate_reason(s)}")
