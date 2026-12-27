# encoding:utf-8
# 必须在 torch 之前加载 onnxruntime，避免 Windows 下 OpenMP 运行库冲突导致进程崩溃
try:
    import onnxruntime  # noqa: F401
except Exception:
    pass
import cv2
from PyQt6.QtGui import QPixmap, QImage
import numpy as np
from PIL import Image,ImageDraw,ImageFont
import csv
import pandas as pd
import os
import threading
import torch
# 替代QtFusion的abs_path函数
def abs_path(path):
    return os.path.abspath(path)
from PlateEnhancement import enhance_blurry_plate, correct_plate_perspective_enhanced, create_comparison_image, correct_plate_skew_advanced, correct_plate_rotation, correct_plate_simple
from PlateColorModel import detect_dominant_color
import platform
import math

pd.set_option('mode.chained_assignment', None)

# 车牌标注的字体
fontC = None

def get_font_path():
    """
    尝试多种方法找到合适的中文字体，优先使用系统字体
    """
    font_paths = []

    # 1. Windows系统常见中文字体（优先使用）
    if platform.system() == 'Windows':
        windows_font_paths = [
            os.path.join(os.environ.get('SYSTEMROOT', 'C:\\Windows'), 'Fonts', 'msyh.ttc'),    # 微软雅黑
            os.path.join(os.environ.get('SYSTEMROOT', 'C:\\Windows'), 'Fonts', 'simhei.ttf'),  # 黑体
            os.path.join(os.environ.get('SYSTEMROOT', 'C:\\Windows'), 'Fonts', 'simsun.ttc'),   # 宋体
        ]
        font_paths.extend(windows_font_paths)

    # 2. Linux系统常见中文字体
    elif platform.system() == 'Linux':
        linux_font_paths = [
            '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
            '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
            '/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc',
        ]
        font_paths.extend(linux_font_paths)

    # 3. macOS系统常见中文字体
    elif platform.system() == 'Darwin':
        mac_font_paths = [
            '/System/Library/Fonts/PingFang.ttc',
            '/System/Library/Fonts/STHeiti Light.ttc',
            '/Library/Fonts/Arial Unicode.ttf',
        ]
        font_paths.extend(mac_font_paths)

    # 4. 项目中的Font目录（作为备选）
    project_font_paths = [
        os.path.join('Font', 'simhei.ttf'),
        os.path.join('Font', 'platech.ttf'),  # 项目中的字体
    ]
    font_paths.extend(project_font_paths)

    # 5. 检查当前目录下的其他可能字体
    for font_file in ['simsun.ttc', 'simhei.ttf', 'msyh.ttc', 'platech.ttf']:
        if os.path.exists(font_file):
            font_paths.append(font_file)

    # 尝试每个字体路径，并测试是否支持中文
    for font_path in font_paths:
        if os.path.exists(font_path):
            try:
                # 测试字体是否能加载并支持中文
                test_font = ImageFont.truetype(font_path, 20)
                # 简单测试中文字符
                test_font.getbbox('吉')
                print(f"Found suitable Chinese font: {font_path}")
                return font_path
            except Exception as e:
                print(f"Font {font_path} test failed: {e}")
                continue

    print("Warning: No suitable Chinese font found")
    return None

# 初始化字体
def init_font():
    global fontC
    if fontC is None:
        font_path = get_font_path()
        if font_path:
            try:
                fontC = ImageFont.truetype(font_path, 20)
                print(f"Successfully loaded font: {font_path}")
            except Exception as e:
                print(f"Failed to load font {font_path}: {e}")
                fontC = None

        # 如果主字体加载失败，尝试项目中的字体
        if fontC is None:
            try:
                fontC = ImageFont.truetype("Font/platech.ttf", 20)
                print("Successfully loaded Font/platech.ttf")
            except Exception as e:
                print(f"Failed to load Font/platech.ttf: {e}")

                # 尝试系统字体
                try:
                    if platform.system() == 'Windows':
                        # 尝试Windows系统字体
                        system_fonts = [
                            os.path.join(os.environ.get('SYSTEMROOT', 'C:\\Windows'), 'Fonts', 'simhei.ttf'),
                            os.path.join(os.environ.get('SYSTEMROOT', 'C:\\Windows'), 'Fonts', 'simsun.ttc'),
                            os.path.join(os.environ.get('SYSTEMROOT', 'C:\\Windows'), 'Fonts', 'msyh.ttc'),
                        ]
                        for sys_font in system_fonts:
                            if os.path.exists(sys_font):
                                try:
                                    fontC = ImageFont.truetype(sys_font, 20)
                                    print(f"Successfully loaded system font: {sys_font}")
                                    break
                                except:
                                    continue

                    # 如果还是没有找到合适的字体，使用默认字体但给出警告
                    if fontC is None:
                        fontC = ImageFont.load_default()
                        print("Warning: Using default font, Chinese characters may not display correctly")

                except Exception as e:
                    fontC = ImageFont.load_default()
                    print(f"Warning: All font loading attempts failed, using default font: {e}")

    return fontC

# 绘图展示
def cv_show(name,img):
	cv2.imshow(name, img)
	cv2.waitKey(0)
	cv2.destroyAllWindows()


def drawRectBox(image, rect, addText, font=None):
    """
    车牌识别，绘制矩形框与结果
    :param image: 原始图像
    :param rect: 矩形框坐标
    :param addText:车牌号
    :param font: 字体，如果为None则使用默认字体
    :return:
    """
    # 确保字体已初始化
    if font is None:
        font = init_font()
    
    # 确保rect坐标是整数
    rect = [int(round(rect[0])), int(round(rect[1])), int(round(rect[2])), int(round(rect[3]))]
    
    # 绘制车牌位置方框
    cv2.rectangle(image, (rect[0], rect[1]), (rect[2] + 15, rect[3] + 15), (0, 0, 255), 2)
    
    # 绘制字体背景框
    cv2.rectangle(image, (rect[0] - 1, rect[1] - 25), (rect[0] + 120, rect[1]), (0, 0, 255), -1, cv2.LINE_AA)
    
    try:
        # 使用PIL绘制中文
        img = Image.fromarray(image)
        draw = ImageDraw.Draw(img)

        # 检查字体是否支持中文字符（兼容 Pillow 10+ 移除 getsize 的情况）
        if font and hasattr(font, 'getbbox'):
            try:
                test_text = addText[:1] if addText else "测"
                font.getbbox(test_text)
                draw.text((rect[0] + 1, rect[1] - 25), addText, (255, 255, 255), font=font)
            except Exception as font_error:
                print(f"Font rendering error: {font_error}")
                # 如果字体不支持，尝试重新初始化字体
                font = init_font()
                draw.text((rect[0] + 1, rect[1] - 25), addText, (255, 255, 255), font=font)
        else:
            draw.text((rect[0] + 1, rect[1] - 25), addText, (255, 255, 255), font=font)

        imagex = np.array(img)
        return imagex
    except Exception as e:
        print(f"PIL drawing error: {e}")
        # 如果PIL绘制出错，使用OpenCV绘制文本（作为备选）
        # 对于中文字符，显示原始文本而不是"License Plate"
        try:
            # 尝试显示车牌号的ASCII部分
            ascii_text = ''.join(c for c in addText if ord(c) < 128) if addText else "Plate"
            cv2.putText(image, ascii_text, (rect[0] + 1, rect[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        except:
            cv2.putText(image, "License Plate", (rect[0] + 1, rect[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        return image

def info_entry_detect(img):
    """
    使用 HyperLPR3 识别车牌号
    :param img: 输入图像
    :return: (标注图像, 车牌号, [x1, y1, x2, y2])
    """
    with inference_lock:
        catcher = initialize_hyperlpr()
        res_all = catcher(img)
        if not res_all:
            return img, None, None
        # hyperlpr3 返回 [plate_code, rec_confidence, plate_type, [x1, y1, x2, y2]]
        res = res_all[0][0]
        boxes = [int(round(v)) for v in res_all[0][3][:4]]
        try:
            LAST_PERF_STATS['rec_conf'] = float(res_all[0][1])
        except Exception:
            pass
        image = drawRectBox(img, boxes, res)
        return image, res, boxes

# 初始化模型与并发锁
plate_detector = None
transformer_detector = None
obb_detector = None
# 最近一次推理的性能指标（置信度 / 运行设备），供识别页深度学习性能面板读取
LAST_PERF_STATS = {}
_hyperlpr_catcher = None
_model_init_lock = threading.Lock()
inference_lock = threading.RLock()

def initialize_yolo_lprnet():
    """
    初始化YOLO车牌检测器和LPRNet识别模型（线程安全懒加载）
    """
    global plate_detector
    if plate_detector is None:
        with _model_init_lock:
            if plate_detector is None:
                from YOLOv8v5PlateModel import YOLOv8v5PlateDetector
                detector = YOLOv8v5PlateDetector()
                yolo_model_path = abs_path('weights/best-yolov8n.pt')
                lpr_model_path = abs_path('weights/Final_LPRNet_model.pth')
                detector.load_model(yolo_model_path, lpr_model_path)
                plate_detector = detector
    return plate_detector

def initialize_chinese_lpr_transformer():
    """
    初始化Chinese LPR Transformer车牌识别模型（线程安全懒加载）
    """
    global transformer_detector
    if transformer_detector is None:
        with _model_init_lock:
            if transformer_detector is None:
                from ChineseLPRTransformerModel import ChineseLPRTransformerDetector
                detector = ChineseLPRTransformerDetector()
                yolo_model_path = abs_path('weights/best-yolov8n.pt')
                lpr_model_path = abs_path('chinese-lpr-transformer-main/last_model.pth')
                detector.load_model(yolo_model_path, lpr_model_path)
                transformer_detector = detector
    return transformer_detector

def initialize_hyperlpr():
    """初始化 HyperLPR3 识别器（线程安全懒加载）"""
    global _hyperlpr_catcher
    if _hyperlpr_catcher is None:
        with _model_init_lock:
            if _hyperlpr_catcher is None:
                import hyperlpr3 as lpr3
                _hyperlpr_catcher = lpr3.LicensePlateCatcher(
                    inference=lpr3.INFER_ONNX_RUNTIME,
                    detect_level=lpr3.DETECT_LEVEL_LOW,
                )
    return _hyperlpr_catcher

def initialize_obb_lprnet():
    """
    初始化 YOLO-OBB 检测器 + LPRNet 识别器（线程安全懒加载）
    OBB 模型：第二轮全量训练 ccpd2019_obb（mAP50 0.990 / mAP50-95 0.939）
    LPRNet：yolov8-lprnet-plate 的 best_LPRNet_model.pth（整牌准确率 0.9745）
    """
    global obb_detector
    if obb_detector is None:
        with _model_init_lock:
            if obb_detector is None:
                from OBBPlateDetector import OBBPlateDetector, DEFAULT_OBB_WEIGHTS, DEFAULT_LPR_WEIGHTS
                detector = OBBPlateDetector()
                detector.load_model(DEFAULT_OBB_WEIGHTS, DEFAULT_LPR_WEIGHTS)
                obb_detector = detector
    return obb_detector

def draw_obb_plate(image, quad, label="", color=(0, 255, 0)):
    """只画 OBB 旋转四边框与角点，不画水平外接框"""
    try:
        pts = np.asarray(quad, dtype=np.int32).reshape(4, 2)
        out = image.copy()
        cv2.polylines(out, [pts.reshape(-1, 1, 2)], True, color, 2, cv2.LINE_AA)
        for px, py in pts:
            cv2.circle(out, (int(px), int(py)), 4, (0, 0, 255), -1, cv2.LINE_AA)
        if label:
            tx = max(0, int(pts[:, 0].min()))
            ty = max(0, int(pts[:, 1].min()) - 30)
            try:
                out = cv2AddChineseText(out, label, (tx, ty), (0, 255, 0), 24)
            except Exception:
                cv2.putText(out, str(label), (tx, max(20, ty + 20)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        return out
    except Exception:
        return image

def _draw_obb_quad(image, quad, color=(0, 255, 0)):
    """画出旋转四边框（OBB 的实际输出），比水平框更能反映真实贴合度"""
    return draw_obb_plate(image, quad, label="", color=color)

def _make_obb_comparison(crop, corrected, text=""):
    """原框内截图 vs 矫正结果的上下对比图（高度统一）"""
    if crop is None or corrected is None or crop.size == 0:
        return None
    h = 120
    def _fit(img):
        scale = h / max(img.shape[0], 1)
        w = max(int(img.shape[1] * scale), 1)
        return cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC)
    top, bot = _fit(crop), _fit(corrected)
    width = max(top.shape[1], bot.shape[1])
    def _pad(img):
        out = np.zeros((h, width, 3), dtype=np.uint8)
        out[:, :img.shape[1]] = img
        return out
    return np.vstack([_pad(top), _pad(bot)])

def correct_plate_perspective(img, bbox):
    """
    车牌透视矫正函数
    :param img: 原始图像
    :param bbox: 车牌边界框 [x1, y1, x2, y2]
    :return: 矫正后的车牌图像
    """
    try:
        x1, y1, x2, y2 = bbox
        # 提取车牌区域
        plate_roi = img[y1:y2, x1:x2]
        
        # 如果车牌区域太小，直接返回调整大小后的图像
        if plate_roi.shape[0] < 20 or plate_roi.shape[1] < 50:
            return cv2.resize(plate_roi, (200, 60))
        
        # 转换为灰度图进行边缘检测
        gray = cv2.cvtColor(plate_roi, cv2.COLOR_BGR2GRAY)
        
        # 高斯模糊
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        
        # 边缘检测
        edges = cv2.Canny(blurred, 50, 150)
        
        # 查找轮廓
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        # 寻找最大的矩形轮廓
        max_area = 0
        best_contour = None
        
        for contour in contours:
            # 轮廓近似
            epsilon = 0.02 * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)
            
            # 如果是四边形且面积足够大
            if len(approx) == 4:
                area = cv2.contourArea(contour)
                if area > max_area and area > 500:  # 最小面积阈值
                    max_area = area
                    best_contour = approx
        
        # 如果找到了合适的四边形轮廓，进行透视变换
        if best_contour is not None:
            # 获取四个角点
            pts = best_contour.reshape(4, 2).astype(np.float32)
            
            # 对角点进行排序：左上、右上、右下、左下
            rect = order_points(pts)
            
            # 计算目标矩形的宽度和高度
            width = max(np.linalg.norm(rect[0] - rect[1]), np.linalg.norm(rect[2] - rect[3]))
            height = max(np.linalg.norm(rect[1] - rect[2]), np.linalg.norm(rect[3] - rect[0]))
            
            # 确保宽高比合理（车牌通常是长方形）
            if width / height < 2:  # 如果宽高比太小，调整高度
                height = width / 3.5
            
            # 目标点（矫正后的矩形）
            dst = np.array([
                [0, 0],
                [width - 1, 0],
                [width - 1, height - 1],
                [0, height - 1]
            ], dtype=np.float32)
            
            # 计算透视变换矩阵
            M = cv2.getPerspectiveTransform(rect, dst)
            
            # 应用透视变换
            corrected = cv2.warpPerspective(plate_roi, M, (int(width), int(height)))
            
            # 调整到标准尺寸
            corrected = cv2.resize(corrected, (200, 60))
            
            return corrected
        else:
            # 如果没有找到合适的轮廓，直接调整大小
            return cv2.resize(plate_roi, (200, 60))
            
    except Exception as e:
        # 如果矫正失败，返回原始调整大小后的图像
        try:
            x1, y1, x2, y2 = bbox
            plate_roi = img[y1:y2, x1:x2]
            return cv2.resize(plate_roi, (200, 60))
        except:
            # 创建一个空白图像作为备选
            return np.zeros((60, 200, 3), dtype=np.uint8)


def correct_plate_perspective_with_enhancement(img, bbox):
    """
    增强版车牌透视矫正函数，包含旋转矫正功能
    :param img: 原始图像
    :param bbox: 车牌边界框 [x1, y1, x2, y2]
    :return: (矫正后的车牌图像, 原始车牌图像, 对比图像)
    """
    try:
        x1, y1, x2, y2 = bbox
        # 提取车牌区域
        plate_roi = img[y1:y2, x1:x2]

        # 如果车牌区域太小，直接返回调整大小后的图像
        if plate_roi.shape[0] < 20 or plate_roi.shape[1] < 50:
            original_resized = cv2.resize(plate_roi, (200, 60))
            enhanced_resized = enhance_blurry_plate(original_resized)
            comparison = create_comparison_image(original_resized, enhanced_resized)
            return enhanced_resized, original_resized, comparison

        # 步骤1: 先进行简单的旋转校正
        rotation_corrected = correct_plate_simple(plate_roi)
        
        # 步骤2: 使用原来的增强版透视矫正算法
        corrected = correct_plate_perspective_enhanced(img, bbox)
        
        # 步骤3: 对矫正后的图像再次进行旋转校正
        final_corrected = correct_plate_rotation(corrected)

        # 创建原始车牌图像用于对比
        original_resized = cv2.resize(plate_roi, (200, 60))

        # 创建对比图像，显示矫正前后的效果
        comparison = create_comparison_image(original_resized, final_corrected, "原始", "增强")

        return final_corrected, original_resized, comparison

    except Exception as e:
        print(f"车牌矫正处理失败: {e}")
        # 如果矫正失败，返回原始调整大小后的图像
        try:
            x1, y1, x2, y2 = bbox
            plate_roi = img[y1:y2, x1:x2]
            original_resized = cv2.resize(plate_roi, (200, 60))
            enhanced_resized = enhance_blurry_plate(original_resized)
            comparison = create_comparison_image(original_resized, enhanced_resized)
            return enhanced_resized, original_resized, comparison
        except:
            # 创建一个空白图像作为备选
            blank = np.zeros((60, 200, 3), dtype=np.uint8)
            return blank, blank, blank


def order_points(pts):
    """
    对四个点进行排序：左上、右上、右下、左下
    """
    rect = np.zeros((4, 2), dtype=np.float32)
    
    # 计算点的和，最小的是左上角，最大的是右下角
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]  # 左上
    rect[2] = pts[np.argmax(s)]  # 右下
    
    # 计算点的差，最小的是右上角，最大的是左下角
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]  # 右上
    rect[3] = pts[np.argmax(diff)]  # 左下
    
    return rect

def info_entry_detect_yolo(img):
    """
    使用YOLO+LPRNet识别车牌号
    :param img: 输入图像
    :return: 标注后的图像，车牌号，车牌区域，矫正后的车牌图像
    """
    # 确保模型已初始化
    detector = initialize_yolo_lprnet()

    # 预处理图像
    processed_img = detector.preprocess(img.copy())

    # 进行预测
    results = detector.predict(processed_img)

    # 后处理结果
    processed_results = detector.postprocess(results)

    # 如果没有检测到车牌
    if not processed_results or not any('plate_number' in result and result['plate_number'] for result in processed_results):
        return img, None, None, None

    # 获取第一个有效的车牌结果
    for result in processed_results:
        if 'plate_number' in result and result['plate_number']:
            plate_number = result['plate_number']
            bbox = result['bbox']
            # 转换bbox格式为与HyperLPR兼容的格式 [x1, y1, x2, y2]
            boxes = [bbox[0], bbox[1], bbox[2], bbox[3]]

            # 进行车牌透视矫正和增强
            corrected_plate, original_plate, comparison_image = correct_plate_perspective_with_enhancement(img, boxes)

            # 绘制车牌框和文字
            font = init_font()  # 确保初始化了字体
            image = drawRectBox(img, boxes, plate_number, font)
            return image, plate_number, boxes, corrected_plate, original_plate, comparison_image

    # 如果所有结果都无效
    return img, None, None, None, None, None

def info_entry_detect_yolo_with_color(img):
    """
    使用YOLO+LPRNet识别车牌号和颜色
    :param img: 输入图像
    :return: 标注后的图像，车牌号，车牌区域，矫正后的车牌图像，车牌颜色
    """
    # 确保模型已初始化
    detector = initialize_yolo_lprnet()

    # 预处理图像
    processed_img = detector.preprocess(img.copy())

    # 进行预测
    results = detector.predict(processed_img)

    # 后处理结果
    processed_results = detector.postprocess(results)

    # 如果没有检测到车牌
    if not processed_results or not any('plate_number' in result and result['plate_number'] for result in processed_results):
        return img, None, None, None, None

    # 获取第一个有效的车牌结果
    for result in processed_results:
        if 'plate_number' in result and result['plate_number']:
            plate_number = result['plate_number']
            plate_color = result.get('plate_color', '未知')  # 获取车牌颜色
            bbox = result['bbox']
            # 转换bbox格式为与HyperLPR兼容的格式 [x1, y1, x2, y2]
            boxes = [bbox[0], bbox[1], bbox[2], bbox[3]]

            # 进行车牌透视矫正和增强
            corrected_plate, original_plate, comparison_image = correct_plate_perspective_with_enhancement(img, boxes)

            # 绘制车牌框和文字（包含颜色信息）
            font = init_font()  # 确保初始化了字体
            display_text = f"{plate_number} ({plate_color})"
            image = drawRectBox(img, boxes, display_text, font)
            return image, plate_number, boxes, corrected_plate, plate_color, original_plate, comparison_image

    # 如果所有结果都无效
    return img, None, None, None, None, None, None

def info_entry_detect_transformer(img):
    """
    使用Chinese LPR Transformer识别车牌号和颜色
    :param img: 输入图像
    :return: 标注后的图像，车牌号，车牌区域，矫正后的车牌图像，车牌颜色
    """
    # 确保模型已初始化
    detector = initialize_chinese_lpr_transformer()

    # 预处理图像
    processed_img = detector.preprocess(img.copy())

    # 进行预测
    results = detector.predict(processed_img)

    # 后处理结果
    processed_results = detector.postprocess(results)

    # 如果没有检测到车牌
    if not processed_results or not any('plate_number' in result and result['plate_number'] for result in processed_results):
        return img, None, None, None, None

    # 获取第一个有效的车牌结果
    for result in processed_results:
        if 'plate_number' in result and result['plate_number']:
            plate_number = result['plate_number']
            plate_color = result.get('plate_color', '未知')  # 获取车牌颜色
            bbox = result['bbox']
            # 转换bbox格式为与HyperLPR兼容的格式 [x1, y1, x2, y2]
            boxes = [bbox[0], bbox[1], bbox[2], bbox[3]]

            # 进行车牌透视矫正和增强
            corrected_plate, original_plate, comparison_image = correct_plate_perspective_with_enhancement(img, boxes)

            # 绘制车牌框和文字（包含颜色信息）
            font = init_font()  # 确保初始化了字体
            display_text = f"{plate_number} ({plate_color})"
            image = drawRectBox(img, boxes, display_text, font)
            return image, plate_number, boxes, corrected_plate, plate_color, original_plate, comparison_image

    # 如果所有结果都无效
    return img, None, None, None, None, None, None

def info_entry_detect_obb(img):
    """
    使用 YOLO-OBB + LPRNet 识别车牌号和颜色
    返回 8 元组：
    (标注图像, 车牌号, 水平外接框[仅业务裁剪用], 矫正后车牌, 车牌颜色, 原始车牌块, 对比图, OBB四角点)
    标注图像本身只画旋转四边框，不画水平框。
    """
    detector = initialize_obb_lprnet()

    processed_img = detector.preprocess(img.copy())
    results = detector.predict(processed_img)
    processed_results = detector.postprocess(results)

    try:
        dev_str = str(getattr(detector, 'device', 'cpu'))
        LAST_PERF_STATS['device'] = 'GPU' if 'cuda' in dev_str.lower() else 'CPU'
    except Exception:
        LAST_PERF_STATS['device'] = 'CPU'

    if not processed_results:
        return img, None, None, None, None, None, None, None

    for result in processed_results:
        try:
            LAST_PERF_STATS['det_conf'] = round(float(result.get('score') or 0.0), 4)
            if result.get('plate_conf') is not None:
                LAST_PERF_STATS['rec_conf'] = round(float(result.get('plate_conf') or 0.0), 4)
        except Exception:
            pass
        if not result.get('plate_number'):
            continue
        plate_number = result['plate_number']
        plate_color = result.get('plate_color', '未知')
        boxes = [int(round(v)) for v in result['bbox']]
        corrected_plate = result.get('corrected')
        original_plate = result.get('raw')
        quad = result.get('quad')

        x1, y1, x2, y2 = boxes
        crop = img[max(0, y1):y2, max(0, x1):x2]
        comparison_image = _make_obb_comparison(crop, corrected_plate)

        image = draw_obb_plate(img, quad, f"{plate_number} ({plate_color})")
        return (image, plate_number, boxes, corrected_plate, plate_color,
                original_plate, comparison_image, quad)

    # 只检测到框但没识别出字符，也把旋转框画出来
    first = processed_results[0]
    image = draw_obb_plate(img, first.get('quad'))
    return image, None, None, None, None, None, None, first.get('quad')

def detect_plate_with_algorithm(img, algorithm="YOLO+LPRNet"):
    """
    使用指定算法进行车牌识别的统一接口
    :param img: 输入图像
    :param algorithm: 算法名称 ("YOLO+LPRNet", "HyperLPR", "Chinese LPR Transformer")
    :return: 统一格式的识别结果
    """
    try:
        LAST_PERF_STATS.clear()
        LAST_PERF_STATS['algorithm'] = algorithm
        with inference_lock:
            if algorithm == "YOLO+LPRNet":
                res = info_entry_detect_yolo_with_color(img)
            elif algorithm == "YOLO-OBB+LPRNet":
                res = info_entry_detect_obb(img)
            elif algorithm == "HyperLPR":
                image, plate_number, boxes = info_entry_detect(img)
                if plate_number and boxes:
                    try:
                        x1, y1, x2, y2 = boxes
                        cutout = img[y1:y2, x1:x2]
                        plate_color = detect_dominant_color(cv2.resize(cutout, (94, 24)))
                    except Exception:
                        plate_color = "未知"
                    corrected_plate, original_plate, comparison_image = correct_plate_perspective_with_enhancement(img, boxes)
                    res = (image, plate_number, boxes, corrected_plate, plate_color, original_plate, comparison_image)
                else:
                    res = (image, None, None, None, None, None, None)
            elif algorithm == "Chinese LPR Transformer":
                res = info_entry_detect_transformer(img)
            else:
                print(f"未知算法: {algorithm}")
                return img, None, None, None, None, None, None

            # 所有算法统一做车牌格式兜底，避免 6 位/乱码串触发道闸或写库
            from plate_validate import validate_plate
            if len(res) > 1 and res[1] and not validate_plate(res[1]):
                print(f"[格式校验] 拦截非法车牌串「{res[1]}」（算法 {algorithm}）")
                res = tuple([img] + [None] * (len(res) - 1))
            return res
    except Exception as e:
        print(f"算法 {algorithm} 执行出错: {str(e)}")
        return img, None, None, None, None, None, None

def img_cvread(path):
    """
    安全读取图像，处理中文路径问题
    """
    try:
        # 尝试使用imdecode方式读取
        img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            # 备选方案
            img = cv2.imread(path)
        return img
    except Exception as e:
        print(f"Error reading image {path}: {str(e)}")
        return None


def draw_boxes(img, boxes):
    for each in boxes:
        x1 = each[0]
        y1 = each[1]
        x2 = each[2]
        y2 = each[3]
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 0), 2)
    return img


def cvimg_to_qpiximg(cvimg):

    height, width, depth = cvimg.shape
    cvimg = cv2.cvtColor(cvimg, cv2.COLOR_BGR2RGB)
    qimg = QImage(cvimg.data, width, height, width * depth, QImage.Format.Format_RGB888)
    qpix_img = QPixmap(qimg)
    return qpix_img


def save_video():
    # VideoCapture方法是cv2库提供的读取视频方法
    cap = cv2.VideoCapture('sweet.mp4')
    # 设置需要保存视频的格式"xvid"
    # 该参数是MPEG-4编码类型，文件名后缀为.avi
    fourcc = cv2.VideoWriter_fourcc(*'XVID')
    # 设置视频帧频
    fps = cap.get(cv2.CAP_PROP_FPS)
    # 设置视频大小
    size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    # VideoWriter方法是cv2库提供的保存视频方法
    # 按照设置的格式来out输出
    out = cv2.VideoWriter('out.avi', fourcc, fps, size)

    # 确定视频打开并循环读取
    while (cap.isOpened()):
        # 逐帧读取，ret返回布尔值
        # 参数ret为True 或者False,代表有没有读取到图片
        # frame表示截取到一帧的图片
        ret, frame = cap.read()
        if ret == True:
            # 垂直翻转矩阵
            frame = cv2.flip(frame, 0)

            out.write(frame)

            cv2.imshow('frame', frame)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
        else:
            break

    # 释放资源
    cap.release()
    out.release()
    # 关闭窗口
    cv2.destroyAllWindows()


# 封装函数:图片上显示中文
def cv2AddChineseText(img, text, position, textColor=(0, 255, 0), textSize=50):
    if (isinstance(img, np.ndarray)):  # 判断是否OpenCV图片类型
        img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    # 创建一个可以在给定图像上绘图的对象
    draw = ImageDraw.Draw(img)
    # 字体的格式
    fontStyle = ImageFont.truetype(
        "simsun.ttc", textSize, encoding="utf-8")
    # 绘制文本
    draw.text(position, text, textColor, font=fontStyle)
    # 转换回OpenCV格式
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)


def insert_rows(path, lines ,header):
    """
    将n行数据写入csv文件
    :param path:
    :param lines:
    :return:
    """
    no_header = False
    if not os.path.exists(path):
        no_header = True
        start_num = 1
    else:
        start_num = len(open(path, encoding='utf-8').readlines())

    csv_head = header
    with open(path, 'a', newline='', encoding='utf-8') as f:
        csv_write = csv.writer(f)
        if no_header:
            csv_write.writerow(csv_head)  # 写入表头

        for each_list in lines:
            # 添加序号
            each_list = [start_num] + each_list
            csv_write.writerow(each_list)
            # 序号 + 1
            start_num += 1


def creat_csv(path,header=None):
    """
    创建csv文件
    :param path: 文件路径
    :param header: 文件头
    :return:
    """
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(header)

def read_csv(path):
    """
    读取csv文件
    :param path:
    :return:
    """
    # 尝试使用常见的编码方式读取文件
    encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb18030']
    for encoding in encodings:
        try:
            return pd.read_csv(path, sep=',', encoding=encoding)
        except Exception:
            continue

    if path.endswith('clock_in_records.csv'):
        return pd.DataFrame(columns=['序号', '车辆牌照', '车牌颜色', '进入时间', '外出时间', '车辆类型'])
    return pd.DataFrame(columns=['序号', '车辆牌照', '车牌颜色', '照片路径', '登记日期', '截止日期', '业主姓名', '业主电话', '业主地址', '修改时间'])


def save_csv_data(df, path):
    """
    保存修改后的识别数据
    :param df:
    :param path:
    :return:
    """
    df['序号'] = range(1, len(df) + 1)
    df.to_csv(path, index=False, encoding='utf-8')

def get_remaining_num(pd_dada):
    """
    计算剩余车位数
    :param pd_dada:
    :return:
    """
    df1 = pd_dada.groupby(['车辆牌照'])['序号'].count()
    # 数据库中已进入车辆 + 当前进入1辆车
    entry_num = sum(df1 % 2 == 1) + 1
    return entry_num