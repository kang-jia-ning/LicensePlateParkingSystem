#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
此脚本将UIProgram目录下的.ui文件转换为相应的.py文件
"""

import os
from PyQt6 import uic

def convert_ui_files():
    # 确保我们在正确的目录中
    script_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(script_dir)
    
    # 获取UIProgram目录中的所有.ui文件
    ui_dir = os.path.join(script_dir, 'UIProgram')
    print(f"正在转换 {ui_dir} 中的UI文件...")
    
    if not os.path.exists(ui_dir):
        print(f"错误：目录 {ui_dir} 不存在！")
        return
    
    for filename in os.listdir(ui_dir):
        if filename.endswith('.ui'):
            ui_file = os.path.join(ui_dir, filename)
            py_file = os.path.join(ui_dir, filename.replace('.ui', '.py'))
            
            print(f"正在转换 {ui_file} 为 {py_file}")
            
            try:
                with open(py_file, 'w', encoding='utf-8') as f:
                    uic.compileUi(ui_file, f)
                print(f"成功转换 {filename}")
            except Exception as e:
                print(f"转换 {filename} 时出错: {str(e)}")
    
    print("所有UI文件转换完成！")

if __name__ == "__main__":
    convert_ui_files() 