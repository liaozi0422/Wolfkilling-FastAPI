# Wolfkilling-FastAPI · 狼人杀电子法官

纯本地局域网的狼人杀辅助工具,法官用电脑开浏览器主持,玩家用手机扫码加入。替代真人法官,负责流程控制、身份校验、行动结算;法官电脑屏幕零信息权限,看不到任何玩家行动。

> 这是基于 `D:\Wolfkilling\` 老 Flask 版(稳定生产)的 FastAPI 重写版。
> 支持局域网直连和公网联机(樱花 Frp 内网穿透,见 §5)。

---

## 1. 技术栈

| 组件 | 选型 |
|---|---|
| Web 框架 | FastAPI 0.115 + uvicorn |
| 实时通信 | 原生 WebSocket(无 Socket.io) |
| 序列化 | orjson |
| 模板 | Jinja2 |
| 前端 | 原生 HTML + CSS + JavaScript(无框架) |
| 依赖 | 见 `requirements.txt` |

启动:`.venv\Scripts\python.exe main.py`(Windows);或 `start.bat` 双击。

---

## 2. 需求实现对照

依据 `需求.txt` 的 6 大功能逐项核对。

### 2.1 游戏配置 — ⚠️ 部分实现

| 需求项 | 状态 | 说明 |
|---|---|---|
| 支持自定义玩家人数(10/12/13) | ⚠️ 仅 12 人 | 当前代码只做 3 套 12 人板子 |
| 支持自定义角色板子 | ✅ | 板子池在 `app/boards/configs.py`,可增删 |
| 板子规则文档 | ✅ | `boards_data/<板子名>/*.txt` + .jpg |

3 套已实现板子:
- `12人预女猎白混` —— 4 狼/预言家/女巫/猎人/白神/混血儿/3 平民(**无守卫**)
- `12人镜影迷踪` —— 守卫/3 狼/机械狼/女巫/魔镜少女/猎人/4 平民
- `12人狼王摄梦` —— 3 狼/狼王/女巫/预言家/猎人/摄梦人/4 平民

### 2.2 身份获取与绑定(去中心化录入)— ✅ 完成

| 需求项 | 状态 | 实现位置 |
|---|---|---|
| 玩家线下抽签,线上手动录入(座位号+下拉选身份) | ✅ | `templates/player.html` + `POST /api/join` |
| 座位号未占用校验 | ✅ | `app/core/state.py::join_room` → 409 |
| 身份在角色池校验 | ✅ | 同上 → 400 |
| 身份未被其他人选走 | ✅ | 同上 → 409 |
| 设备与身份绑定(token 持久化到 localStorage) | ✅ | `secrets.token_urlsafe(24)` |
| 法官只见座位号列表(无 role) | ✅ | `build_judge_payload` 严格剔除 role 字段 |

### 2.3 流程控制(状态机)— ✅ 完成

| 需求项 | 状态 | 说明 |
|---|---|---|
| 法官端只有"下一步"按钮 | ✅ | `templates/judge.html` 单按钮驱动 |
| 严格按标准流程切换 | ✅ | `app/routes/judge_actions.py::judge_next` 是主状态机 |
| 33 phase 枚举全量定义 | ✅ | `app/core/types.py::Phase` |

夜间流程根据板子从 `BOARD_META.night_phases` 自动读取(由 `app/core/automation.py` 驱动)。

### 2.4 夜间"睁眼/闭眼"机制(核心)— ✅ 完成

| 需求项 | 状态 | 说明 |
|---|---|---|
| **语音播报** | ✅ | 前端 Web Speech API,`SPEECH` 字典与旧 Flask 版一致;法官点开始游戏后夜间自动化推进时,每个 phase 都会自动 speak 一句唤醒语 |
| 被叫到身份的玩家手机端自动激活操作界面 | ✅ | `app/core/actions.py::_action_panel` + `templates/player.js` |
| 其他玩家全屏黑遮罩 + 🌙 + 锁定 | ✅ | `templates/player.html` 的 `screen` 容器 + `player.js` 渲染 |
| 夜间阶段自动推进(无人手动 next) | ✅ | `app/core/automation.py::night_automation` + `night_watcher` |
| 阶段超时自动跳过 | ✅ | `DEFAULT_PHASE_TIMEOUTS` 字典 |

### 2.5 法官端信息隔离(严格)— ✅ 完成

| 需求项 | 状态 | 实现位置 |
|---|---|---|
| 法官不显示玩家具体行动(不显示狼人杀谁、预言家验谁) | ✅ | `build_judge_payload` 不返回 `wolf_votes` / `seer_target` / `witch_save` 等 |
| 法官只显示:阶段名 + 计时器 + 已就绪座位号列表 | ✅ | judge_view 字段:`phase` / `phase_name` / `day` / `phase_deadline` / `ready_seats` / `required` / `board` / `boards` / `public_message` / `players` (无 role) |
| 天亮后法官才看到当晚死讯 | ✅ | `announce-deaths` 端点触发后 `death_announced=True`,`public_message` 才下发 |

### 2.6 语音播报 — ✅ 完成

| 需求项 | 状态 | 实现位置 |
|---|---|---|
| 集成 Web Speech API | ✅ | 前端 `window.speechSynthesis`,`static/judge.js::speak` |
| 音量 + 语速控制 | ✅ | `templates/judge.html` 头部两个 range 滑块,实时读 |
| 阶段切换自动播报 | ✅ | `applyState()` 内 `lastPhase !== s.phase` 时 `speak(s.speech)` |
| 手动重播 | ✅ | 顶部「重播语音」按钮 → `speak(currentState?.speech)` |
| 播报文本字典 | ✅ | `app/core/state.py::SPEECH`,与旧 Flask Wolfkilling `app.py:144-162` 一致 |
| 首点解锁提示 | ✅ | 顶部右侧 `voice-hint`,法官点过页面后自动隐藏 |

> 注意:Web Speech API 走系统/浏览器自带的中文语音包(Win 的晓晓/婷婷、macOS 的 Tingting、Android Chrome 的 Google 普通话女声等)。Linux 桌面若没装中文 voice 会静默失败,F12 控制台会有 `[TTS] 播报失败` 警告。

---

## 3. 已实现的核心机制

### 3.1 鉴权
- 玩家:`X-Player-Token` header 或 `?token=` query(随机 24 字节)
- 法官:`X-Admin-Key` header 或 `?key=` query(环境变量 `WOLFKILLING_ADMIN_KEY`,未设置时启动时随机生成 8 字节)

### 3.2 状态广播
所有状态变更走 `touch_and_broadcast(broadcaster)`:
1. 锁内重建 payload 缓存(`_player_cache` / `_judge_cache`)
2. 自增 `game.version`
3. 锁外并发 WS 广播(`ws_manager.broadcast`)
4. 失败不阻塞主流程

WebSocket 端点:
- `/ws?token=<player_token>` —— 玩家订阅自己的 view
- `/ws/judge?key=<admin_key>` —— 法官订阅全局 view

### 3.3 技能实现情况

| 角色 | 录入 | 夜晚 action | 白天 action | 特殊结算 |
|---|---|---|---|---|
| 守卫 | ✅ | ✅ 可以守自己 / 可以不守 / 不能连守同一人 | — | 同守同救 → 死亡(规则有意) |
| 狼人/狼王/机械狼/诡术师 | ✅ | ✅ 群投票,后端去重 | — | 狼王死时可开枪(走猎人流程) |
| 女巫 | ✅ | ✅ 解药/毒药分开,不能同晚两瓶 | — | 救人有限制(被自己中刀不能自救) |
| 预言家 | ✅ | ✅ 一晚一查,结果仅自己 view 可见 | — | — |
| 猎人 | ✅ | ✅ HUNTER_CHECK 阶段确认 | ✅ HUNTER_TURN 阶段开枪 | 被毒死不能开枪(`HUNTER_BLOCKED_CAUSES={"poison"}`) |
| 混血儿 | ✅ | ✅ 首夜定榜样,跟随胜负(榜样死则回归平民) | — | 法官手动判胜负时按混血儿阵营计入 |
| 白神 | ✅ | — | ⚠️ 投票翻牌出局(`settle_day_vote` 已实现) | — |
| 白痴 | ⚠️ 池里没有 | — | ⚠️ 翻牌逻辑在 `settle_day_vote`(代码已写但板子未启用) | 翻牌后免死 + 失票 |
| 机械狼(镜影迷踪) | ✅ 状态字段 | ❌ 首夜"学习"未实现 | — | — |
| 魔镜少女(镜影迷踪) | ✅ 状态字段 | ⚠️ action 路由未实现(`mirror_target` 字段空) | — | — |
| 摄梦人(狼王摄梦) | ✅ 状态字段 | ❌ 选目标未实现 | — | — |
| 狼美人 / 骑士 / 奇迹商人 / 定序王子 / 诡术师 / 唯邻是从 / 狼王自爆 | ❌ | ❌ | ❌ | 板子池中未启用 |

### 3.4 复盘
- `/review?key=<admin_key>` 渲染 `templates/review.html`
- 仅游戏结束后可访问(`game.winner` 必须已设置)
- 内容:玩家身份 + 阵营、夜晚行动(守卫/狼/女巫/预言家/混血儿)、白天行动、票型、胜负
- 数据源:`game.review_nights` / `game.review_days` / `game.review_events`

### 3.5 自动化夜间推进
`night_watcher` 每 0.5s 轮询 `game.phase`:
- 进入夜间 phase → 启动 `night_automation`
- 离开夜间 phase(到 DAY_BREAK)→ 自动停止
- 异常被 try/except 吞掉,不会让 watcher 整个挂掉

每个夜间 phase:
1. 设置 `phase_deadline`(从 `DEFAULT_PHASE_TIMEOUTS` 取)
2. 等待 `phase_is_ready(phase)`(该 phase 所有需要行动的玩家都提交了)
3. 推进到下一 phase
4. 夜晚最后 phase 完成后自动 `settle_night()` + 进入 `DAY_BREAK`

**超时时间**(`DEFAULT_PHASE_TIMEOUTS`):
- 混血儿 25s
- 守卫 30s
- 狼人 60s
- 女巫 30s
- 预言家 30s
- 魔镜少女 30s / 摄梦人 30s / 机械狼学习 30s / 机械狼技能 30s
- 猎人确认 15s
- NIGHT_START 5s

**超时补偿**(`_on_phase_timeout` 在 `_run()` 锁内调用,推进 phase 之前):
- 混血儿超时 → 从其他存活里**系统随机**选榜样
- 狼人超时 → 未投的视为弃票;`wolf_target()` 按 Counter 算票数,平票随机,**全弃票则不杀人**(返 None → 平安夜)
- 女巫 / 预言家 / 魔镜少女 / 摄梦人 / 机械狼学习 超时 → 视为**不发动技能**(字段保持默认 None/False)

**主动推 phase**(2026-08-14):守卫/混血儿/狼/女巫/预言家/魔镜/摄梦人操作完成后,`actions.py` 立即把 phase 推到下一阶段(不依赖 automation 0.5s 轮询)。这样玩家点完按钮,前端立即看到"下一阶段"提示,不会觉得"没反应"。

### 3.6 法官「进入下一夜」按钮

法官端白天页面有一个「进入下一夜」按钮,调 `POST /api/judge/enter-night`(`app/routes/judge.py`)。**不要随便点** —— 这是"跳跃式"工具,适用场景:

- **跳过当前白天流程**(法官决定不投/不发言/不结算死讯)直接进下一夜
- **从 CHECK_RESULT 直接进下一夜**(法官在 CHECK_RESULT 阶段决定不判胜负,让游戏继续)
- **手动结算白天后跳夜**(替代一连串 `announce-deaths` → `eliminate` → `next` 流程)

**重要行为**:与 `judge_next` 的 `CHECK_RESULT` 分支一致 —— 复用 `begin_next_night()` 清理**所有当晚一次性状态**:
- `seer_target` / `seer_target_at`(上一夜预言家查验的目标和时间戳)
- `wolf_votes`(狼人投票)
- `witch_save` / `witch_poison`(女巫用药)
- `guard_target`(守卫守护)
- `votes` / `vote_pattern` / `vote_tool_candidates`(投票工具)
- `night_deaths` / `pending_public_deaths` / `death_announced`(死讯)
- `pending_hunter` / `hunter_shot` / `hunter_deadline` / `hunter_result_next`(猎人)

**不会重置**(因为是跨夜状态):
- `antidote_used` / `poison_used`(女巫一辈子只能用一次)
- `last_guard_target`(守卫"不能连守同一人"校验)
- `mixed_blood_target` / `mech_*` / `dream_target` / `last_dream_target`(持续状态)

**阶段限制**:当前 phase 是夜间流水线(MIXED_TURN / MECH_LEARN / GUARD_TURN / WOLF_TURN / WITCH_TURN / SEER_TURN / MIRROR_TURN / DREAMER_TURN / HUNTER_CHECK)时,后端会返回 409,不能点。

**调用后**:phase 变 `NIGHT_START`,法官需点「下一步」开始第一阶段(混血儿/狼人)。

---

## 4. 已知问题 / 不完整之处

### 4.1 状态机分支不全
~~`judge_actions.py::judge_next` 的 phase 转换是按 **12人预女猎白混** 硬编码写的,其他两套板子的夜晚流水线走不通:~~
- ~~`12人镜影迷踪` 有 `MECH_LEARN` / `MIRROR_TURN` / `MECH_TURN` 阶段,法官点 next 会卡死 / 报"未知阶段"~~
- ~~`12人狼王摄梦` 应当从 `DREAMER_TURN` 开始,而当前实现从 `MIXED_TURN` 开始~~

**已修复(2026-08-14)**:夜间 phase 序列从 `BOARD_META.night_phases` / `first_night_phases` 动态读取,`night_phase_order()` 根据 `game.night_number` 返对应序列。`judge_next` 的 phase 转换硬编码仍存在(12人预女猎白混板子现在已对齐规则文件),但其他两套板子夜间流水线在 `automation._run` 主循环里能正常走通。

### 4.2 角色 action 路由不全
- 机械狼 `MECH_LEARN` 阶段提交学习目标 —— 未实现
- 魔镜少女 `MIRROR_TURN` 阶段提交查验目标 —— 未实现
- 摄梦人 `DREAMER_TURN` 阶段提交梦游目标 —— 未实现
- 狼王自爆(`WOLF_BOMB_RESULT` / `WOLF_BOMB_SPEECH`)—— 路由和结算均未实现

### 4.3 复盘 review 字段
- 白天行动(`game.review_days`)由 `settle_day_vote` 写入,但当前只在夜晚循环结束后才写,数据点不连续
- 事件流(`game.review_events`)目前只有法官手动判胜负时追加一条,夜晚/白天的中间事件没写

### 4.4 ~~胜负判定~~
~~`check_winner()` 的票力比较分支(对非 mixed/mirror/dream/beauty 板子)用的是 `can_vote` 计票力,语义未必准确,待测。~~

**已重构(2026-08-14)**:后端不再有自动 `check_winner()`,胜负完全由法官在 CHECK_RESULT 阶段手动判定。法官端新增两个按钮"好人阵营胜"/"狼人阵营胜",调 `POST /api/judge/check-win` 设 `game.winner` 并追加 `review_events`。`CHECK_RESULT` 阶段法官也可以点"下一步"跳过(假设不判,游戏继续进下一夜)。`game.winner` 设置后,`judge_next` 入口会 409 拒绝后续操作。

### 4.5 板子池扩展
`is_beauty_knight_board` / `is_ten_player_miracle_merchant_board` / `is_miracle_merchant_board` / `is_trick_realm_board` / `is_neighbor_puppet_board` 等辅助函数在 `configs.py` 里有定义,但对应板子**没在 `BOARDS` 字典里注册**。要启用需要在 `BOARDS` 和 `BOARD_META` 同时加。

### 4.6 守卫连续守校验
~~`app/routes/actions.py` 里守卫不能连守同一人(`if target == game.last_guard_target`),但 `last_guard_target` 的更新逻辑是:本晚不守人也置 None,而后端按规则应当保留上一晚的值用于校验。需复核。~~

**已修复(2026-08-13)**:规则改为"允许守自己,可以不守任何人"。`last_guard_target` 在不守时清零(等同于"没发生守人动作",不算连续),守人时正常更新。"不能连守同一人"校验保留。

### 4.7 复盘页面访问控制
`/review` 仅用 `?key=<admin_key>` 鉴权,没有玩家单独的复盘接口鉴权(虽然有 `/api/player/review`,但页面路由没有)。当前玩家想看复盘只能从玩家端接口拿 JSON,不太友好。

### 4.8 enter-night 漏清当晚状态(2026-08-16 已修复)
**症状**:第二夜进入 `SEER_TURN` 时,预言家端不能选目标,直接显示前一晚的查验结果。

**根因**:`POST /api/judge/enter-night`(`app/routes/judge.py::judge_enter_night`)只重置了 `day` / `night_number` / `phase`,**没有调用 `begin_next_night()` 清理 `seer_target` / `wolf_votes` / `witch_save` / `witch_poison` / `guard_target` / `votes` / `night_deaths` 等当晚一次性状态**。`judge_next` 的 `CHECK_RESULT` 分支走的是 `begin_next_night()`,所以那条路径不会触发 —— 只有「进入下一夜」按钮会中招。

**修复**:
1. `judge_enter_night` 改为复用 `begin_next_night()`,与 `CHECK_RESULT` 分支行为一致
2. 顺手补了 `begin_next_night` 漏的 `seer_target_at = None`(上一夜"看结果 8s"计时戳)
3. 加了阶段合法性校验,夜间 phase 不能再点 enter-night

**回归测试**:`tests/test_seer_enter_night_bug.py`,模拟第一夜查验 → enter-night → 第二夜 SEER_TURN,断言预言家端回到"选择目标"状态。

**经验**:任何"从白天进入下一夜"的入口,都必须调用 `begin_next_night()` 清理所有当晚一次性状态。后续若新增类似入口(比如"快速重开当夜"、"跳到第三夜"),也要走这个函数,不要自己手工重置字段。

### 4.9 公布死讯前死人就"看到自己离场"(2026-08-16 已修复)
**症状**:狼刀某人后,`settle_night()` 立即 `kill(seat)` 把 `player.alive=False` 下发给玩家端。**法官还没点"公布死讯"前,被刀玩家端就显示"你已离场"** —— 破坏信息隔离(死人本不该知道自己死了,白天是公开阶段才公布死讯)。

**根因**:FastAPI 重写版漏抄了旧 Flask `Wolfkilling/app.py:772-779` 的 `prepare_manual_day()`。Flask 版 `settle_night` 之后会调 `prepare_manual_day()` 把死者临时复活(`alive=True, can_vote=True`)并存到 `pending_public_deaths`,等法官点 `announce-deaths` 才真正置 `alive=False`。

**修复**:
1. `app/core/rules.py` 加 `prepare_manual_day()`,在 `settle_night()` 末尾自动调用 —— 夜间所有走 settle 流程的入口(automation + judge_next 的 HUNTER_CHECK 分支)都自动生效
2. `app/routes/judge_actions.py::announce-deaths` 改为对 `pending_public_deaths` 里的玩家直接置 `alive=False / can_vote=False`(不走 `kill()`,避免重复 append 到 `night_deaths`)
3. 用 `pending_public_deaths` 生成 `public_message`(跟 Flask 版一致)

**边界处理**:
- 猎人/狼王夜晚被刀:`pending_hunter` 在 `kill` 时设置,**不受复活影响**;公布后切到 `HUNTER_TURN`,玩家端 `alive=False` 但 `action='hunter'`,跳过"你已离场"分支正常开技能
- 白天投票出局(走 `eliminate` 路由):直接 `kill(seat, "vote")`,不走 `settle_night`,**不经过 prepare_manual_day` —— 白天死亡本来就是公开的,不需要隐藏

**回归测试**:`tests/test_announce_death_hides_bug.py`,3 个 case:
1. 狼刀女巫:公布前 `alive=True`,公布后 `alive=False`
2. 狼刀猎人:公布前 `alive=True` + `pending_hunter=5`,公布后 `alive=False` + `action='hunter'`
3. 平安夜:`night_deaths=[]` / `pending_public_deaths=[]`,所有玩家 `alive=True`

---

## 5. 启动方式

```powershell
# 1. 准备虚拟环境(首次)
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 启动(默认 8000 端口)
.venv\Scripts\python.exe main.py
# 或双击 start.bat
```

启动后:
- 玩家端:`http://<本机局域网 IP>:8000/`(用手机扫码 `/qr.png`)
- 法官端:`http://<本机局域网 IP>:8000/judge?key=<admin_key>`(admin_key 在终端输出)
- 健康检查:`http://<ip>:8000/health`

环境变量:
- `WOLFKILLING_ADMIN_KEY` —— 法官密钥(不设则启动时随机 8 字节,需查终端)
- `WOLFKILLING_PORT` —— 监听端口(默认 8000)
- `WOLFKILLING_PUBLIC_HOST` —— 二维码内嵌的 IP(默认自动探测局域网 IP)

### 5.1 公网联机(樱花 Frp 内网穿透)

玩家不在同一局域网时,用樱花 Frp(natfrp.com)隧道把本机端口暴露到公网:

```powershell
.\start_tunneled.ps1
```

一键完成:清理残留 frpc → 端口占用检查 → 后台启动 frpc 隧道 → 启动游戏。玩家二维码和 Judge URL 自动指向公网地址,手机直接扫码进。

**端口对齐规则**:游戏监听端口 = 隧道远程端口(`RemotePort`),这样 `public_base_url()` 与实际公网地址一致,不要改。

**首次使用**:
1. 下载 frpc 放到 `tools\frpc.exe`:https://nya.globalslb.net/natfrp/client/frpc/
2. 复制 `tunnel.local.ps1.example` 为 `tunnel.local.ps1`,在 natfrp.com 面板找到 4 个值填入:
   - `Token` —— 右上角头像 → 访问密钥
   - `TunnelId` —— 隧道列表 → 隧道 ID(数字)
   - `PublicHost` —— 隧道详情「连接方式」`xxx.natfrp.cloud:12345` 中冒号前的域名
   - `RemotePort` —— 同一串里冒号后的端口
3. 隧道类型选 TCP,本地端口填 `RemotePort` 同值(与游戏监听端口对齐)

`tunnel.local.ps1` 含访问密钥,已被 gitignore(`*.local.ps1`),不会提交。frpc 日志在 `temp\frpc.out.log` / `temp\frpc.err.log`。

---

## 6. 目录结构

```
D:\Wolfkilling-FastAPI\
├── main.py                  # 入口:FastAPI app + 中间件 + 路由注册
├── requirements.txt         # 依赖
├── start.bat                # Windows 一键启动
├── README.md                # 本文件
├── 需求.txt                 # 原始需求
├── 技术开发思路.md          # 开发总纲
│
├── app/
│   ├── boards/
│   │   └── configs.py       # 3 套板子角色池 + BoardMeta
│   ├── core/
│   │   ├── types.py         # Phase 枚举 + PHASE_NAMES
│   │   ├── state.py         # Game 单例 + payload 构造
│   │   ├── actions.py       # 玩家行动面板计算
│   │   ├── rules.py         # 结算逻辑(kill / settle_night / check_winner)
│   │   └── automation.py    # 夜间自动化推进 + watcher
│   ├── routes/
│   │   ├── judge.py         # 法官基础路由(状态/切板/重置/fill-bots)
│   │   ├── judge_actions.py # 法官 next / 公布死讯 / 投票工具
│   │   ├── player.py        # 玩家加入 / 状态 / 复盘
│   │   ├── actions.py       # 玩家行动提交
│   │   └── review.py        # 全局复盘页面
│   └── ws/
│       ├── endpoints.py     # /ws 和 /ws/judge
│       └── manager.py       # WS 连接管理 + 广播
│
├── boards_data/             # 板子规则文档(.txt / .jpg)
├── templates/               # judge.html / player.html / review.html
├── static/                  # judge.js / player.js / style.css / endgame.css
├── tests/                   # 回归测试
└── .trash_backup/           # 临时回收站(test_*.py / tts*.py / 一次性脚本)
```

---

## 7. 测试

`.trash_backup/` 里有 4 个早期 E2E 测试脚本(`test_e2e.py` / `test_night_automation.py` / `test_smoke.py` / `test_tts_e2e.py`),需要时可以从 trash 拷回来并改写为 FastAPI + httpx + websockets 版本(原版是 urllib + 旧 Flask 协议,大概率跑不通)。

`requirements.txt` 已包含 `pytest` / `pytest-asyncio` / `httpx` / `websockets`,可直接写新测试。

当前已有的回归测试:
- `tests/test_seer_enter_night_bug.py` —— 验证 enter-night 后预言家能正常选目标(2026-08-16 bug 复盘,§4.8)
- `tests/test_announce_death_hides_bug.py` —— 验证公布死讯前死者端不显示"你已离场"(2026-08-16 bug 复盘,§4.9)