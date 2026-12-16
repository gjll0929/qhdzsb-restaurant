@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   酒水库存系统 - 本地启动
echo ============================================
echo.
echo 正在启动服务，请保持此窗口打开...
echo 启动后，在同一网络的手机/电脑浏览器打开：
echo.
echo    http://本机IP:5000
echo.
echo （本机可用 http://localhost:5000 访问）
echo 停止服务：按 Ctrl+C
echo.
python app.py
pause
