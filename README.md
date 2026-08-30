# grok-codex

**English** · [中文](README-cn.md)

Control **Grok on your computer** from your phone. Session list like Codex: titles, projects, recents, live agents. Chat and new sessions run on the machine that already has `grok` installed. The phone is just a remote.

**Not affiliated with xAI, SpaceXAI, or OpenAI.** grok-codex is an independent companion around the local Grok CLI.

## What Cloudflare is doing here

[Cloudflare](https://www.cloudflare.com/) is a company that runs a global network in front of websites (CDN, DDoS protection, DNS).

grok-codex uses one small piece of that network: **Cloudflare Tunnel**, via the open-source CLI [`cloudflared`](https://github.com/cloudflare/cloudflared).

```
phone (4G / cafe Wi-Fi)
    HTTPS
cloudflare edge  (*.trycloudflare.com)
    encrypted tunnel
cloudflared on your computer
    http://127.0.0.1:8787
grok-codex  -->  local `grok` CLI  -->  ~/.grok/sessions
```

Your computer does **not** open a router port. You do **not** need to be on the same Wi-Fi. The phone talks to Cloudflare; Cloudflare talks to the `cloudflared` process on the Mac/Linux box.

Quick Tunnels (`*.trycloudflare.com`) need no Cloudflare account. The hostname changes each time you start grok-codex. A named tunnel with a stable domain is possible later if you add a Cloudflare account; this repo ships the zero-config path.

## Features

- Lists every session under `~/.grok/sessions`, grouped like a Recents view
- Opens transcript (user, assistant, thinking, tools)
- Continues a session or starts a new one with a chosen working directory
- Works off your home Wi-Fi (Cloudflare Tunnel)
- TOTP second factor (Google Authenticator and compatible apps)
- No Python dependencies. Stdlib only.

## Requirements

- A computer with the [Grok CLI](https://x.ai/grok) already logged in (`grok`)
- Python 3.10+
- [`cloudflared`](https://github.com/cloudflare/cloudflared) (install: `brew install cloudflared`)
- Phone browser (Safari Add to Home Screen works as a PWA)

## Install

```bash
git clone https://github.com/jaydonzhangsz-cpu/grok-codex.git
cd grok-codex
python3 grok-codex.py
```

On first run, the computer opens a pairing page:

1. Scan **QR 1** on the phone (public HTTPS link)
2. Scan **QR 2** with Google Authenticator / 1Password / iOS Passwords
3. On the phone, enter the 6-digit code

The computer must stay on, and `grok-codex.py` must keep running.

LAN-only, no public tunnel:

```bash
python3 grok-codex.py --local
```

## Security model

Remote use is two secrets:

1. Pairing URL (token in the query string)
2. TOTP from the authenticator app

The URL alone cannot list sessions or send prompts. See [SECURITY.md](SECURITY.md).

By default grok-codex runs Grok with `--always-approve`. A signed-in phone can edit files and run commands on the computer.

```bash
python3 grok-codex.py --rotate-token   # new URL secret
python3 grok-codex.py --reset-2fa      # new authenticator seed (old codes die)
python3 grok-codex.py --ask            # do not auto-approve tools
```

Secrets live in `~/.grok-codex/auth.json` (mode 0600). Older prototype paths (`~/.grokcodex`, `~/.grok-remote`) are copied once if present.

## How it talks to Grok

grok-codex does not reimplement the model. It:

- Reads session metadata and `updates.jsonl` from `~/.grok/sessions`
- Spawns `grok -p … --resume <id> --output-format streaming-json`

You keep using the official CLI. This is a remote UI and a small local server.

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
