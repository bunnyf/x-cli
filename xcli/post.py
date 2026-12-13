"""x-post：发帖 / 回复 / 引用 / 发串 / 发草稿。发完打印新帖链接。

  x-post "正文"                          发一条
  x-post "正文" --media video.mp4        带图片或视频（长视频会等上传完）
  x-post "评论" --reply <帖子链接>        回复
  x-post "看法" --quote <帖子链接>        引用
  x-post --thread thread.md              发一串：主帖 + 自回复，段落之间用一行 --- 分隔
  x-post --draft 12011245 2 3            发 drafts/12011245.json 里的第 2、3 条
  x-post --delete <链接> [<链接>...]       删自己的帖子/评论（会先问确认；脚本里用 --yes）
  加 --dry-run 只打印不发。
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from . import core, dom


# 12-13：X 换了新界面，页面结构和发帖按钮统一在 dom.py
first_article, type_and_send = dom.first_article, dom.type_and_send


def find_own(page, me, text, replies=False):
    """在自己主页找正文开头对得上的最新一条，返回链接"""
    key = re.sub(r"\s+", "", text)[:12]
    for _ in range(2):
        for t in core.scrape(page, f"https://x.com/{me}" + ("/with_replies" if replies else ""), scrolls=1):
            if t["handle"].lower() == me.lower() and re.sub(r"\s+", "", t["text"]).startswith(key):
                return t["url"]
        page.wait_for_timeout(5000)
    return None


def send(page, me, kind, text, url=None, media=None):
    if kind == "reply":
        dom.open_reply(page, first_article(page, url))
        type_and_send(page, text, media)
    elif kind == "quote":
        dom.open_quote(page, url)
        type_and_send(page, text, media)
    elif kind == "repost":
        dom.repost(page, url)
        return url
    else:
        dom.open_compose(page)
        type_and_send(page, text, media)
    page.wait_for_timeout(6000)
    return find_own(page, me, text, replies=(kind == "reply"))


def thread(page, me, parts, media=None):
    head = send(page, me, "post", parts[0], media=media)
    core.log(f"主帖 {head}")
    prev, urls = head, [head]
    for t in parts[1:]:
        if not prev:
            raise RuntimeError("找不到上一条，串断了")
        core.nap(8, 15)
        prev = send(page, me, "reply", t, url=prev) or prev
        urls.append(prev)
        core.log(f"  自回复 {prev}")
    return urls


def delete(page, me, url):
    """删自己的一条帖子/评论。先核对作者是自己，删完重新打开确认。返回 "ok" 或原因。"""
    return dom.delete_own(page, me, url)


def forget(url):
    """删掉之后：从 posts_stats.json 去掉，草稿里标 deleted_at，记一行 deleted.jsonl"""
    sid, now = core.status_id(url), datetime.now().isoformat(timespec="seconds")
    db = core.jload("posts_stats.json", None)
    rec = db.pop(sid, None) if db else None
    if rec is not None:
        core.jsave("posts_stats.json", db)
    d = core.path("drafts")
    for f in (sorted(d.glob("*.json")) if d.exists() else []):
        try:
            data = json.loads(f.read_text())
        except Exception:
            continue
        hit = [it for it in data.get("items", []) if core.status_id(it.get("post_url") or "") == sid]
        for it in hit:
            it["deleted_at"] = now
        if hit:
            f.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    with core.path("deleted.jsonl").open("a") as f:
        f.write(json.dumps({"at": now, "url": url, "text": (rec or {}).get("text", "")}, ensure_ascii=False) + "\n")


def cmd_delete(urls, yes, dry_run):
    db = core.jload("posts_stats.json", {})
    for u in urls:
        r = db.get(core.status_id(u) or "")
        print(f"{u}\n    {core.cut(r['text'], 70) if r else '（本地没有这条的数据）'}")
    if dry_run:
        return
    if not yes:
        if not sys.stdin.isatty():
            core.die("删除不能撤销：确认后加 --yes 再跑")
        if input(f"删除这 {len(urls)} 条，不能撤销。确认？[y/N] ").strip().lower() != "y":
            return
    with core.browser() as (page, me):
        for i, u in enumerate(urls):
            r = delete(page, me, u)
            if r == "ok":
                forget(u)
            print(f"{'已删' if r == 'ok' else '没删'} {u}" + ("" if r == "ok" else f"：{r}"))
            if i < len(urls) - 1:
                core.nap(5, 12)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-post", description="发帖/回复/引用/发串/发草稿",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("text", nargs="?")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--reply", metavar="URL")
    g.add_argument("--quote", metavar="URL")
    g.add_argument("--thread", metavar="FILE")
    g.add_argument("--draft", nargs="+", metavar=("RUN", "N"))
    g.add_argument("--delete", nargs="+", metavar="URL", help="删自己的帖子/评论，不能撤销")
    ap.add_argument("--yes", action="store_true", help="--delete 时不再问确认")
    ap.add_argument("--media")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    if a.delete:
        return cmd_delete(a.delete, a.yes, a.dry_run)

    if a.thread:
        parts = [p.strip() for p in re.split(r"^\s*---\s*$", Path(a.thread).read_text(), flags=re.M) if p.strip()]
        if a.dry_run:
            for i, p in enumerate(parts):
                print(f"[{i}] {p}\n")
            return
        with core.browser() as (page, me):
            for u in thread(page, me, parts, a.media):
                print(u)
        return

    if a.draft:
        run, nums = a.draft[0], {int(x) for x in a.draft[1:]}
        f = core.path("drafts") / f"{run}.json"
        d = json.loads(f.read_text())
        todo = [it for it in d["items"] if it["n"] in nums and not it.get("posted_at")]
        for it in todo:
            print(f"[{run} {it['n']}] {it['kind']} {it.get('url') or ''}\n    {it.get('text', '')}")
        if a.dry_run or not todo:
            return
        with core.browser() as (page, me):
            for it in todo:
                kind = it["kind"] if not (it["kind"] == "post" and it.get("url")) else "quote"
                try:
                    if it.get("thread"):
                        urls = thread(page, me, [it["text"]] + it["thread"], it.get("media"))
                        it["post_url"] = urls[0]
                    else:
                        it["post_url"] = send(page, me, kind, it.get("text", ""), it.get("url"), it.get("media"))
                    it["posted_at"] = datetime.now().isoformat(timespec="seconds")
                    f.write_text(json.dumps(d, ensure_ascii=False, indent=1))
                    print(f"已发 {run} {it['n']} → {it['post_url']}")
                except Exception as e:
                    print(f"失败 {run} {it['n']}：{str(e).splitlines()[0]}")
                core.nap(5, 10)
        return

    if not a.text:
        ap.error("要发什么？给正文，或用 --thread / --draft")
    kind = "reply" if a.reply else "quote" if a.quote else "post"
    if a.dry_run:
        print(f"{kind} {a.reply or a.quote or ''}\n{a.text}")
        return
    with core.browser() as (page, me):
        print(send(page, me, kind, a.text, a.reply or a.quote, a.media) or "已发（没找到链接，去主页看）")


if __name__ == "__main__":
    main()
