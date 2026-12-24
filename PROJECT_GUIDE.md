# license-plate-parking 项目说明

## 一句话定位
车牌识别停车管理系统桌面软件：PyQt5 图形界面 + YOLO 车牌检测 + LPRNet/HyperLPR/Chinese-LPR-Transformer 车牌识别，覆盖车辆登记、进出闸口（UDP 控制舵机）、语音播报、停车计费与记录管理。

## 技术栈与语言
- 语言/框架：Python（说明书标注 3.9，《环境配置.txt》建议 conda python=3.10），PyQt5 桌面 UI（.ui + pyuic 生成的 form_*.py）。
- 算法：ultralytics YOLOv8/v5 检测（YOLOv8v5PlateModel.py）、LPRNet 识别（LPRNet.py）、HybridLPR（hyperlpr）、Chinese LPR Transformer（ChineseLPRTransformerModel.py）、车牌增强/颜色识别（PlateEnhancement.py / PlateColorModel.py）。
- 数据存储：CSV（登记信息、进出记录）+ SQLite（登录用户 data/users.db）。
- 硬件交互：UDP 收发（main.py 内 UDPServer）控制道闸舵机；pyttsx3 语音播报。
- 附带训练链路：run_train_model.py（ultralytics 训练）与 chinese-lpr-transformer-main（第三方训练参考工程）。

## 目录结构
```
license-plate-parking/
├── main.py                 # PyQt5 主程序（约 130KB，页面/识别/UDP/计费全在此）
├── login_main.py / login_functions.py  # 登录窗口与用户库逻辑
├── detect_tools.py         # 检测/识别/绘制/保存视频等核心工具（模型加载点）
├── Config.py / Config1.py  # 路径、总车位、UDP 与舵机指令配置
├── YOLOv8v5PlateModel.py LPRNet.py ChineseLPRTransformerModel.py
│   PlateEnhancement.py PlateColorModel.py  # 检测与识别模型封装
├── run_train_model.py yolo_lpr_test.py     # 训练与测试脚本（依赖 QtFusion）
├── UIProgram/              # PyQt5 界面（.ui、生成的 .py、style.css、ui_imgs）
├── weights/                # best-yolov8n.pt 6.3MB、best-yolov5nu.pt 5.3MB、
│                           #   yolov5nu.pt 5.5MB、Final_LPRNet_model.pth 1.8MB
├── datasets/VehicleLicense/  # YOLO 训练数据集（约 330MB）
├── data/                   # register_info.csv、clock_in_records.csv、users.db、imgs（约 5MB）
├── chinese-lpr-transformer-main/  # 第三方中文车牌 Transformer 训练工程（含 last_model.pth）
├── Font/ simsun.ttc        # 中文字体（simsun.ttc 约 10MB）
├── runs/detect/            # 训练输出（约 43MB）
├── main1.py app 遗留变体、convert_ui.py（ui→py）、用户说明书.md/.docx、项目介绍.md
├── LisencePlateRecognition_v3_promax/  # 空目录（遗留）
└── venv/ 与 venv.bak/      # 迁移后已失效的虚拟环境（venv.bak 为备份）
```

## 核心模块与入口
- 程序入口：`main.py`（`if __name__ == "__main__"` 于 2729 行，QApplication + MainWindow）；登录入口 `login_main.py`。
- 配置入口：`Config.py`（数据/图片/记录/用户库路径、total_num=1000、UDP_SERVER_IP 0.0.0.0:8888、UDP_CLIENT_IP/PORT 舵机端、GATE_OPEN/CLOSE/STOP 指令）。
- 模型加载点：`detect_tools.py:228-229`（`weights/best-yolov8n.pt` 检测 + `weights/Final_LPRNet_model.pth` 识别）；训练加载点 `run_train_model.py:33/38`（weights/yolov8n.pt、yolov5nu.pt）。
- UI 层：UIProgram/RecWidget.py（识别页）、InfoEntry.py（登记）、DataManageWidget.py、recRecordWidget.py、LoginWin.py 等，与 main.py 中各 Page 类对应。
- 演示块：`detect_tools.py` 的 `save_video()`（632 行起）读 `sweet.mp4` 存 `out.avi`（迁移时已改相对路径，原为桌面绝对路径）。

## 如何运行
1. 虚拟环境（已修复）：项目内 `venv` 已修复为 Python 3.13.17（原 `venv` 的 cp313 依赖包曾与已升级到 3.14 的 Anaconda 解释器不匹配），并已补装 `pyyaml`、`py-cpuinfo`、`openpyxl` 及兼容版 `onnxruntime==1.20.1`。
2. 启动：`.\venv\Scripts\python.exe main.py`（免登录直接进入主界面）或 `.\venv\Scripts\python.exe login_main.py`（带登录窗口）；桌面 GUI 程序，无 HTTP 端口。
3. 闸机联调：默认读取 `Config.py` 的 UDP_SERVER_IP/PORT 与 UDP_CLIENT_IP/PORT，也可在“系统设置”页修改并保存到 `data/settings.json`（修改网络参数重启软件生效）。指令 GATE_OPEN/GATE_CLOSE/GATE_STOP。
4. 训练（可选）：`.\venv\Scripts\python.exe run_train_model.py`（已去除 QtFusion 依赖，数据集在 `datasets/VehicleLicense` + yaml）。
5. 单元测试：`.\venv\Scripts\python.exe -B -m unittest discover -s tests -v`。

## 依赖与数据
- 依赖清单：`requirements.txt`（PyQt5、torch/torchvision、ultralytics、opencv-python、hyperlpr3、pyttsx3、pandas、scikit-image 等）。
- 模型权重：`weights/` 约 18MB + 根目录 `yolov8n.pt` 约 6.5MB；`chinese-lpr-transformer-main/last_model.pth` 另存一份。
- 数据集：`datasets/VehicleLicense/` 约 330MB（YOLO 格式）；业务数据 `data/` 约 5MB；训练输出 `runs/` 约 43MB。
- 不依赖 F:\ / G:\ 外部盘（未发现引用）；字体 simsun.ttc 约 10MB 内置。

## 配置与敏感项
- `Config.py`：路径、车位总数、UDP 目标 IP/端口；运行参数覆盖配置在 `data/settings.json`（由“系统设置”页维护）。
- 业务数据：主存储为 `data/parking.db`（SQLite），首次启动自动把旧 `register_info.csv`、`clock_in_records.csv` 配对迁移并把原 CSV 备份到 `data/backup_csv_<时间戳>/`（原 CSV 保留不删）。
- `data/users.db`：登录用户（SQLite），密码由 `user_auth.py` 统一管理，启动登录时自动将明文升级为 PBKDF2 加盐哈希；属敏感数据，勿外传。

## 优化后架构与兼容要点
- 新增模块：`settings.py`（参数与计费函数）、`db_manager.py`（SQLite 数据层）、`business_service.py`（进出权限/满位/计费统一决策，外出更新原进场记录而非另插空行）、`inference_worker.py`（后台推理线程，避免 UI 卡顿）、`voice.py`（单线程语音队列）、`user_auth.py`（参数化 SQL + PBKDF2 认证）、`ui_extensions.py`（运营统计页、系统设置页与白名单 CSV/Excel 导入导出，均运行时挂载，不重生成手写改过的 `MainPro.py` 等 UI 文件）、`plate_labels.py`（解耦对 `datasets/` 的依赖）。
- 识别依赖：已去除旧 `hyperlpr` 导入并适配已安装的 `hyperlpr3`（返回 `[code, conf, type, box]`），去除 `chardet` 与 `QtFusion` 依赖。
- 本地 `ultralytics/`（项目自带并被 Git 跟踪，版本 8.1.3）会优先于 site-packages 被导入；其 `nn/tasks.py` 与 `utils/torch_utils.py` 的 `torch.load` 已加 `weights_only=False` 以适配 PyTorch 2.15，两个 `.pth` 权重加载同样显式指定 `weights_only=False`。
- `onnxruntime` 锁定在 `1.20.1`（实测 venv 原 `onnxruntime 1.31.1` 在 PyQt5 已加载后导入会触发访问冲突崩溃，`1.20.1` 各导入顺序均正常）。
- 遗留清理：已删除 `main1.py`、`Config1.py`、`detect_tools.py.bak` 及未使用的 `FormOne/Two/Three` 死代码，修复 `run_train_model.py` v5/v8 权重分支写反问题。

## Git 状态
- 是 Git 仓库；当前分支 `master`；remote `origin` → https://github.com/kang-jia-ning/LicensePlateParkingSystem.git（fetch/push）。
- 未提交改动：`M` detect_tools.py（1 处修改），另有未跟踪文件 2 个：`detect_tools.py.bak`、`项目介绍.md`。

## 建议的下一步
1. 手工启动桌面端验证完整交互：`.\venv\Scripts\python.exe main.py`（或 `.\venv\Scripts\python.exe login_main.py`），实测摄像头/视频识别、车辆登记、进出场计费、白名单导入导出与运营统计图表。
2. 若对接真实道闸舵机控制器，在“系统设置”页核对本机/目标 UDP 地址端口并重启软件生效。
3. 确认各项改动符合预期后再按需执行 `git add` / `git commit`（本次未代为提交）。
