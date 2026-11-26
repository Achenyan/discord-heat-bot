# 便携版使用说明

这个包可以复制到其他电脑 / 服务器运行，不需要重新写代码。

## 环境要求

- **Python 3.10+**（Windows 安装时勾选 “Add python.exe to PATH”）
- 能访问 Discord 的网络；国内环境需要本地代理
- 首次启动需要联网安装依赖

## Windows

1. 把整个文件夹解压到任意目录；建议用 `C:\DiscordHeatBot` 这类简单、可写的路径，避免中文或特殊字符路径（SQLite 更稳）；
2. 双击 `start.bat`；
3. 第一次启动会自动创建 `.venv`、安装依赖；如果没有 `.env`，会从模板生成并打开记事本；
4. 在记事本里把 `DISCORD_TOKEN=你的Token` 填好，保存并关闭记事本；
5. 再次双击 `start.bat`，看到 `已登录为 ...` 即启动成功。

## Linux / macOS

```bash
chmod +x start.sh
./start.sh
```

第一次启动会创建 `.venv` 并安装依赖；如果没有 `.env`，会生成模板并提示你填写 Token。填好后再次执行 `./start.sh`。

## 配置

- `.env`：只放 Bot Token，**不要**把这个文件发给别人；
- `config.yaml`：服务器 ID、代理、扫描范围等；不存在时 `start.bat` 会从 `config.example.yaml` 生成；
- 代理默认 `127.0.0.1:10808`，启动时会自动识别 HTTP / SOCKS5。新设备上没有代理时，把 `proxy.enabled` 改成 `false`，或者把 `proxy.port` 改成新设备的代理端口。

## 升级

发布包**不包含** `data/`、`config.yaml`、`.env`，所以可以直接覆盖升级：

1. 停止机器人；
2. 备份 `data/`、`config.yaml`、`.env`；
3. 把新包解压并选择“合并/覆盖”到旧根目录；
4. 不要删除 `data/`、`config.yaml`、`.env`；
5. 启动。

如果解压到全新目录，需要把旧的这三个用户文件复制过去。

## 数据

运行时数据在：

```text
data/
├── heat.db          # 热度快照 / 趋势历史
├── settings.json    # 发布频道、/limit、定时发送标记
└── daily_carry.json # 日榜延续热度状态
```

- 首次启动会自动创建 `data/`；
- 发布频道和 `/limit` 存在 `settings.json`，数据库损坏不会丢；
- 旧版本首次升级时会从 `heat.db` 自动迁移设置；
- 想迁移到新设备：复制整个 `data/` 目录；
- 数据库只允许一个进程写入，同一份数据不要同时开两个机器人。

## 常见问题

**双击 start.bat 后窗口闪退？**

在 cmd 里运行 `start.bat` 查看报错。常见原因是 Python 未安装 / 未加入 PATH。

**提示「无法连接或识别代理 127.0.0.1:10808」？**

新设备没有代理，或端口不同。把 `config.yaml` 里 `proxy.enabled` 设为 `false`，或改成实际代理端口。

**提示「No module named pip」？**

新版 `start.bat` 会自动执行 `ensurepip`；如果 Python 安装里没有 ensurepip，会自动下载 `get-pip.py` 兜底。旧包可以手动修复：

```bat
.venv\Scripts\python.exe -m ensurepip --upgrade
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果连 `ensurepip` 都没有：

```bat
curl -o get-pip.py https://bootstrap.pypa.io/get-pip.py
.venv\Scripts\python.exe get-pip.py
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**提示 `database disk image is malformed`？**

`data/heat.db` 损坏了。停止机器人，备份 `data` 目录：

```bat
Rename-Item data\heat.db heat.db.corrupt
Rename-Item data\heat.db-wal heat.db-wal.corrupt -ErrorAction SilentlyContinue
Rename-Item data\heat.db-shm heat.db-shm.corrupt -ErrorAction SilentlyContinue
```

然后重新启动，程序会创建新库。发布频道和 `/limit` 保存在 `data/settings.json`，不会因为重建数据库而丢失；只有 `settings.json` 也一起删除时才需要重新设置。

新版也会在启动时自动隔离损坏库。不要只复制运行中的 `heat.db`，也不要让两个进程同时写同一个库。

**提示「Bot Token 无效」？**

检查 `.env` 里的 `DISCORD_TOKEN` 是否完整复制，前后不要有空格或引号。

**命令没有立即出现？**

`config.yaml` 里的 `guild_id` 填对后重启机器人，命令会立即同步；留 0 则全局同步，最多约 1 小时。
