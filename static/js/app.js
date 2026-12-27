import { api } from "./api.js";
import {
  $, $$, THEMES, applySettings, confirmDialog, debounce, esc, errorPanel, fmtClock, fmtDate,
  formatScoreSummaryCard, isRouteCurrent, leaveCurrentPage, loadSettings, mediaUrl, mount, navigate,
  nextRouteSeq, registerPageController, saveSettings, sectionLabel, sectionLabelZh, setDocumentTitle,
  shell, showModal, state, statusBadge, toast,
} from "./ui.js";
import { examView, reviewExamView } from "./exam.js";
import { normalizeHighlightColor, noteDialog, renderNoteHtml } from "./highlights.js";
import { reportView } from "./review.js";
import { speakingLibraryView } from "./speaking/library.js";
import { speakingPracticeView } from "./speaking/practice.js";
import { speakingPreflightView } from "./speaking/preflight.js";
import { speakingExamView } from "./speaking/exam.js";
import { speakingSetsView } from "./speaking/sets.js";
import { speakingSettingsView } from "./speaking/settings.js";
import { speakingHistoryView, speakingMockReviewView } from "./speaking/history.js";

function routePath() {
  const raw = (location.hash || "#/").replace(/^#/, "");
  const [path, query] = raw.split("?");
  return { path: path || "/", params: new URLSearchParams(query || "") };
}

let routerNavSeq = 0;

async function router() {
  const navId = ++routerNavSeq;
  const { path, params } = routePath();
  if (state.activePage) {
    const transition = await leaveCurrentPage(path, (hash) => {
      if (location.hash !== hash) location.hash = hash;
    });
    if (navId !== routerNavSeq || transition.stay || transition.cancelled) return;
  }
  const seq = nextRouteSeq();
  const routes = [
    [/^\/$/, () => homeView(seq)],
    [/^\/speaking$/, () => speakingLibraryView(params, seq)],
    [/^\/speaking\/history$/, () => speakingHistoryView(params, seq)],
    [/^\/speaking\/sets$/, () => speakingSetsView(seq)],
    [/^\/speaking\/settings$/, () => speakingSettingsView(seq)],
    [/^\/speaking\/practice\/([^/]+)$/, (m) => speakingPracticeView(decodeURIComponent(m[1]), seq)],
    [/^\/speaking\/preflight\/([^/]+)$/, (m) => speakingPreflightView(decodeURIComponent(m[1]), seq)],
    [/^\/speaking\/exam\/([^/]+)$/, (m) => speakingExamView(decodeURIComponent(m[1]), params.get("instance"), seq)],
    [/^\/speaking\/review\/([^/]+)$/, (m) => speakingMockReviewView(decodeURIComponent(m[1]), seq)],
    [/^\/papers$/, () => papersView(params, seq)],
    [/^\/preflight\/(\d+)$/, (m) => preflightView(Number(m[1]), params, seq)],
    [/^\/exam\/(\d+)$/, (m) => examView(Number(m[1]), seq)],
    [/^\/report\/(\d+)$/, (m) => reportView(Number(m[1]), seq)],
    [/^\/review\/(\d+)$/, (m) => reviewExamView(Number(m[1]), params, seq)],
    [/^\/history$/, () => historyView(params, seq)],
    [/^\/notes$/, () => notesBankView(params, seq)],
    [/^\/synonyms$/, () => synonymsBankView(params, seq)],
    [/^\/settings$/, () => settingsView(seq)],
    [/^\/import$/, () => importView()],
  ];
  for (const [pattern, view] of routes) {
    const match = path.match(pattern);
    if (match) {
      try {
        await view(match);
      } catch (err) {
        if (!isRouteCurrent(seq)) return;
        const msg = err?.message || (err?.status === 404 ? "页面不存在" : "页面加载失败");
        mount(shell("home", errorPanel(msg, true)));
        const retry = document.getElementById("retry-btn");
        if (retry) retry.addEventListener("click", () => router());
        console.error(err);
      }
      return;
    }
  }
  mount(shell("home", `<div class="empty">页面不存在。<a href="#/">返回首页</a></div>`));
}

const LAST_REVIEW_KEY = "ielts:last-review";

function loadLastReview(validIds = null) {
  try {
    const raw = localStorage.getItem(LAST_REVIEW_KEY);
    if (!raw) return null;
    const item = JSON.parse(raw);
    if (!item?.attemptId) return null;
    if (validIds && !validIds.has(Number(item.attemptId))) return null;
    return item;
  } catch {
    return null;
  }
}

function clearLastReview(attemptId = null) {
  try {
    if (attemptId != null) localStorage.removeItem(`ielts:review-pos:${attemptId}`);
    const cur = loadLastReview();
    if (!cur || attemptId == null || Number(cur.attemptId) === Number(attemptId)) {
      localStorage.removeItem(LAST_REVIEW_KEY);
    }
  } catch {
    // Ignore storage errors.
  }
}

function renderLastReviewBanner(validIds = null, dbLatest = null) {
  let last = loadLastReview(validIds);
  if (dbLatest?.attemptId) {
    const dbTs = Date.parse(dbLatest.updatedAt || "") || 0;
    const localTs = Number(last?.updatedAt || 0);
    if (!last || dbTs > localTs + 2000) {
      let audioMs = 0;
      if (dbLatest.section === "listening" && dbLatest.anchorType === "audio") {
        const rawAnchor = String(dbLatest.anchorId || "");
        const msMatch = /(?:^|:)(\d+)$/.exec(rawAnchor);
        if (msMatch) audioMs = Number(msMatch[1]);
      }
      last = {
        attemptId: dbLatest.attemptId,
        paperTitle: dbLatest.paperTitle || "",
        section: dbLatest.section,
        partLabel: dbLatest.label || "",
        audioMs,
        updatedAt: dbTs || Date.now(),
      };
    }
  }
  if (!last) return "";
  const timeText = last.section === "listening" && Number(last.audioMs) > 0 && !String(last.partLabel || "").includes(":")
    ? ` · 音频 ${fmtClock(last.audioMs, { ceil: false })}`
    : "";
  const whenText = last.updatedAt ? ` · ${fmtDate(new Date(last.updatedAt).toISOString())}` : "";
  const targetUrl = `#/review/${last.attemptId}${last.section ? `?section=${encodeURIComponent(last.section)}` : ""}`;
  return `<section class="resume-review-banner" id="resume-review-banner" data-attempt-id="${last.attemptId}">
    <div>
      <div><strong>上次复盘：${esc(last.paperTitle || "精读复盘")}</strong></div>
      <div class="meta">${esc(sectionLabelZh(last.section))}${last.partLabel ? ` · ${esc(String(last.partLabel).replace(/^Passage\s+(\d+)/i, "第 $1 篇").replace(/^Part\s+(\d+)/i, "第 $1 部分").replace(/^Task\s+(\d+)/i, "任务 $1"))}` : ""}${esc(timeText)}${esc(whenText)}</div>
    </div>
    <div class="row" style="gap:8px">
      <a class="btn small primary" href="${targetUrl}">继续上次复盘</a>
      <button type="button" class="btn small ghost" data-dismiss-last-review="${last.attemptId}" title="暂时隐藏此提示">关闭</button>
    </div>
  </section>`;
}

function bindLastReviewBanner() {
  const btn = document.querySelector("[data-dismiss-last-review]");
  btn?.addEventListener("click", () => {
    const aid = Number(btn.dataset.dismissLastReview || 0) || null;
    clearLastReview(aid);
    if (aid) api.delete(`/api/attempts/${aid}/review-position`).catch(() => {});
    document.getElementById("resume-review-banner")?.remove();
  });
}

const SP_STATUS = { draft: "未开始", running: "进行中", completed: "已完成", aborted: "已中止" };

async function homeView(seq = state.routeSeq) {
  setDocumentTitle("");
  const [papersData, unfinishedData, recentData, speakingData, latestReviewData] = await Promise.all([
    api.get("/api/papers"),
    api.get("/api/history?status=unfinished&limit=6&includeStats=0"),
    api.get("/api/history?status=completed&limit=40&includeStats=1"),
    api.get("/api/speaking/sessions?limit=24").catch(() => ({ items: [], total: 0 })),
    api.get("/api/review-positions/latest").catch(() => ({ position: null })),
  ]);
  if (!isRouteCurrent(seq)) return;
  state.papers = sortPapers(papersData.items || []);
  const unfinished = unfinishedData.items || [];
  const completed = recentData.items || [];
  // Merge separately-taken sections of the same paper into one row (latest score per section).
  const recentByPaper = [];
  const paperRowIndex = new Map();
  for (const item of completed) {
    const key = `${item.paperId}::${item.paperVersion}`;
    let row = paperRowIndex.get(key);
    if (!row) {
      if (recentByPaper.length >= 6) continue;
      row = { paperTitle: item.paperTitle, finishedAt: item.finishedAt, listening: null, reading: null };
      paperRowIndex.set(key, row);
      recentByPaper.push(row);
    }
    for (const sec of ["listening", "reading"]) {
      const score = item.scores?.[sec];
      if (score && !row[sec]) row[sec] = { ...score, attemptId: item.attemptId };
    }
    if (!row.fallbackAttemptId) row.fallbackAttemptId = item.attemptId;
  }
  const scoreCell = (score) => (score
    ? `<a class="score-link" href="#/report/${score.attemptId}" title="查看报告">${score.rawScore}/${score.maxScore}</a>`
    : "—");
  const stats = recentData.stats || {};
  const speakingSessions = [];
  const seenSpeaking = new Set();
  for (const item of speakingData?.items || []) {
    const key = item.mode === "mock"
      ? `mock:${item.id}`
      : `practice:${item.questionId || item.questionPrompt || item.id}`;
    if (seenSpeaking.has(key)) continue;
    seenSpeaking.add(key);
    speakingSessions.push(item);
    if (speakingSessions.length >= 4) break;
  }
  const fullReadyCount = state.papers.filter((p) => p.fullReady).length;
  const isStaleUnfinished = (item) => {
    const stamp = Date.parse(item.lastSavedAt || item.createdAt || "");
    return Number.isFinite(stamp) && (Date.now() - stamp) > 14 * 24 * 60 * 60 * 1000;
  };

  const speakingRows = speakingSessions.length
    ? `<div class="unfinished-list">${speakingSessions.map((item) => {
      const title = item.mode === "mock"
        ? (item.setTitle || "口语全真模考")
        : (item.questionPrompt || "口语单题练习");
      const target = item.mode === "mock"
        ? (item.status === "completed" || item.status === "aborted"
          ? `#/speaking/review/${encodeURIComponent(item.id)}`
          : item.status === "draft"
            ? `#/speaking/preflight/${encodeURIComponent(item.id)}`
            : "#/speaking/history")
        : `#/speaking/practice/${encodeURIComponent(item.id)}`;
      const btnText = item.mode === "mock"
        ? (item.status === "draft" ? "准备" : "查看")
        : (item.status === "running" ? "继续" : "回看");
      return `<div class="unfinished-row">
        <div class="main">
          <strong>${esc(title)}</strong>
          <div class="meta">${item.mode === "mock" ? "模考" : `Part ${esc(item.questionPart || "?")}${item.topicTitle ? ` · ${esc(item.topicTitle)}` : ""}`} · ${esc(SP_STATUS[item.status] || item.status)} · ${fmtDate(item.finishedAt || item.startedAt || item.createdAt)}</div>
        </div>
        <a class="btn small" href="${target}">${btnText}</a>
      </div>`;
    }).join("")}</div>`
    : `<div class="empty">还没有口语练习记录。<a href="#/speaking">前往口语题库</a>挑选一题开始吧。</div>`;

  const listenCard = formatScoreSummaryCard(stats.scoreSummary?.listening, "听力");
  const readCard = formatScoreSummaryCard(stats.scoreSummary?.reading, "阅读");
  const content = `
    <section class="welcome-banner">
      <div>
        <div class="eyebrow">本地练习工作台</div>
        <h1>雅思全真机考与口语练习</h1>
        <p>听力、阅读、写作与口语全本地保存。答题进度实时落盘，随时中断续考；支持护眼暖纸、深色与高对比主题。</p>
      </div>
      <div class="welcome-actions">
        <a class="btn primary" href="#/papers">开始全真模拟</a>
        <a class="btn" href="#/papers?practice=1">单项练习</a>
        <a class="btn" href="#/speaking">口语练习</a>
        <a class="btn ghost" href="#/history">历史与错题</a>
      </div>
    </section>

    ${renderLastReviewBanner(recentData.total <= completed.length ? new Set(completed.map((c) => Number(c.attemptId))) : null, latestReviewData?.position || null)}

    <section class="kpi-grid">
      <div class="kpi-card">
        <div class="label">已完成考试</div>
        <div class="value">${stats.completedAttempts ?? 0}<small> 场</small></div>
        <div class="hint">题库共 ${state.papers.length} 套（${fullReadyCount} 套可全真）</div>
      </div>
      <div class="kpi-card">
        <div class="label">${esc(listenCard.label)}</div>
        <div class="value">${listenCard.valueHtml}</div>
        <div class="hint">${esc(listenCard.hintText)}</div>
      </div>
      <div class="kpi-card">
        <div class="label">${esc(readCard.label)}</div>
        <div class="value">${readCard.valueHtml}</div>
        <div class="hint">${esc(readCard.hintText)}</div>
      </div>
      <div class="kpi-card">
        <div class="label">口语练习 / 模考</div>
        <div class="value">${speakingData?.total ?? 0}<small> 次</small></div>
        <div class="hint"><a href="#/speaking/sets">进入随机口语模考 →</a></div>
      </div>
    </section>

    <div class="grid-2">
      <section class="card">
        <div class="row-between mb-2">
          <h2 class="mb-0">未完成考试</h2>
          <a class="small" href="#/history?status=unfinished">查看全部</a>
        </div>
        ${unfinished.length ? `<div class="unfinished-list">${unfinished.map((item) => `
          <div class="unfinished-row">
            <div class="main">
              <strong>${esc(item.paperTitle)}</strong>
              <div class="meta">${item.sections.map(sectionLabelZh).join(" · ")} · ${item.timed && item.remainingMs != null ? `${fmtClock(item.remainingMs)} 剩余` : "不限时"} · ${fmtDate(item.lastSavedAt || item.createdAt)}${isStaleUnfinished(item) ? " · 较久未继续" : ""}</div>
            </div>
            <div class="row" style="gap:6px">
              <a class="btn small primary" href="#/exam/${item.attemptId}">继续</a>
              ${item.status !== "running" ? `<button type="button" class="btn small danger" data-home-delete-attempt="${item.attemptId}">放弃</button>` : ""}
            </div>
          </div>`).join("")}</div>` : `<div class="empty">没有未完成的考试。点击“开始全真模拟”创建一场。</div>`}
      </section>
      <section class="card">
        <div class="row-between mb-2">
          <h2 class="mb-0">最近成绩</h2>
          <a class="small" href="#/history">趋势与错题</a>
        </div>
        ${recentByPaper.length ? `<table class="table">
          <thead><tr><th>试卷</th><th>日期</th><th class="num">听力</th><th class="num">阅读</th><th></th></tr></thead>
          <tbody>${recentByPaper.map((row) => {
            const reports = [
              row.listening ? `<a class="btn small" href="#/report/${row.listening.attemptId}">听力报告</a>` : "",
              row.reading && row.reading.attemptId !== row.listening?.attemptId ? `<a class="btn small" href="#/report/${row.reading.attemptId}">阅读报告</a>` : "",
            ].filter(Boolean);
            if (row.listening && row.reading && row.reading.attemptId === row.listening.attemptId) reports.splice(0, 1, `<a class="btn small" href="#/report/${row.listening.attemptId}">报告</a>`);
            if (!reports.length) reports.push(`<a class="btn small" href="#/report/${row.fallbackAttemptId}">报告</a>`);
            return `<tr>
            <td>${esc(row.paperTitle)}</td>
            <td class="small muted">${fmtDate(row.finishedAt)}</td>
            <td class="num mono">${scoreCell(row.listening)}</td>
            <td class="num mono">${scoreCell(row.reading)}</td>
            <td class="right"><div class="row" style="gap:4px;justify-content:flex-end;flex-wrap:nowrap">${reports.join("")}</div></td>
          </tr>`;
          }).join("")}</tbody>
        </table>` : `<div class="empty">完成一套试题后，这里会显示原始分与报告入口。</div>`}
      </section>
    </div>

    <div class="grid-2 mt-2">
      <section class="card">
        <div class="row-between mb-2">
          <h2 class="mb-0">口语近期动态</h2>
          <div class="row">
            <a class="small" href="#/speaking/history">口语历史</a>
            <a class="small" href="#/speaking">题库</a>
          </div>
        </div>
        ${speakingRows}
      </section>
      <section class="card">
        <div class="row-between mb-2">
          <h2 class="mb-0">题库与数据管理</h2>
          <a class="small" href="#/settings">设置与备份</a>
        </div>
        <p class="small muted">当前本地共 <b>${state.papers.length}</b> 套试卷（${fullReadyCount} 套支持三科全真模拟）。支持点击顶部「外观 · Aa」随时切换护眼暖纸、深色或高对比主题。</p>
        <div class="row mt-2">
          <a class="btn" href="#/import">导入新题包</a>
          <a class="btn" href="#/settings">数据备份与恢复</a>
          <a class="btn" href="#/speaking/sets">口语模考套题</a>
        </div>
      </section>
    </div>`;
  mount(shell("home", content));
  bindLastReviewBanner();
  $$("[data-home-delete-attempt]").forEach((btn) => btn.addEventListener("click", async () => {
    const attemptId = Number(btn.dataset.homeDeleteAttempt);
    const ok = await confirmDialog(
      "放弃并删除这场未完成考试？",
      "将删除这场未完成记录及草稿，试卷本身不受影响。",
      { okLabel: "删除", danger: true },
    );
    if (!ok) return;
    btn.disabled = true;
    try {
      await api.delete(`/api/attempts/${attemptId}`);
      toast("已删除未完成记录", "ok");
      router();
    } catch (err) {
      btn.disabled = false;
      toast(err.message, "error");
    }
  }));
}

function paperSeries(title) {
  const m = String(title || "").match(/Cambridge\s*(?:IELTS\s*)?(\d+)|剑(?:雅)?\s*(\d+)/i);
  if (m) return `剑${m[1] || m[2]}`;
  if (/demo|演示/i.test(title || "")) return "演示题";
  return "其他";
}

function paperSortKey(paper) {
  const title = String(paper?.title || "");
  const cambridge = title.match(/Cambridge\s*(?:IELTS\s*)?(\d+)\s*Test\s*(\d+)/i);
  if (cambridge) return [0, Number(cambridge[1]), Number(cambridge[2]), title];
  const jian = title.match(/剑(?:雅)?\s*(\d+)(?:\D+(\d+))?/);
  if (jian) return [0, Number(jian[1]), Number(jian[2] || 0), title];
  if (/demo|演示/i.test(title)) return [2, 0, 0, title];
  return [1, 999, 999, title];
}

function sortPapers(papers) {
  return [...papers].sort((a, b) => {
    const ka = paperSortKey(a);
    const kb = paperSortKey(b);
    return ka[0] - kb[0] || ka[1] - kb[1] || ka[2] - kb[2] || String(ka[3]).localeCompare(String(kb[3]), "zh-CN");
  });
}

async function papersView(params, seq = state.routeSeq) {
  setDocumentTitle("题库");
  const practice = params.get("practice") === "1";
  const data = await api.get("/api/papers");
  if (!isRouteCurrent(seq)) return;
  state.papers = sortPapers(data.items || []);

  const seriesOrder = new Map();
  for (const p of state.papers) {
    const label = paperSeries(p.title);
    if (!seriesOrder.has(label)) seriesOrder.set(label, 0);
    seriesOrder.set(label, seriesOrder.get(label) + 1);
  }
  const seriesLabels = ["全部", ...Array.from(seriesOrder.keys()).sort((a, b) => {
    const na = Number(a.replace(/\D/g, "")) || 999;
    const nb = Number(b.replace(/\D/g, "")) || 999;
    return na - nb || a.localeCompare(b, "zh-CN");
  })];

  let queryText = "";
  let activeSeries = "全部";
  let statusFilter = "all";

  mount(shell("papers", `
    <div class="page-head">
      <div><h1>题库（共 ${state.papers.length} 套）</h1><div class="sub">全真模拟固定三科与计时；单项练习可选择模块、范围和是否计时。</div></div>
      <div class="row">
        <a class="btn" href="#/history">错题与记录</a>
        <a class="btn primary" href="#/import">导入新题包</a>
      </div>
    </div>
    <div class="paper-toolbar">
      <input type="search" id="paper-search" placeholder="搜索试卷名称或编号（如 18、Test 2）…" autocomplete="off">
      <select id="paper-status-filter" aria-label="按完成状态筛选">
        <option value="all">全部状态</option>
        <option value="todo">尚未完成</option>
        <option value="done">已完成过</option>
      </select>
      <span class="small muted" id="paper-filter-count"></span>
      ${seriesLabels.length > 2 ? `<div class="paper-series-chips" id="paper-series-chips">${seriesLabels.map((s) => `<button type="button" class="chip ${s === "全部" ? "active" : ""}" data-series="${esc(s)}">${esc(s)}${s === "全部" ? "" : ` (${seriesOrder.get(s)})`}</button>`).join("")}</div>` : ""}
    </div>
    <div id="paper-grid-root"></div>
  `));

  const gridRoot = document.getElementById("paper-grid-root");
  const countEl = document.getElementById("paper-filter-count");

  const renderGrid = () => {
    const q = queryText.trim().toLowerCase();
    const filtered = state.papers.filter((paper) => {
      if (activeSeries !== "全部" && paperSeries(paper.title) !== activeSeries) return false;
      if (statusFilter === "done" && !(paper.completedCount > 0)) return false;
      if (statusFilter === "todo" && (paper.completedCount > 0)) return false;
      if (q && !`${paper.title} ${paper.paperId} ${paper.version}`.toLowerCase().includes(q)) return false;
      return true;
    });
    if (countEl) countEl.textContent = `显示 ${filtered.length} / ${state.papers.length} 套`;
    if (!state.papers.length) {
      gridRoot.innerHTML = `<div class="empty">当前题库为空，请先<a href="#/import">导入题包</a>。</div>`;
      return;
    }
    if (!filtered.length) {
      gridRoot.innerHTML = `<div class="empty">没有匹配当前筛选条件的试卷。</div>`;
      return;
    }
    gridRoot.innerHTML = `<div class="paper-grid">${filtered.map((paper) => {
      const doneCount = paper.completedCount || 0;
      const bestL = paper.bestListening ? `<span class="score-pill listening">听力最高 ${paper.bestListening.rawScore}/${paper.bestListening.maxScore}</span>` : "";
      const bestR = paper.bestReading ? `<span class="score-pill reading">阅读最高 ${paper.bestReading.rawScore}/${paper.bestReading.maxScore}</span>` : "";
      return `<article class="paper-card">
        <div class="paper-card-top">
          <div>
            <h3>${esc(paper.title)}</h3>
            <div class="tiny muted mt-1">练习 ${paper.attemptCount || 0} 次${paper.lastAttemptAt ? ` · 最近 ${fmtDate(paper.lastAttemptAt)}` : ""}</div>
          </div>
          <div class="row" style="gap:6px;flex-wrap:nowrap">
            <span class="badge ${doneCount > 0 ? "accent" : ""}">${doneCount > 0 ? `已完成 ${doneCount} 次` : "未做"}</span>
            <span class="badge ${paper.fullReady ? "ok" : "warn"}">${paper.fullReady ? "完整" : "缺素材"}</span>
          </div>
        </div>
        <div class="paper-meta-row">
          <span>听力 <b>${paper.counts.listening.parts}</b> 部分 / ${paper.counts.listening.questions} 题</span>
          <span>阅读 <b>${paper.counts.reading.passages}</b> 篇 / ${paper.counts.reading.questions} 题</span>
          <span>写作 <b>${paper.counts.writing.tasks}</b> 题</span>
        </div>
        ${(bestL || bestR) ? `<div class="paper-scores">${bestL}${bestR}</div>` : ""}
        <div class="paper-actions">
          <a class="btn ${practice ? "" : "primary"}" href="#/preflight/${paper.versionId}?mode=${practice ? "practice" : "full"}" ${!paper.fullReady && !practice ? 'aria-disabled="true" style="pointer-events:none;opacity:.45"' : ""}>${practice ? "开始练习" : "全真模拟"}</a>
          <a class="btn" href="#/preflight/${paper.versionId}?mode=practice">单项练习</a>
          <button type="button" class="btn small ghost" data-archive-paper="${esc(paper.paperId)}" title="从题库隐藏此试卷（保留历史记录）">归档</button>
        </div>
      </article>`;
    }).join("")}</div>`;
  };

  renderGrid();
  gridRoot?.addEventListener("click", async (event) => {
    const archiveBtn = event.target.closest("[data-archive-paper]");
    if (!archiveBtn) return;
    const paperId = archiveBtn.dataset.archivePaper;
    const ok = await confirmDialog(
      "归档这份试卷？",
      "归档后将从题库隐藏，历史成绩与错题记录仍保留，可随时在「设置」恢复。",
      { okLabel: "归档" },
    );
    if (!ok) return;
    archiveBtn.disabled = true;
    try {
      await api.post(`/api/papers/${encodeURIComponent(paperId)}/archive`);
      toast("试卷已归档", "ok");
      await papersView(params);
    } catch (err) {
      archiveBtn.disabled = false;
      toast(err.message, "error");
    }
  });
  document.getElementById("paper-search")?.addEventListener("input", (e) => {
    queryText = e.target.value || "";
    renderGrid();
  });
  document.getElementById("paper-status-filter")?.addEventListener("change", (e) => {
    statusFilter = e.target.value || "all";
    renderGrid();
  });
  document.getElementById("paper-series-chips")?.addEventListener("click", (e) => {
    const chip = e.target.closest("[data-series]");
    if (!chip) return;
    activeSeries = chip.dataset.series;
    $$("#paper-series-chips [data-series]").forEach((btn) => btn.classList.toggle("active", btn === chip));
    renderGrid();
  });
}

function defaultPracticeDuration(section, selection, paper) {
  if (section === "listening") return 10;
  if (section === "reading") return selection.passageIds?.length === 1 ? 20 : 60;
  if (section === "writing") {
    if (selection.taskIds?.length === 1) {
      const task = (paper?.writing?.tasks || []).find((item) => item.id === selection.taskIds[0]);
      return task && Number(task.minWords) >= 250 ? 40 : 20;
    }
    return 60;
  }
  return 60;
}

async function preflightView(versionId, params, seq = state.routeSeq) {
  setDocumentTitle("考前准备");
  const mode = params.get("mode") === "practice" ? "practice" : "full";
  const [pub, pre] = await Promise.all([
    api.get(`/api/papers/${versionId}/public`),
    api.post("/api/preflight", { versionId }),
  ]);
  if (!isRouteCurrent(seq)) return;
  const paper = pub.paper;
  const isDemoPaper = String(paper.paperId || "").includes("demo");
  const counts = pre.counts || pub.summary?.counts || { listening: {}, reading: {}, writing: {} };
  const audioId = pre.audioCheckAssetId;
  const checkUrl = audioId ? mediaUrl(versionId, audioId) : "/api/audio-check";
  const assetLabel = (id) => {
    const match = /^audio-p(\d+)$/.exec(id);
    if (match) return `听力 Part ${match[1]}`;
    if (id === "audio-check") return "音频检查样本";
    if (id.startsWith("image-")) return "图表素材";
    return id;
  };
  let practiceSection = "reading";
  let minutes = 60;
  const content = `
    <div class="page-head">
      <div><div class="eyebrow">考前准备</div><h1>${esc(paper.title)}</h1><div class="sub">${mode === "full" ? "全真模拟：三科顺序进行，模块内自由跳题。" : "单项练习：选择模块与范围，可调倍速、快进退、暂停或不限时。"}</div></div>
      <span class="badge ${pre.fullReady ? "ok" : "warn"}">${pre.fullReady ? "素材完整" : "素材不完整"}</span>
    </div>
    <div class="preflight-grid">
      <div class="stack">
        <section class="card">
          <h2>本场内容</h2>
          <div class="paper-meta-row mb-2">
            <span><b>${counts.listening.parts}</b> 听力部分 / ${counts.listening.questions} 题</span>
            <span><b>${counts.reading.passages}</b> 阅读文章 / ${counts.reading.questions} 题</span>
            <span><b>${counts.writing.tasks}</b> 写作任务</span>
          </div>
          ${isDemoPaper ? '<p class="small muted mt-1">当前为演示题，听力材料为合成语音，仅用于界面与计时练习。</p>' : ""}
          <ul class="check-list">
            ${pre.assets.map((asset) => `<li><span class="mark">${asset.exists ? "✓" : "✕"}</span><span>${esc(assetLabel(asset.id))} <span class="muted small">· ${asset.exists ? "就绪" : "缺失"}</span></span></li>`).join("")}
          </ul>
        </section>
        <section class="audio-test">
          <div class="row-between"><strong>音频检查</strong><span class="small muted">使用独立短音频，不提前播放正式听力</span></div>
          <div class="preflight-audio">
            <button class="play-btn" id="check-play" type="button" aria-label="播放音频检查">▶</button>
            <span class="audio-time" id="check-time">00:00 / --:--</span>
            <input id="check-seek" type="range" min="0" max="0" value="0" step="0.1" aria-label="音频检查进度">
            <audio id="audio-check" preload="metadata" src="${checkUrl}" hidden></audio>
          </div>
          <div class="row mt-1"><label class="small muted" for="preflight-volume">音量</label><input id="preflight-volume" type="range" min="0" max="1" step="0.05" value="${state.settings.volume}"></div>
        </section>
      </div>
      <div class="stack">
        <section class="card">
          <h2>显示与声音</h2>
          <div class="setting-row">
            <label for="preflight-font">题目字号</label>
            <input id="preflight-font" type="range" min="14" max="22" step="1" value="${state.settings.fontSize}">
            <span class="mono" id="preflight-font-value">${state.settings.fontSize}px</span>
          </div>
          <div class="setting-row">
            <label for="preflight-volume-2">默认音量</label>
            <input id="preflight-volume-2" type="range" min="0" max="1" step="0.05" value="${state.settings.volume}">
            <span class="mono" id="preflight-volume-value">${Math.round(state.settings.volume * 100)}%</span>
          </div>
          <p class="small muted mb-0">考试界面支持随时通过右上角「外观 · Aa」切换主题、字体和字号。</p>
        </section>
        <section class="card">
          <h2>${mode === "full" ? "开始全真模拟" : "练习设置"}</h2>
          ${mode === "full" ? `
            <ul class="check-list mb-2">
              <li><span class="mark">1</span><span>Listening → Reading → Writing，模块内自由跳题。</span></li>
              <li><span class="mark">2</span><span>听力开始后音频按 1.0x 播放，支持暂停；全真模式不提供快进、调速或重播。</span></li>
              <li><span class="mark">3</span><span>每个模块交卷后不可返回修改；写作结束整套考试完成。</span></li>
              <li><span class="mark">4</span><span>“保存并退出”会中断考试，下次可继续，但标记为“中断后恢复”。</span></li>
            </ul>
            <button class="btn primary wide" id="start-full" ${pre.fullReady ? "" : "disabled"}>${pre.fullReady ? "确认并开始" : "素材不完整，无法开始"}</button>
          ` : `
            <div class="practice-form">
              <fieldset><legend>模块</legend>
                <div class="row">
                  <label class="check"><input type="radio" name="psection" value="listening"> Listening（听力）</label>
                  <label class="check"><input type="radio" name="psection" value="reading" checked> Reading（阅读）</label>
                  <label class="check"><input type="radio" name="psection" value="writing"> Writing（写作）</label>
                </div>
              </fieldset>
              <fieldset id="listening-field"><legend>听力范围</legend>
                <select id="listening-choice"><option value="all">全部 ${paper.listening?.parts?.length || 4} 部分</option>${(paper.listening?.parts || []).map((part, i) => `<option value="${esc(part.id)}">Part ${i + 1}</option>`).join("")}</select>
              </fieldset>
              <fieldset id="passage-field"><legend>阅读范围</legend>
                <select id="passage-choice"><option value="all">全部 ${(paper.reading?.passages || []).length} 篇</option>${(paper.reading?.passages || []).map((passage, i) => `<option value="${esc(passage.id)}">第 ${i + 1} 篇${passage.title ? ` · ${esc(passage.title)}` : ""}</option>`).join("")}</select>
              </fieldset>
              <fieldset id="task-field"><legend>写作范围</legend>
                <select id="task-choice"><option value="all">全部 ${(paper.writing?.tasks || []).length} 个任务</option>${(paper.writing?.tasks || []).map((task, i) => `<option value="${esc(task.id)}">任务 ${i + 1} · 至少 ${task.minWords || 150} 词</option>`).join("")}</select>
              </fieldset>
              <fieldset><legend>计时</legend>
                <label class="check"><input type="checkbox" id="practice-timed" checked> 启用倒计时</label>
                <div class="row mt-1"><label class="small muted" for="practice-minutes">时长（分钟）</label><input id="practice-minutes" type="number" min="1" max="180" value="60" style="width:110px"></div>
                <p class="small muted mt-1 mb-0">单篇阅读与 Task 1 默认 20 分钟，Task 2 默认 40 分钟；可按需修改。</p>
              </fieldset>
              <button class="btn primary wide" id="start-practice">开始练习</button>
            </div>
          `}
        </section>
        <div class="notice">${mode === "full" ? "全真模拟的答案与原文在整套结束后开放。" : "练习交卷后立即开放评分、解析、原文定位与听力精听。"}</div>
      </div>
    </div>`;
  mount(shell("papers", content));
  const audio = document.getElementById("audio-check");
  const checkPlay = document.getElementById("check-play");
  const checkSeek = document.getElementById("check-seek");
  const checkTime = document.getElementById("check-time");
  const syncCheckAudio = () => {
    if (!audio) return;
    if (checkTime) {
      const total = Number.isFinite(audio.duration) && audio.duration > 0
        ? fmtClock(audio.duration * 1000, { ceil: false })
        : "--:--";
      checkTime.textContent = `${fmtClock((audio.currentTime || 0) * 1000, { ceil: false })} / ${total}`;
    }
    if (checkSeek && !checkSeek.matches(":active")) checkSeek.value = String(audio.currentTime || 0);
  };
  if (audio) {
    audio.volume = state.settings.volume;
    audio.addEventListener("loadedmetadata", () => {
      if (checkSeek) checkSeek.max = String(audio.duration || 0);
      syncCheckAudio();
    });
    audio.addEventListener("timeupdate", syncCheckAudio);
    audio.addEventListener("durationchange", syncCheckAudio);
    audio.addEventListener("canplay", syncCheckAudio);
    audio.load();
    audio.addEventListener("play", () => { if (checkPlay) checkPlay.textContent = "❚❚"; });
    audio.addEventListener("pause", () => { if (checkPlay) checkPlay.textContent = "▶"; });
    audio.addEventListener("ended", () => { if (checkPlay) checkPlay.textContent = "▶"; syncCheckAudio(); });
  }
  checkPlay?.addEventListener("click", async () => {
    if (!audio) return;
    if (audio.paused) {
      try { await audio.play(); } catch { toast("音频检查播放失败，请检查音量或素材。", "error"); }
    } else {
      audio.pause();
    }
  });
  checkSeek?.addEventListener("input", () => {
    if (audio) audio.currentTime = Number(checkSeek.value) || 0;
  });
  const persistSettings = debounce((patch) => {
    saveSettings(patch).catch(() => {});
  }, 300);
  const volume = document.getElementById("preflight-volume");
  const volume2 = document.getElementById("preflight-volume-2");
  const setVolume = (value) => {
    state.settings.volume = Number(value);
    if (audio) audio.volume = state.settings.volume;
    if (volume) volume.value = value;
    if (volume2) volume2.value = value;
    const label = document.getElementById("preflight-volume-value");
    if (label) label.textContent = `${Math.round(state.settings.volume * 100)}%`;
    persistSettings({ volume: state.settings.volume });
  };
  volume?.addEventListener("input", () => setVolume(volume.value));
  volume2?.addEventListener("input", () => setVolume(volume2.value));
  syncCheckAudio();
  const font = document.getElementById("preflight-font");
  font?.addEventListener("input", () => {
    state.settings.fontSize = Number(font.value);
    applySettings();
    const label = document.getElementById("preflight-font-value");
    if (label) label.textContent = `${font.value}px`;
    persistSettings({ fontSize: state.settings.fontSize });
  });

  if (mode === "full") {
    document.getElementById("start-full")?.addEventListener("click", async (event) => {
      event.currentTarget.disabled = true;
      try {
        const data = await api.post("/api/attempts", { versionId, mode: "full", timed: true });
        state.activeAttemptId = data.attemptId;
        navigate(`#/exam/${data.attemptId}`);
      } catch (err) {
        toast(err.message, "error");
        event.currentTarget.disabled = false;
      }
    });
    return;
  }

  const updatePracticeFields = () => {
    const checked = document.querySelector('input[name="psection"]:checked');
    practiceSection = checked?.value || "reading";
    document.getElementById("listening-field")?.classList.toggle("hidden", practiceSection !== "listening");
    document.getElementById("passage-field")?.classList.toggle("hidden", practiceSection !== "reading");
    document.getElementById("task-field")?.classList.toggle("hidden", practiceSection !== "writing");
    const listening = document.getElementById("listening-choice")?.value;
    const passage = document.getElementById("passage-choice")?.value;
    const task = document.getElementById("task-choice")?.value;
    if (practiceSection === "listening") {
      const segments = (paper.listening?.timeline || []).filter((segment) => segment.kind === "audio");
      const selectedIndex = listening && listening !== "all" ? (paper.listening?.parts || []).findIndex((part) => part.id === listening) : -1;
      const totalMs = selectedIndex >= 0 && segments[selectedIndex]
        ? Number(segments[selectedIndex].durationMs) + 120000
        : segments.reduce((sum, segment) => sum + Number(segment.durationMs || 0), 0) + 120000;
      minutes = Math.max(1, Math.ceil(totalMs / 60000));
    } else {
      minutes = defaultPracticeDuration(practiceSection, {
        passageIds: passage && passage !== "all" ? [passage] : [],
        taskIds: task && task !== "all" ? [task] : [],
      }, paper);
    }
    const input = document.getElementById("practice-minutes");
    if (input) input.value = String(minutes);
  };
  $$('input[name="psection"]').forEach((input) => input.addEventListener("change", updatePracticeFields));
  document.getElementById("listening-choice")?.addEventListener("change", updatePracticeFields);
  document.getElementById("passage-choice")?.addEventListener("change", updatePracticeFields);
  document.getElementById("task-choice")?.addEventListener("change", updatePracticeFields);
  const timedInput = document.getElementById("practice-timed");
  timedInput?.addEventListener("change", () => {
    const input = document.getElementById("practice-minutes");
    if (input) input.disabled = !timedInput.checked;
  });
  updatePracticeFields();

  document.getElementById("start-practice")?.addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      const selection = { partIds: [], passageIds: [], taskIds: [], itemIds: [] };
      if (practiceSection === "listening") {
        const value = document.getElementById("listening-choice")?.value;
        if (value && value !== "all") selection.partIds = [value];
      }
      if (practiceSection === "reading") {
        const value = document.getElementById("passage-choice")?.value;
        if (value && value !== "all") selection.passageIds = [value];
      }
      if (practiceSection === "writing") {
        const value = document.getElementById("task-choice")?.value;
        if (value && value !== "all") selection.taskIds = [value];
      }
      const timedNow = Boolean(document.getElementById("practice-timed")?.checked);
      const minutesNow = Math.max(1, Math.min(180, Number(document.getElementById("practice-minutes")?.value) || 60));
      const data = await api.post("/api/attempts", {
        versionId,
        mode: "practice",
        sections: [practiceSection],
        timed: timedNow,
        selection,
        durationMsOverride: timedNow ? minutesNow * 60 * 1000 : null,
      });
      state.activeAttemptId = data.attemptId;
      navigate(`#/exam/${data.attemptId}`);
    } catch (err) {
      toast(err.message, "error");
      event.currentTarget.disabled = false;
    }
  });
}

function formatTypeLabel(rawType) {
  const [sec, kind] = String(rawType || "").split(":");
  const secZh = sec === "listening" ? "听力" : sec === "reading" ? "阅读" : sec;
  const kindZh = {
    completion: "填空/笔记/表格",
    judgment: "判断题",
    matching: "配对题",
    mcq: "选择题",
    tfng: "判断题",
    diagram: "图表/流程",
    plain: "常规题",
  }[kind] || kind || "其他";
  return `${secZh} · ${kindZh}`;
}

function formatReasonZh(reason) {
  return {
    correct: "正确",
    wrong: "错误",
    blank: "未作答",
    word_limit: "超出字数",
    invalid: "答案无效",
  }[reason] || reason || "错误";
}

function renderTrendChart(trend) {
  if (!Array.isArray(trend) || trend.length < 2) {
    return `<div class="empty">完成至少 2 场听力或阅读练习后，这里会自动生成成绩趋势折线图。</div>`;
  }
  const w = 760;
  const h = 210;
  const padL = 42;
  const padR = 18;
  const padT = 16;
  const padB = 34;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const xFor = (i) => padL + (trend.length === 1 ? plotW / 2 : (i / (trend.length - 1)) * plotW);
  const yFor = (pct) => padT + plotH - (Math.max(0, Math.min(100, pct)) / 100) * plotH;

  const gridLines = [0, 25, 50, 75, 100].map((v) => {
    const y = yFor(v).toFixed(1);
    return `<g>
      <line x1="${padL}" y1="${y}" x2="${w - padR}" y2="${y}" stroke="var(--line)" stroke-dasharray="${v === 0 ? "" : "3 3"}"/>
      <text x="${padL - 8}" y="${Number(y) + 4}" text-anchor="end" fill="var(--muted)" font-size="11">${v}%</text>
    </g>`;
  }).join("");

  const buildSeries = (key, color, label) => {
    const pts = trend
      .map((item, idx) => item[key] === null || item[key] === undefined ? null : { idx, pct: item[key], item })
      .filter(Boolean);
    if (!pts.length) return "";
    const poly = pts.length >= 2
      ? `<polyline fill="none" stroke="${color}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" points="${pts.map((p) => `${xFor(p.idx).toFixed(1)},${yFor(p.pct).toFixed(1)}`).join(" ")}"/>`
      : "";
    const circles = pts.map((p) => {
      const rawKey = key === "listeningPct" ? "listeningRaw" : "readingRaw";
      const maxKey = key === "listeningPct" ? "listeningMax" : "readingMax";
      const tip = `${p.item.paperTitle} · ${label} ${p.item[rawKey]}/${p.item[maxKey]} (${p.pct}%) · ${fmtDate(p.item.finishedAt)}`;
      return `<circle class="trend-pt" cx="${xFor(p.idx).toFixed(1)}" cy="${yFor(p.pct).toFixed(1)}" r="4.5" fill="var(--bg-surface)" stroke="${color}" stroke-width="2.2" tabindex="0" data-tip="${esc(tip)}"><title>${esc(tip)}</title></circle>`;
    }).join("");
    return poly + circles;
  };

  const xLabels = trend.map((item, idx) => {
    if (trend.length > 8 && idx % Math.ceil(trend.length / 8) !== 0 && idx !== trend.length - 1) return "";
    return `<text x="${xFor(idx).toFixed(1)}" y="${h - 10}" text-anchor="middle" fill="var(--muted)" font-size="11">#${idx + 1}</text>`;
  }).join("");

  return `
    <svg class="trend-svg" viewBox="0 0 ${w} ${h}" role="img" aria-label="近期听力和阅读正确率趋势">
      ${gridLines}
      ${xLabels}
      ${buildSeries("listeningPct", "var(--focus)", "听力")}
      ${buildSeries("readingPct", "var(--brand)", "阅读")}
    </svg>
    <div class="trend-tooltip" id="trend-tooltip">将鼠标悬停在数据点上可查看场次、原始分与正确率。</div>`;
}

async function historyView(params, seq = state.routeSeq) {
  setDocumentTitle("历史与错题");
  const mode = params.get("mode") || "";
  const status = params.get("status") || "";
  const section = params.get("section") || "";
  const paperId = params.get("paperId") || "";
  const qtype = params.get("qtype") || "";
  const dedup = params.get("dedup") === "0" ? "0" : "1";
  const offset = Math.max(0, Number(params.get("offset") || 0));
  const woffset = Math.max(0, Number(params.get("woffset") || 0));
  const limit = 30;
  const qs = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (mode) qs.set("mode", mode);
  if (status) qs.set("status", status);
  if (section) qs.set("section", section);
  const wrongQs = new URLSearchParams({ limit: "60", offset: String(woffset), dedup });
  if (section) wrongQs.set("section", section);
  if (paperId) wrongQs.set("paperId", paperId);
  if (qtype) wrongQs.set("qtype", qtype);

  const [data, wrong, latestReviewData] = await Promise.all([
    api.get(`/api/history?${qs.toString()}`),
    api.get(`/api/wrong-items?${wrongQs.toString()}`),
    api.get("/api/review-positions/latest").catch(() => ({ position: null })),
  ]);
  if (!isRouteCurrent(seq)) return;
  const stats = data.stats;
  const rows = data.items.map((item) => {
    const scores = item.scores || {};
    const scoreText = ["listening", "reading"].map((s) => {
      const value = scores[s];
      return value ? `<span title="${s}">${s === "listening" ? "L" : "R"} ${value.rawScore}/${value.maxScore}</span>` : "";
    }).filter(Boolean).join(" · ");
    const action = item.status === "completed"
      ? `<a class="btn small" href="#/report/${item.attemptId}">报告</a>`
      : `<a class="btn small primary" href="#/exam/${item.attemptId}">继续</a>`;
    const deleteAction = item.status !== "running"
      ? `<button class="btn small danger" data-delete-attempt="${item.attemptId}">删除</button>`
      : "";
    return `<tr>
      <td><div>${esc(item.paperTitle)}</div><div class="tiny muted">${esc(item.paperVersion)} · ${item.sections.map(sectionLabelZh).join(" · ")}</div></td>
      <td><span class="badge">${item.mode === "full" ? "全真" : "练习"}</span></td>
      <td>${statusBadge(item.status)}${item.interrupted && item.status !== "interrupted" ? ' <span class="badge warn">中断过</span>' : ""}</td>
      <td class="mono small">${scoreText || "—"}</td>
      <td class="small muted">${fmtDate(item.createdAt)}</td>
      <td class="right"><div class="row" style="justify-content:flex-end">${action}${deleteAction}</div></td>
    </tr>`;
  }).join("");

  const byType = (stats.byType || []).map((row) => {
    const acc = Number(row.accuracy || 0);
    const barCls = acc >= 80 ? "high" : acc >= 60 ? "mid" : "low";
    return `<tr class="clickable-row" data-filter-type="${esc(row.type)}" title="点击筛选该题型错题">
      <td>${esc(formatTypeLabel(row.type))}</td>
      <td class="num mono">${row.correct}/${row.total}</td>
      <td class="num"><div class="acc-bar-wrap"><div class="acc-bar"><div class="acc-bar-fill ${barCls}" style="width:${acc}%"></div></div><span class="mono">${acc}%</span></div></td>
    </tr>`;
  }).join("");

  const paperOptions = (wrong.papers || []).map((p) =>
    `<option value="${esc(p.paperId)}" ${paperId === p.paperId ? "selected" : ""}>${esc(p.paperTitle)}</option>`
  ).join("");

  const wrongRows = wrong.items.map((item) => `
    <label class="wrong-row">
      <input type="checkbox" class="wrong-check" data-attempt="${item.attemptId}" data-version="${item.paperVersionId || ""}" data-paper="${esc(item.paperId || "")}" data-item="${esc(item.itemId)}">
      <div>
        <div class="row" style="gap:6px">
          <strong>Q${(item.numbers || []).join("–")}</strong>
          <span>${esc(item.prompt)}</span>
          ${item.wrongCount > 1 ? `<span class="badge danger">错 ${item.wrongCount} 次</span>` : ""}
        </div>
        <div class="meta">${esc(item.paperTitle)} · ${sectionLabelZh(item.section)} · ${esc(formatReasonZh(item.reason))} · <a href="#/review/${item.attemptId}">查看原卷</a></div>
        <div class="small">最近作答：<span style="color:var(--danger)">${esc(item.userDisplay)}</span> · 正确答案：<span style="color:var(--ok)">${esc(displayCorrect(item.correctAnswer))}</span></div>
      </div>
      <span class="badge">${esc(sectionLabelZh(item.section))}</span>
    </label>`).join("");

  const histListen = formatScoreSummaryCard(stats.scoreSummary?.listening, "听力");
  const histRead = formatScoreSummaryCard(stats.scoreSummary?.reading, "阅读");
  const content = `
    <div class="page-head">
      <div><h1>历史与错题</h1><div class="sub">成绩走势、题型薄弱项与错题重练。重练不会覆盖历史成绩。</div></div>
      <div class="row"><button class="btn" id="export-all-highlights">导出全部高亮</button></div>
    </div>
    ${renderLastReviewBanner(null, latestReviewData?.position || null)}
    <div class="stats-grid">
      <div class="stat-box"><div class="label">已完成</div><div class="value">${stats.completedAttempts}</div></div>
      <div class="stat-box"><div class="label">${esc(histListen.label)}</div><div class="value">${histListen.valueHtml}</div><div class="tiny muted">${esc(histListen.hintText)}</div></div>
      <div class="stat-box"><div class="label">${esc(histRead.label)}</div><div class="value">${histRead.valueHtml}</div><div class="tiny muted">${esc(histRead.hintText)}</div></div>
      <div class="stat-box"><div class="label">写作完成次数</div><div class="value">${stats.writingAttempts}</div></div>
    </div>

    <section class="card trend-card">
      <div class="row-between mb-2">
        <h2 class="mb-0">成绩正确率走势（最近 20 场）</h2>
        <div class="trend-legend">
          <span><span class="trend-dot" style="background:var(--focus)"></span>听力</span>
          <span><span class="trend-dot" style="background:var(--brand)"></span>阅读</span>
        </div>
      </div>
      ${renderTrendChart(stats.trend || [])}
    </section>

    <div class="grid-2">
      <section class="card">
        <div class="row-between mb-2"><h2 class="mb-0">考试记录</h2><span class="small muted">${data.total} 条</span></div>
        <div class="filter-bar">
          <select id="filter-mode"><option value="">全部模式</option><option value="full" ${mode === "full" ? "selected" : ""}>全真</option><option value="practice" ${mode === "practice" ? "selected" : ""}>练习</option></select>
          <select id="filter-status"><option value="">全部状态</option><option value="completed" ${status === "completed" ? "selected" : ""}>已完成</option><option value="unfinished" ${status === "unfinished" ? "selected" : ""}>未完成</option><option value="interrupted" ${status === "interrupted" ? "selected" : ""}>中断</option></select>
          <select id="filter-section"><option value="">全部科目</option><option value="listening" ${section === "listening" ? "selected" : ""}>听力</option><option value="reading" ${section === "reading" ? "selected" : ""}>阅读</option><option value="writing" ${section === "writing" ? "selected" : ""}>写作</option></select>
        </div>
        ${data.items.length ? `<table class="table"><thead><tr><th>试卷</th><th>模式</th><th>状态</th><th>分数</th><th>创建时间</th><th></th></tr></thead><tbody>${rows}</tbody></table>` : `<div class="empty">还没有符合条件的考试记录。</div>`}
        <div class="row-between mt-2">
          <span class="small muted">${data.total ? `第 ${data.offset + 1}–${Math.min(data.offset + data.limit, data.total)} 条，共 ${data.total} 条` : "0 条"}</span>
          <div class="row">
            <button class="btn small" id="history-prev" ${offset === 0 ? "disabled" : ""}>上一页</button>
            <button class="btn small" id="history-next" ${offset + limit >= data.total ? "disabled" : ""}>下一页</button>
          </div>
        </div>
      </section>
      <section class="card">
        <div class="row-between mb-2"><h2 class="mb-0">题型正确率</h2><span class="small muted">基于已完成记录</span></div>
        ${byType ? `<table class="table"><thead><tr><th>题型</th><th class="num">正确/题数</th><th class="num">正确率</th></tr></thead><tbody>${byType}</tbody></table>` : `<div class="empty">完成听力或阅读后显示统计。</div>`}
      </section>
    </div>

    <section class="card mt-2" id="wrong-section">
      <div class="row-between mb-2">
        <div><h2 class="mb-0">错题重练</h2><p class="small muted mb-0">错题、空白和超字数都计入；勾选同一场或同卷错题即可一键新建练习。</p></div>
        <div class="row">
          <button class="btn small" id="wrong-select-same" ${wrong.items.length ? "" : "disabled"}>全选当前首卷错题</button>
          <label class="check small" title="取消勾选则不限时精做错题"><input type="checkbox" id="wrong-retry-timed" checked> 计时</label>
          <button class="btn primary" id="retry-selected" disabled>重做所选</button>
        </div>
      </div>
      <div class="wrong-toolbar">
        <select id="wrong-paper-filter" aria-label="按试卷筛选错题">
          <option value="">全部试卷</option>
          ${paperOptions}
        </select>
        <select id="wrong-qtype-filter" aria-label="按题型筛选错题">
          <option value="">全部题型</option>
          <option value="completion" ${qtype === "completion" ? "selected" : ""}>填空/笔记/表格</option>
          <option value="judgment" ${qtype === "judgment" ? "selected" : ""}>判断题</option>
          <option value="matching" ${qtype === "matching" ? "selected" : ""}>配对题</option>
          <option value="plain" ${qtype === "plain" ? "selected" : ""}>选择/常规题</option>
          <option value="diagram" ${qtype === "diagram" ? "selected" : ""}>图表/流程</option>
        </select>
        <label class="check"><input type="checkbox" id="wrong-dedup" ${dedup === "1" ? "checked" : ""}> 合并同一道题的重复错误</label>
      </div>
      ${wrong.items.length ? `<div class="wrong-list">${wrongRows}</div>` : `<div class="empty">当前筛选条件下没有错题。</div>`}
      <div class="row-between mt-2">
        <p class="small muted mb-0">${wrong.total ? `第 ${wrong.offset + 1}–${Math.min(wrong.offset + wrong.limit, wrong.total)} 条，共 ${wrong.total} 条；支持跨记录合并重做同一套试卷的所有错题。` : "暂无错题。"}</p>
        <div class="row">
          <button class="btn small" id="wrong-prev" ${woffset === 0 ? "disabled" : ""}>上一页</button>
          <button class="btn small" id="wrong-next" ${woffset + 60 >= wrong.total ? "disabled" : ""}>下一页</button>
        </div>
      </div>
    </section>`;
  mount(shell("history", content));
  bindLastReviewBanner();

  const tooltip = document.getElementById("trend-tooltip");
  $$(".trend-pt").forEach((pt) => {
    const showTip = () => { if (tooltip) tooltip.textContent = pt.dataset.tip || ""; };
    pt.addEventListener("mouseenter", showTip);
    pt.addEventListener("focus", showTip);
  });

  document.getElementById("export-all-highlights")?.addEventListener("click", exportAllHighlights);
  $$("[data-delete-attempt]").forEach((button) => button.addEventListener("click", async () => {
    const attemptId = Number(button.dataset.deleteAttempt);
    const confirmed = await confirmDialog(
      "删除考试记录？",
      "会删除这场考试的答案、报告、标注和错题记录；试卷本身不会删除。此操作不能撤销。",
      { okLabel: "删除", danger: true },
    );
    if (!confirmed) return;
    try {
      await api.delete(`/api/attempts/${attemptId}`);
      clearLastReview(attemptId);
      toast("考试记录已删除", "ok");
      router();
    } catch (err) {
      toast(err.message, "error");
    }
  }));

  const go = (nextOffset = 0, nextWrong = 0) => {
    const next = new URLSearchParams();
    const m = document.getElementById("filter-mode")?.value;
    const s = document.getElementById("filter-status")?.value;
    const sec = document.getElementById("filter-section")?.value;
    const pid = document.getElementById("wrong-paper-filter")?.value;
    const qt = document.getElementById("wrong-qtype-filter")?.value;
    const dd = document.getElementById("wrong-dedup")?.checked ? "1" : "0";
    if (m) next.set("mode", m);
    if (s) next.set("status", s);
    if (sec) next.set("section", sec);
    if (pid) next.set("paperId", pid);
    if (qt) next.set("qtype", qt);
    if (dd !== "1") next.set("dedup", dd);
    if (nextOffset > 0) next.set("offset", String(nextOffset));
    if (nextWrong > 0) next.set("woffset", String(nextWrong));
    navigate(`#/history${next.toString() ? `?${next.toString()}` : ""}`);
  };
  ["filter-mode", "filter-status", "filter-section", "wrong-paper-filter", "wrong-qtype-filter", "wrong-dedup"]
    .forEach((id) => document.getElementById(id)?.addEventListener("change", () => go(0, 0)));
  $$(".clickable-row[data-filter-type]").forEach((row) => row.addEventListener("click", () => {
    const [sec, qt] = String(row.dataset.filterType || "").split(":");
    const next = new URLSearchParams();
    if (sec) next.set("section", sec);
    if (qt) next.set("qtype", qt);
    if (dedup !== "1") next.set("dedup", dedup);
    navigate(`#/history?${next.toString()}`);
  }));
  if (qtype) {
    requestAnimationFrame(() => document.getElementById("wrong-section")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }
  document.getElementById("history-prev")?.addEventListener("click", () => go(Math.max(0, offset - limit), woffset));
  document.getElementById("history-next")?.addEventListener("click", () => go(offset + limit, woffset));
  document.getElementById("wrong-prev")?.addEventListener("click", () => go(offset, Math.max(0, woffset - 60)));
  document.getElementById("wrong-next")?.addEventListener("click", () => go(offset, woffset + 60));

  const checks = $$(".wrong-check");
  const retry = document.getElementById("retry-selected");
  const updateRetry = () => {
    const selected = checks.filter((c) => c.checked);
    retry.disabled = selected.length === 0;
    retry.textContent = selected.length ? `重做所选（${selected.length}）` : "重做所选";
  };
  checks.forEach((check) => check.addEventListener("change", updateRetry));
  document.getElementById("wrong-select-same")?.addEventListener("click", () => {
    if (!checks.length) return;
    const targetVersion = checks[0].dataset.version;
    checks.forEach((c) => { c.checked = c.dataset.version === targetVersion; });
    updateRetry();
  });
  retry?.addEventListener("click", async () => {
    const selected = checks.filter((c) => c.checked);
    if (!selected.length) return;
    const versionId = Number(selected[0].dataset.version || 0);
    if (selected.some((c) => Number(c.dataset.version || 0) !== versionId)) {
      toast("一次只能重做同一套试卷的错题（建议先点击“全选当前首卷错题”）。", "error");
      return;
    }
    const timedRetry = Boolean(document.getElementById("wrong-retry-timed")?.checked);
    const attemptIds = new Set(selected.map((c) => Number(c.dataset.attempt)));
    const payload = attemptIds.size === 1
      ? { attemptId: [...attemptIds][0], itemIds: selected.map((c) => c.dataset.item), timed: timedRetry }
      : { versionId, itemIds: selected.map((c) => c.dataset.item), timed: timedRetry };
    retry.disabled = true;
    try {
      const data = await api.post("/api/retries", payload);
      navigate(`#/exam/${data.attemptId}`);
    } catch (err) {
      toast(err.message, "error");
      retry.disabled = false;
    }
  });
}

function displayCorrect(answer) {
  if (!answer) return "—";
  if (answer.kind === "text") return (answer.accepted || [])[0] || "—";
  if (answer.kind === "single") {
    if (answer.paired) return String(answer.text || answer.optionId || "");
    return answer.optionId === answer.text ? (answer.text || "") : `${answer.optionId ? `${answer.optionId}. ` : ""}${answer.text || ""}`;
  }
  if (answer.kind === "multi") return (answer.optionIds || []).map((id, i) => `${id}. ${answer.texts?.[i] || ""}`).join("; ");
  return String(answer);
}

async function settingsView(seq = state.routeSeq) {
  setDocumentTitle("设置");
  const [settings, papersResp] = await Promise.all([
    api.get("/api/settings"),
    api.get("/api/papers?includeArchived=1").catch(() => ({ items: [] })),
  ]);
  if (!isRouteCurrent(seq)) return;
  state.settings = { ...state.settings, ...settings };
  const archivedById = new Map();
  for (const item of papersResp?.items || []) {
    if (item.archived && !archivedById.has(item.paperId)) archivedById.set(item.paperId, item);
  }
  const archivedPapers = Array.from(archivedById.values());
  const curTheme = state.settings.theme || "light";
  const curReadingFont = state.settings.readingFont || "sans";
  const content = `
    <div class="page-head"><div><h1>设置与数据</h1><div class="sub">界面主题、字号、音量与本地数据备份恢复。</div></div></div>
    <div class="settings-grid">
      <section class="card">
        <h2>界面与显示</h2>
        <div class="setting-row">
          <span>界面主题</span>
          <div class="theme-grid" style="grid-column:2 / -1">
            ${THEMES.map((item) => `
              <button type="button" class="theme-chip ${curTheme === item.id ? "active" : ""}" data-set-theme="${item.id}">
                <span class="theme-swatch ${item.id}"></span><span>${esc(item.label)}</span>
              </button>`).join("")}
          </div>
        </div>
        <div class="setting-row">
          <span>阅读字体</span>
          <div class="seg-control" style="grid-column:2 / -1">
            <button type="button" class="seg-btn ${curReadingFont === "sans" ? "active" : ""}" data-set-rfont="sans">无衬线（现代清晰）</button>
            <button type="button" class="seg-btn ${curReadingFont === "serif" ? "active" : ""}" data-set-rfont="serif">衬线体（纸质书刊）</button>
          </div>
        </div>
        <div class="setting-row"><label for="set-font">题目字号</label><input id="set-font" type="range" min="14" max="22" step="1" value="${state.settings.fontSize}"><span class="mono" id="set-font-value">${state.settings.fontSize}px</span></div>
        <div class="setting-row"><label for="set-volume">默认音量</label><input id="set-volume" type="range" min="0" max="1" step="0.05" value="${state.settings.volume}"><span class="mono" id="set-volume-value">${Math.round(state.settings.volume * 100)}%</span></div>
        <p class="small muted mt-2 mb-0">外观修改会实时应用到全局，也可在考试顶栏点击「外观 · Aa」快速调整。</p>
      </section>
      <section class="card">
        <h2>备份与恢复</h2>
        <p class="small muted">“个人数据备份”只含数据库与口语录音，体积小且几秒完成；“完整备份”另含全部题库与音频素材，适合跨机迁移。恢复前会先保留当前副本。</p>
        <div class="row" style="flex-wrap:wrap">
          <button class="btn primary" id="backup-user-btn">下载个人数据备份</button>
          <button class="btn" id="backup-btn">下载完整备份</button>
          <label class="btn" style="cursor:pointer">选择备份<input id="restore-file" type="file" accept=".zip" hidden></label>
          <button class="btn" id="restore-btn" disabled>恢复</button>
        </div>
        <p id="backup-status" class="small muted mt-2 mb-0">恢复只在没有未完成考试或进行中的口语模考时进行。恢复后请重启 IELTS Local 再查看记录。</p>
      </section>
      <section class="card">
        <h2>题包导入</h2>
        <p class="small muted">按模板准备 manifest.json / content.json / keys.json / review.json / assets，然后导入单套试卷 ZIP（支持批量多选）。</p>
        <a class="btn" href="#/import">前往导入题包</a>
      </section>
      <section class="card">
        <h2>已归档试卷</h2>
        ${archivedPapers.length
          ? `<div class="unfinished-list">${archivedPapers.map((p) => `
              <div class="unfinished-row">
                <div class="main"><strong>${esc(p.title)}</strong><div class="meta">已归档 · ${fmtDate(p.archivedAt)}</div></div>
                <button type="button" class="btn small" data-restore-paper="${esc(p.paperId)}">恢复到题库</button>
              </div>`).join("")}</div>`
          : `<p class="small muted mb-0">当前没有已归档试卷。在题库卡片点击「归档」可隐藏不常做的试卷。</p>`}
      </section>
      <section class="card danger-zone">
        <h2>使用边界</h2>
        <p class="small mb-0">本软件专注个人离线练习（听/读/写/口语）；不提供 AI 写作评分、口语官方估分、账号、云同步或监考。写作显示“未批改”，不生成 overall band。</p>
      </section>
    </div>`;
  mount(shell("settings", content));
  const persistSettings = debounce((patch) => {
    saveSettings(patch).catch((err) => toast(err.message, "error"));
  }, 260);
  $$("[data-set-theme]").forEach((btn) => btn.addEventListener("click", () => {
    state.settings.theme = btn.dataset.setTheme;
    applySettings();
    $$("[data-set-theme]").forEach((b) => b.classList.toggle("active", b === btn));
    persistSettings({ theme: state.settings.theme });
  }));
  $$("[data-set-rfont]").forEach((btn) => btn.addEventListener("click", () => {
    state.settings.readingFont = btn.dataset.setRfont;
    applySettings();
    $$("[data-set-rfont]").forEach((b) => b.classList.toggle("active", b === btn));
    persistSettings({ readingFont: state.settings.readingFont });
  }));
  const font = document.getElementById("set-font");
  const volume = document.getElementById("set-volume");
  font?.addEventListener("input", () => {
    state.settings.fontSize = Number(font.value);
    document.getElementById("set-font-value").textContent = `${font.value}px`;
    applySettings();
    persistSettings({ fontSize: state.settings.fontSize });
  });
  volume?.addEventListener("input", () => {
    state.settings.volume = Number(volume.value);
    document.getElementById("set-volume-value").textContent = `${Math.round(state.settings.volume * 100)}%`;
    persistSettings({ volume: state.settings.volume });
  });
  const onSettingsChanged = () => {
    const theme = state.settings.theme || "light";
    const rfont = state.settings.readingFont || "sans";
    const fsize = Number(state.settings.fontSize || 17);
    $$("[data-set-theme]").forEach((b) => b.classList.toggle("active", b.dataset.setTheme === theme));
    $$("[data-set-rfont]").forEach((b) => b.classList.toggle("active", b.dataset.setRfont === rfont));
    if (font) font.value = String(fsize);
    const fv = document.getElementById("set-font-value");
    if (fv) fv.textContent = `${fsize}px`;
  };
  window.addEventListener("ielts:settings-changed", onSettingsChanged);
  registerPageController({
    id: "settings",
    destroy: () => window.removeEventListener("ielts:settings-changed", onSettingsChanged),
  });

  const backupStatus = document.getElementById("backup-status");
  const startBackupDownload = async (scope, button) => {
    const originalLabel = button.textContent;
    button.disabled = true;
    button.textContent = scope === "full" ? "正在打包完整备份…" : "正在打包个人数据…";
    if (backupStatus) {
      backupStatus.textContent = scope === "full"
        ? "正在打包数据库与全部音频素材，请稍候（打包完成后会自动开始下载）…"
        : "正在打包数据库与个人录音…";
    }
    try {
      const prepared = await api.post("/api/backups/prepare", { scope });
      const link = document.createElement("a");
      link.href = prepared.downloadUrl;
      link.download = prepared.filename;
      document.body.append(link);
      link.click();
      link.remove();
      const mb = (Number(prepared.size || 0) / (1024 * 1024)).toFixed(1);
      if (backupStatus) backupStatus.textContent = `备份已生成（${mb} MB）：${prepared.filename}`;
      toast(`备份已开始下载（${mb} MB）`, "ok");
    } catch (err) {
      if (backupStatus) backupStatus.textContent = err.message || "备份失败";
      toast(err.message, "error");
    } finally {
      button.disabled = false;
      button.textContent = originalLabel;
    }
  };
  document.getElementById("backup-user-btn")?.addEventListener("click", (event) => startBackupDownload("user", event.currentTarget));
  document.getElementById("backup-btn")?.addEventListener("click", (event) => startBackupDownload("full", event.currentTarget));
  const fileInput = document.getElementById("restore-file");
  const restoreBtn = document.getElementById("restore-btn");
  fileInput?.addEventListener("change", () => { restoreBtn.disabled = !fileInput.files?.length; });
  restoreBtn?.addEventListener("click", async () => {
    const file = fileInput.files?.[0];
    if (!file) return;
    if (!(await confirmDialog("恢复备份", "恢复会覆盖当前数据库和题库。软件会先自动保留一份当前数据副本。确定继续？", { okLabel: "恢复" }))) return;
    restoreBtn.disabled = true;
    try {
      const result = await api.upload("/api/restore", file);
      toast(result.message || "恢复完成，请重启", "ok");
      const missingHtml = result.missingResources?.length
        ? `<p class="small" style="color:var(--warn, #d97706)">提示：以下题库或口语素材在当前环境中缺失（请使用同版本完整来源补齐）：${esc(result.missingResources.join("、"))}</p>`
        : "";
      await showModal({ title: "恢复完成", body: `<p>${esc(result.message || "请重启软件")}</p>${missingHtml}<p class="small muted">关闭当前服务后重新启动 IELTS Local。</p>`, actions: [{ label: "知道了", value: true, primary: true }] });
    } catch (err) {
      toast(err.message, "error");
    } finally {
      restoreBtn.disabled = false;
    }
  });
  $$("[data-restore-paper]").forEach((btn) => btn.addEventListener("click", async () => {
    const paperId = btn.dataset.restorePaper;
    btn.disabled = true;
    try {
      await api.post(`/api/papers/${encodeURIComponent(paperId)}/restore`);
      toast("试卷已恢复到题库", "ok");
      settingsView();
    } catch (err) {
      btn.disabled = false;
      toast(err.message, "error");
    }
  }));
}

async function exportAllHighlights() {
  const button = document.getElementById("export-all-highlights");
  if (!button) return;
  button.disabled = true;
  try {
    const result = await api.post("/api/highlights/export-all");
    await showModal({
      title: "全部高亮已导出",
      body: `<p>已生成 ${result.count} 个 Markdown 文件，保存在：</p><p class="mono">${esc(result.folder)}</p>`,
      actions: [{ label: "知道了", value: true, primary: true }],
    });
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
  }
}

function buildPageNumbers(currentPage, totalPages) {
  if (totalPages <= 1) return [1];
  const pages = new Set([1, totalPages]);
  for (let p = Math.max(1, currentPage - 2); p <= Math.min(totalPages, currentPage + 2); p += 1) {
    pages.add(p);
  }
  const sorted = Array.from(pages).sort((a, b) => a - b);
  const out = [];
  let prev = 0;
  for (const p of sorted) {
    if (prev && p - prev > 1) out.push("…");
    out.push(p);
    prev = p;
  }
  return out;
}

async function notesBankView(params, seq = state.routeSeq) {
  setDocumentTitle("生词与高亮总库");
  const search = params.get("search") || "";
  const color = params.get("color") || "";
  const paperId = params.get("paperId") || "";
  const onlyNotes = params.get("onlyNotes") == null ? true : params.get("onlyNotes") === "1";

  const VALID_LIMITS = [20, 30, 60, 100];
  let savedLimit = 30;
  try { savedLimit = Number(localStorage.getItem("vocab-limit") || 30); } catch { /* ignore */ }
  const rawLimit = Number(params.get("limit") || savedLimit || 30);
  const limit = VALID_LIMITS.includes(rawLimit) ? rawLimit : 30;

  let page = 1;
  let offset = 0;
  if (params.has("page")) {
    page = Math.max(1, Math.floor(Number(params.get("page") || 1)) || 1);
    offset = (page - 1) * limit;
  } else if (params.has("offset")) {
    offset = Math.max(0, Math.floor(Number(params.get("offset") || 0)) || 0);
    page = Math.floor(offset / limit) + 1;
  }

  const fetchPage = async (reqOffset) => {
    const qs = new URLSearchParams({ limit: String(limit), offset: String(reqOffset) });
    if (search) qs.set("search", search);
    if (color) qs.set("color", color);
    if (paperId) qs.set("paperId", paperId);
    if (onlyNotes) qs.set("onlyNotes", "1");
    return api.get(`/api/highlights?${qs.toString()}`);
  };

  let data = await fetchPage(offset);
  if (!isRouteCurrent(seq)) return;

  let totalCount = Number(data.total || 0);
  if (totalCount > 0 && offset >= totalCount) {
    const lastPage = Math.max(1, Math.ceil(totalCount / limit));
    page = lastPage;
    offset = (lastPage - 1) * limit;
    data = await fetchPage(offset);
    if (!isRouteCurrent(seq)) return;
    totalCount = Number(data.total || 0);
  }

  const csvQs = new URLSearchParams();
  if (search) csvQs.set("search", search);
  if (color) csvQs.set("color", color);
  if (paperId) csvQs.set("paperId", paperId);
  if (onlyNotes) csvQs.set("onlyNotes", "1");
  const csvHref = `/api/highlights/export.csv${csvQs.toString() ? `?${csvQs.toString()}` : ""}`;

  let layout = "grid";
  try {
    if (localStorage.getItem("vocab-layout") === "list") layout = "list";
  } catch {
    // Ignore storage access failures.
  }
  let showAll = false;
  const revealedIds = new Set();
  const items = data.items || [];
  const paperOptions = (data.papers || []).map((p) =>
    `<option value="${esc(p.paperId)}" ${paperId === p.paperId ? "selected" : ""}>${esc(p.paperTitle)}</option>`
  ).join("");

  const renderPager = (pos) => {
    const totalPages = Math.max(1, Math.ceil(totalCount / limit));
    const startIdx = totalCount ? offset + 1 : 0;
    const endIdx = totalCount ? Math.min(offset + items.length, totalCount) : 0;
    const rangeText = totalCount ? `第 ${startIdx}–${endIdx} 条 / 共 ${totalCount} 条` : "共 0 条";
    const pageButtons = totalPages > 1
      ? `<div class="vocab-pager-pages">
          <button type="button" class="pager-btn" data-vocab-goto="${page - 1}" ${page <= 1 ? "disabled" : ""} aria-label="上一页">‹ 上一页</button>
          ${buildPageNumbers(page, totalPages).map((p) => (p === "…"
            ? `<span class="pager-ellipsis">…</span>`
            : `<button type="button" class="pager-btn ${p === page ? "active" : ""}" data-vocab-goto="${p}">${p}</button>`)).join("")}
          <button type="button" class="pager-btn" data-vocab-goto="${page + 1}" ${page >= totalPages ? "disabled" : ""} aria-label="下一页">下一页 ›</button>
        </div>`
      : "";
    const pageJump = totalPages > 1
      ? `<select data-vocab-page-select aria-label="选择页码">${Array.from({ length: totalPages }, (_, i) => i + 1).map((p) => `<option value="${p}" ${p === page ? "selected" : ""}>第 ${p} / ${totalPages} 页</option>`).join("")}</select>`
      : "";
    const limitSelect = `<select data-vocab-limit aria-label="每页显示条数">${VALID_LIMITS.map((n) => `<option value="${n}" ${n === limit ? "selected" : ""}>${n} 条/页</option>`).join("")}</select>`;
    return `<div class="vocab-pager" data-vocab-pager="${pos}">
      <span class="small muted" data-vocab-range>${rangeText}</span>
      ${pageButtons}
      <div class="vocab-pager-jump">${pageJump}${limitSelect}</div>
    </div>`;
  };

  const renderItems = () => items.map((item) => {
    const colorCls = normalizeHighlightColor(item.color);
    const hasNote = Boolean(item.note?.trim());
    const isOpen = hasNote && (showAll || revealedIds.has(String(item.id)));
    const pill = hasNote
      ? `<button type="button" class="vocab-reveal-pill" data-vocab-toggle="${item.id}" aria-expanded="${isOpen}">${isOpen ? "收起 ▴" : "释义 ▾"}</button>`
      : `<span class="vocab-reveal-pill muted-pill">无笔记</span>`;
    const meaningBox = hasNote
      ? `<div class="vocab-meaning" data-vocab-meaning ${isOpen ? "" : "hidden"}>${renderNoteHtml(item.note)}</div>`
      : "";
    const colorLabel = { yellow: "不理解", blue: "做题关键", pink: "句中单词", none: "仅笔记" }[colorCls] || "不理解";
    return `<article class="vocab-item ${isOpen ? "is-open" : ""}" data-vocab-id="${item.id}" data-color="${colorCls}">
      <div class="vocab-item-main">
        <div class="vocab-quote">${esc(item.quote)}</div>
        <span class="vocab-color-tag ${esc(colorCls)}">${esc(colorLabel)}</span>
        ${pill}
      </div>
      ${meaningBox}
      <div class="vocab-item-foot">
        <span class="vocab-paper" title="${esc(item.paperTitle)}">${esc(item.paperTitle)}</span>
        <div class="vocab-micro-actions">
          ${item.attemptStatus === "completed" ? `<a class="vocab-act" href="#/review/${item.attemptId}?ann=${item.id}">原卷</a>` : `<a class="vocab-act" href="#/exam/${item.attemptId}">续考</a>`}
          <button type="button" class="vocab-act" data-vocab-edit="${item.id}">编辑</button>
          <button type="button" class="vocab-act danger" data-vocab-delete="${item.id}">删除</button>
        </div>
      </div>
    </article>`;
  }).join("");

  const renderListOrEmpty = () => (items.length
    ? `<div class="${layout === "list" ? "vocab-list" : "vocab-grid"}">${renderItems()}</div>`
    : `<div class="empty">还没有符合条件的高亮或笔记。在阅读/听力/写作中划选文本即可收藏到这里。</div>`);

  mount(shell("notes", `
    <div class="page-head">
      <div><h1>生词与高亮总库</h1><div class="sub">默认只看有笔记的条目，方便主动回忆；需要时可取消筛选查看全部高亮。</div></div>
      <div class="row">
        <div class="seg-control" role="group" aria-label="视图切换">
          <button type="button" class="seg-btn ${layout === "grid" ? "active" : ""}" id="vocab-layout-grid">卡片</button>
          <button type="button" class="seg-btn ${layout === "list" ? "active" : ""}" id="vocab-layout-list">列表</button>
        </div>
        <button type="button" class="btn" id="vocab-toggle-all">全部展开</button>
        <a class="btn primary" href="${csvHref}">导出 Anki CSV</a>
      </div>
    </div>
    <section class="paper-toolbar">
      <input type="search" id="vocab-search" value="${esc(search)}" placeholder="搜索英文原句、笔记或试卷…" autocomplete="off">
      <select id="vocab-paper" aria-label="按试卷筛选"><option value="">全部试卷</option>${paperOptions}</select>
      <select id="vocab-color" aria-label="按颜色筛选">
        <option value="">全部颜色</option>
        <option value="yellow" ${color === "yellow" ? "selected" : ""}>不理解</option>
        <option value="blue" ${color === "blue" ? "selected" : ""}>做题关键</option>
        <option value="pink" ${color === "pink" ? "selected" : ""}>句中单词</option>
        <option value="none" ${color === "none" ? "selected" : ""}>仅保留笔记</option>
      </select>
      <label class="check"><input type="checkbox" id="vocab-only-notes" ${onlyNotes ? "checked" : ""}> 只看有笔记</label>
      <span class="small muted" id="vocab-total-count">共 ${totalCount} 条</span>
    </section>
    <div id="vocab-pager-top">${renderPager("top")}</div>
    <div id="vocab-grid-root">${renderListOrEmpty()}</div>
    <div id="vocab-pager-bottom">${renderPager("bottom")}</div>
  `));

  const goPage = (nextPage = 1, nextLimit = limit) => {
    try { localStorage.setItem("vocab-limit", String(nextLimit)); } catch { /* ignore */ }
    const nextTotalPages = Math.max(1, Math.ceil(totalCount / nextLimit));
    const clampedPage = Math.max(1, Math.min(nextTotalPages, Math.floor(Number(nextPage) || 1)));
    const next = new URLSearchParams();
    const s = document.getElementById("vocab-search")?.value.trim() || "";
    const p = document.getElementById("vocab-paper")?.value || "";
    const c = document.getElementById("vocab-color")?.value || "";
    const on = Boolean(document.getElementById("vocab-only-notes")?.checked);
    if (s) next.set("search", s);
    if (p) next.set("paperId", p);
    if (c) next.set("color", c);
    next.set("onlyNotes", on ? "1" : "0");
    if (nextLimit !== 30) next.set("limit", String(nextLimit));
    if (clampedPage > 1) next.set("page", String(clampedPage));
    navigate(`#/notes${next.toString() ? `?${next.toString()}` : ""}`);
  };

  document.getElementById("vocab-search")?.addEventListener("keydown", (e) => { if (e.key === "Enter") goPage(1); });
  ["vocab-paper", "vocab-color", "vocab-only-notes"].forEach((id) => document.getElementById(id)?.addEventListener("change", () => goPage(1)));

  const bindPagerContainer = (container) => {
    container?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-vocab-goto]");
      if (!btn || btn.disabled) return;
      goPage(Number(btn.dataset.vocabGoto));
    });
    container?.addEventListener("change", (event) => {
      const pageSel = event.target.closest("[data-vocab-page-select]");
      if (pageSel) {
        goPage(Number(pageSel.value));
        return;
      }
      const limitSel = event.target.closest("[data-vocab-limit]");
      if (limitSel) {
        goPage(1, Number(limitSel.value));
      }
    });
  };
  const topPagerHost = document.getElementById("vocab-pager-top");
  const bottomPagerHost = document.getElementById("vocab-pager-bottom");
  bindPagerContainer(topPagerHost);
  bindPagerContainer(bottomPagerHost);

  const onPagerKey = (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (document.querySelector(".modal-backdrop")) return;
    const tag = event.target?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const totalPages = Math.max(1, Math.ceil(totalCount / limit));
    if (event.key === "ArrowLeft" && page > 1) {
      event.preventDefault();
      goPage(page - 1);
    } else if (event.key === "ArrowRight" && page < totalPages) {
      event.preventDefault();
      goPage(page + 1);
    }
  };
  window.addEventListener("keydown", onPagerKey);
  registerPageController({
    id: "notes",
    destroy: () => window.removeEventListener("keydown", onPagerKey),
  });

  const gridRoot = document.getElementById("vocab-grid-root");
  const toggleAllBtn = document.getElementById("vocab-toggle-all");
  const syncToggleAllBtn = () => {
    if (!toggleAllBtn) return;
    toggleAllBtn.textContent = showAll ? "全部隐藏" : "全部展开";
    toggleAllBtn.classList.toggle("primary", showAll);
  };
  const refreshGrid = () => {
    const countEl = document.getElementById("vocab-total-count");
    if (countEl) countEl.textContent = `共 ${totalCount} 条`;
    if (topPagerHost) topPagerHost.innerHTML = renderPager("top");
    if (bottomPagerHost) bottomPagerHost.innerHTML = renderPager("bottom");
    if (gridRoot) gridRoot.innerHTML = renderListOrEmpty();
    syncToggleAllBtn();
  };

  const setLayout = (nextLayout) => {
    layout = nextLayout;
    try { localStorage.setItem("vocab-layout", layout); } catch { /* ignore */ }
    document.getElementById("vocab-layout-grid")?.classList.toggle("active", layout === "grid");
    document.getElementById("vocab-layout-list")?.classList.toggle("active", layout === "list");
    refreshGrid();
  };
  document.getElementById("vocab-layout-grid")?.addEventListener("click", () => setLayout("grid"));
  document.getElementById("vocab-layout-list")?.addEventListener("click", () => setLayout("list"));

  toggleAllBtn?.addEventListener("click", () => {
    showAll = !showAll;
    if (!showAll) revealedIds.clear();
    refreshGrid();
  });

  const removeItemInPlace = (itemId) => {
    const idx = items.findIndex((x) => String(x.id) === String(itemId));
    if (idx >= 0) {
      items.splice(idx, 1);
      totalCount = Math.max(0, totalCount - 1);
    }
    revealedIds.delete(String(itemId));
    refreshGrid();
  };

  gridRoot?.addEventListener("click", async (event) => {
    const editBtn = event.target.closest("[data-vocab-edit]");
    if (editBtn) {
      const item = items.find((x) => String(x.id) === String(editBtn.dataset.vocabEdit));
      if (!item) return;
      noteDialog(item, {
        onSave: async (values) => {
          await api.put(`/api/attempts/${item.attemptId}/annotations`, {
            operations: [{ op: "update", id: item.id, note: values.note || "", color: values.color || "yellow" }],
          });
          item.note = values.note || "";
          item.color = values.color || "yellow";
          if ((color && item.color !== color) || (onlyNotes && !item.note.trim())) {
            removeItemInPlace(item.id);
          } else {
            refreshGrid();
          }
          toast("笔记已更新", "ok");
        },
        onDelete: async () => {
          await api.put(`/api/attempts/${item.attemptId}/annotations`, { operations: [{ op: "delete", id: item.id }] });
          toast("已删除", "ok");
          removeItemInPlace(item.id);
        },
        onUnhighlight: async ({ note } = {}) => {
          const ops = note?.trim()
            ? [{ op: "update", id: item.id, note, color: "none" }]
            : [{ op: "delete", id: item.id }];
          await api.put(`/api/attempts/${item.attemptId}/annotations`, { operations: ops });
          toast("已更新", "ok");
          if (note?.trim()) {
            item.note = note;
            item.color = "none";
            if (color && color !== "none") removeItemInPlace(item.id);
            else refreshGrid();
          } else {
            removeItemInPlace(item.id);
          }
        },
      });
      return;
    }
    const delBtn = event.target.closest("[data-vocab-delete]");
    if (delBtn) {
      const item = items.find((x) => String(x.id) === String(delBtn.dataset.vocabDelete));
      if (!item) return;
      if (!(await confirmDialog("删除这条高亮/笔记？", "会从对应试卷记录中一并删除。", { okLabel: "删除", danger: true }))) return;
      try {
        await api.put(`/api/attempts/${item.attemptId}/annotations`, { operations: [{ op: "delete", id: item.id }] });
        toast("已删除", "ok");
        removeItemInPlace(item.id);
      } catch (err) {
        toast(err.message, "error");
      }
      return;
    }

    if (event.target.closest("a")) return;
    if (event.target.closest("[data-vocab-meaning]") && window.getSelection()?.toString()) return;

    const card = event.target.closest(".vocab-item[data-vocab-id]");
    if (!card) return;
    const item = items.find((x) => String(x.id) === String(card.dataset.vocabId));
    if (!item) return;
    if (!item.note?.trim()) {
      toast("这条高亮暂无笔记，点击右下角「编辑」可补充释义");
      return;
    }

    const id = String(item.id);
    if (showAll) {
      showAll = false;
      revealedIds.clear();
      for (const candidate of items) {
        if (String(candidate.id) !== id && candidate.note?.trim()) revealedIds.add(String(candidate.id));
      }
      syncToggleAllBtn();
    } else if (revealedIds.has(id)) {
      revealedIds.delete(id);
    } else {
      revealedIds.add(id);
    }

    const open = revealedIds.has(id);
    card.classList.toggle("is-open", open);
    const meaning = card.querySelector("[data-vocab-meaning]");
    if (meaning) meaning.hidden = !open;
    const pill = card.querySelector("[data-vocab-toggle]");
    if (pill) {
      pill.setAttribute("aria-expanded", String(open));
      pill.textContent = open ? "收起 ▴" : "释义 ▾";
    }
  });
}

async function synonymsBankView(params, seq = state.routeSeq) {
  setDocumentTitle("同义替换卡片本");
  const search = params.get("search") || "";
  const section = params.get("section") || "";
  const paperId = params.get("paperId") || "";
  const onlyWrong = params.get("onlyWrong") === "1";

  const VALID_LIMITS = [20, 30, 60, 100];
  let savedLimit = 30;
  try { savedLimit = Number(localStorage.getItem("syn-limit") || 30); } catch { /* ignore */ }
  const rawLimit = Number(params.get("limit") || savedLimit || 30);
  const limit = VALID_LIMITS.includes(rawLimit) ? rawLimit : 30;

  let page = 1;
  let offset = 0;
  if (params.has("page")) {
    page = Math.max(1, Math.floor(Number(params.get("page") || 1)) || 1);
    offset = (page - 1) * limit;
  }

  const fetchPage = async (reqOffset) => {
    const qs = new URLSearchParams({ limit: String(limit), offset: String(reqOffset) });
    if (search) qs.set("search", search);
    if (section) qs.set("section", section);
    if (paperId) qs.set("paperId", paperId);
    if (onlyWrong) qs.set("onlyWrong", "1");
    return api.get(`/api/synonyms?${qs.toString()}`);
  };

  let data = await fetchPage(offset);
  if (!isRouteCurrent(seq)) return;

  let totalCount = Number(data.total || 0);
  if (totalCount > 0 && offset >= totalCount) {
    const lastPage = Math.max(1, Math.ceil(totalCount / limit));
    page = lastPage;
    offset = (lastPage - 1) * limit;
    data = await fetchPage(offset);
    if (!isRouteCurrent(seq)) return;
    totalCount = Number(data.total || 0);
  }

  const csvQs = new URLSearchParams();
  if (search) csvQs.set("search", search);
  if (section) csvQs.set("section", section);
  if (paperId) csvQs.set("paperId", paperId);
  if (onlyWrong) csvQs.set("onlyWrong", "1");
  const csvHref = `/api/synonyms/export.csv${csvQs.toString() ? `?${csvQs.toString()}` : ""}`;

  let layout = "grid";
  try {
    if (localStorage.getItem("syn-layout") === "list") layout = "list";
  } catch { /* ignore */ }
  let showAll = false;
  const revealedIds = new Set();
  const items = data.items || [];
  const stats = data.stats || {};
  const paperOptions = (data.papers || []).map((p) =>
    `<option value="${esc(p.paperId)}" ${paperId === p.paperId ? "selected" : ""}>${esc(p.paperTitle)}</option>`
  ).join("");

  const renderPager = (pos) => {
    const totalPages = Math.max(1, Math.ceil(totalCount / limit));
    const startIdx = totalCount ? offset + 1 : 0;
    const endIdx = totalCount ? Math.min(offset + items.length, totalCount) : 0;
    const rangeText = totalCount ? `第 ${startIdx}–${endIdx} 条 / 共 ${totalCount} 组同义替换` : "共 0 组";
    const pageButtons = totalPages > 1
      ? `<div class="vocab-pager-pages">
          <button type="button" class="pager-btn" data-syn-goto="${page - 1}" ${page <= 1 ? "disabled" : ""}>‹ 上一页</button>
          ${buildPageNumbers(page, totalPages).map((p) => (p === "…"
            ? `<span class="pager-ellipsis">…</span>`
            : `<button type="button" class="pager-btn ${p === page ? "active" : ""}" data-syn-goto="${p}">${p}</button>`)).join("")}
          <button type="button" class="pager-btn" data-syn-goto="${page + 1}" ${page >= totalPages ? "disabled" : ""}>下一页 ›</button>
        </div>`
      : "";
    return `<div class="vocab-pager" data-pager-pos="${pos}">
      <div class="small muted">${rangeText}</div>
      ${pageButtons}
      <div class="vocab-pager-jump">
        <label class="small muted">每页 <select data-syn-limit>${VALID_LIMITS.map((n) => `<option value="${n}" ${n === limit ? "selected" : ""}>${n}</option>`).join("")}</select> 条</label>
      </div>
    </div>`;
  };

  const renderCards = () => {
    if (!items.length) {
      return `<div class="empty">当前筛选条件下没有同义替换卡片。</div>`;
    }
    const cls = layout === "list" ? "vocab-list" : "vocab-grid";
    return `<div class="${cls}">${items.map((item) => {
      const open = showAll || revealedIds.has(String(item.id));
      const nums = item.numbers || [];
      const qStr = nums.length > 1 ? `Q${nums[0]}–${nums[nums.length - 1]}` : (nums.length === 1 ? `Q${nums[0]}` : "");
      return `<article class="vocab-item syn-item ${open ? "is-open" : ""}" data-syn-id="${esc(item.id)}" data-section="${esc(item.section)}">
        <div class="vocab-item-main">
          <div class="vocab-quote">${esc(item.questionTerm)}</div>
          <button type="button" class="vocab-reveal-pill" data-syn-toggle aria-expanded="${open}">${open ? "收起 ▴" : "看替换 ▾"}</button>
        </div>
        <div class="vocab-meaning" data-syn-meaning ${open ? "" : "hidden"}>${esc(item.passageTerm)}</div>
        <div class="vocab-item-foot">
          <span class="vocab-paper">${esc(item.paperTitle)} · ${esc(sectionLabelZh(item.section))}${qStr ? ` · ${esc(qStr)}` : ""}</span>
          ${item.wrongCount > 0 ? `<span class="syn-wrong-tag">错题 ×${item.wrongCount}</span>` : ""}
        </div>
      </article>`;
    }).join("")}</div>`;
  };

  const content = `
    <div class="page-head">
      <div>
        <div class="eyebrow">同义替换</div>
        <h1>同义替换卡片本</h1>
        <div class="sub">自动从全部已校对精讲（听力 ${stats.listeningTotal || 0} 组 · 阅读 ${stats.readingTotal || 0} 组）提取题干与原文同义替换。先看题干词回忆原文表达，再点击卡片核对。</div>
      </div>
      <div class="row">
        <button type="button" class="btn small ${showAll ? "primary" : ""}" id="syn-toggle-all">${showAll ? "全部隐藏" : "全部展开"}</button>
        <div class="seg" role="group" aria-label="布局切换">
          <button type="button" class="seg-btn ${layout === "grid" ? "active" : ""}" id="syn-layout-grid">卡片</button>
          <button type="button" class="seg-btn ${layout === "list" ? "active" : ""}" id="syn-layout-list">列表</button>
        </div>
        <a class="btn" href="${csvHref}" download="ielts-synonyms.csv">导出 Anki CSV</a>
      </div>
    </div>
    <section class="card mb-2">
      <div class="filter-bar">
        <input id="syn-search" type="search" value="${esc(search)}" placeholder="搜索题干表达、原文替换词、试卷或题号（如 q14）…" autocomplete="off" style="min-width:240px;flex:1">
        <select id="syn-section">
          <option value="">全部科目</option>
          <option value="listening" ${section === "listening" ? "selected" : ""}>听力（${stats.listeningTotal || 0}）</option>
          <option value="reading" ${section === "reading" ? "selected" : ""}>阅读（${stats.readingTotal || 0}）</option>
        </select>
        <select id="syn-paper">
          <option value="">全部试卷</option>
          ${paperOptions}
        </select>
        <label class="check"><input type="checkbox" id="syn-only-wrong" ${onlyWrong ? "checked" : ""}> 仅已做错题涉及（${stats.wrongTotal || 0}）</label>
        <span class="small muted" id="syn-total-count" style="margin-left:auto">共 ${totalCount} 组</span>
      </div>
    </section>
    <div id="syn-pager-top">${renderPager("top")}</div>
    <div id="syn-grid-root">${renderCards()}</div>
    <div id="syn-pager-bottom">${renderPager("bottom")}</div>`;
  mount(shell("synonyms", content));

  const go = (nextPage = 1, nextLimit = limit) => {
    const next = new URLSearchParams();
    const s = document.getElementById("syn-search")?.value?.trim() || "";
    const sec = document.getElementById("syn-section")?.value || "";
    const p = document.getElementById("syn-paper")?.value || "";
    const ow = document.getElementById("syn-only-wrong")?.checked ? "1" : "";
    if (s) next.set("search", s);
    if (sec) next.set("section", sec);
    if (p) next.set("paperId", p);
    if (ow) next.set("onlyWrong", ow);
    if (nextLimit !== 30) next.set("limit", String(nextLimit));
    try { localStorage.setItem("syn-limit", String(nextLimit)); } catch { /* ignore */ }
    if (nextPage > 1) next.set("page", String(nextPage));
    const q = next.toString();
    navigate(`#/synonyms${q ? `?${q}` : ""}`);
  };

  let searchTimer = null;
  document.getElementById("syn-search")?.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => go(1), 260);
  });
  document.getElementById("syn-section")?.addEventListener("change", () => go(1));
  document.getElementById("syn-paper")?.addEventListener("change", () => go(1));
  document.getElementById("syn-only-wrong")?.addEventListener("change", () => go(1));

  const topHost = document.getElementById("syn-pager-top");
  const botHost = document.getElementById("syn-pager-bottom");
  const bindPager = (host) => {
    host?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-syn-goto]");
      if (btn && !btn.disabled) go(Number(btn.dataset.synGoto));
    });
    host?.addEventListener("change", (e) => {
      const sel = e.target.closest("[data-syn-limit]");
      if (sel) go(1, Number(sel.value));
    });
  };
  bindPager(topHost);
  bindPager(botHost);

  const onSynKey = (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const tag = event.target?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    const totalPages = Math.max(1, Math.ceil(totalCount / limit));
    if (event.key === "ArrowLeft" && page > 1) {
      event.preventDefault();
      go(page - 1);
    } else if (event.key === "ArrowRight" && page < totalPages) {
      event.preventDefault();
      go(page + 1);
    }
  };
  window.addEventListener("keydown", onSynKey);
  registerPageController({
    id: "synonyms",
    destroy: () => window.removeEventListener("keydown", onSynKey),
  });

  const gridRoot = document.getElementById("syn-grid-root");
  const toggleAllBtn = document.getElementById("syn-toggle-all");
  const refresh = () => {
    if (gridRoot) gridRoot.innerHTML = renderCards();
    if (toggleAllBtn) {
      toggleAllBtn.textContent = showAll ? "全部隐藏" : "全部展开";
      toggleAllBtn.classList.toggle("primary", showAll);
    }
  };
  toggleAllBtn?.addEventListener("click", () => {
    showAll = !showAll;
    if (!showAll) revealedIds.clear();
    refresh();
  });
  const setLayout = (nextLayout) => {
    layout = nextLayout;
    try { localStorage.setItem("syn-layout", layout); } catch { /* ignore */ }
    document.getElementById("syn-layout-grid")?.classList.toggle("active", layout === "grid");
    document.getElementById("syn-layout-list")?.classList.toggle("active", layout === "list");
    refresh();
  };
  document.getElementById("syn-layout-grid")?.addEventListener("click", () => setLayout("grid"));
  document.getElementById("syn-layout-list")?.addEventListener("click", () => setLayout("list"));

  gridRoot?.addEventListener("click", (event) => {
    if (window.getSelection && !window.getSelection().isCollapsed) return;
    const card = event.target.closest("[data-syn-id]");
    if (!card) return;
    const id = String(card.dataset.synId);
    if (revealedIds.has(id)) revealedIds.delete(id);
    else revealedIds.add(id);
    const open = revealedIds.has(id);
    card.classList.toggle("is-open", open);
    const meaning = card.querySelector("[data-syn-meaning]");
    if (meaning) meaning.hidden = !open;
    const pill = card.querySelector("[data-syn-toggle]");
    if (pill) {
      pill.setAttribute("aria-expanded", String(open));
      pill.textContent = open ? "收起 ▴" : "看替换 ▾";
    }
  });
}

async function importView() {
  setDocumentTitle("导入题包");
  const content = `
    <div class="page-head"><div><h1>导入题包</h1><div class="sub">每次选择一个或多个单套试卷 ZIP 顺序导入；不支持 RAR 或把多个题包再压成一个大包。同 paperId + version 不覆盖。</div></div></div>
    <div class="grid-2">
      <section class="card">
        <h2>选择 ZIP（支持多选批量导入）</h2>
        <input id="import-file" type="file" accept=".zip" multiple>
        <div class="row mt-2"><button class="btn primary" id="import-btn">开始导入</button><span id="import-state" class="small muted"></span></div>
        <div id="import-result" class="mt-2"></div>
      </section>
      <section class="card">
        <h2>ZIP 结构</h2>
        <pre class="small" style="white-space:pre-wrap;background:var(--bg-subtle);padding:12px;border:1px solid var(--line);border-radius:var(--radius)">manifest.json
content.json
keys.json
review.json
assets/
  audio.mp3
  image.png</pre>
        <p class="small muted">manifest 包含 schemaVersion、paperId、version、title、examType、license、assets；content 包含 listening / reading / writing / groups；keys 为 itemId → 规则；review 包含 items 与 transcript。</p>
        <p class="small muted">完整模板可参考 resources/demo-paper。</p>
      </section>
    </div>`;
  mount(shell("settings", content));
  const fileInput = document.getElementById("import-file");
  const button = document.getElementById("import-btn");
  const stateEl = document.getElementById("import-state");
  const resultEl = document.getElementById("import-result");
  button?.addEventListener("click", async () => {
    const files = Array.from(fileInput.files || []);
    if (!files.length) { toast("请选择 ZIP 文件", "error"); return; }
    button.disabled = true;
    resultEl.innerHTML = "";
    const batchRows = [];
    let okCount = 0;
    for (let i = 0; i < files.length; i += 1) {
      const file = files[i];
      stateEl.innerHTML = `<span class="spinner"></span> 正在导入 (${i + 1}/${files.length})：${esc(file.name)}…`;
      if (!file.name.toLowerCase().endsWith(".zip")) {
        batchRows.push({ name: file.name, ok: false, msg: "仅支持单套试卷 .zip 文件（不支持 RAR/其他压缩包）" });
        continue;
      }
      if (file.size > 300 * 1024 * 1024) {
        batchRows.push({ name: file.name, ok: false, msg: "超过 300 MiB 上传上限" });
        continue;
      }
      try {
        const result = await api.upload("/api/imports", file);
        const s = result.summary;
        okCount += 1;
        batchRows.push({ name: file.name, ok: true, msg: `${s.title}（${s.version}）· L${s.counts.listening.questions}/R${s.counts.reading.questions}/W${s.counts.writing.tasks}` });
      } catch (err) {
        batchRows.push({ name: file.name, ok: false, msg: err.message || "导入失败" });
      }
    }
    stateEl.textContent = "";
    let listHtml = "";
    try {
      const list = await api.get("/api/papers");
      state.papers = list.items || [];
      listHtml = `<table class="table mt-2"><thead><tr><th>题库</th><th>版本</th><th>题目</th><th></th></tr></thead><tbody>
        ${state.papers.map((p) => `<tr><td>${esc(p.title)}</td><td>${esc(p.version)}</td><td class="small">L ${p.counts.listening.questions} / R ${p.counts.reading.questions} / W ${p.counts.writing.tasks}</td><td><a class="small" href="#/preflight/${p.versionId}?mode=full">开始</a></td></tr>`).join("")}
        </tbody></table>`;
    } catch {
      // Ignore refresh failure if batch summary already renders.
    }
    resultEl.innerHTML = `<div class="notice ${okCount === files.length ? "ok" : okCount > 0 ? "warn" : "danger"}">导入完成：成功 ${okCount} / ${files.length} 个题包</div>
      <div class="import-batch-list">${batchRows.map((r) => `<div class="row-between small" style="padding:6px 10px;border:1px solid var(--line);border-radius:var(--radius-sm)"><span class="mono">${esc(r.name)}</span><span class="badge ${r.ok ? "ok" : "danger"}">${esc(r.msg)}</span></div>`).join("")}</div>${listHtml}`;
    if (okCount > 0) toast(`成功导入 ${okCount} 个题包`, "ok");
    button.disabled = false;
  });
}

async function boot() {
  window.__IELTS_BOOTED__ = true;
  try {
    await loadSettings();
    window.addEventListener("hashchange", router);
    await router();
  } catch (err) {
    console.error(err);
    const msg = err?.message || "页面初始化失败，请刷新重试";
    mount(shell("home", errorPanel(msg, true)));
    document.getElementById("retry-btn")?.addEventListener("click", () => router());
  }
}

boot();
