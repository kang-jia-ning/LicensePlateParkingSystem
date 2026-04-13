import cv2
import numpy as np
import os

# 替代QtFusion的abs_path函数
def abs_path(path):
    return os.path.abspath(path)


def enhance_image_for_color_detection(img):
    """
    增强图像以提高颜色识别准确性
    """
    # 检查输入图像是否有效
    if img is None or img.size == 0 or img.shape[0] == 0 or img.shape[1] == 0:
        return img
    
    try:
        # 转换为LAB颜色空间进行亮度调整
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)

        # 应用CLAHE（对比度限制自适应直方图均衡化）到L通道
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l = clahe.apply(l)

        # 合并通道并转换回BGR
        enhanced = cv2.merge([l, a, b])
        enhanced = cv2.cvtColor(enhanced, cv2.COLOR_LAB2BGR)

        # 轻微的高斯模糊以减少噪声
        enhanced = cv2.GaussianBlur(enhanced, (3, 3), 0)

        return enhanced
    except Exception as e:
        print(f"图像增强出错: {str(e)}")
        return img


def detect_dominant_color_improved(img):
    """
    改进的车牌颜色识别算法
    """
    # 图像增强
    enhanced_img = enhance_image_for_color_detection(img)

    # 将BGR图像转换为HSV颜色空间
    hsv = cv2.cvtColor(enhanced_img, cv2.COLOR_BGR2HSV)

    # 改进的颜色范围定义 - 更宽松和准确的范围
    color_ranges = {
        '黑色': [
            ((0, 0, 0), (180, 255, 40)),  # 主要黑色范围
        ],
        '蓝色': [
            ((100, 120, 70), (140, 255, 255)),  # 主要蓝色范围
            ((90, 100, 50), (110, 255, 255)),   # 深蓝色范围
        ],
        '绿色': [
            ((35, 40, 40), (85, 255, 255)),     # 主要绿色范围（更宽）
            ((25, 30, 30), (95, 180, 200)),     # 淡绿色范围
            ((40, 20, 50), (80, 120, 180)),     # 暗绿色范围
        ],
        '白色': [
            ((0, 0, 200), (180, 30, 255)),      # 主要白色范围
            ((0, 0, 180), (180, 40, 255)),      # 稍暗的白色
        ],
        '黄色': [
            ((20, 100, 100), (40, 255, 255)),   # 主要黄色范围
            ((15, 80, 80), (45, 255, 255)),     # 更宽的黄色范围
        ]
    }

    # 初始化颜色占比字典
    color_ratios = {}

    # 为每种颜色计算总占比（多个范围的组合）
    for color, ranges in color_ranges.items():
        total_mask = np.zeros(hsv.shape[:2], dtype=np.uint8)

        for lower, upper in ranges:
            lower = np.array(lower, dtype="uint8")
            upper = np.array(upper, dtype="uint8")

            # 生成颜色掩码
            mask = cv2.inRange(hsv, lower, upper)
            total_mask = cv2.bitwise_or(total_mask, mask)

        # 计算总占比
        ratio = cv2.countNonZero(total_mask) / (img.size / 3)
        color_ratios[color] = ratio

    # 特殊处理：绿色和白色的区分
    green_ratio = color_ratios.get('绿色', 0)
    white_ratio = color_ratios.get('白色', 0)

    # 如果绿色和白色占比都比较高，需要进一步判断
    if green_ratio > 0.1 and white_ratio > 0.1:
        # 使用更严格的绿色检测
        strict_green_lower = np.array([40, 50, 50], dtype="uint8")
        strict_green_upper = np.array([80, 255, 255], dtype="uint8")
        strict_green_mask = cv2.inRange(hsv, strict_green_lower, strict_green_upper)
        strict_green_ratio = cv2.countNonZero(strict_green_mask) / (img.size / 3)

        # 如果严格绿色检测有明显占比，则判断为绿色
        if strict_green_ratio > 0.05:
            color_ratios['绿色'] = strict_green_ratio * 2  # 增加权重

    # 确定占比最高的颜色
    dominant_color = max(color_ratios, key=color_ratios.get)

    # 调试信息（可选）
    # print(f"颜色占比: {color_ratios}")

    return dominant_color


def detect_color_by_rgb_analysis(img):
    """
    基于RGB分析的颜色识别（作为HSV的补充）
    """
    # 计算RGB通道的平均值
    b_mean = np.mean(img[:, :, 0])
    g_mean = np.mean(img[:, :, 1])
    r_mean = np.mean(img[:, :, 2])

    # 计算总亮度
    brightness = (b_mean + g_mean + r_mean) / 3

    # 基于RGB特征判断颜色
    if brightness > 200:  # 高亮度
        if g_mean > r_mean and g_mean > b_mean and g_mean > 180:
            return '绿色'
        elif abs(r_mean - g_mean) < 20 and abs(g_mean - b_mean) < 20:
            return '白色'
    elif brightness < 80:  # 低亮度
        return '黑色'
    elif r_mean > 150 and g_mean > 150 and b_mean < 100:  # 黄色特征
        return '黄色'
    elif b_mean > r_mean and b_mean > g_mean:  # 蓝色特征
        return '蓝色'
    elif g_mean > r_mean and g_mean > b_mean:  # 绿色特征
        return '绿色'

    return None  # 无法确定


def detect_dominant_color_robust(img):
    """
    鲁棒的车牌颜色识别算法 - 结合多种方法
    """
    # 方法1: 改进的HSV分析
    hsv_result = detect_dominant_color_improved(img)

    # 方法2: RGB分析
    rgb_result = detect_color_by_rgb_analysis(img)

    # 方法3: 针对绿色车牌的特殊检测
    def is_green_plate_special(img):
        """特殊的绿色车牌检测"""
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

        # 绿色车牌的多个HSV范围
        green_ranges = [
            ((35, 25, 25), (85, 255, 255)),   # 很宽的绿色范围
            ((40, 15, 30), (80, 200, 200)),   # 淡绿色范围
            ((45, 30, 40), (75, 180, 180)),   # 中等绿色范围
        ]

        total_green_pixels = 0
        total_pixels = img.size / 3

        for lower, upper in green_ranges:
            lower = np.array(lower, dtype="uint8")
            upper = np.array(upper, dtype="uint8")
            mask = cv2.inRange(hsv, lower, upper)
            total_green_pixels += cv2.countNonZero(mask)

        green_ratio = total_green_pixels / total_pixels
        return green_ratio > 0.15  # 如果绿色像素超过15%，认为是绿色车牌

    # 决策逻辑
    if is_green_plate_special(img):
        return '绿色'

    # 如果RGB分析和HSV分析结果一致，使用该结果
    if rgb_result and rgb_result == hsv_result:
        return hsv_result

    # 如果RGB分析检测到绿色，优先使用绿色结果
    if rgb_result == '绿色':
        return '绿色'

    # 否则使用HSV结果
    return hsv_result


def detect_dominant_color(img):
    """
    主要的颜色识别函数 - 使用最鲁棒的算法
    """
    # 检查输入图像是否有效
    if img is None or img.size == 0 or img.shape[0] == 0 or img.shape[1] == 0:
        return "未知"
    
    try:
        return detect_dominant_color_robust(img)
    except Exception as e:
        print(f"颜色检测出错: {str(e)}")
        return "未知"


def debug_color_detection(img, save_debug_images=False):
    """
    调试颜色识别过程，输出详细信息
    """
    print("=== 颜色识别调试信息 ===")

    # 原始图像分析
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)

    print(f"图像尺寸: {img.shape}")
    print(f"HSV统计:")
    print(f"  H (色调) - 平均: {np.mean(h):.1f}, 中位数: {np.median(h):.1f}, 标准差: {np.std(h):.1f}")
    print(f"  S (饱和度) - 平均: {np.mean(s):.1f}, 中位数: {np.median(s):.1f}, 标准差: {np.std(s):.1f}")
    print(f"  V (亮度) - 平均: {np.mean(v):.1f}, 中位数: {np.median(v):.1f}, 标准差: {np.std(v):.1f}")

    # RGB分析
    b_mean, g_mean, r_mean = np.mean(img[:, :, 0]), np.mean(img[:, :, 1]), np.mean(img[:, :, 2])
    print(f"RGB统计:")
    print(f"  R: {r_mean:.1f}, G: {g_mean:.1f}, B: {b_mean:.1f}")

    # 测试各种算法
    hsv_result = detect_dominant_color_improved(img)
    rgb_result = detect_color_by_rgb_analysis(img)
    robust_result = detect_dominant_color_robust(img)

    print(f"识别结果:")
    print(f"  HSV算法: {hsv_result}")
    print(f"  RGB算法: {rgb_result}")
    print(f"  鲁棒算法: {robust_result}")

    if save_debug_images:
        # 保存增强后的图像
        enhanced = enhance_image_for_color_detection(img)
        cv2.imwrite('debug_enhanced.png', enhanced)

        # 保存HSV通道
        cv2.imwrite('debug_h.png', h)
        cv2.imwrite('debug_s.png', s)
        cv2.imwrite('debug_v.png', v)

    return robust_result


# 使用示例
if __name__ == "__main__":
    img_path = abs_path("test_media/color-test2.png")  # 替换为您的图片路径
    if os.path.exists(img_path):
        img = cv2.imread(img_path)  # 读取图像
        if img is not None:
            dominant_color = debug_color_detection(img, save_debug_images=True)  # 调试检测主体颜色
            print(f"\n最终识别颜色: {dominant_color}")  # 打印主体颜色
        else:
            print(f"无法读取图像: {img_path}")
    else:
        print(f"图像文件不存在: {img_path}")

        # 创建测试样本
        print("\n创建测试样本进行验证...")
        test_colors = {
            '绿色': (50, 200, 50),    # 淡绿色
            '白色': (240, 240, 240),  # 白色
            '深绿色': (0, 150, 0),    # 深绿色
        }

        for color_name, bgr_color in test_colors.items():
            test_img = np.full((24, 94, 3), bgr_color, dtype=np.uint8)
            result = detect_dominant_color(test_img)
            print(f"{color_name} -> 识别为: {result}")
