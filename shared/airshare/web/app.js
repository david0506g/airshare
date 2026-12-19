/* ==========================================================================
   Paper-plane web client — no framework, no build step, no external resources.
   ========================================================================== */
(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const S = {
    data: null,
    session: null,
    selectedPeerId: null,
    lastTargetName: "",
    pendingPeerSelection: "",
    files: [],
    sending: false,
    outgoingFiles: new Map(),
    uploading: new Set(),
    uploadBlocked: new Set(),
    filesFingerprint: "",
    historyExpanded: false,
    historyFingerprint: "",
    dismissedPending: new Set(),
    seenCompleted: new Set(),
    seenDeclined: new Set(),
    initialized: false,
    pollBusy: false,
    pollTimer: null,
    sessionPaused: false,
    pollFailures: 0,
    modalOpen: null,
    focusBeforeModal: null,
    requestTransferId: null,
    requestBusy: false,
    inviteIndex: 0,
    invitePhoneId: "",
    guestToken: "",
    guestRegistering: false,
    phoneSharesBusy: false,
    phoneShares: [],
    phoneHubBusy: false,
    phoneHubOpen: false,
    phoneHubTimer: null,
    loading: false,
  };

  const STATUS_TEXT = {
    starting: "准备中",
    offering: "联系中",
    waiting: "等待确认",
    accepted: "准备传输",
    uploading: "发送中",
    receiving: "接收中",
    completed: "已完成",
    declined: "已拒绝",
    canceled: "已取消",
    failed: "未完成",
    expired: "已过期",
    pending: "待确认",
  };
  const ACTIVE_OUT = new Set(["starting", "offering", "waiting", "accepted", "uploading"]);
  const ACTIVE_IN = new Set(["pending", "accepted", "receiving"]);

  // ------------------------------------------------------------------ utilities
  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  function formatBytes(value) {
    const size = Number(value) || 0;
    if (size < 1024) return `${size} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let amount = size / 1024;
    let index = 0;
    while (amount >= 1024 && index < units.length - 1) {
      amount /= 1024;
      index += 1;
    }
    const digits = amount >= 100 ? 0 : amount >= 10 ? 1 : 2;
    return `${amount.toFixed(digits).replace(/\.0+$/, "")} ${units[index]}`;
  }

  function initials(name) {
    const clean = String(name || "?").trim();
    return Array.from(clean)[0] || "?";
  }

  function toneFor(value) {
    let hash = 0;
    const text = String(value || "");
    for (let i = 0; i < text.length; i += 1) hash = (hash * 31 + text.charCodeAt(i)) >>> 0;
    return hash % 8;
  }

  function avatarHtml(name, id, extraClass = "") {
    return `<span class="avatar tone-${toneFor(id || name)} ${extraClass}">${esc(initials(name))}</span>`;
  }

  function platformIcon(platform) {
    const value = String(platform || "").toLowerCase();
    if (value.includes("ios") || value.includes("android") || value.includes("phone")) return "i-phone";
    if (value.includes("linux")) return "i-devices";
    return "i-laptop";
  }

  function svgIcon(name, cls = "icon") {
    return `<svg class="${cls}" aria-hidden="true"><use href="#${name}"></use></svg>`;
  }

  function relativeTime(timestamp) {
    if (!timestamp) return "";
    const then = new Date(Number(timestamp) * 1000);
    const diff = Date.now() - then.getTime();
    if (diff < 45 * 1000) return "刚刚";
    if (diff < 60 * 60 * 1000) return `${Math.max(1, Math.floor(diff / 60000))} 分钟前`;
    const today = new Date();
    const sameDay = then.toDateString() === today.toDateString();
    const hhmm = then.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
    if (sameDay) return `今天 ${hhmm}`;
    const yesterday = new Date(today);
    yesterday.setDate(today.getDate() - 1);
    if (then.toDateString() === yesterday.toDateString()) return `昨天 ${hhmm}`;
    if (then.getFullYear() === today.getFullYear()) return `${then.getMonth() + 1} 月 ${then.getDate()} 日`;
    return `${then.getFullYear()}/${then.getMonth() + 1}/${then.getDate()}`;
  }

  function expiryText(epoch) {
    if (!epoch) return "5 分钟内有效";
    const seconds = Math.max(0, Number(epoch) - Date.now() / 1000);
    if (seconds <= 0) return "已过期";
    const minutes = Math.ceil(seconds / 60);
    return `约 ${minutes} 分钟内有效`;
  }

  function fileCountText(count) {
    return `${count} 个文件`;
  }

  function extOf(name) {
    const parts = String(name || "").split(".");
    return parts.length > 1 ? parts.pop().slice(0, 5).toLowerCase() : "";
  }

  function fileIcon(name) {
    return svgIcon("i-file");
  }

  function statusClass(status) {
    return ["completed", "failed", "declined", "canceled", "expired"].includes(status)
      ? `status-${status}`
      : "status-completed";
  }

  function selectedPeer() {
    if (!S.data || !S.selectedPeerId) return null;
    return S.data.peers.find((peer) => peer.id === S.selectedPeerId && peer.online) || null;
  }

  function activeOutgoing() {
    if (!S.data) return [];
    return S.data.outgoing.filter((item) => ACTIVE_OUT.has(item.status));
  }

  function hasLiveOutgoing() {
    return activeOutgoing().length > 0;
  }

  function isSmallScreen() {
    return window.matchMedia("(max-width: 680px)").matches;
  }

  function setButtonBusy(button, busy, label = "处理中…") {
    if (!button) return;
    if (busy) {
      if (!button.dataset.originalHtml) button.dataset.originalHtml = button.innerHTML;
      button.disabled = true;
      button.classList.add("loading");
      button.innerHTML = `<span class="spinner"></span><span>${esc(label)}</span>`;
    } else {
      if (button.dataset.originalHtml) {
        button.innerHTML = button.dataset.originalHtml;
        delete button.dataset.originalHtml;
      }
      button.classList.remove("loading");
      button.disabled = false;
    }
  }

  function toast(message, type = "success", duration = 4300) {
    const stack = $("#toast-stack");
    if (!stack) return;
    const existing = $$(".toast", stack).some((node) => node.dataset.message === message);
    if (existing) return;
    const icon = type === "error" ? "i-x" : type === "warn" ? "i-clock" : "i-check";
    const node = document.createElement("div");
    node.className = `toast ${type === "error" ? "toast-error" : type === "warn" ? "toast-warn" : ""}`;
    node.dataset.message = message;
    node.innerHTML = `${svgIcon(icon)}<span>${esc(message)}</span>`;
    stack.appendChild(node);
    window.setTimeout(() => {
      node.classList.add("leaving");
      window.setTimeout(() => node.remove(), 240);
    }, duration);
  }

  class ApiError extends Error {
    constructor(message, status, body) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.body = body;
    }
  }

  async function api(path, options = {}) {
    const { method = "GET", json, body, headers: extraHeaders, timeout } = options;
    const headers = new Headers(extraHeaders || {});
    if (method !== "GET" && method !== "HEAD") headers.set("X-AirShare-Request", "1");
    let payload = body;
    if (json !== undefined) {
      headers.set("Content-Type", "application/json");
      payload = JSON.stringify(json);
    }
    const controller = timeout ? new AbortController() : null;
    const timer = controller ? window.setTimeout(() => controller.abort(), timeout) : null;
    let response;
    try {
      response = await fetch(path, {
        method,
        headers,
        body: payload,
        credentials: "same-origin",
        cache: "no-store",
        signal: controller ? controller.signal : undefined,
      });
    } finally {
      if (timer) window.clearTimeout(timer);
    }
    const text = await response.text();
    let data = null;
    if (text) {
      try { data = JSON.parse(text); } catch { data = null; }
    }
    if (!response.ok) {
      const message = (data && data.error) || `请求失败（HTTP ${response.status}）`;
      if (response.status === 401 && !path.startsWith("/api/session")) {
        showLogin("访问已过期，请重新输入访问码。");
      }
      throw new ApiError(message, response.status, data);
    }
    return data || {};
  }

  // ------------------------------------------------------------------ boot
  async function init() {
    bindEvents();
    const joinMessage = pendingJoinMessage();
    stripJoinQuery();
    try {
      const session = await fetch("/api/session", { credentials: "same-origin", cache: "no-store" }).then((r) => r.json());
      S.session = session;
      if (session.authenticated) {
        showApp();
        await refreshState();
      } else {
        showLogin(joinMessage);
      }
    } catch (error) {
      showLogin("无法连接到 纸飞机。请确认程序仍在运行，然后刷新页面。");
    }
  }

  function pendingJoinMessage() {
    const params = new URLSearchParams(window.location.search);
    if (params.get("join") === "invalid") return "这张加入链接已失效，请重新扫描电脑上的二维码。";
    if (params.get("join") === "missing") return "加入链接不完整，请重新扫描二维码。";
    return "";
  }

  function stripJoinQuery() {
    const params = new URLSearchParams(window.location.search);
    if (!params.has("join")) return;
    params.delete("join");
    const query = params.toString();
    window.history.replaceState(null, "", window.location.pathname + (query ? `?${query}` : ""));
  }

  function showLogin(message = "") {
    S.sessionPaused = true;
    clearPollTimer();
    const login = $("#login-view");
    const app = $("#app");
    login.hidden = false;
    app.hidden = true;
    document.body.classList.remove("modal-open");
    closeModal(true);
    const name = (S.session && S.session.device_name) || "这台设备";
    $("#login-lede").textContent = `输入「${name}」屏幕上显示的 6 位访问码，即可开始收发文件。`;
    if (message) showFormError("login-error", message);
    else hideFormError("login-error");
    window.setTimeout(() => {
      const input = $("#login-code");
      if (input && !input.disabled) input.focus();
    }, 80);
  }

  function showApp() {
    S.sessionPaused = false;
    $("#login-view").hidden = true;
    $("#app").hidden = false;
    hideFormError("login-error");
  }

  async function submitLogin(event) {
    event.preventDefault();
    if (S.loading) return;
    const input = $("#login-code");
    const code = input.value.replace(/\D/g, "").slice(0, 6);
    input.value = code;
    if (code.length !== 6) {
      showFormError("login-error", "请输入完整的 6 位访问码。");
      input.focus();
      return;
    }
    const button = $("#login-submit");
    S.loading = true;
    hideFormError("login-error");
    setButtonBusy(button, true, "正在验证…");
    try {
      await api("/api/session/unlock", { method: "POST", json: { code } });
      S.sessionPaused = false;
      showApp();
      input.value = "";
      S.loading = false;
      setButtonBusy(button, false);
      await refreshState();
      toast("已加入 纸飞机");
    } catch (error) {
      S.loading = false;
      setButtonBusy(button, false);
      showFormError("login-error", error.message || "访问码不正确");
      input.select();
      input.closest("form")?.classList.remove("shake");
      // Force a reflow so the class can be re-applied.
      void input.offsetWidth;
      input.closest("form")?.classList.add("shake");
    }
  }

  function setSendHint(text) {
    const hint = $("#send-hint");
    if (hint) hint.textContent = text;
  }

  function showFormError(id, message) {
    const node = $(`#${id}`);
    if (!node) return;
    node.textContent = message;
    node.hidden = false;
  }

  function hideFormError(id) {
    const node = $(`#${id}`);
    if (!node) return;
    node.hidden = true;
    node.textContent = "";
  }

  // ------------------------------------------------------------------ polling / state
  function schedulePoll(delay = null) {
    clearPollTimer();
    if (S.sessionPaused) return;
    const wait = delay || (document.hidden ? 3000 : S.uploading.size ? 700 : 1400);
    S.pollTimer = window.setTimeout(refreshState, wait);
  }

  function clearPollTimer() {
    if (S.pollTimer) {
      window.clearTimeout(S.pollTimer);
      S.pollTimer = null;
    }
  }

  async function refreshState() {
    if (S.pollBusy || S.sessionPaused) return;
    S.pollBusy = true;
    try {
      const data = await api("/api/state");
      S.data = data;
      S.pollFailures = 0;
      hideOfflineBanner();
      applyState(data);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        S.sessionPaused = true;
      } else {
        S.pollFailures += 1;
        if (S.pollFailures >= 2) showOfflineBanner();
      }
    } finally {
      S.pollBusy = false;
      schedulePoll(S.uploading.size ? 650 : null);
    }
  }

  function applyState(data) {
    document.documentElement.classList.toggle("remote-mode", !data.local);
    if (!data.local && data.device) {
      // A scanned phone is a guest of this computer. Keep the phone page
      // focused on the computer it scanned instead of showing unrelated peers.
      data.peers = [{
        id: "__host__",
        name: data.device.name || "这台电脑",
        platform: "电脑",
        online: true,
        host: true
      }];
      S.selectedPeerId = "__host__";
      // The host's incoming/outgoing queue is not the phone's queue. Showing it
      // here makes the sending phone ask itself to accept its own upload.
      data.incoming = [];
      data.outgoing = [];
    }
    const peers = new Set((data.peers || []).filter((p) => p.online).map((p) => p.id));
    if (S.pendingPeerSelection && peers.has(S.pendingPeerSelection)) {
      S.selectedPeerId = S.pendingPeerSelection;
      S.pendingPeerSelection = "";
    }
    if (S.selectedPeerId && !peers.has(S.selectedPeerId)) {
      S.selectedPeerId = null;
      if (S.initialized) toast("之前选择的设备离线了，请重新选择", "warn");
      renderSelection();
    }

    const outgoing = data.outgoing || [];
    const incoming = data.incoming || [];
    const pending = incoming.filter((item) => item.status === "pending");
    for (const id of Array.from(S.dismissedPending)) {
      if (!pending.some((item) => item.id === id)) S.dismissedPending.delete(id);
    }
    for (const item of outgoing) {
      if (["completed", "declined", "canceled", "expired"].includes(item.status)) {
        S.outgoingFiles.delete(item.id);
        S.uploadBlocked.delete(item.id);
      }
      if (S.initialized && !S.seenDeclined.has(item.id) && ["declined", "expired"].includes(item.status)) {
        toast(item.status === "declined"
          ? `「${item.peer_name}」没有接收这次传输`
          : "接收确认已过期，文件没有发送", "warn");
        S.seenDeclined.add(item.id);
      }
    }
    for (const item of incoming) {
      if (item.status === "completed" && !S.seenCompleted.has(item.id)) {
        if (S.initialized) {
          toast(S.data.local
            ? `「${item.peer_name}」发来的文件已收到`
            : `文件已保存到电脑，可在最近传输中下载到本机`);
        }
        S.seenCompleted.add(item.id);
      }
    }

    renderAll();
    if (!data.local) {
      ensureGuestToken().then(refreshPhoneShares).catch(() => {});
    }
    if (S.modalOpen === "invite") renderPhoneHub();
    maybeAutoUpload();
    if (!S.initialized) {
      S.initialized = true;
      // Seed after the first render, so existing history does not toast.
      for (const item of incoming) if (item.status === "completed") S.seenCompleted.add(item.id);
      for (const item of outgoing) if (["declined", "expired"].includes(item.status)) S.seenDeclined.add(item.id);
    }
    maybeOpenRequest();
    if (S.modalOpen === "request" && S.requestTransferId) {
      const current = pending.find((item) => item.id === S.requestTransferId);
      if (!current) closeModal(false);
    }
  }

  function renderAll() {
    renderHeader();
    renderPeers();
    renderSelection();
    renderActivity();
    renderHistory();
  }

  function showOfflineBanner() {
    const banner = $("#offline-banner");
    if (banner) banner.hidden = false;
    const pill = $("#network-pill");
    if (pill) pill.classList.add("is-offline");
  }

  function hideOfflineBanner() {
    const banner = $("#offline-banner");
    if (banner) banner.hidden = true;
    const pill = $("#network-pill");
    if (pill) pill.classList.remove("is-offline");
  }

  // ------------------------------------------------------------------ render header / peers
  function renderHeader() {
    if (!S.data) return;
    const device = S.data.device || {};
    const peers = (S.data.peers || []).filter((p) => p.online);
    $("#self-name").textContent = device.name || "我的设备";
    $("#self-platform").textContent = device.platform || "电脑";
    $("#self-avatar").textContent = initials(device.name);
    $("#app-version").textContent = `v${(S.data.app && S.data.app.version) || "0.1.0"}`;
    const label = $("#network-label");
    const hiddenSuffix = device.hidden ? " · 隐身中" : "";
    if (S.data.local) {
      const hasNetwork = Boolean(device.lan_urls && device.lan_urls.length);
      label.textContent = (peers.length
        ? `${peers.length} 台设备在线`
        : hasNetwork ? "正在寻找附近设备" : "未检测到局域网") + hiddenSuffix;
    } else {
      label.textContent = `已加入 ${device.name || "这台电脑"}${hiddenSuffix}`;
    }
    const invite = $("#invite-btn");
    if (invite) invite.hidden = !S.data.local;
    const disconnect = $("#disconnect-top");
    if (disconnect) disconnect.hidden = Boolean(S.data.local);
    const pending = (S.data.incoming || []).filter((item) => item.status === "pending").length;
    document.title = pending ? `(${pending}) 纸飞机 · 有新的接收请求` : "纸飞机 · 把文件轻轻送过去";
  }

  function renderPeers() {
    if (!S.data) return;
    const peers = (S.data.peers || []).filter((p) => p.online);
    $("#peer-count").textContent = String(peers.length);
    const list = $("#peer-list");
    if (!peers.length) {
      list.innerHTML = `
        <div class="peers-empty">
          <span class="empty-art">${svgIcon("i-wifi")}</span>
          <div><strong>附近还没有设备</strong><p>让对方也打开 纸飞机。自动发现需要两台设备在同一个 Wi-Fi、热点或蓝牙网络里。</p></div>
        </div>`;
    } else {
      list.innerHTML = peers.map((peer) => {
        const selected = peer.id === S.selectedPeerId;
        const manual = peer.manual ? `<span class="dot"></span>已保存` : "";
        const isTv = String(peer.platform || "").toLowerCase() === "tv";
        const platformLabel = isTv ? "Android TV" : (peer.platform || "设备");
        return `
          <div class="peer-card ${selected ? "selected" : ""}" role="button" tabindex="0" data-peer-id="${esc(peer.id)}" aria-pressed="${selected}" aria-label="${isTv ? "打开电视控制" : "选择"} ${esc(peer.name)}" title="${esc(peer.address || peer.name)}">
            ${avatarHtml(peer.name, peer.id)}
            <span class="peer-main">
              <span class="peer-name">${esc(peer.name)}</span>
              <span class="peer-sub">${svgIcon(platformIcon(peer.platform), "icon peer-platform-icon")}${esc(platformLabel)}${manual}</span>
            </span>
            ${isTv
              ? `<span class="peer-tv-action">打开控制</span>`
              : (selected
                ? `<span class="peer-check">${svgIcon("i-check")}</span>`
                : `<button class="peer-forget" type="button" data-action="forget-peer" title="移除已保存的设备" aria-label="移除 ${esc(peer.name)}"${peer.manual ? "" : " hidden"}>${svgIcon("i-x")}</button>`)}
            ${svgIcon("i-arrow-right", "icon peer-arrow")}
          </div>`;
      }).join("");
    }
    const discoveryError = S.data.discovery_error || "";
    $("#peer-hint").textContent = peers.some((p) => p.host)
      ? "点击这台电脑即可把文件直接传到电脑；电脑确认后开始传输。"
      : peers.length
      ? "点击设备即可选中。接收方确认后，文件才会开始传输。"
      : discoveryError
        ? `${discoveryError}。也可以点“手动添加设备”填写对方地址。`
        : "没看到设备？确认对方也打开了 纸飞机，并连接到同一个网络。";

    const peer = selectedPeer();
    const pill = $("#target-pill");
    const banner = $("#target-banner");
    if (peer) {
      pill.classList.add("has-target");
      pill.innerHTML = `<span class="target-avatar-mini">${esc(initials(peer.name))}</span><span>${esc(peer.name)}</span>`;
      banner.hidden = false;
      $("#target-avatar").textContent = initials(peer.name);
      $("#target-name").textContent = peer.name;
    } else {
      pill.classList.remove("has-target");
      pill.innerHTML = `<span class="target-empty">${isMacShell() ? "从菜单栏选择附近设备" : "先选择一台设备"}</span>`;
      banner.hidden = true;
    }
  }

  // ------------------------------------------------------------------ render local selection
  function renderSelection(force = false) {
    const peer = selectedPeer();
    if (peer) S.lastTargetName = peer.name;
    const targetTitle = $("#compose-target");
    if (targetTitle) {
      targetTitle.textContent = S.lastTargetName ? `给 ${S.lastTargetName}` : "";
    }
    const total = S.files.reduce((sum, item) => sum + item.file.size, 0);
    const count = S.files.length;
    const active = hasLiveOutgoing();
    const fingerprint = `${count}|${total}|${S.files.map((item) => `${item.path}:${item.file.size}:${item.file.lastModified}`).join(",")}`;
    const queue = $("#file-queue");
    if (force || fingerprint !== S.filesFingerprint) {
      S.filesFingerprint = fingerprint;
      if (count) {
        queue.hidden = false;
        $("#queue-summary").textContent = `${fileCountText(count)} · ${formatBytes(total)}`;
        $("#queue-list").innerHTML = S.files.map((entry, index) => `
          <li class="queue-item">
            <span class="file-type">${fileIcon(entry.file.name)}</span>
            <span class="queue-item-main">
              <span class="queue-item-name" title="${esc(entry.path)}">${esc(entry.path)}</span>
              <span class="queue-item-size">${formatBytes(entry.file.size)}${entry.path !== entry.file.name ? " · 文件夹" : ""}</span>
            </span>
            <button class="queue-remove" type="button" data-remove-index="${index}" aria-label="移除 ${esc(entry.file.name)}">${svgIcon("i-x")}</button>
          </li>`).join("");
      } else {
        queue.hidden = true;
        $("#queue-list").innerHTML = "";
      }
    }
    $("#total-size").textContent = formatBytes(total);
    $("#file-count").textContent = count ? `${fileCountText(count)}${peer ? "" : " · 等待选择设备"}` : "尚未选择文件";
    const dropzone = $("#dropzone");
    const disabled = active || S.sending;
    dropzone.classList.toggle("disabled", disabled);
    dropzone.setAttribute("aria-disabled", disabled ? "true" : "false");
    const sendButton = $("#send-btn");
    sendButton.disabled = !peer || !count || active || S.sending;
    let hint = "对方确认后开始传输";
    let warn = false;
    if (!peer) {
      hint = isMacShell() ? "从菜单栏选择附近设备，再放入文件" : "先选择附近的设备，再放入文件";
      warn = count > 0;
    } else if (!count) {
      hint = `已选择「${peer.name}」，放入文件即可发送`;
    } else if (active) {
      hint = "有一项传输正在进行，完成后再发送下一批";
      warn = true;
    } else if (S.sending) {
      hint = "正在向对方发出接收请求…";
    }
    const hintNode = $("#send-hint");
    hintNode.textContent = hint;
    hintNode.classList.toggle("warn", warn);
  }

  // ------------------------------------------------------------------ activity
  function activeIncoming() {
    if (!S.data) return [];
    return (S.data.incoming || []).filter((item) => ACTIVE_IN.has(item.status));
  }

  function visibleOutgoing() {
    if (!S.data) return [];
    return (S.data.outgoing || []).filter((item) => ACTIVE_OUT.has(item.status) || (item.status === "failed" && S.outgoingFiles.has(item.id)));
  }

  function activityTitle(item) {
    if (item.direction === "in") {
      return `<strong>${esc(item.peer_name)}</strong><span>发来 ${item.file_count} 个文件</span>`;
    }
    return `<strong>发送给 ${esc(item.peer_name)}</strong><span>${item.file_count} 个文件</span>`;
  }

  function fileChips(item) {
    const files = item.files || [];
    if (!files.length) return "";
    const shown = files.slice(0, 2).map((file) => `<span class="transfer-file-chip">${svgIcon("i-file")}${esc(file.relative_path || file.name)}</span>`);
    if (files.length > 2) shown.push(`<span class="transfer-file-chip">还有 ${files.length - 2} 个文件</span>`);
    return `<div class="transfer-files">${shown.join("")}</div>`;
  }

  function progressHtml(item, outgoing = false) {
    const percent = Math.max(0, Math.min(100, Number(item.progress) || 0));
    return `
      <div class="progress-wrap">
        <div class="progress-track"><div class="progress-fill" style="width:${percent}%"></div></div>
        <div class="progress-meta"><span>${esc(formatBytes(item.transferred))} / ${esc(formatBytes(item.total_size))}</span><strong>${percent}%</strong></div>
      </div>`;
  }

  function renderActivity() {
    if (!S.data) return;
    const incoming = activeIncoming();
    const outgoing = visibleOutgoing();
    const pending = incoming.filter((item) => item.status === "pending").length;
    const activityNote = $("#activity-note");
    if (pending) activityNote.textContent = `${pending} 个接收请求等待你确认`;
    else if (incoming.length + outgoing.length) activityNote.textContent = `${incoming.length + outgoing.length} 项传输进行中`;
    else activityNote.textContent = "接收请求会在这里等你确认";

    const cards = [...incoming, ...outgoing].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
    const list = $("#activity-list");
    const section = $("#activity-section");
    if (section) section.classList.toggle("activity-empty", cards.length === 0);
    if (!cards.length) {
      list.innerHTML = `<div class="empty-panel">${svgIcon("i-clock")}<span><strong>现在很安静。</strong> 发送文件后，进度和接收请求会出现在这里。</span></div>`;
      return;
    }

    list.innerHTML = cards.map((item) => {
      const isIncoming = item.direction === "in";
      const isPending = isIncoming && item.status === "pending";
      const isFailed = item.status === "failed";
      const hasLocalFiles = S.outgoingFiles.has(item.id);
      const uploadBlocked = !isIncoming && S.uploadBlocked.has(item.id);
      let label;
      if (isPending) label = `<span class="transfer-label request-label">${svgIcon("i-download")}接收请求</span>`;
      else if (isIncoming) label = `<span class="transfer-label">${svgIcon("i-arrow-down")}正在接收</span>`;
      else label = `<span class="transfer-label out">${svgIcon("i-arrow-up")}${STATUS_TEXT[item.status] || "发送中"}</span>`;

      let body = "";
      if (isPending) {
        body = `
          <div class="transfer-sub"><span>${esc(formatBytes(item.total_size))}</span><span class="dot"></span><span>${item.file_count} 个文件</span><span class="dot"></span><span class="pending-countdown">${svgIcon("i-clock")}${expiryText(item.expires_at)}</span></div>
          ${item.message ? `<div class="transfer-message">${esc(item.message)}</div>` : ""}
          ${fileChips(item)}`;
      } else if (isIncoming) {
        body = `
          <div class="transfer-sub"><span>${esc(formatBytes(item.total_size))}</span><span class="dot"></span><span>${item.file_count} 个文件</span>${item.status === "accepted" ? '<span class="dot"></span><span>准备落盘</span>' : ""}</div>
          ${progressHtml(item)}`;
      } else if (item.status === "waiting" || item.status === "offering" || item.status === "starting") {
        body = `
          <div class="transfer-sub"><span>${esc(formatBytes(item.total_size))}</span><span class="dot"></span><span>${item.file_count} 个文件</span><span class="dot"></span><span>${STATUS_TEXT[item.status] || "等待"}</span></div>
          ${item.status === "waiting" ? `<div class="transfer-sub"><span>等待「${esc(item.peer_name)}」在屏幕上点下接收</span></div>` : ""}`;
      } else if (isFailed || uploadBlocked) {
        body = `
          <div class="transfer-sub"><span>${esc(formatBytes(item.total_size))}</span><span class="dot"></span><span>${item.file_count} 个文件</span></div>
          <div class="transfer-error">${svgIcon("i-x")}<span>${esc(item.error || "发送中断，请重试")}</span></div>
          ${progressHtml(item)}`;
      } else {
        const stale = item.status === "accepted" && !hasLocalFiles && !S.uploading.has(item.id);
        body = `
          <div class="transfer-sub"><span>${esc(formatBytes(item.total_size))}</span><span class="dot"></span><span>${item.file_count} 个文件</span>${stale ? '<span class="dot"></span><span>等待此页面开始</span>' : ""}</div>
          ${progressHtml(item)}
          ${stale ? `<div class="transfer-error">${svgIcon("i-clock")}<span>页面刷新后无法继续发送这批文件，请取消后重新发送。</span></div>` : ""}`;
      }

      let actions = "";
      if (isPending) {
        actions = `<button class="btn btn-primary" type="button" data-action="review-request" data-id="${esc(item.id)}">查看请求</button>`;
      } else if (!isIncoming && (item.status === "waiting" || item.status === "offering" || item.status === "starting")) {
        actions = `<button class="btn btn-ghost" type="button" data-action="cancel-outgoing" data-id="${esc(item.id)}">取消</button>`;
      } else if (!isIncoming && (isFailed || uploadBlocked) && hasLocalFiles) {
        actions = `
          <button class="btn btn-ghost" type="button" data-action="cancel-outgoing" data-id="${esc(item.id)}">放弃</button>
          <button class="btn btn-primary" type="button" data-action="retry-outgoing" data-id="${esc(item.id)}">重试</button>`;
      } else if (!isIncoming && item.status === "accepted" && !hasLocalFiles) {
        actions = `<button class="btn btn-ghost" type="button" data-action="cancel-outgoing" data-id="${esc(item.id)}">取消</button>`;
      } else if (isIncoming && (item.status === "accepted" || item.status === "receiving")) {
        actions = `<button class="btn btn-ghost" type="button" data-action="cancel-incoming" data-id="${esc(item.id)}">停止接收</button>`;
      } else if (!isIncoming) {
        actions = `<span class="queued-label"><span class="spinner"></span>${S.uploading.has(item.id) ? "正在发送" : STATUS_TEXT[item.status] || "处理中"}</span>`;
      }

      return `
        <article class="transfer-card ${isPending ? "request" : ""} ${isFailed ? "failed" : ""} ${item.direction}" data-transfer-id="${esc(item.id)}">
          ${avatarHtml(item.peer_name, item.peer_id, "transfer-avatar")}
          <div class="transfer-main">
            <div class="transfer-top">
              <div>
                ${label}
                <div class="transfer-title">${activityTitle(item)}</div>
                ${body}
              </div>
              <div class="transfer-actions">${actions}</div>
            </div>
          </div>
        </article>`;
    }).join("");
  }

  // ------------------------------------------------------------------ history
  function renderHistory(force = false) {
    if (!S.data) return;
    const allHistory = S.data.history || [];
    const retryableIds = new Set(visibleOutgoing().map((item) => item.id));
    const history = allHistory.filter((item) => !retryableIds.has(item.id));
    const list = $("#history-list");
    const toggle = $("#toggle-history");
    const limit = 6;
    const fingerprint = JSON.stringify(history.map((item) => [
      item.id, item.status, item.downloadable, item.can_reveal, item.folder_name,
    ])) + `|${S.historyExpanded}|${S.data.local}|${Array.from(retryableIds).sort().join(",")}`;
    toggle.hidden = history.length <= limit;
    toggle.textContent = S.historyExpanded ? "收起" : "查看全部";
    if (!force && fingerprint === S.historyFingerprint) return;
    S.historyFingerprint = fingerprint;
    const visible = S.historyExpanded ? history : history.slice(0, limit);
    if (!history.length) {
      list.innerHTML = `<div class="history-empty">${svgIcon("i-clock")}<span>还没有传输记录。第一次发送后，这里会留下安静的足迹。</span></div>`;
      return;
    }
    list.innerHTML = visible.map((item) => {
      const isIncoming = item.direction === "in";
      const completed = item.status === "completed";
      const files = item.files || [];
      // On the host itself the received file is already on disk; the native
      // macOS window does not need a WebKit download. Remote phone clients do.
      const canDownload = Boolean(item.downloadable && completed && isIncoming && !S.data.local);
      const archiveHref = !canDownload ? "" : (files.length === 1
        ? `/api/incoming/${encodeURIComponent(item.id)}/files/${Number(files[0].index)}/download`
        : `/api/incoming/${encodeURIComponent(item.id)}/download.zip`);
      const downloadAction = archiveHref
        ? `<a class="btn btn-ghost" href="${archiveHref}" download title="下载到当前设备" aria-label="下载到当前设备">${svgIcon("i-download")}<span class="btn-text">下载</span></a>`
        : "";
      const revealAction = item.can_reveal && S.data.local && completed && !(S.data.device && S.data.device.managed_service)
        ? `<button class="btn btn-ghost" type="button" data-history-action="reveal" data-id="${esc(item.id)}" title="打开接收文件夹" aria-label="打开接收文件夹">${svgIcon("i-folder-open")}<span class="btn-text">文件夹</span></button>`
        : "";
      const actions = `${downloadAction}${revealAction}`;
      const details = files.length ? `
        <details class="history-details">
          <summary>${files.length} 个文件${canDownload ? " · 可下载" : ""}</summary>
          ${files.map((file) => `
            <div class="history-file">${svgIcon("i-file")}<span>${esc(file.relative_path || file.name)}</span>${canDownload ? `<a href="/api/incoming/${encodeURIComponent(item.id)}/files/${Number(file.index)}/download">下载</a>` : ""}</div>`).join("")}
        </details>` : "";
      return `
        <div class="history-row">
          <span class="history-icon ${isIncoming ? "in" : "out"}">${svgIcon(isIncoming ? "i-arrow-down" : "i-arrow-up")}</span>
          <div class="history-main">
            <div class="history-title">
              <strong>${isIncoming ? esc(item.peer_name) : `发送给 ${esc(item.peer_name)}`}</strong>
              <span>${completed ? (isIncoming ? "发来" : "发出") : (isIncoming ? "来自" : "发给")} ${item.file_count} 个文件</span>
            </div>
            <div class="history-meta">
              <span>${esc(relativeTime(item.created_at))}</span><span class="dot"></span><span>${esc(formatBytes(item.total_size))}</span>
              ${item.folder_name && completed ? `<span class="dot"></span><span>${esc(item.folder_name)}</span>` : ""}
            </div>
            ${details}
          </div>
          <div class="history-actions">
            <span class="history-status ${statusClass(item.status)}">${STATUS_TEXT[item.status] || esc(item.status)}</span>
            ${actions}
          </div>
        </div>`;
    }).join("");
  }

  // ------------------------------------------------------------------ incoming request modal
  function maybeOpenRequest() {
    if (!S.data || S.sessionPaused || S.modalOpen) return;
    if (document.documentElement.classList.contains("native-receive")) return;
    const pending = (S.data.incoming || []).filter((item) => item.status === "pending");
    if (!pending.length) return;
    const next = pending.find((item) => !S.dismissedPending.has(item.id));
    if (next) openRequest(next);
  }

  function openRequest(item) {
    S.requestTransferId = item.id;
    renderRequestContent(item);
    openModal("request");
  }

  function renderRequestContent(item) {
    const content = $("#request-content");
    const shown = (item.files || []).slice(0, 120);
    const more = (item.files || []).length - shown.length;
    content.innerHTML = `
      <p class="panel-kicker">INCOMING TRANSFER</p>
      <h2 id="request-title">有人想发送文件。</h2>
      <div class="request-sender">
        ${avatarHtml(item.peer_name, item.peer_id)}
        <div class="request-sender-main">
          <strong>${esc(item.peer_name)}</strong>
          <span>${esc(item.peer_platform || "附近设备")} · ${esc(item.peer_address || "局域网")}</span>
        </div>
        <span class="request-expiry">${svgIcon("i-clock")}${esc(expiryText(item.expires_at))}</span>
      </div>
      ${item.message ? `<div class="request-message">${esc(item.message)}</div>` : ""}
      <div class="request-summary">
        <strong>${esc(formatBytes(item.total_size))}</strong>
        <span>${item.file_count} 个文件 · ${S.data.local
          ? `接收后保存到「${esc((S.data.device && S.data.device.download_dir_name) || "AirShare")}」`
          : "接收后保存到这台电脑，可在最近传输中下载到手机"}</span>
      </div>
      <div class="request-file-list">
        ${shown.map((file) => `<div class="request-file">${svgIcon("i-file")}<span title="${esc(file.relative_path || file.name)}">${esc(file.relative_path || file.name)}</span><em>${esc(formatBytes(file.size))}</em></div>`).join("")}
        ${more > 0 ? `<div class="request-file"><span class="muted">还有 ${more} 个文件…</span></div>` : ""}
      </div>
      <p class="request-save-note">${svgIcon("i-folder")}文件会直接保存到接收文件夹；重名文件自动加 (1)，不会覆盖已有文件。只有你点下“接收文件”后，对方才能开始发送。${S.data.local ? "" : " 接收完成后，从“最近传输”把它下载到手机。"}</p>`;
  }

  async function respondRequest(accept) {
    if (!S.requestTransferId || S.requestBusy) return;
    const id = S.requestTransferId;
    S.requestBusy = true;
    const acceptButton = $("#request-accept");
    const declineButton = $("#request-decline");
    acceptButton.disabled = true;
    declineButton.disabled = true;
    const busyButton = accept ? acceptButton : declineButton;
    const oldHtml = busyButton.innerHTML;
    busyButton.innerHTML = `<span class="spinner"></span><span>${accept ? "准备中…" : "拒绝中…"}</span>`;
    try {
      await api(`/api/incoming/${encodeURIComponent(id)}/${accept ? "accept" : "decline"}`, { method: "POST" });
      closeModal(false);
      S.requestTransferId = null;
      toast(accept ? "已接受，正在准备接收文件" : "已拒绝这次传输");
      await refreshState();
    } catch (error) {
      toast(error.message || "操作失败", "error");
      if (error.status === 409 || error.status === 404) {
        closeModal(false);
        S.requestTransferId = null;
        await refreshState();
      }
    } finally {
      S.requestBusy = false;
      busyButton.innerHTML = oldHtml;
      acceptButton.disabled = false;
      declineButton.disabled = false;
    }
  }

  // ------------------------------------------------------------------ modals
  const MODAL_IDS = ["invite", "request", "add-peer", "settings"];

  function openModal(name) {
    S.focusBeforeModal = document.activeElement;
    S.modalOpen = name;
    const layer = $("#modal-layer");
    layer.hidden = false;
    document.body.classList.add("modal-open");
    MODAL_IDS.forEach((id) => { $(`#${id}-modal`).hidden = id !== name; });
    window.setTimeout(() => {
      const modal = $(`#${name}-modal`);
      if (!modal) return;
      const preferred = $("[data-autofocus]", modal);
      if (preferred) preferred.focus({ preventScroll: true });
      else modal.focus({ preventScroll: true });
    }, 40);
  }

  function closeModal(markDismissed = true) {
    if (!S.modalOpen) {
      const layer = $("#modal-layer");
      if (layer) layer.hidden = true;
      document.body.classList.remove("modal-open");
      return;
    }
    const name = S.modalOpen;
    if (name === "invite") phoneHubClose();
    if (markDismissed && name === "request" && S.requestTransferId) {
      S.dismissedPending.add(S.requestTransferId);
    }
    MODAL_IDS.forEach((id) => { const node = $(`#${id}-modal`); if (node) node.hidden = true; });
    $("#modal-layer").hidden = true;
    document.body.classList.remove("modal-open");
    S.modalOpen = null;
    if (name === "request") S.requestTransferId = null;
    document.documentElement.classList.remove("utility-mode");
    postNative("modalClosed");
    const focus = S.focusBeforeModal;
    S.focusBeforeModal = null;
    if (focus && typeof focus.focus === "function" && document.contains(focus)) {
      window.setTimeout(() => focus.focus({ preventScroll: true }), 20);
    }
  }

  async function phoneHubOpen() {
    if (S.phoneHubOpen || !S.data || !S.data.local) return;
    S.phoneHubOpen = true;
    try {
      const result = await api("/api/phone-hub/open", { method: "POST" });
      if (!result || !result.active) throw new Error("无法打开手机互传");
      if (!S.phoneHubOpen) return;
      if (S.data.device) {
        S.data.device.lan_urls = result.lan_urls || [];
        S.data.device.join_url = result.join_url || "";
        S.data.device.access_code = result.access_code || S.data.device.access_code;
      }
      renderInvite();
      S.phoneHubTimer = window.setInterval(() => {
        if (!S.phoneHubOpen) return;
        api("/api/phone-hub/touch", { method: "POST" }).catch(() => {});
      }, 2000);
    } catch (error) {
      S.phoneHubOpen = false;
      toast(error.message || "无法打开手机互传", "error");
    }
  }

  function phoneHubClose() {
    if (!S.phoneHubOpen) return;
    S.phoneHubOpen = false;
    if (S.phoneHubTimer) {
      window.clearInterval(S.phoneHubTimer);
      S.phoneHubTimer = null;
    }
    fetch("/api/phone-hub/close", {
      method: "POST",
      headers: { "X-AirShare-Request": "1" },
      credentials: "same-origin",
      keepalive: true
    }).catch(() => {});
  }

  function openInvite() {
    if (!S.data || !S.data.local) return;
    S.inviteIndex = 0;
    openModal("invite");
    renderInvite();
    phoneHubOpen();
  }

  function renderInvite() {
    if (!S.data) return;
    renderPhoneHub();
    const device = S.data.device || {};
    const urls = device.lan_urls || [];
    $("#invite-code").textContent = device.access_code || "------";
    const select = $("#address-select");
    if (!urls.length) {
      select.innerHTML = `<option>没有检测到局域网地址</option>`;
      select.disabled = true;
      $("#join-url").value = "";
      $("#qr-box").innerHTML = `<div class="muted" style="padding:20px;text-align:center;font-size:11px;line-height:1.6">请先连接 Wi-Fi、手机热点或蓝牙网络</div>`;
      $("#copy-join").disabled = true;
      return;
    }
    select.disabled = false;
    $("#copy-join").disabled = false;
    select.innerHTML = urls.map((item, index) => `<option value="${index}">${esc(item.url)}</option>`).join("");
    S.inviteIndex = Math.min(S.inviteIndex, urls.length - 1);
    select.value = String(S.inviteIndex);
    applyInviteUrl();
  }

  function applyInviteUrl() {
    if (!S.data) return;
    const urls = (S.data.device && S.data.device.lan_urls) || [];
    const item = urls[S.inviteIndex];
    if (!item) return;
    $("#join-url").value = item.join_url;
    $("#address-select").value = String(S.inviteIndex);
    const box = $("#qr-box");
    try {
      if (typeof qrcode !== "function") throw new Error("QR library missing");
      const qr = qrcode(0, "M");
      qr.addData(item.join_url);
      qr.make();
      box.innerHTML = qr.createSvgTag(5, 2, "扫码加入 纸飞机");
    } catch (error) {
      box.innerHTML = `<div class="muted" style="padding:20px;text-align:center;font-size:11px">二维码生成失败，请复制链接</div>`;
    }
  }

  async function copyJoinLink() {
    const value = $("#join-url").value;
    if (!value) return;
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(value);
        copied = true;
      }
    } catch { copied = false; }
    if (!copied) {
      try {
        const input = $("#join-url");
        input.focus();
        input.select();
        copied = document.execCommand("copy");
      } catch { copied = false; }
    }
    toast(copied ? "加入链接已复制" : "请手动选中链接复制", copied ? "success" : "warn");
  }

  function hasNativeShellBridge() {
    return Boolean(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.nativeShell);
  }

  function hasWindowsShellBridge() {
    return document.documentElement.classList.contains("win-shell") &&
      Boolean(window.chrome && window.chrome.webview && typeof window.chrome.webview.postMessage === "function");
  }

  function hasAnyNativeBridge() {
    return hasNativeShellBridge() || hasWindowsShellBridge();
  }

  function postNative(action, payload = {}) {
    const message = { action, ...payload };
    if (hasNativeShellBridge()) {
      window.webkit.messageHandlers.nativeShell.postMessage(message);
      return true;
    }
    if (hasWindowsShellBridge()) {
      window.chrome.webview.postMessage(message);
      return true;
    }
    return false;
  }

  function isWindowsShell() {
    return document.documentElement.classList.contains("win-shell");
  }

  function isMacShell() {
    return document.documentElement.classList.contains("mac-shell");
  }

  function openSettings() {
    if (!S.data) return;
    const device = S.data.device || {};
    const local = Boolean(S.data.local);
    $("#settings-local").hidden = !local;
    $("#settings-remote").hidden = local;
    if (local) {
      $("#device-name-input").value = device.name || "";
      const hiddenToggle = $("#hidden-toggle");
      if (hiddenToggle) hiddenToggle.checked = Boolean(device.hidden);
      const autoStartRow = $("#settings-autostart-row");
      if (autoStartRow) autoStartRow.hidden = !hasWindowsShellBridge();
      const serviceActions = $("#settings-service-actions");
      if (serviceActions) serviceActions.hidden = !hasNativeShellBridge();
      const logsLink = $("#settings-logs");
      if (logsLink) logsLink.hidden = !hasAnyNativeBridge();
      const donateLink = $("#settings-donate");
      if (donateLink) donateLink.hidden = !hasNativeShellBridge();
      $("#downloads-name").textContent = device.download_dir_name || "AirShare";
      const urls = device.lan_urls || [];
      $("#settings-address").textContent = urls.length ? urls.map((u) => u.url).join("  ") : "未检测到";
      $("#settings-device-id").textContent = device.id || "—";
      $("#settings-version").textContent = `v${(S.data.app && S.data.app.version) || "0.2.0"}`;
      const openFolder = $("#settings-open-folder");
      if (openFolder) {
        openFolder.hidden = Boolean(device.managed_service) && !hasWindowsShellBridge();
      }
      const changeDownloads = $("#change-downloads");
      if (changeDownloads) {
        changeDownloads.hidden = Boolean(device.managed_service) || !hasNativeShellBridge();
      }
      if (hasWindowsShellBridge()) postNative("getAutoStart");
    } else {
      $("#remote-host-name").textContent = device.name || "这台电脑";
      $("#remote-address").textContent = window.location.host;
    }
    openModal("settings");
  }

  async function saveDeviceName() {
    const input = $("#device-name-input");
    const name = input.value.trim();
    if (!name) {
      toast("设备名不能为空", "warn");
      input.focus();
      return;
    }
    const button = $("#save-name");
    setButtonBusy(button, true, "保存中…");
    try {
      const result = await api("/api/rename", { method: "POST", json: { name } });
      if (S.data && S.data.device) S.data.device.name = result.name;
      toast("设备名已更新");
      await refreshState();
    } catch (error) {
      toast(error.message || "保存失败", "error");
    } finally {
      setButtonBusy(button, false);
    }
  }

  async function logoutRemote() {
    if (!window.confirm("要断开这台设备对 纸飞机 的访问吗？")) return;
    try {
      await api("/api/session/lock", { method: "POST" });
    } catch { /* Cookie still expires with the server session. */ }
    closeModal(false);
    window.location.reload();
  }

  async function openDownloadFolder() {
    if (hasWindowsShellBridge() && postNative("openDownloads")) return;
    try {
      await api("/api/open-downloads", { method: "POST" });
      toast("已在文件管理器中打开接收文件夹");
    } catch (error) {
      toast(error.message || "无法打开文件夹", "error");
    }
  }

  // ------------------------------------------------------------------ add device
  function openAddPeer() {
    $("#peer-address").value = "";
    hideFormError("add-peer-error");
    openModal("add-peer");
    window.setTimeout(() => $("#peer-address").focus(), 60);
  }

  async function submitAddPeer(event) {
    event.preventDefault();
    const input = $("#peer-address");
    const address = input.value.trim();
    if (!address) {
      showFormError("add-peer-error", "请输入设备地址。");
      input.focus();
      return;
    }
    const button = $("#add-peer-submit");
    setButtonBusy(button, true, "连接中…");
    hideFormError("add-peer-error");
    try {
      const result = await api("/api/peers/add", { method: "POST", json: { address } });
      if (result.peer && result.peer.id) S.selectedPeerId = result.peer.id;
      closeModal(false);
      toast("设备已加入附近列表");
      await refreshState();
    } catch (error) {
      showFormError("add-peer-error", error.message || "无法连接这台设备");
    } finally {
      setButtonBusy(button, false);
    }
  }

  async function refreshPeers() {
    const button = $("#refresh-peers");
    button.classList.add("spinning");
    button.disabled = true;
    try {
      await api("/api/peers/refresh", { method: "POST" });
      window.setTimeout(refreshState, 800);
    } catch (error) {
      toast(error.message || "刷新失败", "error");
    } finally {
      window.setTimeout(() => {
        button.classList.remove("spinning");
        button.disabled = false;
      }, 900);
    }
  }

  async function forgetPeer(peerId, peerName) {
    try {
      await api(`/api/peers/${encodeURIComponent(peerId)}`, { method: "DELETE" });
      if (S.selectedPeerId === peerId) S.selectedPeerId = null;
      toast(`已移除「${peerName}」`);
      await refreshState();
    } catch (error) {
      toast(error.message || "移除失败", "error");
    }
  }

  // ------------------------------------------------------------------ files
  function addFiles(entries) {
    if (hasLiveOutgoing() || S.sending) {
      toast("有一项传输正在进行，完成后再选择下一批文件", "warn");
      return;
    }
    const existing = new Set(S.files.map((item) => `${item.path}:${item.file.size}:${item.file.lastModified}`));
    const incoming = [];
    for (const entry of entries) {
      if (!entry || !entry.file) continue;
      const path = String(entry.path || entry.file.name || "file");
      const key = `${path}:${entry.file.size}:${entry.file.lastModified}`;
      if (existing.has(key)) continue;
      existing.add(key);
      incoming.push({ file: entry.file, path });
    }
    if (!incoming.length) {
      // The native send sheet intentionally hides the queue. If the user
      // picks the same file again before auto-send fires, don't make it look
      // like the file was rejected: continue with the already queued files.
      if (isNativeSendShell() && S.files.length && !S.sending && !hasLiveOutgoing()) {
        maybeAutoSendNative();
        return;
      }
      toast("没有新的文件需要添加", "warn");
      return;
    }
    const limit = Number(S.data && S.data.limits && S.data.limits.max_files) || 500;
    const room = Math.max(0, limit - S.files.length);
    if (room === 0) {
      toast(`一次最多发送 ${limit} 个文件`, "warn");
      return;
    }
    const toAdd = incoming.slice(0, room);
    S.files = S.files.concat(toAdd);
    if (toAdd.length < incoming.length) toast(`已加入前 ${limit} 个文件，超出部分未添加`, "warn");
    renderSelection(true);
  }

  function removeFile(index) {
    if (S.sending) return;
    S.files.splice(index, 1);
    renderSelection(true);
  }

  function clearFiles() {
    if (S.sending) return;
    S.files = [];
    renderSelection(true);
  }

  function isNativeSendShell() {
    return document.documentElement.classList.contains("mac-shell") ||
      document.documentElement.classList.contains("win-shell");
  }

  function clipboardName(extension) {
    const now = new Date();
    const stamp = [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, "0"),
      String(now.getDate()).padStart(2, "0"),
      "-",
      String(now.getHours()).padStart(2, "0"),
      String(now.getMinutes()).padStart(2, "0"),
      String(now.getSeconds()).padStart(2, "0")
    ].join("");
    return `剪贴板-${stamp}.${extension}`;
  }

  function imageExtension(type) {
    const map = {
      "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif",
      "image/webp": "webp", "image/tiff": "tiff", "image/bmp": "bmp"
    };
    return map[String(type || "").toLowerCase()] || "png";
  }

  async function imageAsPng(file) {
    try {
      const url = URL.createObjectURL(file);
      const image = await new Promise((resolve, reject) => {
        const element = new Image();
        element.onload = () => resolve(element);
        element.onerror = reject;
        element.src = url;
      });
      const canvas = document.createElement("canvas");
      canvas.width = image.naturalWidth || image.width;
      canvas.height = image.naturalHeight || image.height;
      canvas.getContext("2d").drawImage(image, 0, 0);
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
      URL.revokeObjectURL(url);
      if (!blob) return file;
      return new File([blob], clipboardName("png"), {
        type: "image/png",
        lastModified: Date.now()
      });
    } catch {
      return file;
    }
  }

  async function pasteEntriesFromClipboard(data) {
    const entries = [];
    const items = Array.from(data.items || []);
    for (const item of items) {
      if (item.kind !== "file") continue;
      let file = null;
      try { file = item.getAsFile(); } catch { /* WebKit may not expose it */ }
      if (!file) continue;
      if (file.type && file.type.startsWith("image/")) {
        // A file copied from Finder keeps its name and should be sent as-is.
        // Pure image clipboard data (screenshots) is normalized to PNG.
        const namedFile = file.name && !/^image\.(png|jpe?g|tiff?|gif|webp|bmp)$/i.test(file.name);
        // A Finder copy keeps its real filename, so send that file unchanged.
        // Anonymous clipboard images/screenshots become PNG.
        const output = namedFile ? file : await imageAsPng(file);
        entries.push({ file: output, path: output.name || clipboardName("png") });
      } else {
        const name = file.name || clipboardName("bin");
        entries.push({ file, path: name });
      }
    }
    if (entries.length) return entries;

    const files = Array.from(data.files || []);
    for (const file of files) {
      entries.push({ file, path: file.name || clipboardName(imageExtension(file.type)) });
    }
    if (entries.length) return entries;

    const rtf = data.getData("text/rtf");
    const html = data.getData("text/html");
    const text = data.getData("text/plain");
    if (rtf) {
      const name = clipboardName("rtf");
      entries.push({ file: new File([rtf], name, { type: "text/rtf" }), path: name });
    } else if (html) {
      const name = clipboardName("html");
      entries.push({ file: new File([html], name, { type: "text/html" }), path: name });
    } else if (text) {
      const name = clipboardName("txt");
      entries.push({ file: new File([text], name, { type: "text/plain" }), path: name });
    }
    return entries;
  }

  async function handleNativePaste(event) {
    if (!isNativeSendShell() || !S.selectedPeerId || S.sending || hasLiveOutgoing()) return;
    if (document.documentElement.classList.contains("utility-mode")) return;
    const target = event.target;
    if (target instanceof Element && target.closest("input, textarea, [contenteditable='true']")) return;
    if (!event.clipboardData) return;
    const entries = await pasteEntriesFromClipboard(event.clipboardData);
    if (!entries.length) return;
    event.preventDefault();
    addFiles(entries);
    maybeAutoSendNative();
  }

  async function sendToHost(files, peer, button) {
    S.sending = true;
    setButtonBusy(button, true, "连接中…");
    try {
      const guest = guestIdentity();
      const offer = await api("/api/peer/offers", {
        method: "POST",
        headers: { "X-AirShare-Phone": "1" },
        json: {
          sender: guest,
          message: "",
          files: files.map((entry) => ({
            name: entry.file.name,
            relative_path: entry.path,
            size: entry.file.size
          }))
        }
      });
      if (!offer || !offer.id || !offer.token) throw new Error("电脑没有返回有效的接收请求");
      setSendHint("等待电脑确认…");
      S.files = [];
      S.selectedPeerId = null;
      S.filesFingerprint = "";
      renderSelection(true);
      toast(`已向「${peer.name}」发出文件请求，请在电脑上确认`);
      await waitHostAccepted(offer.id, offer.token, 60);
      setSendHint("电脑已接受，正在上传…");
      for (let index = 0; index < files.length; index++) {
        setButtonBusy(button, true, `上传 ${index + 1}/${files.length}…`);
        setSendHint(`正在上传 ${index + 1}/${files.length}…`);
        await uploadToHost(offer.id, offer.token, index, files[index].file);
      }
      setSendHint("已发送到电脑");
      toast("文件已发送到电脑");
      await refreshState();
    } catch (error) {
      setSendHint(error.message || "发送到电脑失败");
      if (error && error.status === 403) {
        toast("电脑拒绝接收，或请求已失效", "warn");
      } else {
        toast(error.message || "发送到电脑失败", "error");
      }
    } finally {
      S.sending = false;
      setButtonBusy(button, false);
      renderSelection(true);
    }
  }

  async function waitHostAccepted(offerId, token, timeoutSeconds) {
    const deadline = Date.now() + timeoutSeconds * 1000;
    while (Date.now() < deadline) {
      const response = await fetch(`/api/peer/offers/${encodeURIComponent(offerId)}`, {
        headers: { "Authorization": `Bearer ${token}` },
        credentials: "same-origin",
        cache: "no-store"
      });
      let data = null;
      try { data = await response.json(); } catch { data = null; }
      if (!response.ok) throw new Error((data && data.error) || `电脑返回 HTTP ${response.status}`);
      const status = data && data.status;
      if (status === "accepted" || status === "receiving") return;
      if (["declined", "canceled", "expired", "failed"].includes(status)) {
        throw new Error("电脑没有接收这次传输");
      }
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
    throw new Error("等待电脑确认超时");
  }

  function uploadToHost(offerId, token, index, file) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", `/api/peer/offers/${encodeURIComponent(offerId)}/files/${Number(index)}`);
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.setRequestHeader("X-AirShare-Request", "1");
      xhr.responseType = "text";
      xhr.timeout = 0;
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText || "{}"); } catch { data = {}; }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new Error((data && data.error) || `电脑返回 HTTP ${xhr.status}`));
      };
      xhr.onerror = () => reject(new Error("网络中断，文件没有送达"));
      xhr.send(file);
    });
  }

  function guestIdentity() {
    let id = localStorage.getItem("airshare_guest_id");
    if (!id) {
      id = "web_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
      localStorage.setItem("airshare_guest_id", id);
    }
    const ua = navigator.userAgent || "";
    const isIos = /iPhone|iPad|iPod/i.test(ua);
    const isAndroid = /Android/i.test(ua);
    return {
      id,
      name: isIos ? "iPhone 浏览器" : isAndroid ? "Android 浏览器" : "手机浏览器",
      platform: isIos ? "iOS" : isAndroid ? "Android" : "浏览器",
      version: "web-demo"
    };
  }

  async function ensureGuestToken() {
    if (S.guestToken) return S.guestToken;
    const stored = localStorage.getItem("airshare_guest_token");
    if (stored) {
      S.guestToken = stored;
      return stored;
    }
    if (S.guestRegistering) return "";
    S.guestRegistering = true;
    try {
      const identity = guestIdentity();
      const result = await api("/api/guest/register", {
        method: "POST",
        json: { name: identity.name, platform: identity.platform }
      });
      if (!result || !result.token) throw new Error("电脑没有返回手机会话");
      S.guestToken = result.token;
      localStorage.setItem("airshare_guest_token", result.token);
      return result.token;
    } finally {
      S.guestRegistering = false;
    }
  }

  async function refreshPhoneShares() {
    if (!S.data || S.data.local || S.phoneSharesBusy) return;
    if (!S.guestToken) return;
    S.phoneSharesBusy = true;
    try {
      const response = await fetch("/api/guest/shares", {
        headers: { "Authorization": `Bearer ${S.guestToken}` },
        credentials: "same-origin",
        cache: "no-store"
      });
      if (response.status === 401) {
        S.guestToken = "";
        localStorage.removeItem("airshare_guest_token");
        return;
      }
      if (!response.ok) return;
      const data = await response.json();
      S.phoneShares = Array.isArray(data) ? data : [];
      renderPhoneShares();
    } catch {
      // Poll again on the next state refresh.
    } finally {
      S.phoneSharesBusy = false;
    }
  }

  function renderPhoneShares() {
    const panel = $("#phone-shares-panel");
    const list = $("#phone-shares-list");
    if (!panel || !list || !S.data || S.data.local) return;
    const completed = S.phoneShares.filter((s) => s.status === "completed" && (s.files || []).some((f) => f.status === "done"));
    panel.hidden = completed.length === 0;
    if (!completed.length) return;
    list.innerHTML = completed.map((share) => `
      <div class="phone-share-card">
        <div class="phone-share-main">
          <strong>${esc(share.guest_name || "电脑")} 发来的文件</strong>
          <span>${share.file_count} 个文件 · 点击下载</span>
          <div class="phone-share-files">
            ${(share.files || []).filter((f) => f.status === "done").map((file) => `
              <div class="phone-share-file">
                <span>${esc(file.name)}</span>
                <button class="text-link" type="button" data-phone-download="${esc(share.id)}" data-phone-index="${file.index}">下载</button>
              </div>`).join("")}
          </div>
        </div>
      </div>`).join("");
  }

  function downloadPhoneShare(shareId, index) {
    const share = S.phoneShares.find((item) => item.id === shareId);
    const file = share && (share.files || []).find((item) => Number(item.index) === Number(index));
    const query = S.guestToken ? `?token=${encodeURIComponent(S.guestToken)}` : "";
    const link = document.createElement("a");
    link.href = `/api/guest/shares/${encodeURIComponent(shareId)}/files/${Number(index)}${query}`;
    if (file && file.name) link.download = file.name;
    link.target = "_blank";
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  function renderPhoneHub() {
    if (!S.data || !S.data.local) return;
    const phones = (S.data.phones || []).filter((phone) => phone.online);
    const list = $("#phone-list");
    const status = $("#phone-hub-status");
    if (!list || !status) return;
    if (!phones.length) {
      S.invitePhoneId = "";
      list.innerHTML = "";
      status.textContent = "手机扫码后会出现在这里";
      setPhoneHubEnabled(false);
      return;
    }
    if (!phones.some((phone) => phone.id === S.invitePhoneId)) {
      S.invitePhoneId = phones[0].id;
    }
    list.innerHTML = phones.map((phone) => `
      <button class="phone-chip ${phone.id === S.invitePhoneId ? "selected" : ""}" type="button" data-phone-id="${esc(phone.id)}">
        ${esc(phone.name)} <span>· ${esc(phone.platform)}</span>
      </button>`).join("");
    status.textContent = `${phones.length} 台手机已连接`;
    setPhoneHubEnabled(true);
    $$("#phone-list [data-phone-id]").forEach((button) => {
      button.addEventListener("click", () => {
        S.invitePhoneId = button.dataset.phoneId || "";
        renderPhoneHub();
      });
    });
  }

  function setPhoneHubEnabled(enabled) {
    const drop = $("#phone-drop");
    const pick = $("#phone-pick");
    if (drop) drop.classList.toggle("disabled", !enabled);
    if (pick) pick.disabled = !enabled;
  }

  function setPhoneHubProgress(text, percent) {
    const box = $("#phone-progress");
    const label = $("#phone-progress-text");
    const bar = $("#phone-progress-bar");
    if (!box || !label || !bar) return;
    box.hidden = false;
    label.textContent = text || "";
    bar.style.width = Math.max(0, Math.min(100, percent || 0)) + "%";
  }

  async function sendFilesToPhone(files) {
    if (!S.invitePhoneId || !files.length || S.phoneHubBusy) return;
    S.phoneHubBusy = true;
    setPhoneHubProgress("正在创建发送任务…", 1);
    try {
      const result = await api("/api/guest/shares", {
        method: "POST",
        json: {
          guest_id: S.invitePhoneId,
          files: files.map((file) => ({ name: file.name, relative_path: file.name, size: file.size }))
        }
      });
      for (let index = 0; index < files.length; index++) {
        setPhoneHubProgress(`正在发送 ${index + 1}/${files.length}…`, Math.round(index * 100 / files.length));
        await uploadPhoneShare(result.id, index, files[index]);
      }
      setPhoneHubProgress("已发送到手机", 100);
      toast("文件已发送到手机");
    } catch (error) {
      setPhoneHubProgress(error.message || "发送失败", 0);
      toast(error.message || "发送到手机失败", "error");
    } finally {
      S.phoneHubBusy = false;
    }
  }

  function uploadPhoneShare(shareId, index, file) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", `/api/guest/shares/${encodeURIComponent(shareId)}/files/${Number(index)}`);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.setRequestHeader("X-AirShare-Request", "1");
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve();
        else {
          let message = `电脑返回 HTTP ${xhr.status}`;
          try { const data = JSON.parse(xhr.responseText || "{}"); if (data.error) message = data.error; } catch {}
          reject(new Error(message));
        }
      };
      xhr.onerror = () => reject(new Error("上传到手机失败"));
      xhr.send(file);
    });
  }

  function maybeAutoSendNative() {
    if (!isNativeSendShell()) return;
    if (!S.selectedPeerId || !S.files.length || S.sending || hasLiveOutgoing()) return;
    window.setTimeout(() => {
      if (S.selectedPeerId && S.files.length && !S.sending && !hasLiveOutgoing()) {
        sendSelected();
      }
    }, 120);
  }

  async function entriesFromInput(fileList) {
    return Array.from(fileList).map((file) => ({ file, path: file.webkitRelativePath || file.name }));
  }

  function readEntryFile(entry) {
    return new Promise((resolve, reject) => {
      entry.file(resolve, reject);
    });
  }

  function readDirectoryBatch(reader) {
    return new Promise((resolve, reject) => {
      reader.readEntries(resolve, reject);
    });
  }

  async function walkEntry(entry, parent, output, limit) {
    if (!entry || output.length >= limit) return;
    const path = parent ? `${parent}/${entry.name}` : entry.name;
    if (entry.isFile) {
      try {
        const file = await readEntryFile(entry);
        output.push({ file, path });
      } catch { /* A vanished file should not stop the whole drop. */ }
      return;
    }
    if (entry.isDirectory) {
      const reader = entry.createReader();
      while (output.length < limit) {
        let batch;
        try { batch = await readDirectoryBatch(reader); } catch { return; }
        if (!batch.length) return;
        for (const child of batch) {
          if (output.length >= limit) return;
          await walkEntry(child, path, output, limit);
        }
      }
    }
  }

  async function entriesFromDrop(dataTransfer) {
    const items = Array.from(dataTransfer.items || []);
    const entryItems = items
      .filter((item) => item.kind === "file" && typeof item.webkitGetAsEntry === "function")
      .map((item) => {
        try { return item.webkitGetAsEntry(); } catch { return null; }
      })
      .filter(Boolean);
    const limit = Number(S.data && S.data.limits && S.data.limits.max_files) || 500;
    if (entryItems.length) {
      const output = [];
      for (const entry of entryItems) {
        if (output.length >= limit) break;
        await walkEntry(entry, "", output, limit);
      }
      if (output.length) return output;
    }

    // Firefox/WebKit can expose a dropped file only through dataTransfer.files
    // or through getAsFile(), even though the item count is non-zero.
    const direct = Array.from(dataTransfer.files || [])
      .filter((file) => file && file.name)
      .map((file) => ({ file, path: file.name }));
    if (direct.length) return direct;

    const fromItems = [];
    for (const item of items) {
      if (item.kind !== "file") continue;
      let file = null;
      try { file = item.getAsFile(); } catch { /* not all WebViews expose it */ }
      if (file) fromItems.push({ file, path: file.name });
      if (fromItems.length >= limit) break;
    }
    return fromItems;
  }

  // ------------------------------------------------------------------ sending
  async function sendSelected() {
    if (S.sending) return;
    const peer = selectedPeer();
    if (!peer) {
      toast("先选择一台附近的设备", "warn");
      return;
    }
    if (!S.files.length) {
      toast("先选择要发送的文件", "warn");
      return;
    }
    if (hasLiveOutgoing()) {
      toast("上一项传输还没有结束", "warn");
      return;
    }
    const files = S.files.slice();
    const button = $("#send-btn");
    if (peer.host) {
      await sendToHost(files, peer, button);
      return;
    }
    S.sending = true;
    setButtonBusy(button, true, "准备中…");
    try {
      const transfer = await api("/api/outbox", {
        method: "POST",
        json: {
          peer_id: peer.id,
          files: files.map((entry) => ({
            name: entry.file.name,
            relative_path: entry.path,
            size: entry.file.size,
          })),
        },
      });
      S.outgoingFiles.set(transfer.id, files);
      S.files = [];
      S.selectedPeerId = null;
      S.filesFingerprint = "";
      renderSelection(true);
      toast(`已向「${peer.name}」发出接收请求`);
      await refreshState();
    } catch (error) {
      toast(error.message || "发送请求失败", "error");
    } finally {
      S.sending = false;
      setButtonBusy(button, false);
      renderSelection(true);
    }
  }

  function maybeAutoUpload() {
    if (!S.data) return;
    for (const item of S.data.outgoing || []) {
      if (item.status !== "accepted") continue;
      if (S.uploading.has(item.id) || S.uploadBlocked.has(item.id)) continue;
      const entries = S.outgoingFiles.get(item.id);
      if (!entries || !entries.length) continue;
      S.uploading.add(item.id);
      uploadTransfer(item, entries).catch(() => {}).finally(() => {
        S.uploading.delete(item.id);
        schedulePoll(350);
      });
    }
  }

  async function uploadTransfer(transfer, entries) {
    const remaining = (transfer.files || [])
      .filter((file) => file.status !== "done")
      .sort((a, b) => a.index - b.index);
    try {
      for (const file of remaining) {
        const entry = entries[file.index];
        if (!entry) throw new Error("本地文件已不可用");
        await uploadFile(transfer.id, file.index, entry.file);
      }
      await api(`/api/outbox/${encodeURIComponent(transfer.id)}/complete`, { method: "POST" }).catch(() => {});
      S.outgoingFiles.delete(transfer.id);
      S.uploadBlocked.delete(transfer.id);
      await refreshState();
      toast("文件已送出");
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        showLogin("访问已过期，请重新输入访问码。");
        return;
      }
      S.uploadBlocked.add(transfer.id);
      toast(error.message || "文件发送中断", "error");
      await refreshState();
    }
  }

  function uploadFile(transferId, index, file) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", `/api/outbox/${encodeURIComponent(transferId)}/files/${Number(index)}`);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.setRequestHeader("X-AirShare-Request", "1");
      xhr.responseType = "text";
      xhr.timeout = 0;
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText || "{}"); } catch { data = {}; }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(data);
        } else {
          const message = (data && data.error) || `发送失败（HTTP ${xhr.status}）`;
          reject(new ApiError(message, xhr.status, data));
        }
      };
      xhr.onerror = () => reject(new Error("网络连接中断，文件没有送达"));
      xhr.onabort = () => reject(new Error("发送已中止"));
      xhr.ontimeout = () => reject(new Error("发送超时"));
      xhr.send(file);
    });
  }

  async function retryOutgoing(id) {
    const transfer = (S.data && S.data.outgoing || []).find((item) => item.id === id);
    S.uploadBlocked.delete(id);
    try {
      if (!transfer || transfer.status === "failed") {
        await api(`/api/outbox/${encodeURIComponent(id)}/retry`, { method: "POST" });
      }
      toast("正在重新发送剩余文件");
      await refreshState();
    } catch (error) {
      S.uploadBlocked.add(id);
      toast(error.message || "无法重试", "error");
    }
  }

  async function cancelOutgoing(id) {
    try {
      await api(`/api/outbox/${encodeURIComponent(id)}/cancel`, { method: "POST" });
      S.outgoingFiles.delete(id);
      S.uploadBlocked.delete(id);
      toast("已取消这次发送");
      await refreshState();
    } catch (error) {
      toast(error.message || "取消失败", "error");
    }
  }

  async function revealTransfer(id) {
    try {
      await api(`/api/transfers/${encodeURIComponent(id)}/reveal`, { method: "POST" });
    } catch (error) {
      toast(error.message || "无法打开文件夹", "error");
    }
  }

  // ------------------------------------------------------------------ events
  function bindEvents() {
    $("#login-form").addEventListener("submit", submitLogin);
    $("#login-code").addEventListener("input", (event) => {
      const input = event.target;
      input.value = input.value.replace(/\D/g, "").slice(0, 6);
      hideFormError("login-error");
    });

    $("#invite-btn").addEventListener("click", openInvite);
    $("#phone-pick")?.addEventListener("click", (event) => {
      // The button sits inside the drop zone. Without stopping propagation the
      // zone handler immediately opens the picker a second time and WebKit
      // cancels the first dialog, making the button look unresponsive.
      event.preventDefault();
      event.stopPropagation();
      if (!event.currentTarget.disabled) $("#phone-file-input")?.click();
    });
    $("#phone-file-input")?.addEventListener("change", (event) => {
      const files = Array.from(event.target.files || []);
      event.target.value = "";
      if (files.length) sendFilesToPhone(files);
    });
    $("#phone-drop")?.addEventListener("click", () => $("#phone-file-input")?.click());
    ["dragenter", "dragover"].forEach((type) => $("#phone-drop")?.addEventListener(type, (event) => {
      event.preventDefault();
      $("#phone-drop").classList.add("dragging");
    }));
    $("#phone-drop")?.addEventListener("dragleave", () => $("#phone-drop").classList.remove("dragging"));
    $("#phone-drop")?.addEventListener("drop", (event) => {
      event.preventDefault();
      $("#phone-drop").classList.remove("dragging");
      const files = Array.from(event.dataTransfer?.files || []);
      if (files.length) sendFilesToPhone(files);
    });
    window.addEventListener("pagehide", () => {
      if (S.phoneHubOpen) {
        navigator.sendBeacon?.("/api/phone-hub/close");
        S.phoneHubOpen = false;
      }
      if (S.data && !S.data.local && S.guestToken) {
        const body = new Blob([JSON.stringify({ token: S.guestToken })], { type: "application/json" });
        navigator.sendBeacon?.("/api/guest/leave", body);
      }
    });
    document.addEventListener("click", (event) => {
      const button = event.target.closest("[data-phone-download]");
      if (!button) return;
      downloadPhoneShare(button.dataset.phoneDownload, Number(button.dataset.phoneIndex || 0));
    });
    $("#disconnect-top")?.addEventListener("click", logoutRemote);
    $("#settings-btn").addEventListener("click", openSettings);
    $("#window-close")?.addEventListener("click", () => {
      postNative("closeWindow");
    });
    $("#account-btn")?.addEventListener("click", openSettings);
    $("#refresh-peers").addEventListener("click", refreshPeers);
    $("#add-peer-btn").addEventListener("click", openAddPeer);
    $("#add-peer-form").addEventListener("submit", submitAddPeer);
    $("#save-name").addEventListener("click", saveDeviceName);
    $("#device-name-input").addEventListener("keydown", (event) => {
      if (event.key === "Enter") saveDeviceName();
    });
    $("#settings-invite").addEventListener("click", openInvite);
    $("#settings-open-folder").addEventListener("click", openDownloadFolder);
    $("#settings-donate")?.addEventListener("click", () => {
      if (!postNative("openDonate")) toast("当前环境无法打开赞赏页面", "warn");
    });
    $("#settings-logs")?.addEventListener("click", () => {
      if (!postNative("openLogs")) toast("当前环境无法打开后台日志", "warn");
    });
    $("#settings-reinstall")?.addEventListener("click", () => {
      if (!postNative("reinstallService")) toast("当前环境无法重装后台服务", "warn");
    });
    $("#settings-uninstall")?.addEventListener("click", () => {
      if (!postNative("uninstallService")) toast("当前环境无法卸载后台服务", "warn");
    });
    $("#auto-start-toggle")?.addEventListener("change", (event) => {
      const enabled = Boolean(event.currentTarget.checked);
      if (!postNative("setAutoStart", { enabled })) {
        event.currentTarget.checked = !enabled;
        toast("当前环境无法修改随系统启动", "warn");
      }
    });
    $("#hidden-toggle")?.addEventListener("change", async (event) => {
      const checkbox = event.currentTarget;
      const hidden = Boolean(checkbox.checked);
      checkbox.disabled = true;
      try {
        const result = await api("/api/visibility", { method: "POST", json: { hidden } });
        if (S.data && S.data.device) S.data.device.hidden = Boolean(result.hidden);
        toast(hidden ? "已隐身，别人看不到你" : "已恢复可见");
        await refreshState();
      } catch (error) {
        checkbox.checked = !hidden;
        toast(error.message || "切换隐身失败", "error");
      } finally {
        checkbox.disabled = false;
      }
    });
    $("#change-downloads")?.addEventListener("click", () => {
      if (!hasNativeShellBridge()) return;
      window.webkit.messageHandlers.nativeShell.postMessage({ action: "chooseDownloadsFolder" });
    });
    $("#logout-remote").addEventListener("click", logoutRemote);
    if (hasWindowsShellBridge()) {
      window.chrome.webview.addEventListener("message", (event) => {
        const data = event.data;
        if (data && data.type === "autoStart") {
          const toggle = $("#auto-start-toggle");
          if (toggle) toggle.checked = Boolean(data.value);
        }
      });
    }

    document.addEventListener("paste", handleNativePaste);
    $("#pick-files").addEventListener("click", (event) => {
      event.stopPropagation();
      $("#file-input").click();
    });
    $("#pick-folder").addEventListener("click", (event) => {
      event.stopPropagation();
      $("#folder-input").click();
    });
    $("#file-input").addEventListener("change", async (event) => {
      const entries = await entriesFromInput(event.target.files);
      event.target.value = "";
      addFiles(entries);
      maybeAutoSendNative();
    });
    $("#folder-input").addEventListener("change", async (event) => {
      const entries = await entriesFromInput(event.target.files);
      event.target.value = "";
      addFiles(entries);
      maybeAutoSendNative();
    });
    $("#clear-files").addEventListener("click", clearFiles);
    $("#send-btn").addEventListener("click", sendSelected);
    $("#clear-target").addEventListener("click", () => {
      S.selectedPeerId = null;
      S.lastTargetName = "";
      S.pendingPeerSelection = "";
      renderPeers();
      renderSelection();
    });
    const dropzone = $("#dropzone");
    dropzone.addEventListener("click", (event) => {
      if (event.target.closest("button")) return;
      if (dropzone.classList.contains("disabled") || dropzone.classList.contains("busy")) return;
      $("#file-input").click();
    });
    dropzone.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        if (!dropzone.classList.contains("disabled") && !dropzone.classList.contains("busy")) $("#file-input").click();
      }
    });
    let dragDepth = 0;
    dropzone.addEventListener("dragenter", (event) => {
      event.preventDefault();
      if (dropzone.classList.contains("disabled")) return;
      dragDepth += 1;
      dropzone.classList.add("dragging");
    });
    dropzone.addEventListener("dragover", (event) => {
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    });
    dropzone.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) dropzone.classList.remove("dragging");
    });
    dropzone.addEventListener("drop", async (event) => {
      event.preventDefault();
      dragDepth = 0;
      dropzone.classList.remove("dragging");
      if (dropzone.classList.contains("disabled")) return;
      if (!event.dataTransfer) return;
      const count = event.dataTransfer.items ? event.dataTransfer.items.length : event.dataTransfer.files.length;
      if (!count) return;
      const busy = $("#dropzone-busy");
      busy.hidden = false;
      dropzone.classList.add("busy");
      try {
        const entries = await entriesFromDrop(event.dataTransfer);
        if (!entries.length) {
          const items = Array.from(event.dataTransfer.items || []);
          const summary = "items=" + items.length +
            " files=" + (event.dataTransfer.files ? event.dataTransfer.files.length : 0) +
            " types=" + Array.from(event.dataTransfer.types || []).join(",");
          postNative("dropDebug", { summary });
          toast("没有读取到文件，请点击下方“选择文件”或“选择文件夹”", "warn");
        } else {
          const before = S.files.length;
          addFiles(entries);
          // Dragging onto a selected device is the send action: no second click.
          if (S.files.length > before) {
            if (isNativeSendShell()) maybeAutoSendNative();
            else if (S.selectedPeerId && !S.sending && !hasLiveOutgoing()) {
              window.setTimeout(() => {
                if (S.files.length && S.selectedPeerId && !S.sending && !hasLiveOutgoing()) {
                  sendSelected();
                }
              }, 120);
            }
          }
        }
      } catch (error) {
        toast("读取拖入的文件失败", "error");
      } finally {
        busy.hidden = true;
        dropzone.classList.remove("busy");
      }
    });
    window.addEventListener("dragover", (event) => {
      if (event.dataTransfer && Array.from(event.dataTransfer.types || []).includes("Files")) event.preventDefault();
    });
    window.addEventListener("drop", (event) => {
      const target = event.target instanceof Element ? event.target : null;
      if (target && target.closest("#dropzone")) return;
      if (event.dataTransfer && Array.from(event.dataTransfer.types || []).includes("Files")) event.preventDefault();
    });

    $("#peer-list").addEventListener("click", handlePeerListClick);
    $("#peer-list").addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const card = event.target.closest("[data-peer-id]");
      if (!card) return;
      if (event.target.closest("[data-action='forget-peer']")) return;
      event.preventDefault();
      selectPeer(card.dataset.peerId);
    });
    $("#activity-list").addEventListener("click", async (event) => {
      const button = event.target.closest("[data-action]");
      if (!button) return;
      const action = button.dataset.action;
      const id = button.dataset.id;
      if (action === "review-request") {
        const item = (S.data.incoming || []).find((entry) => entry.id === id);
        if (item) openRequest(item);
      } else if (action === "retry-outgoing") {
        await retryOutgoing(id);
      } else if (action === "cancel-outgoing") {
        await cancelOutgoing(id);
      } else if (action === "cancel-incoming") {
        try {
          await api(`/api/incoming/${encodeURIComponent(id)}/cancel`, { method: "POST" });
          await refreshState();
        } catch (error) {
          toast(error.message || "无法停止接收", "error");
        }
      }
    });
    $("#history-list").addEventListener("click", async (event) => {
      const button = event.target.closest("[data-history-action='reveal']");
      if (!button) return;
      await revealTransfer(button.dataset.id);
    });
    $("#toggle-history").addEventListener("click", () => {
      S.historyExpanded = !S.historyExpanded;
      renderHistory(true);
    });

    $("#request-accept").addEventListener("click", () => respondRequest(true));
    $("#request-decline").addEventListener("click", () => respondRequest(false));
    $("#address-select").addEventListener("change", (event) => {
      S.inviteIndex = Number(event.target.value) || 0;
      applyInviteUrl();
    });
    $("#copy-join").addEventListener("click", copyJoinLink);

    $$("[data-close-modal]").forEach((node) => node.addEventListener("click", () => closeModal(true)));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && S.modalOpen) {
        event.preventDefault();
        closeModal(true);
      }
      if (event.key === "Tab" && S.modalOpen) trapFocus(event);
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && !S.sessionPaused) {
        clearPollTimer();
        refreshState();
      }
    });
    window.addEventListener("beforeunload", (event) => {
      const waitingToSend = activeOutgoing().some((item) => S.outgoingFiles.has(item.id));
      if (S.uploading.size || waitingToSend) {
        event.preventDefault();
        event.returnValue = "文件还没有发送完成，离开会中断这次传输。";
      }
    });
  }

  function handlePeerListClick(event) {
    const forget = event.target.closest("[data-action='forget-peer']");
    if (forget) {
      event.stopPropagation();
      const card = forget.closest("[data-peer-id]");
      if (!card) return;
      const peer = (S.data.peers || []).find((item) => item.id === card.dataset.peerId);
      forgetPeer(card.dataset.peerId, peer ? peer.name : "这台设备");
      return;
    }
    const card = event.target.closest("[data-peer-id]");
    if (!card) return;
    selectPeer(card.dataset.peerId);
  }

  function selectPeer(id) {
    const peer = (S.data.peers || []).find((item) => item.id === id);
    if (!peer || !peer.online) {
      toast("这台设备当前不可用", "warn");
      return;
    }
    if (String(peer.platform || "").toLowerCase() === "tv" && peer.address && peer.port) {
      window.open(`http://${peer.address}:${peer.port}/`, "_blank", "noopener");
      return;
    }
    S.selectedPeerId = id;
    S.pendingPeerSelection = "";
    renderPeers();
    renderSelection();
    if (isSmallScreen() && S.files.length) {
      $("#dropzone").scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function trapFocus(event) {
    const modal = $(`#${S.modalOpen}-modal`);
    if (!modal) return;
    const focusable = $$(
      'a[href], button:not([disabled]):not([hidden]), input:not([disabled]):not([hidden]), select:not([disabled]), textarea, [tabindex]:not([tabindex="-1"])',
      modal
    ).filter((node) => node.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && (document.activeElement === first || document.activeElement === modal)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  // Native shells use these to drive the desktop shell without a browser URL.
  window.__airshareRefresh = refreshState;
  window.__airsharePrepareSendWindow = function () {
    document.documentElement.classList.remove("utility-mode");
    if (S.modalOpen) closeModal(false);
  };
  window.__airshareOpenUtility = function (kind) {
    document.documentElement.classList.add("utility-mode");
    if (kind === "settings") {
      $("#settings-btn")?.click();
    } else if (kind === "invite") {
      $("#invite-btn")?.click();
    }
    if (S.modalOpen) postNative("utilityOpened");
  };
  window.__airshareSelectPeer = function (peerId) {
    const peer = (S.data && S.data.peers || []).find((item) => item.id === peerId && item.online);
    if (!peer) {
      S.pendingPeerSelection = peerId;
      return false;
    }
    S.pendingPeerSelection = "";
    selectPeer(peerId);
    const dropzone = $("#dropzone");
    if (dropzone) {
      window.scrollTo({ top: 0, behavior: "smooth" });
      window.setTimeout(() => dropzone.focus({ preventScroll: true }), 180);
    }
    return true;
  };

  // ------------------------------------------------------------------ go
  init();
})();
