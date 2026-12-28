#!/usr/bin/env python3
"""在 GA runner 上搭住宅 socks 出口：拉订阅 -> sing-box -> 逐节点探测 -> 选出能出 Watch Ads 的端口。

输出：把可用端口写到 stdout（单行整数），并把出口 IP 信息写到 exit_info.json。
GA runner 是机房 IP，广告页只出「Wait」不出「Watch Ads」⇒ 必须经住宅节点。
"""
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

SUB_URL = os.environ.get("SUB_URL", "").strip()
SING_URL = os.environ.get("SING_URL", "").strip()
BASE_PORT = int(os.environ.get("BASE_PORT", "10801"))
LANDING = "https://link-center.net/412485/YyxSS0E9y03a"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36")


def log(*a):
    print("[setup]", time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, **kw)


def fetch(url, ua="v2rayN/6.0", timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def install_singbox():
    """下载 sing-box 并放到 ~/bin（PATH 前置）。"""
    home = os.path.expanduser("~")
    bindir = os.path.join(home, "bin")
    os.makedirs(bindir, exist_ok=True)
    target = os.path.join(bindir, "sing-box")
    if os.path.exists(target):
        os.chmod(target, 0o755)
        os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")
        log("sing-box already at", target)
        return
    if not SING_URL:
        log("SING_URL missing")
        sys.exit(1)
    log("downloading sing-box from", SING_URL.rsplit("/", 1)[-1])
    tgz = os.path.join(home, "sing-box.tgz")
    data = fetch(SING_URL, ua="Mozilla/5.0", timeout=240)
    open(tgz, "wb").write(data)
    log("downloaded", len(data), "bytes")
    ex = os.path.join(home, "sbx")
    os.makedirs(ex, exist_ok=True)
    r = sh(["tar", "-xzf", tgz, "-C", ex])
    if r.returncode != 0:
        log("tar failed:", r.stderr[:200])
        sys.exit(1)
    found = []
    for root, dirs, files in os.walk(ex):
        for f in files:
            if f == "sing-box":
                found.append(os.path.join(root, f))
    if not found:
        log("sing-box binary not found in tarball")
        sys.exit(1)
    os.replace(found[0], target)
    os.chmod(target, 0o755)
    os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")
    v = sh([target, "version"]).stdout.strip()
    log("installed:", target, "|", v[:90])


def build_config():
    raw = fetch(SUB_URL).decode().strip()
    try:
        txt = base64.b64decode(raw).decode(errors="replace")
    except Exception:
        txt = raw
    lines = [l.strip() for l in txt.splitlines() if "://" in l]
    if not lines:
        log("no nodes in subscription")
        sys.exit(1)
    inb, outb, rules, names = [], [], [], []
    for i, l in enumerate(lines):
        body = l.split("://", 1)[1]
        u, rest = body.split("@", 1)
        hp = rest.split("?", 1)[0].split("#")[0]
        host, port = hp.rsplit(":", 1)
        name = re.sub(r"^.*#", "", l)
        names.append(name)
        inb.append({"type": "socks", "tag": f"in{i}", "listen": "127.0.0.1",
                    "listen_port": BASE_PORT + i})
        outb.append({"type": "vless", "tag": f"n{i}", "server": host,
                     "server_port": int(port), "uuid": u, "packet_encoding": "xudp"})
        rules.append({"inbound": [f"in{i}"], "outbound": f"n{i}"})
    outb.append({"type": "direct", "tag": "direct"})
    cfg = {"log": {"level": "warn"}, "inbounds": inb, "outbounds": outb,
           "route": {"rules": rules}}
    json.dump(cfg, open("sb.json", "w"), indent=1)
    log("nodes:", names)
    return names


def exit_ip(port):
    import requests
    s = requests.Session()
    s.proxies = {"http": f"socks5h://127.0.0.1:{port}", "https": f"socks5h://127.0.0.1:{port}"}
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip",
                "https://icanhazip.com", "https://ipinfo.io/ip"):
        try:
            ip = s.get(url, timeout=15).text.strip()
            if re.match(r"^[0-9a-fA-F:.]+$", ip):
                return ip
        except Exception:
            continue
    return ""


def probe_watch_ads(port):
    """返回 (watch_ads: bool, cooldown_secs: int, exit_ip: str)。"""
    import requests
    from playwright.sync_api import sync_playwright
    ip = ""
    try:
        ss = requests.Session()
        ss.proxies = {"http": f"socks5h://127.0.0.1:{port}", "https": f"socks5h://127.0.0.1:{port}"}
        ip = ss.get("https://api.ipify.org", timeout=20).text.strip()
    except Exception:
        ip = ""
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, args=["--no-sandbox"])
            ctx = b.new_context(proxy={"server": f"socks5://127.0.0.1:{port}"}, user_agent=UA)
            pg = ctx.new_page()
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
            t = pg.evaluate("document.body.innerText")
            b.close()
            cd = 0
            m = re.search(r"Wait\s*(\d+):(\d+)", t)
            if m:
                cd = int(m.group(1)) * 60 + int(m.group(2))
            return ("Watch Ads" in t, cd, ip)
    except Exception as e:
        log("probe err", str(e)[:120])
        return (False, -1, ip)


def main():
    install_singbox()
    names = build_config()
    # sing-box 必须跨 workflow 步骤存活 ⇒ 独立进程组 + 不随本脚本退出而杀
    proc = subprocess.Popen(
        [os.path.join(os.path.expanduser("~"), "bin", "sing-box"), "run", "-c", "sb.json"],
        stdout=open("sing-box.log", "w"), stderr=subprocess.STDOUT,
        start_new_session=True)
    try:
        time.sleep(8)
        from concurrent.futures import ThreadPoolExecutor
        def one(i_name):
            i, name = i_name
            port = BASE_PORT + i
            watch, cd, ip = probe_watch_ads(port)
            log(f"port {port} {name}: exit={ip or '?'} watch_ads={watch} cooldown={cd}s")
            return {"port": port, "name": name, "ip": ip,
                    "watch_ads": watch, "cooldown": cd}
        results = []
        with ThreadPoolExecutor(max_workers=4) as ex:
            for r in ex.map(one, list(enumerate(names))):
                results.append(r)
        json.dump(results, open("exit_probe.json", "w"), indent=1)

        # 优先选「现在就能刷」的出口；没有就选冷却最短的（farm.py 会等冷却，但有上限）
        # 冷却是按「出口 IP」计的：同一个 IP 的多个端口共享冷却。
        # ⇒ 按 IP 分组，每组只取冷却最短的那个端口，组间冷却互不干扰 ⇒ 可并行刷多次。
        by_ip = {}
        for r in results:
            key = r["ip"] or f"port{r['port']}"
            cur = by_ip.get(key)
            if cur is None or (r["cooldown"] >= 0 and cur["cooldown"] > r["cooldown"]):
                by_ip[key] = r
        groups = list(by_ip.values())
        ready = [r for r in groups if r["watch_ads"]]
        if ready:
            chosen = ready[:4]
        else:
            # 全部在冷却：选冷却最短的几个（不同 IP），farm.py 会等冷却结束再刷
            cand = [r for r in groups if r["cooldown"] > 0]
            if not cand:
                log("no usable exit (no watch_ads, no cooldown)")
                sys.exit(2)
            cand.sort(key=lambda r: r["cooldown"])
            chosen = cand[:3]
        log("distinct exit IPs:", len(groups))
        log("chosen:", [(c["port"], c["name"], c["ip"], c["cooldown"]) for c in chosen])
        info = {"ports": [c["port"] for c in chosen],
                "exits": [{"port": c["port"], "name": c["name"], "ip": c["ip"],
                           "cooldown": c["cooldown"], "watch_ads": c["watch_ads"]}
                          for c in chosen]}
        json.dump(info, open("exit_info.json", "w"), indent=1)
        open("chosen_ports.txt", "w").write(",".join(str(c["port"]) for c in chosen))
        print(",".join(str(c["port"]) for c in chosen))
    finally:
        # 故意不杀 sing-box：farm 步骤要用同一个 socks 出口
        log("sing-box left running, pid", proc.pid)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(3)
