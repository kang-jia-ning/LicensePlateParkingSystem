# -*- coding: utf-8 -*-
"""
OBB 车牌检测 + LPRNet 识别
==========================

与 YOLOv8v5PlateDetector 保持相同的接口（load_model / preprocess / predict / postprocess），
可以直接被 detect_tools 当成第四种算法接入。

与旧流程的区别：
    旧：YOLOv8 水平框 → 在框内用 Canny+轮廓猜四点 → 透视变换 → LPRNet
    新：YOLO-OBB 直接给四角点 → 边缘精修 → 按实测比例 warp → 增强 → LPRNet

检测权重默认用第二轮全量训练的 ccpd2019_obb（mAP50 0.990 / mAP50-95 0.939）。
识别权重默认用 yolov8-lprnet-plate 的 best_LPRNet_model.pth（整牌准确率 0.9745）。
"""

import os

import cv2
import numpy as np
import torch

import plate_rectify
from LPRNet import LPRNet, CHARS
from PlateColorModel import detect_dominant_color
from plate_labels import Chinese_name
from plate_validate import validate_plate

_HERE = os.path.dirname(os.path.abspath(__file__))

DEFAULT_OBB_WEIGHTS = os.path.join(_HERE, "weights", "best-obb-ccpd.pt")
DEFAULT_LPR_WEIGHTS = os.path.join(_HERE, "weights", "best_LPRNet_model.pth")

ini_params = {
    "conf": 0.30,
    "iou": 0.50,
    "classes": None,
    "verbose": False,
    "max_det": 20,
}


def load_lpr_state(lpr_model, path, device):
    """兼容 weights_only 开关与整包 checkpoint 两种保存方式"""
    try:
        state = torch.load(path, map_location=device, weights_only=True)
    except Exception:
        state = torch.load(path, map_location=device, weights_only=False)
    if isinstance(state, dict) and "state_dict" in state:
        state = state["state_dict"]
    if isinstance(state, dict) and "model_state_dict" in state:
        state = state["model_state_dict"]
    lpr_model.load_state_dict(state)
    return lpr_model


class OBBPlateDetector:
    """YOLO-OBB 检测车牌位置 + LPRNet 识别字符"""

    def __init__(self, params=None):
        self.model = None
        self.lpr_model = None
        self.img = None
        self.device = None
        self.params = dict(ini_params)
        if params:
            self.params.update(params)
        self.names = list(Chinese_name.values())

    # ---------------- 加载 ----------------
    def load_model(self, *model_paths):
        if len(model_paths) != 2:
            raise ValueError("需要两个权重：OBB 检测模型 和 LPRNet 识别模型")
        yolo_path, lpr_path = model_paths
        for p in (yolo_path, lpr_path):
            if not os.path.exists(p):
                raise FileNotFoundError(f"权重不存在: {p}")

        from ultralytics import YOLO
        from ultralytics.utils.torch_utils import select_device

        self.device = select_device("0" if torch.cuda.is_available() else "cpu")
        self.model = YOLO(yolo_path)

        self.lpr_model = LPRNet(lpr_max_len=8, phase=False, class_num=len(CHARS),
                                dropout_rate=0).to(self.device)
        load_lpr_state(self.lpr_model, lpr_path, self.device)
        self.lpr_model.eval()

        names_dict = self.model.names
        self.names = [Chinese_name.get(v, v) for v in names_dict.values()]

        # 预热，避免首帧卡顿
        try:
            if self.model.task == "obb":
                self.model.predict(np.zeros((640, 640, 3), dtype=np.uint8), verbose=False)
        except Exception:
            pass
        with torch.no_grad():
            self.lpr_model(torch.zeros(1, 3, 24, 94).to(self.device))
        return self

    # ---------------- 前向 ----------------
    def preprocess(self, img):
        self.img = img
        return img

    def predict(self, img):
        return self.model(img, **self.params)

    # ---------------- 解码 ----------------
    def _decode_lpr(self, plate_bgr):
        """plate_bgr: 94x24 BGR → (字符串, 平均置信度)"""
        x = plate_bgr.astype(np.float32)
        x -= 127.5
        x *= 0.0078125
        x = np.transpose(x, (2, 0, 1))
        tensor = torch.from_numpy(np.array([x])).float().to(self.device)

        with torch.no_grad():
            logits = self.lpr_model(tensor)
        probs = torch.softmax(logits, dim=1)[0].cpu().numpy()   # [C, T]

        blank = len(CHARS) - 1
        idx = [int(np.argmax(probs[:, t])) for t in range(probs.shape[1])]

        chars, confs = [], []
        prev = None
        for t, c in enumerate(idx):
            if c != prev and c != blank:
                chars.append(CHARS[c])
                confs.append(float(probs[c, t]))
            prev = c
        text = "".join(chars)
        conf = float(np.mean(confs)) if confs else 0.0
        return text, conf

    def _is_plate(self, name):
        """单类模型（license_plate）或中文类名都算车牌"""
        if len(self.names) == 1:
            return True
        key = str(name).lower()
        return ("plate" in key) or ("车牌" in str(name))

    # ---------------- 后处理 ----------------
    def postprocess(self, pred, conf_min=None):
        """
        返回 list[dict]，每项：
            class_name / bbox / quad / score / plate_number / plate_color
            plate_conf / quality / corrected(展示图) / raw(未增强) / refined
        """
        conf_min = self.params["conf"] if conf_min is None else conf_min
        out = []
        if not pred:
            return out
        r = pred[0]
        obb = getattr(r, "obb", None)
        if obb is None or len(obb) == 0:
            return out

        polys = obb.xyxyxyxy.cpu().numpy()
        scores = obb.conf.cpu().numpy()
        classes = obb.cls.cpu().numpy().astype(int)

        for i in range(len(obb)):
            if float(scores[i]) < conf_min:
                continue
            cls_id = int(classes[i])
            name = self.names[cls_id] if cls_id < len(self.names) else str(cls_id)
            quad = polys[i].reshape(4, 2)
            x1, y1 = quad[:, 0].min(), quad[:, 1].min()
            x2, y2 = quad[:, 0].max(), quad[:, 1].max()

            item = {
                "class_name": name,
                "bbox": [float(x1), float(y1), float(x2), float(y2)],
                "quad": quad,
                "score": float(scores[i]),
                "class_id": cls_id,
                "plate_number": "",
                "plate_number_raw": "",
                "plate_valid": False,
                "plate_color": "",
                "plate_conf": 0.0,
                "quality": 0.0,
                "corrected": None,
                "raw": None,
                "refined": False,
            }

            if self._is_plate(name):
                rect = plate_rectify.rectify_plate(self.img, quad)
                item["quality"] = rect["quality"]
                item["refined"] = rect["refined"]
                item["quad"] = rect["quad"]
                if rect["ok"]:
                    item["corrected"] = rect["display"]
                    item["raw"] = rect["raw"]
                    text, pconf = self._decode_lpr(rect["plate"])
                    item["plate_number_raw"] = text
                    item["plate_conf"] = pconf
                    # 长度/省份/字母表不合法的直接丢弃，别让垃圾串进停车记录
                    if validate_plate(text):
                        item["plate_number"] = text
                        item["plate_valid"] = True
                    else:
                        item["plate_number"] = ""
                        item["plate_valid"] = False
                    try:
                        item["plate_color"] = detect_dominant_color(rect["plate"])
                    except Exception:
                        item["plate_color"] = "未知"
                else:
                    item["plate_color"] = "未知"
            out.append(item)

        # 置信度高的排前面
        out.sort(key=lambda d: d["score"], reverse=True)
        return out

    def detect_and_recognize(self, img, conf=None):
        """一步到位：返回 dict 或 None"""
        self.preprocess(img)
        pred = self.predict(img)
        res = self.postprocess(pred, conf_min=conf)
        for item in res:
            if item["plate_number"]:
                return item
        return res[0] if res else None


if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        print("用法: python OBBPlateDetector.py <图片路径>")
        raise SystemExit(0)

    det = OBBPlateDetector()
    det.load_model(DEFAULT_OBB_WEIGHTS, DEFAULT_LPR_WEIGHTS)

    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    for r in det.postprocess(det.predict(det.preprocess(img))):
        flag = "" if r["plate_valid"] else f"（原始解码 {r['plate_number_raw'] or '空'}，校验未过）"
        print(f"{r['plate_number'] or '校验未通过':<12} 颜色={r['plate_color']:<3} "
              f"检测={r['score']:.3f} 识别={r['plate_conf']:.3f} "
              f"质量={r['quality']:.3f} 精修={r['refined']}{flag}")
