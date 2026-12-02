"""x-login：弹出 Chrome 窗口，你自己手动登录 X。登录状态存在 $XCLI_HOME/.x-profile，以后命令都复用它。
本工具不碰你的密码和验证码。"""
import sys
import time

from . import core


def main(argv=None):
    from playwright.sync_api import sync_playwright
    with core.run_lock(), sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(core.PROFILE), headless=False, channel="chrome",
                                                    viewport={"width": 1280, "height": 900})
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://x.com/login")
        print("请在弹出的窗口里登录 X（最多等 10 分钟）……", flush=True)
        for _ in range(300):
            if not ctx.pages:
                sys.exit("窗口被关掉了，没登录成功")
            for pg in ctx.pages:
                try:
                    el = pg.query_selector('a[data-testid="AppTabBar_Profile_Link"]')
                except Exception:
                    continue
                if el:
                    print("登录成功：@" + el.get_attribute("href").strip("/"))
                    time.sleep(3)
                    ctx.close()
                    return
            time.sleep(2)
        ctx.close()
        sys.exit("登录超时")


if __name__ == "__main__":
    main()
