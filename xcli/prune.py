"""x-prune：批量删除自己没人看的旧评论/旧帖。默认只列出来，加 --yes 才删。

  x-prune                                    7 天以前、0 赞 0 回复、浏览 <20 的评论（只列）
  x-prune --older 30 --max-views 50 --yes    30 天以前、浏览 <50，真删
  x-prune --posts                            处理主页帖子而不是评论

找候选：用 X 搜索 from:你 until:日期（评论加 filter:replies），往下翻 --scrolls 屏。
删之前再打开一次确认：是自己的、仍然 0 赞 0 回复。删过的记在 pruned.jsonl，重跑会跳过。
每删 --batch 条歇 10 分钟（别一口气删几百条）。
"""
import argparse
import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import quote

from . import core


def candidates(page, me, a, done):
    until = (datetime.now() - timedelta(days=a.older)).strftime("%Y-%m-%d")
    q = f"from:{me} until:{until}" + ("" if a.posts else " filter:replies")
    ts = core.scrape(page, f"https://x.com/search?q={quote(q)}&src=typed_query&f=live", scrolls=a.scrolls)
    return [t for t in ts if t["handle"].lower() == me.lower() and not t["likes"] and not t["replies"]
            and (t["views"] or 0) < a.max_views and t["url"] not in done]


def delete_one(page, me, url):
    sid = core.status_id(url)
    page.goto(url, wait_until="domcontentloaded")
    try:
        page.wait_for_selector('article[data-testid="tweet"]', timeout=15000)
    except Exception:
        return "打不开（可能已删）"
    page.wait_for_timeout(1500)
    art = page.locator('article[data-testid="tweet"]').filter(has=page.locator(f'a[href*="/status/{sid}"] time')).first
    if not art.count():
        return "找不到这条"
    if f"@{me}".lower() not in art.inner_text().lower():
        return "不是自己的"
    for tid in ("like", "reply"):
        n = art.locator(f'[data-testid="{tid}"]').first.inner_text().strip()
        if n and n != "0":
            return f"{tid} 有 {n}，保留"
    art.locator('[data-testid="caret"]').first.click()
    page.locator('[role="menuitem"]').filter(has_text=re.compile("^删除$|^Delete$")).first.click(timeout=8000)
    page.click('[data-testid="confirmationSheetConfirm"]', timeout=8000)
    page.wait_for_timeout(2000)
    return "ok"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-prune", description="批量删没人看的旧评论/帖子",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--older", type=float, default=7, help="几天以前的（默认 7）")
    ap.add_argument("--max-views", type=int, default=20, help="浏览少于这个数（默认 20）")
    ap.add_argument("--posts", action="store_true", help="处理帖子（默认处理评论）")
    ap.add_argument("--scrolls", type=int, default=30)
    ap.add_argument("--batch", type=int, default=60)
    ap.add_argument("--yes", action="store_true", help="真删（不加只列出来）")
    a = ap.parse_args(argv)
    log_p = core.path("pruned.jsonl")
    done = {json.loads(l)["url"] for l in log_p.open()} if log_p.exists() else set()
    with core.browser() as (page, me):
        todo = candidates(page, me, a, done)
    for t in todo[:20]:
        print(f"{t['time'][:10]}  浏览 {t['views']:>3}  {core.cut(t['text'], 50)}")
    print(f"共 {len(todo)} 条符合条件" + ("" if a.yes else "（只列出来了；确认要删加 --yes）"))
    if not a.yes:
        return
    while todo:
        batch, todo = todo[:a.batch], todo[a.batch:]
        ok = 0
        with core.browser() as (page, me):
            for t in batch:
                try:
                    r = delete_one(page, me, t["url"])
                except Exception as e:
                    r = "失败：" + str(e).splitlines()[0]
                if not r.startswith(("失败", "找不到", "不是")):
                    with log_p.open("a") as f:
                        f.write(json.dumps({"url": t["url"], "time": t["time"], "views": t["views"], "text": t["text"][:200],
                                            "result": r, "at": datetime.now().isoformat(timespec="seconds")},
                                           ensure_ascii=False) + "\n")
                ok += r == "ok"
                if r != "ok":
                    core.log(f"{t['url']} {r}")
                core.nap(3, 7)
        print(f"本批删 {ok}/{len(batch)}，剩 {len(todo)}")
        if todo:
            time.sleep(600)


if __name__ == "__main__":
    main()
