import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass


def _ensure_deps():
    """首次运行自动安装 aiogram / telethon。"""
    try:
        import aiogram  # noqa: F401
        import telethon  # noqa: F401
    except ImportError:
        print("首次运行：正在安装依赖 aiogram / telethon（需要几十秒）...")
        r = subprocess.call(
            [sys.executable, "-m", "pip", "install", "--quiet", "aiogram", "telethon"]
        )
        if r != 0:
            raise SystemExit("依赖安装失败，请手动执行：pip install aiogram telethon")


_ensure_deps()

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import Message
from telethon import TelegramClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

HERE = os.path.dirname(os.path.abspath(__file__))
RECORD_DIR = os.path.join(HERE, "records")

# ================= 配置 =================
# 所有参数都放在脚本同目录的 config.json；没有的话第一次启动会自动生成模板。
DEFAULT_CONFIG = {
    "_说明": "填好 bot_token / api_id / api_hash 后再启动；其余按需调整。",
    "bot_token": "",
    "api_id": 0,
    "api_hash": "",
    "phone": "",
    "target_bot": "@HiveGoBot",
    "points": "4",
    "allowed_users": [],
    "worker_count": 1,
    "delay_seconds": 3.0,
    "wait_reply_seconds": 60.0,
    "parse_wait_seconds": 60.0,
    "max_rounds": 10,
    "batch_window": 6.0,
    "batch_size": 20,
    "batch_gap_seconds": 10,
    "max_doc_links": 3000,
    "seconds_per_link": 17,
    "poll_interval": 1.0,
    "subtitle_option": ["内封"],
    "finished_option": ["已完结"],
    "option_strict": True,
}

SESSION_NAME = os.path.join(HERE, "hivego_userbot")


def load_config():
    """读 config.json；不存在就用默认值生成一份并退出提示。"""
    path = os.path.join(HERE, "config.json")
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                user = json.load(f)
        except Exception as e:
            raise SystemExit(f"config.json 解析失败：{e}")
        cfg.update({k: v for k, v in user.items() if not k.startswith("_")})
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print(f"已生成配置文件 {path}")
        print("请填好 bot_token / api_id / api_hash 后重新启动。")
        raise SystemExit(1)
    if not cfg.get("bot_token") or not cfg.get("api_id") or not cfg.get("api_hash"):
        raise SystemExit("请先在 config.json 里填好 bot_token / api_id / api_hash。")
    return cfg


def apply_config(cfg):
    globals().update(
        BOT_TOKEN=cfg["bot_token"],
        API_ID=int(cfg["api_id"]),
        API_HASH=str(cfg["api_hash"]),
        PHONE=cfg.get("phone") or "",
        TARGET_BOT=cfg["target_bot"],
        POINTS=str(cfg["points"]),
        WORKER_COUNT=int(cfg.get("worker_count") or 1),
        DELAY_SECONDS=float(cfg["delay_seconds"]),
        WAIT_REPLY_SECONDS=float(cfg["wait_reply_seconds"]),
        PARSE_WAIT_SECONDS=float(cfg["parse_wait_seconds"]),
        MAX_ROUNDS=int(cfg["max_rounds"]),
        BATCH_WINDOW=float(cfg["batch_window"]),
        BATCH_SIZE=int(cfg["batch_size"]),
        BATCH_GAP_SECONDS=float(cfg["batch_gap_seconds"]),
        MAX_DOC_LINKS=int(cfg["max_doc_links"]),
        SECONDS_PER_LINK=float(cfg["seconds_per_link"]),
        POLL_INTERVAL=float(cfg["poll_interval"]),
        ALLOWED_USERS=set(cfg.get("allowed_users") or []),
        SUBTITLE_OPTION=list(cfg.get("subtitle_option") or ["内封"]),
        FINISHED_OPTION=list(cfg.get("finished_option") or ["已完结"]),
        OPTION_STRICT=bool(cfg.get("option_strict", True)),
    )


apply_config(load_config())
# =======================================

POINTS_KEYWORDS = ["积分", "points", "score", "定价", "设置"]
PUBLISH_KEYWORDS = ["发布", "publish", "确认", "确定", "提交", "完成"]
# 收紧判断条件：只认非常具体的“已有分享”文案，避免误杀正常流程
EXISTS_KEYWORDS = [
    "已有分享", "更新已有分享", "新增分享", "重复分享"
]
# 115 分享被取消/失效：机器人回“链接解析失败：分享已取消（errno: 4100010）”
CANCELED_KEYWORDS = ["分享已取消", "分享不存在", "分享已失效", "4100010"]
# 发布/更新明确失败提示（例如：❌ 发布失败：分享中包含已存在的文件（SHA1 相同），无需再次分享）
FAIL_KEYWORDS = ["❌", "发布失败", "更新失败", "失败", "错误", "errno"]
# 机器人还在解析：可以多等一会儿
PARSE_HINTS = ["正在解析", "解析中", "请稍候", "正在处理"]
# 点击发布/更新后的过渡提示：需要继续等它变成最终结果
PUBLISH_PENDING_HINTS = PARSE_HINTS + ["正在发布", "发布中", "正在更新", "更新中"]
# 已有分享界面里，这两类按钮不算“分享条目”
SHARE_SKIP_KEYWORDS = ["新增分享", "取消", "cancel", "放弃"]
# 进入已有分享后，可能还要点一次“更新/发布”
UPDATE_KEYWORDS = PUBLISH_KEYWORDS + ["更新", "保存"]

# 发布前要勾的两项（按钮文案按 @HiveGoBot 实际界面）
CHECK_MARKERS = ["✓", "☑", "✅"]        # 按钮前有这些标记 = 已勾上
OPTION_MAX_TRIES = 2

URL_RE = re.compile(r"https?://\S+")


def extract_links(text: str) -> list[str]:
    return URL_RE.findall(text or "")


def extract_unique_links(text: str) -> list[str]:
    """按出现顺序去重，文档里偶尔有重复行"""
    seen, out = set(), []
    for link in extract_links(text):
        if link not in seen:
            seen.add(link)
            out.append(link)
    return out


def decode_bytes(raw: bytes) -> str:
    """115 导出的 txt 基本是 UTF-8，兜底 GB18030"""
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def is_allowed(user_id: int) -> bool:
    return not ALLOWED_USERS or user_id in ALLOWED_USERS


def find_button(buttons, keywords) -> int | None:
    for i, btn in enumerate(buttons):
        text = (btn.text or "").lower()
        if any(k.lower() in text for k in keywords):
            return i
    return None


def hit_exists(text: str) -> bool:
    text = (text or "").lower()
    return any(k.lower() in text for k in EXISTS_KEYWORDS)


def hit_canceled(text: str) -> bool:
    text = (text or "").lower()
    return any(k.lower() in text for k in CANCELED_KEYWORDS)


def hit_failed(text: str) -> bool:
    text = (text or "").lower()
    return any(k.lower() in text for k in FAIL_KEYWORDS)


def record_result(kind: str, link: str, reason: str):
    """失败/跳过追加一行到 records/日期.txt，方便事后重跑"""
    try:
        os.makedirs(RECORD_DIR, exist_ok=True)
        path = os.path.join(RECORD_DIR, f"{time.strftime('%Y-%m-%d')}.txt")
        clean = (reason or "").replace("\n", " ").replace("\t", " ").strip()
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}\t{kind}\t{link}\t{clean}\n")
    except Exception:
        logging.exception("写记录文件失败")


@dataclass
class Job:
    link: str
    chat_id: int
    user_id: int


batch_queue: asyncio.Queue[tuple[int, list[Job]]] = asyncio.Queue()

pending_batch: list[Job] = []
pending_chat_id: int | None = None
batch_timer: asyncio.TimerHandle | None = None

# 总进度：progress_total 是累计提交的链接，progress_done 是已开始处理的条数
progress_total = 0
progress_done = 0
batch_total = 0
batch_done = 0

router = Router()


async def flush_batch() -> int:
    global pending_batch, pending_chat_id, batch_timer, progress_total, batch_total
    if not pending_batch:
        return 0
    jobs = pending_batch
    chat_id = pending_chat_id
    pending_batch = []
    pending_chat_id = None
    if batch_timer:
        batch_timer.cancel()
        batch_timer = None
    chunks = (len(jobs) + BATCH_SIZE - 1) // BATCH_SIZE
    for start in range(0, len(jobs), BATCH_SIZE):
        await batch_queue.put((chat_id, jobs[start:start + BATCH_SIZE]))
    progress_total += len(jobs)
    batch_total += chunks
    logging.info(
        "批次提交：%d 条，分 %d 批（每批 %d）；累计 %d 条 / %d 批",
        len(jobs), chunks, BATCH_SIZE, progress_total, batch_total,
    )
    return len(jobs)


def schedule_auto_flush():
    global batch_timer
    if batch_timer:
        batch_timer.cancel()
    loop = asyncio.get_running_loop()
    batch_timer = loop.call_later(
        BATCH_WINDOW,
        lambda: asyncio.create_task(flush_batch()),
    )


@router.message(Command("start"))
async def cmd_start(message: Message):
    if not is_allowed(message.from_user.id):
        await message.answer("无权限。")
        return
    await message.answer(
        "发送 115 分享链接给我，可以一次发多条，也可以连续发多条消息。\n"
        "也可以直接把 115 导出的 .txt 文件发给我（一行一个链接，自动去重）。\n"
        f"我会在最后一次收到链接后等待 {int(BATCH_WINDOW)} 秒，然后逐条交给 @HiveGoBot 处理，"
        "全部完成后汇总成功/跳过/失败结果。\n"
        f"超过 {BATCH_SIZE} 条会自动分批，批与批之间停 {BATCH_GAP_SECONDS} 秒，每批单独出汇总。\n"
        "如果 @HiveGoBot 提示“已有分享”，会选第一条已有分享去更新（不取消、不新增）。\n"
        "如果提示“分享已取消 / 链接解析失败”，会自动跳过这条。\n"
        "发布前会自动勾上「字幕内封」；剧集还会勾「已完结」（电影面板没有这个选项，跳过）。\n\n"
        "命令：\n"
        "/flush  立即开始处理当前批次\n"
        "/status 查看当前批次和队列"
    )


@router.message(Command("status"))
async def cmd_status(message: Message):
    if not is_allowed(message.from_user.id):
        await message.answer("无权限。")
        return
    left = max(0, progress_total - progress_done)
    pct = 100 * progress_done / max(1, progress_total)
    eta = int((left * SECONDS_PER_LINK) / 60)
    await message.answer(
        f"当前累积中：{len(pending_batch)} 条\n"
        f"待处理批次：{batch_queue.qsize()} 批（已完成 {batch_done}/{batch_total} 批）\n"
        f"总进度：{progress_done}/{progress_total}（{pct:.1f}%），"
        f"剩余 {left} 条，预计还需约 {eta} 分钟"
    )


@router.message(Command("flush"))
async def cmd_flush(message: Message):
    if not is_allowed(message.from_user.id):
        await message.answer("无权限。")
        return
    n = await flush_batch()
    if n:
        chunks = (n + BATCH_SIZE - 1) // BATCH_SIZE
        await message.answer(f"已提交 {n} 条，分 {chunks} 批（每批最多 {BATCH_SIZE} 条）开始处理。")
    else:
        await message.answer("当前没有待处理的链接。")


@router.message(F.text)
async def handle_links(message: Message):
    if not is_allowed(message.from_user.id):
        await message.answer("无权限。")
        return

    links = extract_links(message.text or "")
    if not links:
        await message.answer("没有识别到 http(s) 链接。")
        return

    global pending_chat_id
    pending_chat_id = message.chat.id
    for link in links:
        pending_batch.append(
            Job(link=link, chat_id=message.chat.id, user_id=message.from_user.id)
        )
    schedule_auto_flush()

    await message.answer(
        f"已收到 {len(links)} 条，当前批次共 {len(pending_batch)} 条。\n"
        f"继续发或等 {int(BATCH_WINDOW)} 秒自动处理；发 /flush 可立即处理。"
    )


@router.message(F.document)
async def handle_document(message: Message):
    """支持直接发 115 导出的 txt（一行一个链接）"""
    if not is_allowed(message.from_user.id):
        await message.answer("无权限。")
        return

    doc = message.document
    name = doc.file_name or "文件"
    if not name.lower().endswith((".txt", ".text")):
        await message.answer("只支持 .txt 文本文件（一行一个 115 链接）。")
        return

    try:
        buf = await message.bot.download(doc)
        content = decode_bytes(buf.read())
    except Exception as e:
        await message.answer(f"下载文件失败：{e}")
        return

    links = extract_unique_links(content)
    if not links:
        await message.answer("文件里没识别到 http(s) 链接。")
        return

    note = ""
    if len(links) > MAX_DOC_LINKS:
        note = f"超过上限 {MAX_DOC_LINKS} 条，只处理前 {MAX_DOC_LINKS} 条。\n"
        links = links[:MAX_DOC_LINKS]

    global pending_chat_id
    pending_chat_id = message.chat.id
    queued = {job.link for job in pending_batch}
    new_links = [l for l in links if l not in queued]
    for link in new_links:
        pending_batch.append(
            Job(link=link, chat_id=message.chat.id, user_id=message.from_user.id)
        )
    schedule_auto_flush()

    if new_links:
        eta = max(1, int(len(new_links) * SECONDS_PER_LINK / 60))
        chunks = (len(new_links) + BATCH_SIZE - 1) // BATCH_SIZE
        tail = f"共 {chunks} 批（每批最多 {BATCH_SIZE} 条），预计约 {eta} 分钟。"
    else:
        tail = "这些链接都已在当前批次里。"
    await message.answer(
        f"从「{name}」读到 {len(links)} 条链接，新加入 {len(new_links)} 条，"
        f"当前批次共 {len(pending_batch)} 条。\n"
        f"{note}"
        f"{int(BATCH_WINDOW)} 秒后自动开始，或发 /flush 立即开始；{tail}"
    )


class HiveGoUserbot:
    def __init__(self):
        self.client = TelegramClient(SESSION_NAME, API_ID, API_HASH)

    async def start(self):
        await self.client.start(phone=PHONE if PHONE else None)
        me = await self.client.get_me()
        logging.info("Userbot 已登录：%s", me.username or me.id)

    async def stop(self):
        await self.client.disconnect()

    async def _latest_message(self):
        msgs = await self.client.get_messages(TARGET_BOT, limit=1)
        return msgs[0] if msgs else None

    async def _fetch(self, msg_id):
        """按 id 取消息，能拿到“编辑后”的最新内容"""
        try:
            msgs = await self.client.get_messages(TARGET_BOT, ids=[msg_id])
        except Exception:
            return None
        return msgs[0] if msgs else None

    async def _newer_inbound(self, min_id, limit=10):
        """比 min_id 新的、机器人发来的消息（按新到旧）"""
        try:
            msgs = await self.client.get_messages(TARGET_BOT, min_id=min_id, limit=limit)
        except Exception:
            return []
        return [m for m in msgs if m and not getattr(m, "out", False)]

    @staticmethod
    def _sig(msg):
        if not msg:
            return None
        markup = ""
        if msg.reply_markup:
            markup = "|".join(
                (b.text or "")
                for row in msg.reply_markup.rows
                for b in row.buttons
            )
        return (msg.id, msg.edit_date, msg.text, markup)

    async def _wait_for_update(self, old_msg, timeout=15):
        """等 this 条消息变化：可能被编辑，也可能机器人另发了一条

        不能只看“最新一条” —— 我们刚发出去的积分值「4」也在会话里，
        它比面板新，会把面板的编辑挡住。
        """
        old_sig = self._sig(old_msg)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            await asyncio.sleep(POLL_INTERVAL)
            fresh = await self._fetch(old_msg.id)
            if fresh is not None and self._sig(fresh) != old_sig:
                return fresh
            newer = await self._newer_inbound(old_msg.id)
            if newer:
                return newer[0]
        fresh = await self._fetch(old_msg.id)
        if fresh is not None:
            return fresh
        newer = await self._newer_inbound(old_msg.id)
        return newer[0] if newer else await self._latest_message()

    @staticmethod
    def _is_publish_pending(msg) -> bool:
        if not msg or msg.reply_markup:
            return False
        text = msg.text or ""
        return any(k in text for k in PUBLISH_PENDING_HINTS)

    async def _wait_for_final_publish(self, old_msg, timeout=25):
        """点发布后可能会先出现「⏳ 正在发布...」，跳过过渡态直到拿到最终回执"""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        cur = old_msg
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return cur if cur is not old_msg else None
            nxt = await self._wait_for_update(cur, timeout=remaining)
            if nxt is None or self._sig(nxt) == self._sig(cur):
                return cur if cur is not old_msg else None
            cur = nxt
            if self._is_publish_pending(cur):
                logging.info(
                    "发布过渡状态：%s，继续等待最终结果...",
                    (cur.text or "").replace("\n", " ")[:80],
                )
                continue
            return cur

    def _is_exists_panel(self, msg) -> bool:
        """是不是“选择已有分享”那个面板：有分享条目、没有发布按钮

        不能只看文字 —— 进入编辑后的面板文案里也可能出现“已有分享”。
        """
        buttons = self._flat_buttons(msg)
        if not buttons:
            return False
        if any("新增分享" in (b.text or "") for b in buttons):
            return True
        if find_button(buttons, PUBLISH_KEYWORDS) is not None:
            return False
        return hit_exists(msg.text or "")

    @staticmethod
    def _existing_share_index(buttons):
        """已有分享界面里第一条具体分享（跳过“新增分享 / 取消”）"""
        for i, b in enumerate(buttons):
            t = (b.text or "").lower()
            if any(k.lower() in t for k in SHARE_SKIP_KEYWORDS):
                continue
            return i
        return None

    async def _enter_existing(self, msg):
        """点第一条已有分享，进入它的编辑界面"""
        buttons = self._flat_buttons(msg)
        idx = self._existing_share_index(buttons)
        if idx is None:
            return None
        logging.info("已有分享，选第一条：%s", buttons[idx].text)
        return await self._click_and_wait(msg, idx)

    @staticmethod
    def _flat_buttons(msg):
        if not msg or not msg.reply_markup:
            return []
        return [b for row in msg.reply_markup.rows for b in row.buttons]

    @staticmethod
    def _is_checked(text):
        """按钮前有 ✓ 就是已勾上，比如「✓ 1080P」「✓ 🔒 隐藏链接」"""
        return any(m in (text or "") for m in CHECK_MARKERS)

    async def _click_and_wait(self, msg, idx):
        buttons = self._flat_buttons(msg)
        target = buttons[idx].text if 0 <= idx < len(buttons) else str(idx)
        logging.info("点击「%s」", target)
        await msg.click(idx)
        fresh = await self._wait_for_update(msg)
        if fresh is not None:
            logging.info(
                "点击后面板：%s | 按钮 %d 个",
                (fresh.text or "").replace("\n", " ")[:80],
                len(self._flat_buttons(fresh)),
            )
        return fresh

    async def _ensure_option(self, current, label, keywords):
        """勾选项；返回 (最新消息, 状态, 说明)，状态：ok / missing / fail"""
        for attempt in range(1, OPTION_MAX_TRIES + 1):
            buttons = self._flat_buttons(current)
            if not buttons:
                return current, "fail", f"{label}：当前面板没有按钮"

            idx = find_button(buttons, keywords)
            if idx is None:
                return current, "missing", f"{label}：面板没有这个选项"

            text = buttons[idx].text or ""
            if self._is_checked(text):
                return current, "ok", f"{label}：已是「{text}」"

            logging.info("%s 第 %d 次点击：%s", label, attempt, text)
            current = await self._click_and_wait(current, idx)
            if current is None:
                return None, "fail", f"{label}：点击后没有更新"

            buttons = self._flat_buttons(current)
            idx = find_button(buttons, keywords)
            new_text = buttons[idx].text if idx is not None else ""
            if idx is not None and (self._is_checked(new_text) or new_text != text):
                return current, "ok", f"{label}：{text} → {new_text}"

        return current, "fail", f"{label}：点了 {OPTION_MAX_TRIES} 次还是没勾上"

    async def _apply_options(self, current):
        """勾上「内封」+「已完结」，返回 (最新消息, 是否都成功, 说明)

        「已完结」是可选：电影的面板本来就没有这个按钮，跳过就好，不算失败。
        """
        notes = []
        ok_all = True
        for label, keywords, required in (
            ("字幕内封", SUBTITLE_OPTION, True),
            ("已完结", FINISHED_OPTION, False),
        ):
            current, status, note = await self._ensure_option(current, label, keywords)
            if status == "ok":
                notes.append("✓ " + note)
            elif status == "missing" and not required:
                notes.append("－ " + note + "，跳过")
            else:
                notes.append("✗ " + note)
                ok_all = False
            if current is None:
                break
        return current, ok_all, "；".join(notes)

    async def process_link(self, raw_text: str) -> str:
        links = extract_links(raw_text)
        link = links[0] if links else raw_text.strip()

        logging.info("发送给 %s：%s", TARGET_BOT, link)
        try:
            # 只认“这条链接之后、机器人发来的消息”，不管是新发的还是编辑的
            sent = await self.client.send_message(TARGET_BOT, link)
            base_id = getattr(sent, "id", 0) or 0

            loop = asyncio.get_running_loop()
            started = loop.time()
            deadline = started + WAIT_REPLY_SECONDS
            current = None
            last_sig = None
            while loop.time() < deadline:
                await asyncio.sleep(POLL_INTERVAL)
                msgs = await self._newer_inbound(base_id)
                if not msgs:
                    continue
                msg = max(msgs, key=lambda m: m.id)
                sig = self._sig(msg)
                if sig == last_sig:
                    continue
                last_sig = sig
                text = msg.text or ""
                current = msg
                logging.info("收到回复：%s", text[:120])

                # 还在解析：把等待时间放宽到 PARSE_WAIT_SECONDS
                if any(k in text for k in PARSE_HINTS) and deadline < started + PARSE_WAIT_SECONDS:
                    deadline = started + PARSE_WAIT_SECONDS
                    logging.info("解析中，继续等待（最多 %.0f 秒）", PARSE_WAIT_SECONDS)
                    continue

                # 分享被取消/失效（链接解析失败），直接跳过这条
                if hit_canceled(text):
                    return f"已取消（分享已取消）：{text[:120]}"

                # 有按钮就去走积分/勾选/发布
                if msg.reply_markup:
                    return await self._handle_buttons(msg)

                if hit_exists(text):
                    return f"已存在：{text[:120]}"

                if not msg.reply_markup and hit_failed(text):
                    return f"发布失败：{text[:120]}"

            last = (current.text or "")[:120] if current else "(无)"
            waited = int(loop.time() - started)
            return f"等待面板超时（{waited} 秒），最后一条：{last}"
        except Exception as e:
            return f"发送/等待异常：{e}"

    async def _handle_buttons(self, msg) -> str:
        current = msg
        points_set = False
        options_done = False
        option_problem = ""
        update_times = 0

        for round_no in range(MAX_ROUNDS):
            if not current or not current.reply_markup:
                text = (current.text or "")[:200] if current else ""
                if hit_failed(text):
                    return f"发布失败：{text}"
                if update_times:
                    return f"已点击发布（更新已有分享）。最新回执：{text or '(无文本)'}"
                return "当前消息没有按钮，流程结束。"

            # 分享被取消/失效：跳过
            if hit_canceled(current.text or ""):
                return f"已取消（分享已取消）：{(current.text or '')[:120]}"

            buttons = [
                b for row in current.reply_markup.rows for b in row.buttons
            ]
            button_texts = [b.text for b in buttons]
            logging.info(
                "第 %s 轮面板：%s | 按钮 %d 个：%s",
                round_no + 1,
                (current.text or "").replace("\n", " ")[:80],
                len(button_texts),
                button_texts,
            )

            # 已有分享：点第一条进去更新，不取消
            if self._is_exists_panel(current):
                update_times += 1
                if update_times > 2:
                    return "已有分享界面反复出现，未完成更新。"
                current = await self._enter_existing(current)
                if current is None:
                    return "已有分享界面里没有可选的分享。"
                points_set = False
                options_done = False
                continue

            if not points_set:
                idx = find_button(buttons, POINTS_KEYWORDS)
                if idx is not None:
                    text = buttons[idx].text or ""
                    # 已经是 4 积分（更新已有分享时常见）就不再点一遍
                    if re.search(rf"积分\s*[:：]\s*{re.escape(POINTS)}\b", text):
                        logging.info("积分已是 %s，跳过：%s", POINTS, text)
                        points_set = True
                        continue

                    logging.info("点击积分按钮：%s", text)
                    current = await self._click_and_wait(current, idx)
                    if current is None:
                        return "点击积分按钮后未收到更新。"

                    nxt_text = (current.text or "").lower()
                    need_input = (
                        not current.reply_markup
                        or any(k in nxt_text for k in ["输入", "发送", "积分", "points"])
                    )
                    if need_input:
                        logging.info("发送积分值：%s", POINTS)
                        await self.client.send_message(TARGET_BOT, POINTS)
                        current = await self._wait_for_update(current)
                        if current is None:
                            return "发送积分后未收到更新。"

                    points_set = True
                    continue

            # 发布前先把「字幕内封」「已完结」勾上
            if not options_done:
                current, ok, note = await self._apply_options(current)
                options_done = True
                logging.info("勾选选项：%s", note)
                if not ok:
                    option_problem = note
                    if OPTION_STRICT:
                        return f"选项没勾上，已停止发布：{note}"
                if not current or not current.reply_markup:
                    return f"勾选后没有按钮，流程结束（{note}）"
                continue

            idx = find_button(buttons, UPDATE_KEYWORDS)
            if idx is not None:
                logging.info("点击发布按钮：%s", buttons[idx].text)
                await current.click(idx)
                # 等面板真正变化（跳过「⏳ 正在发布...」过渡态，直到拿到最终回执）
                final = await self._wait_for_final_publish(current, timeout=25)
                if final is None:
                    return "点击发布后未收到回执（超时）。"
                final_text = (final.text or "")[:200]
                logging.info(
                    "发布回执：%s",
                    final_text.replace("\n", " ") if final_text else "(无文本)",
                )
                if self._is_publish_pending(final):
                    return f"发布超时（仍停留在：{final_text}）"

                # 发布后提示已有分享：选第一条进去更新，再重新走一遍设置
                if final.reply_markup and self._is_exists_panel(final):
                    update_times += 1
                    if update_times > 2:
                        return "更新后仍提示已有分享，未完成。"
                    current = await self._enter_existing(final)
                    if current is None:
                        return "已有分享界面里没有可选的分享。"
                    points_set = False
                    options_done = False
                    logging.info("进入已有分享，重新设置后再发布")
                    continue

                if hit_canceled(final_text):
                    return f"已取消（分享已取消）：{final_text[:120]}"

                if hit_failed(final_text):
                    return f"发布失败：{final_text}"

                if hit_exists(final_text):
                    return f"已存在：{final_text}"

                tag = "（更新已有分享）" if update_times else ""
                if option_problem:
                    return (
                        f"已点击发布{tag}（选项没勾全：{option_problem}）。"
                        f"最新回执：{final_text or '(无文本)'}"
                    )
                return f"已点击发布{tag}。最新回执：{final_text or '(无文本)'}"

            return (
                "未识别到积分/发布按钮，已停止。"
                f"当前按钮：{button_texts}。请根据实际按钮文本调整关键词。"
            )

        return "超过最大点击轮次，未完成。"


async def worker(bot: Bot, ub: HiveGoUserbot):
    global progress_done, batch_done
    while True:
        chat_id, jobs = await batch_queue.get()
        total = len(jobs)
        batch_done += 1
        batch_no = batch_done
        try:
            logging.info(
                "开始处理第 %d/%d 批：本批 %d 条 | 总进度 %d/%d（%.1f%%）",
                batch_no, batch_total, total, progress_done, progress_total,
                100 * progress_done / max(1, progress_total),
            )
            await bot.send_message(
                chat_id,
                f"开始处理第 {batch_no}/{batch_total} 批，共 {total} 条\n"
                f"总进度：{progress_done}/{progress_total}",
            )
            failed: list[tuple[str, str]] = []
            skipped: list[tuple[str, str]] = []
            success = 0
            updated = 0
            start_ts = asyncio.get_running_loop().time()

            for i, job in enumerate(jobs, 1):
                progress_done += 1
                logging.info("==============================")
                logging.info(
                    "===== 本批 [%d/%d] 开始 | 总进度 %d/%d（%.1f%%）：%s =====",
                    i, total, progress_done, progress_total,
                    100 * progress_done / max(1, progress_total), job.link,
                )
                try:
                    result = await ub.process_link(job.link)
                    if result.startswith("已点击发布"):
                        success += 1
                        if "更新已有分享" in result:
                            updated += 1
                        logging.info(
                            "===== 本批 [%d/%d] 成功 | 总进度 %d/%d：%s —— %s =====",
                            i, total, progress_done, progress_total, job.link, result,
                        )
                    elif result.startswith(("已存在", "已取消")):
                        skipped.append((job.link, result))
                        record_result("跳过", job.link, result)
                        logging.info(
                            "===== 本批 [%d/%d] 跳过 | 总进度 %d/%d：%s =====",
                            i, total, progress_done, progress_total, job.link,
                        )
                    else:
                        failed.append((job.link, result))
                        record_result("失败", job.link, result)
                        logging.warning(
                            "===== 本批 [%d/%d] 失败 | 总进度 %d/%d：%s —— %s =====",
                            i, total, progress_done, progress_total, job.link, result,
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logging.exception(
                        "===== 本批 [%d/%d] 异常：%s =====",
                        i, total, job.link,
                    )
                    failed.append((job.link, f"异常：{e}"))
                    record_result("失败", job.link, f"异常：{e}")

                logging.info(
                    "===== 本批 [%d/%d] 完成，累计成功 %d，跳过 %d，失败 %d | 总进度 %d/%d =====",
                    i, total, success, len(skipped), len(failed),
                    progress_done, progress_total,
                )
                logging.info("==============================")

                if i < total:
                    logging.info(
                        "等待 %.0f 秒后处理下一条...", DELAY_SECONDS
                    )
                    await asyncio.sleep(DELAY_SECONDS)

            elapsed = int(asyncio.get_running_loop().time() - start_ts)
            pct = 100 * progress_done / max(1, progress_total)
            left_links = max(0, progress_total - progress_done)
            left_batches = max(0, batch_total - batch_no)
            eta = int((left_links * SECONDS_PER_LINK + left_batches * BATCH_GAP_SECONDS) / 60)

            lines = [
                f"第 {batch_no}/{batch_total} 批完成：共 {total} 条，成功 {success}"
                f"（其中更新 {updated}），跳过 {len(skipped)}，失败 {len(failed)}，"
                f"耗时约 {elapsed} 秒\n"
                f"总进度：{progress_done}/{progress_total}（{pct:.1f}%），"
                f"剩余 {left_links} 条 / {left_batches} 批，预计还需约 {eta} 分钟"
            ]
            if skipped:
                lines.append("")
                lines.append("跳过：")
                for idx, (link, reason) in enumerate(skipped, 1):
                    lines.append(f"{idx}. {link}")
                    lines.append(f"   回执：{reason}")
            if failed:
                lines.append("")
                lines.append("失败列表：")
                for idx, (link, reason) in enumerate(failed, 1):
                    lines.append(f"{idx}. {link}")
                    lines.append(f"   原因：{reason}")
            if skipped or failed:
                lines.append("")
                lines.append(f"完整记录：records/{time.strftime('%Y-%m-%d')}.txt")

            text = "\n".join(lines)
            if len(text) > 3900:
                text = text[:3900] + "\n...(已截断)"
            logging.info(
                "批次结束：[%d/%d] 成功 %d，跳过 %d，失败 %d，耗时 %d 秒 | 总进度 %d/%d（%.1f%%）",
                batch_no, batch_total, success, len(skipped), len(failed), elapsed,
                progress_done, progress_total, pct,
            )
            await bot.send_message(chat_id, text)

        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("批次处理异常")
        finally:
            batch_queue.task_done()

        # 还有下一批就先歇一会儿，别一路连轴转
        if batch_queue.qsize() > 0 and BATCH_GAP_SECONDS:
            logging.info("批次间等待 %d 秒，剩余 %d 批", BATCH_GAP_SECONDS, batch_queue.qsize())
            await asyncio.sleep(BATCH_GAP_SECONDS)


async def main():
    bot = Bot(BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)

    ub = HiveGoUserbot()
    await ub.start()

    workers = [
        asyncio.create_task(worker(bot, ub))
        for _ in range(max(1, WORKER_COUNT))
    ]

    try:
        await dp.start_polling(bot)
    finally:
        for w in workers:
            w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        await ub.stop()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())