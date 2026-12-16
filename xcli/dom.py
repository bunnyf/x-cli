"""X 网页的页面结构（2026-12 新版界面）。

12-13：X 换了一套新前端，原来的 data-testid 标记几乎全没了，帖子里也没有 <time>。
这里统一按结构和无障碍标签（aria-label）读页面、找按钮，所有脚本共用这一份，界面再变只改这里。

  帖子      main article（外层 [role=article][data-href="/某人/status/ID"]；详情页里的主帖没有外层）
  时间      从帖子 ID 算（雪花 ID 的高位就是毫秒时间戳）
  正文      帖子里第一个带 lang 的 div[dir=auto]
  计数      [role=group] 的 aria-label：「38 回复、27 转帖、2013 点赞、121 书签、257113 次观看」
  用户列表  main li 里的 [role=link][data-href="/某人"]
  关注按钮  button[aria-label="关注 @某人"]；已关注时是 button[aria-label="取消关注 @某人"]（按钮上写「正在关注」）
  关注了你  @某人 后面紧跟的纯文字「关注了你」
"""
import re
import time
from pathlib import Path

VERIFIED_LABELS = ("认证账号", "Verified account", "已验证账号")
FOLLOWS_YOU = r"(关注了你|Follows you|フォローされています|ติดตามคุณ)"

# 公共的小函数，拼进各段 JS 里
_JS_LIB = r"""
const SNOW = id => { try { return new Date(Number(BigInt(id) >> 22n) + 1288834974657).toISOString(); } catch (e) { return null; } };
const VERIFIED = el => !!el && !!el.querySelector('[aria-label="认证账号"], [aria-label="Verified account"], [aria-label="已验证账号"]');
const NOTE_RE = /读者添加了.{0,20}背景信息|背景信息由使用 X 的人撰写|Readers added context|added context they thought people might want to know/i;
const STATUS_RE = /^\/([A-Za-z0-9_]{1,15})\/status\/(\d+)$/;
const readArticle = art => {
  if (art.parentElement && art.parentElement.closest('article')) return null;   // 引用帖里嵌着的那条，算在外层帖子里
  const wrap = art.closest('[role="article"][data-href]');
  let path = wrap ? wrap.getAttribute('data-href') : null;
  if (!path || !STATUS_RE.test(path)) {
    // 详情页的主帖没有外层 data-href：用它自己的「查看帖子分析」链接定位（引用卡片里没有这个链接；
    // 主帖的时间链接排在引用卡片下面，直接取第一个 /status/ 链接会拿到被引用的那条）
    const an = [...art.querySelectorAll('a[href$="/analytics"]')].map(a => a.getAttribute('href').replace(/\/analytics$/, '')).find(h => STATUS_RE.test(h));
    path = an || [...art.querySelectorAll('a[href*="/status/"]')].map(a => a.getAttribute('href')).find(h => STATUS_RE.test(h)) || null;
  }
  if (!path) return null;
  const [, handle, id] = path.match(STATUS_RE);
  const textEl = art.querySelector('div[dir="auto"][lang]');
  const group = [...art.querySelectorAll('[role="group"][aria-label]')].map(g => g.getAttribute('aria-label'))
                  .find(s => /回复|转帖|点赞|观看|repl|repost|like|view/i.test(s)) || '';
  const head = (art.innerText || '').split('\n').slice(0, 2).join(' ');
  return {
    url: 'https://x.com' + path, handle, id,
    time: SNOW(id),
    text: textEl ? textEl.innerText : '',
    lang: textEl ? textEl.getAttribute('lang') : null,
    langs: [...art.querySelectorAll('div[dir="auto"][lang]')].map(e => e.getAttribute('lang')),
    stats: group,
    pinned: /^(已置顶|置顶|Pinned)/.test(head),
    repost: /(已转帖|转帖了|reposted)/i.test(head),
    verified: [...art.querySelectorAll('[aria-label="认证账号"], [aria-label="Verified account"], [aria-label="已验证账号"]')]
                .some(b => !textEl || (b.compareDocumentPosition(textEl) & 4)),   // 正文前面的认证标志 = 作者的
    quoted: [...art.querySelectorAll('a[href*="/status/"]')].map(a => a.getAttribute('href')).filter(h => STATUS_RE.test(h) && h !== path)[0] || null,
    full: (art.innerText || '').slice(0, 1500),   // 含被引用帖的正文
    note: (() => { const t = art.innerText || ''; const i = t.search(NOTE_RE);
                   return i < 0 ? '' : t.slice(i, i + 500).split(/你觉得此信息是否有帮助|Do you find this helpful/)[0]; })(),
    noted: /读者添加了.{0,20}背景信息|背景信息由使用 X 的人撰写|Readers added context|added context they thought people might want to know/i.test(art.innerText),
  };
};
"""

TWEETS_JS = "() => {" + _JS_LIB + r"""
  const root = document.querySelector('main') || document;
  return [...root.querySelectorAll('article')].map(readArticle).filter(Boolean);
}"""

CELLS_JS = "() => {" + _JS_LIB + r"""
  const root = document.querySelector('main') || document;
  return [...root.querySelectorAll('li [role="link"][data-href]')].map(cell => {
    const m = (cell.getAttribute('data-href') || '').match(/^\/([A-Za-z0-9_]{1,15})$/);
    if (!m) return null;
    const h = m[1], lines = (cell.innerText || '').split('\n').map(s => s.trim());
    const btn = [...cell.querySelectorAll('button[aria-label]')].map(b => b.getAttribute('aria-label'));
    return {
      handle: h,
      verified: VERIFIED(cell),
      following: btn.some(l => /^(取消关注|Unfollow) @/i.test(l)),
      canFollow: btn.some(l => /^(关注|回关|Follow|Follow back) @/i.test(l)),
      followsYou: lines.some(l => /^""" + FOLLOWS_YOU + r"""$/i.test(l)),
      bio: (cell.innerText || '').slice(0, 400),
    };
  }).filter(Boolean);
}"""

USERS_SCROLL_JS = "async (maxMs) => { const cells = " + CELLS_JS + r""";
  const acc = new Map(), sleep = ms => new Promise(r => setTimeout(r, ms));
  let stale = 0, last = -1; const t0 = Date.now();
  while (Date.now() - t0 < maxMs && stale < 6) {
    cells().forEach(c => acc.set(c.handle, c));
    window.scrollBy(0, window.innerHeight * 0.9);
    await sleep(1300);
    if (acc.size === last) stale++; else { stale = 0; last = acc.size; }
  }
  cells().forEach(c => acc.set(c.handle, c));
  return [...acc.values()];
}"""

PROFILE_JS = "(h) => {" + _JS_LIB + r"""
  const main = document.querySelector('main');
  if (!main) return null;
  const lc = h.toLowerCase();
  const link = suf => [...main.querySelectorAll('a[href]')].find(a => a.getAttribute('href').toLowerCase() === '/' + lc + suf);
  const h1 = main.querySelector('h1');
  if (!h1) return null;
  const fl = link('/following');
  let head = h1;   // 个人资料头部：同时包着名字和「正在关注」链接的那一层
  while (head && fl && !head.contains(fl)) head = head.parentElement;
  head = head || main;
  const headText = head.innerText || '';
  const btns = [...main.querySelectorAll('button')].filter(b => !b.closest('article'));
  const label = b => (b.getAttribute('aria-label') || '').toLowerCase();
  const after = [...head.querySelectorAll('div[dir="auto"]')].find(d => d !== h1 && !h1.contains(d) && (h1.compareDocumentPosition(d) & 4));
  const arts = [...main.querySelectorAll('article')].map(readArticle).filter(Boolean).slice(0, 8);
  const topText = (main.innerText || '').split('\n').slice(0, 6).join(' ');
  return {
    name: h1.innerText.trim(),
    verified: VERIFIED(h1.parentElement) || VERIFIED(h1.parentElement && h1.parentElement.parentElement),
    protected: !!head.querySelector('[aria-label="受保护账号"], [aria-label="Protected account"], [aria-label*="私密"]'),
    followsYou: new RegExp('@' + h + '\\s*' + '""" + FOLLOWS_YOU + r"""', 'i').test(headText),
    youFollow: btns.some(b => ['取消关注 @', 'unfollow @', '正在关注 @', 'following @'].some(p => label(b) === p + lc)),
    canFollow: btns.some(b => ['关注 @', 'follow @', '回关 @', 'follow back @'].some(p => label(b) === p + lc)),
    hasSub: btns.some(b => /^(订阅|Subscribe|サブスクライブ|สมัครสมาชิก)$/i.test((b.innerText || '').trim())),
    followers: (link('/verified_followers') || link('/followers') || {}).innerText || '',
    following: (fl || {}).innerText || '',
    postsText: topText,
    bio: after && after.closest('a') === null ? after.innerText.replace(/\s+/g, ' ') : '',
    loc: '',
    joined: (link('/about') || {}).innerText || '',
    langs: arts.map(t => t.lang).filter(Boolean),
    tweets: arts,
  };
}"""


def goto(page, url, wait_sel=None, timeout=20000):
    """新版页面导航时常报 net::ERR_ABORTED（前端自己接管了路由），其实页面是开了的。
    这里只等到响应开始，再等 wait_sel 出现；返回 wait_sel 有没有等到（没给 wait_sel 就返回 True）"""
    for i in range(2):
        try:
            page.goto(url, wait_until="commit", timeout=30000)
            break
        except Exception as e:
            if "ERR_ABORTED" not in str(e) or i:
                if not page.url.startswith(url.split("?")[0]):
                    raise
            time.sleep(2)
    if not wait_sel:
        page.wait_for_timeout(2500)
        return True
    try:
        page.wait_for_selector(wait_sel, timeout=timeout)
        page.wait_for_timeout(1200)
        return True
    except Exception:
        return False


TWEET_SEL = "main article"
CELL_SEL = 'main li [role="link"][data-href]'
PROFILE_SEL = "main h1"


def stats(s):
    """'38 回复、27 转帖、2013 点赞、121 书签、257113 次观看' → dict（中英文都认）"""
    out = {}
    for key, names in {"replies": "回复|repl", "reposts": "转帖|repost", "likes": "点赞|喜欢|like",
                       "views": "观看|浏览|view"}.items():
        m = re.search(r"([\d,]+)\s*(?:条|次|个)?\s*(?:" + names + ")", s or "", re.I)
        out[key] = int(m.group(1).replace(",", "")) if m else 0
    return out


def tweets(page):
    """当前页面上的帖子（已把 stats 拆成 replies/reposts/likes/views）"""
    out = []
    for t in page.evaluate(TWEETS_JS):
        t.update(stats(t.pop("stats")))
        out.append(t)
    return out


def cells(page):
    return page.evaluate(CELLS_JS)


def user_list(page, max_s=240):
    return page.evaluate(USERS_SCROLL_JS, max_s * 1000)


def profile(page, handle):
    return page.evaluate(PROFILE_JS, handle)


# ---------- 按钮 ----------

def _exact(page, label, scope="main"):
    """aria-label 完全等于 label（不分大小写）的按钮，不在帖子里面"""
    loc = page.locator(f'{scope} button[aria-label]')
    for i in range(loc.count()):
        b = loc.nth(i)
        try:
            if (b.get_attribute("aria-label") or "").lower() == label.lower() and b.evaluate("e => !e.closest('article')"):
                return b
        except Exception:
            continue
    return None


def follow_button(page, handle):
    """「关注 @某人」；对方已经关注了你时按钮是「回关 @某人」/「Follow back @某人」（12-14）"""
    return (_exact(page, f"关注 @{handle}") or _exact(page, f"Follow @{handle}")
            or _exact(page, f"回关 @{handle}") or _exact(page, f"Follow back @{handle}"))


def unfollow_button(page, handle):
    """普通账号：大按钮「取消关注 @某人」（上面写「正在关注」）。
    开了订阅的账号（12-14）：大按钮是紫色「订阅」，取关在头部右上角的小图标按钮，aria-label 是「正在关注 @某人」、没有文字"""
    return (_exact(page, f"取消关注 @{handle}") or _exact(page, f"Unfollow @{handle}")
            or _exact(page, f"正在关注 @{handle}") or _exact(page, f"Following @{handle}"))


def cell_follow_button(page, handle):
    """用户列表里某一格的「关注 @某人」按钮"""
    cell = page.locator(f'main li [role="link"][data-href="/{handle}"]').first
    if not cell.count():
        return None
    for lab in (f"关注 @{handle}", f"Follow @{handle}", f"回关 @{handle}", f"Follow back @{handle}"):
        b = cell.locator(f'button[aria-label="{lab}"]').first
        if b.count():
            return b
    return None


def dialog_button(page, *texts, timeout=8000):
    """弹窗里文字完全等于 texts 之一的按钮（比如确认取关的「取消关注」、确认删除的「删除」）"""
    t0 = time.time()
    while time.time() - t0 < timeout / 1000:
        bs = page.locator('[role="dialog"] button, [role="alertdialog"] button')
        for i in range(bs.count()):
            b = bs.nth(i)
            try:
                if (b.inner_text() or "").strip() in texts:
                    return b
            except Exception:
                continue
        page.wait_for_timeout(300)
    return None


def menu_item(page, *texts, timeout=6000):
    t0 = time.time()
    while time.time() - t0 < timeout / 1000:
        items = page.locator('[role="menu"] [role="menuitem"]')
        for i in range(items.count()):
            it = items.nth(i)
            try:
                if (it.inner_text() or "").strip() in texts:
                    return it
            except Exception:
                continue
        page.wait_for_timeout(300)
    return None


def article_for(page, url):
    """页面上 url 这条帖子的 article（列表里的和详情页的主帖都能找到）"""
    path = re.sub(r"^https://(x|twitter)\.com", "", url).split("?")[0]
    a = page.locator(f'main [role="article"][data-href="{path}"] article').first
    if a.count():
        return a
    a = page.locator("main article").filter(has=page.locator(f'a[href="{path}/analytics"], a[href="{path}"]')).first
    return a if a.count() else None


# ---------- 发帖 ----------

SEND_TEXTS = ("发帖", "回复", "Post", "Reply", "全部发帖", "Post all")


def first_article(page, url):
    if not goto(page, url, TWEET_SEL):
        raise RuntimeError("帖子页面没加载出来")
    page.wait_for_timeout(1500)
    return article_for(page, url) or page.locator("main article").first


def open_reply(page, art):
    """点帖子的回复按钮；新界面详情页底部本来就有回复框，点不点都行"""
    try:
        art.locator('[data-engagement-action="reply"] button').first.click(timeout=8000)
        page.wait_for_timeout(1500)
    except Exception:
        pass


def _composer(page):
    """返回 (范围, 输入框)：有弹窗用弹窗里的；没有就用详情页底部的回复框"""
    dlg = page.locator('[role="dialog"]').filter(has=page.locator("textarea"))
    if dlg.count():
        scope = dlg.last
        return scope, scope.locator("textarea").first
    box = page.locator("main textarea").first
    return page.locator("main"), box


def _send_button(scope):
    bs = scope.locator("button")
    for i in range(bs.count() - 1, -1, -1):   # 发送按钮在最后面
        b = bs.nth(i)
        try:
            if (b.inner_text() or "").strip() in SEND_TEXTS and b.evaluate("e => !e.closest('article')"):
                return b
        except Exception:
            continue
    return None


def type_and_send(page, text, media=None):
    page.wait_for_timeout(1500)
    scope, box = _composer(page)
    box.wait_for(timeout=10000)
    box.click()
    page.keyboard.insert_text(text)
    page.wait_for_timeout(800)
    if media:   # 上传视频/图片：等发帖按钮可点（长视频上传要几分钟）
        files = media if isinstance(media, (list, tuple)) else [media]   # 最多 4 张图，或 1 个视频
        scope.locator('input[type="file"]').first.set_input_files(list(files))
        name = Path(files[-1]).name
        calm = 0
        for _ in range(240):
            page.wait_for_timeout(5000)
            body = scope.inner_text()
            ready = re.search(re.escape(name) + r"\s*[:：]\s*(就绪|Ready|Uploaded)", body)
            busy = re.search(r"上传中|正在上传|处理中|Uploading|Processing|\d+%", body)
            btn = _send_button(scope)
            calm = calm + 1 if (btn and btn.is_enabled() and not busy) else 0
            if btn and btn.is_enabled() and (ready or calm >= 3):
                break
        else:
            raise TimeoutError("媒体上传 20 分钟没完成")
        page.wait_for_timeout(3000)
    # 结尾是 #话题 或 @人 时会弹联想列表挡住按钮：敲个空格收起（X 发帖时会去掉末尾空格）
    page.keyboard.type(" ")
    page.wait_for_timeout(800)
    btn = _send_button(scope)
    if not btn:
        raise RuntimeError("找不到发帖/回复按钮")
    try:
        btn.click(timeout=10000)
    except Exception:
        page.keyboard.press("Meta+Enter")   # X 的发帖快捷键
    # 发出去的标志：弹窗关掉，或者回复框清空
    for _ in range(30):
        page.wait_for_timeout(500)
        try:
            if not box.is_visible() or (box.input_value() or "").strip() == "":
                page.wait_for_timeout(1500)
                return
        except Exception:
            page.wait_for_timeout(1500)
            return
    raise RuntimeError("点了发帖，15 秒后输入框还在、内容也没清空，可能没发出去")


def open_quote(page, url):
    sid = re.search(r"/status/(\d+)", url).group(1)
    if not goto(page, f"https://x.com/compose/post?quote_tweet_id={sid}", '[role="dialog"] textarea'):
        raise RuntimeError("引用输入框没出来")


def open_compose(page):
    if not goto(page, "https://x.com/compose/post", '[role="dialog"] textarea'):
        raise RuntimeError("发帖输入框没出来")


def repost(page, url):
    art = first_article(page, url)
    art.locator('[data-engagement-action="retweet"] button').first.click()
    item = menu_item(page, "转帖", "Repost")
    if not item:
        raise RuntimeError("转帖菜单没出来")
    item.click()
    page.wait_for_timeout(2000)


def delete_own(page, me, url, keep_engaged=False):
    """删自己的一条帖子/评论：先核对作者是自己；keep_engaged=True 时有赞或回复就不删。返回 "ok" 或原因"""
    m = re.search(r"/status/(\d+)", url or "")
    if not m:
        return "不是帖子链接"
    url = f"https://x.com/{me}/status/{m.group(1)}"
    if not goto(page, url, TWEET_SEL, timeout=15000):
        return "打不开（可能已经删了）"
    page.wait_for_timeout(1500)
    art = article_for(page, url)
    t = next((x for x in tweets(page) if x["id"] == m.group(1)), None)
    if not art or not t:
        return "页面上找不到这条"
    if t["handle"].lower() != me.lower():
        return f"不是自己的（作者 @{t['handle']}）"
    if keep_engaged and (t["likes"] or t["replies"]):
        return f"赞 {t['likes']} 回复 {t['replies']}，保留"
    art.locator('button[aria-label="更多"], button[aria-label="More"]').first.click()
    item = menu_item(page, "删除", "Delete")
    if not item:
        return "菜单里没有删除"
    item.click()
    ok = dialog_button(page, "删除", "Delete")
    if not ok:
        return "没出现确认删除的弹窗"
    ok.click()
    page.wait_for_timeout(2500)
    goto(page, url, TWEET_SEL, timeout=8000)
    if any(x["id"] == m.group(1) for x in tweets(page)):
        return "点了删除，但帖子还在"
    return "ok"


# ---------- 帖子数据（12-15：X 把列表里的浏览数拿掉了，只在单帖页显示；分析页「内容」里有每条帖子的完整数据） ----------

METRIC_KEYS = {"Impressions": "views", "Likes": "likes", "Replies": "replies", "Retweets": "reposts", "Engagements": "engagements",
               "Follows": "follows", "ProfileVisits": "profile_visits", "DetailExpands": "expands", "Bookmark": "bookmarks",
               "Share": "shares", "UrlClicks": "url_clicks", "MediaViews": "media_views", "VideoViews": "video_views"}


def content_metrics(page, kind="posts", days=7):
    """打开 x.com/i/account_analytics/content，读页面自己加载的 contentPageQuery。
    kind = posts / replies。返回 {帖子 ID: {"time": ISO, "text": 正文, "views", "likes", "replies", "reposts", "follows", ...}}"""
    import json as _json
    from datetime import datetime as _dt, timezone as _tz
    caps = []

    def on_resp(r):
        if "contentPageQuery" in r.url:
            try:
                caps.append(r.text())
            except Exception:
                pass
    page.on("response", on_resp)
    try:
        goto(page, f"https://x.com/i/account_analytics/content?type={kind}&sort=date&dir=desc&days={days}")
        for _ in range(20):
            if caps:
                break
            page.wait_for_timeout(500)
        page.wait_for_timeout(1500)
    finally:
        try:
            page.remove_listener("response", on_resp)
        except Exception:
            pass
    out = {}
    for body in caps:
        try:
            tr = _json.loads(body)["data"]["viewer_v2"]["user_results"]["result"]["tweets_results"]
        except Exception:
            continue
        for t in tr:
            r = t.get("result") or {}
            det = r.get("details") or {}
            m = {METRIC_KEYS[x["metric_type"]]: x.get("metric_value") or 0
                 for x in r.get("organic_metrics_total") or [] if x.get("metric_type") in METRIC_KEYS}
            ms = det.get("created_at_ms")
            out[t.get("rest_id") or r.get("rest_id")] = {
                "time": _dt.fromtimestamp(ms / 1000, _tz.utc).isoformat() if ms else None,
                "text": det.get("full_text") or "",
                "reply_to": (r.get("reply_to_results") or {}).get("rest_id"),   # 有值 = 评论（含自回复）
                **{k: m.get(k, 0) for k in METRIC_KEYS.values()}}
    return out


def post_stats(page, url):
    """12-16：分析页的逐帖数据要晚大半天（当天上午以后的帖子还没有），新帖从详情页读：
    详情页上这条帖子的 [role=group] 带「N 次观看」。返回 {views, likes, replies, reposts}；没读到返回 None"""
    sid = url.rstrip("/").rsplit("/", 1)[-1]
    if not goto(page, url, TWEET_SEL):
        return None
    page.wait_for_timeout(2000)
    for t in tweets(page):
        if (t.get("url") or "").rstrip("/").endswith("/" + sid):
            return {k: t[k] for k in ("views", "likes", "replies", "reposts")} if t.get("views") else None
    return None


def fill_fresh(page, items, limit=40, log=None):
    """items 里 views 为空的（分析页还没出数据的新帖），逐条去详情页读；按传进来的顺序，最多 limit 条。返回读到的条数"""
    n = 0
    for t in [t for t in items if t.get("views") is None][:limit]:
        try:
            s = post_stats(page, t["url"])
        except Exception as e:
            s = None
            if log:
                log(f"读详情页浏览数失败 {t['url']}：{str(e).splitlines()[0]}")
        if s:
            t.update(s)
            n += 1
    return n
