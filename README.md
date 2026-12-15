# x-cli：用自己的浏览器管理 X 账号的命令行工具

不用 X 官方 API（现在按量收费），直接复用你在本机 Chrome 里登录的 X。
数据都存在本地，默认读缓存、秒出结果；只有需要时才打开浏览器去抓。

适合：个人号做增长、看数据、批量清理、给视频做外语版。
输出短、对齐成表格，也适合交给 Claude / ChatGPT 这类 AI 读：比把整页网页或大 JSON 丢给它省很多 token。

> ⚠️ **先看[免责声明](#免责声明)。** 用浏览器自动化操作 X 可能违反 X 的服务条款，账号被限流或封禁的风险由你自己承担。

## 命令一览

| 命令 | 做什么 | 开浏览器？ |
|---|---|---|
| `x-login` | 弹出 Chrome，你自己手动登录 X（工具不碰密码和验证码） | 是 |
| `x-ls stats` | 粉丝、关注、差距，今天涨了多少，主动关注的回关率 | 否 |
| `x-ls following` | 关注名单：谁回关了、关注了几天、来源、是否蓝V；`--not-back --older 48` 找关注超过 48 小时还没回关的（最早关注的排前面），`--verified` / `--unverified` 只看蓝V / 非蓝V，`--handles` 只输出账号名 | `--live` 时 |
| `x-ls followers` | 粉丝名单；`--not-followed` 看你没关注的 | `--live` 时 |
| `x-ls posts` | 自己的帖子和评论数据：浏览、赞、回复、帖龄；支持 `--today --grep --sort views` | 否 |
| `x-ls drafts` | 待发的评论草稿 | 否 |
| `x-ls search "词"` | 搜 X，按赞排序；`--top` 热门，`--min-likes 100` | 是 |
| `x-ls thread 链接` | 一条帖子底下谁回了、各自的浏览/赞（看发出去的帖子有没有人接） | 是 |
| `x-snap` | 抓一次快照：帖子数据 + 粉丝数（建议每 2 小时跑一次） | 是 |
| `x-post` | 发帖、回复、引用、发串（`--thread file.md`）、带视频、发草稿；`--delete 链接` 删自己的帖子（先核对作者，会问确认） | 是 |
| `x-who @someone` | 看一个账号会不会回关：关注粉丝比、简介、最近有没有发帖 | 是 |
| `x-prune` | 批量删没人看的旧评论（默认只列出来，加 `--yes` 才删） | 是 |
| `x-trend` | 中国热榜：抖音、头条、B 站 | 否 |
| `x-dub` | 视频换语言：免费 AI 配音 + 新字幕 + 遮掉原硬字幕 | 否 |

所有列表命令都支持 `-n 条数`、`-l`（多显示几列）、`--json`。

```
$ x-ls stats
粉丝 332  关注 411  差距 +79  粉丝/关注 0.81   （12-02 07:50）
今天 +18（12-01 收在 314）   12-01 全天 +122
主动关注回关率 45/93 = 48%（粉丝名单越新越准）

$ x-ls posts --sort views -n 3
时间         类型  浏览  赞  回复  帖龄h  正文
11-30 19:46  评论  1061   2     1     36  北京の城壁はその後、1950年代から60年…
11-29 13:25  评论   925   1     1     66  确实有点意思
11-29 17:04  评论   716   1     1     63  有这种可能性

$ x-ls search "abliterated" --top -n 3
作者                赞    浏览  帖龄h  正文
@abliteration_ai  3094  451800    945  Now live: abliterated-model-large-flash …
@alanzabihi        162   12974     15  what if i told you that ablitirated mode…
@Blackfrost_AI      38    1319      5  The good news: Shout out to hosting prov…
```

## 安装

需要：macOS 或 Linux、Python 3.10+、Google Chrome。用 `x-dub` 还要装 ffmpeg。

```bash
git clone https://github.com/bunnyf/x-cli && cd x-cli
pip install -e .            # 要用 x-dub：pip install -e '.[dub]'
x-login                     # 弹出窗口，手动登录一次
x-snap && x-ls stats
```

数据目录默认是 `~/.x-cli`，可以用环境变量 `XCLI_HOME` 改。
里面的 `.x-profile/` 是你的登录状态（相当于密码），**不要上传、不要分享**。

## 定时跑（可选）

```cron
15 */2 * * *  XCLI_HOME=~/.x-cli /path/to/x-snap >> ~/.x-cli/snap.log 2>&1
```

所有命令共用一把锁：同一时间只有一个命令在用浏览器，定时任务和手动命令不会打架。

## 让 AI 帮你搭一整套

自动关注、回关清理、热点草稿、每日评估这些**没有放进仓库**。它们最容易触发 X 的风控，不适合公开成现成工具。
[PROMPTS.md](PROMPTS.md) 里有给 AI（Claude Code、Cursor 等）的构建提示词，你可以照着让 AI 帮你写一套自己的，风险自负。

## 技术支持

- 有问题或建议：开 [Issue](https://github.com/bunnyf/x-cli/issues)
- 在 X 上找我：[@bunnyf2](https://x.com/bunnyf2)（互关）

## 免责声明

- 这是非官方工具，跟 X Corp. 没有任何关系。
- 它用浏览器自动化操作你自己的账号。X 的服务条款和自动化规则限制未经许可的抓取和自动操作。**用这个工具，以及按 PROMPTS.md 搭出来的任何东西，导致的限流、封号或其他后果，都由使用者自己承担。**
- 建议：低频使用，别批量 @ 人，别自动评论别人的帖子。发出去的每条评论都先自己看一遍。
- 代码按 MIT 许可证原样提供，不做任何保证。

---

**English (short):** Unofficial command-line tools for managing your own X account. They drive *your own* logged-in Chrome profile, so no paid API is needed. Read-only `x-ls` (stats / following / followers / posts / drafts / search) works from a local cache and prints compact tables that are cheap to feed to an LLM. Also included: `x-post`, `x-snap`, `x-who`, `x-prune`, `x-trend` and `x-dub` (AI dubbing + subtitle replacement for videos). Browser automation may violate X's Terms. **Use at your own risk.** MIT licensed.
