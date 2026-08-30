# grok-codex

[English](README.md) · **中文**

用手机操控**电脑上的 Grok**。会话列表类似 Codex：标题、项目、最近、正在跑的会话。模型仍在已经登录 `grok` 的电脑上跑，手机只是遥控器。

> 与 xAI / SpaceXAI / OpenAI 无官方关系。

## 手机 📱

<p align="center">
  <img src="docs/screenshots/mobile-login.png" width="230" alt="手机：动态码解锁">
  &nbsp;
  <img src="docs/screenshots/mobile-empty.png" width="230" alt="手机：空会话列表">
  &nbsp;
  <img src="docs/screenshots/mobile-new.png" width="230" alt="手机：新会话">
</p>

<p align="center"><sub>手机空状态，来自正在运行的 grok-codex（iPhone 视口实拍）。</sub></p>

## 电脑端 💻

<p align="center">
  <img src="docs/screenshots/pc-empty.png" width="820" alt="电脑：空会话列表">
</p>

<p align="center">
  <img src="docs/screenshots/pc-pair.png" width="820" alt="电脑：配对页">
</p>

<p align="center"><sub>电脑空列表和配对页。截图里的配对密钥已打码。</sub></p>

## 原理 ☁️

[Cloudflare](https://www.cloudflare.com/) 是全球网络公司（CDN、防攻击、DNS）。grok-codex 只用其中一块：**Cloudflare Tunnel**，通过开源命令行 [`cloudflared`](https://github.com/cloudflare/cloudflared)。

```
手机（4G / 外面的 Wi-Fi）
    HTTPS
Cloudflare 边缘节点  (*.trycloudflare.com)
    加密隧道
电脑上的 cloudflared
    http://127.0.0.1:8787
grok-codex  -->  本机 grok  -->  ~/.grok/sessions
```

不用在路由器开端口，也不用同一 Wi-Fi。Quick Tunnel（`*.trycloudflare.com`）不用注册账号，每次启动域名会变。

## 功能 ✨

- 📂 Codex 风格 Recents：标题、项目、时间、实时会话
- 💬 完整对话：用户、回复、思考、工具
- 🔄 和电脑 TUI 双向同步：手机发的会进开着的 Terminal Grok 标签页，电脑回的手机跟得上
- 🆕 续聊，或选工作目录开新会话
- 📡 4G 也能用（Cloudflare Tunnel）
- 🔑 TOTP 第二因素（Google Authenticator / 1Password / 系统密码）
- 🐍 无第三方 Python 依赖

## 安装 🚀

```bash
git clone https://github.com/jaydonzhangsz-cpu/grok-codex.git
cd grok-codex
brew install cloudflared    # 如果还没有
python3 grok-codex.py
```

电脑打开配对页：先扫手机链接，再用验证器扫 TOTP。手机输入 6 位动态码后才能操控。电脑要保持开机，进程要一直跑。

只在局域网、不开公网：

```bash
python3 grok-codex.py --local
```

## 安全 🔐

远程访问是两把钥匙：配对链接 **加上** 动态码。光有链接不能看会话、也不能发消息。详见 [SECURITY.md](SECURITY.md)。

默认 `--always-approve`，通过验证的人可以在电脑上改文件、跑命令。

```bash
python3 grok-codex.py --rotate-token   # 换链接密钥
python3 grok-codex.py --reset-2fa      # 换验证器
python3 grok-codex.py --ask            # 不要自动批准工具
```

密钥在 `~/.grok-codex/auth.json`。如果以前用过 `~/.grokcodex` 或 `~/.grok-remote`，会自动拷一次。

## 许可证

MIT。见 [LICENSE](LICENSE)。
