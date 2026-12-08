# MoFish · 摸摸背单词

> 跑在终端里的墨墨背单词客户端——假装在看日志，其实在背单词，学习进度实时同步墨墨云端。

```
[14:23:17] [INFO] Loading package "ubiquitous" (v3.2.41) successfully.
[14:23:17] [DEBUG] Redis HGET dict:resilient -> hit
[14:23:17] [INFO] webpack: Built module "ephemeral.js" (47KB)
[14:23:17] [INFO] HTTP GET /api/vocab/perspicacious - 200 OK (124ms)
  ^ press any key to inspect last task ...   [p] say  [u] prev  [b] boss  [q] save & quit
```

最后一行高亮的就是真单词，旁人扫一眼像在等编译；按任意键弹出 "API Response 200 OK" 风格的 JSON 面板看音标和释义；老板走过来按 `b`，立刻静音并切满屏假报错。

- **真同步**：逆向了墨墨网页端 WebSocket 协议，背完的进度和墨墨 App / 网页端完全同步
- **装完即用**：任意终端直接敲 `mofish` 开背，支持多套岗位伪装皮肤（后端 / 前端 / 算法 / 纯享）
- **趁手顺滑**：支持单键判答、斩词、撤回上一个词、macOS 原生发音、碎片化小目标、离线刷错词和导出 Anki

---

## 效果预览

![image](https://github.com/user-attachments/assets/aa4262c0-7ae5-432f-935f-c16e78e09c38)

![image](https://github.com/user-attachments/assets/5d288a7e-3238-4550-a936-da66504cee9c)

---

## 30 秒上手

### 第一步：安装 `mofish`

装完后重开终端，在任意目录直接输入 `mofish` 就能用，不用折腾 Python 环境。

**macOS（Apple Silicon） / Linux（x64）**

```sh
curl -fsSL https://raw.githubusercontent.com/U2yyy/MoFish/main/install.sh | sh
```

**Windows（PowerShell）**

```powershell
irm https://raw.githubusercontent.com/U2yyy/MoFish/main/install.ps1 | iex
```

**已有 `uv`（支持 Intel Mac、ARM Linux 等全平台）**

```sh
uv tool install git+https://github.com/U2yyy/MoFish.git
```

<details>
<summary>想从源码直接跑？点这里展开</summary>

需要 Python 3.8+：

```bash
git clone https://github.com/U2yyy/MoFish.git
cd MoFish
python3 -m venv .venv
source .venv/bin/activate      # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

源码运行的话，后面示例里的 `mofish` 换成 `python main.py` 即可。想把配置留在仓库目录而不是 `~/.mofish/`，复制一份 `cp config.example.json config.json` 就行。

</details>

### 第二步：拿一下墨墨网页端 `ws_token`

只需要这 **1 个 token** 就能完整使用所有功能：

1. 浏览器打开网页版墨墨 [www.maimemo.com](https://www.maimemo.com) 并登录，点「开始学习」；
2. 打开浏览器开发者工具（F12）→ 切到 **Network**，就能直接看到明文 `token`：

![image](https://github.com/user-attachments/assets/2d0ebcd2-fde5-4425-9697-93ce28be37ed)

### 第三步：敲 `mofish` 开背

```sh
mofish
```

第一次运行会提示你直接把刚才复制的 `ws_token` 粘进去，回车后自动存到 `~/.mofish/config.json` 并直接进入学习菜单。以后每次想背词，随便开个终端敲 `mofish` 就行。

<details>
<summary>配置与常见问题（token 报错、可选 rest_token、自定义配置路径）</summary>

- **连不上 / 提示 Token 错误**：确认填的是网页版抓到的 `ws_token`（墨墨开放平台的 REST API Key 不能用来连 WebSocket）。
- **卡在等待 `SYSTEM_READY` 超时**：网络访问 `tc-apis.maimemo.com` 不通，检查代理或网络。
- **需要指定配置文件**：默认用 `~/.mofish/config.json`（如果程序同目录已有 `config.json` 会优先用同目录），也可以用 `mofish --config /path/to/config.json` 覆盖。
- **可选 `rest_token`**：不需要填。如果你想启动时优先走开放平台 REST 查进度，可在 `config.json` 补上 App 里申请的开放平台 API Key：

  ![image](https://github.com/user-attachments/assets/3a72f408-5112-4d7a-8eda-06bb89eec3b8)
  ![image](https://github.com/user-attachments/assets/5856fa7f-b6c8-4192-a007-86b080826c4d)
  ![image](https://github.com/user-attachments/assets/df56f633-1cd4-4286-b635-4a56acdfae93)

</details>

---

## 按键与日常玩法

背词分两步：**先看日志最后一行想意思**（按任意普通键/空格/回车揭晓答案），**再看 JSON 面板判答**。

| 按键 | 作用 |
|---|---|
| `1` / `2` / `3` | 认识 / 模糊 / 忘记 |
| `4`（连按两次） | 永久标为「太简单」（防误触，按其他键取消） |
| `u` | 回到上一个词重判（手滑救星） |
| `p` | 朗读当前单词（macOS 原生 `say`） |
| `b` | Boss 键：立刻静音 + 满屏假报错，按任意键回来 |
| `q` | 保存进度并退出 |

在启动菜单按 **`s`** 可以随时切换偏好设置：
- **本地学习记录**：开启后会把每次判答存到本地 `sessions.jsonl`，解锁统计、离线刷错词和导出；
- **隐藏底部按键提示**：熟手可以关掉判答屏的中文提示，伪装更彻底；
- **自动朗读**：展示新词时自动读一遍（默认关闭，不打扰摸鱼）；
- **伪装皮肤**：在 `default`（默认混搭）、`backend`（后端）、`frontend`（前端）、`ml`（算法）、`minimal`（纯享无假日志，下班回家用）之间切换。

### 常用命令速查

```sh
mofish                                # 正常背词
mofish --limit 20                     # 摸鱼 3 分钟，背满 20 个词自动收工
mofish --add 50                       # 从绑定词本再加 50 个词并开背
mofish --theme frontend               # 临时换一套前端日志皮肤
mofish --stats --days 7               # 看最近 7 天学习报告（顽固词、秒杀词、每日曲线）
mofish --drill --days 7 --limit 15    # 离线专刷顽固词（不连网、不改云端进度）
mofish --export words > words.txt     # 导出顽固词拼写（可直接粘回墨墨云词本）
mofish --export anki -o deck.tsv      # 导出成 Anki 可直接导入的卡片
mofish --export md -o review.md       # 导出成 Markdown 错词本
```

*(查看全部参数运行 `mofish -h`，查看版本运行 `mofish -V`。)*

---

## 为什么做这个项目 & 协议 Writeup

墨墨官方开放平台（`open.maimemo.com`）只有 **只读** REST API，能查单词但**不能提交学习反馈**——背了等于没背。这个项目的核心，是逆向了网页端（`tc-apis.maimemo.com`）的私有二进制 Protobuf WebSocket 协议，用纯 Python 零 `protoc` 依赖手写了完整编解码，打通了「初始化 → 取词 → 提交 → 加词」闭环。

整个仓库核心代码其实非常克制：
- `momo_ws.py`：WebSocket 客户端 + 手写 Protobuf 编解码 + 反作弊时长兜底
- `main.py`：终端伪装 UI、学习循环、统计、离线快刷与导出
- `maimemo.proto`：逆向还原的协议参考定义（不参与编译）
- `tests/`：纯本地单元测试，锁死协议字节布局与交互逻辑

如果你想自己基于墨墨协议写工具，下面这些踩坑笔记直接拿走：

### 1. 信封（`WebsocketProtocolMessage`）

每一帧都是这玩意儿，字段编号花了一晚上对：

| field | name      | type     | 备注 |
|------:|-----------|----------|------|
| 1 | `id`       | string   | 请求/帧 ID |
| 2 | `reply_id` | string   | 响应帧专用：填对方那条请求的 id |
| 3 | `event`    | int32    | 见下表 |
| 4 | `data`     | bytes    | **空 body 也必须写 field 4 = `22 00`** |
| 5 | `success`  | bool     | 请求恒为 true |
| 6 | `errors`   | repeated | 错误时下发 |

主要 `event` 枚举：

```
SYSTEM_READY             = 1
SYSTEM_PING              = 2
WEBSTUDY_INIT_STUDY      = 1001
WEBSTUDY_GET_WORD        = 1002
WEBSTUDY_SUBMIT_RESPONSE = 1003
WEBSTUDY_ADD_WORDS       = 1011
```

### 2. 三个握手坑

1. **空 body 必须写 field 4（`22 00`）**：JS 端对 `INIT_STUDY`、`PONG` 等空 body 帧都会显式写 `data = b""`。按 proto3 惯例省略空字段会被网关直接吞帧，没有任何报错。
2. **必须等 `SYSTEM_READY` 才能发业务请求**：连上后服务端会主动推一帧 `event=1`。在此之前发 `INIT_STUDY` 会被回极其误导的 `study_internal_error`。
3. **`SYSTEM_PING` 要原样回 `reply_id`**：PING 的 `id` 塞进 `reply_id`，`event=2`，带上空 field 4（`22 00`）和 `success=true`，不然几次心跳后会被踢下线。

### 3. 反作弊：两段独立计时，sum ≤ elapsed

提交时间不对时服务端会拒收并返回 `webstudy_invalid_param (study duration illegal)`。抓包确认 `recall_duration`（看单词回忆）和 `study_duration`（看答案判答）是**两段独立计时**，服务端校验两段之和不得超过从收到词到提交的真实墙钟时间。

所以客户端需要分别实测两段时间，并在 `momo_ws.py` 里兜底：太快（`< 300ms`）抬到下限，总和超预算时等比例缩放，仍超预算则 `asyncio.sleep` 补足。

### 4. 两个省事的响应细节

- **SUBMIT 自带下一个词**：`WsWebStudySubmitResponseResponse.next`（field 1）直接内嵌完整的 `GetWordResponse`，稳态循环不用再发 `GET_WORD`。
- **服务端权威进度在 field 22 / 时长在 field 23**：每次取词和提交响应里都带 `field 22 = {1: finished, 2: total}` 和 `field 23 = study_time_ms`。不要自己在本地数背了几个词（服务端只有认识才推进 `finished`，模糊/忘记会压回队列），直接以服务端下发为准。

完整定义见 [`maimemo.proto`](./maimemo.proto)。

---

## 免责声明

- 本项目仅用于个人学习与技术研究，不保证长期可用——墨墨任何一次前端/协议升级都可能导致失效。
- 请遵守墨墨背单词的用户协议，使用本工具产生的任何账号风险由使用者自行承担。
- 请勿用于刷数据、薅会员或超出正常背单词范畴的用途。

## License

[MIT](./LICENSE)
