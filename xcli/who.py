"""x-who：看一眼某个账号值不值得关注、会不会回关。

  x-who elonmusk someone_else    （带不带 @ 都行，可以一次查多个）
判断依据：关注/粉丝比、简介里有没有「回关/互关/follow back」、最近几天发没发帖、发帖总数。
只是经验规则，不保证准。
"""
import argparse
import json
import re
from datetime import datetime, timezone

from . import core

RECIP = ["回关", "互关", "必回", "互粉", "follow back", "fb", "ifb", "相互フォロー", "フォロバ"]


def verdict(p):
    why = []
    fol, fing = p["followers"] or 0, p["following"] or 0
    ratio = fing / fol if fol else 0
    recip = any(w.lower() in p["bio"].lower() for w in RECIP)
    own = [t for t in p["tweets"] if not t["pinned"] and t["time"]]
    last_h = min((core.ago_h(t["time"]) for t in own), default=None)
    if p["protected"]:
        why.append("受保护账号")
    if recip:
        why.append("简介写了回关")
    if last_h is None or last_h > 7 * 24:
        why.append("7 天没发帖")
    if fol > 20000:
        why.append("大号（>2 万粉），一般不回关")
    elif ratio < 0.4 and not recip:
        why.append(f"关注/粉丝比 {ratio:.2f} 偏低，不太回关")
    elif ratio >= 0.8:
        why.append(f"关注/粉丝比 {ratio:.2f}，愿意回关")
    if (p["posts"] or 0) < 100:
        why.append("帖子不到 100")
    score = (2 if recip else 0) + (1 if ratio >= 0.8 else 0) - (2 if fol > 20000 else 0) \
        - (1 if ratio < 0.4 and not recip else 0) - (2 if last_h is None or last_h > 168 else 0) - (2 if p["protected"] else 0)
    return ("大概率回关" if score >= 2 else "可能回关" if score >= 0 else "不太会回关"), why, last_h


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-who", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("handles", nargs="+")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    out = []
    with core.browser() as (page, me):
        for h in a.handles:
            h = h.lstrip("@").split("/")[-1]
            p = core.profile(page, h)
            if not p:
                print(f"@{h}  打不开")
                continue
            v, why, last_h = verdict(p)
            p.update(handle=h, verdict=v, reasons=why, last_post_h=last_h)
            out.append(p)
            if not a.json:
                rel = ("互关" if p["youFollow"] and p["followsYou"] else "我关注了 TA" if p["youFollow"]
                       else "TA 关注了我" if p["followsYou"] else "互不关注")
                print(f"@{h}  {'✓蓝V ' if p['verified'] else ''}粉丝 {p['followers']}  关注 {p['following']}  "
                      f"帖子 {p['posts']}  最近发帖 {'%.0fh 前' % last_h if last_h is not None else '无'}  [{rel}]")
                print(f"  简介：{core.cut(p['bio'], 80)}")
                print(f"  → {v}：{'；'.join(why) or '没有明显特征'}")
            core.nap(2, 4)
    if a.json:
        for p in out:
            p.pop("postsText", None)
        print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
