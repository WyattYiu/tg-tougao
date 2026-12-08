#!/bin/bash
# 双击运行投稿机器人；启动前先杀掉旧实例，避免 Conflict 报错；日志同时写入 bot.log
cd "$(dirname "$0")"
pkill -f "tg_re0_dispatch_bot.py" 2>/dev/null
sleep 1
python3 -u tg_re0_dispatch_bot.py 2>&1 | tee -a bot.log
echo
echo "机器人已退出，按任意键关闭窗口..."
read -n 1 -s
