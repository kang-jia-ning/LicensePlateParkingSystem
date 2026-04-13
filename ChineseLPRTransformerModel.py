# -*- coding: utf-8 -*-
import cv2
import numpy as np
import torch
import torch.nn as nn
import torchvision.transforms as transforms
from PlateColorModel import detect_dominant_color
from datasets.VehicleLicense.label_name import Chinese_name
from ultralytics import YOLO
from ultralytics.utils.torch_utils import select_device
import sys
import os

# 替代 QtFusion 的 Detector 类
class Detector:
    def __init__(self, params=None):
        self.params = params
    
    def load_model(self, *model_paths):
        pass
    
    def preprocess(self, img):
        pass
    
    def predict(self, img):
        pass
    
    def postprocess(self, pred):
        pass
    
    def set_param(self, params):
        pass

# 替代 QtFusion 的 abs_path 函数
def abs_path(path):
    """获取绝对路径"""
    return os.path.abspath(os.path.join(os.path.dirname(__file__), path))

# 替代 QtFusion 的 cv_imread 函数
def cv_imread(path):
    """读取图像"""
    return cv2.imread(path)

# 添加chinese-lpr-transformer-main目录到路径
sys.path.append(os.path.join(os.path.dirname(__file__), 'chinese-lpr-transformer-main'))

from license_plate_model import LicensePlateModel
from license_plate_dataset import LicensePlateVocab

device = "cuda:0" if torch.cuda.is_available() else "cpu"

ini_params = {
    'device': device,
    'conf': 0.25,
    'iou': 0.5,
    'classes': None,
    'verbose': False
}

class ChineseLPRTransformerDetector(Detector):
    def __init__(self, params=None):
        super().__init__(params)
        self.yolo_model = None
        self.lpr_model = None
        self.vocab = None
        self.img = None
        self.names = list(Chinese_name.values())
        self.params = params if params else ini_params
        self.imgsz = 640  # 添加图像尺寸属性
        self.transform = transforms.Compose([
            transforms.ToPILImage(),
            transforms.Resize((224, 224)),
            transforms.ToTensor()
        ])
        
        # 初始化词汇表
        vocab_list = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9', 'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'J', 'K', 'L', 'M', 'N', 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z', '云', '京', '冀', '吉', '学', '宁', '川', '挂', '新', '晋', '桂', '沪', '津', '浙', '渝', '湘', '琼', '甘', '皖', '粤', '苏', '蒙', '藏', '警', '豫', '贵', '赣', '辽', '鄂', '闽', '陕', '青', '鲁', '黑']
        self.vocab = LicensePlateVocab(vocab_list)
        self.max_length = 16

    def load_model(self, *model_paths):
        if len(model_paths) != 2:
            raise ValueError("Two model paths required: one for YOLO and one for Chinese LPR Transformer.")
        yolo_model_path, lpr_model_path = model_paths

        self.device = select_device(self.params['device'])
        
        # 加载YOLO模型用于车牌检测
        self.yolo_model = YOLO(yolo_model_path)
        
        # 加载Chinese LPR Transformer模型用于字符识别
        self.lpr_model = LicensePlateModel(
            pad_idx=self.vocab.pad_idx, 
            d_model=64, 
            nhead_encoder=4, 
            nhead_decoder=4, 
            num_encoder_layers=2, 
            num_decoder_layers=2, 
            dim_feedforward=512, 
            vocab_size=len(self.vocab.vocab_list), 
            max_length=self.max_length
        )
        
        # 加载预训练权重
        checkpoint = torch.load(lpr_model_path, map_location=self.device)
        if 'model_state_dict' in checkpoint:
            self.lpr_model.load_state_dict(checkpoint['model_state_dict'])
        else:
            self.lpr_model.load_state_dict(checkpoint)
        
        self.lpr_model.to(self.device)
        self.lpr_model.eval()

        # 获取类别名称字典并将其转换为中文
        names_dict = self.yolo_model.names
        self.names = [Chinese_name[v] if v in Chinese_name else v for v in names_dict.values()]

        # 模型预热 - 使用正确的numpy数组格式
        dummy_input = np.zeros((self.imgsz, self.imgsz, 3), dtype=np.uint8)
        try:
            self.yolo_model(dummy_input)
        except Exception as e:
            print(f"YOLO模型预热警告: {str(e)}")
            # 预热失败不影响模型使用
        
        # LPR Transformer模型预热
        dummy_lpr_input = torch.zeros(1, 3, 224, 224).to(self.device)
        dummy_tgt = torch.zeros(1, self.max_length).long().to(self.device)
        with torch.no_grad():
            self.lpr_model(dummy_lpr_input, dummy_tgt)

    def preprocess(self, img):
        self.img = img
        return img

    def predict(self, img):
        results = self.yolo_model(img, **ini_params)
        return results

    def generate_license_plate(self, image_tensor):
        """使用Chinese LPR Transformer生成车牌号"""
        with torch.no_grad():
            memory = self.lpr_model.encode_image(image_tensor)
            
            expression = ''
            generated_tokens = self.vocab.text_to_sequence(
                expression, 
                max_length=self.max_length, 
                pad_to_max_length=False, 
                add_eos=False, 
                add_bos=True
            )
            
            # 逐步生成车牌字符
            for _ in range(self.max_length):
                tgt_input = torch.tensor(generated_tokens).unsqueeze(0).to(self.device)
                output = self.lpr_model.decode_text(memory, tgt_input)
                next_token = output.argmax(dim=-1)[:, -1].item()
                
                if next_token == self.vocab.eos_idx or len(expression) >= 8:  # 车牌号通常不超过8位
                    break
                    
                if next_token != self.vocab.pad_idx and next_token != self.vocab.bos_idx:
                    expression += self.vocab.sequence_to_text([next_token])
                    generated_tokens = self.vocab.text_to_sequence(
                        expression, 
                        max_length=self.max_length, 
                        pad_to_max_length=False, 
                        add_eos=False, 
                        add_bos=True
                    )
        
        return expression

    def postprocess(self, pred):
        results = []
        for res in pred[0].boxes:
            for box in res:
                class_id = int(box.cls.cpu())
                bbox = box.xyxy.cpu().squeeze().tolist()
                bbox = [int(coord) for coord in bbox]

                if self.names[class_id] == '车牌':
                    # 提取车牌区域
                    cutout = self.img[bbox[1]:bbox[3], bbox[0]:bbox[2]]
                    
                    # 预处理车牌图像用于Transformer模型
                    if cutout.shape[0] > 0 and cutout.shape[1] > 0:
                        # 检测车牌颜色
                        plate_color = detect_dominant_color(cv2.resize(cutout, (94, 24)))
                        
                        # 转换为RGB格式
                        cutout_rgb = cv2.cvtColor(cutout, cv2.COLOR_BGR2RGB)
                        
                        # 应用变换
                        plate_tensor = self.transform(cutout_rgb).unsqueeze(0).to(self.device)
                        
                        # 使用Chinese LPR Transformer识别车牌号
                        plate_number = self.generate_license_plate(plate_tensor)
                    else:
                        plate_number = ""
                        plate_color = "未知"

                    result = {
                        "class_name": self.names[class_id],
                        "bbox": bbox,
                        "score": box.conf.cpu().squeeze().item(),
                        "class_id": class_id,
                        "plate_number": plate_number,
                        "plate_color": plate_color
                    }
                else:
                    result = {
                        "class_name": self.names[class_id],
                        "bbox": bbox,
                        "score": box.conf.cpu().squeeze().item(),
                        "class_id": class_id,
                        "plate_number": "",
                        "plate_color": ""
                    }

                results.append(result)

        return results

    def set_param(self, params):
        self.params.update(params)


if __name__ == "__main__":
    # 测试代码
    detector = ChineseLPRTransformerDetector()

    # 加载模型
    yolo_model_path = abs_path('weights/best-yolov8n.pt')
    lpr_model_path = abs_path('chinese-lpr-transformer-main/last_model.pth')
    detector.load_model(yolo_model_path, lpr_model_path)

    # 加载测试图像
    image_path = 'test_media/冀BAY665.jpg'
    img = cv_imread(image_path)

    if img is not None:
        # 预处理图像
        processed_img = detector.preprocess(img)

        # 进行预测
        results = detector.predict(processed_img)

        # 后处理结果
        processed_results = detector.postprocess(results)

        # 打印结果
        for result in processed_results:
            if 'plate_number' in result and result['plate_number']:
                print(f"检测到车牌: {result['plate_number']}, 颜色: {result['plate_color']}，位置: {result['bbox']}")
            else:
                print(f"检测到 {result['class_name']}，位置: {result['bbox']}")
    else:
        print("无法加载测试图像")
