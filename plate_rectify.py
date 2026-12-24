# -*- coding: utf-8 -*-
"""
车牌矫正（改进版）
==================

替代原来「在 HBB 框内用 Canny + findContours + minAreaRect 猜四点」的做法。
现在四角点由 OBB 检测器直接给出，本模块负责：

  1. 角点排序       —— 按极角排成顺时针，再挑「长边在下边」的起点，支持任意倾斜角
  2. 几何校验       —— 面积 / 凸性 / 边长比 / 越界，非法则降级
  3. 亚像素精修     —— 沿四条边用法向梯度搜索真实边缘点，PCA 拟合直线，四线求交
  4. 比例自适应     —— 由四角点实测宽高比决定 warp 目标尺寸，不硬拉伸变形
  5. 图像增强       —— CLAHE 局部对比度 + 强光抑制 + USM 锐化
  6. 质量评分       —— 给上层一个 0~1 的可信度，便于决定是否用低阈值重试

对外主入口：
    rectify_plate(img, quad)              -> dict
    rectify_plate_from_bbox(img, bbox)    -> dict   (兼容旧的 HBB 流程)
"""

import cv2
import numpy as np

# ----------------------------------------------------------------------------
# 车牌物理宽高比（中国标准）
#   蓝牌/黄牌/白牌/黑牌 440×140，新能源绿牌 480×140
# ----------------------------------------------------------------------------
PLATE_RATIOS = {
    "blue": 440.0 / 140.0,
    "yellow": 440.0 / 140.0,
    "white": 440.0 / 140.0,
    "black": 440.0 / 140.0,
    "green": 480.0 / 140.0,
}
RATIO_MIN, RATIO_MAX = 2.2, 5.0      # 允许的实测宽高比区间（含透视误差）


# ----------------------------------------------------------------------------
# 1. 角点排序
# ----------------------------------------------------------------------------
def order_quad(pts):
    """把任意顺序的四个点排成「左上 → 右上 → 右下 → 左下」（顺时针）。

    不能用经典的 x+y / y-x 排序：车牌转过 45° 以上时那个方法会错位。
    这里先按极角排成顺时针环，再从四个起点里挑出「0→1 是长边、且 p0 最靠左上」的那个。
    """
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    center = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    pts = pts[np.argsort(ang)]                      # 图像坐标 y 向下 → 角度升序即顺时针

    best = None
    for k in range(4):
        q = np.roll(pts, -k, axis=0)
        w = np.linalg.norm(q[1] - q[0])
        h = np.linalg.norm(q[2] - q[1])
        if w >= h:                                  # 长边落在 0→1（车牌宽 > 高）
            score = q[0][0] + q[0][1]               # 越小越靠左上
            if best is None or score < best[0]:
                best = (score, q)
    return best[1] if best is not None else pts


# ----------------------------------------------------------------------------
# 2. 几何校验
# ----------------------------------------------------------------------------
def quad_area(q):
    """四边形面积（鞋带公式）"""
    x, y = q[:, 0], q[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def is_convex(q):
    """凸性：相邻边叉积同号"""
    signs = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        signs.append(np.sign(cross))
    return all(s == signs[0] for s in signs) and signs[0] != 0


def quad_quality(q, img_shape):
    """返回 (ok, reason, info)。ok=False 时 reason 说明原因。"""
    h, w = img_shape[:2]
    area = quad_area(q)
    if area < 300:
        return False, "面积过小", {"area": area}

    edge = [np.linalg.norm(q[(i + 1) % 4] - q[i]) for i in range(4)]
    long_side = (edge[0] + edge[2]) / 2.0
    short_side = (edge[1] + edge[3]) / 2.0
    if short_side < 6:
        return False, "短边过短", {"area": area}
    ratio = long_side / short_side
    if not (RATIO_MIN <= ratio <= RATIO_MAX):
        return False, f"宽高比异常 {ratio:.2f}", {"area": area, "ratio": ratio}

    if not is_convex(q):
        return False, "四点自交/非凸", {"area": area}

    # 越界太多（超过 25% 的点落在图外）也判失败
    out = np.sum((q[:, 0] < -2) | (q[:, 0] > w + 1) | (q[:, 1] < -2) | (q[:, 1] > h + 1))
    if out >= 3:
        return False, "四点大量越界", {"area": area}

    return True, "ok", {"area": area, "ratio": ratio}


# ----------------------------------------------------------------------------
# 3. 亚像素精修：沿线法向找边缘 → 拟合直线 → 四线求交
# ----------------------------------------------------------------------------
def _grad_mag(gray):
    """梯度幅值图，用来定位车牌外框边缘"""
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    return mag


def _edge_points(mag, p0, p1, search=6.0, n=64):
    """沿 p0→p1 采样，在每个采样点沿法向 ±search 像素找梯度极大值，得到边缘点集"""
    d = p1 - p0
    L = float(np.linalg.norm(d))
    if L < 12:
        return None
    u = d / L
    nrm = np.array([-u[1], u[0]], dtype=np.float32)

    ts = np.linspace(0.12, 0.88, n) * L
    base = p0[None, :] + ts[:, None] * u[None, :]              # (n,2)
    offsets = np.arange(-search, search + 0.01, 0.5, dtype=np.float32)
    grid = base[:, None, :] + offsets[None, :, None] * nrm[None, None, :]   # (n,m,2)

    mapx = grid[..., 0].astype(np.float32)
    mapy = grid[..., 1].astype(np.float32)
    vals = cv2.remap(mag, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    k = np.argmax(vals, axis=1)
    peak = vals[np.arange(n), k]
    thr = max(float(np.percentile(peak, 45)), 25.0)
    mask = peak >= thr
    if mask.sum() < max(8, int(n * 0.3)):
        return None
    return grid[np.arange(n), k][mask]


def _fit_line(points):
    """总体最小二乘拟合直线，返回 (线上一点, 单位方向)"""
    c = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - c)
    return c.astype(np.float32), vt[0].astype(np.float32)


def _line_intersect(c1, d1, c2, d2):
    A = np.array([[d1[0], -d2[0]], [d1[1], -d2[1]]], dtype=np.float32)
    det = np.linalg.det(A)
    if abs(det) < 1e-6:
        return None
    t = np.linalg.solve(A, (c2 - c1).astype(np.float32))
    return c1 + t[0] * d1


def refine_quad(img, quad, search=6.0):
    """用边缘精修四角点。失败则原样返回（保证不比原来差）。"""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    mag = _grad_mag(gray)

    lines = []
    for i in range(4):
        pts = _edge_points(mag, quad[i], quad[(i + 1) % 4], search=search)
        if pts is None:
            return quad, False
        lines.append(_fit_line(pts))

    newq = []
    for i in range(4):
        c1, d1 = lines[i - 1]
        c2, d2 = lines[i]
        p = _line_intersect(c1, d1, c2, d2)
        if p is None:
            return quad, False
        newq.append(p)
    newq = np.array(newq, dtype=np.float32)

    # 精修前后必须高度一致，否则认为拟合跑偏，回退
    if not is_convex(newq):
        return quad, False
    a0, a1 = quad_area(quad), quad_area(newq)
    if a0 <= 0 or abs(a1 - a0) / a0 > 0.35:
        return quad, False
    shift = np.linalg.norm(newq - quad, axis=1).max()
    if shift > max(4.0, 0.12 * np.sqrt(a0)):
        return quad, False

    return newq, True


# ----------------------------------------------------------------------------
# 4. 透视变换（比例自适应）
# ----------------------------------------------------------------------------
def warp_quad(img, quad, out_h=96):
    """按四边形实测宽高比做透视变换，返回不变形的大图"""
    q = quad.astype(np.float32)
    w = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2.0
    h = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2.0
    ratio = float(np.clip(w / max(h, 1e-6), RATIO_MIN, RATIO_MAX))

    oh = int(out_h)
    ow = max(48, int(round(oh * ratio)))
    dst = np.array([[0, 0], [ow - 1, 0], [ow - 1, oh - 1], [0, oh - 1]], dtype=np.float32)
    M = cv2.getPerspectiveTransform(q, dst)
    # 用双三次插值 + 边缘复制，避免采样到图外黑边
    out = cv2.warpPerspective(img, M, (ow, oh), flags=cv2.INTER_CUBIC,
                              borderMode=cv2.BORDER_REPLICATE)
    return out, ratio


# ----------------------------------------------------------------------------
# 5. 增强
# ----------------------------------------------------------------------------
def enhance_plate(img, clahe_clip=2.0, glare_thr=225, unsharp=True):
    """CLAHE 局部对比度 + 强光抑制 + USM 锐化"""
    out = img.copy()

    # 强光抑制：夜间反光会把字符糊掉，压一下高亮区
    if glare_thr < 255:
        hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV)
        v = hsv[:, :, 2]
        hi = v > glare_thr
        if hi.mean() > 0.02:                     # 高亮面积超过 2% 才处理
            v = v.astype(np.float32)
            v[hi] = glare_thr + (v[hi] - glare_thr) * 0.45
            hsv[:, :, 2] = np.clip(v, 0, 255).astype(np.uint8)
            out = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    # LAB 亮度通道做 CLAHE，不影响色相（蓝牌/绿牌颜色判定还要用）
    lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    mean_l = float(l.mean())
    if mean_l < 90:                              # 偏暗时额外提亮
        l = np.clip(l.astype(np.float32) * (1.0 + (90 - mean_l) / 180.0), 0, 255).astype(np.uint8)
    l = cv2.createCLAHE(clipLimit=clahe_clip, tileGridSize=(8, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2BGR)

    if unsharp:
        blur = cv2.GaussianBlur(out, (0, 0), 1.0)
        out = cv2.addWeighted(out, 1.35, blur, -0.35, 0)
    return out


# ----------------------------------------------------------------------------
# 6. 质量评分
# ----------------------------------------------------------------------------
def plate_quality_score(plate, quad, img_shape, ratio):
    """0~1 的可信度：边宽、面积占比、清晰度（拉普拉斯方差）、比例合理度"""
    gray = cv2.cvtColor(plate, cv2.COLOR_BGR2GRAY)
    sharp = cv2.Laplacian(gray, cv2.CV_32F).var()
    sharp_score = min(1.0, sharp / 600.0)

    q = quad
    w = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2.0
    size_score = min(1.0, w / 90.0)                       # 车牌宽 90px 以上算满分

    h, wimg = img_shape[:2]
    area_ratio = quad_area(q) / float(h * wimg)
    area_score = min(1.0, area_ratio / 0.05)

    ratio_score = 1.0 if 2.9 <= ratio <= 3.7 else max(0.0, 1.0 - abs(ratio - 3.3) / 1.5)

    score = 0.4 * sharp_score + 0.25 * size_score + 0.15 * area_score + 0.2 * ratio_score
    return float(np.clip(score, 0.0, 1.0))


# ----------------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------------
def rectify_plate(img, quad, out_size=(94, 24), out_h=96, refine=False,
                  enhance=False, warp_mode="stretch", return_debug=False):
    """
    用四边形矫正车牌。

    参数
      img        : 原图 BGR
      quad       : (4,2) 四角点，顺序任意
      out_size   : 送给识别网络的尺寸，默认 (94, 24)
      out_h      : warp 时使用的高度，越大越清晰（再降采样到 out_size）
      refine     : 是否做边缘亚像素精修（实测对 LPRNet 略有害，默认关）
      enhance    : 是否做增强（实测白天场景掉点明显，默认关；夜间反光再开）
      warp_mode  : "stretch" 直接拉伸到 out_size（默认，与训练分布一致、实测最准）
                   "ratio"  按实测宽高比 warp 再缩放（保留比例，准确率低约 5~9 个点）
      return_debug: 是否返回中间结果

    返回 dict:
      plate     : (24,94,3) 送识别的小图
      display   : 放大到 200×64 的展示图
      raw       : 未增强的 warp 图
      quad      : 最终使用的四角点（可能已被精修）
      refined   : 是否精修成功
      quality   : 0~1 质量分
      ratio     : 实测宽高比
      ok        : 是否可用
      reason    : 不可用原因
    """
    img = np.ascontiguousarray(img)
    q = order_quad(quad)

    ok, reason, info = quad_quality(q, img.shape)
    if not ok:
        return {"ok": False, "reason": reason, "plate": None, "display": None,
                "raw": None, "quad": q, "refined": False, "quality": 0.0,
                "ratio": info.get("ratio", 0.0)}

    # 角点轻微越界时不放弃，clamp 到图内再做精修
    h, w = img.shape[:2]
    q_in = q.copy()
    q_in[:, 0] = np.clip(q_in[:, 0], 0, w - 1)
    q_in[:, 1] = np.clip(q_in[:, 1], 0, h - 1)

    refined = False
    if refine:
        q_new, refined = refine_quad(img, q_in)
        if refined:
            ok2, _, _ = quad_quality(order_quad(q_new), img.shape)
            if ok2:
                q_in = order_quad(q_new)
            else:
                refined = False

    if warp_mode == "stretch":
        # 单步透视变换直接拉到 out_size（与 LPRNet 训练时的 cv2.resize 分布一致）
        qw = (np.linalg.norm(q_in[1] - q_in[0]) + np.linalg.norm(q_in[2] - q_in[3])) / 2.0
        qh = (np.linalg.norm(q_in[3] - q_in[0]) + np.linalg.norm(q_in[2] - q_in[1])) / 2.0
        ratio = float(qw / max(qh, 1e-6))
        ow, oh = int(out_size[0]), int(out_size[1])
        dst = np.array([[0, 0], [ow - 1, 0], [ow - 1, oh - 1], [0, oh - 1]], dtype=np.float32)
        M = cv2.getPerspectiveTransform(q_in.astype(np.float32), dst)
        warp = cv2.warpPerspective(img, M, (ow, oh), flags=cv2.INTER_CUBIC,
                                   borderMode=cv2.BORDER_REPLICATE)
        raw = warp.copy()
        if enhance:
            warp = enhance_plate(warp)
        plate = warp
        display = cv2.resize(warp, (200, 64), interpolation=cv2.INTER_CUBIC)
    else:
        warp, ratio = warp_quad(img, q_in, out_h=out_h)
        raw = warp.copy()
        if enhance:
            warp = enhance_plate(warp)
        plate = cv2.resize(warp, tuple(out_size), interpolation=cv2.INTER_AREA)
        display = cv2.resize(warp, (200, 64), interpolation=cv2.INTER_CUBIC)

    quality = plate_quality_score(plate, q_in, img.shape, min(ratio, RATIO_MAX))

    result = {"ok": True, "reason": "ok", "plate": plate, "display": display,
              "raw": raw, "quad": q_in, "refined": refined,
              "quality": quality, "ratio": ratio}
    if return_debug:
        result["warp"] = warp
    return result


def rectify_plate_from_bbox(img, bbox, out_size=(94, 24), **kwargs):
    """HBB 框兼容入口：框本身当四边形用（无倾斜信息，效果等同直接裁剪）"""
    x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    quad = np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.float32)
    return rectify_plate(img, quad, out_size=out_size, **kwargs)


# ----------------------------------------------------------------------------
# 自测
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        print("用法: python plate_rectify.py <图片路径>")
        raise SystemExit(0)

    im = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = im.shape[:2]
    quad = np.array([[w * 0.2, h * 0.6], [w * 0.6, h * 0.58],
                     [w * 0.62, h * 0.72], [w * 0.19, h * 0.74]], dtype=np.float32)
    r = rectify_plate(im, quad)
    print(f"ok={r['ok']} refined={r['refined']} ratio={r['ratio']:.2f} quality={r['quality']:.3f}")
