# grok-codex

[English](README.md) · **中文**

用手机操控**电脑上的 Grok**。会话列表类似 Codex：标题、项目、最近、正在跑的会话。对话和新任务都在已经装好 `grok` 的那台电脑上执行，手机只是遥控器。

**与 xAI / SpaceXAI / OpenAI 无官方关系。** grok-codex 是围绕本机 Grok CLI 的独立配套工具。

## Cloudflare 在这里干什么

[Cloudflare](https://www.cloudflare.com/) 是一家全球网络公司，常见用途是给网站做 CDN、防攻击、管域名。

grok-codex 只用了其中一块：**Cloudflare Tunnel**，通过开源命令行 [`cloudflared`](https://github.com/cloudflare/cloudflared) 把本机一个端口接到 Cloudflare 的 HTTPS 域名上。

```
手机（4G / 外面的 Wi-Fi）
    HTTPS
Cloudflare 边缘节点  (*.trycloudflare.com)
    加密隧道
电脑上的 cloudflared
    http://127.0.0.1:8787
grok-codex  -->  本机 grok  -->  ~/.grok/sessions
```

电脑**不用**在路由器上开端口，也**不用**和手机同一 Wi-Fi。手机只连 Cloudflare，Cloudflare 再连你电脑里的 `cloudflared`。

Quick Tunnel（`*.trycloudflare.com`）不用注册 Cloudflare 账号。每次启动域名会变。以后如果有 Cloudflare 账号，可以换成固定域名；仓库默认走零配置这条路。

## 功能

- 列出 `~/.grok/sessions` 里全部会话
- 打开对话（用户、回复、思考、工具）
- 续聊或选工作目录开新会话
- 离开家里的 Wi-Fi 也能用
- Google Authenticator 一类 TOTP 第二因素
- 无第三方 Python 依赖

## 用法

```bash
git clone https://github.com/jaydonzhangsz-cpu/grok-codex.git
cd grok-codex
python3 grok-codex.py
```

电脑打开配对页：先扫手机链接，再用验证器扫 TOTP。手机输入 6 位动态码后才能操控。电脑要保持开机，进程要一直跑。

只在局域网、不开公网：

```bash
python3 grok-codex.py --local
```

安全说明见 [SECURITY.md](SECURITY.md)。默认会给 Grok 加上 `--always-approve`。

```bash
python3 grok-codex.py --rotate-token   # 换链接密钥
python3 grok-codex.py --reset-2fa      # 换验证器，旧动态码立刻失效
python3 grok-codex.py --ask            # 不要自动批准工具
```

密钥在 `~/.grok-codex/auth.json`。如果以前用过 `~/.grokcodex` 或 `~/.grok-remote`，会自动拷一次。
