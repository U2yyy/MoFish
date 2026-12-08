# MoFish · 摸摸背单词

> 一个跑在终端里、伪装成日志输出的墨墨背单词客户端

```
[14:23:17] [INFO] Loading package "ubiquitous" (v3.2.41) successfully.
[14:23:17] [DEBUG] Redis HGET dict:resilient -> hit
[14:23:17] [INFO] webpack: Built module "ephemeral.js" (47KB)
[14:23:17] [INFO] HTTP GET /api/vocab/perspicacious - 200 OK (124ms)
  ^ press any key to inspect last task ...   [p] say  [u] prev  [b] boss  [q] save & quit
```

光标始终对着最后一行的"真单词"，看起来像在等编译；按一下键，弹出
"API Response 200 OK" 的 JSON 面板，里面才是音标和释义。按 `b` 立刻满屏
fake traceback。

---

## 目录

- [实现效果](#实现效果)
- [为什么这个项目存在](#为什么这个项目存在)
- [快速开始（小白请从这里读）](#快速开始小白请从这里读)
  - [方式一：一键安装（推荐）](#方式一一键安装推荐)
  - [方式二：源码运行](#方式二源码运行)
  - [3. 获取 token](#3-获取-token)
  - [4. 跑起来](#4-跑起来)
- [按键说明](#按键说明)
- [学习记录与统计](#学习记录与统计)
- [离线快刷与导出](#离线快刷与导出)
- [协议 Writeup](#协议-writeup)
- [免责声明](#免责声明)

---

## 实现效果

![image](https://github.com/user-attachments/assets/aa4262c0-7ae5-432f-935f-c16e78e09c38)

![image](https://github.com/user-attachments/assets/5d288a7e-3238-4550-a936-da66504cee9c)

## 为什么这个项目存在

墨墨背单词的官方开放平台（`open.maimemo.com`）只有 **只读** REST API：
能查今日单词、能查进度，但 **不能提交学习反馈**。这意味着所有第三方
CLI 客户端最多只能"看"，不能"用"——背了等于没背，进度不会同步。

GitHub 上能搜到的墨墨第三方工具基本止步于此。

这个仓库的核心贡献是：

1. 抓包并逆向了网页端 (`tc-apis.maimemo.com`) 的私有 **二进制 Protobuf
   WebSocket 协议**——这是个没有公开 `.proto`、没有 `_pb2.py` 的内部协议。
2. 摸清了三个关键握手/反作弊点（`SYSTEM_READY` 必须先到、空 body 也要
   写 field 4、`study_duration` 不能超过墙钟耗时）。
3. 用 ~400 行 Python 无依赖地手写了 varint / length-delimited 编解码，
   实现了完整的「初始化 → 取词 → 提交」闭环。

## 仓库长什么样

```
MoFish/
├── README.md
├── LICENSE                  # MIT
├── main.py                  # CLI 入口、伪装 UI 和本地统计
├── momo_ws.py               # 核心：WebSocket 协议实现 + 反作弊封顶
├── maimemo.proto            # 逆向出来的 .proto 定义（参考用，不参与编译）
├── requirements.txt
├── tests/                   # 纯本地 unittest，用假连接验证协议与交互
└── config.example.json      # 配置模板
```

---

## 快速开始（小白请从这里读）

### 方式一：一键安装（推荐）

以下脚本从 GitHub Release 安装单文件程序，免装 Python。安装后新开终端，在任意目录输入 `mofish` 即可开始背词。

**macOS（Apple Silicon）或 Linux（x64）**

```sh
curl -fsSL https://raw.githubusercontent.com/U2yyy/MoFish/main/install.sh | sh
```

**Windows（x64，PowerShell）**

```powershell
irm https://raw.githubusercontent.com/U2yyy/MoFish/main/install.ps1 | iex
```

两个脚本默认安装最新 Release。设置环境变量 `MOFISH_VERSION` 可选定已发布的标签，例如 `v0.2.0`。
使用 Intel Mac、ARM Linux，或习惯用 uv 管理命令行工具时，可从源码安装全局命令：

```sh
uv tool install git+https://github.com/U2yyy/MoFish.git
```

首次运行 `mofish` 时，按提示粘贴 `ws_token` 并回车，程序会创建 `~/.mofish/config.json` 并继续进入学习菜单。获取方法见[网页端 token 截图](#获取-ws_token)。运行 `mofish --version` 可查看版本。

### 方式二：源码运行

#### 1. 装 Python 和依赖

需要 Python **3.8 或更新**。检查一下：

```bash
python3 --version
```

如果命令找不到，或者版本 < 3.8：

- **macOS**：`brew install python@3.11`
- **Windows**：到 [python.org](https://www.python.org/downloads/) 下安装包，
  装的时候 **一定要勾上** "Add Python to PATH"。
- **Linux**：`sudo apt install python3 python3-pip`（Debian/Ubuntu）。

把这个仓库拉下来：

```bash
git clone https://github.com/U2yyy/MoFish.git
cd MoFish
```

装依赖。强烈建议用虚拟环境，免得污染全局：

```bash
python3 -m venv .venv
source .venv/bin/activate      # macOS / Linux
# Windows PowerShell:  .venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

> 如果 `pip install` 卡住，可以加国内源：
> `pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`

#### 2. 准备 `config.json`

源码目录已有 `config.json` 时会优先沿用。要把配置和学习记录留在仓库目录，可先复制模板：

```bash
cp config.example.json config.json     # macOS / Linux
# Windows: copy config.example.json config.json
```

用任意文本编辑器打开 `config.json`，长这样：

```json
{
    "ws_token": "在这里粘贴 ws_token",
    "rest_token": ""
}
```

只需填写 `ws_token` 即可背词、加词和查看今日进度。`rest_token` 可留空或省略。

> `config.json` 已经在 `.gitignore` 里，**不会** 被 git 追踪。但如果你
> fork 了这个 repo 想自己发版，再 double check 一次：
> `git status` 应该看不见 `config.json`。

### 3. 获取 token

| 字段 | 用途 | 从哪拿 |
|---|---|---|
| `ws_token`（必填） | 取词、提交反馈、加词、查询今日进度 | 见下方 [获取 ws_token](#获取-ws_token) |
| `rest_token`（可选） | 启动时优先通过 REST 查询进度，失败时改用 WS | 见下方 [获取 rest_token](#获取-rest_token) |

#### 获取 `rest_token`

需要在App侧获取公开的API_KEY

![image](https://github.com/user-attachments/assets/3a72f408-5112-4d7a-8eda-06bb89eec3b8)

![image](https://github.com/user-attachments/assets/5856fa7f-b6c8-4192-a007-86b080826c4d)

![image](https://github.com/user-attachments/assets/df56f633-1cd4-4286-b635-4a56acdfae93)

#### 获取 `ws_token`

![image](https://github.com/user-attachments/assets/2d0ebcd2-fde5-4425-9697-93ce28be37ed)

> 浏览器登录网页版墨墨——https://www.maimemo.com，点击「开始学习」、打开 DevTools、在Network里面很容易能看到明文存储的token

⚠️ 两个 token 不通用：开放平台 token **不能**用于 WebSocket，网页端 token
**不能**用于 REST。

### 4. 跑起来

全局安装后，下面示例中的 `python main.py` 均可写成 `mofish`。

```bash
python main.py
python main.py --add 50                      # 直接追加 50 个词并开始学习
python main.py --limit 5                     # 成功提交 5 次后显示本次摘要
python main.py --add 50 --limit 5            # 加入今日队列 50 词，本次只练 5 次
python main.py --theme frontend              # 本次使用前端皮肤
python main.py --config ~/study/config.json  # 指定配置文件
python main.py -h                            # 查看全部参数（也可用 --help）
```

正常情况下你会看到几行假装在加载配置的日志，然后弹出今日进度：

```
==================================================
  今日进度: 12/40 词 (剩余 28 词)
==================================================

  按 [y] 开始背词  /  [a] 加词  /  [s] 设置  /  其他键退出
```

按 `y` 开背，或按 `a` 从已绑定词本追加 1–1000 个词后开背，输入数量时按回车或输入 `q` 返回菜单。
已学完时可直接输入追加数量。`--add N` 在两种状态下都跳过菜单，实际加入数量由服务端返回。
`--config PATH` 优先于默认路径。单文件程序也支持放在可执行文件旁的 `config.json`。相对 `data_dir` 按所选配置文件的目录解析。
`--limit N` 接受正整数，每次成功判答都计入本次目标。屏幕顶部仍显示服务端的今日进度。

> **常见踩坑**：
> - 提示填写 `ws_token` → 检查提示中的配置文件路径及字段值。
> - `[错误] Token 验证失败` / `[错误] WebSocket 连接失败` → `ws_token`
>   不对，或者你用的是开放平台 token（那个是给 REST 用的）。
> - `[错误] 等待 SYSTEM_READY 超时` → 网络访问 `tc-apis.maimemo.com` 出问题，
>   挂代理试试。
> - 第一次按键没反应 → 没装 `readchar`，重跑 `pip install -r requirements.txt`。

---

## 按键说明

| 键 | 含义 |
|---|---|
| `1` | 认识 |
| `2` | 模糊 |
| `3` | 忘记 |
| `4` | 在判答屏连续按两次，确认将当前词永久标为「太简单」。确认时按其他键取消，留在判答屏 |
| `u` | 两屏都可回到服务端返回的上一个词，从召回屏重新开始。没有上一个词时留在当前屏 |
| `p` | 在当前屏用 macOS 的 `say` 朗读单词，再按一次从头朗读 |
| `b` | Boss 键立即停止朗读，显示满屏 fake traceback，按任意键回来 |
| `q` | 保存当前进度并退出 |
| `Ctrl-C` | 强制退出 |

学习循环是两屏式：

1. **召回屏**：一堆假日志，光标对准的最后一行是真单词。按普通字符、空格或回车进入下一屏，方向键会被忽略。
2. **判答屏**：弹出 "API Response 200 OK" 风格的 JSON 面板，露出音标和释义。
   按 `1/2/3` 判答，或按两次 `4` 斩词。提交成功后显示下一个词。

在启动菜单按 `s` 进入设置，按 `3` 切换「自动朗读单词」（`auto_speak`，默认关闭）。
开启后，进入学习和切换单词时，召回屏会自动朗读一次。

设置页按 `4` 循环切换并保存皮肤，也可在配置中填写 `"theme": "default"`。
`default` 保留原有日志，`backend`、`frontend`、`ml` 分别使用后端、前端和机器学习日志及对应的 Boss 报错。
`minimal` 只高亮当前词，按 `b` 仍显示默认报错。省略或填错皮肤名会使用 `default`。
`--theme` 只覆盖本次在线学习或离线快刷。

---

## 协议 Writeup

如果你的目的不是用这个 CLI，而是想自己也搞一份，往下读就够了。

### 1. 信封（WebsocketProtocolMessage）

每一帧都是这玩意儿。字段编号花了一晚上对：

| field | name      | type   | 备注 |
|------:|-----------|--------|------|
| 1 | `id`       | string | 请求/帧 ID |
| 2 | `reply_id` | string | 响应帧专用：填对方那条请求的 id |
| 3 | `event`    | int32  | 见下表 |
| 4 | `data`     | bytes  | **空 body 也必须写 field 4 = `22 00`** |
| 5 | `success`  | bool   | 请求恒为 true |
| 6 | `errors`   | repeated | 错误时下发 |

`event` 枚举（截了实际用得到的）：

```
SYSTEM_READY             = 1
SYSTEM_PING              = 2
WEBSTUDY_INIT_STUDY      = 1001
WEBSTUDY_GET_WORD        = 1002
WEBSTUDY_SUBMIT_RESPONSE = 1003
WEBSTUDY_ADD_WORDS       = 1011
```

### 2. 三个握手坑

1. **空 body 必须写 field 4**
   JS 客户端对 `INIT_STUDY` 之类的请求会显式 encode `data = b""`，对应
   wire 上是 `22 00`。Python 这边如果按"空字段省略"的常规打法会被网关
   直接吞掉，业务请求看不到任何响应，调试半天没头绪。

2. **必须等 SYSTEM_READY 才能发业务请求**
   握手成功后服务端会主动推一帧 `event=1 (SYSTEM_READY)`。在它之前发
   `INIT_STUDY` 会被回 `study_internal_error`，提示极其误导。代码里
   `MaimemoWSClient.connect()` 用 `asyncio.Event` 同步这个。

3. **SYSTEM_PING 要按格式回**
   PING 帧的 `id` 要原样塞进 `reply_id`，`event` 仍是 `2`，自己也要
   `success=true`。不应答会被踢链接。

### 3. 反作弊：两段独立计时，sum ≤ elapsed

最烦的一个点，前后改了两版才对上。`WEBSTUDY_SUBMIT_RESPONSE` 提交时如果
时间值不对，服务端会回：

```
webstudy_invalid_param  detail="study duration illegal"
```

抓 web 端一次 VAGUE 提交的原始包解出来：

```
field 4 recall_duration: 2030 ms
field 5 study_duration:  767  ms
```

**两个字段是两段独立计时，不是同义词**：

- `recall_duration` = 第一屏（看单词、回忆释义）耗时
- `study_duration`  = 第二屏（看到答案、按 1/2/3）耗时

合在一起必须 ≤ 自 `GET_WORD` 到 `SUBMIT` 的真实墙钟时。
所以客户端正确的做法是 **实测两段时间**：

```python
# main.py
recall_start = time.monotonic()
read_key()                              # 用户翻面
recall_duration_ms = int((time.monotonic() - recall_start) * 1000)

judge_start = time.monotonic()
while True:
    if read_key() in ("1", "2", "3"): break
study_duration_ms = int((time.monotonic() - judge_start) * 1000)
```

`momo_ws.py` 里还留了一层兜底：太快 (< 300ms) 顶到最小值、sum 超预算等比例
缩、缩完还超就 `asyncio.sleep` 把预算挣回来。

### 4. SUBMIT 响应自带下一个词

`WsWebStudySubmitResponseResponse.next` (field 1) 内嵌一个完整的
`WsWebStudyGetWordResponse`。意味着稳态学习循环里你 **不需要** 再单独
发一次 `GET_WORD`——直接读响应里的 next 就行。少一个 round trip。

### 5. 服务端权威进度藏在 field 22

最初以为想拿"今日已学/总数"只能去 REST 的 `get_study_progress`。后来从
SUBMIT 响应的 next-word 里解出 `GetWordResponse.field 22`，5 字节就是一个
嵌套 message：

```
field 22 (progress sub-message):
    field 1 int32 = finished
    field 2 int32 = total
```

**每次取词、每次成功提交都带**。这意味着：

- 不需要每词一次 REST 调用就能维护实时进度；
- 客户端不要自己数"学了几个"——服务端的规则是 **只有 FAMILIAR 推进 finished，
  VAGUE/FORGET 把单词压回队列但不计数**。本仓库现在的进度条完全由
  `client.progress` 驱动，UI 永远跟服务端对齐。

完整 proto 定义见 [`maimemo.proto`](./maimemo.proto)。

单 WS token 启动时，客户端初始化会话并取一次词，从 field 22 读进度、field 23 读今日累计时长（毫秒），随后关闭连接。开始学习时重新连接和计时。

---

## 免责声明

- 本项目仅用于个人学习和技术研究。不保证持续可用——墨墨任何一次客户
  端升级都可能让协议失效。
- 请遵守墨墨背单词的用户协议。使用本工具产生的任何账号风险（包括但不
  限于被风控、封禁）由使用者自行承担。
- 不要用本项目刷数据、薅会员、或做任何超出"正常背单词"范畴的事。

## 学习记录与统计

本地记录默认关闭。在启动菜单按 `s` 进入设置，按 `1` 开启后，每次成功提交才会往
`data_dir` 下的 `sessions.jsonl` 追加单词、判答、两段耗时、释义和当时的服务端进度。
记录中的 `voc_id` 取自 `WebStudyWord.id`，是 24 位十六进制字符串。

查看统计：

```bash
python main.py --stats           # 全量
python main.py --stats --days 7  # 最近 7 天
```

报告里有总览、顽固词 Top 10、秒杀词 Top 10、最近 14 天学习曲线。

## 离线快刷与导出

`--drill` 和 `--export` 仅读取本地 `sessions.jsonl`，无需 token。两者均支持 `--config PATH`。
用 `--days N` 先筛选最近 N 天的记录，再按拼写统计。优先选至少两次「模糊／忘记」的词，
按顽固率（模糊和忘记次数 ÷ 总提交次数）降序排列，同率时提交次数多的在前。
若没有达到两次的词，就使用标记过一次的词。`--limit N` 取排序后的前 N 个。

```bash
python main.py --drill --days 7 --limit 10 --theme minimal
python main.py --export words > words.txt
python main.py --export md --days 7 -o review.md
python main.py --export anki --limit 20 -o deck.tsv
```

快刷时按空格、回车或普通字符看答案。按 `1` 通过，按 `2` 把当前词放回队尾。
`p` 发音、`b` 静音并切到 Boss 屏、`q` 结束并查看通过词数和重刷次数。快刷结果只在本轮有效。

`words` 每行一个拼写，可导入墨墨云词本。`md` 输出拼写、音标、顽固率和释义的表格。
`anki` 输出两列 TSV，正面是拼写，背面是音标和释义。在 Anki 中选择制表符分隔并允许 HTML 即可保留释义换行。
默认向标准输出写纯文本，筛选提示写到标准错误。`-o PATH` 或 `--output PATH` 写入 UTF-8 文件。

## License

[MIT](./LICENSE)
