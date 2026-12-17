"""x-snap：抓一次自己的数据快照（开浏览器，约 1–2 分钟）。
  主页帖子 + 回复 → posts_stats.json（每条帖子一串快照：浏览/赞/转/回复随帖龄变化）
  粉丝/关注/帖子数 → account_log.jsonl
之后用 x-ls posts / x-ls stats 看。建议每 2 小时跑一次（cron/launchd）。
  x-snap [--days 7] [--scrolls 10]
"""
import argparse
import json
from datetime import datetime, timezone

from . import core, dom

MIN_GAP_H = 1.5   # 同一条帖子两次快照至少隔这么久，否则覆盖最后一次


def counts(page, me):
    p = core.profile(page, me)
    return {"posts": p["posts"], "followers": p["followers"], "following": p["following"]} if p else {}


def merge(db, tweets, now, reply_urls, parents, days):
    n_new = 0
    for t in tweets:
        k = core.status_id(t["url"])
        if not k or not t.get("time"):
            continue
        age = round(core.ago_h(t["time"]), 1)
        if age > days * 24:
            continue
        rec = db.get(k)
        if rec is None:
            n_new += 1
            typ = "reply" if t["url"] in reply_urls else "post"
            # cat/draft/why/target：和自建的统计脚本共用同一个 posts_stats.json 时字段齐全（别的程序可以再补来源）
            rec = db[k] = {"url": t["url"], "time": t["time"], "text": t["text"][:280], "type": typ,
                           "cat": f"user:{typ}", "draft": None, "why": "", "target": None, "snaps": []}
            p = parents.get(t["url"])
            if p:
                rec.update(parent=p["url"], parent_handle=p["handle"], parent_views=p["views"])
        else:   # 老版本 x-snap 建的记录补齐字段
            for key, v in (("cat", f"user:{rec.get('type', 'post')}"), ("draft", None), ("why", ""), ("target", None)):
                rec.setdefault(key, v)
        # 12-17：引用了哪条、语言、时间线上能看到的社群附注也记下（入库后不用再上网翻）
        if t.get("quoted"):
            rec["quoted"] = t["quoted"]
        if t.get("lang"):
            rec["lang"] = t["lang"]
        if t.get("noted") and not rec.get("quoted_noted"):
            rec["quoted_noted"], rec["note"] = now.astimezone().isoformat(timespec="minutes"), (t.get("note") or "")[:500]
        if t.get("views") is None:   # 没有可靠的浏览数就不记快照（12-15：列表页不再显示浏览数）
            continue
        snap = {"at": now.astimezone().isoformat(timespec="minutes"), "age_h": age,
                **{x: t[x] for x in ("views", "likes", "reposts", "replies")},
                **{x: t[x] for x in ("follows", "profile_visits") if t.get(x) is not None}}
        if rec["snaps"] and age - rec["snaps"][-1]["age_h"] < MIN_GAP_H:
            rec["snaps"][-1] = snap
        else:
            rec["snaps"].append(snap)
    return n_new


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-snap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=float, default=7, help="只跟踪 N 天内的帖子")
    ap.add_argument("--scrolls", type=int, default=10, help="回复页往下翻几屏")
    ap.add_argument("--fresh", type=int, default=40, help="分析页还没数据的新帖，最多去详情页读几条（0 = 不读）")
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    db = core.jload("posts_stats.json", {})
    with core.browser() as (page, me):
        posts = [t for t in core.scrape(page, f"https://x.com/{me}", scrolls=4)
                 if t["handle"].lower() == me.lower() and not t["repost"]]
        raw = core.scrape(page, f"https://x.com/{me}/with_replies", scrolls=a.scrolls)
        acc = {"at": now.astimezone().isoformat(timespec="minutes"), **counts(page, me)}
        # 12-15：X 把列表里的浏览数拿掉了，改从分析页「内容」读每条帖子的数据
        metrics = {}
        for kind in ("posts", "replies"):
            try:
                metrics.update(dom.content_metrics(page, kind, a.days if a.days <= 7 else 7))
            except Exception as e:
                core.log(f"读分析页逐帖数据失败（{kind}）：{e}")
        post_urls = {t["url"] for t in posts}
        parents, prev = {}, None
        for t in raw:   # 回复页里，自己的回复前面紧挨着的别人的帖子 = 被回复的原帖
            if t["handle"].lower() == me.lower() and prev and prev["handle"].lower() != me.lower():
                parents[t["url"]] = prev
            prev = t
        mine = [t for t in raw if t["handle"].lower() == me.lower() and not t["repost"]]
        oldest = min((t["time"] for t in posts if t.get("time")), default="9")
        reply_urls = {t["url"] for t in mine
                      if t["url"] in parents or (t["url"] not in post_urls and (t.get("time") or "") >= oldest)}
        seen = set()
        for t in posts + mine:
            k = core.status_id(t["url"]); seen.add(k)
            if k in metrics:
                t.update({x: metrics[k][x] for x in ("views", "likes", "replies", "reposts", "follows", "profile_visits")})
            else:
                t["views"] = None
        # 12-16：分析页里有、库里还没有的帖子也收进来（一天发 100+ 条，主页翻几屏翻不全）；有 reply_to 的是评论
        extra = []
        for k, v in metrics.items():
            if k in seen:
                continue
            url = db[k]["url"] if k in db else f"https://x.com/{me}/status/{k}"
            if v.get("reply_to"):
                reply_urls.add(url)
            extra.append({"url": url, "time": (db.get(k) or {}).get("time") or v["time"], "text": (db.get(k) or {}).get("text") or v["text"],
                          "handle": me, "repost": False,
                          **{x: v[x] for x in ("views", "likes", "replies", "reposts", "follows", "profile_visits")}})
        # 12-16：分析页要晚大半天才有数据；36 小时内还没数据的新帖去详情页读（主页帖优先，最多 --fresh 条）
        #        这次主页没翻到、库里已有的新帖也算（数据还停在几小时前）
        stale = [{"url": r["url"], "time": r["time"], "text": r.get("text") or "", "handle": me, "repost": False, "views": None}
                 for k, r in db.items() if k not in seen and k not in metrics and r.get("time") and core.ago_h(r["time"]) < 36]
        for t in stale:
            if db[core.status_id(t["url"])].get("type") == "reply":
                reply_urls.add(t["url"])
        cand = [t for t in posts + mine + stale if t.get("views") is None and t.get("time") and core.ago_h(t["time"]) < 36]
        def last_at(t):   # 库里最后一次快照的时间；从没记过的排最前
            sn = (db.get(core.status_id(t["url"])) or {}).get("snaps") or []
            return sn[-1]["at"] if sn else ""
        cand.sort(key=lambda t: (t["url"] in reply_urls, last_at(t)))   # 主页帖优先，再按「最久没更新」
        n_fresh = dom.fill_fresh(page, cand, a.fresh, core.log) if a.fresh else 0
        extra += [t for t in stale if t.get("views") is not None]
    n_new = merge(db, posts + mine + extra, now, reply_urls, parents, a.days)
    core.jsave("posts_stats.json", db)
    if acc.get("followers") is not None:   # 主页没加载出来（X 偶尔限流）时不记空行，免得后面的统计读到没有粉丝数的记录
        with core.path("account_log.jsonl").open("a") as f:
            f.write(json.dumps(acc, ensure_ascii=False) + "\n")
    else:
        print("警告：这次没读到粉丝数（主页没加载出来），没有写 account_log")
    print(f"帖子/评论 {len(posts) + len(mine)} 条（新 {n_new}，分析页补 {len(extra)}，详情页读新帖 {n_fresh}）  粉丝 {acc.get('followers')}  关注 {acc.get('following')}")


if __name__ == "__main__":
    main()
