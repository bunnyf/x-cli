"""x-trend：中国热榜（抖音 / 头条 / B 站），不用登录、不开浏览器。

  x-trend                 三个榜各前 10
  x-trend douyin -n 30
  x-trend bilibili --json
这几个接口是各平台网页自己用的公开接口，随时可能改；哪个挂了就跳过哪个。
"""
import argparse
import json
import sys
import urllib.request

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def douyin():
    return [{"title": w["word"], "hot": w.get("hot_value")}
            for w in http_json("https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/")["word_list"]]


def toutiao():
    return [{"title": w["Title"], "hot": int(w.get("HotValue") or 0), "url": w.get("Url")}
            for w in http_json("https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc")["data"]]


def bilibili():
    return [{"title": v["title"], "hot": v["stat"]["view"], "type": v["tname"],
             "url": f"https://www.bilibili.com/video/{v['bvid']}"}
            for v in http_json("https://api.bilibili.com/x/web-interface/popular?ps=50")["data"]["list"]]


SRC = {"douyin": ("抖音热榜", douyin), "toutiao": ("头条热榜", toutiao), "bilibili": ("B站热门", bilibili)}


def fmt(n):
    return "" if not n else f"{n / 1e4:.0f}万" if n >= 1e4 else str(n)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="x-trend", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", choices=list(SRC) + ["all"], default="all")
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("-l", "--long", action="store_true", help="显示链接")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    out = {}
    for k in (SRC if a.source == "all" else [a.source]):
        try:
            out[k] = SRC[k][1]()[:a.n]
        except Exception as e:
            print(f"{SRC[k][0]} 获取失败：{e}", file=sys.stderr)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return
    for k, items in out.items():
        print(f"== {SRC[k][0]}")
        for i, it in enumerate(items, 1):
            extra = f"  [{it['type']}]" if it.get("type") else ""
            print(f"{i:>2}. {it['title']}  {fmt(it.get('hot'))}{extra}" + (f"\n    {it['url']}" if a.long and it.get("url") else ""))


if __name__ == "__main__":
    main()
