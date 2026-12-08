#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MoFish 主入口
==============

WebSocket 背词与进度查询，可选 REST 进度查询，伪装日志与单键交互。

作者: U2y
Python: 3.8+
"""

import os
import sys
import json
import time
import random
import asyncio
import argparse
import shutil
import subprocess
import requests
from collections import deque
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any

from rich.console import Console
from rich.table import Table
from rich.text import Text
from rich.panel import Panel

from momo_ws import MaimemoWSClient

try:
    import readchar
except ImportError:
    readchar = None


# ============================================================================
# 配置
# ============================================================================

__version__ = "0.2.0"
API_BASE_URL = "https://open.maimemo.com/open"


# ============================================================================
# JSONL Session Record
# ============================================================================

def append_session_record(record: dict, data_dir: str) -> None:
    """Append a session record to sessions.jsonl. Silently ignores write failures."""
    try:
        os.makedirs(data_dir, exist_ok=True)
        path = os.path.join(data_dir, "sessions.jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ============================================================================
# 单键读取
# ============================================================================

def read_key() -> str:
    """单键读取，无需回车。优先使用 readkey 避免方向键拆成多个字符。"""
    reader = getattr(readchar, "readkey", None) or getattr(readchar, "readchar", None)
    if reader is not None:
        try:
            ch = reader()
        except KeyboardInterrupt:
            raise
        except Exception:
            ch = input().strip()[:1] or "\n"
    else:
        ch = input().strip()[:1] or "\n"
    if ch == "\x03":
        raise KeyboardInterrupt
    return "\n" if ch in ("\r", "\n") else ch


async def async_read_key() -> str:
    """在线程池中等待按键，避免阻塞 WebSocket 的 asyncio 接收循环。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, read_key)


_say_process: Optional[subprocess.Popen] = None


def stop() -> None:
    global _say_process
    if _say_process is not None and _say_process.poll() is None:
        try:
            _say_process.terminate()
        except ProcessLookupError:
            pass
        _say_process.wait()
    _say_process = None


def speak(text: str) -> bool:
    global _say_process
    say = shutil.which("say")
    if not text or not say:
        return False
    stop()
    try:
        _say_process = subprocess.Popen([say, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True


# ============================================================================
# REST: 取学习进度
# ============================================================================

class MaimemoRESTClient:
    """仅用于获取今日学习进度（已完成/总数/已用时长）"""

    def __init__(self, api_token: str):
        self.api_token = api_token.strip()
        self.base_url = API_BASE_URL
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        self.timeout = (10, 30)

    def get_study_progress(self) -> Dict[str, Any]:
        resp = self.session.post(
            f"{self.base_url}/api/v1/study/get_study_progress",
            json={}, timeout=self.timeout,
        )
        return resp.json().get("data", {}).get("progress", {}) if resp.ok else {}

    def close(self):
        self.session.close()


# ============================================================================
# 伪装日志辅助 - 单词显示（两屏式）
# ============================================================================

# 第一屏(召回阶段)：伪装日志只露拼写
DISGUISE_RECALL = [
    '[{ts}] [INFO] Loading package "{w}" (v{ver}) successfully.',
    '[{ts}] [DEBUG] SELECT * FROM vocabulary WHERE word="{w}" LIMIT 1;',
    '[{ts}] [INFO] Module "{w}" imported successfully.',
    '[{ts}] [WARN] Cache miss for key: {w}, fetching from disk...',
    '[{ts}] [INFO] Compiling regex: ^{w}$ - 0 errors',
    '[{ts}] [DEBUG] Redis HGET dict:{w} -> hit',
    '[{ts}] [INFO] HTTP GET /api/vocab/{w} - 200 OK ({lat}ms)',
    '[{ts}] [INFO] [ThreadPool-{tid}] Processing: resolve("{w}")',
    '[{ts}] [DEBUG] pytest collected: test_{w}',
    '[{ts}] [INFO] webpack: Built module "{w}.js" ({sz}KB)',
]


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def render_recall_line(console: Console, spelling: str, theme: str = "default") -> None:
    """渲染第一屏：单词以假乱真嵌进日志，单词高亮"""
    if theme == "minimal":
        console.print(Text(spelling, style="bold bright_green"))
        return
    template = random.choice(THEMES[theme]["recall"])
    line = template.format(
        ts=_now(), w=spelling,
        ver=f"{random.randint(1,5)}.{random.randint(0,9)}.{random.randint(0,99)}",
        lat=random.randint(8, 240),
        tid=random.randint(1, 16),
        sz=random.randint(2, 96),
    )
    # 把 spelling 那一段高亮，其余 dim
    if spelling in line:
        before, _, after = line.partition(spelling)
        text = Text()
        text.append(before, style="cyan")
        text.append(spelling, style="bold bright_green")
        text.append(after, style="cyan")
        console.print(text)
    else:
        console.print(Text(line, style="cyan"))


def render_recall_lines(console, spelling, theme):
    noise = THEMES[theme]["noise"]
    if noise:
        for _ in range(random.randint(2, 4)):
            render_recall_line(console, random.choice(noise), theme)
    render_recall_line(console, spelling, theme)


def is_reveal_key(key):
    return key == "\n" or (len(key) == 1 and key.isprintable())


def render_answer_panel(console: Console, word: Dict[str, Any], status: Optional[str] = None) -> None:
    """渲染答案屏：伪装成 API Response 的 JSON，含释义"""
    learning, color = {
        "FAMILIAR": ("认识", "bright_green"), "VAGUE": ("模糊", "yellow"),
        "FORGET": ("忘记", "bright_red"), "WELL_FAMILIAR": ("太简单", "bright_cyan"),
    }.get(status, (None, "white"))
    payload = {
        "status": "success",
        "code": 200,
        "data": {
            "word": word.get("spelling", ""),
            "phonetic_us": word.get("phonetic_us", ""),
            "phonetic_uk": word.get("phonetic_uk", ""),
            "interpretation": word.get("interpretation", ""),
            "difficulty": word.get("difficulty", 0),
        },
    }
    if word.get("hyphenation"):
        payload["data"]["hyphenation"] = word["hyphenation"]
    if learning is not None:
        payload["data"]["learning_status"] = learning

    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    lines = []
    for ln in json_str.split("\n"):
        if any(k in ln for k in ('"word"', '"phonetic', '"hyphenation"', '"interpretation"', '"difficulty"')):
            lines.append(Text(ln, style="dim cyan"))
        elif '"learning_status"' in ln:
            lines.append(Text(ln, style=color))
        else:
            lines.append(Text(ln, style="white"))

    panel = Panel(
        Text("\n").join(lines),
        title=f"[API Response 200 OK]",
        border_style="dim",
        padding=(1, 2),
    )
    console.print(panel)


# ============================================================================
# Boss 键: 满屏假 traceback
# ============================================================================

FAKE_BOSS_OUTPUTS = [
    """Traceback (most recent call last):
  File "/srv/app/manage.py", line 22, in <module>
    execute_from_command_line(sys.argv)
  File "/usr/local/lib/python3.10/site-packages/django/core/management/__init__.py", line 446, in execute_from_command_line
    utility.execute()
  File "/usr/local/lib/python3.10/site-packages/django/core/management/__init__.py", line 440, in execute
    self.fetch_command(subcommand).run_from_argv(self.argv)
  File "/usr/local/lib/python3.10/site-packages/django/db/backends/base/base.py", line 215, in connect
    self.connection = self.get_new_connection(conn_params)
django.db.utils.OperationalError: server closed the connection unexpectedly""",
    """error: failed to push some refs to 'git@github.com:corp/internal-platform.git'
hint: Updates were rejected because the remote contains work that you do
hint: not have locally. This is usually caused by another repository pushing
hint: to the same ref. You may want to first integrate the remote changes
hint: (e.g., 'git pull ...') before pushing again.""",
    """[ERROR] Build failed in 47.2s
> Task :app:compileKotlin FAILED
e: /project/src/main/kotlin/com/corp/Service.kt: (134, 21): Unresolved reference: cache
e: /project/src/main/kotlin/com/corp/Service.kt: (188, 9): Type mismatch: inferred type is Unit but Job was expected
FAILURE: Build failed with an exception.""",
]


THEMES = {
    "default": {
        "recall": DISGUISE_RECALL,
        "noise": [
            "config", "router", "cache", "logger", "session", "metrics",
            "worker", "scheduler", "kafka-consumer", "pool", "redis",
            "auth-middleware", "rate-limiter", "tracer", "queue-worker",
        ],
        "boss": FAKE_BOSS_OUTPUTS,
    },
    "backend": {
        "recall": ('[{ts}] go test ./service/{w} ... ok',
                   '[{ts}] [INFO] JVM gRPC handler {w} completed in {lat}ms',
                   '[{ts}] [SQL] SELECT id FROM {w} LIMIT 1',
                   '[{ts}] [DEBUG] Redis GET {w} -> hit',
                   '[{ts}] [K8s] deployment/{w} rolled out'),
        "noise": ("gateway", "orders", "billing", "inventory"),
        "boss": ("io.grpc.StatusRuntimeException: DEADLINE_EXCEEDED\n"
                 "    at io.grpc.stub.ClientCalls.blockingUnaryCall(ClientCalls.java:160)",),
    },
    "frontend": {
        "recall": ('[{ts}] [vite] hmr update /src/{w}.tsx',
                   '[{ts}] webpack compiled {w}.js ({sz} KiB)',
                   '[{ts}] TypeScript / ESLint: checked {w}.ts',
                   '[{ts}] npm run build --workspace {w}'),
        "noise": ("header", "sidebar", "layout", "checkout"),
        "boss": ("$ tsc --noEmit\nsrc/App.tsx(42,7): error TS2322: "
                 "Type 'undefined' is not assignable to type 'string'.\nnpm ERR! Build failed",),
    },
    "ml": {
        "recall": ('[{ts}] [PyTorch] Epoch {tid}: evaluating {w}',
                   '[{ts}] [CUDA] kernel {w} finished in {lat}ms',
                   '[{ts}] DataLoader: loaded batch from {w}',
                   '[{ts}] tokenizer: added token "{w}"'),
        "noise": ("encoder", "embeddings", "attention", "validation"),
        "boss": ("Traceback (most recent call last):\n  File \"train.py\", line 87, in train\n"
                 "    loss.backward()\ntorch.OutOfMemoryError: CUDA out of memory. Tried to allocate 512 MiB.",),
    },
    "minimal": {"recall": (), "noise": (), "boss": FAKE_BOSS_OUTPUTS},
}


def trigger_boss(console: Console, theme: str = "default") -> None:
    stop()
    console.clear()
    for _ in range(28):
        if theme not in ("default", "minimal"):
            render_recall_line(console, random.choice(THEMES[theme]["noise"]), theme)
            continue
        lv = random.choice(["DEBUG", "INFO", "WARN", "ERROR"])
        mod = random.choice(["main.py", "build.py", "compiler.py", "settings.py", "utils.py", "router.py"])
        act = random.choice([
            "Loading configuration...", "Resolving dependencies...",
            "Validating input...", "Allocating buffer...", "Hot reload triggered",
            "Cache warmup done", "Migrating schema...", "Compiling sources...",
        ])
        line = f"[{_now()}] [{lv}] {mod}: {act}"
        if lv == "ERROR":
            console.print(Text(line, style="bright_red"))
        elif lv == "WARN":
            console.print(Text(line, style="yellow"))
        else:
            console.print(Text(line, style="dim"))
    console.print()
    console.print(Text(random.choice(THEMES[theme]["boss"]), style="bright_red"))
    console.print()
    console.print(Text("press any key to retry...", style="dim italic"))


# ============================================================================
# 配置加载
# ============================================================================

def app_base_dir() -> str:
    entry = sys.executable if getattr(sys, "frozen", False) else __file__
    return os.path.dirname(os.path.abspath(entry))


def resolve_config_path(path: Optional[str] = None) -> str:
    if path is not None:
        return os.path.abspath(os.path.expanduser(path))
    portable = os.path.join(app_base_dir(), "config.json")
    if os.path.isfile(portable):
        return portable
    return os.path.join(os.path.expanduser("~"), ".mofish", "config.json")


def resolve_data_dir(config_file: str, data_dir: str = "data") -> str:
    return os.path.join(os.path.dirname(config_file), os.path.expanduser(data_dir))


def load_config(config_file: Optional[str] = None) -> Dict[str, Any]:
    try:
        with open(config_file or resolve_config_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_config(config, config_file):
    os.makedirs(os.path.dirname(config_file), mode=0o700, exist_ok=True)
    with open(config_file, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=4)


def config_theme(config):
    name = config.get("theme")
    return name if isinstance(name, str) and name in THEMES else "default"


async def restore_learning_session(
    client: MaimemoWSClient,
    console: Console,
    current_word: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """断线后重建学习会话，并重新取得服务端当前待学习单词。"""
    expected_word_id = current_word.get("id", "")
    console.print()
    console.print(Text(f"[{_now()}] [WARN] Connection lost; reconnecting...", style="bold yellow"))

    await client.close()
    if not await client.connect():
        client.last_error = "自动重连失败"
        console.print(Text("[错误] 自动重连失败，请稍后重新运行", style="bold red"))
        return None
    if not await client.initialize():
        client.last_error = "自动重连后初始化学习会话失败"
        console.print(Text("[错误] 自动重连后初始化学习会话失败", style="bold red"))
        return None

    restored_word = await client.get_word()
    if not restored_word or not restored_word.get("id"):
        # 最后一词的提交可能已被接收，只是其响应未抵达。
        progress = (restored_word or {}).get("progress", {})
        if progress.get("total", 0) > 0 and progress.get("finished", 0) >= progress["total"]:
            client.last_error = ""
            return restored_word
        client.last_error = "自动重连后未能恢复当前单词"
        console.print(Text("[错误] 自动重连后未能恢复当前单词", style="bold red"))
        return None

    client.last_error = ""
    if expected_word_id and restored_word["id"] != expected_word_id:
        console.print(Text(
            f"[{_now()}] [INFO] Server advanced the queue; restarting with the current word",
            style="cyan",
        ))
    else:
        console.print(Text(f"[{_now()}] [INFO] Learning session restored", style="bright_green"))
    return restored_word


# ============================================================================
# 学习循环
# ============================================================================

async def learning_loop(client: MaimemoWSClient, console: Console,
                        finished: int, total: int, data_dir: str,
                        record_enabled: bool = False,
                        hide_judge_hint: bool = False,
                        add_count: int = 0, auto_speak: bool = False,
                        theme: str = "default", limit: Optional[int] = None) -> Dict[str, Any]:
    """
    两屏式背词循环。
      Phase 1 (recall): 伪装日志显示拼写，按普通键显示释义。
      Phase 2 (judge): 显示释义，按 1/2/3 判答或按两次 4 斩词，提交云端。

    ``add_count > 0`` 时在 init_study 之后、第一次 get_word 之前从绑定词本
    再舀 ``add_count`` 个词进入今日队列。
    finished、total 保留原调用签名，学习屏只使用当前 WS 会话的进度。
    """
    stats = {"known": 0, "fuzzy": 0, "forgotten": 0, "mastered": 0}
    learned: List[Dict] = []

    if not await client.connect():
        console.print(Text("[错误] WebSocket 连接失败", style="bold red"))
        return {"stats": stats, "learned": learned}

    try:
        if not await client.initialize():
            console.print(Text("[错误] 学习会话初始化失败", style="bold red"))
            return {"stats": stats, "learned": learned}

        if add_count > 0:
            console.print(Text(f"[{_now()}] [INFO] Adding {add_count} words from notepad...", style="cyan"))
            added = await client.add_words(add_count)
            if added is None:
                console.print(Text(f"[{_now()}] [WARN] add_words failed; continuing", style="yellow"))
            else:
                console.print(Text(f"[{_now()}] [INFO] Added {added} words to today's queue", style="cyan"))
            await asyncio.sleep(0.3)

        word = await client.get_word()
        submit_reconnect_used = False
        last_spoken_id = None

        while word and word.get("id"):
            if not client.is_alive:
                restored_word = await restore_learning_session(client, console, word)
                if restored_word is None:
                    console.print(Text("下次重新运行即可继续学习。", style="dim"))
                    break
                word = restored_word
                if not word.get("id"):
                    continue

            # 服务端权威进度（WS 自带，VAGUE/FORGET 不会推进 finished）
            srv_finished = client.progress.get("finished", 0)
            srv_total = client.progress.get("total", 0)
            # 当前正在背的这一个：finished 还没 +1，所以显示 +1 让进度条不挂在上一个数
            current_global = min(srv_finished + 1, srv_total)

            # ---------- 渲染进度 + 第一屏 ----------
            console.clear()
            filled = min(20, max(0, int(20 * current_global / srv_total))) if srv_total else 0
            bar = "=" * filled + "-" * (20 - filled)
            position = f"{current_global}/{srv_total}" if client.progress else "--/--"
            progress_line = Text(f"[{bar}] {position}", style="cyan")
            console.print(progress_line)
            console.print()

            # 上一轮 submit 的错误持久化提示一次，避免被 clear 吞掉
            if client.last_error:
                console.print(Text(f"  [!] 上一次提交失败: {client.last_error}", style="bold yellow"))
                console.print()
                client.last_error = ""

            # 上方铺几行假日志，真单词永远是最后一行——用户视线落到提示之上即可
            render_recall_lines(console, word["spelling"], theme)
            if auto_speak and word["id"] != last_spoken_id:
                speak(word["spelling"])
                last_spoken_id = word["id"]

            console.print()
            console.print(Text(
                "  ^ press any key to inspect last task ...   [p] say  [u] prev  [b] boss  [q] save & quit",
                style="dim italic",
            ))

            recall_start = time.monotonic()
            judge_start = None
            status = None
            while True:
                k = await async_read_key()
                kl = k.lower()
                if kl == "q":
                    return {"stats": stats, "learned": learned}
                if kl == "p":
                    if not speak(word["spelling"]):
                        console.print(Text("  当前系统无法使用 say 发音", style="dim"))
                    continue
                if kl == "b":
                    trigger_boss(console, theme)
                    await async_read_key()
                    if judge_start is None:
                        break  # 重画召回屏
                    console.clear()
                    console.print(progress_line)
                elif not client.is_alive:
                    break
                elif kl == "u":
                    prev_word = await client.get_word(back=True)
                    if prev_word and prev_word.get("id") and prev_word["id"] != word["id"]:
                        word = prev_word
                        break
                    if not client.is_alive:
                        break
                    console.print(Text("  [!] 没有可回退的上一个单词", style="dim"))
                    continue
                elif judge_start is None:
                    if not is_reveal_key(k):
                        continue
                    recall_duration_ms = int((time.monotonic() - recall_start) * 1000)
                else:
                    if kl == "4":
                        console.print(Text("  [!] 再次按 [4] 确认标记为「太简单」，其他键取消", style="yellow"))
                        confirm = await async_read_key()
                        if confirm != "4":
                            if confirm.lower() == "b":
                                stop()
                            console.print(Text("  已取消", style="dim"))
                            continue
                    status = {"1": "FAMILIAR", "2": "VAGUE", "3": "FORGET", "4": "WELL_FAMILIAR"}.get(kl)
                    if status:
                        break
                    continue

                # 揭开答案，或从 Boss 屏返回判答屏。
                console.print()
                render_answer_panel(console, word)
                console.print()
                if not hide_judge_hint:
                    console.print(Text(
                        "  [1] 认识   [2] 模糊   [3] 忘记   [4] 太简单   "
                        "[p] 发音   [u] 上一个   [b] boss   [q] save & quit", style="dim",
                    ))
                judge_start = time.monotonic()

            if status is None or not client.is_alive:
                continue
            study_duration_ms = int((time.monotonic() - judge_start) * 1000)

            # ---------- 提交反馈 ----------
            # duration 是 web 端语义下的两段实测值；client 只做兜底
            ok = await client.submit_response(
                word_id=word["id"],
                response=status,
                recall_duration=recall_duration_ms,
                study_duration=study_duration_ms,
                study_method="STUDY_EN_CN",
            )

            if ok:
                submit_reconnect_used = False
                learned.append({"spelling": word["spelling"], "id": word["id"], "status": status})
                if record_enabled:
                    append_session_record({
                        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                        "spelling": word["spelling"],
                        "voc_id": word.get("id") or "",
                        "response": status,
                        "recall_ms": recall_duration_ms,
                        "study_ms": study_duration_ms,
                        "interpretation": word.get("interpretation") or "",
                        "phonetic_us": word.get("phonetic_us") or "",
                        "phonetic_uk": word.get("phonetic_uk") or "",
                        "difficulty": word.get("difficulty") or 0,
                        "progress_after": dict(client.progress),
                    }, data_dir)
                stat = {"FAMILIAR": "known", "VAGUE": "fuzzy", "FORGET": "forgotten", "WELL_FAMILIAR": "mastered"}
                stats[stat[status]] += 1
                if limit is not None and len(learned) >= limit:
                    console.print(Text(f"[提示] 已完成本次目标（{limit} 词）", style="bright_green"))
                    break
                # 提交成功 → 下一个单词直接来自响应
                word = client.last_next_word
            elif client.is_alive:
                word = await client.get_word()
            elif submit_reconnect_used:
                word = None
            else:
                # 在循环顶部重连并重新判答，连续提交失败只恢复一次。
                submit_reconnect_used = True

        else:
            # while 自然结束（word 变 None）：分清是真的学完还是断线
            if not client.is_alive:
                console.print()
                console.print(Text(
                    f"\n[提示] {client.last_error or '连接已断开'}",
                    style="bold yellow",
                ))
                console.print(Text("下次重新运行即可继续学习。", style="dim"))
                await asyncio.sleep(1.5)
            else:
                console.print(Text("\n[提示] 学习完成，没有更多单词", style="bright_green"))
    finally:
        stop()
        await client.close()

    return {"stats": stats, "learned": learned}


# ============================================================================
# main
# ============================================================================

def parse_add_count(value: str) -> int:
    try:
        count = int(value)
        if 1 <= count <= 1000:
            return count
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("加词数量必须是 1–1000 之间的整数")


def parse_limit(value: str) -> int:
    try:
        limit = int(value)
        if limit >= 1:
            return limit
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("--limit 必须是正整数")


def select_start_action(console, progress, config, config_file) -> Optional[int]:
    """返回追加词数，直接学习为 0，退出为 None。"""
    finished = progress.get("finished", 0)
    total = progress.get("total", 0)
    study_minutes = (progress.get("study_time", 0) or 0) // 60000
    all_done = total > 0 and finished >= total
    if progress:
        console.print(Text(f"[{_now()}] [INFO] Progress: {finished}/{total}, study time: {study_minutes}min", style="cyan"))
    while True:
        console.print()
        console.print(Text("=" * 50, style="dim"))
        if not progress:
            console.print(Text("  暂未取得今日进度", style="yellow"))
        elif all_done:
            console.print(Text("  今日任务已全部完成", style="bright_green"))
            console.print(Text(f"  已学习: {finished} 词  |  学习时长: {study_minutes} 分钟", style="dim"))
        else:
            console.print(Text(f"  今日进度: {finished}/{total} 词 (剩余 {total - finished} 词)", style="bold cyan"))
        console.print(Text("=" * 50, style="dim"))
        console.print()

        choice = "a"
        if not all_done:
            console.print(Text("  按 [y] 开始背词  /  [a] 加词  /  [s] 设置  /  其他键退出", style="dim"))
            choice = read_key().lower()
            if choice == "y":
                return 0
            if choice not in ("a", "s"):
                console.print(Text("已取消", style="dim"))
                return None
        if choice == "a":
            hint = "回车/q=退出, s=设置" if all_done else "回车/q=返回菜单"
            while True:
                try:
                    raw = input(f"  从词本添加新词数量 (1-1000, {hint}): ").strip().lower()
                except (KeyboardInterrupt, EOFError):
                    console.print(Text("已退出", style="dim"))
                    return None
                if raw in ("", "q", "quit", "exit"):
                    if all_done:
                        return None
                    break
                if all_done and raw == "s":
                    choice = "s"
                    break
                try:
                    return parse_add_count(raw)
                except argparse.ArgumentTypeError as e:
                    console.print(Text(str(e), style="yellow"))
        if choice == "s":
            run_settings(config, config_file, console)
        console.clear()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="MoFish", description="在线背墨墨单词，或离线统计、快刷和导出学习记录。")
    parser.add_argument("-V", "--version", action="version", version=f"MoFish {__version__}")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--stats", action="store_true", help="查看本地学习记录统计")
    actions.add_argument("--add", type=parse_add_count, metavar="N", help="从绑定词本追加 1–1000 个词并开始学习")
    actions.add_argument("--drill", action="store_true", help="离线快刷顽固词")
    actions.add_argument("--export", choices=("words", "md", "anki"), help="导出本地顽固词")
    parser.add_argument("-o", "--output", metavar="PATH", help="导出到 UTF-8 文件，默认输出到 stdout")
    parser.add_argument("--days", type=int, help="只使用最近指定天数的记录（统计、快刷、导出）")
    parser.add_argument("--limit", type=parse_limit, metavar="N", help="本次成功提交次数或离线选词数上限")
    parser.add_argument("--theme", choices=THEMES, help="临时覆盖配置中的伪装皮肤")
    parser.add_argument("--config", metavar="PATH", help="指定配置文件，默认优先使用程序同目录的 config.json，其次为 ~/.mofish/config.json")
    args = parser.parse_args(argv)
    if args.output and not args.export:
        parser.error("--output 需要配合 --export 使用")

    config_file = resolve_config_path(args.config)
    try:
        config = load_config(config_file)
    except (OSError, ValueError) as e:
        if not (args.stats or args.drill or args.export):
            parser.exit(1, f"无法读取配置 {config_file}：{e}\n")
        config = {}
    data_dir = resolve_data_dir(config_file, config.get("data_dir", "data"))

    if args.stats:
        print_stats(data_dir, args.days)
        return
    if args.drill or args.export:
        records = load_session_records(data_dir)
        if args.days is not None:
            records, _ = filter_by_days(records, args.days)
        words = collect_stubborn_words(group_by_spelling(records), min_bad=1)
        frequent = [w for w in words if w["bad"] >= 2]
        if frequent:
            words = frequent
        elif words:
            print("没有至少两次模糊或忘记的词，本次使用标记过一次的词。", file=sys.stderr)
        else:
            print("所选范围内没有顽固词。请在设置中开启学习记录并背词后再试。", file=sys.stderr)
            return
        if args.limit is not None:
            words = words[:args.limit]
        if args.export:
            export_words(words, args.export, args.output)
        else:
            drill_words(Console(), words, args.theme or config_theme(config),
                        config.get("auto_speak", False), config.get("hide_judge_hint", False))
        return

    console = Console()
    console.clear()

    ws_token = (config.get("ws_token") or "").strip()
    rest_token = (config.get("rest_token") or "").strip()

    missing = ("", "从浏览器抓包 tc-apis.maimemo.com 拿到的 token", "在这里粘贴 ws_token")
    if ws_token in missing:
        if sys.stdin.isatty():
            console.print("登录 www.maimemo.com 网页版并开始学习，在 DevTools 的 Network 中找到 ws_token。")
            try:
                ws_token = input("请粘贴 ws_token（回车保存，Ctrl-C 取消）: ").strip()
            except (KeyboardInterrupt, EOFError):
                ws_token = ""
        if ws_token in missing:
            console.print(Text(f"[错误] 请在 {config_file} 填写 ws_token", style="bold red"))
            sys.exit(1)
        config["ws_token"] = ws_token
        save_config(config, config_file)
        console.print(Text(f"ws_token 已保存到 {config_file}", style="green"))

    # 启动假日志
    console.print(Text(f"[{_now()}] [INFO] MoFish initializing...", style="cyan"))
    time.sleep(0.2)
    console.print(Text(f"[{_now()}] [DEBUG] Loading configuration...", style="dim"))
    time.sleep(0.15)
    add_count = args.add
    progress = {}
    if add_count is None:
        console.print(Text(f"[{_now()}] [INFO] Fetching today's study task...", style="cyan"))
        if rest_token and rest_token not in ("从 open.maimemo.com 开放平台申请的 token", "在这里粘贴 rest_token"):
            rest = MaimemoRESTClient(rest_token)
            try:
                progress = rest.get_study_progress()
            except Exception as e:
                console.print(Text(f"[WARN] REST 进度查询失败: {e}", style="yellow"))
            finally:
                rest.close()
        if not isinstance(progress, dict) or "total" not in progress:
            probe = MaimemoWSClient(ws_token)
            progress = asyncio.run(probe.fetch_progress())
        add_count = select_start_action(console, progress, config, config_file)
        if add_count is None:
            return

    console.clear()
    console.print(Text(f"[{_now()}] [INFO] Starting WebSocket learning session...", style="cyan"))
    time.sleep(0.4)

    client = MaimemoWSClient(ws_token)
    result = asyncio.run(learning_loop(client, console, progress.get("finished", 0),
                                      progress.get("total", 0), data_dir,
                                      record_enabled=config.get("record_enabled", False),
                                      hide_judge_hint=config.get("hide_judge_hint", False),
                                      add_count=add_count, auto_speak=config.get("auto_speak", False),
                                      theme=args.theme or config_theme(config), limit=args.limit))
    stats = result["stats"]
    learned = result["learned"]

    # 学习摘要
    if args.limit is None or len(learned) < args.limit:
        console.clear()
    console.print()
    table = Table(title="学习摘要", show_header=True, header_style="bold cyan")
    table.add_column("状态", style="white")
    table.add_column("数量", justify="right", style="cyan")
    table.add_column("占比", justify="right", style="dim")
    n = len(learned) or 1
    table.add_row("认识", str(stats["known"]), f"{stats['known']*100//n}%")
    table.add_row("模糊", str(stats["fuzzy"]), f"{stats['fuzzy']*100//n}%")
    table.add_row("忘记", str(stats["forgotten"]), f"{stats['forgotten']*100//n}%")
    if stats["mastered"]:
        table.add_row("太简单", str(stats["mastered"]), f"{stats['mastered']*100//n}%")
    table.add_row("总计", str(len(learned)), "100%")
    console.print(table)
    console.print()
    if client.last_error:
        console.print(Text(client.last_error, style="bold yellow"))
    elif learned:
        console.print(Text("进度已同步到云端", style="dim italic"))


# ============================================================================
# 本地学习记录、快刷和导出
# ============================================================================

def parse_iso_ts(ts_str: str):
    """Parse ISO timestamp, return None on failure."""
    try:
        ts_str = ts_str.strip()
        if ts_str.endswith(("Z", "z")):
            ts_str = ts_str[:-1] + "+00:00"
        dt = datetime.fromisoformat(ts_str)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    except (ValueError, AttributeError):
        return None


def load_session_records(data_dir: str):
    """Load all valid JSONL records, skip malformed lines."""
    path = os.path.join(data_dir, "sessions.jsonl")
    if not os.path.exists(path):
        return []
    records = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        pass
    return records


def filter_by_days(records, days: Optional[int]):
    """Filter records by days (from today). None means all records."""
    if days is None:
        return records
    now = datetime.now().astimezone()
    cutoff = now - timedelta(days=days)
    filtered = []
    unknown_bucket = []
    for r in records:
        dt = parse_iso_ts(r.get("ts", ""))
        if dt is None:
            unknown_bucket.append(r)
        elif dt >= cutoff:
            filtered.append(r)
    # Put unknown bucket at the end, included in full count
    return filtered, unknown_bucket


def group_by_spelling(records):
    groups = {}
    for record in records:
        groups.setdefault(record.get("spelling", ""), []).append(record)
    return groups


def collect_stubborn_words(groups, min_bad=2):
    words = []
    for spelling, records in groups.items():
        bad = sum(r.get("response") in ("VAGUE", "FORGET") for r in records)
        if spelling and bad >= min_bad:
            count = len(records)
            words.append({**records[-1], "count": count, "bad": bad, "rate": bad / count})
    return sorted(words, key=lambda w: (-w["rate"], -w["count"]))


def drill_words(console, words, theme, auto_speak, hide_judge_hint):
    queue = deque(words)
    passed = retries = 0
    try:
        while queue:
            word = queue.popleft()
            spelling = word["spelling"]
            if auto_speak:
                speak(spelling)
            revealed = False
            redraw = True
            while True:
                if redraw:
                    console.clear()
                    if revealed:
                        render_answer_panel(console, word)
                        if not hide_judge_hint:
                            console.print(Text("  [1] 记住了   [2] 还没牢   [p] 发音   [b] boss   [q] 退出", style="dim"))
                    else:
                        render_recall_lines(console, spelling, theme)
                        console.print(Text("  按任意普通键揭晓   [p] 发音   [b] boss   [q] 退出", style="dim italic"))
                key = read_key()
                action = key.lower()
                redraw = False
                if action == "q":
                    return
                if action == "p":
                    if not speak(spelling):
                        console.print(Text("  当前系统无法使用 say 发音", style="dim"))
                elif action == "b":
                    trigger_boss(console, theme)
                    read_key()
                    redraw = True
                elif not revealed:
                    if is_reveal_key(key):
                        revealed = redraw = True
                elif key in ("1", "2"):
                    if key == "1":
                        passed += 1
                    else:
                        queue.append(word)
                        retries += 1
                    break
    finally:
        stop()
        console.print(Text(f"离线快刷摘要：通过 {passed} 词，重刷 {retries} 次。", style="cyan"))


def export_words(words, fmt, output):
    lines = []
    if fmt == "md":
        lines.extend(["| 单词 | 音标 | 顽固率 | 释义 |", "|---|---|---:|---|"])
    for word in words:
        spelling = " ".join(word["spelling"].replace("\t", " ").splitlines())
        phonetic = word.get("phonetic_us") or word.get("phonetic_uk") or ""
        meaning = word.get("interpretation") or ""
        if fmt == "words":
            lines.append(spelling)
        elif fmt == "anki":
            back = "<br>".join(f"{phonetic} {meaning}".strip().replace("\t", " ").splitlines())
            lines.append(f"{spelling}\t{back}")
        else:
            cells = (spelling, phonetic, f"{int(word['rate'] * 100)}%", meaning)
            cells = ["<br>".join(cell.splitlines()).replace("|", "\\|") for cell in cells]
            lines.append("| " + " | ".join(cells) + " |")
    content = "\n".join(lines)
    if output:
        with open(os.path.expanduser(output), "w", encoding="utf-8") as f:
            print(content, file=f)
        print(f"已导出 {len(words)} 个词到 {output}")
    else:
        print(content)


def print_stats(data_dir: str, days: Optional[int]):
    console = Console()

    all_records = load_session_records(data_dir)
    if not all_records:
        console.print(Text("还没有学习记录。在启动菜单按 [s] 开启记录，成功判答后即可查看统计。", style="dim"))
        return

    if days is not None:
        filtered, _unknown = filter_by_days(all_records, days)
        records = filtered
    else:
        records = all_records

    # Count totals (use all records for "total N" display, filtered for stats)
    total_count = len(all_records)

    n = len(records) or 1

    # --- Block 1: 总览 ---
    familiar = sum(1 for r in records if r.get("response") == "FAMILIAR")
    vague = sum(1 for r in records if r.get("response") == "VAGUE")
    forget = sum(1 for r in records if r.get("response") == "FORGET")
    mastered = sum(1 for r in records if r.get("response") == "WELL_FAMILIAR")

    # Unique words
    seen = group_by_spelling(records)
    unique_words = len(seen)

    avg_recall = 0.0
    avg_study = 0.0
    if records:
        avg_recall = sum(r.get("recall_ms", 0) for r in records) / n / 1000
        avg_study = sum(r.get("study_ms", 0) for r in records) / n / 1000

    period_label = f"最近 {days} 天" if days is not None else "累计"
    console.print()
    console.print(Text(f"学习总览（{period_label} / 共 {total_count} 条记录）", style="bold cyan"))
    console.print(Text("─" * 36, style="dim"))
    console.print(f"总提交次数：     {len(records)}")
    console.print(f"不重复单词数：   {unique_words}")
    console.print(f"认识 (FAMILIAR): {familiar} ({familiar*100//n}%)")
    console.print(f"模糊 (VAGUE):    {vague} ({vague*100//n}%)")
    console.print(f"忘记 (FORGET):   {forget} ({forget*100//n}%)")
    if mastered:
        console.print(f"太简单 (WELL_FAMILIAR): {mastered} ({mastered*100//n}%)")
    console.print(f"平均回忆耗时：   {avg_recall:.1f} 秒")
    console.print(f"平均判断耗时：   {avg_study:.1f} 秒")
    console.print()

    # --- Block 2: 顽固词 Top 10 ---
    stubborn = collect_stubborn_words(seen)[:10]

    if stubborn:
        console.print(Text("顽固词 Top 10（被标记 VAGUE/FORGET ≥ 2 次）", style="bold cyan"))
        t = Table(show_header=True, header_style="bold cyan")
        t.add_column("单词", style="white")
        t.add_column("出现次数", justify="right", style="cyan")
        t.add_column("顽固率", justify="right", style="yellow")
        t.add_column("最近释义", style="dim")
        for item in stubborn:
            rate_str = f"{item['bad']}/{item['count']} = {int(item['rate']*100)}%"
            t.add_row(
                item["spelling"],
                str(item["count"]),
                rate_str,
                item.get("interpretation", "")[:30],
            )
        console.print(t)
        console.print()

    # --- Block 3: 秒杀词 Top 10 ---
    speedsters = []
    for sp, recs in seen.items():
        if all(r.get("response") == "FAMILIAR" for r in recs):
            avg_ms = sum(r.get("recall_ms", 0) for r in recs) / len(recs)
            if avg_ms < 1500:
                last_rec = recs[-1]
                speedsters.append({
                    "spelling": sp,
                    "avg_ms": avg_ms,
                    "count": len(recs),
                    "interpretation": last_rec.get("interpretation", ""),
                })
    speedsters.sort(key=lambda x: x["avg_ms"])
    speedsters = speedsters[:10]

    if speedsters:
        console.print(Text("秒杀词 Top 10（全FAMILIAR 且平均 recall < 1.5s）", style="bold cyan"))
        t2 = Table(show_header=True, header_style="bold cyan")
        t2.add_column("单词", style="white")
        t2.add_column("平均回忆耗时(ms)", justify="right", style="cyan")
        t2.add_column("出现次数", justify="right", style="dim")
        t2.add_column("最近释义", style="dim")
        for item in speedsters:
            t2.add_row(
                item["spelling"],
                str(int(item["avg_ms"])),
                str(item["count"]),
                item["interpretation"][:30],
            )
        console.print(t2)
        console.print()

    # --- Block 4: 每日学习曲线 (last 14 days) ---
    now = datetime.now().astimezone()
    date_counts: Dict[str, int] = {}
    for i in range(14):
        dt = now - timedelta(days=i)
        date_counts[dt.strftime("%Y-%m-%d")] = 0

    for r in records:
        dt = parse_iso_ts(r.get("ts", ""))
        if dt:
            key = dt.astimezone().strftime("%Y-%m-%d")
            if key in date_counts:
                date_counts[key] += 1

    max_count = max(date_counts.values()) or 1
    bar_width = 30

    console.print(Text("每日学习曲线（最近 14 天）", style="bold cyan"))
    for date_key, cnt in sorted(date_counts.items()):
        day_str = date_key[5:]
        bar_len = int(cnt / max_count * bar_width) if max_count > 0 else 0
        bar = "█" * bar_len
        if bar_len == 0:
            bar_str = f"{day_str} ─ {cnt}"
        else:
            bar_str = f"{day_str} {bar} {cnt}"
        console.print(Text(bar_str, style="cyan"))
    console.print()


# ============================================================================
# 交互式设置
# ============================================================================

def _render_settings_page(record: bool, hide_hint: bool, auto_speak: bool, theme: str) -> None:
    """渲染设置页。"""
    console = Console()
    console.clear()
    console.print(Text("─── MoFish 设置 ───", style="bold cyan"))
    console.print()
    cur = "[已开启]" if record else "[已关闭]"
    console.print(Text(f"  [1] 学习记录写入 sessions.jsonl   {cur}", style="white"))
    console.print(Text("     开启后每次成功背词会记录一条 JSONL", style="dim"))
    console.print()
    cur2 = "[已开启]" if hide_hint else "[已关闭]"
    console.print(Text(f"  [2] 隐藏判答屏底部提示              {cur2}", style="white"))
    console.print(Text("     开启后隐藏判答屏的按键说明", style="dim"))
    console.print()
    cur3 = "[已开启]" if auto_speak else "[已关闭]"
    console.print(Text(f"  [3] 自动朗读单词                    {cur3}", style="white"))
    console.print(Text("     在召回屏使用 macOS 的 say 朗读单词", style="dim"))
    console.print()
    console.print(Text(f"  [4] 伪装皮肤                        [{theme}]", style="white"))
    console.print()
    console.print(Text("  按 [1] / [2] / [3] / [4] 切换     按 [q] 返回", style="dim"))


def run_settings(config: Dict[str, Any], config_file: str, console: Console) -> None:
    """交互式设置页，修改后直接持久化到 config.json。"""
    record = config.get("record_enabled", False)
    hide_hint = config.get("hide_judge_hint", False)
    auto_speak = config.get("auto_speak", False)
    theme = config_theme(config)
    names = list(THEMES)

    while True:
        _render_settings_page(record, hide_hint, auto_speak, theme)
        k = read_key().lower()
        if k == "1":
            record = not record
        elif k == "2":
            hide_hint = not hide_hint
        elif k == "3":
            auto_speak = not auto_speak
        elif k == "4":
            theme = names[(names.index(theme) + 1) % len(names)]
            config["theme"] = theme
        elif k != "q":
            continue

        config["record_enabled"] = record
        config["hide_judge_hint"] = hide_hint
        config["auto_speak"] = auto_speak
        try:
            save_config(config, config_file)
        except Exception:
            pass
        if k == "q":
            return


def cli():
    try:
        main()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    cli()
