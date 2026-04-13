#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
车牌图像增强和矫正算法
"""

import cv2
import numpy as np


def enhance_plate_image(img):
    """
    增强车牌图像以提高识别准确性
    """
    if img is None or img.size == 0:
        return img
    
    # 1. 去噪处理
    denoised = cv2.fastNlMeansDenoisingColored(img, None, 10, 10, 7, 21)
    
    # 2. 转换到LAB颜色空间进行亮度增强
    lab = cv2.cvtColor(denoised, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    
    # 3. 应用CLAHE到L通道（亮度通道）
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    l = clahe.apply(l)
    
    # 4. 合并通道并转换回BGR
    enhanced = cv2.merge([l, a, b])
    enhanced = cv2.cvtColor(enhanced, cv2.COLOR_LAB2BGR)
    
    # 5. 锐化处理
    kernel = np.array([[-1,-1,-1],
                       [-1, 9,-1],
                       [-1,-1,-1]])
    sharpened = cv2.filter2D(enhanced, -1, kernel)
    
    # 6. 混合原图和锐化图像
    enhanced = cv2.addWeighted(enhanced, 0.7, sharpened, 0.3, 0)
    
    # 7. 伽马校正
    gamma = 1.2
    inv_gamma = 1.0 / gamma
    table = np.array([((i / 255.0) ** inv_gamma) * 255 for i in np.arange(0, 256)]).astype("uint8")
    enhanced = cv2.LUT(enhanced, table)
    
    return enhanced


def enhance_blurry_plate(img):
    """
    专门针对模糊车牌的增强算法
    """
    if img is None or img.size == 0:
        return img
    
    # 1. 检测模糊程度
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur_score = cv2.Laplacian(gray, cv2.CV_64F).var()
    
    # 2. 根据模糊程度选择不同的增强策略
    if blur_score < 100:  # 严重模糊
        # 使用维纳滤波进行去模糊
        enhanced = wiener_filter(img)
    elif blur_score < 300:  # 中等模糊
        # 使用反锐化掩模
        enhanced = unsharp_mask(img)
    else:  # 轻微模糊或清晰
        # 使用标准增强
        enhanced = enhance_plate_image(img)
    
    return enhanced


def wiener_filter(img, noise_var=0.01):
    """
    维纳滤波去模糊
    """
    # 转换为频域
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    f_transform = np.fft.fft2(gray)
    f_shift = np.fft.fftshift(f_transform)
    
    # 创建维纳滤波器
    rows, cols = gray.shape
    crow, ccol = rows // 2, cols // 2
    
    # 创建高斯核作为点扩散函数的估计
    sigma = 1.0
    x = np.arange(-ccol, ccol)
    y = np.arange(-crow, crow)
    X, Y = np.meshgrid(x, y)
    H = np.exp(-(X**2 + Y**2) / (2 * sigma**2))
    
    # 维纳滤波
    H_conj = np.conj(H)
    H_mag_sq = np.abs(H)**2
    wiener = H_conj / (H_mag_sq + noise_var)
    
    # 应用滤波器
    filtered = f_shift * wiener
    f_ishift = np.fft.ifftshift(filtered)
    img_back = np.fft.ifft2(f_ishift)
    img_back = np.abs(img_back)
    
    # 归一化到0-255
    img_back = np.uint8(255 * img_back / np.max(img_back))
    
    # 转换回BGR
    enhanced = cv2.cvtColor(img_back, cv2.COLOR_GRAY2BGR)
    
    return enhanced


def unsharp_mask(img, sigma=1.0, strength=1.5):
    """
    反锐化掩模增强
    """
    # 创建高斯模糊版本
    blurred = cv2.GaussianBlur(img, (0, 0), sigma)
    
    # 创建反锐化掩模
    unsharp = cv2.addWeighted(img, 1 + strength, blurred, -strength, 0)
    
    return unsharp


def correct_plate_perspective_enhanced(img, bbox):
    """
    增强版车牌透视矫正函数
    """
    try:
        x1, y1, x2, y2 = bbox
        # 提取车牌区域
        plate_roi = img[y1:y2, x1:x2]
        
        # 如果车牌区域太小或为空，直接返回默认尺寸图像
        if plate_roi.shape[0] < 20 or plate_roi.shape[1] < 50:
            enhanced = enhance_blurry_plate(plate_roi)
            if enhanced is not None and enhanced.shape[0] > 0 and enhanced.shape[1] > 0:
                return cv2.resize(enhanced, (200, 60))
            else:
                return np.zeros((60, 200, 3), dtype=np.uint8)
        
        # 先进行图像增强
        enhanced_roi = enhance_blurry_plate(plate_roi)
        
        # 转换为灰度图像进行轮廓检测
        gray = cv2.cvtColor(enhanced_roi, cv2.COLOR_BGR2GRAY)
        
        # 使用自适应阈值
        binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
        
        # 形态学操作
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        
        # 查找轮廓
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        if contours:
            # 找到最大的轮廓
            largest_contour = max(contours, key=cv2.contourArea)
            
            # 获取轮廓的最小外接矩形
            rect = cv2.minAreaRect(largest_contour)
            box = cv2.boxPoints(rect)
            box = np.int0(box)
            
            # 计算矩形的宽度和高度
            width = rect[1][0]
            height = rect[1][1]
            
            # 确保宽度大于高度（车牌是横向的）
            if width < height:
                width, height = height, width
            
            # 定义目标矩形的四个角点
            dst = np.array([
                [0, 0],
                [width, 0],
                [width, height],
                [0, height]
            ], dtype="float32")
            
            # 对源点进行排序
            rect = order_points(box.astype("float32"))
            
            # 计算透视变换矩阵
            M = cv2.getPerspectiveTransform(rect, dst)
            
            # 应用透视变换
            corrected = cv2.warpPerspective(enhanced_roi, M, (int(width), int(height)))
            
            # 再次增强矫正后的图像
            corrected = enhance_plate_image(corrected)
            
            # 调整到标准尺寸
            corrected = cv2.resize(corrected, (200, 60))
            
            return corrected
        else:
            # 如果没有找到合适的轮廓，直接调整大小并增强
            enhanced = enhance_plate_image(enhanced_roi)
            if enhanced is not None and enhanced.shape[0] > 0 and enhanced.shape[1] > 0:
                return cv2.resize(enhanced, (200, 60))
            else:
                return np.zeros((60, 200, 3), dtype=np.uint8)
            
    except Exception as e:
        # 如果矫正失败，返回增强后的原始调整大小图像
        try:
            x1, y1, x2, y2 = bbox
            plate_roi = img[y1:y2, x1:x2]
            enhanced = enhance_blurry_plate(plate_roi)
            if enhanced is not None and enhanced.shape[0] > 0 and enhanced.shape[1] > 0:
                return cv2.resize(enhanced, (200, 60))
            else:
                return np.zeros((60, 200, 3), dtype=np.uint8)
        except:
            # 创建一个空白图像作为备选
            return np.zeros((60, 200, 3), dtype=np.uint8)


def order_points(pts):
    """
    对四个点进行排序：左上、右上、右下、左下
    """
    rect = np.zeros((4, 2), dtype="float32")
    
    # 计算点的和，左上角的点和最小，右下角的点和最大
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    
    # 计算点的差，右上角的点差最小，左下角的点差最大
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    
    return rect


def correct_plate_rotation(img):
    """
    矫正倾斜的车牌图像，将斜着的车牌回正
    使用改进的多方法检测算法
    """
    if img is None or img.size == 0:
        return img
    
    try:
        original_img = img.copy()
        
        # 转换为灰度图像
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        else:
            gray = img
        
        # 方法1: 基于轮廓的角度检测
        angle1 = detect_angle_by_contour(gray)
        
        # 方法2: 基于霍夫变换的角度检测
        angle2 = detect_angle_by_hough(gray)
        
        # 方法3: 基于边缘检测的角度检测
        angle3 = detect_angle_by_edges(gray)
        
        # 选择最可靠的角度
        angles = [angle for angle in [angle1, angle2, angle3] if angle is not None and abs(angle) > 0.5]
        
        if not angles:
            return img
        
        # 使用中位数作为最终角度
        final_angle = np.median(angles)
        
        # 限制角度范围
        if abs(final_angle) > 45:
            return img
            
        # 执行旋转矫正 - 降低阈值，更积极地矫正
        if abs(final_angle) > 0.3:  # 0.3度的阈值
            corrected = rotate_image(img, final_angle)
            return corrected
        return img
        
    except Exception as e:
        print(f"车牌旋转矫正失败: {e}")
        return img


def detect_angle_by_contour(gray):
    """基于轮廓检测倾斜角度"""
    try:
        # 增强对比度
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8,8))
        enhanced = clahe.apply(gray)
        
        # 使用自适应阈值进行二值化
        binary = cv2.adaptiveThreshold(enhanced, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 11, 2)
        
        # 形态学操作，连接字符
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        
        # 查找轮廓
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        if contours:
            # 过滤掉太小的轮廓，找到可能是字符的轮廓
            char_contours = []
            for contour in contours:
                area = cv2.contourArea(contour)
                if area > 50:  # 过滤小噪点
                    x, y, w, h = cv2.boundingRect(contour)
                    aspect_ratio = w / h
                    if 0.2 < aspect_ratio < 3.0:  # 字符的宽高比范围
                        char_contours.append(contour)
            
            if char_contours:
                # 合并所有字符轮廓
                all_points = np.vstack(char_contours)
                
                # 获取最小外接矩形
                rect = cv2.minAreaRect(all_points)
                angle = rect[2]
                
                # 调整角度到合理范围
                if angle < -45:
                    angle += 90
                elif angle > 45:
                    angle -= 90
                    
                return -angle  # 返回负角度用于矫正
    except Exception as e:
        pass
    return None


def detect_angle_by_hough(gray):
    """基于霍夫变换检测倾斜角度 - 专注于字符基线"""
    try:
        # 增强对比度
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
        enhanced = clahe.apply(gray)
        
        # 使用更严格的边缘检测参数
        edges = cv2.Canny(enhanced, 30, 100, apertureSize=3)
        
        # 形态学操作，强化水平线条
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1))
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
        
        # 霍夫变换检测直线 - 调整参数以更好地检测字符基线
        lines = cv2.HoughLinesP(edges, 1, np.pi/180, threshold=15, minLineLength=15, maxLineGap=3)
        
        if lines is not None:
            angles = []
            for line in lines:
                x1, y1, x2, y2 = line[0]
                
                # 计算直线长度，优先考虑较长的线条
                length = np.sqrt((x2-x1)**2 + (y2-y1)**2)
                
                if length > 10:  # 只考虑足够长的线条
                    # 计算直线角度
                    angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
                    
                    # 只考虑接近水平的线条（字符基线通常是水平的）
                    if abs(angle) < 20:
                        # 根据线条长度加权
                        weight = min(length / 50, 3.0)  # 最大权重为3
                        for _ in range(int(weight)):
                            angles.append(angle)
            
            if angles:
                return -np.median(angles)  # 返回负角度用于矫正
    except Exception as e:
        pass
    return None


def detect_angle_by_edges(gray):
    """基于边缘分析检测倾斜角度"""
    try:
        # 应用高斯模糊
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        
        # Sobel边缘检测
        sobelx = cv2.Sobel(blurred, cv2.CV_64F, 1, 0, ksize=3)
        sobely = cv2.Sobel(blurred, cv2.CV_64F, 0, 1, ksize=3)
        
        # 计算梯度方向
        angles = np.arctan2(sobely, sobelx)
        
        # 转换为度数并过滤
        angles_deg = np.degrees(angles)
        
        # 只考虑接近水平的角度
        horizontal_angles = angles_deg[np.abs(angles_deg) < 30]
        
        if len(horizontal_angles) > 0:
            return -np.median(horizontal_angles)
    except:
        pass
    return None


def rotate_image(img, angle):
    """旋转图像并调整到标准尺寸"""
    try:
        (h, w) = img.shape[:2]
        center = (w // 2, h // 2)
        
        # 创建旋转矩阵
        M = cv2.getRotationMatrix2D(center, angle, 1.0)
        
        # 执行旋转，保持原始尺寸
        rotated = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
        
        # 调整到标准车牌尺寸 (200x60)
        if rotated.shape[0] > 0 and rotated.shape[1] > 0:
            resized = cv2.resize(rotated, (200, 60), interpolation=cv2.INTER_CUBIC)
            return resized
        
        return cv2.resize(rotated, (200, 60))
        
    except Exception as e:
        print(f"图像旋转失败: {e}")
        return cv2.resize(img, (200, 60))


def correct_plate_simple(img):
    """
    简单有效的车牌校正方法 - 基于最小外接矩形
    """
    if img is None or img.size == 0:
        return img
    
    try:
        # 转换为灰度图
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        else:
            gray = img
        
        # 二值化处理
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        
        # 查找轮廓
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        if contours:
            # 合并所有轮廓点
            all_points = np.vstack(contours)
            
            # 获取最小外接矩形
            rect = cv2.minAreaRect(all_points)
            angle = rect[2]
            
            # 调整角度范围
            if angle < -45:
                angle += 90
            elif angle > 45:
                angle -= 90
            
            # 如果角度超过阈值，进行旋转校正
            if abs(angle) > 1.0:
                # 获取图像中心
                (h, w) = img.shape[:2]
                center = (w // 2, h // 2)
                
                # 创建旋转矩阵
                M = cv2.getRotationMatrix2D(center, -angle, 1.0)
                
                # 执行旋转
                corrected = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
                
                # 调整到标准尺寸
                return cv2.resize(corrected, (200, 60))
        
        return cv2.resize(img, (200, 60))
        
    except Exception as e:
        return cv2.resize(img, (200, 60))


def correct_plate_skew_advanced(img):
    """
    高级车牌倾斜矫正，结合多种方法
    """
    if img is None or img.size == 0:
        return img
    
    try:
        # 方法1: 基于轮廓的矫正
        corrected_contour = correct_by_contour(img)
        
        # 方法2: 基于霍夫变换的矫正
        corrected_hough = correct_plate_rotation(corrected_contour)
        
        # 方法3: 基于投影的矫正
        corrected_projection = correct_by_projection(corrected_hough)
        
        return corrected_projection
        
    except Exception as e:
        return img


def correct_by_contour(img):
    """
    基于轮廓的车牌矫正
    """
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # 二值化
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        
        # 查找轮廓
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        if contours:
            # 找到最大的轮廓
            largest_contour = max(contours, key=cv2.contourArea)
            
            # 获取最小外接矩形
            rect = cv2.minAreaRect(largest_contour)
            angle = rect[2]
            
            # 调整角度
            if angle < -45:
                angle = 90 + angle
            elif angle > 45:
                angle = angle - 90
            
            # 如果角度偏差较大，进行矫正
            if abs(angle) > 2:
                (h, w) = img.shape[:2]
                center = (w // 2, h // 2)
                M = cv2.getRotationMatrix2D(center, angle, 1.0)
                corrected = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                return corrected
        
        return img
        
    except Exception as e:
        return img


def correct_by_projection(img):
    """
    基于投影的车牌矫正
    """
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # 计算水平投影
        h_projection = np.sum(gray, axis=1)
        
        # 找到投影的峰值
        peaks = []
        for i in range(1, len(h_projection) - 1):
            if h_projection[i] > h_projection[i-1] and h_projection[i] > h_projection[i+1]:
                peaks.append((i, h_projection[i]))
        
        # 如果找到足够的峰值，计算倾斜角度
        if len(peaks) >= 2:
            # 选择最强的两个峰值
            peaks.sort(key=lambda x: x[1], reverse=True)
            peak1, peak2 = peaks[0], peaks[1]
            
            # 计算角度（这里简化处理）
            if abs(peak1[0] - peak2[0]) > 10:  # 峰值距离足够远
                # 基于峰值位置估算倾斜角度
                angle_estimate = (peak1[0] - peak2[0]) * 0.1  # 简化的角度估算
                
                if abs(angle_estimate) > 1:
                    (h, w) = img.shape[:2]
                    center = (w // 2, h // 2)
                    M = cv2.getRotationMatrix2D(center, angle_estimate, 1.0)
                    corrected = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                    return corrected
        
        return img
        
    except Exception as e:
        return img


def create_comparison_image(original, enhanced, title_original="原始", title_enhanced="增强"):
    """
    创建对比图像，显示增强前后的效果
    """
    # 确保两个图像尺寸相同
    if original.shape != enhanced.shape:
        if enhanced is not None and enhanced.shape[0] > 0 and enhanced.shape[1] > 0:
            enhanced = cv2.resize(enhanced, (original.shape[1], original.shape[0]))
        else:
            enhanced = np.zeros_like(original)

    # 创建对比图像（不添加文字标签，避免中文字符显示问题）
    comparison = np.hstack([original, enhanced])

    # 不再添加文字标签，避免字体问题导致的问号显示
    # font = cv2.FONT_HERSHEY_SIMPLEX
    # cv2.putText(comparison, title_original, (10, 30), font, 0.7, (0, 255, 0), 2)
    # cv2.putText(comparison, title_enhanced, (original.shape[1] + 10, 30), font, 0.7, (0, 255, 0), 2)

    return comparison


if __name__ == "__main__":
    # 测试增强算法
    import os
    
    test_image = "test_media/color-test2.png"
    if os.path.exists(test_image):
        img = cv2.imread(test_image)
        if img is not None:
            enhanced = enhance_blurry_plate(img)
            comparison = create_comparison_image(img, enhanced)
            
            cv2.imshow('Enhancement Comparison', comparison)
            cv2.waitKey(0)
            cv2.destroyAllWindows()
            
            print("图像增强测试完成")
    else:
        print(f"测试图像不存在: {test_image}")
