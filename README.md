# grok-codex

**English** · [中文](README-cn.md)

Control **Grok on your computer** from your phone. Codex-style session list, live agents, chat. The model still runs on the machine where `grok` is logged in. The phone is just a remote.

> Not affiliated with xAI, SpaceXAI, or OpenAI.

## Phone 📱

<p align="center">
  <img src="docs/screenshots/mobile-login.png" width="230" alt="Phone: TOTP unlock">
  &nbsp;
  <img src="docs/screenshots/mobile-empty.png" width="230" alt="Phone: empty session list">
  &nbsp;
  <img src="docs/screenshots/mobile-new.png" width="230" alt="Phone: new session">
</p>

<p align="center"><sub>Phone empty states, captured from a live grok-codex process (iPhone viewport).</sub></p>

## Desktop 💻

<p align="center">
  <img src="docs/screenshots/pc-empty.png" width="820" alt="Desktop empty session list">
</p>

<p align="center">
  <img src="docs/screenshots/pc-pair.png" width="820" alt="Desktop pairing page">
</p>

<p align="center"><sub>Computer empty list and pairing page. Pairing secrets in the screenshot are redacted.</sub></p>

## How it works ☁️

[Cloudflare](https://www.cloudflare.com/) is a global network company (CDN, DDoS, DNS). grok-codex uses one piece of it: **Cloudflare Tunnel** via the open-source CLI [`cloudflared`](https://github.com/cloudflare/cloudflared).

```
phone (4G / cafe Wi-Fi)
    HTTPS
Cloudflare edge  (*.trycloudflare.com)
    encrypted tunnel
cloudflared on your computer
    http://127.0.0.1:8787
grok-codex  -->  local `grok` CLI  -->  ~/.grok/sessions
```

No router port. No same-Wi-Fi requirement. Quick Tunnels (`*.trycloudflare.com`) need no Cloudflare account; the hostname changes each start.

## Features ✨

- 📂 Codex-style recents: titles, project, time, live agents
- 💬 Full transcript: user, assistant, thinking, tools
- 🔄 Live TUI sync: phone and desktop see the same session; phone sends are typed into the open Terminal Grok tab
- 🆕 Continue a session or start a new one in a chosen directory
- 📡 Works on cellular through Cloudflare Tunnel
- 🔑 TOTP second factor (Google Authenticator, 1Password, iOS Passwords)
- 🐍 Zero Python dependencies (stdlib only)

## Install 🚀

```bash
git clone https://github.com/jaydonzhangsz-cpu/grok-codex.git
cd grok-codex
brew install cloudflared    # if needed
python3 grok-codex.py
```

On first run the computer opens a pairing page:

1. Scan QR 1 on the phone (public HTTPS link)
2. Scan QR 2 with your authenticator
3. Type the 6-digit code on the phone

Keep the computer awake and leave `grok-codex.py` running.

LAN only, no public tunnel:

```bash
python3 grok-codex.py --local
```

## Security 🔐

Remote access is two secrets: the pairing URL **and** a TOTP code. The URL alone cannot list sessions or send prompts. See [SECURITY.md](SECURITY.md).

Default is `--always-approve`: a signed-in phone can edit files and run commands on the computer.

```bash
python3 grok-codex.py --rotate-token   # new URL secret
python3 grok-codex.py --reset-2fa      # new authenticator seed
python3 grok-codex.py --ask            # do not auto-approve tools
```

Secrets live in `~/.grok-codex/auth.json` (mode 0600). Older paths (`~/.grokcodex`, `~/.grok-remote`) are copied once if present.

## How it talks to Grok

grok-codex does not reimplement the model. It reads `~/.grok/sessions` and spawns:

```bash
grok -p "…" --resume <id> --output-format streaming-json
```

## Options

```
--port 8787
--local            LAN only, no Cloudflare tunnel
--no-open          do not open the pairing page
--ask              do not pass --always-approve to grok
--rotate-token     new pairing token
--reset-2fa        new TOTP secret
```

## License

MIT. See [LICENSE](LICENSE).
