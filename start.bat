@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [!] 未找到 .venv，请先按 README 第二节创建虚拟环境并安装依赖。
  pause
  exit /b 1
)
echo 正在启动科研论文原始数据汇交管理平台 ... 浏览器访问 http://127.0.0.1:5000
".venv\Scripts\python.exe" run.py
pause
