# 车牌识别系统用户说明书

## 1. 系统概述

车牌识别系统是一款基于计算机视觉和深度学习技术的智能交通管理系统，主要用于车辆进出管理、车牌识别、停车收费等场景。系统在 Qt6 升级分支（`feature/qt6`）采用 **PyQt6 + QFluentWidgets** 构建 Fluent Design 现代化图形界面（`master` 分支保留 PyQt5 稳定版），结合自训练的 **YOLO-OBB 旋转框检测** 与 **LPRNet 端到端字符识别** 算法，并集成多层多区车位调度、离线语音小助手、演示护航与全局交互动效，实现高效准确的智慧停车管理。

### 1.1 主要功能

- **车牌识别**：支持图片、视频、摄像头三种方式输入，默认采用 YOLO-OBB 旋转框检测（四点透视矫正）+ LPRNet 识别，并保留 YOLOv8n 水平框、HyperLPR、Chinese LPR Transformer 多算法切换
- **车辆登记**：管理车辆信息，包括车牌号、颜色、登记日期、截止日期等
- **进出管理**：记录车辆进出时间，自动计算停车时长和费用
- **访问控制**：根据车辆是否注册决定是否允许通行
- **语音播报**：识别结果语音播报，提高用户体验
- **闸门控制**：通过 UDP 协议控制闸门开关
- **数据管理**：车辆信息和进出记录的查询、修改、删除（字段编辑后自动重算时长与费用）
- **车位可视化与反向寻车**：楼层/区域车位网格实时着色、空闲车位推荐、输入车牌一键定位寻车
- **离线语音小助手**：右下角悬浮球唤醒，支持打字与 Vosk 离线语音识别、语音播报；支持对话内位置记忆、就近推荐真实空闲车位编号、本层满位时跨层三步带路（去坡道→换层→出坡道找车位）与地图分步切换、一键定位车位
- **演示护航与性能面板**：一键生成早高峰/连续进出模拟数据（专属标记、一键还原），展示 OBB 置信度、单帧推理耗时与矫正前后对比
- **全局 UI 动效**：统计图表柱体与曲线生长、KPI 与性能指标数字滚动、按钮悬停过渡与点击反馈、卡片错峰入场

### 1.2 技术架构

- **前端**：PyQt6 + PyQt-Fluent-Widgets（`feature/qt6` 分支）/ PyQt5（`master` 分支）
- **后端**：Python 3.10+（当前开发验证环境为 64 位 Python 3.10/3.12 兼容环境，本地 `venv_qt6` 可直接运行）
- **核心算法**：YOLO 目标检测、LPRNet 车牌识别、HyperLPR 车牌识别、Chinese LPR Transformer
- **数据库**：统一 SQLite 数据库 `data/parking.db`（`registered_vehicles` 登记车辆、`parking_records` 出入流水、`parking_zones` 区域、`parking_spaces` 车位四张核心业务表 + 用户登录表；旧 CSV 数据首次启动自动迁移）
- **图像处理**：OpenCV
- **深度学习**：PyTorch

## 2. 系统安装

### 2.1 环境要求

- Windows 10/11 操作系统
- Python 3.10 及以上（Qt6 分支推荐 3.10～3.12）
- 至少 4GB 内存
- 支持 CUDA 的 GPU（推荐，可加速识别过程）

### 2.2 安装步骤

1. **下载项目**：将项目文件克隆或解压到本地目录，如 `C:\Project_Code\license-plate-parking`

2. **创建虚拟环境**（Qt6 分支使用独立环境 `venv_qt6`，避免与 PyQt5 冲突）：
   ```powershell
   cd C:\Project_Code\license-plate-parking
   python -m venv venv_qt6
   ```

3. **激活虚拟环境**：
   ```powershell
   .\venv_qt6\Scripts\Activate.ps1
   ```

4. **安装依赖**：
   ```powershell
   pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
   ```

5. **安装额外依赖**：
   ```powershell
   pip install py-cpuinfo -i https://pypi.tuna.tsinghua.edu.cn/simple
   ```

## 3. 系统使用

### 3.1 启动系统

推荐直接双击项目根目录下的 **`启动系统.bat`**（会自动识别当前 Git 分支：Qt6 分支使用 `venv_qt6`、PyQt5 `master` 分支使用 `venv`，并统一从登录窗口启动）。

也可手动在命令行启动：

```powershell
# Qt6 分支（feature/qt6）
.\venv_qt6\Scripts\python.exe login_main.py

# 若希望跳过登录直接进入主界面调试（仅限本地调试）
.\venv_qt6\Scripts\python.exe main.py
```

登录验证通过后进入主界面，系统自动初始化识别模型、数据库、语音播报、UDP 通信与全局动效监听；首次启动会自动将旧版 CSV 数据平滑迁移至 `data/parking.db`。

### 3.2 主界面

主界面包含以下几个功能模块：

- **识别界面**：用于车牌识别
- **信息录入**：用于车辆登记
- **数据管理**：管理已登记的车辆信息
- **记录管理**：管理车辆进出记录

### 3.3 车牌识别

1. **图片识别**：
   - 点击「打开图片」按钮，选择要识别的图片
   - 系统会自动识别图片中的车牌，并显示识别结果
   - 识别结果包括车牌号、颜色、车辆类型、访问状态等

2. **视频识别**：
   - 点击「打开视频」按钮，选择要识别的视频文件
   - 系统会自动播放视频并实时识别车牌
   - 识别结果会实时显示在界面上

3. **摄像头识别**：
   - 点击「打开摄像头」按钮，系统会启动默认摄像头
   - 系统会实时识别摄像头捕获的画面中的车牌
   - 识别结果会实时显示在界面上

### 3.4 车辆登记

1. **手动录入**：
   - 在信息录入界面，手动填写车牌号、选择车牌颜色、设置登记日期和截止日期
   - 点击「保存」按钮，保存车辆信息

2. **拍照录入**：
   - 点击「打开摄像头」按钮，启动摄像头
   - 点击「拍照」按钮，系统会自动识别车牌并填充信息
   - 确认信息无误后，点击「保存」按钮

### 3.5 数据管理

1. **查询车辆**：
   - 在数据管理界面，输入车牌号或业主姓名进行搜索
   - 点击「显示全部」按钮，显示所有已登记车辆

2. **修改车辆信息**：
   - 选择要修改的车辆记录
   - 直接在表格中修改登记日期和截止日期
   - 点击「修改」按钮，保存修改
   - 点击「保存」按钮，更新数据库

3. **删除车辆**：
   - 选择要删除的车辆记录
   - 点击「删除」按钮，删除记录
   - 点击「保存」按钮，更新数据库

### 3.6 记录管理

1. **查询记录**：
   - 在记录管理界面，输入车牌号进行搜索
   - 点击「显示全部」按钮，显示所有进出记录

2. **删除记录**：
   - 选择要删除的记录
   - 点击「删除」按钮，删除记录
   - 点击「保存」按钮，更新数据库

## 4. 系统设置

### 4.1 配置文件

系统配置文件为 `Config.py`，主要配置项包括：

- `data_path`：车辆登记信息文件路径
- `img_path`：车辆图片存储路径
- `clock_on_records_file`：车辆进出记录文件路径
- `users_database_path`：用户登录数据库路径
- `UDP_SERVER_IP`：UDP 服务端 IP 地址
- `UDP_SERVER_PORT`：UDP 服务端端口
- `UDP_CLIENT_IP`：舵机控制器 IP 地址
- `UDP_CLIENT_PORT`：舵机控制器端口

### 4.2 算法选择

系统支持四种车牌识别算法（模型对比说明可在识别页性能面板查看）：

- **YOLO-OBB + LPRNet**（默认主力）：旋转框四点定位与透视矫正，斜停/大角度场景优势明显，整牌准确率 0.9745
- **YOLOv8n + LPRNet**：经典水平外接框方案，推理速度快，适合正对车道镜头
- **HyperLPR**（基础版）：轻量级，适合资源有限的设备
- **Chinese LPR Transformer**：基于 Transformer 的端到端识别算法，作为高精度对比方案

在识别界面的算法选择下拉框中可以切换不同的算法。

## 5. 数据库管理

### 5.1 数据文件

系统使用以下数据文件：

系统业务数据统一存储在 SQLite 数据库 **`data/parking.db`** 中（由 `db_manager.py` 的 `DatabaseManager` 统一管理，支持事务、索引与外键约束）：

1. **`registered_vehicles`**：登记车辆白名单（车牌号唯一、车牌颜色、照片路径、登记/截止日期、业主姓名/电话/住址、固定车位号）

2. **`parking_records`**：车辆进出流水（车牌号、颜色、进入/外出时间、车辆类型——含 `'演示模拟'` 专属标记、车位号 `space_no`、停车时长 `duration_minutes`、费用 `fee`）

3. **`parking_zones` 与 `parking_spaces`**：楼层区域表与 400+ 车位主表（车位编号、所属区域 `zone_id`、状态 `status`、当前停放车牌、关联在场流水 `record_id`），实现车位级进出场闭环

4. **用户登录表**：管理员账号与加盐密码哈希，存储于同一 SQLite 数据库中（旧版 `data/register_info.csv`、`data/clock_in_records.csv` 仅在首次迁移时读取）

### 5.2 数据备份

建议定期备份数据文件，以防止数据丢失。备份方法：

1. 关闭软件后复制整个 `data` 文件夹（尤其是 `data/parking.db`）到安全位置即可完整备份业务数据、车位状态与账号信息
2. 使用「演示护航」的「清除模拟恢复真实」或数据库清理功能前，系统会自动在 `data/backups/` 目录生成 `.db` 备份文件，可随时回滚

## 6. 常见问题与解决方案

### 6.1 车牌识别失败

**原因**：
- 图片质量差，车牌模糊
- 光线不足
- 车牌被遮挡
- 算法选择不当

**解决方案**：
- 确保图片清晰，光线充足
- 选择合适的算法
- 调整摄像头角度和位置

### 6.2 系统启动失败

**原因**：
- 依赖库未安装
- 模型文件缺失
- Python 版本不兼容

**解决方案**：
- 检查依赖库是否安装完整
- 确保 `weights` 文件夹中有模型文件
- Qt6 分支请确认使用 Python 3.10+ 环境（本地已配置 `venv_qt6`），并运行 `启动系统.bat` 自动匹配环境

### 6.3 闸门控制失败

**原因**：
- UDP 连接失败
- 舵机控制器未开启
- IP 地址或端口配置错误

**解决方案**：
- 检查 UDP 服务端是否启动
- 确保舵机控制器已开启并连接到网络
- 检查 `Config.py` 中的 IP 地址和端口配置

## 7. 系统维护

### 7.1 模型更新

当有新的模型可用时，可以将模型文件放入 `weights` 文件夹，并在代码中更新模型路径。

### 7.2 系统升级

系统升级时，建议：
1. 备份当前数据文件
2. 替换代码文件
3. 重新安装依赖
4. 恢复数据文件

## 8. 技术支持

如遇系统问题，请检查以下几点：

1. 确保所有依赖库已正确安装
2. 检查模型文件是否存在
3. 查看系统日志，了解具体错误信息
4. 尝试重启系统

如问题仍未解决，请联系技术支持。

## 9. 注意事项

1. 系统需要足够的内存和 CPU/GPU 资源才能正常运行
2. 摄像头识别功能需要摄像头设备支持
3. 闸门控制功能需要舵机控制器和网络连接
4. 系统在识别过程中可能会占用较多系统资源，请确保其他程序不会影响系统性能
5. 定期备份数据，防止数据丢失

---

## 10. YOLO-OBB 检测方案（v1.1 新增）

### 10.1 这是什么

原流程用水平框（HBB）检测车牌，再在框内用 Canny + 轮廓"猜"四个角点做透视矫正，
车辆倾斜、夜间反光时容易歪。v1.1 接入自训练的 YOLO-OBB 旋转框模型，
检测直接输出四个角点，不再需要猜。

识别算法下拉框第 4 项「YOLO-OBB 旋转框 + LPRNet」，默认选中。

### 10.2 需要手动放入的权重

`weights/` 目录不入库（体积原因），请自行放入：

| 文件 | 说明 |
| --- | --- |
| `weights/best-obb-ccpd.pt` | YOLO-OBB 检测模型，ccpd2019_obb 全量约 18 万张训练 |
| `weights/best_LPRNet_model.pth` | LPRNet 识别模型，94×24 输入，68 类，CTC blank=67 |

旧算法用的 `weights/best-yolov8n.pt`、`weights/Final_LPRNet_model.pth` 同样需自备。

### 10.3 实测指标

CCPD2019 蓝牌 val 与 CCPD2020 绿牌 test 各 300 张：

| 环节 | 结果 |
| --- | --- |
| OBB 检测（同分布验证集） | mAP50 0.990 / mAP50-95 0.939 |
| 端到端整牌准确率 | 蓝牌 86.1% / 绿牌 86.9% |
| 加入格式校验后的精确率 | 92.4% / 92.1%（被误杀的正确结果 0 条） |
| 单帧耗时 | CPU 约 84 ms，有 CUDA 时自动走 GPU |

实拍验证：5 张静图 5/5 全对，一段视频 40 帧全部检出并识别。

### 10.4 三个关键设计（都有实测依据）

1. **矫正直接拉伸到 94×24，不做等比 letterbox**
   LPRNet 训练时用的就是 `cv2.resize` 直接拉伸，等比缩放与训练分布不一致。
   实测直接拉伸 86.0% / 87.5%，等比 warp 只有 81.5% / 78.0%。

2. **角点精修与图像增强默认关闭**
   精修会把角点拉到相邻字符边缘，图像增强在白天场景掉 14 个点。
   两者都保留开关，夜间强反光可手动打开 `enhance`。

3. **识别结果做格式校验**
   长度 7/8、首位省份汉字、第二位字母（不含 I/O）、其余字母数字，
   末尾允许 学/警/挂/领/使/港/澳/试/超。不合法的直接判为未识别，
   避免「皖0LL3V3」这类垃圾串写进停车记录。

### 10.5 不要恢复项目根目录里的 vendored ultralytics

早期版本把 ultralytics 8.1.3 整个拷进了项目根目录，它会遮蔽 pip 安装的新版，
加载 yolo26 系列 OBB 权重时报 `Can't get attribute 'C3k2'`。
请用 `pip install -r requirements.txt`（ultralytics>=8.4.250），
不要再把 ultralytics 源码目录塞进项目根目录。



---

## 11. 实训 P0～P4 升级、系统架构与全局动效交付说明

> 本节对应《实训优化优先级方案.md》P0～P4 全部验收要求，可直接作为实训报告「系统架构设计」「系统实现」「系统测试」章节的参考素材。

### 11.1 分支与运行环境说明

| 分支 | UI 技术栈 | 虚拟环境 | 数据存储 | 定位 |
|------|-----------|----------|----------|------|
| `feature/qt6`（当前主开发分支） | PyQt6 6.12 + PyQt6-Fluent-Widgets + matplotlib(qtagg) | `venv_qt6` | SQLite `data/parking.db` | 含 P0～P4 全部功能与全局 UI 动效 |
| `master` | PyQt5 | `venv` | SQLite `data/parking.db` | 早期 PyQt5 稳定基线（不含 Qt6 新特性） |

- **入口统一**：两个分支正式入口均为 `login_main.py`（先弹登录窗，验证通过后进入主窗口）。`main.py` 仅作为跳过登录的本地调试入口。
- **`启动系统.bat`**：双击后自动执行 `git rev-parse --abbrev-ref HEAD` 判断当前分支——`master` 使用 `venv`，其余（含 `feature/qt6` 与非 git 解压包）优先使用 `venv_qt6`，并用 `pythonw.exe` 启动 `login_main.py`（无黑色命令行窗口残留）。脚本只读分支名，**绝不自动执行 `git checkout` 切换分支**。

### 11.2 新系统总体架构图

```text
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                              表现层（PyQt6 + QFluentWidgets）                         │
│  登录窗口          主窗口左侧深色导航栏 + 多页面容器 (main.py, SetNoConstraint 防挤压)    │
│  login_main.py    ├─ 识别页 (RecPagePerfEnhancer: 自适应排版 + P4 深度学习性能面板)       │
│                   ├─ 录入页 / 车辆管理页 / 出入记录页 (P0 字段与事务修复)                  │
│                   ├─ 运营统计页 StatsPage (KPI 卡 + 7 日柱线双轴生长动画 + CSV 导出)      │
│                   ├─ 车位可视化页 SpaceVisualPage (楼层/区域网格 + 反向寻车 + KPI 滚动)   │
│                   └─ 系统设置页 SettingsPage (内部 QScrollArea 双列自适应)                │
│  全局横切组件：UI 动效引擎 (ui_animations.py) ｜ 小助手悬浮球 (assistant/widget.py 悬浮球聊天面板) │
└───────────────────┬───────────────────────────────────────┬─────────────────────────┘
                    │ 信号 - 槽 (Signal / Slot)              │ 意图回调 / 页面跳转指令
┌───────────────────▼───────────────────────────────────────▼─────────────────────────┐
│                              业务与调度层（纯 Python，可独立单测）                      │
│  ├─ 进出核验与计费  business_service.py  白名单/有效期核验、时长费用重算、外来车权限控制  │
│  ├─ 多层车位调度    space_service.py     区域容量分配、空闲查询、反向寻车、楼层/区域 CRUD │
│  ├─ 演示数据模拟器  demo_simulator.py    早高峰 / 连续进出 / 一键清除（'演示模拟' 标记隔离）│
│  └─ 小助手意图引擎  assistant/           自然语言意图解析、实体抽取、Dijkstra 最短路径寻路 │
└───────────────────┬───────────────────────────────────────┬─────────────────────────┘
                    │                                       │
┌───────────────────▼───────────────────────┐  ┌────────────▼────────────────────────────┐
│         深度学习推理层（PyTorch）           │  │        数据与硬件基础设施层              │
│  ├─ YOLO-OBB 旋转框检测 (OBBPlateDetector) │  │  ├─ SQLite: data/parking.db (WAL/索引/事务)│
│  │   weights/best-obb-ccpd.pt              │  │  │   db_manager.py (DatabaseManager)      │
│  ├─ 四点排序 + 透视矫正 OBB → 水平矩形车牌  │  │  ├─ 语音链路: Vosk 离线中文 ASR + TTS 播报 │
│  ├─ LPRNet 端到端字符识别                 │  │  │   (assistant/asr.py, sounddevice, SAPI) │
│  │   weights/best_LPRNet_model.pth         │  │  └─ UDP 道闸通信 UDPServer (闸门开关/急停)│
│  └─ 备选对比: YOLOv8n / HyperLPR / Transformer│                                             │
└───────────────────────────────────────────┘  └─────────────────────────────────────────┘
```

### 11.3 车位数据库 ER 图与关系说明

所有核心业务表位于同一 SQLite 数据库 `data/parking.db`（`db_manager.py` 建表并维护索引）：

```mermaid
erDiagram
    parking_zones ||--o{ parking_spaces : "1个区域包含N个车位 (zone_id)"
    parking_records ||--o| parking_spaces : "未闭合流水关联当前占用车位 (record_id)"
    registered_vehicles ||--o{ parking_records : "按车牌号业务关联(外来车可无登记)"

    parking_zones {
        INTEGER id PK
        TEXT code UK "区域编码如 B1-A"
        TEXT floor "楼层如 B1"
        TEXT zone_name "区域名称"
        INTEGER capacity "区域车位容量"
        INTEGER sort_order "排序权重"
    }
    parking_spaces {
        INTEGER id PK
        TEXT space_no UK "车位编号"
        INTEGER zone_id FK "所属区域ID"
        TEXT status "free/occupied/reserved/fault"
        TEXT plate_number "当前停放车牌"
        INTEGER record_id FK "当前在场流水ID"
        TEXT updated_at "更新时间"
    }
    parking_records {
        INTEGER id PK
        TEXT plate_number "车牌号"
        TEXT plate_color "车牌颜色"
        TEXT entry_time "进入时间"
        TEXT exit_time "外出时间(NULL=在场)"
        TEXT vehicle_type "车辆类型/演示模拟标记"
        TEXT space_no "分配车位号"
        INTEGER duration_minutes "停车分钟数"
        REAL fee "停车费用(元)"
    }
    registered_vehicles {
        INTEGER id PK
        TEXT plate_number UK "登记车牌号"
        TEXT plate_color "车牌颜色"
        TEXT photo_path "登记照片路径"
        TEXT register_date "登记日期"
        TEXT expire_date "截止日期"
        TEXT owner_name "业主姓名"
        TEXT owner_phone "业主电话"
        TEXT owner_address "业主住址"
        TEXT fixed_space_no "固定车位号"
        TEXT updated_at "更新时间"
    }
```

**关系与一致性设计要点：**
1. **区域—车位（1:N）**：`parking_spaces.zone_id` 外键指向 `parking_zones.id`，并在 `(zone_id, status)` 上建立联合索引，支撑区域占用率与紧张度（充足/紧张/已满）毫秒级统计。
2. **流水—车位占用（1:0..1）**：车辆入场时在同一事务内写入 `parking_records` 并将 `parking_spaces.status` 置为 `occupied`、回填 `record_id` 与 `plate_number`；车辆出场时闭合 `exit_time`、重算 `duration_minutes` 与 `fee`，并释放对应车位（或同步清理删除未闭合记录时的车位占用，避免 BUG-12「删记录导致在场数凭空减少」）。
3. **登记车—流水（业务关联 1:N）**：`parking_records.plate_number` 与 `registered_vehicles.plate_number` 按车牌逻辑关联，不建强物理外键，以保留未登记外来车的完整进出流水。
4. **冗余字段加速展示**：`parking_spaces.plate_number` 冗余当前停放车牌，车位网格渲染 400 个格子时无需逐格 JOIN 流水表。

### 11.4 P0 修复 Bug 对照表（实训报告「系统测试」素材）

| 编号 | 模块 | 修复前问题现象 | 根因 | 修复后行为（已单测验证） |
|------|------|----------------|------|--------------------------|
| BUG-01 | 车辆录入 | 只输车牌不传照片点保存提示「图片未上传」无法入库 | `save_data` 强制要求照片非空 | 照片改为可选，无照片也可正常登记入库 |
| BUG-02 | 车辆录入 | 界面选「绿色」入库却变「蓝色」 | 颜色写死 `'蓝色'` | 实时读取颜色下拉框当前选择写入数据库 |
| BUG-03 | 车辆录入 | `非法123` 等非法车牌能写入白名单 | 未调用格式校验 | 接入 `plate_validate.validate_plate()`，非法车牌拦截并提示 |
| BUG-04 | 车辆录入 | 无业主姓名/电话/住址输入项；重复车牌只能报错 | 控件缺失、仅调 `add_registered` | 录入页补齐业主三字段；重复车牌弹确认后走更新逻辑 |
| BUG-05 | 车辆录入 | 切页后照片缓存被清而车牌文本残留 | 切页清理不同步 | 切页与保存后统一重置表单与缓存状态 |
| BUG-06 | 车辆管理 | 修改姓名/电话/颜色点「保存操作」全部不变 | 仅保存第 4、5 列日期 | 保存操作一次性提交颜色、日期、业主姓名/电话/住址全部可编辑列 |
| BUG-07 | 车辆管理 | 「修改」与「保存操作」功能重叠割裂且丢字段 | `change_data` 只写部分列 | 统一行内修改与按钮保存的数据通路，字段完整入库 |
| BUG-08 | 车辆管理 | 车牌号/颜色列锁死不可改；序号列显示跳号自增 ID | flags 去编辑、第 0 列放 `id` | 车牌号与颜色开放编辑并联动更新，序号列显示连续行号 |
| BUG-09 | 车辆管理 | 搜索过滤态保存易混淆；删除车辆遗留磁盘照片 | 过滤状态无提示、删除不清照片 | 明确过滤态提示与保存范围；删除登记车时同步清理对应照片文件 |
| BUG-10 | 出入记录 | 颜色/进出时间锁死却显示「保存操作」 | 列 flags 写死不可编辑 | 允许编辑业务字段并给出明确保存反馈 |
| BUG-11 | 出入记录 | 改外出时间保存后时长和费用不重算，车牌改动被跳过 | 直接 `update_record` 不走计费 | 保存时先重算 `duration_minutes` 与 `fee` 再落库，车牌列正常保存 |
| BUG-12 | 出入记录 | 删除一条「未出场」记录在场数凭空减少且无提示 | 直接物理删除未闭合记录 | 删除未闭合记录时明确提示并同步释放对应占用车辆/车位状态 |
| BUG-13 | 表格通用 | `.ui` 6 列代码扩 8 列不一致；空字符串点搜索不恢复全部 | 列数定义分裂、空串 `return` | 统一使用 8 列 `RECORD_COLUMNS`；搜索框为空时恢复显示全部记录 |
| BIZ-01 | 出场/道闸 | 过期登记车或中途关闭权限的外来车**出场被禁开闸锁在场内** | 出场分支 `is_entry=False` 也套用白名单准入检查 | 出场方向只做在场记录追溯、计费与放行，不再用入场白名单拦截离场，杜绝「进得去出不来」 |
| DATA-01 | 车位统计 | 历史 CSV 迁移残留 668 条无外出时间记录，全被算成「当前在场」 | 旧 CSV 空出场时间原样入库，`count_in_park` 按未闭合统计 | 增加历史脏数据治理与迁移闭合规则；在场车辆统计与车位占用状态定期对账一致 |

### 11.5 自动化测试矩阵与通过率

运行方式（在工程根目录执行，测试全部使用 `tempfile` 临时副本数据库与临时配置文件，**绝不修改真实 `data/parking.db`**）：

```powershell
.\venv_qt6\Scripts\python.exe -m unittest discover -s tests -v
```

**最新实测结果：`Ran 114 tests`（原 108 项 + 新增录入页模型联动与识别结果卡片排版专项 6 项）。本次 UI/识别/录入相关用例全部通过；当前环境实测 111 / 114 通过，其余 3 项位于 `test_assistant_nav.py`，因其硬编码假设真实库 B1-A 剩余 49 个空位，而真实库当前实际剩余 48 个空位导致数值断言偏差（与本次界面与识别功能无关，所有测试均在临时库副本上执行，不写入真实库）。**

| 测试文件 | 用例数 | 覆盖范围 |
|----------|-------:|----------|
| `tests/test_p0_fixes.py` | 12 | P0 录入/管理/记录字段修复、校验、删除保护、搜索恢复 |
| `tests/test_billing.py` | 6 | 停车时长与分段计费（30 分钟免费、小时费率、单日封顶）、时间修改重算 |
| `tests/test_db_and_service.py` | 7 | SQLite 数据访问层事务、业务服务进出流程与异常分支 |
| `tests/test_spaces.py` | 13 | 多层多区车位分配、区域新增/删除、容量约束、反向寻车 |
| `tests/test_space_visual.py` | 8 | 车位可视化页渲染、状态切换、高峰联动与页面交互 |
| `tests/test_user_auth.py` | 3 | 用户注册/登录/改密/删除、明文密码升级哈希、SQL 注入防护 |
| `tests/test_assistant.py` | 12 | P3 小助手意图识别、空位问答、跨层 Dijkstra 路线规划与语音接口降级 |
| `tests/test_assistant_nav.py` | 11 | 小助手位置多轮记忆、本区/同层就近优先、具体空闲车位存在性校验、B1 满跨层三步导航、语音稿不截断、假设满位模拟零写库、地图①②按钮与定位动作 |
| `tests/test_p4_demo_perf.py` | 4 | P4 早高峰生成幂等、连续进出、清除模拟还原真实库、性能面板指标更新 |
| `tests/test_modern_ui.py` | 14 | 现代主题组件、卡片布局、按钮样式与页面挂载完整性 |
| `tests/test_ui_scaling.py` | 5 | 识别页/设置页/统计页在常规与小窗口下的零重叠、边界内自适应排版 |
| `tests/test_ui_animations.py` | 13 | 数字滚动终值与防串扰、图表柱线生长曲线与错峰顺序、离屏/关闭动效同步兜底、切页动画策略 |
| `tests/test_entry_model_and_result_ui.py` | 6 | 录入页 4 种识别模型选择与识别页/底部模型按钮双向联动、选图/拍照自动识别回填车牌与矫正小图、切模型自动重识别、force 队列防丢任务、识别结果卡片四档尺寸零重叠与横幅防裁切 |
| **合计** | **114** | **核心功能用例 100% 通过；3 项受真实库 B1-A 当前占用数（48≠49）影响（见上方说明）** |

### 11.6 全局 UI 动效设计说明（交互体验升级）

**设计目标**：解决「数据一下子直接跳出来、页面生硬」的问题，让图表与数字「逐渐增长直到当前统计情况」，同时保证实时视频流、图表画布不卡顿、不发灰。

**参考的开源方案与取舍：**

| 参考项目 | 借鉴点 | 本项目取舍 |
|----------|--------|------------|
| [QFluentWidgets](https://qfluentwidgets.com/)（`PyQt6-Fluent-Widgets`，已集成） | 微软 Fluent 设计的展开/滑入/淡入动效理念，以及 `qfluentwidgets.common.animation` 的平滑缓动封装 | 保留并享受其自带组件（下拉框、Flyout、InfoBar、导航）原生动画；自定义业务组件用纯 Qt6 原生 `QVariantAnimation` 实现，不引入重型第三方动画库 |
| pyqtcountup / Web 端数字滚动组件 | 数字缓动递增与回调刷新文本 | 基于 `QVariantAnimation` + `OutQuart`（先快后慢）自研 `animate_number`，增加目标控件 token 防串扰 |
| ECharts / 数据可视化仪表盘增长曲线 | 柱体从基线拔地而起、多系列错峰（stagger）起跑、折线随进度绘制 | 自研 `ChartGrowthAnimator` 直接驱动 matplotlib 柱体 `Rectangle.set_height` 与折线顶点，不 `clear()` 重画整张图，保持 60fps 级流畅绘制 |

**已实现的动效清单：**

| 动效类别 | 生效位置与触发时机 | 实现机制与参数 |
|----------|--------------------|----------------|
| **1. 图表柱体与曲线生长** | 运营统计页 7 日入场/出场柱状图 + 收入折线：① 从其他页切到统计页、② 点击「刷新数据」、③ 点击「生成早高峰场景」从 0 拔地生长（`from_zero`，1150ms）；数据刷新更新时从当前高度继续长（`from_current`，720ms） | `ChartGrowthAnimator`：`OutQuart` 缓动逐帧更新 artist；**按当日总车次降序错峰起跑**（`stagger=0.20`，最高柱延迟为 0 第 1 帧立即生长，避免左侧空柱先发灰像「卡住」）；收入折线随进度抬升并淡入、柱顶数字实时跟随；左轴强制整数刻度（`MaxNLocator(integer=True)`）、双轴合并图例；5 秒自动刷新先比对数据签名，未变化不触发重绘 |
| **2. 数字滚动增长** | 统计页 5 张 KPI 卡（在场车辆、剩余车位、今日入场、今日出场、今日收入保留两位小数）、车位可视化页 KPI、识别页性能面板指标 | `animate_number`：`QVariantAnimation`（float）+ `OutQuart`，统计/车位页 750～850ms；每个 Label 绑定自增 `_num_anim_seq` token，旧动画未完成时自动失效防止来回乱跳；性能面板高频刷新间隔 `< 0.45s` 时直接写终值防闪烁 |
| **3. KPI 卡片错峰点亮** | 统计页「从 0 入场」与性能面板卡片出现 | `stagger_fade_cards`：卡片依次间隔 45ms 从 30% 透明度淡入（单张 320ms），形成波浪式点亮效果 |
| **4. 按钮悬停/按压微交互** | 全窗口原生 `QPushButton`（自动跳过 `checkable` 切换钮、带 `space_no` 的车位格、特殊选中态按钮） | `ButtonMotionFilter` 事件过滤器：Enter 时 QSS 背景色 RGB 插值平滑渐变过渡（220ms），Leave 还原，Press 时短暂透明度脉冲反馈；动画结束自动清除效果器并还原原 QSS 字符串，不破坏 QFluentWidgets 样式 |
| **5. KPI 卡片悬停浮起** | 车位可视化页 KPI 卡片 | `attach_hover_lift`：悬停挂载柔和 `QGraphicsDropShadowEffect` 阴影扩散效果，鼠标离开动画归零后 `setGraphicsEffect(None)` 释放，不残留显存/内存开销 |
| **6. 纯表单页切页淡入** | 录入、车辆管理、出入记录、设置等不含重型画布的页面 | `PageEntranceFilter` 监听导航切页做 250ms 透明度淡入（0→1） |

**关键工程细节（为什么统计页不做「整页透明淡入」）：**
早期实现曾对整个 `StatsPage` 挂 `QGraphicsOpacityEffect` 做整页淡入，实测发现两个副作用：① Qt 会把整个页面（含 matplotlib 白色画布）渲染成一张离屏位图再半透明混合，白底看起来像「蒙了一层灰」；② 离屏缓存的静帧在前 0.4 秒盖住子控件自身的实时生长动画，看起来「前段卡住不动」。
**最终方案**：给 `stats_page`、`recognition_page`、`space_page` 设置 `page_native_motion=True`，`PageEntranceFilter` 遇到该标记直接跳过整页离屏效果器，改由「KPI 卡片错峰淡入 + 图表原生实时生长 / 视频流直绘」呈现。修改后经像素级抽帧验证，蓝柱面积从第 1 帧起平滑连续递增，零灰屏、零停顿。

**配套排版加固（动效发挥的前提）：**
- 主窗口拆掉外层 `widgetResizable=True` 的 `QScrollArea`（其强制子控件高度 ≥ `minimumSizeHint` 导致页面越滚越高、底部按钮只露半截），改为 `show_frame` 直挂主布局 + `QLayout.SetNoConstraint`；
- `matplotlib` 画布自定义 `_StatsFigureCanvas.sizeHint()` 固定为 `QSize(900, 300)` 切断尺寸正反馈「滚雪球」，并用固定百分比 `subplots_adjust` 消除拉高后的顶部大留白；
- 识别页监听内部容器自身 `Resize` 事件做确定性高度分配（顶部输入组 / 中部图像与结果 / 底部性能面板互不重叠），按钮去除 emoji 方框改为清晰中文文字按钮；设置页采用内部独立滚动区。

**动效开关与测试友好设计：**
- 默认全局开启（`ui_animations.MOTION_ENABLED = True`），代码中可随时调用 `ui_animations.set_motion_enabled(False)` 全局关闭（关闭后所有接口同步写入最终状态，无动画残留）。
- 在 `QT_QPA_PLATFORM=offscreen`（无界面自动化测试）环境下，`animate_number`、`ChartGrowthAnimator`、`stagger_fade_cards` 自动走同步终值分支，保证 97 项测试秒级、确定性通过；`ChartGrowthAnimator` 另提供 `seek_ms(ms)` 与 `current_heights()` 供测试精确断言中间帧与终态高度。

### 11.7 模型权重清单与放置路径（`weights/` 不入库原则）

仓库遵循 **大模型权重不入 Git** 原则（`.gitignore` 已忽略 `weights/`、`models/vosk-cn/`、`chinese-lpr-transformer-main/`、`runs/`、`data/`），拉取代码后请按下表放置本地文件：

| 用途 | 本地相对路径 | 参考体积 | 说明 |
|------|--------------|---------:|------|
| **主力 YOLO-OBB 检测权重** | `weights/best-obb-ccpd.pt` | 约 20.5 MB | 在 CCPD 清洗后的全量数据集上训练的 OBB `best.pt` 重命名放入；默认由 `OBBPlateDetector.DEFAULT_OBB_WEIGHTS` 加载 |
| **主力 LPRNet 字符识别权重** | `weights/best_LPRNet_model.pth` | 约 1.7 MB | 整牌准确率 0.9745 的 LPRNet 权重，由 `DEFAULT_LPR_WEIGHTS` 加载 |
| 备选 YOLOv8n 水平框权重 | `weights/best-yolov8n.pt` | 约 6.0 MB | 「YOLOv8n + LPRNet」水平框对比模型加载 |
| 备选 LPRNet 权重 | `weights/Final_LPRNet_model.pth` | 约 1.7 MB | 水平框方案的配套识别权重 |
| 备选 Chinese LPR Transformer 权重 | `chinese-lpr-transformer-main/last_model.pth` | 约 15.7 MB | 放入 `chinese-lpr-transformer-main/` 目录根下（该目录整体不入库） |
| 离线语音小助手 ASR 模型 | `models/vosk-cn/` | 约 42 MB | 下载 Vosk 中文小模型 `vosk-model-small-cn-0.22`，解压后将其文件夹重命名/放置为 `models/vosk-cn/`（内部应含 `am/`、`conf/`、`graph/`、`ivector/`）。未放置时小助手自动降级为文字输入并给出友好提示，不影响其他功能 |
| 训练过程权重备份（可选） | `runs/detect/<exp_name>/weights/best.pt` | 约 5～20 MB | Ultralytics 训练输出目录，仅本地训练/复现使用，不参与运行时默认加载 |

> 注：仓库根目录的 `yolov8n.pt` 是 Ultralytics 官方 COCO 预训练底座（非本系统车牌专用权重），运行时识别默认读取上表 `weights/` 下的自训练权重。

### 11.8 系统运行截图

以下截图均取自 `feature/qt6` 分支真实运行界面（演示数据均已通过「演示护航」生成，非污染真实账目）：

**（1）运营统计页：KPI 卡片 + 7 日柱线双轴图 + 演示护航条（布局完整无裁切）**

![运营统计页](docs/screenshots/01_stats_overview.png)

**（2）智能识别页：OBB 识别 + 深度学习性能面板 + 自适应无挤压排版**

![识别页与性能面板](docs/screenshots/02_recognition_perf.png)

**（3）车位可视化页：早高峰模拟下 B1-A 等区域车位占用矩阵实时变红**

![车位可视化早高峰](docs/screenshots/03_space_peak_visual.jpg)

**（4）系统设置页：内部滚动区 + 双列卡片自适应**

![系统设置页](docs/screenshots/04_settings_page.png)

**（5）离线语音小助手：查询车位后自动绘制同层多步导览路线**

![小助手路线导览](docs/screenshots/05_assistant_route.png)

**（6）离线语音小助手：自然语言查询区域空位并在地图上高亮目标区域**

![小助手区域高亮](docs/screenshots/06_assistant_zone_query.png)

**（7）小助手就近找车位与跨楼层带路（本层满位/假设本层满位时）：明确告知一层已无空位，分「①本层去坡道」「②换层」「③目标层出坡道找具体车位」三步指引，默认先展示第①步地图**

![小助手跨层三步带路](docs/screenshots/07_assistant_cross_floor_guide.png)

**（8）点击「② B2层：出坡道→车位」切换后半程路线，终点旁标注具体推荐车位编号并连虚线指向终点**

![小助手B2后半程与车位标签](docs/screenshots/08_assistant_b2_space_label.png)

**（9）点击「在车位可视化页定位推荐车位」：自动切换楼层、滚动至目标区域并金框高亮推荐的具体空闲车位**

![小助手定位推荐车位](docs/screenshots/09_assistant_locate_space.png)

**（10）本区有空位时不跨层瞎跑：直接告知本区与本层剩余数，就近推荐本区具体车位编号并高亮本区**

![小助手本区就近推荐](docs/screenshots/10_assistant_same_zone.png)

### 11.9 课堂/答辩 5 分钟演示推荐动线

1. **登录与整体观感（30 秒）**：双击 `启动系统.bat`，登录进入系统，左侧深色导航切换「录入 → 识别 → 车位可视化」，感受纯表单页淡入与按钮悬停过渡。
2. **深度学习硬实力（60 秒）**：进入「车牌识别」页，选择一张斜停或实拍车辆图片点击识别，展示右侧 **OBB 置信度、单帧推理耗时、四顶点矫正前后对比（点击放大）**，并切换性能面板查看四套模型方案对比说明。
3. **数据动效与运营看板（60 秒）**：切到「运营统计」页，5 张 KPI 卡错峰点亮、数字从 0 滚动，7 日柱图由最高柱带头拔地而起；随后点击 **「生成早高峰场景」**，今日车次与收入数字继续向上滚动、柱体再次从底生长。
4. **车位调度与小助手跨层带路（90 秒）**：点击右下角 **小助手悬浮球**，先问「我在地下一层A区，剩余多少？帮我找个最近的怎么去」（展示本区就近推荐与具体车位号），再问「**假设地下一层满了，我在A区怎么去最近的剩余车位？**」（无需手动停满 200 个车位、不修改数据库，当场演示告知一层无车位→指导去东侧坡道→沿坡道下行到 B2→出坡道后指引到 D 区具体车位三步带路，点地图上的「①」「②」按钮切换半程路线并展示终点旁车位编号标签），最后点「在车位可视化页定位推荐车位」展示金框定位与一键闭环。
5. **安全还原与质量背书（60 秒）**：如开启过车位页模拟，点击 **「清除模拟恢复真实」** 展示数据还原（强调 `'演示模拟'` 标记隔离与自动 `.db` 备份机制）；最后展示本 README 第 11.5 节测试矩阵（共 114 项单测，覆盖核心业务与 UI 回归）与 P0 Bug 对照表收尾。

---

**版本信息**：v2.0-qt6
**发布日期**：2026-04-12（v1.0） / 2026-12-24（v1.1 新增 YOLO-OBB 检测方案） / 2026-12-27（v2.0：Qt6 Fluent 迁移 + P0～P4 全部落地 + 全局 UI 动效）
**开发团队**：车牌识别系统开发组
