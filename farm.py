#!/usr/bin/env python3
"""RyoCloud reward farm — 每日 3 次 Linkvertise 广告信用（住宅 socks 出口）。

已验证链路（2026-12-28）：
  reward OAuth 登录 -> /api/me -> (每次) link-center.net/412485/<slug>
  -> 点「Get access」进 /access/ 页 -> 点「Watch Ads」-> Continue
  -> 等 ~16s 点「Skip Ad」-> 点「Open here」（点前现调 /api/claim/start）
  -> /claim/complete?hash=... -> "✓ Complete — Reward credited. 0.5 credits."
关键：requests 与浏览器必须同一出口 IP（都走同一个 socks 端口）。
"""
import os
import re
import sys
import time

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36")
BASE = "https://reward.ryocloud.asia"
LANDING = "https://link-center.net/412485/YyxSS0E9y03a"
ACCESS = "https://linkvertise.com/access/412485/YyxSS0E9y03a"
PORTS = [int(x) for x in os.environ.get("SING_PORTS", os.environ.get("SING_PORT", "10801")).split(",") if x.strip()]
WAIT_MAX = int(os.environ.get("WAIT_MAX", "2400"))  # 单个出口最多等 40 分钟冷却
PORT = PORTS[0]


def proxies_for(port):
    px = f"socks5h://127.0.0.1:{port}"
    return {"http": px, "https": px}
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def reward_login(port):
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    s.proxies = proxies_for(port)
    s.get(BASE + "/", timeout=25)
    loc = s.get(BASE + "/auth/login", timeout=25, allow_redirects=False).headers.get("Location", "")
    api = loc.replace("discord.com/oauth2/authorize", "discord.com/api/v9/oauth2/authorize")
    h = {
        "Authorization": DISCORD_TOKEN,
        "Content-Type": "application/json",
        "Origin": "https://discord.com",
        "Referer": "https://discord.com/channels/@me",
        "User-Agent": UA,
    }
    r = s.post(api, json={"authorize": True, "permissions": "0"}, headers=h, timeout=25)
    if r.status_code != 200:
        log("oauth authorize failed:", r.status_code, r.text[:200])
        return None
    cb = r.json().get("location", "")
    if not cb:
        log("no callback location:", r.text[:200])
        return None
    s.get(cb, timeout=25)
    if not s.cookies.get("rr_session"):
        log("no rr_session after oauth")
        return None
    return s


def open_access_page(pg):
    """link-center 落地页 -> 点 Get access -> /access/ 页。返回是否看到 Watch Ads。"""
    pg.goto(LANDING, wait_until="domcontentloaded", timeout=45000)
    pg.wait_for_timeout(4000)
    for sel in ("text=Get access", "text=Get Access"):
        try:
            if pg.locator(sel).count() > 0:
                pg.locator(sel).first.click()
                break
        except Exception:
            pass
    pg.wait_for_timeout(6000)
    return pg.url


def farm_one(port):
    """用指定出口刷一次（最多到 remaining 用完）。返回本次记账数。"""
    from playwright.sync_api import sync_playwright

    s = reward_login(port)
    if not s:
        return 0
    me = s.get(BASE + "/api/me", timeout=25).json()
    log(f"[port {port}] me: used={me.get('used')} remaining={me.get('remaining')} day={me.get('day')}")
    rr = s.cookies.get("rr_session")
    if not rr:
        log(f"[port {port}] no rr_session cookie after login")
        return 0

    done = 0
    with sync_playwright() as p:
        launch_kw = {"headless": os.environ.get("HEADLESS", "0") == "1",
                     "proxy": {"server": f"socks5://127.0.0.1:{port}"},
                     "args": ["--no-sandbox", "--disable-blink-features=AutomationControlled"]}
        exe = os.environ.get("CHROME_PATH", "").strip()
        if exe and os.path.exists(exe):
            launch_kw["executable_path"] = exe
        b = p.chromium.launch(**launch_kw)
        ctx = b.new_context(user_agent=UA, locale="en-US",
                            viewport={"width": 1280, "height": 900},
                            timezone_id="Asia/Bangkok")

        for attempt in range(4):
            me = s.get(BASE + "/api/me", timeout=25).json()
            if int(me.get("remaining", 0)) <= 0:
                log(f"[port {port}] remaining 0, done")
                break

            ctx.add_cookies([{"name": "rr_session", "value": rr,
                              "domain": "reward.ryocloud.asia", "path": "/"}])
            pg = ctx.new_page()
            try:
                ok = False
                for i in range(30):
                    open_access_page(pg)
                    t = pg.evaluate("document.body.innerText")
                    if "Watch Ads" in t:
                        ok = True
                        break
                    # 「Wait mm:ss」= Linkvertise 广告位冷却（按出口 IP 计时，~45-60min）
                    m = re.search(r"Wait\s*(\d+):(\d+)", t)
                    if m:
                        secs = int(m.group(1)) * 60 + int(m.group(2))
                        # 冷却按出口 IP 计时；等它结束（上限 WAIT_MAX 秒，超出就放弃该出口）
                        if secs > WAIT_MAX:
                            log(f"[port {port}] cooldown {secs}s > WAIT_MAX {WAIT_MAX}s, skip this exit")
                            break
                        log(f"[port {port}] cooldown {m.group(0)}, wait {secs}s")
                        pg.wait_for_timeout((secs + 15) * 1000)
                        continue
                    log(f"[port {port}] attempt {attempt} poll {i}: no Watch Ads; wait 60s")
                    pg.wait_for_timeout(60000)
                if not ok:
                    log(f"[port {port}] no Watch Ads available")
                    break

                pg.locator("text=Watch Ads").first.click()
                pg.wait_for_timeout(1200)
                try:
                    pg.locator("button:has-text('Continue')").first.click(timeout=8000)
                except Exception:
                    log(f"[port {port}] no Continue button")

                skip = False
                for i in range(45):
                    if pg.locator("text=Skip Ad").count() > 0:
                        skip = True
                        break
                    pg.wait_for_timeout(1000)
                if not skip:
                    log(f"[port {port}] no Skip Ad")
                    break
                pg.locator("text=Skip Ad").first.click()
                pg.wait_for_timeout(2500)

                openhere = False
                for i in range(25):
                    if pg.locator("text=Open here").count() > 0:
                        openhere = True
                        break
                    pg.wait_for_timeout(1000)
                if not openhere:
                    log(f"[port {port}] no Open here")
                    break

                # 点 Open here 之前现开 fresh claim session（与浏览器同出口 IP）
                c = s.post(BASE + "/api/claim/start", timeout=25)
                log(f"[port {port}] claim:", c.status_code, c.text[:90])
                rr2 = s.cookies.get("rr_session")
                if rr2 and rr2 != rr:
                    rr = rr2
                    ctx.add_cookies([{"name": "rr_session", "value": rr,
                                      "domain": "reward.ryocloud.asia", "path": "/"}])

                pg.locator("text=Open here").first.click()
                pg.wait_for_timeout(6000)
                body = ""
                for x in ctx.pages:
                    if "claim/complete" in x.url:
                        try:
                            x.wait_for_load_state("domcontentloaded")
                        except Exception:
                            pass
                        x.wait_for_timeout(1500)
                        try:
                            body = x.evaluate("document.body.innerText")[:200]
                        except Exception:
                            pass
                        log(f"[port {port}] complete:", x.url[:120])
                log(f"[port {port}] result:", body.replace("\n", " ")[:120])
                if "Complete" in body:
                    done += 1
                for x in ctx.pages[1:]:
                    try:
                        x.close()
                    except Exception:
                        pass
            except Exception as e:
                log(f"[port {port}] attempt err:", str(e)[:200])
            try:
                pg.close()
            except Exception:
                pass

        b.close()

    me = s.get(BASE + "/api/me", timeout=25).json()
    log(f"[port {port}] DONE: used={me.get('used')} remaining={me.get('remaining')} (+{done} this run)")
    return done


def main():
    if not DISCORD_TOKEN:
        log("missing DISCORD_TOKEN")
        sys.exit(1)

    # 不同出口 IP 的冷却互不干扰 ⇒ 并行刷，才能在一次 run 内拿到多次
    from concurrent.futures import ThreadPoolExecutor
    total = 0
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(PORTS)))) as ex:
        futs = {ex.submit(farm_one, port): port for port in PORTS}
        for f in futs:
            try:
                total += f.result()
            except Exception as e:
                log(f"[port {futs[f]}] fatal:", str(e)[:300])
    log(f"ALL DONE: +{total} this run")


if __name__ == "__main__":
    main()
