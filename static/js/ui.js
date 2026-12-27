import { api } from "./api.js";

export const THEMES = [
  { id: "light", label: "标准白" },
  { id: "paper", label: "暖纸护眼" },
  { id: "dark", label: "深色" },
  { id: "contrast", label: "高对比" },
];

export const state = {
  settings: { fontSize: 17, volume: 0.8, theme: "light", readingFont: "sans" },
  papers: [],
  activeAttemptId: null,
  exam: null,
  speakingCleanup: null,
  speakingLeave: null,
  speakingSessionId: null,
  viewCleanup: null,
  activePage: null,
  routeSeq: 0,
};

export function registerPageController(controller) {
  let destroyed = false;
  const rawDestroy = controller?.destroy;
  const wrapped = {
    ...controller,
    destroy: async () => {
      if (destroyed) return;
      destroyed = true;
      if (state.activePage === wrapped) state.activePage = null;
      if (typeof rawDestroy === "function") {
        return await rawDestroy();
      }
    },
  };
  state.activePage = wrapped;
  return wrapped;
}

export function clearPageController(controller) {
  if (!controller) return;
  if (state.activePage === controller) {
    state.activePage = null;
  }
}

export async function leaveCurrentPage(path, onCancelRestore = null) {
  const page = state.activePage;
  if (!page) return { stay: false, cancelled: false };
  if (page.matchPath?.(path)) return { stay: true, cancelled: false };
  if (page.beforeLeave) {
    const allowed = await page.beforeLeave();
    if (state.activePage !== page) {
      return { stay: false, cancelled: true, superseded: true };
    }
    if (allowed === false) {
      if (page.restoreHash && typeof onCancelRestore === "function") {
        onCancelRestore(page.restoreHash);
      }
      return { stay: false, cancelled: true };
    }
  }
  if (state.activePage === page) state.activePage = null;
  try {
    await page.destroy?.();
  } catch {
    /* best effort */
  }
  return { stay: false, cancelled: false };
}

export function nextRouteSeq() {
  state.routeSeq += 1;
  return state.routeSeq;
}

export function isRouteCurrent(seq) {
  return state.routeSeq === seq;
}

export function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "class") node.className = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function fmtClock(ms, { ceil = true, dash = "—" } = {}) {
  if (ms === null || ms === undefined) return dash;
  const seconds = Math.max(0, Math[ceil ? "ceil" : "floor"](Number(ms) / 1000));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function fmtDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function countWords(text) {
  if (!text) return 0;
  const matches = String(text).match(/[^\W_]+(?:['’\-][^\W_]+)*/gu);
  return matches ? matches.length : 0;
}

export function statusLabel(status) {
  return {
    pending: "未开始",
    running: "进行中",
    paused: "已暂停",
    interrupted: "中断待恢复",
    completed: "已完成",
  }[status] || status;
}

export function statusBadge(status) {
  const cls = status === "completed" ? "ok" : status === "interrupted" || status === "paused" ? "warn" : "";
  return `<span class="badge ${cls}">${esc(statusLabel(status))}</span>`;
}

export function sectionLabel(section) {
  return { listening: "听力", reading: "阅读", writing: "写作" }[section] || section;
}

export function sectionLabelZh(section) {
  return { listening: "听力", reading: "阅读", writing: "写作" }[section] || section;
}

export function toast(message, type = "") {
  const root = document.getElementById("toast-root");
  if (!root) return;
  const node = document.createElement("div");
  node.className = `toast ${type}`;
  node.textContent = message;
  root.append(node);
  window.setTimeout(() => {
    node.style.opacity = "0";
    node.style.transition = "opacity .2s";
    window.setTimeout(() => node.remove(), 220);
  }, type === "error" ? 5200 : 3000);
}

export function showModal({ title, body, actions = [{ label: "关闭", value: null }], wide = false, onMount = null, dismissible = true }) {
  const root = document.getElementById("modal-root");
  return new Promise((resolve) => {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    const modal = document.createElement("div");
    modal.className = "modal";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    if (wide) modal.style.width = "min(860px, 100%)";
    modal.innerHTML = `<h2>${esc(title)}</h2><div class="modal-body"></div><div class="modal-actions"></div>`;
    const bodyEl = modal.querySelector(".modal-body");
    if (body instanceof Node) bodyEl.append(body);
    else bodyEl.innerHTML = body || "";
    const actionsEl = modal.querySelector(".modal-actions");
    const close = (value) => {
      document.removeEventListener("keydown", onKey);
      backdrop.remove();
      resolve(value);
    };
    const onKey = (event) => {
      if (dismissible && event.key === "Escape") close(null);
    };
    for (const action of actions) {
      const button = document.createElement("button");
      button.className = `btn ${action.primary ? "primary" : ""} ${action.danger ? "danger" : ""}`.trim();
      button.textContent = action.label;
      button.addEventListener("click", () => {
        if (action.onClick && action.onClick() === false) return;
        close(action.value === undefined ? action.label : action.value);
      });
      actionsEl.append(button);
    }
    backdrop.append(modal);
    backdrop.addEventListener("click", (event) => {
      if (dismissible && event.target === backdrop) close(null);
    });
    document.addEventListener("keydown", onKey);
    root.append(backdrop);
    if (onMount) onMount(modal, close);
    const focusable = modal.querySelector("textarea, input, button.primary, button");
    focusable?.focus();
  });
}

export function confirmDialog(title, message, { okLabel = "确定", danger = false } = {}) {
  return showModal({
    title,
    body: `<p>${esc(message)}</p>`,
    actions: [
      { label: "取消", value: false },
      { label: okLabel, value: true, primary: !danger, danger },
    ],
  });
}

export function renderDisplayMenu() {
  const theme = state.settings.theme || "light";
  const fontSize = Number(state.settings.fontSize || 17);
  const readingFont = state.settings.readingFont || "sans";
  return `
    <div class="display-menu-wrap" data-display-menu>
      <button class="display-trigger" type="button" data-display-toggle aria-expanded="false" aria-haspopup="dialog" title="切换主题与字号">外观 · Aa</button>
      <div class="display-popover" data-display-popover hidden role="dialog" aria-label="显示与护眼设置">
        <div class="display-popover-section">
          <div class="display-popover-label">界面主题</div>
          <div class="theme-grid">
            ${THEMES.map((item) => `
              <button type="button" class="theme-chip ${theme === item.id ? "active" : ""}" data-theme-pick="${item.id}">
                <span class="theme-swatch ${item.id}"></span><span>${esc(item.label)}</span>
              </button>`).join("")}
          </div>
        </div>
        <div class="display-popover-section">
          <div class="display-popover-label">正文字号</div>
          <div class="font-stepper">
            <button type="button" class="btn small" data-font-step="-1" aria-label="减小字号">A-</button>
            <span class="mono small" data-font-readout>${fontSize}px</span>
            <button type="button" class="btn small" data-font-step="1" aria-label="增大字号">A+</button>
          </div>
        </div>
        <div class="display-popover-section">
          <div class="display-popover-label">阅读字体</div>
          <div class="seg-control">
            <button type="button" class="seg-btn ${readingFont === "sans" ? "active" : ""}" data-rfont-pick="sans">无衬线</button>
            <button type="button" class="seg-btn ${readingFont === "serif" ? "active" : ""}" data-rfont-pick="serif">衬线体</button>
          </div>
        </div>
      </div>
    </div>`;
}

let displayMenuDocCleanup = null;

export function bindDisplayMenu(root = document) {
  if (displayMenuDocCleanup) {
    displayMenuDocCleanup();
    displayMenuDocCleanup = null;
  }
  const wrap = root.querySelector?.("[data-display-menu]");
  if (!wrap) return;
  const trigger = wrap.querySelector("[data-display-toggle]");
  const popover = wrap.querySelector("[data-display-popover]");
  if (!trigger || !popover) return;

  const persist = debounce((patch) => {
    saveSettings(patch).catch(() => {});
  }, 260);

  const syncUi = () => {
    const curTheme = state.settings.theme || "light";
    const curFont = Number(state.settings.fontSize || 17);
    const curReadingFont = state.settings.readingFont || "sans";
    wrap.querySelectorAll("[data-theme-pick]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.themePick === curTheme);
    });
    wrap.querySelectorAll("[data-rfont-pick]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.rfontPick === curReadingFont);
    });
    const readout = wrap.querySelector("[data-font-readout]");
    if (readout) readout.textContent = `${curFont}px`;
  };

  const close = () => {
    popover.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  };

  trigger.addEventListener("click", (event) => {
    event.stopPropagation();
    const opening = popover.hidden;
    popover.hidden = !opening;
    trigger.setAttribute("aria-expanded", String(opening));
    if (opening) syncUi();
  });

  wrap.querySelectorAll("[data-theme-pick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.settings.theme = btn.dataset.themePick;
      applySettings();
      syncUi();
      persist({ theme: state.settings.theme });
    });
  });

  wrap.querySelectorAll("[data-font-step]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const delta = Number(btn.dataset.fontStep) || 0;
      const next = Math.max(14, Math.min(22, Number(state.settings.fontSize || 17) + delta));
      state.settings.fontSize = next;
      applySettings();
      syncUi();
      persist({ fontSize: next });
    });
  });

  wrap.querySelectorAll("[data-rfont-pick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.settings.readingFont = btn.dataset.rfontPick;
      applySettings();
      syncUi();
      persist({ readingFont: state.settings.readingFont });
    });
  });

  const onDocClick = (event) => {
    if (!popover.hidden && !wrap.contains(event.target)) close();
  };
  const onDocKey = (event) => {
    if (!popover.hidden && event.key === "Escape") close();
  };
  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", onDocKey);
  displayMenuDocCleanup = () => {
    document.removeEventListener("click", onDocClick);
    document.removeEventListener("keydown", onDocKey);
  };
}

export function shell(active, content, { narrow = false } = {}) {
  const links = [
    ["home", "#/", "首页"],
    ["papers", "#/papers", "题库"],
    ["speaking", "#/speaking", "口语练习"],
    ["history", "#/history", "历史与错题"],
    ["notes", "#/notes", "生词本"],
    ["synonyms", "#/synonyms", "同义替换"],
    ["settings", "#/settings", "设置"],
  ];
  return `
  <div class="shell">
    <header class="topbar">
      <a class="brand" href="#/"><span class="brand-mark">IELTS</span><small>Academic</small></a>
      <nav class="topnav">
        ${links.map(([key, href, label]) => `<a href="${href}" class="${active === key ? "active" : ""}">${label}</a>`).join("")}
      </nav>
      <div class="topbar-right">
        <span class="topbar-tag">本地离线机考</span>
        ${renderDisplayMenu()}
      </div>
    </header>
    <main class="${narrow ? "container page page-narrow" : "container page"}">${content}</main>
  </div>`;
}

export function mount(html) {
  const app = document.getElementById("app");
  app.innerHTML = html;
  app.classList.add("fade-in");
  bindDisplayMenu(app);
  window.scrollTo(0, 0);
}

export function errorPanel(message, retry = null) {
  return `<div class="empty"><p>${esc(message)}</p>${retry ? `<button class="btn" id="retry-btn">重试</button>` : ""}</div>`;
}

export async function loadSettings() {
  try {
    const settings = await api.get("/api/settings");
    state.settings = { ...state.settings, ...settings };
  } catch {
    // Settings are non-critical; defaults remain usable.
  }
  applySettings();
  return state.settings;
}

export function applySettings() {
  const fontSize = Math.max(14, Math.min(22, Number(state.settings.fontSize || 17)));
  const theme = ["light", "paper", "dark", "contrast"].includes(state.settings.theme) ? state.settings.theme : "light";
  const readingFont = state.settings.readingFont === "serif" ? "serif" : "sans";
  state.settings.fontSize = fontSize;
  state.settings.volume = Number(state.settings.volume ?? 0.8);
  state.settings.theme = theme;
  state.settings.readingFont = readingFont;
  document.documentElement.style.setProperty("--font-size", `${fontSize}px`);
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.readingFont = readingFont;
  try {
    localStorage.setItem("ielts-theme", theme);
    localStorage.setItem("ielts-reading-font", readingFont);
    localStorage.setItem("ielts-font-size", String(fontSize));
  } catch {
    // Ignore storage quota or privacy-mode errors.
  }
  window.dispatchEvent(new CustomEvent("ielts:settings-changed", { detail: { ...state.settings } }));
}

export async function saveSettings(patch) {
  const result = await api.put("/api/settings", patch);
  state.settings = { ...state.settings, ...result };
  applySettings();
  return state.settings;
}

export function setDocumentTitle(title) {
  document.title = title ? `${title} · IELTS Academic` : "IELTS Academic";
}

export function navigate(hash) {
  if (location.hash === hash) window.dispatchEvent(new HashChangeEvent("hashchange"));
  else location.hash = hash;
}

export function mediaUrl(versionId, assetId) {
  return `/api/media/${versionId}/${encodeURIComponent(assetId)}`;
}

export function plural(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

export function formatScoreSummaryCard(summary, sectionLabel = "") {
  const full = summary?.full;
  const partial = summary?.partial;
  const all = summary?.all;
  if (full && full.attempts > 0) {
    const parts = [`整科 ${full.attempts} 场`];
    if (full.recent5Avg != null) parts.push(`近5场 ${full.recent5Avg}`);
    if (partial && partial.attempts > 0) {
      parts.push(`其他练习 ${partial.accuracyPct}%`);
      parts.push(`综合 ${all.accuracyPct}%`);
    }
    return {
      label: `${sectionLabel}整科均分`,
      valueHtml: `${full.avgRaw}<small> / ${full.maxScore}</small>`,
      hintText: parts.join(" · "),
    };
  }
  if (all && all.attempts > 0) {
    return {
      label: `${sectionLabel}练习正确率`,
      valueHtml: `${all.accuracyPct}<small>%</small>`,
      hintText: `${partial.attempts} 场，共 ${partial.earned}/${partial.possible}，暂无${sectionLabel}整科记录`,
    };
  }
  return {
    label: `${sectionLabel}成绩`,
    valueHtml: "—",
    hintText: "暂无记录",
  };
}

export function debounce(fn, delay) {
  let timer = null;
  return (...args) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => fn(...args), delay);
  };
}
