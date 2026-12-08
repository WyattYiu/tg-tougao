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

### 配置项（`config.json`）

| 字段 | 说明 |
|---|---|
| `bot_token` / `api_id` / `api_hash` / `phone` | Bot 与 userbot 凭证（必填，勿提交） |
| `allowed_users` | 允许使用的 Telegram 用户 ID 列表 |
| `target_bot` | 投稿目标机器人，默认 `@HiveGoBot` |
| `points` | 投稿积分选项 |
| `worker_count` / `delay_seconds` / `wait_reply_seconds` / `parse_wait_seconds` / `max_rounds` / `poll_interval` | 并发、等待与轮询控制 |
| `batch_window` / `batch_size` / `batch_gap_seconds` | 批量合并窗口、每批条数、批间隔 |
| `max_doc_links` / `seconds_per_link` | 文本文件链接上限与单条耗时估算 |
| `subtitle_option` / `finished_option` / `option_strict` | 发布前需勾选的按钮文案及是否严格匹配 |

### 开发与协作

- 代码目录：`~/multica/tg/tg投稿`（Multica 项目「tg投稿」），远端为 GitHub 私有仓库，分支 `main`。
- 同一 Bot Token / 登录态**只能运行一个实例**，否则会出现 Conflict 并可能使 userbot 登录失效。
- 提交前确认 `git status` 中没有 `config.json`、`*.session*`、`bot.log`、`records/`。
