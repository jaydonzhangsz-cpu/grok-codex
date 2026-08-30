const app = document.getElementById("app");
const state = {
  view: "list",
  token: localStorage.getItem("gr_token") || "",
  sessions: [],
  cwds: [],
  query: "",
  session: null,
  items: [],
  nextBefore: null,
  fileSize: 0,
  loading: false,
  error: "",
  prompt: "",
  runId: null,
  running: false,
  live: false,
  newCwd: "",
  pairUrl: "",
  host: "",
  totpUri: "",
  totpSecret: "",
  totpCode: "",
  remember: true,
  loginError: "",
};

const params = new URLSearchParams(location.search);
const fromQuery = params.get("k");
if (fromQuery) {
  state.token = fromQuery;
  localStorage.setItem("gr_token", fromQuery);
  params.delete("k");
  const next = `${location.pathname}${params.toString() ? "?" + params : ""}${location.hash}`;
  history.replaceState(null, "", next);
}

function isLocalHost() {
  return ["127.0.0.1", "localhost"].includes(location.hostname);
}

function wantPair() {
  return location.hash === "#pair" || (isLocalHost() && !location.hash);
}

async function api(path, opts = {}) {
  const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (opts.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const res = await fetch(path, Object.assign({ credentials: "same-origin" }, opts, { headers }));
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && data.need === "totp") {
    state.view = "login";
    state.loginError = data.error || "";
    render();
    throw new Error(data.error || "需要验证码");
  }
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function renderMd(text) {
  const src = String(text || "");
  const parts = [];
  const fence = /```([\w-]+)?\n([\s\S]*?)```/g;
  let last = 0;
  let m;
  while ((m = fence.exec(src))) {
    parts.push(["t", src.slice(last, m.index)]);
    parts.push(["c", m[2]]);
    last = m.index + m[0].length;
  }
  parts.push(["t", src.slice(last)]);
  return parts
    .map(([kind, chunk]) => {
      if (kind === "c") return `<pre><code>${escapeHtml(chunk)}</code></pre>`;
      let html = escapeHtml(chunk);
      html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
      html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      html = html.replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
      html = html
        .split(/\n{2,}/)
        .map((p) => `<p>${p.replace(/\n/g, "<br>")}</p>`)
        .join("");
      return `<div class="md">${html}</div>`;
    })
    .join("");
}

function icon(name) {
  if (name === "back") {
    return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M15 5 8 12l7 7"/></svg>`;
  }
  if (name === "stop") {
    return `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>`;
  }
  return `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 12h14M13 6l6 6-6 6"/></svg>`;
}

function groupSessions(rows) {
  const live = rows.filter((s) => s.live);
  const rest = rows.filter((s) => !s.live);
  const buckets = [
    ["实时", live],
    ["今天", rest.filter((s) => s.group === "今天")],
    ["昨天", rest.filter((s) => s.group === "昨天")],
    ["近 7 天", rest.filter((s) => s.group === "近 7 天")],
    ["更早", rest.filter((s) => s.group === "更早")],
  ];
  return buckets.filter(([, list]) => list.length);
}

function renderList() {
  const groups = groupSessions(state.sessions);
  const body = state.loading && !state.sessions.length
    ? `<div class="skel"></div><div class="skel"></div><div class="skel"></div>`
    : groups.length
      ? groups
          .map(
            ([label, rows]) => `
            <div class="group-label">${label}</div>
            ${rows
              .map(
                (s) => `
              <button class="card" data-open="${s.id}">
                <div class="card-title">
                  <i class="dot ${s.live ? "live" : ""}"></i>
                  <span>${escapeHtml(s.title)}</span>
                </div>
                <div class="card-preview">${escapeHtml(s.preview || "暂无摘要")}</div>
                <div class="card-meta">
                  <b>${escapeHtml(s.cwd_name || s.cwd)}</b>
                  <span>${escapeHtml(s.relative_time)}</span>
                  <span>${s.messages || 0} 条</span>
                </div>
              </button>`
              )
              .join("")}`
          )
          .join("")
      : `<div class="empty">没有找到会话。点右下角开一个新的。</div>`;

  return `
    <div class="shell">
      <div class="topbar"><h1>grok-codex</h1><button class="text-btn" id="logout">退出</button></div>
      <label class="search">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
        <input id="q" placeholder="搜索标题、路径、内容" value="${escapeHtml(state.query)}" />
      </label>
      ${state.error ? `<div class="err">${escapeHtml(state.error)}</div>` : ""}
      <div class="list">${body}</div>
      <button class="fab" id="new">新会话</button>
    </div>`;
}

function itemHTML(item) {
  if (item.kind === "user") {
    return `<div class="msg user"><div class="bubble">${escapeHtml(item.text)}</div></div>`;
  }
  if (item.kind === "thought") {
    return `<details class="thought"><summary>思考</summary>${escapeHtml(item.text)}</details>`;
  }
  if (item.kind === "tool") {
    const t = item.tool || {};
    return `<div class="tool"><b>${escapeHtml(t.name || "tool")}</b><span>${escapeHtml(t.detail || t.title || "")}</span><span class="status">${escapeHtml(t.status || "")}</span></div>`;
  }
  return `<div class="msg assistant">${renderMd(item.text)}</div>`;
}

function threadInnerHTML() {
  const items = state.items.map(itemHTML).join("");
  return `${state.nextBefore ? `<button class="more" id="older">加载更早</button>` : ""}${items || `<div class="empty">还没有消息</div>`}`;
}

function bannerText(s) {
  s = s || {};
  const bits = [s.cwd || ""];
  if (s.live) bits.push("双向同步中");
  if (s.model) bits.push(s.model);
  return bits.filter(Boolean).join(" · ");
}

function patchThread() {
  const thread = document.getElementById("thread");
  if (!thread) return;
  const nearBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 120;
  thread.innerHTML = threadInnerHTML();
  const older = document.getElementById("older");
  if (older) older.addEventListener("click", () => loadTranscript(true));
  if (nearBottom) thread.scrollTop = thread.scrollHeight;
  const banner = document.querySelector(".banner");
  if (banner && state.session) {
    banner.className = "banner" + (state.session.live ? " warn" : "");
    banner.textContent = bannerText(state.session);
  }
  const running = document.querySelector(".running");
  if (state.session && state.session.live) {
    if (!running) {
      const el = document.createElement("div");
      el.className = "running";
      el.textContent = "正在同步电脑上的回复…";
      const threadEl = document.getElementById("thread");
      if (threadEl) threadEl.parentNode.insertBefore(el, threadEl);
    }
  } else if (running && !state.running) {
    running.remove();
  }
}

function renderChat() {
  const s = state.session || {};
  return `
    <div class="chat">
      <div class="topbar">
        <button class="icon-btn" id="back">${icon("back")}</button>
        <h1>${escapeHtml(s.title || "会话")}</h1>
        ${state.running ? `<button class="icon-btn" id="stop">${icon("stop")}</button>` : ""}
      </div>
      <div class="banner ${s.live ? "warn" : ""}">${escapeHtml(bannerText(s))}</div>
      ${state.running || s.live ? `<div class="running">${s.live ? "正在同步电脑上的回复…" : "电脑上的 Grok 正在处理…"}</div>` : ""}
      <div class="thread" id="thread">
        ${threadInnerHTML()}
      </div>
      <form class="composer" id="composer">
        <textarea id="prompt" rows="1" placeholder="${s.live ? "发到电脑 TUI，两边都会看到" : "发消息给这台电脑上的 Grok"}">${escapeHtml(state.prompt)}</textarea>
        <button class="send" ${state.running ? "disabled" : ""}>${icon("send")}</button>
      </form>
    </div>`;
}

function renderNew() {
  const cwds = state.cwds
    .map(
      (c) =>
        `<button data-cwd="${escapeHtml(c.path)}" class="${state.newCwd === c.path ? "active" : ""}"><b>${escapeHtml(c.name)}</b><div class="card-preview">${escapeHtml(c.path)}</div></button>`
    )
    .join("");
  return `
    <div class="chat">
      <div class="topbar">
        <button class="icon-btn" id="back">${icon("back")}</button>
        <h1>新会话</h1>
      </div>
      <div class="new-sheet">
        <div class="group-label">工作目录</div>
        <div class="cwd-list">${cwds}</div>
      </div>
      <form class="composer" id="composer">
        <textarea id="prompt" rows="2" placeholder="第一句要电脑上的 Grok 做什么">${escapeHtml(state.prompt)}</textarea>
        <button class="send">${icon("send")}</button>
      </form>
    </div>`;
}

function qrSrc(data) {
  return `https://api.qrserver.com/v1/create-qr-code/?size=320x320&margin=8&data=${encodeURIComponent(data)}`;
}

function renderPair() {
  const url = state.pairUrl || "";
  const totp = state.totpUri || "";
  return `
    <div class="pair">
      <h1>用手机连这台电脑</h1>
      <p>先扫上面的链接，再用 Google Authenticator / 1Password / 系统密码扫下面的验证器。两步都齐了才能操控。</p>
      <div class="group-label">1. 手机打开这个链接</div>
      <div class="qr-wrap">${url ? `<img alt="phone url" src="${qrSrc(url)}">` : "正在生成…"}</div>
      <div class="url-box">${escapeHtml(url)}</div>
      <div class="group-label">2. 验证器扫这个码</div>
      <div class="qr-wrap">${totp ? `<img alt="totp" src="${qrSrc(totp)}">` : ""}</div>
      <div class="url-box">${escapeHtml(state.totpSecret)}</div>
      <p class="hint">Authenticator 里应出现「grok-codex」。手机打开链接后输入 6 位动态码。本机浏览器不用验证码。</p>
      <p class="hint">${escapeHtml(state.host || "")}</p>
      <button class="fab" id="enter-list" style="position:static;margin-top:12px">打开会话列表</button>
    </div>`;
}

function renderLogin() {
  return `
    <div class="pair">
      <h1>授权访问这台电脑</h1>
      <p>输入 Google Authenticator 里 grok-codex 的 6 位动态码。光有链接不够。</p>
      <form id="login-form">
        <input class="totp-input" id="totp" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="000000" value="${escapeHtml(state.totpCode)}" />
        <label class="remember"><input type="checkbox" id="remember" ${state.remember ? "checked" : ""}/> 记住这台手机 7 天</label>
        ${state.loginError ? `<div class="err">${escapeHtml(state.loginError)}</div>` : ""}
        <button class="fab" style="position:static;margin-top:16px" type="submit">授权并进入</button>
      </form>
    </div>`;
}

function render() {
  if (state.view === "pair") app.innerHTML = renderPair();
  else if (state.view === "login") app.innerHTML = renderLogin();
  else if (state.view === "chat") app.innerHTML = renderChat();
  else if (state.view === "new") app.innerHTML = renderNew();
  else app.innerHTML = renderList();
  bind();
  if (state.view === "chat") scrollThread();
}

function bind() {
  const q = document.getElementById("q");
  if (q) {
    q.addEventListener("input", () => {
      state.query = q.value;
      clearTimeout(bind._t);
      bind._t = setTimeout(loadSessions, 180);
    });
  }
  document.querySelectorAll("[data-open]").forEach((el) => {
    el.addEventListener("click", () => openSession(el.getAttribute("data-open")));
  });
  const enter = document.getElementById("enter-list");
  if (enter) enter.addEventListener("click", () => {
    location.hash = "";
    state.view = "list";
    render();
    loadSessions();
  });
  const logout = document.getElementById("logout");
  if (logout) logout.addEventListener("click", async () => {
    await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
    state.view = isLocalHost() ? "pair" : "login";
    render();
  });
  const loginForm = document.getElementById("login-form");
  if (loginForm) {
    const totp = document.getElementById("totp");
    if (totp) {
      totp.focus();
      totp.addEventListener("input", () => {
        state.totpCode = totp.value.replace(/\D/g, "").slice(0, 6);
        totp.value = state.totpCode;
      });
    }
    const rem = document.getElementById("remember");
    if (rem) rem.addEventListener("change", () => {
      state.remember = rem.checked;
    });
    loginForm.addEventListener("submit", (ev) => {
      ev.preventDefault();
      submitLogin();
    });
  }
  const neu = document.getElementById("new");
  if (neu) neu.addEventListener("click", () => {
    state.view = "new";
    state.newCwd = (state.cwds[0] && state.cwds[0].path) || "";
    state.prompt = "";
    render();
  });
  const back = document.getElementById("back");
  if (back) back.addEventListener("click", () => {
    stopLive();
    state.view = "list";
    render();
    loadSessions();
  });
  document.querySelectorAll("[data-cwd]").forEach((el) => {
    el.addEventListener("click", () => {
      state.newCwd = el.getAttribute("data-cwd");
      render();
    });
  });
  const older = document.getElementById("older");
  if (older) older.addEventListener("click", () => loadTranscript(true));
  const stop = document.getElementById("stop");
  if (stop) stop.addEventListener("click", cancelRun);
  const form = document.getElementById("composer");
  const ta = document.getElementById("prompt");
  if (ta) {
    ta.addEventListener("input", () => {
      state.prompt = ta.value;
      ta.style.height = "auto";
      ta.style.height = Math.min(140, ta.scrollHeight) + "px";
    });
  }
  if (form) {
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      sendPrompt();
    });
  }
}

function scrollThread() {
  const thread = document.getElementById("thread");
  if (thread) thread.scrollTop = thread.scrollHeight;
}

async function loadSessions() {
  state.loading = true;
  try {
    const data = await api(`/api/sessions?q=${encodeURIComponent(state.query)}`);
    state.sessions = data.sessions || [];
    state.cwds = data.cwds || [];
    state.error = "";
  } catch (err) {
    state.error = err.message || "加载失败";
  } finally {
    state.loading = false;
    if (state.view === "list") render();
  }
}

async function openSession(id) {
  state.view = "chat";
  state.items = [];
  state.session = state.sessions.find((s) => s.id === id) || { id };
  state.nextBefore = null;
  render();
  await loadTranscript(false);
  startLive();
}

async function loadTranscript(older) {
  if (!state.session) return;
  const sid = state.session.id;
  const q = older && state.nextBefore != null ? `?before=${state.nextBefore}` : "";
  try {
    const data = await api(`/api/sessions/${sid}/transcript${q}`);
    state.session = data.session;
    state.fileSize = data.file_size;
    state.nextBefore = data.next_before;
    if (older) state.items = (data.items || []).concat(state.items);
    else state.items = data.items || [];
    state.cursor = data.cursor || data.file_size || state.fileSize;
    render();
  } catch (err) {
    state.error = err.message;
    render();
  }
}

let liveTimer = null;
let runSource = null;

function stopLive() {
  if (liveTimer) {
    clearInterval(liveTimer);
    liveTimer = null;
  }
}

async function pollLive() {
  if (state.view !== "chat" || !state.session || !state.session.id) return;
  const sid = state.session.id;
  const since = state.cursor || state.fileSize || 0;
  try {
    const data = await api(`/api/sessions/${sid}/sync?since=${since}`);
    if (data.session) {
      state.session = Object.assign({}, state.session, data.session);
    }
    if (typeof data.cursor === "number") state.cursor = data.cursor;
    if (typeof data.file_size === "number") state.fileSize = data.file_size;
    if (data.items && data.items.length) {
      mergeItems(data.items);
      patchThread();
    } else {
      const banner = document.querySelector(".banner");
      if (banner) {
        banner.className = "banner" + (state.session.live ? " warn" : "");
        banner.textContent = bannerText(state.session);
      }
    }
  } catch (_) {}
}

function startLive() {
  stopLive();
  if (!state.session) return;
  pollLive();
  liveTimer = setInterval(pollLive, 700);
}

function mergeItems(incoming) {
  incoming.forEach((item) => {
    if (item.kind === "tool" && item.tool && item.tool.id) {
      const existing = state.items.find((x) => x.kind === "tool" && x.tool && x.tool.id === item.tool.id);
      if (existing) {
        Object.assign(existing.tool, item.tool);
        existing.text = item.text;
        return;
      }
    }
    const last = state.items[state.items.length - 1];
    if (last && last.kind === item.kind && item.kind !== "tool") {
      const a = last.text || "";
      const b = item.text || "";
      if (!b || a === b || a.endsWith(b)) return;
      if (b.startsWith(a)) {
        last.text = b;
        return;
      }
      last.text = a + b;
      return;
    }
    state.items.push(item);
  });
}

function streamEventToItem(event) {
  const type = event.type;
  if (type === "text") return { kind: "assistant", text: event.data || "" };
  if (type === "thought") return { kind: "thought", text: event.data || "" };
  if (type === "tool_call") {
    return {
      kind: "tool",
      text: event.title || event.toolName || "tool",
      tool: {
        id: event.toolCallId,
        name: event.toolName || event.title || "tool",
        title: event.title || "",
        status: event.status || "in_progress",
        detail: (event.rawInput && (event.rawInput.target_file || event.rawInput.path || event.rawInput.command)) || "",
      },
    };
  }
  if (type === "tool_call_update" && event.toolCallId) {
    return {
      kind: "tool",
      text: event.title || "",
      tool: {
        id: event.toolCallId,
        name: event.toolName || event.title || "tool",
        title: event.title || "",
        status: event.status || "",
        detail: "",
      },
    };
  }
  return null;
}

async function sendPrompt() {
  const text = (state.prompt || "").trim();
  if (!text || state.running) return;
  const isNew = state.view === "new" || !state.session;
  state.items.push({ kind: "user", text });
  state.prompt = "";
  state.running = true;
  if (isNew) {
    state.view = "chat";
    state.session = state.session || { title: text.slice(0, 32), cwd: state.newCwd };
  }
  render();
  startLive();
  try {
    const payload = { prompt: text };
    if (!isNew && state.session && state.session.id) payload.session_id = state.session.id;
    if (state.newCwd && isNew) payload.cwd = state.newCwd;
    if (state.session && state.session.cwd) payload.cwd = payload.cwd || state.session.cwd;
    const data = await api("/api/prompt", { method: "POST", body: JSON.stringify(payload) });
    if (data.session_id) {
      state.session = Object.assign({}, state.session, { id: data.session_id });
    }
    if (data.injected) {
      state.running = false;
      patchThread();
      return;
    }
    state.runId = data.run_id;
    if (data.run_id) listenRun(data.run_id);
  } catch (err) {
    state.running = false;
    state.items.push({ kind: "assistant", text: "发送失败: " + err.message });
    render();
  }
}

function listenRun(runId) {
  if (runSource) runSource.close();
  runSource = new EventSource(`/api/runs/${runId}/events`);
  runSource.onmessage = (ev) => {
    const event = JSON.parse(ev.data);
    if (event.type === "ping") return;
    if (event.type === "end") {
      state.running = false;
      if (event.sessionId) {
        state.session = Object.assign({}, state.session, { id: event.sessionId });
        startLive();
      }
      if (event.error && !event.ok) {
        state.items.push({ kind: "assistant", text: event.error });
      }
      render();
      runSource.close();
      return;
    }
    const item = streamEventToItem(event);
    if (item) {
      mergeItems([item]);
      patchThread();
    }
  };
  runSource.onerror = () => {};
}

async function cancelRun() {
  if (!state.runId) return;
  try {
    await api(`/api/runs/${state.runId}/cancel`, { method: "POST", body: "{}" });
  } catch (_) {}
}

function setupViewport() {
  const vp = window.visualViewport;
  if (!vp) return;
  const apply = () => {
    const kb = Math.max(0, window.innerHeight - vp.height - vp.offsetTop);
    document.documentElement.style.setProperty("--kb", kb + "px");
  };
  vp.addEventListener("resize", apply);
  vp.addEventListener("scroll", apply);
  apply();
}

async function submitLogin() {
  const code = (state.totpCode || "").replace(/\D/g, "");
  if (code.length !== 6) {
    state.loginError = "请输入 6 位动态码";
    render();
    return;
  }
  try {
    const res = await fetch("/api/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code,
        k: state.token,
        remember: state.remember,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      state.loginError = data.error || "验证失败";
      render();
      return;
    }
    state.loginError = "";
    state.totpCode = "";
    state.view = "list";
    render();
    loadSessions();
  } catch (err) {
    state.loginError = err.message || "网络失败";
    render();
  }
}

async function boot() {
  setupViewport();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  if (wantPair() && isLocalHost()) {
    state.view = "pair";
    render();
    try {
      const meta = await fetch("/api/pair-url", { credentials: "same-origin" }).then((r) => r.json());
      state.pairUrl = meta.url;
      state.host = `${meta.lan}:${meta.port}`;
      state.totpUri = meta.totp_uri || "";
      state.totpSecret = meta.totp_secret || "";
    } catch (_) {}
    render();
    return;
  }
  try {
    const meta = await fetch("/api/meta", { credentials: "same-origin" }).then((r) => r.json());
    if (meta.authed) {
      state.view = "list";
      render();
      loadSessions();
      return;
    }
  } catch (_) {}
  state.view = "login";
  render();
}

boot();
setInterval(() => {
  if (state.view === "list") {
    if (document.activeElement && document.activeElement.id === "q") return;
    loadSessions();
  }
}, 8000);
