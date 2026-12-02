"""x-post：发帖 / 回复 / 引用 / 发串 / 发草稿。发完打印新帖链接。

  x-post "正文"                          发一条
  x-post "正文" --media video.mp4        带图片或视频（长视频会等上传完）
  x-post "评论" --reply <帖子链接>        回复
  x-post "看法" --quote <帖子链接>        引用
  x-post --thread thread.md              发一串：主帖 + 自回复，段落之间用一行 --- 分隔
  x-post --draft 12011245 2 3            发 drafts/12011245.json 里的第 2、3 条
  加 --dry-run 只打印不发。
"""
import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from . import core


def first_article(page, url):
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector('article[data-testid="tweet"]', timeout=20000)
    page.wait_for_timeout(1500)
    return page.locator('article[data-testid="tweet"]').first


def type_and_send(page, text, media=None):
    page.wait_for_timeout(1500)
    # 有弹窗时只在弹窗里找；详情页底部还有一个被遮罩挡住的回复框
    scope = page.locator('[role="dialog"]').last if page.locator('[role="dialog"]').count() else page
    box = scope.locator('[data-testid="tweetTextarea_0"]').first
    box.wait_for(timeout=10000)
    box.click()
    page.keyboard.insert_text(text)
    page.wait_for_timeout(800)
    if media:
        scope.locator('input[data-testid="fileInput"]').first.set_input_files(media)
        btn = scope.locator('[data-testid="tweetButton"]').first
        name = Path(media).name
        for _ in range(240):   # 不能看 progressbar：字数圈也是 progressbar
            page.wait_for_timeout(5000)
            body = scope.inner_text() if scope is not page else page.inner_text("body")
            ready = re.search(re.escape(name) + r"\s*[:：]\s*(就绪|Ready|Uploaded)", body) or not re.search(r"\.(mp4|mov)$", name, re.I)
            busy = re.search(r"上传中|正在上传|处理中|Uploading|Processing", body)
            if btn.is_enabled() and ready and not busy:
                break
        else:
            raise TimeoutError("媒体上传 20 分钟没完成")
        page.wait_for_timeout(3000)
    page.keyboard.type(" ")   # 末尾是 #话题 / @人 时收起联想列表（X 会去掉末尾空格）
    page.wait_for_timeout(800)
    try:
        scope.locator('[data-testid="tweetButton"]').first.click(timeout=10000)
    except Exception:
        page.keyboard.press("Meta+Enter")
    page.wait_for_selector('[data-testid="toast"]', timeout=15000)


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
        first_article(page, url).locator('[data-testid="reply"]').click()
        type_and_send(page, text, media)
    elif kind == "quote":
        first_article(page, url).locator('[data-testid="retweet"]').click()
        page.locator('[role="menuitem"]').filter(has_text=re.compile("引用|Quote")).first.click()
        type_and_send(page, text, media)
    elif kind == "repost":
        first_article(page, url).locator('[data-testid="retweet"]').click()
        page.click('[data-testid="retweetConfirm"]')
        page.wait_for_selector('[data-testid="toast"]', timeout=15000)
        return url
    else:
        page.goto("https://x.com/compose/post", wait_until="domcontentloaded")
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


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-post", description="发帖/回复/引用/发串/发草稿",
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("text", nargs="?")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--reply", metavar="URL")
    g.add_argument("--quote", metavar="URL")
    g.add_argument("--thread", metavar="FILE")
    g.add_argument("--draft", nargs="+", metavar=("RUN", "N"))
    ap.add_argument("--media")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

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
