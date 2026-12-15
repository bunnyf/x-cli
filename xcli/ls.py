"""x-ls：只读查看账号数据。默认读本地数据（秒出、不开浏览器），--live 才去 X 上抓。

  x-ls stats [-l]                     粉丝/关注/差距、今天涨了多少；-l 按天明细
  x-ls following [--not-back] [--older 48] [--source 粉丝圈] [--verified|--unverified] [--handles]
  x-ls followers [--not-followed]
  x-ls posts [--today|--since 24] [--type reply] [--grep 关键词] [--sort views]
  x-ls drafts [--hours 12] [--all]    待发的评论草稿
  x-ls search "关键词" [--top] [--min-likes 100]   （开浏览器）
  x-ls thread <帖子链接> [--scrolls 3]  一条帖子和底下的回复：谁回了、各自的数据（开浏览器）
通用：-n 条数（默认 15，0=全部）  -l 多显示几列  --json 输出 JSON
"""
import argparse
import json
from collections import OrderedDict
from datetime import datetime, timezone
from urllib.parse import quote

from . import core
from .core import cut, emit, jload, ago_h


def local(iso, fmt="%m-%d %H:%M"):
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (t.astimezone() if t.tzinfo else t).strftime(fmt)


def accounts():
    p = core.path("account_log.jsonl")
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    return [r for r in rows if r.get("followers") is not None and r.get("following") is not None]   # 跳过没读到数的记录


def per_day(accs):
    days = OrderedDict()
    for a in accs:
        days[local(a["at"], "%Y-%m-%d")] = a   # 每天最后一次
    return days


def followback(grow, followers, snap_t, min_h=24):
    """主动关注的回关率，按关注日期。只算抓粉丝名单时已经关注满 min_h 小时的人：
    刚关注的人还没来得及回关，名单里也不会有，算进去会把回关率拉低。
    返回 ({日期: (人数, 已回关)}, 没计入的人数)"""
    fset = {(h["handle"] if isinstance(h, dict) else h).lower() for h in followers}
    by, young = OrderedDict(), 0
    for h, g in sorted(grow.items(), key=lambda kv: kv[1]["followed_at"]):
        if (snap_t - datetime.fromisoformat(g["followed_at"])).total_seconds() < min_h * 3600:
            young += 1
            continue
        d = g["followed_at"][:10]
        n, k = by.get(d, (0, 0))
        by[d] = (n + 1, k + (h.lower() in fset))
    return by, young


def cmd_stats(a):
    accs = accounts()
    if not accs:
        core.die("没有数据：先跑 x-snap")
    days = per_day(accs)
    last = accs[-1]
    keys = list(days)
    if a.json:
        print(json.dumps({"now": last, "days": days}, ensure_ascii=False, indent=1))
        return
    gap = last["following"] - last["followers"]
    print(f"粉丝 {last['followers']}  关注 {last['following']}  差距 {gap:+d}  "
          f"粉丝/关注 {last['followers'] / max(last['following'], 1):.2f}   （{local(last['at'])}）")
    today = local(last["at"], "%Y-%m-%d")
    prev = [d for d in keys if d < today]
    if prev:
        y = days[prev[-1]]
        msg = f"今天 {last['followers'] - y['followers']:+d}（{prev[-1][5:]} 收在 {y['followers']}）"
        if len(prev) > 1:
            msg += f"   {prev[-1][5:]} 全天 {y['followers'] - days[prev[-2]]['followers']:+d}"
        print(msg)
    grow, fol = jload("grow_log.json", {}), jload("followers_snapshot.json", [])
    if grow and fol:
        snap_t = datetime.fromtimestamp(core.path("followers_snapshot.json").stat().st_mtime)
        fb, young = followback(grow, fol, snap_t)
        n, k = sum(v[0] for v in fb.values()), sum(v[1] for v in fb.values())
        print(f"主动关注回关率 {k}/{n} = {k / max(n, 1):.0%}（只算关注满 24 小时的；粉丝名单 {snap_t:%m-%d %H:%M}"
              + (f"，另有 {young} 人关注不满 24 小时没计入" if young else "") + "）")
    if a.long:
        print()
        rows, prevf = [], None
        for d, x in days.items():
            rows.append((d, x["followers"], "" if prevf is None else f"{x['followers'] - prevf:+d}",
                         x["following"], x["following"] - x["followers"]))
            prevf = x["followers"]
        core.table(rows, ["日期", "粉丝", "净增", "关注", "差距"], ["<", ">", ">", ">", ">"])
        if grow and fol:
            print()
            core.table([(d, n, k, f"{k / n:.0%}") for d, (n, k) in fb.items()],
                       ["关注日期", "主动关注", "已回关", "回关率"], ["<", ">", ">", ">"])


def limit(rows, n):
    return rows if n == 0 else rows[:n]


def cmd_following(a):
    if a.live:
        with core.browser() as (page, me):
            core.jsave("following_snapshot.json", core.user_list(page, f"https://x.com/{me}/following"))
            core.jsave("following_snapshot_at.json", {"at": datetime.now().strftime("%m-%d %H:%M")})
    snap = jload("following_snapshot.json", [])
    if not snap:
        core.die("没有数据：加 --live 抓一次")
    # 第一次在关注名单里看到某人的时间：手动关注的人没有 grow_log，用它算「关注了多久」
    seen = jload("following_seen.json", {})
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    changed = False
    for u in snap:
        if u["handle"].lower() not in seen:
            seen[u["handle"].lower()] = now
            changed = True
    if changed:
        core.jsave("following_seen.json", seen)
    grow = {k.lower(): v for k, v in jload("grow_log.json", {}).items()}
    rows = []
    for u in snap:
        h = u["handle"].lower()
        g = grow.get(h, {})
        since = g.get("followed_at") or seen.get(h)
        age = ago_h(since) if since else None
        if a.not_back and u["followsYou"]:
            continue
        if a.back and not u["followsYou"]:
            continue
        if a.verified and not u.get("verified"):
            continue
        if a.unverified and u.get("verified"):
            continue
        if a.older and (age is None or age < a.older):
            continue
        if a.source and a.source not in g.get("source", ""):
            continue
        rows.append(("@" + u["handle"], "✓" if u.get("verified") else "", "✓" if u["followsYou"] else "·",
                     f"{age / 24:.1f}" if age is not None else "", g.get("source", "手动/未知"),
                     g.get("followers", "")))
    # 没回关的按「关注得最早」排在前面（最该处理的先看到）；其余按关注天数从近到远
    rows.sort(key=lambda r: -(float(r[3]) if r[3] else 0) if a.not_back else (float(r[3]) if r[3] else 1e9))
    if a.handles:
        print("\n".join(r[0][1:] for r in limit(rows, a.n)))
        return
    back = sum(r[2] == "✓" for r in rows)
    if not a.json:
        tag = "没回关" if a.not_back else "人"
        print(f"{len(rows)} {tag}" + ("" if a.not_back else f"，回关 {back}（{back / max(len(rows), 1):.0%}）")
              + f"   名单抓于 {jload('following_snapshot_at.json', {}).get('at', '上次 --live')}")
    emit(limit(rows, a.n), ["账号", "蓝V", "回关", "关注天数", "来源", "粉丝"], a.json, ["<", "<", "<", ">", "<", ">"],
         ["handle", "verified", "follows_you", "days", "source", "followers"])


def cmd_followers(a):
    if a.live:
        with core.browser() as (page, me):
            core.jsave("followers_snapshot.json",
                       [u["handle"] for u in core.user_list(page, f"https://x.com/{me}/followers")])
    fol = jload("followers_snapshot.json", [])
    if not fol:
        core.die("没有数据：加 --live 抓一次")
    following = {u["handle"].lower() for u in jload("following_snapshot.json", [])}
    rows = [("@" + h, "✓" if h.lower() in following else "·") for h in fol]
    if a.not_followed:
        rows = [r for r in rows if r[1] == "·"]
    if not a.json:
        print(f"{len(rows)} 人，其中我也关注的 {sum(r[1] == '✓' for r in rows)}")
    emit(limit(rows, a.n), ["账号", "我关注了"], a.json, keys=["handle", "i_follow"])


def cmd_posts(a):
    db = jload("posts_stats.json", {})
    if not db:
        core.die("没有数据：先跑 x-snap")
    rows = []
    for r in db.values():
        s = r["snaps"][-1] if r.get("snaps") else {}
        age = ago_h(r["time"])
        if a.today and local(r["time"], "%Y-%m-%d") != datetime.now().strftime("%Y-%m-%d"):
            continue
        if a.since and age > a.since:
            continue
        if a.type and r.get("type") != a.type:
            continue
        if a.grep and a.grep.lower() not in r.get("text", "").lower():
            continue
        rows.append(dict(time=r["time"], type=r.get("type", ""), cat=r.get("cat", ""), views=s.get("views") or 0,
                         likes=s.get("likes") or 0, replies=s.get("replies") or 0, age=age,
                         text=r.get("text", ""), url=r.get("url", "")))
    key = {"views": "views", "likes": "likes", "time": "time", "replies": "replies"}[a.sort]
    rows.sort(key=lambda x: x[key], reverse=True)
    rows = limit(rows, a.n)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    heads = ["时间", "类型", "浏览", "赞", "回复", "帖龄h", "正文"] + (["类别", "链接"] if a.long else [])
    out = [(local(x["time"]), "评论" if x["type"] == "reply" else "帖子", x["views"], x["likes"], x["replies"],
            f"{x['age']:.0f}", cut(x["text"], 44 if a.long else 36)) + ((x["cat"], x["url"]) if a.long else ())
           for x in rows]
    core.table(out, heads, ["<", "<", ">", ">", ">", ">", "<", "<", "<"])


def cmd_drafts(a):
    d = core.path("drafts")
    if not d.exists():
        core.die("没有 drafts 目录")
    cut_id = datetime.fromtimestamp(datetime.now().timestamp() - a.hours * 3600).strftime("%m%d%H%M")
    rows = []
    for f in sorted(d.glob("*.json")):
        if f.stem[:1].isdigit() and f.stem < cut_id and not a.all:
            continue
        for it in json.loads(f.read_text()).get("items", []):
            if it.get("skip") or (it.get("posted_at") and not a.all):
                continue
            if not a.all and it.get("kind") != "reply":
                continue
            rows.append((f"{f.stem} {it['n']}", it.get("kind", ""), "已发" if it.get("posted_at") else "待发",
                         it.get("url", ""), it.get("text", ""), it.get("why", "")))
    if a.json:
        print(json.dumps([dict(zip(["id", "kind", "state", "url", "text", "why"], r)) for r in rows],
                         ensure_ascii=False, indent=1))
        return
    if not rows:
        print("暂无待发评论")
        return
    for r in limit(rows, a.n):
        print(f"[{r[0]}] {r[1]} {r[2]} {r[3]}\n    {r[4]}" + (f"\n    理由：{r[5]}" if a.long and r[5] else ""))


def cmd_search(a):
    q = a.query + (f" min_faves:{a.min_likes}" if a.min_likes else "")
    url = f"https://x.com/search?q={quote(q)}&src=typed_query" + ("" if a.top else "&f=live")
    with core.browser() as (page, me):
        ts = core.scrape(page, url, scrolls=a.scrolls)
    ts.sort(key=lambda t: t["likes"], reverse=True)
    ts = limit(ts, a.n)
    if a.json:
        print(json.dumps(ts, ensure_ascii=False, indent=1))
        return
    core.table([("@" + t["handle"], t["likes"], t["views"], f"{ago_h(t['time']):.0f}" if t["time"] else "",
                 ("⚠笔记 " if t["noted"] else "") + cut(t["text"], 40)) + ((t["url"],) if a.long else ())
                for t in ts], ["作者", "赞", "浏览", "帖龄h", "正文"] + (["链接"] if a.long else []),
               ["<", ">", ">", ">", "<", "<"])


def cmd_thread(a):
    sid = core.status_id(a.url)
    if not sid:
        core.die("不是帖子链接")
    with core.browser() as (page, me):
        ts = core.scrape(page, a.url.split("?")[0], scrolls=a.scrolls)
    ts = [t for t in ts if t["time"]]          # 去掉广告等没时间的
    if a.json:
        print(json.dumps(limit(ts, a.n), ensure_ascii=False, indent=1))
        return
    me = (me or "").lower()
    others = [t for t in ts if t["handle"].lower() != me]
    print(f"共 {len(ts)} 条，其中别人 {len(others)} 条（{len({t['handle'] for t in others})} 人）")
    core.table([(("▶" if core.status_id(t["url"]) == sid else "") + "@" + t["handle"], local(t["time"]),
                  t["views"], t["likes"], t["replies"], t["reposts"], cut(t["text"].replace("\n", " "), 40))
                 + ((t["url"],) if a.long else ()) for t in limit(ts, a.n)],
               ["作者", "时间", "浏览", "赞", "回复", "转", "正文"] + (["链接"] if a.long else []),
               ["<", "<", ">", ">", ">", ">", "<", "<"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-ls", description="只读查看 X 账号数据（默认读本地缓存）",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-n", type=int, default=15, help="最多显示几条，0=全部")
    common.add_argument("-l", "--long", action="store_true", help="多显示几列")
    common.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("stats", parents=[common], help="粉丝/关注/差距/今天涨粉")
    p.set_defaults(fn=cmd_stats)

    p = sub.add_parser("following", parents=[common], help="我关注的人")
    p.add_argument("--live", action="store_true", help="先去 X 抓最新名单")
    p.add_argument("--not-back", action="store_true", help="只看没回关的")
    p.add_argument("--back", action="store_true", help="只看回关了的")
    p.add_argument("--older", type=float, help="关注超过 N 小时的")
    p.add_argument("--source", help="来源包含这个词（看 grow_log.json）")
    p.add_argument("--verified", action="store_true", help="只看蓝V")
    p.add_argument("--unverified", action="store_true", help="只看非蓝V")
    p.add_argument("--handles", action="store_true", help="只输出账号名，一行一个（方便接别的命令）")
    p.set_defaults(fn=cmd_following)

    p = sub.add_parser("followers", parents=[common], help="我的粉丝")
    p.add_argument("--live", action="store_true")
    p.add_argument("--not-followed", action="store_true", help="只看我没关注的")
    p.set_defaults(fn=cmd_followers)

    p = sub.add_parser("posts", parents=[common], help="我的帖子/评论数据（来自 x-snap）")
    p.add_argument("--today", action="store_true")
    p.add_argument("--since", type=float, help="最近 N 小时内发的")
    p.add_argument("--type", choices=["post", "reply"])
    p.add_argument("--grep", help="正文包含")
    p.add_argument("--sort", default="time", choices=["time", "views", "likes", "replies"])
    p.set_defaults(fn=cmd_posts)

    p = sub.add_parser("drafts", parents=[common], help="待发的评论草稿")
    p.add_argument("--hours", type=float, default=12)
    p.add_argument("--all", action="store_true", help="包括已发的、所有类型、所有时间")
    p.set_defaults(fn=cmd_drafts)

    p = sub.add_parser("search", parents=[common], help="搜 X（开浏览器）")
    p.add_argument("query")
    p.add_argument("--top", action="store_true", help="热门排序（默认最新）")
    p.add_argument("--min-likes", type=int)
    p.add_argument("--scrolls", type=int, default=2)
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("thread", parents=[common], help="一条帖子底下的回复（开浏览器）")
    p.add_argument("url")
    p.add_argument("--scrolls", type=int, default=3)
    p.set_defaults(fn=cmd_thread)

    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
