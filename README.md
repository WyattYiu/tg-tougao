## tg投稿 · HiveGo 投稿分发机器人

Telegram Bot（aiogram）接收授权用户发来的 115 分享链接 / 文本文件，经 Telethon userbot 转发给 `@HiveGoBot` 完成投稿，自动处理选项按钮（内封字幕、已完结等），结果按日写入 `records/YYYY-MM-DD.tsv`。

### 目录

| 文件 | 说明 |
|---|---|
| `tg_re0_dispatch_bot.py` | 主程序（单文件） |
| `config.example.json` | 配置模板，复制为 `config.json` 后填写 |
| `启动投稿机器人.command` | macOS 双击启动（先杀旧实例，日志追加到 `bot.log`） |
| `requirements.txt` | 依赖：aiogram、telethon |

### 运行

```bash
cp config.example.json config.json   # 填写 bot_token / api_id / api_hash / phone / allowed_users
pip install -r requirements.txt
python3 -u tg_re0_dispatch_bot.py
```

Bot 命令：`/start`、`/status`、`/flush`。

### 安全约定

`config.json`、`*.session*`（Telegram 登录态，等同账号凭证）、`bot.log`、`records/` 均已在 `.gitignore` 中排除，**禁止提交或贴到 issue/评论中**。
