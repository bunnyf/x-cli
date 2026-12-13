"""公共部分：配置、浏览器、锁、抓取。

所有数据放在 XCLI_HOME（默认 ~/.x-cli）：
  .x-profile/              Chrome 独立配置目录（登录状态在这里，千万别上传）
  .run.lock                同一时间只允许一个命令开浏览器
  posts_stats.json         x-snap 写：自己帖子/评论的浏览快照
  account_log.jsonl        x-snap 写：粉丝/关注数，每次一行
  following_snapshot.json  x-ls following --live 写
  followers_snapshot.json  x-ls followers --live 写
  grow_log.json            （可选）你自己的「主动关注」记录：{handle: {followed_at, source, followers}}
  drafts/*.json            （可选）评论草稿：{"items": [{n, kind, url, text, why, posted_at}]}
"""
import contextlib
import fcntl
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HOME = Path(os.environ.get("XCLI_HOME", Path.home() / ".x-cli")).expanduser()
PROFILE = HOME / ".x-profile"


def path(name):
    return HOME / name


def jload(name, default):
    p = path(name)
    return json.loads(p.read_text()) if p.exists() else default


def jsave(name, data):
    HOME.mkdir(parents=True, exist_ok=True)
    path(name).write_text(json.dumps(data, ensure_ascii=False, indent=1))


def log(msg):
    print(f"{datetime.now():%H:%M:%S} {msg}", file=sys.stderr, flush=True)


def die(msg, code=1):
    print(msg, file=sys.stderr)
    sys.exit(code)


def parse_count(text):
    """'1,584' / '3.7万' / '1.2亿' / '12.3K' / '1.2M' → int"""
    if not text:
        return None
    t = text.replace(",", "").replace(" ", "")
    m = re.match(r"([\d.]+)(万|亿|K|M|B)?", t, re.I)
    if not m:
        return None
    mult = {"万": 1e4, "亿": 1e8, "k": 1e3, "m": 1e6, "b": 1e9}.get((m.group(2) or "").lower(), 1)
    return int(float(m.group(1)) * mult)


def ago_h(iso):
    """ISO 时间 → 距今多少小时"""
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.astimezone()
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600


def nap(a=3, b=8):
    time.sleep(random.uniform(a, b))


@contextlib.contextmanager
def run_lock(wait_s=900):
    """所有命令共用一个浏览器配置目录，同一时间只能有一个在用"""
    HOME.mkdir(parents=True, exist_ok=True)
    f = open(path(".run.lock"), "w")
    t0 = time.time()
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.time() - t0 > wait_s:
                die("浏览器被另一个任务占用，稍后再试")
            time.sleep(10)
    try:
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)


@contextlib.contextmanager
def browser(need_login=True):
    """with browser() as (page, me): ...   用本机 Google Chrome + 独立配置目录，有界面运行"""
    from playwright.sync_api import sync_playwright
    with run_lock(), sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(PROFILE), headless=False, channel="chrome",
            viewport={"width": 1280, "height": 900}, locale="zh-CN")
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        me = my_handle(page) if need_login else None
        if need_login and not me:
            ctx.close()
            die("没登录：先跑 x-login")
        try:
            yield page, me
        finally:
            ctx.close()


# 12-13：X 改了侧栏，AppTabBar_Profile_Link 有时找不到。几种办法依次试：旧链接 → 侧栏「个人资料/Profile」→ 左下角账号按钮里的 @handle
HANDLE_JS = """() => {
  const a = document.querySelector('a[data-testid="AppTabBar_Profile_Link"]')
         || document.querySelector('nav a[aria-label="个人资料"], nav a[aria-label="Profile"]');
  if (a && a.getAttribute('href')) return a.getAttribute('href').replace(/^\\/+|\\/+$/g, '');
  const b = document.querySelector('[data-testid="SideNav_AccountSwitcher_Button"]');
  const m = b && b.innerText.match(/@([A-Za-z0-9_]{1,15})/);
  return m ? m[1] : null;
}"""


def handle_on(page):
    try:
        return page.evaluate(HANDLE_JS)
    except Exception:
        return None


def my_handle(page):
    dom.goto(page, "https://x.com/home")
    for _ in range(20):
        h = handle_on(page)
        if h:
            return h
        page.wait_for_timeout(1000)
    return None


# ---------- 帖子 ----------
# 12-13：X 换了新界面，页面结构都放在 dom.py

from . import dom  # noqa: E402

_stats = dom.stats


def scrape(page, url, scrolls=2):
    """打开时间线/搜索页，往下翻 scrolls 次，返回帖子列表"""
    if not dom.goto(page, url, dom.TWEET_SEL):
        return []
    got = {}
    for _ in range(scrolls + 1):
        for t in dom.tweets(page):
            got.setdefault(t["url"], t).update(t)
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(1500)
    return list(got.values())


def status_id(url):
    m = re.search(r"/status/(\d+)", url or "")
    return m.group(1) if m else None


# ---------- 用户 ----------

def user_list(page, url, max_s=240):
    """关注/粉丝列表页 → [{handle, followsYou, verified, following}]，一直翻到底（最多 max_s 秒）"""
    if not dom.goto(page, url, dom.CELL_SEL):
        return []
    return dom.user_list(page, max_s)


def profile(page, handle):
    """打开主页，返回 dict（打不开返回 None）"""
    dom.goto(page, f"https://x.com/{handle}", dom.PROFILE_SEL, timeout=15000)
    page.wait_for_timeout(1500)
    p = dom.profile(page, handle)
    if not p:
        return None
    m = re.search(r"([\d.,]+\s*[万亿KMB]?)\s*(帖子|posts)", p["postsText"], re.I)
    p["posts"] = parse_count(m.group(1)) if m else None
    p["followers"], p["following"] = parse_count(p["followers"]), parse_count(p["following"])
    return p


# ---------- 输出 ----------

def width(s):
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def cut(s, w):
    """按显示宽度截断（中文算 2）"""
    s = re.sub(r"\s+", " ", str(s)).strip()
    out, n = "", 0
    for c in s:
        n += 2 if ord(c) > 0x2E80 else 1
        if n > w:
            return out + "…"
        out += c
    return out


def table(rows, heads, aligns=None):
    """rows: list of tuples → 对齐的纯文本表（像 ls -l）"""
    rows = [[("" if v is None else str(v)) for v in r] for r in rows]
    ws = [max([width(h)] + [width(r[i]) for r in rows]) for i, h in enumerate(heads)]
    aligns = aligns or ["<"] * len(heads)
    pad = lambda s, w, a: (" " * (w - width(s)) + s) if a == ">" else (s + " " * (w - width(s)))
    lines = ["  ".join(pad(h, ws[i], aligns[i]) for i, h in enumerate(heads)).rstrip()]
    lines += ["  ".join(pad(r[i], ws[i], aligns[i]) for i in range(len(heads))).rstrip() for r in rows]
    print("\n".join(lines))


def emit(rows, heads, as_json, aligns=None, keys=None):
    if as_json:
        keys = keys or heads
        print(json.dumps([dict(zip(keys, r)) for r in rows], ensure_ascii=False, indent=1))
    else:
        table(rows, heads, aligns)
