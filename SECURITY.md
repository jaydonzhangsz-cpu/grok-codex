# Security

grok-codex lets a phone drive the Grok CLI on your computer, including file edits and shell commands (`--always-approve` by default). Treat a logged-in session as full access to that machine.

## What protects you

- The computer process binds to `127.0.0.1`. It is not exposed on your LAN by default.
- Public access goes through a Cloudflare Quick Tunnel (`cloudflared`).
- The pairing URL contains a secret token.
- Remote API calls require a TOTP code (Google Authenticator / 1Password / any RFC 6238 app) before a session cookie is issued.
- Pairing secrets (TOTP seed, URL token) are only returned to a browser that hits localhost directly, not via the tunnel.
- Failed TOTP attempts are rate-limited.

## What does not protect you

- Anyone who has both the current URL token and a valid authenticator code can run Grok on your computer.
- Cloudflare Quick Tunnel hostnames change every restart, but a live URL is still a secret.
- `--always-approve` means Grok will not stop to ask you on the computer.

## Operational rules

- Do not paste the phone URL into a public chat, screenshot, or issue tracker.
- Keep the computer awake only while you intend to use grok-codex.
- Rotate the URL token with `--rotate-token` if it leaks.
- Reset the authenticator with `--reset-2fa` if the phone is lost.
- Prefer `--ask` if you do not want unattended tool execution.

## Reporting

Please do not file public issues that include live tunnel URLs, tokens, or TOTP secrets. Open a private GitHub security advisory on this repository.
