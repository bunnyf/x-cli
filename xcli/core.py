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


def my_handle(page):
    page.goto("https://x.com/home", wait_until="domcontentloaded")
    try:
        page.wait_for_selector('a[data-testid="AppTabBar_Profile_Link"]', timeout=20000)
    except Exception:
        return None
    return page.get_attribute('a[data-testid="AppTabBar_Profile_Link"]', "href").strip("/")


# ---------- 帖子 ----------

TWEETS_JS = r"""
() => [...document.querySelectorAll('[data-testid="primaryColumn"] article[data-testid="tweet"]')].map(art => {
  const link = [...art.querySelectorAll('a[href*="/status/"]')].find(a => a.querySelector('time'));
  const user = art.querySelector('[data-testid="User-Name"]');
  const handleA = user && [...user.querySelectorAll('a[href^="/"]')].find(a => /^\/[A-Za-z0-9_]+$/.test(a.getAttribute('href')));
  const ctx = art.querySelector('[data-testid="socialContext"]')?.innerText || '';
  return {
    url: link ? 'https://x.com' + link.getAttribute('href') : null,
    handle: handleA ? handleA.getAttribute('href').slice(1) : null,
    time: art.querySelector('time')?.getAttribute('datetime') || null,
    text: art.querySelector('[data-testid="tweetText"]')?.innerText || '',
    stats: art.querySelector('[role="group"]')?.getAttribute('aria-label') || '',
    pinned: /置顶|Pinned/.test(ctx), repost: /转帖|reposted/i.test(ctx),
    noted: /读者添加了.{0,20}背景信息|背景信息由使用 X 的人撰写|Readers added context|added context they thought people might want to know/i.test(art.innerText),
  };
}).filter(t => t.url && t.handle)
"""


def _stats(s):
    """'12 条回复、34 次转帖、567 个喜欢、…、9012 次观看' → dict（中英文界面都认）"""
    out = {}
    for key, names in {"replies": "回复|repl", "reposts": "转帖|repost", "likes": "喜欢|like", "views": "观看|view"}.items():
        m = re.search(r"([\d,]+)\s*(?:条|次|个)?\s*(?:" + names + ")", s, re.I)
        out[key] = int(m.group(1).replace(",", "")) if m else 0
    return out


def scrape(page, url, scrolls=2):
    """打开时间线/搜索页，往下翻 scrolls 次，返回帖子列表"""
    page.goto(url, wait_until="domcontentloaded")
    try:
        page.wait_for_selector('article[data-testid="tweet"]', timeout=20000)
    except Exception:
        return []
    got = {}
    for _ in range(scrolls + 1):
        for t in page.evaluate(TWEETS_JS):
            got[t["url"].split("?")[0]] = t
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(1500)
    for u, t in got.items():
        t["url"] = u
        t.update(_stats(t.pop("stats")))
    return list(got.values())


def status_id(url):
    m = re.search(r"/status/(\d+)", url or "")
    return m.group(1) if m else None


# ---------- 用户 ----------

USERS_JS = r"""
async (maxMs) => {
  const acc = new Map();
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const grab = () => {
    const col = document.querySelector('[data-testid="primaryColumn"]') || document;
    col.querySelectorAll('[data-testid="UserCell"]').forEach(cell => {
      const a = [...cell.querySelectorAll('a[href^="/"]')].find(x => /^\/[A-Za-z0-9_]+$/.test(x.getAttribute('href')));
      if (!a) return;
      const handle = a.getAttribute('href').slice(1);
      acc.set(handle, {handle,
        followsYou: !!cell.querySelector('[data-testid="userFollowIndicator"]'),
        verified: !!cell.querySelector('[data-testid="icon-verified"]')});
    });
  };
  let stale = 0, last = -1;
  const t0 = Date.now();
  while (Date.now() - t0 < maxMs && stale < 6) {
    grab();
    window.scrollBy(0, window.innerHeight * 0.9);
    await sleep(1300);
    if (acc.size === last) stale++; else { stale = 0; last = acc.size; }
  }
  grab();
  return [...acc.values()];
}
"""


def user_list(page, url, max_s=240):
    """关注/粉丝列表页 → [{handle, followsYou, verified}]，一直翻到底（最多 max_s 秒）"""
    page.goto(url, wait_until="domcontentloaded")
    try:
        page.wait_for_selector('[data-testid="UserCell"]', timeout=20000)
    except Exception:
        return []
    return page.evaluate(USERS_JS, max_s * 1000)


PROFILE_JS = r"""
(h) => {
  const col = document.querySelector('[data-testid="primaryColumn"]');
  if (!col) return null;
  const txt = sel => (col.querySelector(sel)?.innerText || '').replace(/\s+/g, ' ');
  const head = [...col.querySelectorAll('h2[role="heading"]')].map(e => e.parentElement?.innerText || '').join(' ');
  const tweets = [...col.querySelectorAll('article[data-testid="tweet"]')].slice(0, 8).map(art => ({
    pinned: /置顶|Pinned/.test(art.querySelector('[data-testid="socialContext"]')?.innerText || ''),
    repost: /转帖|reposted/i.test(art.querySelector('[data-testid="socialContext"]')?.innerText || ''),
    time: art.querySelector('time')?.getAttribute('datetime') || null,
    text: art.querySelector('[data-testid="tweetText"]')?.innerText || '',
  }));
  return {
    name: txt('[data-testid="UserName"]'),
    verified: !!col.querySelector('[data-testid="UserName"] [data-testid="icon-verified"]'),
    protected: !!col.querySelector('[data-testid="UserName"] [data-testid="icon-lock"]'),
    followsYou: !!col.querySelector('[data-testid="userFollowIndicator"]'),
    youFollow: !!col.querySelector('[data-testid="placementTracking"] [data-testid$="-unfollow"]'),
    followers: txt(`a[href="/${h}/verified_followers"], a[href="/${h}/followers"]`),
    following: txt(`a[href="/${h}/following"]`),
    postsText: head,
    bio: txt('[data-testid="UserDescription"]'),
    joined: txt('[data-testid="UserJoinDate"]'),
    tweets,
  };
}
"""


def profile(page, handle):
    """打开主页，返回 dict（打不开返回 None）"""
    page.goto(f"https://x.com/{handle}", wait_until="domcontentloaded")
    try:
        page.wait_for_selector('article[data-testid="tweet"], [data-testid="emptyState"]', timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(1500)
    p = page.evaluate(PROFILE_JS, handle)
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
