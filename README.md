# 🔥 Discord 帖子热度机器人

用 Python + `discord.py` 写的 Discord 机器人：统计服务器内**各个分区（论坛频道）**里帖子的活跃度，并输出一个可解释的「热度指数」。

> 这里说的「帖子」= Discord 论坛频道（Forum Channel）里的帖子；也可以把普通文字频道里的子区（Thread）当成帖子一起统计。

![热度图表示例](docs/heat-preview.png)

## 功能

| 命令 | 说明 | 权限 |
| --- | --- | --- |
| `/heat overview` | 全服分区热度总览：帖子数、活跃帖、总消息、均热、最热帖、热门标签 | 所有人 |
| `/heat top` | 帖子热度排行榜，支持按分区、论坛标签筛选，每个作品可带首图 | 所有人 |
| `/day` | 日榜：最近 24 小时热度最高的 10 个帖子 | 所有人 |
| `/week` | 周榜：最近 7 天热度最高的 10 个帖子 | 所有人 |
| `/moon` | 月榜：最近 30 天热度最高的 10 个帖子 | 所有人 |
| `/limit` | 限定机器人只读取指定频道（例如 `c #频道1 c #频道2`） | 管理服务器 |
| `/schedule` | 设置自动发布日/周/月榜的频道 | 管理服务器 |
| `/heat post` | 单个帖子的热度详情：规模 / 近况 / 互动 / 新鲜度 / 趋势 | 所有人 |
| `/找鸡` | 用 SauceNAO 搜索图片出处（上传图片或图片链接） | 所有人 |
| `/隐私政策` | 查看隐私政策和完整政策链接 | 所有人 |
| `/heat refresh` | 立即重新扫描 | 管理服务器 |
| `/heat settings` | 查看当前算法参数与快照数据量 | 管理服务器 |

特性：

- **默认不读消息正文**：占位图测试模式只统计消息元数据/聚合指标；读取真实首图时仅提取图片 URL，不保存正文；
- **趋势对比**：每次扫描写入 SQLite 快照，自动显示「相比上一个统计窗口」是升温还是降温；
- **限流友好**：全局并发上限 + 单帖超时；
- **扫描可控**：后台每 6 小时刷新一次缓存；手动查询直接读最近缓存，定时发榜仍独立现场扫描；
- **日/周/月榜**：按周期内新增消息和参与者排名，自动提示历史覆盖情况与估算值；
- **找鸡**：`/找鸡` 通过 SauceNAO 搜索图片来源；
- **可调算法**：权重、半衰期、等级阈值都在 `config.yaml` 里，改完重启即可；
- **中文图表**：自动寻找系统中文字体，找不到时自动退化为纯序号，不会显示方块；
- **帖子首图 / 占位图**：榜单会读取每个帖子最早几条消息中的第一张图片；有图用首图，没图用 `assets/day_placeholder.png`；默认占位图模式，审核通过后关闭 `post_images_placeholder` 即可读真实首图；Discord 要求开启 **Message Content Intent**，否则 attachments 为空；
- **一键启动**：双击 `start.bat`，自动建虚拟环境、装依赖、生成 `.env`；
- **默认走代理**：默认 `127.0.0.1:10808`，启动时自动识别 HTTP / SOCKS5。

## 效果示例

```text
🔥 综合讨论 · 帖子热度排行
统计窗口 24 小时 · 共 186 个帖子

#1 🥇 你们最近在玩什么游戏？
   热度 64.2 🔥🔥 爆 · 📈 +18%
   消息 1,204 · 参与者 96 · 近 24h 新消息 85 · 互动 42
   查看帖子 · 最后活跃 2 小时前

#2 🥈 本季度动画推荐
   热度 48.9 🔥 热 · ➡️ 持平
   消息 866 · 参与者 54 · 近 24h 新消息 33 · 互动 21
   查看帖子 · 最后活跃 5 小时前

#3 🥉 服务器活动策划（投票中）
   热度 37.2 🌤️ 温 · 📉 -9%
   消息 402 · 参与者 71 · 近 24h 新消息 12 · 互动 58
   查看帖子 · 最后活跃 9 小时前
```

## 使用场景

![使用场景：/day 日榜](docs/usage-day.png)

上图为 `/day` 日榜在 Discord 服务器中的实际使用场景（当前为占位图测试模式）。  
[查看原图](docs/usage-day.png)

## 项目结构

```text
discord-heat-bot/
├── start.bat                # 一键启动（Windows）
├── run.py                   # 启动入口
├── config.example.yaml      # 配置模板（复制为 config.yaml）
├── .env.example             # Token 模板（复制为 .env）
├── heatbot/
│   ├── bot.py               # Bot 类、命令同步、生命周期
│   ├── config.py            # 配置加载与校验
│   ├── proxy.py             # 本地代理自动识别（HTTP / SOCKS5）
│   ├── scanner.py           # 抓取论坛帖子 / 子区，缓存与趋势
│   ├── scoring.py           # 热度公式（纯函数，可单测）
│   ├── period.py            # 日榜 / 周榜 / 月榜计算
│   ├── storage.py           # SQLite 快照（趋势 / 周期数据）
│   ├── analytics.py         # 分区聚合、标签筛选
│   ├── embeds.py            # Embed 展示
│   ├── charts.py            # matplotlib 图表（可选）
│   ├── util.py              # 链接解析等
│   └── cogs/
│       ├── heat.py          # /heat 斜杠命令
│       └── scheduler.py     # 定时日/周/月榜
├── docs/heat-preview.png    # 图表效果预览
├── deploy/
│   └── discord-heat-bot.service  # Linux systemd 服务模板
└── tests/                   # pytest 测试
```

## 快速开始

### 1. 准备环境

**Windows 最简单的方式：直接双击 `start.bat`。**

首次运行它会自动创建 `.venv`、安装依赖、生成 `.env` 并打开记事本让你填 Token；填好保存后关闭记事本，机器人就会启动。之后每次双击直接启动。

手动安装：

需要 Python 3.10+。

```powershell
cd discord-heat-bot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# 可选：想要图表再装
pip install -r requirements-charts.txt
```

Linux / macOS 把激活命令换成 `source .venv/bin/activate`。

### 2. 创建 Discord Bot

1. 打开 <https://discord.com/developers/applications> → **New Application**；
2. 左侧 **Bot** → **Reset Token**，复制 Token；
3. **只有读取真实帖子首图时才需要开启 `Message Content Intent`**（Bot → Privileged Gateway Intents → Message Content Intent）；
   占位图测试模式（`post_images_placeholder: true`）不读取消息附件，不需要这个 intent；
4. 左侧 **OAuth2 → URL Generator**，勾选：
   - Scopes：`bot`、`applications.commands`
   - Bot Permissions：`View Channels`（查看频道）、`Read Message History`（读取消息历史）、
     `Send Messages`（发送消息）、`Embed Links`（嵌入链接）
5. 用生成的链接把机器人邀请进服务器。

权限整数：`117760`（查看频道 `1024` + 发送消息 `2048` + 嵌入链接 `16384` + 读取消息历史 `65536`）。如果还要统计私有子区 / 归档私有帖，额外给 `Manage Threads`。

也可以直接拼链接（把 `CLIENT_ID` 换成应用 ID）：

```text
https://discord.com/api/oauth2/authorize?client_id=CLIENT_ID&permissions=66560&scope=bot%20applications.commands
```

### 3. 配置

```powershell
copy config.example.yaml config.yaml
copy .env.example .env
```

编辑 `.env`：

```dotenv
DISCORD_TOKEN=你的BotToken
```

编辑 `config.yaml`，至少填写 `guild_id`（服务器 ID，右键服务器图标 → 复制服务器 ID，需先在 Discord 设置里打开「开发者模式」）：

```yaml
guild_id: 123456789012345678
```

> `guild_id` 让斜杠命令**立即**出现在该服务器；留 `0` 则全局同步，Discord 最长需要约 1 小时。

如果想只统计部分分区：

```yaml
channels:
  - 111111111111111111   # 综合讨论（论坛频道）
  - 222222222222222222   # 资源分享（论坛频道）
```

不填 `channels` 时会扫描服务器内**所有**论坛频道。

### 4. 代理（默认 10808）

机器人默认通过 `127.0.0.1:10808` 访问 Discord。`scheme: auto` 会在启动时做一次轻量握手，自动判断该端口是 SOCKS5 还是 HTTP：

```yaml
proxy:
  enabled: true
  scheme: auto      # auto / http / socks5
  host: 127.0.0.1
  port: 10808
```

- v2rayN 默认的 10808 就是 SOCKS5，直接可用；
- 如果你的代理是 HTTP 类型，保持 `auto` 即可自动识别，也可以手动写 `scheme: http`；
- 明确知道类型时手动指定可跳过探测；
- 不需要代理：`enabled: false`，机器人直连 Discord；
- 代理没启动时机器人会**直接退出并提示**（退出码 3），不会静默直连；
- SOCKS5 依赖 `aiohttp-socks`，已包含在 `requirements.txt`；
- 当前配置面向本地免密代理。

### 5. 运行

```powershell
python run.py
```

看到 `已登录为 ...` 和 `已向服务器 ... 同步 10 个命令` 即可在 Discord 里输入 `/heat`。

> 所有查询榜单命令的回复都是 **ephemeral（仅使用者自己可见）**；只有定时自动发布到 `/schedule` 频道的榜单是所有人可见的。

想先确认配置对不对（不连接 Discord）：

```powershell
python run.py --check
```

## 命令详解

### `/heat overview [channel]`

全服总览。每个分区一行：帖子数 / 活跃帖 / 总消息 / 均热 / 最高 / 最热帖 / 热门标签。指定 `channel` 就只看那个分区。

### `/heat top [channel] [tag] [limit] [chart]`

热度排行榜。`channel` 留空 = 全部分区一起排；`tag` 只统计某个论坛标签下的帖子；`limit` 1–20。

开启 `features.post_images`（默认开启）时，每个作品单独一个 Embed，格式统一为：

```text
#1
[帖子名字](帖子链接) · 热度 19.7
[图片]
```

有首图用首图，没有首图用占位图；超过 10 个时自动分成多条消息。`/heat top`、`/day`、`/week`、`/moon` 和定时榜单使用同一套格式。

### `/day` / `/week` / `/moon`

分别输出日榜、周榜、月榜，固定展示周期内热度最高的 **10 个帖子**。每个作品一个 Embed：

```text
#1
[帖子名字](帖子链接) · 热度 19.7
[首图或占位图]
```

当前默认开启占位图模式：所有帖子统一使用 `assets/day_placeholder.png`，不需要 Message Content Intent。把 `features.post_images_placeholder` 设为 `false` 后，会读取真实首图；某帖没有图片时仍然回退到占位图，此时需要开启 Message Content Intent。

- 日榜：最近 24 小时新增消息 / 参与者，并计入近 24 小时互动；
- 周榜：最近 7 天；
- 月榜：最近 30 天。

**手动执行 `/day`、`/week`、`/moon` 时不再现场扫描，而是直接读取最近一次缓存刷新写入的快照。** 后台每 `scan.cache_refresh_hours`（默认 6 小时）扫描一次；定时发榜仍然会在 0 点独立现场扫描，不受缓存影响。日/周/月榜需要至少两次缓存刷新或定时发榜形成基线。历史不足一个完整周期时，Embed 会提示「历史数据不足」。

### 日榜延续热度

日榜帖子会带上上一次结算热度的一部分：

```text
day1：当日热度
day2：前一日结算热度 × 33% + 当日基础热度
day3：前一日结算热度 × 33% + 当日基础热度
```

规则：

- 第一次上榜时记录当日结算热度；
- 之后每天按前一天结算热度的 **33%** 延续，再加入当天新算出的热度；
- 连续上榜 **3 天**后停止延续；
- 连续未上榜 **3 天**后清除状态；
- 掉榜期间仍保留延续状态，所以可能靠延续热度重新回到榜单；
- 同一天重复查询不会重复乘 33%；
- 只影响日榜，周榜和月榜不参与延续；
- 状态保存在 `data/daily_carry.json`，重启后继续。

日榜里如果显示「含延续 x.x」，表示这次总热度里有 x.x 来自上一次结算的延续。

### `/limit channels:<频道列表>`（管理员）

限定机器人只读取指定频道的帖子，设置保存到 `data/settings.json`，重启后仍然有效。

Discord 的斜杠命令不支持「重复参数」，所以把 `c 频道` 列表整体放进 `channels` 参数：

```text
/limit channels:c #频道1 c #频道2
```

也支持频道 ID / mention：

```text
/limit channels:c 123456789012345678 c 987654321098765432
```

- 只输入 `/limit`：查看当前限制；
- `/limit channels:reset`：清除限制，恢复 `config.yaml` 规则；
- 频道名带空格时建议用频道 mention（输入 `#` 选择）或 ID；
- 限制对 `/day`、`/week`、`/moon`、`/heat overview`、`/heat top`、`/heat refresh`、`/heat post` 都生效。

> 为什么不是 `/limit c #a c #b`？Discord 斜杠命令没有重复参数语法，只能把整段 `c #a c #b` 放进 `channels` 参数；内容解析格式与你给的一致。

### `/schedule [channel] [reset:true]`（管理员）

设置自动发布榜单的频道：

- `/schedule channel:#频道`：设置发布频道；
- `/schedule`：查看当前设置；
- `/schedule test:true`：立即向当前发布频道发一条**公开**测试日榜，不会影响正式定时；
- `/schedule reset:true`：关闭自动发布。

发布规则（按 `config.yaml` 的 `scheduled_rankings.timezone` 计算，默认 `Asia/Shanghai`）：

- 每天 **00:00** 发布日榜；
- 每周一 **00:00** 发布周榜；
- 每月 1 日 **00:00** 发布月榜。

如果机器人错过了 0 点（例如正好重启），会在 `catch_up_hours`（默认 3 小时）内补发；发送状态保存在 `data/settings.json`，重启不会重复发。周一正好是 1 号时会发日榜、周榜、月榜三条。

只有这个频道里的定时榜单是**所有人可见**的；所有查询命令的回复都是 ephemeral。

### `/heat post <帖子ID或链接>`

在帖子上右键 → 复制链接，粘贴即可。会额外显示分数构成和趋势，例如：

```text
规模 3.42 · 参与 1.14
近况 1.61 · 互动 0.66
新鲜度 0.97
```

### `/找鸡 image:<附件> [url:<图片链接>]`

用 SauceNAO 搜索图片来源，返回相似度最高的结果：平台、标题、作者、链接。**结果在频道里公开可见**，每个用户冷却 10 秒。

输出格式：

```text
🔎 找鸡结果

SauceNAO结果：
#1 Pixiv · 92.3%
[作品名](链接)
作者：xxx
```

先准备 SauceNAO API Key：

1. 注册 [SauceNAO](https://saucenao.com/)；
2. 在 <https://saucenao.com/user.php?page=search-api> 获取 API Key；
3. 写入 `.env`：

```env
SAUCENAO_API_KEY=你的Key
```

4. 重启机器人。

```text
/找鸡 image:<上传图片>
/找鸡 url:https://example.com/image.jpg
```

- 复用 bot 的代理（默认 `127.0.0.1:10808`，支持 HTTP / SOCKS5）；
- 图片会发送给 SauceNAO，注意隐私和每日额度。

### `/heat refresh`

清空缓存并强制重扫。返回分区数、帖子数、耗时和失败项。需要「管理服务器」权限。

### `/heat settings`

查看当前生效的权重、窗口、缓存、图表等参数，以及快照条数。仅管理员可见（ephemeral）。

## 热度算法

```text
评论系数：
  评论数 < 20        → 0.5
  20 ≤ 评论数 ≤ 30   → 1.0
  评论数 > 30        → 1.5

热度 = scale × (
    w_messages   × ln(1 + 评论数) × 评论系数
  + w_participants × ln(1 + 参与人数)
  + w_recent     × ln(1 + 窗口内新消息)
  + w_reactions  × ln(1 + 窗口内表情回应)
) × (0.4 + 0.6 × 新鲜度)
```

| 指标 | 含义 | 默认权重 |
| --- | --- | --- |
| `messages` | 帖子总消息数（规模），乘评论系数 | 0.35 |
| `participants` | 帖子参与人数（`member_count`） | 0.15 |
| `recent` | 统计窗口内的新消息数（近况） | 0.20 |
| `reactions` | 统计窗口内消息的表情回应数（互动） | 0.30 |

> 20 和 30 两个边界归入 100% 档；只有严格大于 30 才按 150% 计算，严格小于 20 才按 50% 计算。
>
> 评论系数乘在 `messages` 分项上；`recent` 仍然单独表示近期活跃度。
>
> `recent` 和 `reactions` 基于每个帖子采样的最近 `sample_messages` 条消息计算，属于采样值；`messages` / `participants` 来自 Discord 返回的帖子元数据，是精确值（`message_count` 缺失时会在详情里标注「估算」）。

**为什么用 `ln(1+x)`？** 压缩头部：一个 10,000 条消息的水楼不会比 1,000 条的帖子热度高 10 倍，排行榜不会被单个巨无霸帖长期霸占。

**关于「浏览量」**：Discord 接口不向机器人提供帖子浏览量，所以这里用帖子成员数（`member_count`）作为参与度代理。它反映「有多少人真的参与了这个帖子」，比浏览量更难刷。

**新鲜度**按最后活跃时间指数衰减：`0.5 ^ (沉默小时数 / half_life_hours)`，默认半衰期 72 小时，最低不低于 `floor`（0.15）。也就是说，一个 3 天没人回复的热帖，分数大约减半；完全沉底的帖子也不会直接归零。

最后乘 `(0.4 + 0.6 × 新鲜度)` 而不是直接乘新鲜度，是为了让「长期高热度但最近安静」的帖子仍然保留 40% 的底分。

**日 / 周 / 月榜** 用周期内的增量单独计算，避免老帖靠历史总量霸榜：

```text
周期热度 = scale × [
    w_messages·ln(1+新增评论)·评论系数
  + w_participants·ln(1+新增参与者)
  + w_reactions·ln(1+近24h互动)
] × (0.4 + 0.6×新鲜度)
```

日榜计入近 24h 互动；周榜/月榜因为快照里没有累计表情数，只算新增消息和参与者。周期起点取「一个周期之前」的最近快照作为基线，帖子在周期内发布时基线按 0 算。周期榜的评论系数按周期内新增评论数计算。

**等级**：`≥ tier_hot(60)` 爆、`≥ tier_warm(35)` 热、`≥ tier_cool(15)` 温，其余为冷。

**趋势**：每次扫描把每个帖子的热度写进 SQLite。下一次扫描时，取「一个统计窗口之前」的最近一条快照做对比，得到 `(当前 - 上次) / 上次`。变化在 ±5% 以内显示「持平」，没有历史数据时显示「暂无对比」。

**想调参？** 常见方向：

- 想让新帖更容易上榜 → 提高 `recent` 权重、降低 `half_life_hours`；
- 想让大型长期帖更占优 → 提高 `messages` 权重；
- 想让「点赞多」的帖子更突出 → 提高 `reactions` 权重；
- 觉得分数太低/太高 → 调 `scale`，它是整体线性缩放。

改完重启机器人即可，历史快照仍然有效（趋势按原始分数计算）。

## 配置项

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `guild_id` | `0` | 调试服务器 ID；填了命令立即生效 |
| `proxy.enabled` | `true` | 是否通过本地代理访问 Discord |
| `proxy.scheme` | `auto` | `auto` 自动识别，或手动 `http` / `socks5` |
| `proxy.host` | `127.0.0.1` | 代理地址 |
| `proxy.port` | `10808` | 代理端口 |
| `database` | `data/heat.db` | SQLite 路径（相对配置文件） |
| `retention_days` | `45` | 快照保留天数 |
| `channels` | `[]` | 只统计这些论坛频道；空 = 全部 |
| `category_ids` | `[]` | 只统计这些分类下的论坛频道 |
| `extra_thread_channels` | `[]` | 额外统计这些文字频道里的子区 |
| `scan.window_hours` | `24` | 「近 X 小时」统计窗口，也是趋势对比间隔 |
| `scan.sample_messages` | `50` | 每帖最多回溯消息数（50 = 一次 API 请求，越大越准越慢） |
| `scan.max_threads_per_channel` | `120` | 每分区最多统计帖子数（活跃优先） |
| `scan.include_archived` | `true` | 是否统计已归档帖子 |
| `scan.include_starter_message` | `false` | 是否额外请求首楼（首楼表情也计入） |
| `scan.skip_inactive_threads` | `true` | 窗口内无新消息的帖子跳过历史请求，只按元数据算热度 |
| `scan.concurrency` | `8` | 并发抓取数；遇到 429 就调低 |
| `scan.request_timeout` | `25` | 单帖抓取超时（秒） |
| `scan.cache_ttl_seconds` | `21600` | 缓存有效期；默认覆盖 6 小时刷新间隔 |
| `scan.snapshot_min_interval_seconds` | `3600` | 同一帖子两次普通快照的最小间隔；缓存刷新/定时发榜会强制写快照 |
| `scan.cache_refresh_hours` | `6` | 后台每 6 小时扫描一次并写缓存；手动查询直接读缓存 |
| `scheduled_rankings.timezone` | `Asia/Shanghai` | 定时榜单使用的时区 |
| `scheduled_rankings.catch_up_hours` | `3` | 0 点后多久内补发错过的榜单（0 = 只在 0 点这一小时） |
| `scoring.weights` | 见上 | 四项指标权重 |
| `scoring.half_life_hours` | `72` | 新鲜度半衰期 |
| `scoring.floor` | `0.15` | 新鲜度下限 |
| `scoring.scale` | `10` | 整体缩放 |
| `scoring.cap` | `100` | 热度上限 |
| `scoring.tier_*` | `60/35/15` | 爆 / 热 / 温 阈值 |
| `features.charts` | `true` | 是否附图（需 matplotlib；开启首图时排行榜不再追加图表） |
| `features.chart_top_n` | `10` | 图表最多画几个 |
| `features.chart_font` | `Microsoft YaHei` | 图表中文字体 |
| `features.post_images` | `true` | 是否在榜单每个作品下面显示首图/占位图 |
| `features.post_images_placeholder` | `true` | 占位图模式：所有作品统一显示 `assets/day_placeholder.png`；设为 `false` 后读取真实首图，无图帖子仍回退占位图 |
| `log_level` | `INFO` | 日志级别 |

## 升级与数据目录

用户数据固定放在项目根目录：

```text
data/
├── heat.db          # 快照 / 趋势历史
├── settings.json    # 发布频道、/limit、定时发送标记
└── daily_carry.json # 日榜连续上榜的延续热度状态
```

- `settings.json` 和 `heat.db` 分开保存；即使数据库损坏被隔离，发布频道和扫描限制也不会丢。
- `daily_carry.json` 保存日榜帖子的延续热度和连续上榜/未上榜计数，重启后继续生效。
- 发布包**不包含** `data/`、`config.yaml`、`.env`，只带示例文件。
- 把新版本解压覆盖到旧根目录时，这三类用户文件会保留。
- 首次启动会自动创建 `data/`；`config.yaml` 不存在时由 `start.bat` 从示例生成。
- 旧版本的设置会在首次启动时自动从 `heat.db` 迁移到 `settings.json`，只迁移一次。

升级步骤：

1. 停止机器人（Ctrl+C，不要直接关窗口）；
2. 备份 `data/`、`config.yaml`、`.env`；
3. 解压新版本，选择“合并/覆盖”到旧根目录；
4. **不要删除** `data/`、`config.yaml`、`.env`；
5. 启动。

如果是解压到一个全新目录，需要手动把旧的 `data/`、`config.yaml`、`.env` 复制过去。

## 响应速度与优化

机器人响应慢，通常不是 Discord 延迟，而是**每 6 小时一次的全量扫描**要遍历分区里的所有帖子。手动查询本身直接读缓存，不会再扫。当前默认做了这些优化：

1. **跳过不活跃帖子**：最后一条消息早于统计窗口的帖子，不再请求消息历史，只按消息数 / 参与人数 / 最后活跃时间算热度；
2. **活跃帖子只拉一次**：每个服务器调用一次 `active_threads`，不再每个分区各拉一次；
3. **一次请求/帖**：`sample_messages: 50` 正好是 Discord 一页的上限；
4. **并发 8**：在限流允许的范围内提高吞吐；
5. **手动日/周/月榜直接读快照**，不会额外再扫一遍。

如果还是慢，按这个顺序调：

- 把 `include_archived` 设为 `false`（归档帖通常不会上热榜）；
- 把 `max_threads_per_channel` 从 120 降到 50；
- 把 `sample_messages` 降到 30；
- 把 `features.charts` 设为 `false`（图表渲染要额外 0.5~1 秒）；
- 看日志里的 `扫描 xxx 完成：N 个分区 / M 个帖子，用时 X 秒`，判断慢在哪一步。

启动后缓存刷新任务会先扫一次，之后每 6 小时一次；第一次扫描完成前，`/day` 可能还没有快照。

## 常见问题

**Q：输入 `/heat` 没有反应 / 看不到命令？**

1. 确认 `guild_id` 填对了服务器 ID（开发者模式里复制的是数字 ID，不是名称）；
2. 确认机器人已加入服务器，且 `applications.commands` scope 被授权（重新用邀请链接邀请一次）；
3. 全局同步最多要等 1 小时，本地调试请填 `guild_id`；
4. 看控制台有没有「同步斜杠命令失败」的日志。

**Q：`/heat overview` 显示没有可统计的论坛频道？**

- 服务器里要有**论坛频道**（频道类型「论坛」），普通文字频道不算；
- 把 `channels` 留空或填对 ID；
- 确认机器人在该频道有「查看频道」和「读取消息历史」权限。

**Q：有些帖子没统计到？**

- 默认只取最近 `max_threads_per_channel` 个帖子，活跃的优先；
- 归档帖子需要 `include_archived: true` 且机器人有读取权限；
- 私有子区需要 `Manage Threads` 权限。

**Q：扫描很慢 / 日志出现 429？**

调低 `scan.concurrency`（比如 2），或调小 `scan.sample_messages` / `max_threads_per_channel`。扫描现在每 6 小时一次，另外定时发榜和 `/heat refresh` 也会触发扫描。

**Q：图表是方块 / 不显示中文？**

安装一个中文字体（Windows 自带微软雅黑），并把 `features.chart_font` 设成字体名；找不到时程序会自动退化为纯序号，不影响文字排行榜。

**Q：趋势一直是「暂无对比」？**

趋势需要两次扫描、且间隔至少一个 `window_hours`。缓存刷新每 6 小时记录一次快照，定时发榜也会记录；手动查询本身不再写快照。

**Q：日/周/月榜没有数据或偏低？**

日/周/月榜依赖历史快照，需要至少两次缓存刷新或定时发榜才能形成基线：

- 缓存刷新每 6 小时写一次快照；
- 定时发榜每天 0 点也会强制写一次；
- 手动查询只读最近一次快照，不会现场补写；
- `retention_days` 至少大于要看的周期（默认 45 天，够月榜）；
- Embed 里的「覆盖 X/Y 天」和「数据估算」会提示数据是否完整；
- 刚启动时可以先用 `/heat refresh` 记录一次基线，之后靠缓存刷新/定时发榜积累。

**Q：日/周/月榜和 `/heat top` 有什么区别？**

`/heat top` 看的是**当前总热度**；`/day`、`/week`、`/moon` 看的是**周期内新增的活动**。所以一个很老但最近没人回复的大帖可能仍在总榜前列，但不会进日榜。

**Q：为什么查询结果只有我自己能看到？**

按要求，所有查询榜单命令（`/day`、`/week`、`/moon`、`/heat top`、`/heat overview`、`/heat post` 等）都使用 ephemeral 回复，只有你自己可见。只有 `/schedule` 设置的频道里、由机器人自动发布的榜单是所有人可见的。

**Q：自动榜单只有我自己能看到？**

自动榜单是 `channel.send` 发出的普通频道消息，不是 ephemeral。如果只有你能看到，通常是该频道对 `@everyone` 不可见（私有频道/分类权限），或者你看的其实是命令回复。

可以先执行：

```text
/schedule test:true
```

它会立即向设置频道发一条**公开**测试日榜。如果测试消息也只有你能看到，就检查该频道的 `@everyone`「查看频道」权限和分类权限同步。

**Q：`/schedule test` 报 `ServerDisconnectedError`？**

这是发消息时和 Discord（或本地代理）的连接断开了，不是榜单逻辑错误。先重试 `/schedule test:true`；反复出现就检查代理 `127.0.0.1:10808`、网络和 Discord 状态。

新版会把定时榜单的网络发送失败视为“未发送”，下一轮定时检查仍在补发窗口内时会重试，不再直接标记成已发送。

**Q：定时榜单没有发？**

- 先用 `/schedule` 确认是否已设置发布频道；
- 检查 `scheduled_rankings.timezone` 是否是你的时区；
- 机器人需要在 0 点或 `catch_up_hours` 补发窗口内在线；
- 频道需要机器人有「发送消息」「嵌入链接」权限；
- 周一或每月 1 日会多发对应榜单，属于正常。

**Q：启动报 `No module named pip`？**

新版 `start.bat` / `start.sh` 会自动执行 `ensurepip`，失败时用 `get-pip.py` 兜底。旧包可以手动执行：

```powershell
.\.venv\Scripts\python.exe -m ensurepip --upgrade
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果 `ensurepip` 也不可用，就从 <https://bootstrap.pypa.io/get-pip.py> 下载后执行：

```powershell
.\.venv\Scripts\python.exe get-pip.py
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Q：日志报 `database disk image is malformed`？**

说明 `data/heat.db` 损坏了。常见原因：机器人在运行时复制了数据库、只复制了 `heat.db` 没带 `-wal`/`-shm`、两个进程同时写同一个库、磁盘写满或异常断电。发布频道和 `/limit` 现在保存在 `data/settings.json`，不会再随数据库损坏一起丢。

处理：

1. 先停止机器人（Ctrl+C）；
2. 备份整个 `data` 目录；
3. 新版启动时会自动把损坏库改名为 `heat.db.corrupt-时间` 并创建新库；
4. 旧版手动改名 `heat.db`、`heat.db-wal`、`heat.db-shm` 后重启；
5. 新库是空的，需要重新执行 `/schedule channel:#频道`；如果用过 `/limit` 也要重设；
6. 损坏文件会保留，需要历史数据可以用 SQLite 恢复工具再抢救。

**Q：启动提示「无法连接或识别代理 127.0.0.1:10808」？**

说明代理没启动、端口不对，或协议不是常见的 HTTP / SOCKS5。先确认代理客户端已运行；仍不行就在 `config.yaml` 里手动指定 `proxy.scheme`（`http` 或 `socks5`）；不需要代理则设 `proxy.enabled: false`。此时退出码是 3。

**Q：双击 `start.bat` 后窗口一闪而过？**

正常启动时窗口会一直显示日志，按 `Ctrl+C` 停止，退出后 bat 会 `pause` 等待按键。如果一闪而过，通常是 Python 未安装/未加入 PATH，或 bat 被安全软件拦截；请在 cmd 里运行 `start.bat` 查看报错。

**Q：会读取聊天内容吗？**

不会。只调用 Discord 的消息列表接口统计条数、作者数、表情数和时间戳，不保存任何消息正文；SQLite 里只有帖子标题、指标和热度。

## 开发与测试

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

核心打分逻辑在 `heatbot/scoring.py`，是没有 Discord 依赖的纯函数，方便直接改公式和加测试。

## 部署到服务器

先确认你说的「服务器」是哪一种：

### 1. 只是想把机器人拉进你的 Discord 服务器

1. 打开 <https://discord.com/developers/applications> → 你的应用 → **OAuth2 → URL Generator**；
2. Scopes 勾 `bot`、`applications.commands`；Bot Permissions 勾 `View Channels`、`Read Message History`（或直接填权限整数 `66560`）；
3. 复制生成的链接，在浏览器打开，选择目标服务器 → 授权；
4. 把该服务器 ID 填到 `config.yaml` 的 `guild_id`，重启机器人，斜杠命令立即生效。

也可以直接用这个链接（把 `CLIENT_ID` 换成应用 ID）：

```text
https://discord.com/api/oauth2/authorize?client_id=CLIENT_ID&permissions=66560&scope=bot%20applications.commands
```

> 你在目标 Discord 服务器里需要有「管理服务器」权限才能邀请。

### 2. 部署到云服务器 / VPS（7×24 运行）

#### 2.1 Linux（推荐）

以下以 Ubuntu / Debian + `/opt/discord-heat-bot` 为例。

**① 上传代码**

Windows 上打包（排除本机的 `.venv`、`data`、`.env`）：

```powershell
tar -czf bot.tar.gz --exclude=.venv --exclude=data --exclude=.env --exclude=__pycache__ discord-heat-bot
scp bot.tar.gz user@服务器IP:/tmp/
```

Linux / macOS 也可以用 rsync：

```bash
rsync -av --exclude .venv --exclude data --exclude .env discord-heat-bot/ user@服务器IP:/tmp/discord-heat-bot/
```

登录服务器后：

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip
sudo mkdir -p /opt/discord-heat-bot
sudo tar -xzf /tmp/bot.tar.gz -C /opt/discord-heat-bot --strip-components=1
# 如果是 rsync 上传的，改用：
# sudo rsync -a /tmp/discord-heat-bot/ /opt/discord-heat-bot/
sudo useradd --system --create-home --shell /usr/sbin/nologin discordbot 2>/dev/null || true
sudo chown -R discordbot:discordbot /opt/discord-heat-bot
```

**② 安装依赖**

```bash
sudo -u discordbot /usr/bin/python3 -m venv /opt/discord-heat-bot/.venv
sudo -u discordbot /opt/discord-heat-bot/.venv/bin/pip install -r /opt/discord-heat-bot/requirements.txt
# 可选：图表功能
sudo -u discordbot /opt/discord-heat-bot/.venv/bin/pip install -r /opt/discord-heat-bot/requirements-charts.txt
```

**③ 配置**

```bash
sudo -u discordbot cp /opt/discord-heat-bot/.env.example /opt/discord-heat-bot/.env
sudo nano /opt/discord-heat-bot/.env          # 填 DISCORD_TOKEN
sudo nano /opt/discord-heat-bot/config.yaml   # 填 guild_id；按需改 proxy
sudo chown discordbot:discordbot /opt/discord-heat-bot/.env /opt/discord-heat-bot/config.yaml
sudo chmod 600 /opt/discord-heat-bot/.env
```

**④ 代理（重点）**

`config.yaml` 里的 `127.0.0.1:10808` 指的是**服务器自己的** 10808，不是你本机电脑上的代理。

- 服务器能直连 Discord（海外机）：把 `proxy.enabled` 改成 `false`；
- 服务器在国内：在服务器上跑代理客户端，监听 `127.0.0.1:10808`；
- 或者从你电脑开 SSH 反向隧道，把本机代理借给服务器：

  ```bash
  ssh -R 10808:127.0.0.1:10808 user@服务器IP
  ```

  保持这个 SSH 连接（长期可用 `autossh` 或 systemd 守护），服务器上的 `127.0.0.1:10808` 就会转发到你电脑的 10808。

**⑤ 先手动试跑**

```bash
sudo -u discordbot bash -c 'cd /opt/discord-heat-bot && .venv/bin/python run.py --check'
sudo -u discordbot bash -c 'cd /opt/discord-heat-bot && .venv/bin/python run.py'
```

看到 `已登录为 ...` 即成功，按 `Ctrl+C` 停止。

**⑥ 用 systemd 常驻**

仓库里已提供 [deploy/discord-heat-bot.service](deploy/discord-heat-bot.service)：

```bash
sudo cp /opt/discord-heat-bot/deploy/discord-heat-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now discord-heat-bot
sudo systemctl status discord-heat-bot --no-pager
sudo journalctl -u discord-heat-bot -f
```

如果你不想用 `discordbot` 用户，改服务文件里的 `User` / `Group` 和路径即可。

**⑦ 以后更新**

```bash
sudo systemctl stop discord-heat-bot
# 重新上传代码，保留 .env、config.yaml、data/
sudo -u discordbot /opt/discord-heat-bot/.venv/bin/pip install -r /opt/discord-heat-bot/requirements.txt
sudo systemctl start discord-heat-bot
```

#### 2.2 Windows Server

1. 把项目放到例如 `C:\discord-heat-bot`，双击 `start.bat` 完成首次安装并确认能启动；
2. 打开「任务计划程序」→ 创建任务：
   - 触发器：启动时
   - 操作：启动程序 `C:\discord-heat-bot\.venv\Scripts\python.exe`
   - 参数：`run.py`
   - 起始于：`C:\discord-heat-bot`
   - 勾选「不管用户是否登录都要运行」
3. **不要**直接用 `start.bat` 做开机启动：它末尾有 `pause`，无人值守时会一直卡住。

也可以用 [NSSM](https://nssm.cc/) 把 `python.exe run.py` 注册成 Windows 服务。

#### 2.3 注意事项

- 机器人只需要**出站**连接，不需要在防火墙开放入站端口；
- `.env` 含 Token，权限设为 `600`，不要提交到 Git；
- SQLite 只允许一个进程写：同一台机器只跑一个实例；多实例请给每个实例配置不同的 `database`；
- 备份趋势数据需要备份整个 `data/` 目录，至少包含 `heat.db`、`settings.json` 和 `daily_carry.json`。

## 隐私政策

完整隐私政策：[PRIVACY.md](PRIVACY.md)

也可以在 Discord 里执行 `/隐私政策` 查看。

- [GitHub 仓库](https://github.com/Achenyan/discord-heat-bot)
- [隐私政策链接](https://github.com/Achenyan/discord-heat-bot/blob/main/PRIVACY.md)

## 许可证

本项目使用 **GNU General Public License v3.0 or later**（GPL-3.0-or-later）。

完整许可证文本见 [LICENSE](LICENSE)，版权声明见 [NOTICE](NOTICE)。

```text
Discord Heat Bot
Copyright (C) 2026 Achenyan

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.
```

