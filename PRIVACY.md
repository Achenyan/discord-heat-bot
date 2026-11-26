# 隐私政策

**生效日期：2026-11-26**

本项目 **Discord Heat Bot**（以下简称“本机器人”）是一个 Discord 论坛帖子热度排行机器人。本政策说明本机器人处理哪些数据、为什么处理、如何保存，以及用户可以如何请求删除。

项目地址：<https://github.com/Achenyan/discord-heat-bot>

## 1. 适用范围

本政策适用于本机器人提供的斜杠命令、自动榜单、论坛帖子扫描和图片搜索功能。

本机器人只在被邀请的 Discord 服务器内运行。服务器管理员决定是否添加本机器人，以及允许它访问哪些频道。

## 2. 本机器人处理的数据

为了生成热度和榜单，本机器人可能处理：

- Discord 服务器、频道、论坛帖子的 ID；
- 帖子标题、标签、帖子链接；
- 帖子的创建时间、最后活跃时间；
- 消息数量、参与人数、表情互动数量、发言者数量等聚合统计；
- 热度分数和历史快照；
- 自动发布频道、频道限制、定时发送状态等配置；
- 用户主动使用 `/找鸡` 时提交的图片或图片 URL；
- 用户执行命令时由 Discord 提供的交互信息（例如服务器 ID、用户 ID）。

如果开启真实帖子首图功能，本机器人会通过 Discord REST 读取帖子最早的消息，提取其中第一张图片的 URL，用于在榜单 Embed 中展示。图片 URL 只做短期内存缓存，不写入数据库。

## 3. 本机器人不存储的内容

- 不保存消息正文；
- 不保存附件文件本身；
- 不保存用户上传的图片原文件；
- 不保存私信内容；
- 不建立用户画像；
- 不将数据用于训练机器学习或 AI 模型；
- 不出售、出租或向广告商共享数据。

## 4. 使用目的

数据仅用于：

- 计算帖子热度和历史趋势；
- 生成 `/heat`、`/day`、`/week`、`/moon` 榜单；
- 按服务器配置定时发布榜单；
- 处理 `/找鸡` 图片搜索请求；
- 排查错误和维持服务稳定。

## 5. 存储位置与保留期限

- 热度快照保存在运行机器人的服务器上的 `data/heat.db`；
- 运行设置保存在 `data/settings.json`；
- 日榜延续状态保存在 `data/daily_carry.json`；
- 快照默认保留 **45 天**，可通过 `retention_days` 配置；
- 首图 URL 的内存缓存最多保留 **10 分钟**；
- 配置和设置会保留到管理员修改或删除为止；
- 机器人日志由部署服务器的管理员控制。

数据不会主动上传到本项目作者的服务器。部署者应自行保护 `data/`、`.env` 和服务器文件权限。

## 6. 第三方服务

- **Discord**：提供消息、频道、附件和交互数据，受 Discord 隐私政策约束；
- **SauceNAO**：用户主动使用 `/找鸡` 时，图片会发送给 SauceNAO 进行来源搜索；
- **代理服务商**：机器人可能通过部署者配置的 HTTP/SOCKS5 代理访问 Discord 和 SauceNAO；
- **GitHub**：托管本项目源码和本隐私政策。

除上述服务外，本机器人不会主动向其他第三方发送数据。

## 7. 安全

本机器人依赖部署服务器的文件系统权限保护本地数据。部署者应限制 `data/`、`.env` 和配置文件的访问权限，并定期更新依赖。

本机器人不承诺对本地 SQLite 数据做额外加密；如需更强保护，部署者应使用磁盘加密和受控的服务器环境。

## 8. 用户权利

用户可以：

- 联系服务器管理员移除本机器人，停止后续处理；
- 请求删除热度快照、设置或其他本地数据；
- 通过 GitHub Issues 联系项目维护者：<https://github.com/Achenyan/discord-heat-bot/issues>

删除请求可能需要服务器管理员确认，因为本机器人由各服务器独立部署。

## 9. 儿童

本机器人不面向 13 岁以下儿童，也不会主动收集儿童个人信息。如果服务器面向儿童，请管理员谨慎配置频道和访问权限。

## 10. 政策变更

本政策可能随功能变化更新。更新后会修改本文件顶部的生效日期。继续使用本机器人即表示接受更新后的政策。

## 11. 联系方式

- GitHub Issues：<https://github.com/Achenyan/discord-heat-bot/issues>
- 项目地址：<https://github.com/Achenyan/discord-heat-bot>

---

## English Summary

This bot processes Discord server/channel/thread metadata and aggregated message statistics to generate forum post heat rankings. It does not store message bodies, attachment files, or uploaded image files. Image URLs used for ranking thumbnails are cached in memory for up to 10 minutes. Snapshots are stored locally in `data/heat.db` and retained for 45 days by default. Images submitted via `/找鸡` are sent to SauceNAO. Data is not sold or used for AI training. For deletion requests, contact the server administrator or open a GitHub issue.
