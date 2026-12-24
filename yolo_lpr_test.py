# -*- coding: utf-8 -*-
import cv2
import numpy as np
import argparse
from YOLOv8v5PlateModel import YOLOv8v5PlateDetector
def abs_path(path):
    return os.path.abspath(path)
import sys
import platform
import os
from PIL import Image, ImageDraw, ImageFont

# 车牌颜色的中英文对照表
COLOR_MAP = {
    '蓝色': 'Blue',
    '绿色': 'Green',
    '黄色': 'Yellow',
    '黑色': 'Black',
    '白色': 'White',

}

# 省份简称的中英文对照表
PROVINCE_MAP = {
    '京': 'Beijing',
    '津': 'Tianjin',
    '冀': 'Hebei',
    '晋': 'Shanxi',
    '蒙': 'Inner Mongolia',
    '辽': 'Liaoning',
    '吉': 'Jilin',
    '黑': 'Heilongjiang',
    '沪': 'Shanghai',
    '苏': 'Jiangsu',
    '浙': 'Zhejiang',
    '皖': 'Anhui',
    '闽': 'Fujian',
    '赣': 'Jiangxi',
    '鲁': 'Shandong',
    '豫': 'Henan',
    '鄂': 'Hubei',
    '湘': 'Hunan',
    '粤': 'Guangdong',
    '桂': 'Guangxi',
    '琼': 'Hainan',
    '渝': 'Chongqing',
    '川': 'Sichuan',
    '贵': 'Guizhou',
    '云': 'Yunnan',
    '藏': 'Tibet',
    '陕': 'Shaanxi',
    '甘': 'Gansu',
    '青': 'Qinghai',
    '宁': 'Ningxia',
    '新': 'Xinjiang'
}

def get_font_path():
    """
    尝试多种方法找到合适的中文字体
    """
    # 1. 首先检查项目中的Font目录
    font_paths = [
        os.path.join('Font', 'platech.ttf'),  # 项目中的字体
        os.path.join('Font', 'simhei.ttf'),
    ]
    
    # 2. Windows系统常见中文字体
    if platform.system() == 'Windows':
        windows_font_paths = [
            os.path.join(os.environ['SYSTEMROOT'], 'Fonts', 'simhei.ttf'),  # 黑体
            os.path.join(os.environ['SYSTEMROOT'], 'Fonts', 'simsun.ttc'),   # 宋体
            os.path.join(os.environ['SYSTEMROOT'], 'Fonts', 'msyh.ttc'),    # 微软雅黑
        ]
        font_paths.extend(windows_font_paths)
    
    # 3. Linux系统常见中文字体
    elif platform.system() == 'Linux':
        linux_font_paths = [
            '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
            '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
            '/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc',
        ]
        font_paths.extend(linux_font_paths)
    
    # 4. macOS系统常见中文字体
    elif platform.system() == 'Darwin':
        mac_font_paths = [
            '/System/Library/Fonts/PingFang.ttc',
            '/System/Library/Fonts/STHeiti Light.ttc',
            '/Library/Fonts/Arial Unicode.ttf',
        ]
        font_paths.extend(mac_font_paths)
    
    # 5. 检查当前目录下的其他可能字体
    for font_file in ['simsun.ttc', 'simhei.ttf', 'msyh.ttc', 'platech.ttf']:
        if os.path.exists(font_file):
            font_paths.append(font_file)
    
    # 尝试每个字体路径
    for font_path in font_paths:
        if os.path.exists(font_path):
            print(f"Found font: {font_path}")
            return font_path
    
    # 如果都找不到，返回None
    print("Warning: No suitable Chinese font found")
    return None

def cv2_img_add_chinese_text(img, text, position, text_color=(0, 255, 0), text_size=30):
    """
    使用PIL绘制中文并转回OpenCV格式
    """
    if (isinstance(img, np.ndarray)):  # 判断是否为OpenCV图片
        img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    
    # 创建一个可以在给定图像上绘制文本的对象
    draw = ImageDraw.Draw(img)
    
    # 尝试获取中文字体
    font_path = get_font_path()
    
    # 选择字体
    try:
        if font_path:
            fontStyle = ImageFont.truetype(font_path, text_size)
        else:
            fontStyle = ImageFont.load_default()
    except:
        print("Error loading font, using default")
        fontStyle = ImageFont.load_default()
    
    # 绘制文本
    draw.text(position, text, text_color, font=fontStyle)
    
    # 转换回OpenCV格式
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)

def translate_province(plate_number):
    """将车牌号中的省份汉字转为英文"""
    if not plate_number or len(plate_number) < 1:
        return ""
    province = plate_number[0]
    if province in PROVINCE_MAP:
        return f"{PROVINCE_MAP[province]}-{plate_number[1:]}"
    return plate_number

def translate_color(color):
    """将车牌颜色的汉字转为英文"""
    return COLOR_MAP.get(color, color)

def main():
    # 解析命令行参数
    parser = argparse.ArgumentParser(description='测试YOLO+LPRNet车牌识别模型')
    parser.add_argument('--image', type=str, default='images/冀BAY665.jpg', help='要识别的图片路径')
    parser.add_argument('--yolo_model', type=str, default='weights/best-yolov8n.pt', help='YOLO模型路径')
    parser.add_argument('--lpr_model', type=str, default='weights/Final_LPRNet_model.pth', help='LPRNet模型路径')
    parser.add_argument('--save', action='store_true', help='保存识别结果到文件')
    parser.add_argument('--output_dir', type=str, default='output', help='保存结果的目录')
    args = parser.parse_args()

    # 创建输出目录
    if args.save and not os.path.exists(args.output_dir):
        os.makedirs(args.output_dir)

    # 初始化检测器
    detector = YOLOv8v5PlateDetector()
    
    # 加载模型
    yolo_model_path = abs_path(args.yolo_model)
    lpr_model_path = abs_path(args.lpr_model)
    print(f"Loading YOLO model: {yolo_model_path}")
    print(f"Loading LPRNet model: {lpr_model_path}")
    detector.load_model(yolo_model_path, lpr_model_path)

    # 读取图像
    image_path = args.image
    print(f"Processing image: {image_path}")
    try:
        # 使用imdecode方式读取，避免中文路径问题
        img = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"Image reading failed")
    except Exception as e:
        print(f"Cannot read image: {image_path}, error: {str(e)}")
        return

    # 预处理图像
    processed_img = detector.preprocess(img.copy())
    
    # 进行预测
    results = detector.predict(processed_img)
    
    # 后处理结果
    processed_results = detector.postprocess(results)
    
    # 打印结果
    if not processed_results:
        print("No license plate detected")
        return
    
    detected_plates = []
    
    # 在图像上标注结果并显示
    for result in processed_results:
        if 'plate_number' in result and result['plate_number']:
            plate_number = result['plate_number']
            bbox = result['bbox']
            plate_color = result['plate_color']
            
            # 记录识别结果
            detected_plates.append({
                'plate_number': plate_number,
                'color': plate_color,
                'position': bbox
            })
            
            # 使用英文显示结果，避免控制台乱码
            en_plate = translate_province(plate_number)
            en_color = translate_color(plate_color)
            print(f"Detected license plate: {en_plate} (Original: {plate_number})")
            print(f"Color: {en_color}")
            print(f"Position: {bbox}")
            
            # 在图像上绘制边界框
            cv2.rectangle(img, (bbox[0], bbox[1]), (bbox[2], bbox[3]), (0, 255, 0), 2)
            
            # 使用新方法添加中文文本
            text = f"{plate_number} ({plate_color})"
            img = cv2_img_add_chinese_text(img, text, (bbox[0], bbox[1]-40), text_size=30)
        else:
            cls_name = result.get('class_name', 'unknown')
            if cls_name == '汽车':
                print(f"Detected object: Car, but no plate recognized")
            else:
                print(f"Detected object: {cls_name}, but no plate recognized")
    
    # 保存结果图像
    if args.save:
        # 使用安全的文件名，避免中文路径问题
        base_filename = os.path.splitext(os.path.basename(image_path))[0]
        # 移除可能的非ASCII字符
        safe_filename = ''.join(c if ord(c) < 128 else '_' for c in base_filename)
        output_filename = f"{safe_filename}_detected.jpg"
        output_path = os.path.join(args.output_dir, output_filename)
        cv2.imwrite(output_path, img)
        print(f"Result saved to: {output_path}")
        
        # 同时保存一个文本文件，记录识别结果
        if detected_plates:
            txt_filename = f"{safe_filename}_results.txt"
            txt_path = os.path.join(args.output_dir, txt_filename)
            with open(txt_path, 'w', encoding='utf-8') as f:
                f.write(f"Results for image: {image_path}\n")
                for i, plate in enumerate(detected_plates):
                    f.write(f"Plate {i+1}:\n")
                    f.write(f"  Number: {plate['plate_number']} ({translate_province(plate['plate_number'])})\n")
                    f.write(f"  Color: {plate['color']} ({translate_color(plate['color'])})\n")
                    f.write(f"  Position: {plate['position']}\n")
            print(f"Text results saved to: {txt_path}")
    
    # 显示结果图像
    cv2.imshow('Plate Detection Result', img)
    cv2.waitKey(0)
    cv2.destroyAllWindows()

if __name__ == "__main__":
    main() 