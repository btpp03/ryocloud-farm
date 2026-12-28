# ryocloud-farm

每日自动刷 RyoCloud 的 Linkvertise 广告信用（每次 +0.5 credit，≤3 次/日，00:00 泰时重置）。

## 原理
reward.ryocloud.asia 用 Discord OAuth 登录，`POST /api/claim/start` 拿广告链接，
走完 Linkvertise 广告后回跳 `/claim/complete?hash=...`，服务端校验后把 credit 记到已链的 billing 账号。

**两个实测约束**（决定了本 workflow 的形状）：
1. **广告页只在住宅 IP 出口时提供「Watch Ads」**（机房 IP 只见「Wait 59:35」）⇒ job 内先拉家宽 vless 节点做 socks 出口。
2. **广告位有 ~45-60 分钟冷却，且按出口 IP 分别计时**（不同出口倒计时不同：54:18 / 44:48 / 40:26）
   ⇒ 不能一次跑 3 次，要**多出口并行 + 触发腿每 15 分钟一次**。

## 文件
- `setup_exit.py` — 拉订阅 → sing-box → 逐节点探测（出口 IP / Watch Ads / 冷却秒数）→ 选出可用端口，输出到 stdout
- `farm.py` — 对每个出口：Discord OAuth 登录 → 点 Get access → Watch Ads → Skip Ad → Open here → 记账；
  遇到「Wait mm:ss」会等到冷却结束再刷（超过 55 分钟则换出口）

## Secrets
- `DISCORD_TOKEN` — Discord 用户 token（identify scope）
- `RYO_SUB_URL` — 家宽 vless 订阅地址
- `RYO_SING_URL` — sing-box linux-amd64 tar 包直链

## 触发
主触发腿 **cron-job.org** → `POST /repos/btpp03/ryocloud-farm/actions/workflows/farm.yml/dispatches`
（Basic auth：user=btpp03, password=PAT）。GA 原生 schedule 在本账号基本不 fire，仅作备份。
