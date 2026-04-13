#coding:utf-8
# 车辆登记信息数据
data_path = 'data/register_info.csv'

# 车辆图片存储路径
img_path = 'data/imgs'

# 车辆识别的打卡信息
clock_on_records_file = 'data/clock_in_records.csv'

# 软件背景壁纸
mainwin_bg_img = 'UIProgram/ui_imgs/bgs/bg8.jpg'
# mainwin_bg_img = 'UIProgram/ui_imgs/bgs/停车2.png'

# 软件登录数据库：存储用户名与密码
users_database_path = "data/users.db"

# 总车位数目
total_num = 1000


UDP_SERVER_IP = "0.0.0.0"      # UDP服务端IP地址（监听所有接口）
UDP_SERVER_PORT = 8888           # UDP服务端端口
UDP_CLIENT_IP = "192.168.181.164"   # 舵机控制器IP地址
UDP_CLIENT_PORT = 65319           # 舵机控制器端口

# 舵机控制指令
GATE_OPEN_CMD = "GATE_OPEN"
GATE_CLOSE_CMD = "GATE_CLOSE"
GATE_STOP_CMD = "GATE_STOP"