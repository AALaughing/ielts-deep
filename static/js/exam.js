import { api } from "./api.js";
import { AudioController } from "./audio.js";
import { SaveQueue } from "./autosave.js";
import {
  applyHighlights, bindAnnotationNotePreview, blockText, createNoteEditor, hideSelectionMenu,
  noteDialog, normalizeHighlightColor, preferredHighlightColor, renderNoteHtml, repeatedNoteReferences, selectionInfo, showSelectionMenu,
} from "./highlights.js";
import { indexPaper, renderBlock, renderGroup } from "./questions.js";
import { EvidenceMiniPlayer } from "./review.js";
import { closeVocabCard, extractSentenceAround, openVocabCard } from "./vocab_review.js";
import {
  $, $$, bindDisplayMenu, clearPageController, countWords, debounce, esc, fmtClock, isRouteCurrent,
  mediaUrl, mount, navigate, registerPageController, renderDisplayMenu, sectionLabel, showModal,
  state, toast,
} from "./ui.js";

const STATE = {
  ctx: null,
  saveQueue: null,
  audio: null,
  audioSegmentId: null,
  pageAttempt: null,
  pageController: null,
  ticker: null,
  heartbeat: null,
  checkTimer: null,
  submitting: false,
  destroyed: false,
  beforeUnload: null,
  pageHide: null,
  visibility: null,
  keyDown: null,
  fullscreenChange: null,
  notePreviewCleanup: null,
  reviewScrollCleanup: null,
  miniPlayer: null,
};

const LAST_REVIEW_KEY = "ielts:last-review";

function reviewPosKey(attemptId) {
  return `ielts:review-pos:${attemptId}`;
}

function loadReviewProgress(attemptId) {
  try {
    const raw = localStorage.getItem(reviewPosKey(attemptId));
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function clearReviewProgress(attemptId) {
  try {
    localStorage.removeItem(reviewPosKey(attemptId));
  } catch {
    // Ignore storage quota errors.
  }
}

function reviewPartLabel(ctx, section, viewPartId) {
  if (!ctx?.paper) return sectionLabel(section);
  if (section === "listening") {
    const parts = ctx.paper.listening?.parts || [];
    const idx = Math.max(0, parts.findIndex((p) => p.id === viewPartId));
    return `第 ${idx + 1} 部分`;
  }
  if (section === "reading") {
    const passages = ctx.paper.reading?.passages || [];
    const idx = Math.max(0, passages.findIndex((p) => p.id === viewPartId));
    return `第 ${idx + 1} 篇`;
  }
  if (section === "writing") {
    const tasks = ctx.paper.writing?.tasks || [];
    const idx = Math.max(0, tasks.findIndex((t) => t.id === viewPartId));
    return `任务 ${idx + 1}`;
  }
  return sectionLabel(section);
}

function buildDbReviewPayload(ctx, secEntry, partId) {
  if (!ctx?.attemptId || (ctx.section !== "listening" && ctx.section !== "reading")) return null;
  const partIndex = ctx.section === "listening"
    ? Math.max(0, (ctx.paper.listening?.parts || []).findIndex((p) => p.id === partId))
    : Math.max(0, (ctx.paper.reading?.passages || []).findIndex((p) => p.id === partId));
  const audioMs = ctx.section === "listening" ? Number(secEntry?.audioMs || 0) : 0;
  const scrollY = ctx.section === "listening"
    ? Number(secEntry?.transcriptScroll || secEntry?.pageScroll || 0)
    : Number(secEntry?.leftScroll || 0);
  let anchorType = "part";
  let anchorId = partId || "";
  if (ctx.section === "listening" && audioMs > 0) {
    anchorType = "audio";
    anchorId = secEntry?.audioAssetId ? `${secEntry.audioAssetId}:${Math.round(audioMs)}` : String(Math.round(audioMs));
  } else if (ctx.currentNumber && ctx.currentItemId) {
    anchorType = "question";
    anchorId = ctx.currentItemId;
  }
  const partLbl = reviewPartLabel(ctx, ctx.section, partId);
  const label = `${partLbl}${ctx.currentNumber ? ` · Q${ctx.currentNumber}` : ""}${ctx.section === "listening" && audioMs > 0 ? ` · ${fmtClock(audioMs, { ceil: false })}` : ""}`;
  return {
    section: ctx.section,
    partIndex,
    anchorType,
    anchorId,
    qNum: ctx.currentNumber || null,
    label,
    scrollY,
  };
}

function flushReviewPositionToDb(ctx, secEntry, partId, { keepalive = false } = {}) {
  const payload = buildDbReviewPayload(ctx, secEntry, partId);
  if (!payload) return;
  if (keepalive) {
    fetch(`/api/attempts/${ctx.attemptId}/review-position`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      keepalive: true,
    }).catch(() => {});
    return;
  }
  api.put(`/api/attempts/${ctx.attemptId}/review-position`, payload).catch(() => {});
}

const debouncedSyncReviewDb = debounce((attemptId, payload) => {
  if (!attemptId || !payload) return;
  api.put(`/api/attempts/${attemptId}/review-position`, payload).catch(() => {});
}, 900);

function parseAudioAnchor(anchorId) {
  const raw = String(anchorId || "");
  const colon = raw.lastIndexOf(":");
  if (colon > 0 && /^\d+$/.test(raw.slice(colon + 1))) {
    return { assetId: raw.slice(0, colon), audioMs: Number(raw.slice(colon + 1)) };
  }
  if (/^\d+$/.test(raw)) return { assetId: null, audioMs: Number(raw) };
  return { assetId: null, audioMs: 0 };
}

function hydrateReviewProgress(snapshot, dbPositions, localSaved) {
  const sections = snapshot.sections || [];
  const merged = {
    section: localSaved?.section || null,
    updatedAt: Number(localSaved?.updatedAt || 0),
    bySection: { ...(localSaved?.bySection || {}) },
  };
  let bestTs = merged.section && sections.includes(merged.section) ? merged.updatedAt : -1;
  const timelineAudio = (snapshot.paper?.listening?.timeline || []).filter((s) => s.kind === "audio");
  for (const sec of ["listening", "reading"]) {
    const dbPos = dbPositions?.[sec];
    if (!dbPos || !sections.includes(sec)) continue;
    const dbTs = Date.parse(dbPos.updatedAt || "") || 0;
    const hasLocal = Boolean(merged.bySection[sec]);
    // Ignore tiny same-session clock skew from pagehide DB sync so richer local state wins.
    if (!hasLocal || dbTs > merged.updatedAt + 2000) {
      const idx = Math.max(0, Number(dbPos.partIndex || 0));
      if (sec === "listening") {
        const parts = snapshot.paper?.listening?.parts || [];
        const part = parts[idx] || parts[0];
        const seg = timelineAudio[idx] || timelineAudio[0];
        const parsed = dbPos.anchorType === "audio" ? parseAudioAnchor(dbPos.anchorId) : { assetId: null, audioMs: 0 };
        merged.bySection.listening = {
          viewPartId: part?.id || null,
          transcriptScroll: Number(dbPos.scrollY || 0),
          pageScroll: 0,
          audioAssetId: parsed.assetId || seg?.assetId || null,
          audioMs: parsed.audioMs,
          currentNumber: dbPos.qNum || null,
          currentItemId: dbPos.anchorType === "question" ? (dbPos.anchorId || null) : null,
        };
      } else if (sec === "reading") {
        const passages = snapshot.paper?.reading?.passages || [];
        const passage = passages[idx] || passages[0];
        const leftScroll = Number(dbPos.scrollY || 0);
        merged.bySection.reading = {
          viewPartId: passage?.id || null,
          leftScroll,
          rightScroll: 0,
          currentNumber: dbPos.qNum || null,
          currentItemId: dbPos.anchorType === "question" ? (dbPos.anchorId || null) : null,
          byPassage: passage?.id ? { [passage.id]: { leftScroll, rightScroll: 0 } } : {},
        };
      }
      merged.updatedAt = Math.max(merged.updatedAt, dbTs);
    }
    if (dbTs > bestTs) {
      bestTs = dbTs;
      merged.section = sec;
    }
  }
  const hasAny = Object.keys(merged.bySection).length > 0;
  return hasAny ? merged : null;
}

function saveReviewProgress({ immediateDb = false, keepalive = false } = {}) {
  const ctx = STATE.ctx;
  if (!ctx?.review || !ctx.attemptId) return;
  const prev = ctx.reviewProgress && typeof ctx.reviewProgress === "object" ? ctx.reviewProgress : { bySection: {} };
  const bySection = { ...(prev.bySection || {}) };
  const partId = ctx.viewPartId || normalizeViewPart(ctx);
  if (ctx.section === "listening") {
    const trBox = document.getElementById("listen-transcript");
    const existing = bySection.listening || {};
    const player = STATE.miniPlayer;
    const hasAudio = Boolean(player?.assetId);
    const liveMs = hasAudio
      ? ((player._pendingMeta || (player.audio?.readyState ?? 0) < 1)
        ? Math.round((player.startSec || 0) * 1000)
        : Math.round((player.audio?.currentTime || 0) * 1000))
      : Number(existing.audioMs || 0);
    bySection.listening = {
      viewPartId: partId,
      transcriptScroll: trBox ? Math.round(trBox.scrollTop || 0) : Number(existing.transcriptScroll || 0),
      pageScroll: Math.round(window.scrollY || 0),
      audioAssetId: hasAudio ? player.assetId : (existing.audioAssetId || null),
      audioMs: liveMs,
      currentNumber: ctx.currentNumber || null,
      currentItemId: ctx.currentItemId || null,
    };
  } else if (ctx.section === "reading") {
    const left = document.getElementById("passage-pane");
    const right = document.getElementById("questions-pane");
    const existing = bySection.reading || {};
    const byPassage = { ...(existing.byPassage || {}) };
    if (partId) {
      const prevPassage = byPassage[partId] || {};
      byPassage[partId] = {
        leftScroll: left ? Math.round(left.scrollTop || 0) : Number(prevPassage.leftScroll || 0),
        rightScroll: right ? Math.round(right.scrollTop || 0) : Number(prevPassage.rightScroll || 0),
      };
    }
    bySection.reading = {
      viewPartId: partId,
      leftScroll: byPassage[partId]?.leftScroll || 0,
      rightScroll: byPassage[partId]?.rightScroll || 0,
      currentNumber: ctx.currentNumber || null,
      currentItemId: ctx.currentItemId || null,
      byPassage,
    };
  } else if (ctx.section === "writing") {
    bySection.writing = { viewPartId: partId };
  }
  const updatedAt = Date.now();
  const next = { section: ctx.section, updatedAt, bySection };
  ctx.reviewProgress = next;
  try {
    localStorage.setItem(reviewPosKey(ctx.attemptId), JSON.stringify(next));
    localStorage.setItem(LAST_REVIEW_KEY, JSON.stringify({
      attemptId: ctx.attemptId,
      paperTitle: ctx.paper?.title || "",
      section: ctx.section,
      partLabel: reviewPartLabel(ctx, ctx.section, partId),
      audioMs: ctx.section === "listening" ? Number(bySection.listening?.audioMs || 0) : 0,
      updatedAt,
    }));
  } catch {
    // Best-effort persistence only.
  }
  const dbPayload = buildDbReviewPayload(ctx, bySection[ctx.section], partId);
  if (dbPayload) {
    if (immediateDb || keepalive) {
      flushReviewPositionToDb(ctx, bySection[ctx.section], partId, { keepalive });
    } else {
      debouncedSyncReviewDb(ctx.attemptId, dbPayload);
    }
  }
}

const debouncedSaveReviewAudio = debounce(() => saveReviewProgress(), 1000);

function audioController() {
  return new AudioController({
    onEnded: () => handleAudioEnded(),
    onTime: (position, duration) => handleAudioTime(position, duration),
    onState: (playing) => handleAudioState(playing),
  });
}

export async function examView(attemptId, seq = state.routeSeq) {
  destroyExam();
  const snapshot = await api.get(`/api/attempts/${attemptId}`);
  if (!isRouteCurrent(seq)) return;
  if (snapshot.status === "completed") {
    navigate(`#/report/${attemptId}`);
    return;
  }
  if (snapshot.status === "pending") {
    renderPending(snapshot);
    return;
  }
  if (snapshot.status === "running" && STATE.pageAttempt === attemptId) {
    enter(snapshot);
    return;
  }
  renderResume(snapshot);
}

export async function reviewExamView(attemptId, params = new URLSearchParams(), seq = state.routeSeq) {
  let routeParams = params;
  let routeSeq = seq;
  if (typeof params === "number") {
    routeSeq = params;
    routeParams = new URLSearchParams();
  }
  destroyExam();
  const [snapshot, report] = await Promise.all([
    api.get(`/api/attempts/${attemptId}`),
    api.get(`/api/attempts/${attemptId}/report`),
  ]);
  if (!isRouteCurrent(routeSeq)) return;
  if (snapshot.status !== "completed") {
    navigate(`#/report/${attemptId}`);
    return;
  }
  const sections = snapshot.sections || [];
  const requestedSection = routeParams?.get?.("section") || null;
  if (requestedSection && sections.includes(requestedSection)) {
    snapshot.currentSection = requestedSection;
  } else {
    snapshot.currentSection = sections.includes("reading") ? "reading" : sections[0];
  }
  enterReview(snapshot, report, {
    initialAnnId: routeParams?.get?.("ann") || null,
    requestedSection: requestedSection && sections.includes(requestedSection) ? requestedSection : null,
  });
}

function notesDrawerMarkup() {
  return `
    <aside class="notes-drawer" id="notes-drawer" aria-label="高亮与笔记目录" hidden inert>
      <div class="notes-drawer-head">
        <strong id="notes-drawer-title">高亮与笔记</strong>
        <button type="button" class="btn small" id="notes-drawer-close" aria-label="关闭笔记目录">✕</button>
      </div>
      <div class="notes-drawer-tools">
        <input type="search" id="notes-drawer-search" placeholder="搜索高亮原文或笔记内容…" autocomplete="off">
        <label class="check small"><input type="checkbox" id="notes-drawer-scope"> 只看当前部分</label>
      </div>
      <div class="notes-drawer-list" id="notes-drawer-list"></div>
    </aside>`;
}

function reviewChrome(snapshot) {
  const sections = snapshot.sections || [];
  const highlightCount = (snapshot.annotations || []).length;
  return `<div class="exam-shell review-shell">
    <header class="exam-header">
      <div class="exam-brand"><strong>IELTS</strong><span>Academic</span></div>
      <div class="exam-title">复盘<small>${esc(snapshot.paper.title)}</small></div>
      <span class="badge">精读复盘</span>
      <div class="spacer"></div>
      <button class="btn small" type="button" id="notes-drawer-toggle">笔记 (${highlightCount})</button>
      <button class="btn small" type="button" id="fullscreen-btn" title="切换全屏专注模式">全屏</button>
      ${renderDisplayMenu()}
      <a class="btn small" id="back-report" href="#/report/${snapshot.attemptId}">返回报告</a>
    </header>
    <div class="review-section-bar" id="review-sections">
      ${sections.map((section) => `<button class="tab active" data-review-section="${section}">${sectionLabel(section)}</button>`).join("")}
      <span class="small muted" style="margin-left:auto">答案已锁定 · 可随时补充高亮与笔记、定位原文证据及听原句</span>
      <button class="btn small" type="button" id="review-reset-pos" title="回到本场复盘开头">回到开头</button>
      <button class="btn small" id="review-export-highlights">导出高亮${highlightCount ? ` (${highlightCount})` : ""}</button>
    </div>
    <div class="exam-body" id="exam-body"></div>
    ${notesDrawerMarkup()}
    <footer class="exam-footer" id="exam-footer"></footer>
  </div>`;
}

function enterReview(snapshot, report, { initialAnnId = null, requestedSection = null } = {}) {
  const sections = snapshot.sections || [];
  const saved = hydrateReviewProgress(snapshot, report.reviewPositions, loadReviewProgress(snapshot.attemptId));
  const restoring = !initialAnnId && Boolean(saved);
  const initialSection = requestedSection
    || (restoring && saved?.section && sections.includes(saved.section) ? saved.section : snapshot.currentSection);
  const initialSavedSec = saved?.bySection?.[initialSection];
  const ctx = {
    attemptId: snapshot.attemptId,
    snapshot,
    paper: snapshot.paper,
    items: indexPaper(snapshot.paper),
    section: initialSection,
    viewPartId: restoring ? (initialSavedSec?.viewPartId || null) : null,
    currentItemId: restoring ? (initialSavedSec?.currentItemId || null) : null,
    currentNumber: restoring ? (initialSavedSec?.currentNumber || null) : null,
    submitting: false,
    expired: false,
    advancing: false,
    checkStart: 0,
    checkDuration: 0,
    checkSegmentId: null,
    checkPausedAt: null,
    audioPositionBase: 0,
    timerDeadline: null,
    elapsedBase: snapshot.elapsedMs || 0,
    timerSync: performance.now(),
    draftErrorShown: false,
    timerHidden: false,
    writingMidReminderShown: true,
    writingSpellcheck: false,
    review: true,
    reviewItems: report.reviewItems || {},
    reportTranscript: report.transcript || [],
    reviewProgress: saved || { bySection: {} },
    pendingRestoreSection: restoring ? initialSection : null,
    activeEvidence: null,
    passageSearch: "",
    searchActiveIdx: 0,
    struckKeys: new Set(),
    drawerOpen: false,
    drawerSearch: "",
    drawerCurrentOnly: false,
    partTimings: initPartTimings(snapshot.partTimings),
    activePartTiming: null,
    vocabEnabled: localStorage.getItem("ielts:vocab-enabled") !== "0",
    vocabOnlyVariants: localStorage.getItem("ielts:vocab-variants-only") === "1",
    vocabHideMastered: localStorage.getItem("ielts:vocab-hide-mastered") !== "0",
    vocabData: null,
    vocabMastered: new Set(),
    vocabLoading: false,
    vocabError: "",
  };
  ctx.itemSection = buildItemSection(snapshot.paper);
  ctx.itemPart = buildItemPart(snapshot.paper);
  ctx.itemPassage = buildItemPassage(snapshot.paper);
  STATE.ctx = ctx;
  STATE.destroyed = false;
  STATE.pageAttempt = snapshot.attemptId;
  state.examAttemptId = null;
  state.examLeave = null;
  state.examCleanup = null;
  STATE.pageController = registerPageController({
    id: "review-exam",
    destroy: destroyExam,
  });
  const app = document.getElementById("app");
  app.innerHTML = reviewChrome(snapshot);
  bindDisplayMenu(app);
  bindNotesDrawer();
  bindFullscreenButton();
  bindShortcuts(true);
  STATE.pageHide = () => saveReviewProgress({ keepalive: true });
  STATE.visibility = () => {
    if (document.hidden && STATE.ctx?.review) saveReviewProgress({ immediateDb: true });
  };
  window.addEventListener("pagehide", STATE.pageHide);
  document.addEventListener("visibilitychange", STATE.visibility);
  document.getElementById("back-report")?.addEventListener("click", () => destroyExam());
  document.getElementById("review-export-highlights")?.addEventListener("click", exportReviewHighlights);
  document.getElementById("review-reset-pos")?.addEventListener("click", () => {
    clearReviewProgress(ctx.attemptId);
    api.delete(`/api/attempts/${ctx.attemptId}/review-position`).catch(() => {});
    ctx.reviewProgress = { bySection: {} };
    ctx.pendingRestoreSection = null;
    ctx.section = sections[0];
    ctx.viewPartId = null;
    ctx.viewPartId = normalizeViewPart(ctx);
    ctx.currentItemId = null;
    ctx.currentNumber = null;
    ctx.activeEvidence = null;
    ctx.passageSearch = "";
    ctx.searchActiveIdx = 0;
    if (STATE.miniPlayer) {
      STATE.miniPlayer.audio.pause();
      try { STATE.miniPlayer.audio.currentTime = 0; } catch { /* ignore */ }
    }
    renderCurrentSection({ restartClock: false });
    updateReviewSectionTabs();
    window.scrollTo(0, 0);
    requestAnimationFrame(() => saveReviewProgress({ immediateDb: true }));
    toast("已回到复盘开头", "ok");
  });
  $$("#review-sections [data-review-section]").forEach((button) => button.addEventListener("click", () => {
    const section = button.dataset.reviewSection;
    if (!section || section === ctx.section) return;
    saveReviewProgress({ immediateDb: true });
    ctx.section = section;
    const secSaved = ctx.reviewProgress?.bySection?.[section];
    ctx.viewPartId = secSaved?.viewPartId || null;
    ctx.viewPartId = normalizeViewPart(ctx);
    ctx.currentItemId = secSaved?.currentItemId || null;
    ctx.currentNumber = secSaved?.currentNumber || null;
    ctx.pendingRestoreSection = secSaved ? section : null;
    ctx.activeEvidence = null;
    ctx.passageSearch = "";
    ctx.searchActiveIdx = 0;
    updateHeader();
    renderSectionBody();
    renderFooter();
    updateReviewSectionTabs();
    renderNotesDrawerList();
    if (!secSaved) window.scrollTo(0, 0);
    requestAnimationFrame(() => saveReviewProgress({ immediateDb: true }));
  }));
  if (sections.includes("reading")) {
    ctx.vocabLoading = true;
    ctx.vocabError = "";
    api.get(`/api/attempts/${snapshot.attemptId}/review-vocab`).then((data) => {
      if (STATE.ctx !== ctx || STATE.destroyed) return;
      ctx.vocabData = data;
      ctx.vocabMastered = new Set(data?.mastered || []);
      ctx.vocabLoading = false;
      ctx.vocabError = "";
      if (ctx.section === "reading") {
        updateVocabReviewBarStats();
        applyAllHighlights();
      }
    }).catch((err) => {
      if (STATE.ctx !== ctx) return;
      ctx.vocabLoading = false;
      ctx.vocabError = err?.message || "词库接口未就绪，请重启本地服务后刷新";
      updateVocabReviewBarStats();
    });
  }
  const prevItemId = ctx.currentItemId;
  const prevNumber = ctx.currentNumber;
  renderCurrentSection({ restartClock: false });
  if (restoring) {
    ctx.currentItemId = prevItemId;
    ctx.currentNumber = prevNumber;
    updateNav();
  }
  updateReviewSectionTabs();
  if (initialAnnId) {
    const targetAnn = (snapshot.annotations || []).find((a) => String(a.id) === String(initialAnnId));
    if (targetAnn) jumpToAnnotation(targetAnn);
  } else if (restoring) {
    const timelineAudio = (ctx.paper.listening?.timeline || []).filter((s) => s.kind === "audio");
    const savedAssetIdx = ctx.section === "listening" && initialSavedSec?.audioAssetId
      ? timelineAudio.findIndex((s) => s.assetId === initialSavedSec.audioAssetId)
      : -1;
    const label = savedAssetIdx >= 0
      ? `第 ${savedAssetIdx + 1} 部分`
      : reviewPartLabel(ctx, ctx.section, ctx.viewPartId);
    const audioMs = ctx.section === "listening" ? Number(initialSavedSec?.audioMs || 0) : 0;
    toast(`已回到上次复盘位置（${label}${audioMs > 0 ? ` · ${fmtClock(audioMs, { ceil: false })}` : ""}）`, "ok");
  }
}

function updateReviewSectionTabs() {
  const ctx = STATE.ctx;
  if (!ctx?.review) return;
  $$("#review-sections [data-review-section]").forEach((button) => {
    button.classList.toggle("active", button.dataset.reviewSection === ctx.section);
  });
}

function examChrome(snapshot, { title, subtitle, timer = "—" } = {}) {
  const highlightCount = (snapshot.annotations || []).length;
  return `<div class="exam-shell">
    <header class="exam-header">
      <div class="exam-brand"><strong>IELTS</strong><span>Academic</span></div>
      <div class="exam-title">${esc(title || sectionLabel(snapshot.currentSection))}<small>${esc(subtitle || snapshot.paper.title)}</small></div>
      <span class="badge">${snapshot.mode === "full" ? "全真模拟" : "单项练习"}</span>
      <div class="spacer"></div>
      <div class="timer-box" id="timer-box" role="button" tabindex="0" title="点击隐藏或显示倒计时"><span class="label">剩余时间</span><span class="timer" id="exam-timer">${esc(timer)}</span></div>
      <button class="btn small" type="button" id="notes-drawer-toggle">笔记 (${highlightCount})</button>
      <button class="btn small" type="button" id="fullscreen-btn" title="切换全屏专注模式">全屏</button>
      <button class="btn small" type="button" id="shortcuts-help" title="查看快捷键">?</button>
      ${renderDisplayMenu()}
      <div class="save-state" id="save-state"></div>
      <button class="btn small" id="save-exit">保存退出</button>
    </header>
    <div class="exam-body" id="exam-body"></div>
    ${notesDrawerMarkup()}
    <footer class="exam-footer" id="exam-footer"></footer>
  </div>`;
}

function bindFullscreenButton() {
  const btn = document.getElementById("fullscreen-btn");
  if (!btn) return;
  const sync = () => {
    btn.textContent = document.fullscreenElement ? "退出全屏" : "全屏";
  };
  btn.addEventListener("click", async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen?.();
    } catch {
      toast("当前浏览器阻止了全屏切换", "error");
    }
  });
  if (STATE.fullscreenChange) document.removeEventListener("fullscreenchange", STATE.fullscreenChange);
  STATE.fullscreenChange = sync;
  document.addEventListener("fullscreenchange", sync);
  sync();
}

function bindTimerToggle() {
  const box = document.getElementById("timer-box");
  if (!box) return;
  const toggle = () => {
    const ctx = STATE.ctx;
    if (!ctx) return;
    ctx.timerHidden = !ctx.timerHidden;
    box.classList.toggle("timer-hidden", ctx.timerHidden);
  };
  box.addEventListener("click", toggle);
  box.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      toggle();
    }
  });
}

function showShortcutsModal() {
  showModal({
    title: "考场快捷键",
    body: `<div class="shortcut-grid">
      <kbd>Alt + ← / →</kbd><span>切换到上一题 / 下一题（写作模式切换任务）</span>
      <kbd>Alt + F</kbd><span>给当前题目添加或取消标旗</span>
      <kbd>Alt + H</kbd><span>对当前选中文本快速高亮；句中单词会标成粉色</span>
      <kbd>Alt + N</kbd><span>打开或收起高亮与笔记侧栏</span>
      <kbd>Alt + Space</kbd><span>播放 / 暂停听力</span>
      <kbd>Alt + [ / ]</kbd><span>听力后退 / 前进 5 秒（仅单项练习）</span>
      <kbd>右键点击选项</kbd><span>排除法划线 / 取消划线</span>
      <kbd>Esc</kbd><span>关闭当前弹窗、笔记侧栏或浮窗菜单</span>
    </div>`,
    actions: [{ label: "知道了", value: true, primary: true }],
  });
}

function renderPending(snapshot) {
  const section = snapshot.currentSection;
  const isListening = section === "listening";
  const paper = snapshot.paper;
  const app = document.getElementById("app");
  app.innerHTML = examChrome(snapshot, {
    title: "准备开考",
    subtitle: paper.title,
    timer: snapshot.timed ? fmtClock(snapshot.remainingMs) : "不限时",
  });
  bindDisplayMenu(app);
  document.getElementById("save-exit")?.classList.add("hidden");
  document.getElementById("notes-drawer-toggle")?.classList.add("hidden");
  document.getElementById("shortcuts-help")?.addEventListener("click", showShortcutsModal);
  const body = document.getElementById("exam-body");
  body.innerHTML = `<div class="listen-wrap">
    <div class="card" style="max-width:760px;margin:40px auto;padding:30px">
      <div class="eyebrow">准备开考</div>
      <h2 style="font-size:26px">${sectionLabel(section)} · ${esc(paper.title)}</h2>
      <p class="muted">${isListening
        ? "点击下方开始按钮后音频与计时将立即同步启动。全真模式中音频按 1.0x 播放，支持暂停（不支持快进或重播）；单项练习中支持调速与快进退。"
        : "准备就绪后即可开始本模块，计时立即启动，答题记录将自动保存。"}</p>
      ${isListening ? `<div class="notice warn">${(snapshot.activeTimeline?.length ? snapshot.activeTimeline : paper.listening.timeline).filter((s) => s.kind === "audio").length} 段听力音频，结束后附带 2 分钟检查时间。离开页面会中断计时，已答内容不会丢失。</div>` : ""}
      <div class="row mt-2">
        <button class="btn primary" id="begin-attempt">${isListening ? "播放音频并开始" : "开始答题"}</button>
        <a class="btn" href="#/">返回首页</a>
      </div>
      <p class="small muted mt-2 mb-0">${esc(paper.title)} · 版本 ${esc(paper.version)} · ${snapshot.mode === "full" ? "全真模拟" : "单项练习"}</p>
    </div>
  </div>`;
  document.getElementById("begin-attempt").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      if (isListening) {
        const timeline = snapshot.activeTimeline?.length ? snapshot.activeTimeline : paper.listening.timeline;
        const first = timeline.find((segment) => segment.kind === "audio");
        if (!first) throw new Error("听力时间线中没有可用音频段。");
        const controller = audioController();
        controller.setVolume(state.settings.volume);
        controller.setPlaybackRate(1.0);
        controller.load(mediaUrl(snapshot.versionId, first.assetId), 0);
        try {
          await controller.play();
        } catch {
          controller.destroy();
          throw new Error("浏览器未能播放音频，请检查音量或设备后重试。");
        }
        STATE.audio = controller;
        STATE.audioSegmentId = first.id;
        let next;
        try {
          next = await api.post(`/api/attempts/${snapshot.attemptId}/start`, { mediaReady: true });
        } catch (err) {
          controller.pause();
          controller.destroy();
          STATE.audio = null;
          STATE.audioSegmentId = null;
          throw err;
        }
        STATE.pageAttempt = next.attemptId;
        enter(next);
      } else {
        const next = await api.post(`/api/attempts/${snapshot.attemptId}/start`, { mediaReady: false });
        STATE.pageAttempt = next.attemptId;
        enter(next);
      }
    } catch (err) {
      toast(err.message, "error");
      button.disabled = false;
    }
  });
}

function renderResume(snapshot) {
  const section = snapshot.currentSection;
  const app = document.getElementById("app");
  app.innerHTML = examChrome(snapshot, {
    title: "继续考试",
    subtitle: snapshot.paper.title,
    timer: snapshot.timed ? fmtClock(snapshot.remainingMs) : "不限时",
  });
  bindDisplayMenu(app);
  document.getElementById("save-exit")?.classList.add("hidden");
  document.getElementById("notes-drawer-toggle")?.classList.add("hidden");
  const body = document.getElementById("exam-body");
  body.innerHTML = `<div class="listen-wrap">
    <div class="card" style="max-width:780px;margin:40px auto;padding:30px">
      <h2 style="font-size:26px">继续未完成的${esc(sectionLabel(section))}</h2>
      <p>${esc(snapshot.paper.title)} · 已答 ${Object.keys(snapshot.answers || {}).length} 题 · ${snapshot.timed ? `${fmtClock(snapshot.remainingMs)} 剩余` : "不限时"}</p>
      <p class="small muted">${snapshot.interrupted || snapshot.status === "interrupted" ? "本场会标记为中断后恢复。" : "等待确认期间不计入答题时间。"}听力音频会从上次保存的位置继续。</p>
      <div class="row mt-2">
        <button class="btn primary" id="resume-attempt">继续考试</button>
        <a class="btn" href="#/">返回首页</a>
      </div>
    </div>
  </div>`;
  document.getElementById("resume-attempt").addEventListener("click", async (event) => {
    buttonBusy(event.currentTarget, true, "正在恢复…");
    try {
      const next = await api.post(`/api/attempts/${snapshot.attemptId}/resume`);
      STATE.pageAttempt = next.attemptId;
      enter(next);
    } catch (err) {
      toast(err.message, "error");
      buttonBusy(event.currentTarget, false);
    }
  });
}

function buttonBusy(button, busy, label = "处理中…") {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.textContent;
    button.textContent = label;
    button.disabled = true;
  } else {
    button.textContent = button.dataset.label || button.textContent;
    button.disabled = false;
  }
}

function enter(snapshot) {
  const ctx = {
    attemptId: snapshot.attemptId,
    snapshot,
    paper: snapshot.paper,
    items: indexPaper(snapshot.paper),
    section: snapshot.currentSection,
    viewPartId: null,
    currentItemId: null,
    currentNumber: null,
    submitting: false,
    expired: false,
    advancing: false,
    checkStart: 0,
    checkDuration: 0,
    checkSegmentId: null,
    checkPausedAt: null,
    audioPositionBase: 0,
    timerDeadline: null,
    elapsedBase: snapshot.elapsedMs || 0,
    timerSync: performance.now(),
    draftErrorShown: false,
    timerHidden: false,
    writingMidReminderShown: Number(snapshot.elapsedMs || 0) >= 20 * 60 * 1000,
    writingSpellcheck: false,
    passageSearch: "",
    searchActiveIdx: 0,
    struckKeys: new Set(),
    drawerOpen: false,
    drawerSearch: "",
    drawerCurrentOnly: false,
    partTimings: initPartTimings(snapshot.partTimings),
    activePartTiming: null,
    vocabEnabled: localStorage.getItem("ielts:vocab-enabled") !== "0",
    vocabOnlyVariants: localStorage.getItem("ielts:vocab-variants-only") === "1",
    vocabHideMastered: localStorage.getItem("ielts:vocab-hide-mastered") !== "0",
    vocabData: null,
    vocabMastered: new Set(),
    vocabLoading: false,
    vocabError: "",
  };
  ctx.itemSection = buildItemSection(snapshot.paper);
  ctx.itemPart = buildItemPart(snapshot.paper);
  ctx.itemPassage = buildItemPassage(snapshot.paper);
  STATE.ctx = ctx;
  STATE.destroyed = false;
  STATE.pageAttempt = snapshot.attemptId;
  state.examAttemptId = snapshot.attemptId;
  state.examLeave = null;
  state.examCleanup = null;
  STATE.pageController = registerPageController({
    id: "exam",
    matchPath: (p) => p === `/exam/${snapshot.attemptId}`,
    restoreHash: `#/exam/${snapshot.attemptId}`,
    beforeLeave: leaveExamForNavigation,
    destroy: destroyExam,
  });
  const app = document.getElementById("app");
  app.innerHTML = examChrome(snapshot, {
    title: sectionLabel(snapshot.currentSection),
    subtitle: snapshot.paper.title,
  });
  bindDisplayMenu(app);
  bindTimerToggle();
  bindNotesDrawer();
  bindFullscreenButton();
  document.getElementById("shortcuts-help")?.addEventListener("click", showShortcutsModal);
  STATE.saveQueue = new SaveQueue(
    async (patch) => api.post(`/api/attempts/${ctx.attemptId}/draft`, patch),
    (status) => setSaveState(status),
  );
  document.getElementById("save-exit").addEventListener("click", saveAndExit);
  bindGlobal();
  renderCurrentSection({ restartClock: true });
}

function buildItemSection(paper) {
  const groupById = new Map((paper.groups || []).map((g) => [g.id, g]));
  const out = new Map();
  const mark = (section) => {
    const groups = section === "listening"
      ? (paper.listening?.parts || []).flatMap((p) => p.groupIds)
      : (paper.reading?.passages || []).flatMap((p) => p.groupIds);
    for (const gid of groups) {
      const group = groupById.get(gid);
      for (const item of group?.items || []) out.set(item.id, section);
    }
  };
  mark("listening");
  mark("reading");
  return out;
}

function buildItemPart(paper) {
  const groupById = new Map((paper.groups || []).map((g) => [g.id, g]));
  const out = new Map();
  for (const part of paper.listening?.parts || []) {
    for (const gid of part.groupIds || []) {
      const group = groupById.get(gid);
      for (const item of group?.items || []) out.set(item.id, part.id);
    }
  }
  return out;
}

function buildItemPassage(paper) {
  const groupById = new Map((paper.groups || []).map((g) => [g.id, g]));
  const out = new Map();
  for (const passage of paper.reading?.passages || []) {
    for (const gid of passage.groupIds || []) {
      const group = groupById.get(gid);
      for (const item of group?.items || []) out.set(item.id, passage.id);
    }
  }
  return out;
}

function currentSectionItems() {
  const ctx = STATE.ctx;
  if (!ctx) return [];
  const selected = new Set(ctx.snapshot.selection?.itemIds || []);
  return Array.from(ctx.items.items.values()).filter((item) =>
    ctx.itemSection.get(item.id) === ctx.section && (selected.size === 0 || selected.has(item.id)));
}

function currentViewItems() {
  const ctx = STATE.ctx;
  const items = currentSectionItems();
  if (!ctx?.review || !ctx.viewPartId) return items;
  if (ctx.section === "reading") return items.filter((item) => ctx.itemPassage.get(item.id) === ctx.viewPartId);
  if (ctx.section === "listening") return items.filter((item) => ctx.itemPart.get(item.id) === ctx.viewPartId);
  return items;
}

function currentSectionNumbers() {
  const seen = new Set();
  const out = [];
  for (const item of currentSectionItems()) {
    for (const num of item.numbers || []) {
      if (!seen.has(num)) {
        seen.add(num);
        out.push({ number: num, itemId: item.id });
      }
    }
  }
  return out;
}

function renderCurrentSection({ restartClock = false } = {}) {
  const ctx = STATE.ctx;
  if (!ctx) return;
  if (!ctx.review || !ctx.section) ctx.section = ctx.snapshot.currentSection;
  if (!ctx.section) {
    navigate(`#/report/${ctx.attemptId}`);
    return;
  }
  ctx.viewPartId = normalizeViewPart(ctx);
  ctx.currentItemId = null;
  ctx.currentNumber = null;
  updateHeader();
  renderSectionBody();
  renderFooter();
  updateNav();
  renderNotesDrawerList();
  if (restartClock) startClock();
}

function normalizeViewPart(ctx) {
  const { section, paper } = ctx;
  if (section === "listening") {
    const parts = paper.listening?.parts || [];
    if (parts.some((p) => p.id === ctx.viewPartId)) return ctx.viewPartId;
    const selectedPart = (ctx.snapshot.selection?.partIds || []).find((id) => parts.some((part) => part.id === id));
    if (selectedPart) return selectedPart;
    const timeline = paper.listening?.timeline || [];
    const index = timeline.findIndex((segment) => segment.id === ctx.snapshot.segmentId);
    const audioIndex = timeline.slice(0, Math.max(0, index)).filter((s) => s.kind === "audio").length;
    return parts[Math.min(audioIndex, parts.length - 1)]?.id || parts[0]?.id;
  }
  if (section === "reading") {
    const passages = paper.reading?.passages || [];
    if (passages.some((p) => p.id === ctx.viewPartId)) return ctx.viewPartId;
    const selected = ctx.snapshot.selection?.passageIds?.[0];
    if (selected && passages.some((p) => p.id === selected)) return selected;
    const itemIds = new Set(ctx.snapshot.selection?.itemIds || []);
    if (itemIds.size) {
      for (const passage of passages) {
        for (const gid of passage.groupIds || []) {
          const group = (paper.groups || []).find((g) => g.id === gid);
          if ((group?.items || []).some((item) => itemIds.has(item.id))) return passage.id;
        }
      }
    }
    return passages[0]?.id;
  }
  if (section === "writing") {
    const tasks = paper.writing?.tasks || [];
    if (tasks.some((t) => t.id === ctx.viewPartId)) return ctx.viewPartId;
    const selected = ctx.snapshot.selection?.taskIds?.[0];
    return (selected && tasks.some((t) => t.id === selected) ? selected : tasks[0]?.id);
  }
  return null;
}

function updateHeader() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const title = document.querySelector(".exam-title");
  if (title) title.innerHTML = `${esc(ctx.review ? `复盘 · ${sectionLabel(ctx.section)}` : sectionLabel(ctx.section))}<small>${esc(ctx.paper.title)}</small>`;
  const timer = document.getElementById("exam-timer");
  if (timer && !ctx.snapshot.timed) timer.textContent = fmtClock(ctx.elapsedBase + (performance.now() - ctx.timerSync), { ceil: false });
  const save = document.getElementById("save-state");
  if (save && !save.textContent) setSaveState("idle");
  updateHighlightCounts();
}

function setSaveState(status) {
  const node = document.getElementById("save-state");
  if (!node) return;
  node.classList.remove("error", "saved");
  if (status === "saving") node.textContent = "保存中…";
  else if (status === "saved") { node.textContent = "已保存"; node.classList.add("saved"); }
  else if (status === "error") {
    node.textContent = "保存失败 · 重试";
    node.classList.add("error");
    node.style.cursor = "pointer";
    node.onclick = () => STATE.saveQueue?.retry();
    if (STATE.ctx && !STATE.ctx.draftErrorShown) {
      STATE.ctx.draftErrorShown = true;
      toast("保存失败，请点击右上角重试；当前答案仍在页面中。", "error");
    }
  } else {
    node.textContent = "";
    node.onclick = null;
  }
}

function updateHighlightCounts() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const count = (ctx.snapshot.annotations || []).length;
  const reviewBtn = document.getElementById("review-export-highlights");
  if (ctx.review && reviewBtn) {
    reviewBtn.textContent = `导出高亮${count ? ` (${count})` : ""}`;
  }
  const drawerBtn = document.getElementById("notes-drawer-toggle");
  if (drawerBtn) {
    drawerBtn.textContent = `笔记 (${count})`;
  }
}

async function exportReviewHighlights() {
  const ctx = STATE.ctx;
  const button = document.getElementById("review-export-highlights");
  if (!ctx?.review || !button) return;
  buttonBusy(button, true, "导出中…");
  try {
    const result = await api.post(`/api/attempts/${ctx.attemptId}/highlights/export-to-desktop`);
    await showModal({
      title: "高亮已导出",
      body: `<p>最新高亮已保存到：</p><p class="mono">${esc(result.path)}</p>`,
      actions: [{ label: "确定", value: true, primary: true }],
    });
  } catch (err) {
    toast(err.message, "error");
  } finally {
    buttonBusy(button, false);
    updateHighlightCounts();
  }
}

// ---------------------------------------------------------------- notes drawer

function bindNotesDrawer() {
  const drawer = document.getElementById("notes-drawer");
  const toggleBtn = document.getElementById("notes-drawer-toggle");
  const closeBtn = document.getElementById("notes-drawer-close");
  const searchInput = document.getElementById("notes-drawer-search");
  const scopeInput = document.getElementById("notes-drawer-scope");
  const listEl = document.getElementById("notes-drawer-list");
  if (!drawer) return;

  toggleBtn?.addEventListener("click", () => toggleNotesDrawer());
  closeBtn?.addEventListener("click", () => toggleNotesDrawer(false));
  searchInput?.addEventListener("input", () => {
    if (!STATE.ctx) return;
    STATE.ctx.drawerSearch = searchInput.value || "";
    renderNotesDrawerList();
  });
  scopeInput?.addEventListener("change", () => {
    if (!STATE.ctx) return;
    STATE.ctx.drawerCurrentOnly = Boolean(scopeInput.checked);
    renderNotesDrawerList();
  });
  listEl?.addEventListener("click", (event) => {
    const ctx = STATE.ctx;
    if (!ctx) return;
    const actionBtn = event.target.closest("[data-drawer-action]");
    if (actionBtn) {
      event.stopPropagation();
      const id = actionBtn.dataset.id;
      const annotation = (ctx.snapshot.annotations || []).find((a) => String(a.id) === String(id));
      if (!annotation) return;
      if (actionBtn.dataset.drawerAction === "delete") {
        deleteAnnotation(annotation.id);
      } else if (actionBtn.dataset.drawerAction === "edit") {
        noteDialog(annotation, {
          onSave: (values) => updateAnnotation(annotation.id, values),
          onDelete: () => deleteAnnotation(annotation.id),
          onUnhighlight: ({ note } = {}) => note?.trim()
            ? updateAnnotation(annotation.id, { note, color: "none" })
            : deleteAnnotation(annotation.id),
        });
      }
      return;
    }
    const itemEl = event.target.closest("[data-drawer-ann-id]");
    if (!itemEl) return;
    const annotation = (ctx.snapshot.annotations || []).find((a) => String(a.id) === String(itemEl.dataset.drawerAnnId));
    if (annotation) jumpToAnnotation(annotation);
  });
}

function toggleNotesDrawer(force) {
  const ctx = STATE.ctx;
  const drawer = document.getElementById("notes-drawer");
  if (!ctx || !drawer) return;
  const open = typeof force === "boolean" ? force : !ctx.drawerOpen;
  ctx.drawerOpen = open;
  drawer.inert = !open;
  if (open) {
    drawer.hidden = false;
    requestAnimationFrame(() => drawer.classList.add("open"));
    renderNotesDrawerList();
  } else {
    drawer.classList.remove("open");
    window.setTimeout(() => {
      if (STATE.ctx && !STATE.ctx.drawerOpen && drawer.isConnected) drawer.hidden = true;
    }, 200);
  }
}

function annotationLocation(paper, blockId) {
  for (let i = 0; i < (paper.reading?.passages || []).length; i += 1) {
    const p = paper.reading.passages[i];
    if ((p.blocks || []).some((b) => b.id === blockId)) {
      return { section: "reading", partId: p.id, label: `第 ${i + 1} 篇` };
    }
  }
  for (let i = 0; i < (paper.writing?.tasks || []).length; i += 1) {
    const t = paper.writing.tasks[i];
    if ((t.blocks || []).some((b) => b.id === blockId)) {
      return { section: "writing", partId: t.id, label: `写作任务 ${i + 1}` };
    }
  }
  const groupById = new Map((paper.groups || []).map((g) => [g.id, g]));
  const matchOwner = (gid) => {
    const g = groupById.get(gid);
    if (!g) return false;
    if (`group:${g.id}` === blockId) return true;
    if ((g.blocks || []).some((b) => b.id === blockId)) return true;
    for (const item of g.items || []) {
      if (`question:${item.id}` === blockId) return true;
      if (blockId.startsWith(`question-option:${item.id}:`)) return true;
    }
    if (blockId.startsWith(`question-bank:${g.id}:`)) return true;
    return false;
  };
  for (let i = 0; i < (paper.listening?.parts || []).length; i += 1) {
    const p = paper.listening.parts[i];
    if ((p.groupIds || []).some(matchOwner)) {
      return { section: "listening", partId: p.id, label: `听力第 ${i + 1} 部分` };
    }
  }
  for (let i = 0; i < (paper.reading?.passages || []).length; i += 1) {
    const p = paper.reading.passages[i];
    if ((p.groupIds || []).some(matchOwner)) {
      return { section: "reading", partId: p.id, label: `第 ${i + 1} 篇题目` };
    }
  }
  const transcript = STATE.ctx?.reportTranscript || paper.transcript || [];
  const trBlock = transcript.find((b) => b.id === blockId);
  if (trBlock) {
    const audioSegs = (paper.listening?.timeline || []).filter((s) => s.kind === "audio");
    const segIdx = audioSegs.findIndex((s) => s.id === trBlock.segmentId);
    const parts = paper.listening?.parts || [];
    const part = parts[Math.max(0, segIdx)] || parts[0];
    return {
      section: "listening",
      partId: part?.id || null,
      label: `听力第 ${segIdx >= 0 ? segIdx + 1 : 1} 部分原文`,
    };
  }
  return { section: null, partId: null, label: "当前页" };
}

function renderNotesDrawerList() {
  const ctx = STATE.ctx;
  const listEl = document.getElementById("notes-drawer-list");
  if (!ctx || !listEl) return;
  const annotations = ctx.snapshot.annotations || [];
  const titleEl = document.getElementById("notes-drawer-title");
  if (titleEl) titleEl.textContent = `高亮与笔记 (${annotations.length})`;
  const q = (ctx.drawerSearch || "").trim().toLowerCase();
  const filtered = annotations.filter((ann) => {
    const loc = annotationLocation(ctx.paper, ann.blockId);
    if (ctx.drawerCurrentOnly && loc.partId && loc.partId !== ctx.viewPartId) return false;
    if (q && !`${ann.quote || ""} ${ann.note || ""} ${loc.label}`.toLowerCase().includes(q)) return false;
    return true;
  });
  if (!filtered.length) {
    listEl.innerHTML = `<div class="empty">${annotations.length ? "没有匹配的标注。" : "选中英文文本即可高亮或添加笔记。"}</div>`;
    return;
  }
  listEl.innerHTML = filtered.map((ann) => {
    const loc = annotationLocation(ctx.paper, ann.blockId);
    const colorCls = normalizeHighlightColor(ann.color);
    return `<article class="notes-drawer-item" data-drawer-ann-id="${esc(ann.id)}">
      <div class="notes-drawer-quote">
        <span class="notes-color-dot ${colorCls}"></span>
        <span>${esc((ann.quote || "").slice(0, 120))}${(ann.quote || "").length > 120 ? "…" : ""}</span>
      </div>
      ${ann.note ? `<div class="notes-drawer-note">${renderNoteHtml(ann.note)}</div>` : ""}
      <div class="notes-drawer-foot">
        <span class="tiny muted">${esc(loc.label)}</span>
        <div class="row" style="gap:4px">
          <button type="button" class="btn small" data-drawer-action="edit" data-id="${esc(ann.id)}">编辑</button>
          <button type="button" class="btn small danger" data-drawer-action="delete" data-id="${esc(ann.id)}">删</button>
        </div>
      </div>
    </article>`;
  }).join("");
}

function jumpToAnnotation(annotation) {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const loc = annotationLocation(ctx.paper, annotation.blockId);
  if (ctx.review && loc.section && loc.section !== ctx.section) {
    ctx.section = loc.section;
    ctx.viewPartId = loc.partId;
    updateHeader();
    renderSectionBody();
    renderFooter();
    updateReviewSectionTabs();
  } else if (loc.partId && loc.partId !== ctx.viewPartId) {
    if (!loc.section || loc.section === ctx.section) {
      switchView(loc.partId);
    } else {
      toast(`该标注位于 ${loc.label}`, "ok");
      return;
    }
  }
  requestAnimationFrame(() => {
    const mark = document.querySelector(`[data-annotation-id="${CSS.escape(String(annotation.id))}"]`)
      || document.querySelector(`[data-block-id="${CSS.escape(annotation.blockId)}"]`);
    if (!mark) return;
    const details = mark.closest?.("details");
    if (details && !details.open) details.open = true;
    mark.scrollIntoView({ behavior: "smooth", block: "center" });
    mark.classList.remove("evidence-pulse");
    void mark.offsetWidth;
    mark.classList.add("evidence-pulse");
  });
}

// ---------------------------------------------------------------- timer & clock

function startClock() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  clearInterval(STATE.ticker);
  clearInterval(STATE.heartbeat);
  ctx.timerSync = performance.now();
  ctx.elapsedBase = ctx.snapshot.elapsedMs || 0;
  if (ctx.snapshot.timed && ctx.snapshot.remainingMs !== null) {
    ctx.timerDeadline = performance.now() + Number(ctx.snapshot.remainingMs);
  } else {
    ctx.timerDeadline = null;
  }
  STATE.ticker = setInterval(updateTimer, 250);
  STATE.heartbeat = setInterval(sendHeartbeat, 2000);
  updateTimer();
  setSaveState("idle");
}

function updateTimer() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const node = document.getElementById("exam-timer");
  const box = document.getElementById("timer-box");
  if (!node) return;
  if (ctx.timerDeadline !== null) {
    const remaining = Math.max(0, ctx.timerDeadline - performance.now());
    node.textContent = fmtClock(remaining);
    const isLow = remaining <= 5 * 60 * 1000;
    node.classList.toggle("low", isLow);
    if (isLow && ctx.timerHidden) {
      ctx.timerHidden = false;
      box?.classList.remove("timer-hidden");
    }
    const label = document.querySelector(".timer-box .label");
    if (label) label.textContent = "剩余时间";
    if (
      ctx.section === "writing"
      && !ctx.writingMidReminderShown
      && (ctx.paper.writing?.tasks || []).length >= 2
      && (ctx.elapsedBase + (performance.now() - ctx.timerSync)) >= 20 * 60 * 1000
    ) {
      ctx.writingMidReminderShown = true;
      toast("已用时 20 分钟，建议检查任务 1 并开始任务 2。", "ok");
    }
    if (remaining <= 0 && !ctx.expired && !ctx.submitting) expireAttempt();
  } else {
    const elapsed = ctx.elapsedBase + (performance.now() - ctx.timerSync);
    node.textContent = fmtClock(elapsed, { ceil: false });
    const label = document.querySelector(".timer-box .label");
    if (label) label.textContent = "已用时间";
  }
}

function initPartTimings(raw) {
  const out = {};
  if (!raw || typeof raw !== "object") return out;
  for (const [sec, map] of Object.entries(raw)) {
    out[sec] = { ...(map || {}) };
  }
  return out;
}

function commitPartTiming() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.review || !ctx.activePartTiming) return;
  const active = ctx.activePartTiming;
  const now = performance.now();
  const deltaSec = Math.max(0, (now - active.startedAtMs) / 1000);
  active.startedAtMs = now;
  if (!ctx.partTimings) ctx.partTimings = {};
  const secMap = ctx.partTimings[active.section] || (ctx.partTimings[active.section] = {});
  const key = String(active.partIndex);
  secMap[key] = Math.round(((Number(secMap[key]) || 0) + deltaSec) * 100) / 100;
}

function setActivePartTiming(section, partIndex) {
  const ctx = STATE.ctx;
  if (!ctx || ctx.review) return;
  commitPartTiming();
  if (section !== "reading" || partIndex < 0) {
    ctx.activePartTiming = null;
    return;
  }
  ctx.activePartTiming = { section, partIndex, startedAtMs: performance.now() };
}

function currentSectionPartTimings() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.review) return null;
  commitPartTiming();
  const map = ctx.partTimings?.[ctx.section];
  return map && Object.keys(map).length ? { ...map } : null;
}

async function sendHeartbeat() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.submitting || document.hidden) return;
  const payload = { section: ctx.section };
  if (ctx.section === "listening") {
    payload.segmentId = ctx.snapshot.segmentId;
    payload.positionMs = listeningPositionMs();
  }
  const partTimings = currentSectionPartTimings();
  if (partTimings) payload.partTimings = partTimings;
  try {
    const result = await api.post(`/api/attempts/${ctx.attemptId}/heartbeat`, payload);
    if (result.status === "interrupted") {
      clearInterval(STATE.ticker);
      clearInterval(STATE.heartbeat);
      clearInterval(STATE.checkTimer);
      STATE.audio?.pause();
      showInterrupted();
      return;
    }
    if (result.remainingMs !== null && result.remainingMs !== undefined) {
      ctx.timerDeadline = performance.now() + Number(result.remainingMs);
    }
    if (result.expired && !ctx.expired && !ctx.submitting) expireAttempt();
  } catch {
    // Transient heartbeat failure should not interrupt local practice.
  }
}

function listeningPositionMs() {
  const ctx = STATE.ctx;
  if (!ctx) return 0;
  if (ctx.section !== "listening") return 0;
  if (ctx.checkSegmentId) return Math.max(0, performance.now() - ctx.checkStart);
  return STATE.audio?.positionMs || 0;
}

function expireAttempt() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.expired) return;
  ctx.expired = true;
  toast("时间到，正在自动交卷…");
  document.querySelectorAll("#exam-body input, #exam-body textarea, #exam-body select, #exam-body button").forEach((node) => { node.disabled = true; });
  submitExam(true);
}

function renderSectionBody() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  hideSelectionMenu();
  const body = document.getElementById("exam-body");
  if (body && !STATE.notePreviewCleanup) {
    STATE.notePreviewCleanup = bindAnnotationNotePreview(body, () => STATE.ctx?.snapshot.annotations || []);
  }
  STATE.notePreviewCleanup?.hide?.();
  if (ctx.section !== "listening" && STATE.miniPlayer) {
    STATE.miniPlayer.destroy();
    STATE.miniPlayer = null;
  }
  if (ctx.section === "listening") renderListeningBody();
  else if (ctx.section === "reading") renderReadingBody();
  else if (ctx.section === "writing") renderWritingBody();
}

function renderFooter() {
  const ctx = STATE.ctx;
  const footer = document.getElementById("exam-footer");
  if (!ctx || !footer) return;
  const selection = ctx.snapshot.selection || {};
  const selectedItems = new Set(selection.itemIds || []);
  const entityHasItems = (kind, id) => {
    if (kind === "listening") return Array.from(ctx.itemPart.entries()).some(([itemId, partId]) => partId === id && (selectedItems.size === 0 || selectedItems.has(itemId)));
    if (kind === "reading") return Array.from(ctx.itemPassage.entries()).some(([itemId, passageId]) => passageId === id && (selectedItems.size === 0 || selectedItems.has(itemId)));
    return true;
  };
  let parts = ctx.section === "listening"
    ? (ctx.paper.listening?.parts || []).map((p, i) => ({ id: p.id, label: `第 ${i + 1} 部分`, kind: "listening" }))
    : ctx.section === "reading"
      ? (ctx.paper.reading?.passages || []).map((p, i) => ({ id: p.id, label: `第 ${i + 1} 篇`, kind: "reading" }))
      : (ctx.paper.writing?.tasks || []).map((t, i) => ({
        id: t.id,
        label: `任务 ${i + 1}`,
        kind: "writing",
        words: countWords(ctx.snapshot.essays?.[t.id]?.text || ""),
      }));
  const explicitScope = ctx.section === "listening" ? selection.partIds : ctx.section === "reading" ? selection.passageIds : selection.taskIds;
  if (explicitScope?.length) parts = parts.filter((part) => explicitScope.includes(part.id));
  else if (ctx.section !== "writing" && selectedItems.size) parts = parts.filter((part) => entityHasItems(part.kind, part.id));

  const tabs = `<div class="tabs">${parts.map((part) => `<button class="tab ${ctx.viewPartId === part.id ? "active" : ""}" data-view="${esc(part.id)}">${esc(part.label)}${ctx.section === "writing" ? `<span class="tab-badge" id="writing-tab-words-${esc(part.id)}">${part.words}w</span>` : ""}</button>`).join("")}</div>`;
  const nav = ctx.section === "writing"
    ? ""
    : `<div class="qnav-wrap">
        <button type="button" class="qnav-arrow" id="prev-q-btn" title="上一题 (Alt+←)" aria-label="上一题">←</button>
        <div class="qnav" id="qnav">${renderQNav()}</div>
        <button type="button" class="qnav-arrow" id="next-q-btn" title="下一题 (Alt+→)" aria-label="下一题">→</button>
      </div>`;
  const progress = ctx.section === "writing" ? "" : `<div class="exam-progress" id="exam-progress"></div>`;

  if (ctx.review) {
    const wrongNumbers = ctx.section === "writing"
      ? []
      : currentSectionNumbers()
        .filter((e) => ctx.reviewItems?.[e.itemId] && ctx.reviewItems[e.itemId].reason !== "correct")
        .map((e) => e.number);
    const wrongNav = wrongNumbers.length
      ? `<div class="review-wrong-nav">
          <button type="button" class="btn small" id="review-prev-wrong" title="上一道错题">← 上一错题</button>
          <button type="button" class="btn small" id="review-next-wrong" title="下一道错题">下一错题 →</button>
        </div>`
      : "";
    footer.innerHTML = `${tabs}${nav}${progress}${wrongNav}<div class="spacer"></div>`;
  } else {
    const flag = ctx.section === "writing" ? "" : `<button class="btn small" id="flag-btn" title="Alt+F">标旗</button>`;
    const canPause = ctx.snapshot.mode === "practice" || ctx.section === "listening";
    const pause = canPause ? `<button class="btn small" id="pause-btn">暂停</button>` : "";
    const baseSubmitLabel = ctx.section === "writing" ? "结束考试并交卷" : ctx.section === "listening" ? "提交听力" : "提交阅读";
    const listeningBlocked = ctx.section === "listening" && ctx.snapshot.mode === "full" && currentSegment()?.kind !== "silence";
    const submitLabel = listeningBlocked ? "听力播放中" : baseSubmitLabel;
    footer.innerHTML = `${tabs}${nav}${progress}<div class="spacer"></div>${flag}${pause}<button class="btn primary" id="submit-btn" ${listeningBlocked ? 'disabled title="全真听力音频播放结束后才能提交"' : ""}>${submitLabel}</button>`;
  }

  $$("#exam-footer [data-view]").forEach((button) => button.addEventListener("click", () => switchView(button.dataset.view)));
  $$("#qnav .qnum").forEach((button) => button.addEventListener("click", () => jumpToNumber(Number(button.dataset.number))));
  document.getElementById("prev-q-btn")?.addEventListener("click", () => stepQuestion(-1));
  document.getElementById("next-q-btn")?.addEventListener("click", () => stepQuestion(1));
  if (ctx.review && ctx.section !== "writing") {
    const stepWrong = (delta) => {
      const wrongNumbers = currentSectionNumbers()
        .filter((e) => ctx.reviewItems?.[e.itemId] && ctx.reviewItems[e.itemId].reason !== "correct")
        .map((e) => e.number);
      if (!wrongNumbers.length) return;
      const cur = ctx.currentNumber;
      let target;
      if (delta > 0) {
        target = wrongNumbers.find((n) => cur == null || n > cur) ?? wrongNumbers[0];
      } else {
        const prev = [...wrongNumbers].reverse().find((n) => cur == null || n < cur);
        target = prev ?? wrongNumbers[wrongNumbers.length - 1];
      }
      jumpToNumber(target);
    };
    document.getElementById("review-prev-wrong")?.addEventListener("click", () => stepWrong(-1));
    document.getElementById("review-next-wrong")?.addEventListener("click", () => stepWrong(1));
  }
  if (!ctx.review) {
    document.getElementById("flag-btn")?.addEventListener("click", toggleFlag);
    document.getElementById("pause-btn")?.addEventListener("click", pausePractice);
    document.getElementById("submit-btn")?.addEventListener("click", () => submitExam(false));
  }
  updateNav();
}

function renderQNav() {
  const ctx = STATE.ctx;
  if (!ctx) return "";
  const items = ctx.review ? currentViewItems() : currentSectionItems();
  const seen = new Set();
  const out = [];
  for (const item of items) {
    for (const number of item.numbers || []) {
      if (seen.has(number)) continue;
      seen.add(number);
      const answered = isAnswered(item.id);
      const flagged = Boolean(ctx.snapshot.marks?.[item.id]);
      const current = ctx.currentNumber === number;
      const reviewItem = ctx.reviewItems?.[item.id];
      const wrong = Boolean(ctx.review && reviewItem && reviewItem.reason !== "correct");
      out.push(`<button class="qnum ${answered ? "answered" : ""} ${flagged ? "flagged" : ""} ${current ? "current" : ""} ${wrong ? "review-wrong" : ""}" data-number="${number}" data-item="${esc(item.id)}" title="第 ${number} 题${wrong ? " · 错误" : ""}">${number}</button>`);
    }
  }
  return out.join("");
}

function isAnswered(itemId) {
  const value = STATE.ctx?.snapshot.answers?.[itemId];
  if (!value) return false;
  if (value.kind === "text") return Boolean(String(value.value || "").trim());
  if (value.kind === "single") return Boolean(value.optionId);
  if (value.kind === "multi") return (value.optionIds || []).length > 0;
  return false;
}

function updateNav() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const nums = ctx.review
    ? currentViewItems().flatMap((item) => (item.numbers || []).map((number) => ({ number, itemId: item.id })))
    : currentSectionNumbers();
  let answeredCount = 0;
  const flaggedNumbers = [];
  const seenNums = new Set();
  const uniqueNums = [];
  for (const entry of nums) {
    if (seenNums.has(entry.number)) continue;
    seenNums.add(entry.number);
    uniqueNums.push(entry);
    if (isAnswered(entry.itemId)) answeredCount += 1;
    if (ctx.snapshot.marks?.[entry.itemId]) flaggedNumbers.push(entry.number);
  }
  $$("#qnav .qnum").forEach((button) => {
    const itemId = button.dataset.item;
    button.classList.toggle("answered", isAnswered(itemId));
    button.classList.toggle("flagged", Boolean(ctx.snapshot.marks?.[itemId]));
    button.classList.toggle("current", Number(button.dataset.number) === ctx.currentNumber);
  });
  const progress = document.getElementById("exam-progress");
  if (progress) {
    const wrongCount = ctx.review
      ? uniqueNums.filter((entry) => ctx.reviewItems?.[entry.itemId] && ctx.reviewItems[entry.itemId].reason !== "correct").length
      : 0;
    progress.innerHTML = ctx.review
      ? `<span>错题 <b>${wrongCount}</b></span>`
      : `<span>已答 <b>${answeredCount}/${uniqueNums.length}</b></span>`
      + (flaggedNumbers.length ? `<button type="button" class="flag-jump" id="flag-jump-btn" title="跳到下一道标旗题">标旗 ${flaggedNumbers.length}</button>` : "");
    document.getElementById("flag-jump-btn")?.addEventListener("click", () => {
      if (!flaggedNumbers.length) return;
      const nextFlag = flaggedNumbers.find((n) => n > (ctx.currentNumber || 0)) ?? flaggedNumbers[0];
      jumpToNumber(nextFlag);
    });
  }
  const idx = uniqueNums.findIndex((entry) => entry.number === ctx.currentNumber);
  const prevBtn = document.getElementById("prev-q-btn");
  const nextBtn = document.getElementById("next-q-btn");
  if (prevBtn) prevBtn.disabled = uniqueNums.length === 0 || (idx === 0);
  if (nextBtn) nextBtn.disabled = uniqueNums.length === 0 || (idx >= 0 && idx === uniqueNums.length - 1);
  const flag = document.getElementById("flag-btn");
  if (flag) {
    const itemId = ctx.currentItemId;
    flag.disabled = !itemId;
    flag.textContent = itemId && ctx.snapshot.marks?.[itemId] ? "取消标旗" : "标旗";
  }
}

function stepQuestion(delta) {
  const ctx = STATE.ctx;
  if (!ctx) return;
  if (ctx.section === "writing") {
    const tabBtns = $$("#exam-footer [data-view]");
    if (tabBtns.length < 2) return;
    const curIdx = tabBtns.findIndex((b) => b.dataset.view === ctx.viewPartId);
    const nextIdx = Math.max(0, Math.min(tabBtns.length - 1, curIdx + delta));
    if (nextIdx !== curIdx) switchView(tabBtns[nextIdx].dataset.view);
    return;
  }
  const nums = currentSectionNumbers();
  if (!nums.length) return;
  const idx = nums.findIndex((entry) => entry.number === ctx.currentNumber);
  const targetIdx = idx < 0
    ? (delta > 0 ? 0 : nums.length - 1)
    : Math.max(0, Math.min(nums.length - 1, idx + delta));
  jumpToNumber(nums[targetIdx].number);
}

function switchView(partId) {
  const ctx = STATE.ctx;
  if (!ctx || ctx.viewPartId === partId) return;
  closeVocabCard();
  if (ctx.review) saveReviewProgress();
  else if (ctx.section === "reading") saveView();
  ctx.viewPartId = partId;
  ctx.currentItemId = null;
  ctx.currentNumber = null;
  ctx.passageSearch = "";
  ctx.searchActiveIdx = 0;
  renderSectionBody();
  renderFooter();
  if (ctx.drawerOpen && ctx.drawerCurrentOnly) renderNotesDrawerList();
  window.scrollTo(0, 0);
  document.getElementById("exam-body")?.scrollTo?.(0, 0);
  if (ctx.review) requestAnimationFrame(() => saveReviewProgress());
}

function jumpToNumber(number) {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const item = currentSectionItems().find((candidate) => (candidate.numbers || []).includes(number));
  if (!item) return;
  const itemId = item.id;
  ctx.currentNumber = number;
  ctx.currentItemId = itemId;
  const targetPart = ctx.section === "listening" ? ctx.itemPart.get(itemId) : ctx.section === "reading" ? ctx.itemPassage.get(itemId) : null;
  if (targetPart && targetPart !== ctx.viewPartId) {
    if (ctx.review) saveReviewProgress();
    ctx.viewPartId = targetPart;
    renderSectionBody();
    renderFooter();
  } else {
    renderFooter();
  }
  updateNav();
  requestAnimationFrame(() => {
    scrollToItem(itemId);
    if (ctx.review) saveReviewProgress();
  });
}

function scrollToItem(itemId) {
  const node = document.querySelector(`.q-item[data-item-id="${CSS.escape(itemId)}"]`)
    || document.querySelector(`[data-item-id="${CSS.escape(itemId)}"]`);
  if (!node) return;
  node.scrollIntoView({ block: "center", behavior: "smooth" });
  const input = node.matches?.("input, textarea, select") ? node : node.querySelector("input, textarea, select");
  if (input && !input.disabled) window.setTimeout(() => input.focus({ preventScroll: true }), 220);
}

function toggleFlag() {
  const ctx = STATE.ctx;
  if (!ctx || !ctx.currentItemId || ctx.review) return;
  const itemId = ctx.currentItemId;
  const value = !ctx.snapshot.marks?.[itemId];
  ctx.snapshot.marks = { ...(ctx.snapshot.marks || {}), [itemId]: value };
  STATE.saveQueue?.queue({ marks: { [itemId]: value } }, { immediate: true });
  updateNav();
}

function onAnswer(itemId, value) {
  const ctx = STATE.ctx;
  if (!ctx) return;
  ctx.snapshot.answers = { ...(ctx.snapshot.answers || {}), [itemId]: value };
  ctx.currentItemId = itemId;
  const numbers = ctx.items.items.get(itemId)?.numbers || [];
  ctx.currentNumber = numbers[0] || null;
  STATE.saveQueue?.queue({ answers: { [itemId]: value } }, { immediate: value.kind !== "text" });
  updateNav();
}

// ---------------------------------------------------------------- listening

function currentSegment() {
  const ctx = STATE.ctx;
  if (!ctx) return null;
  const timeline = (ctx.snapshot.activeTimeline?.length ? ctx.snapshot.activeTimeline : ctx.paper.listening?.timeline) || [];
  return timeline.find((segment) => segment.id === ctx.snapshot.segmentId) || timeline[0] || null;
}

function activeAudioPartNumber(segment) {
  const ctx = STATE.ctx;
  if (!ctx || !segment) return null;
  const audioSegs = (ctx.paper.listening?.timeline || []).filter((s) => s.kind === "audio");
  const idx = audioSegs.findIndex((s) => s.id === segment.id);
  return idx >= 0 ? idx + 1 : null;
}

function syncPracticeAudioToView(partIndex) {
  // Practice mode: viewing another Part should switch the player to that Part's audio.
  const ctx = STATE.ctx;
  if (!ctx || ctx.review || ctx.snapshot.mode !== "practice") return false;
  const current = currentSegment();
  if (!current || current.kind !== "audio") return false;
  const fullAudio = (ctx.paper.listening?.timeline || []).filter((s) => s.kind === "audio");
  const target = fullAudio[partIndex];
  if (!target || target.id === current.id) return false;
  const active = ctx.snapshot.activeTimeline?.length ? ctx.snapshot.activeTimeline : (ctx.paper.listening?.timeline || []);
  const targetSeg = active.find((s) => s.id === target.id);
  if (!targetSeg) return false;
  const wasPlaying = Boolean(STATE.audio && !STATE.audio.paused);
  STATE.audio?.pause();
  ctx.snapshot.segmentId = targetSeg.id;
  ctx.snapshot.mediaPositionMs = 0;
  STATE.audioSegmentId = null;
  sendHeartbeat();
  return wasPlaying;
}

function renderListeningBody() {
  const ctx = STATE.ctx;
  const body = document.getElementById("exam-body");
  if (!body) return;
  if (ctx.review) {
    renderListeningReview();
    return;
  }
  const parts = ctx.paper.listening?.parts || [];
  const part = parts.find((p) => p.id === ctx.viewPartId) || parts[0];
  if (!part) return;
  const partIndex = parts.indexOf(part);
  const resumePlayback = syncPracticeAudioToView(partIndex);
  const segment = currentSegment();
  const isCheck = segment?.kind === "silence";
  body.innerHTML = `<div class="listen-wrap">
    <div class="listen-part-title"><h2>第 ${partIndex + 1} 部分</h2><span class="small muted">${isCheck ? "检查作答时间" : ctx.snapshot.mode === "full" ? "全真模式：1.0x 播放，支持暂停，结束后进入检查" : "练习模式：支持调速、快进退与暂停"}</span></div>
    ${isCheck ? "" : renderAudioBar(segment)}
    <div id="listen-content"></div>
  </div>`;
  const content = document.getElementById("listen-content");
  const selectedIds = new Set(ctx.snapshot.selection?.itemIds || []);
  const groups = (part.groupIds || [])
    .map((gid) => (ctx.paper.groups || []).find((g) => g.id === gid))
    .filter((group) => group && (selectedIds.size === 0 || (group.items || []).some((item) => selectedIds.has(item.id))));
  if (isCheck) {
    content.innerHTML = `<div class="check-screen">
      <div class="eyebrow">听力核对</div>
      <h2>请检查听力答案</h2>
      <p class="muted">听力音频已播放完毕。倒计时结束时系统将自动提交听力模块。</p>
      <div class="check-count" id="check-count">${fmtClock(Math.max(0, (segment.durationMs || 0) - (ctx.snapshot.mediaPositionMs || 0)))}</div>
      <p class="small muted">当前正在查看第 ${partIndex + 1} 部分，可使用下方题号或部分按钮核对所有答案。</p>
    </div><div id="check-questions"></div>`;
    const questionRoot = document.getElementById("check-questions");
    for (const group of groups) {
      questionRoot.append(renderGroup(group, ctx.snapshot.answers, onAnswer, {
        items: ctx.items.items,
        versionId: ctx.snapshot.versionId,
        selectedItemIds: ctx.snapshot.selection?.itemIds || [],
        disabled: false,
      }));
    }
    bindQuestionFocus(questionRoot);
    bindCheckCountdown(segment);
  } else {
    for (const group of groups) {
      content.append(renderGroup(group, ctx.snapshot.answers, onAnswer, {
        items: ctx.items.items,
        versionId: ctx.snapshot.versionId,
        selectedItemIds: ctx.snapshot.selection?.itemIds || [],
        disabled: false,
      }));
    }
    bindQuestionFocus(content);
    bindAudioBar(segment);
    if (resumePlayback && STATE.audio) {
      STATE.audio.play().catch(() => toast("请点击播放按钮继续本 Part 音频。", "error"));
    }
  }
  applyAllHighlights();
  bindQuestionSelection(content, ctx);
  bindStrikethrough(content, ctx);
}

function ensureListeningReviewPlayer(assetId, label) {
  const ctx = STATE.ctx;
  if (!ctx || !assetId) return null;
  if (!STATE.miniPlayer) {
    STATE.miniPlayer = new EvidenceMiniPlayer(document.querySelector(".exam-shell"), ctx.snapshot.versionId, { persistent: true });
  }
  STATE.miniPlayer.onTick = (tick) => {
    markNowPlayingLine(tick);
    debouncedSaveReviewAudio();
  };
  if (!STATE.miniPlayer._reviewPersistBound) {
    STATE.miniPlayer.audio.addEventListener("pause", () => saveReviewProgress());
    STATE.miniPlayer.audio.addEventListener("seeked", () => saveReviewProgress());
    STATE.miniPlayer._reviewPersistBound = true;
  }
  return STATE.miniPlayer;
}

function playMiniClip(assetId, startMs, endMs, label) {
  const player = ensureListeningReviewPlayer(assetId, label);
  if (!player) return;
  player.play({ assetId, startMs, endMs, label });
  saveReviewProgress();
}

// Arrow marker on the transcript line currently being played by the mini player.
function markNowPlayingLine({ assetId, ms }, { instant = false } = {}) {
  const box = document.getElementById("listen-transcript");
  if (!box) return;
  const prev = box.querySelector(".tr-line.tr-now");
  if (!assetId) {
    prev?.classList.remove("tr-now");
    return;
  }
  const matchesBtn = (btn) => {
    if (!btn || btn.dataset.trAsset !== assetId) return false;
    const start = Number(btn.dataset.trStart);
    if (btn.dataset.trLast === "1") return ms >= start;
    return start <= ms && ms < Number(btn.dataset.trEnd);
  };
  if (prev && matchesBtn(prev.querySelector("[data-tr-asset]"))) return;
  let hit = null;
  for (const btn of box.querySelectorAll("[data-tr-asset]")) {
    if (matchesBtn(btn)) { hit = btn.closest(".tr-line"); break; }
  }
  if (hit === prev) return;
  prev?.classList.remove("tr-now");
  if (!hit) return;
  hit.classList.add("tr-now");
  // Keep the active line visible: scroll only inside the transcript box, never the page.
  const top = hit.offsetTop - box.offsetTop;
  if (instant || top < box.scrollTop + 30 || top + hit.offsetHeight > box.scrollTop + box.clientHeight - 30) {
    const targetTop = Math.max(0, Math.round(top - box.clientHeight * 0.35));
    if (instant) box.scrollTop = targetTop;
    else box.scrollTo({ top: targetTop, behavior: "smooth" });
  }
}

function renderListeningReview() {
  const ctx = STATE.ctx;
  const body = document.getElementById("exam-body");
  if (!body) return;
  const parts = ctx.paper.listening?.parts || [];
  const part = parts.find((p) => p.id === ctx.viewPartId) || parts[0];
  if (!part) return;
  const partIndex = parts.indexOf(part);
  const selectedIds = new Set(ctx.snapshot.selection?.itemIds || []);
  const groups = (part.groupIds || [])
    .map((gid) => (ctx.paper.groups || []).find((g) => g.id === gid))
    .filter((group) => group && (selectedIds.size === 0 || (group.items || []).some((item) => selectedIds.has(item.id))));

  const timelineAudio = (ctx.paper.listening?.timeline || []).filter((s) => s.kind === "audio");
  const partSegment = timelineAudio[partIndex] || timelineAudio[0];
  // Show the whole listening transcript (all Parts), with the current Part scrolled into view.
  const partTranscript = ctx.reportTranscript || [];

  // Map transcript lines -> question numbers using each item's audio evidence (all Parts).
  const lineInfo = new Map();
  const partItems = groups.flatMap((g) => g.items || []);
  const allListeningItems = parts
    .flatMap((p) => p.groupIds || [])
    .map((gid) => (ctx.paper.groups || []).find((g) => g.id === gid))
    .filter(Boolean)
    .flatMap((g) => g.items || []);
  for (const item of allListeningItems) {
    const result = ctx.reviewItems?.[item.id];
    const nums = ctx.items.items.get(item.id)?.numbers || item.numbers || [];
    for (const ev of result?.audioEvidence || []) {
      let matched = [];
      if (ev.blockId) {
        matched = partTranscript.filter((b) => b.id === ev.blockId);
      }
      if (!matched.length) {
        matched = partTranscript.filter((b) => b.segmentId === ev.segmentId
          && Number(b.startMs) === Number(ev.startMs) && Number(b.endMs) === Number(ev.endMs));
      }
      if (!matched.length && ev.segmentId) {
        matched = partTranscript.filter((b) => b.segmentId === ev.segmentId
          && Number(b.endMs) > Number(ev.startMs) && Number(b.startMs) < Number(ev.endMs));
      }
      for (const block of matched) {
        const key = block.id || `${block.segmentId}:${block.startMs}`;
        const info = lineInfo.get(key) || { numbers: [], wrong: false, targets: [] };
        info.numbers.push(...nums);
        if (result.reason !== "correct") info.wrong = true;
        if (result.correctAnswer?.kind === "text") info.targets.push(...(result.correctAnswer.accepted || []));
        lineInfo.set(key, info);
      }
    }
  }

  const markTargets = (text, targets) => {
    const ranges = [];
    const lower = text.toLowerCase();
    for (const raw of targets) {
      const t = String(raw || "").trim().toLowerCase();
      if (t.length < 2) continue;
      let at = lower.indexOf(t);
      while (at >= 0) {
        const before = at === 0 || !/[a-z0-9]/i.test(text[at - 1]);
        const after = at + t.length >= text.length || !/[a-z0-9]/i.test(text[at + t.length]);
        if (before && after) { ranges.push([at, at + t.length]); break; }
        at = lower.indexOf(t, at + 1);
      }
    }
    ranges.sort((a, b) => a[0] - b[0]);
    let html = "";
    let pos = 0;
    for (const [s, e] of ranges) {
      if (s < pos) continue;
      html += esc(text.slice(pos, s)) + `<b class="tr-answer">${esc(text.slice(s, e))}</b>`;
      pos = e;
    }
    return html + esc(text.slice(pos));
  };

  const segPartNo = new Map(timelineAudio.map((s, i) => [s.id, i + 1]));
  let lastSeg = null;
  const transcriptCard = partTranscript.length
    ? `<aside class="listen-review-transcript card">
        <div class="listen-review-transcript-head">
          <strong>听力原文全文</strong>
          <span class="tiny muted">当前第 ${partIndex + 1} 部分已定位；点击题号跳到题目；▶ 精听；划选可高亮/记生词</span>
        </div>
        <div class="transcript" id="listen-transcript">${partTranscript.map((block, idx) => {
          const text = blockText(block);
          const segment = (ctx.paper.listening?.timeline || []).find((s) => s.id === block.segmentId);
          const isLastInSeg = idx === partTranscript.length - 1 || partTranscript[idx + 1]?.segmentId !== block.segmentId;
          let heading = "";
          if (block.segmentId !== lastSeg) {
            lastSeg = block.segmentId;
            const no = segPartNo.get(block.segmentId);
            heading = `<div class="tr-part-head ${block.segmentId === partSegment?.id ? "current" : ""}" data-tr-part-seg="${esc(block.segmentId || "")}">第 ${no || "?"} 部分</div>`;
          }
          const key = block.id || `${block.segmentId}:${block.startMs}`;
          const info = lineInfo.get(key);
          const trPartNo = segPartNo.get(block.segmentId) || partIndex + 1;
          const play = segment && block.startMs !== undefined
            ? `<button type="button" class="btn small" data-tr-asset="${esc(segment.assetId)}" data-tr-start="${block.startMs}" data-tr-end="${block.endMs}" ${isLastInSeg ? 'data-tr-last="1"' : ""} data-tr-label="Part ${trPartNo}">▶</button>`
            : "";
          const tags = info
            ? `<span class="tr-qtags">${[...new Set(info.numbers)].sort((a, b) => a - b).map((n) => `<button type="button" class="tr-qtag ${info.wrong ? "wrong" : ""}" data-tr-q="${n}">Q${n}</button>`).join("")}</span>`
            : "";
          const lineAttr = info ? ` data-tr-qs="${esc([...new Set(info.numbers)].join(","))}"` : "";
          return `${heading}<div class="tr-line ${info ? "evidence-line" : ""}"${lineAttr}>${play}${tags}<span class="tr-text" ${block.id ? `data-block-id="${esc(block.id)}"` : ""}>${info ? markTargets(text, info.targets) : esc(text)}</span></div>`;
        }).join("")}</div>
      </aside>`
    : "";

  body.innerHTML = `<div class="listen-wrap ${transcriptCard ? "listen-review-wide" : ""}">
    <div class="listen-part-title"><h2>第 ${partIndex + 1} 部分</h2><span class="small muted">复盘模式 · 原文与题目对照，答案句已高亮</span></div>
    <div class="${transcriptCard ? "listen-review-split" : ""}">
      ${transcriptCard}
      <div id="listen-content"></div>
    </div>
  </div>`;

  STATE.reviewScrollCleanup?.();
  STATE.reviewScrollCleanup = null;
  const savedL = ctx.reviewProgress?.bySection?.listening;
  const shouldRestoreL = ctx.pendingRestoreSection === "listening" && savedL?.viewPartId === part.id;
  if (shouldRestoreL) ctx.pendingRestoreSection = null;
  const trBox = document.getElementById("listen-transcript");
  const saveLScroll = debounce(() => saveReviewProgress(), 300);
  trBox?.addEventListener("scroll", saveLScroll, { passive: true });
  window.addEventListener("scroll", saveLScroll, { passive: true });
  STATE.reviewScrollCleanup = () => {
    trBox?.removeEventListener("scroll", saveLScroll);
    window.removeEventListener("scroll", saveLScroll);
  };

  $$("#exam-body [data-tr-asset]").forEach((btn) => btn.addEventListener("click", () => {
    const endMs = btn.dataset.trLast === "1" ? 0 : Number(btn.dataset.trEnd);
    playMiniClip(btn.dataset.trAsset, Number(btn.dataset.trStart), endMs, btn.dataset.trLabel || "听力原文");
  }));
  $$("#exam-body [data-tr-q]").forEach((btn) => btn.addEventListener("click", () => {
    const number = Number(btn.dataset.trQ);
    const item = partItems.find((it) => (ctx.items.items.get(it.id)?.numbers || it.numbers || []).includes(number));
    if (!item) {
      jumpToNumber(number);
      return;
    }
    const node = document.querySelector(`#listen-content .gap-review-row[data-item-id="${CSS.escape(item.id)}"]`)
      || document.querySelector(`#listen-content .q-item[data-item-id="${CSS.escape(item.id)}"]`)
      || document.querySelector(`#listen-content [data-item-id="${CSS.escape(item.id)}"]`);
    if (!node) return;
    node.scrollIntoView({ behavior: "smooth", block: "center" });
    node.classList.remove("evidence-pulse");
    void node.offsetWidth;
    node.classList.add("evidence-pulse");
  }));

  const locateLine = (item) => {
    const nums = ctx.items.items.get(item.id)?.numbers || item.numbers || [];
    const line = $$("#listen-transcript .tr-line[data-tr-qs]")
      .find((el) => el.dataset.trQs.split(",").map(Number).some((n) => nums.includes(n)));
    if (!line) {
      toast("没有找到该题对应的原文句子。", "error");
      return;
    }
    line.scrollIntoView({ behavior: "smooth", block: "center" });
    line.classList.remove("evidence-pulse");
    void line.offsetWidth;
    line.classList.add("evidence-pulse");
  };

  const content = document.getElementById("listen-content");
  for (const group of groups) {
    content.append(renderGroup(group, ctx.snapshot.answers, () => {}, {
      items: ctx.items.items,
      versionId: ctx.snapshot.versionId,
      selectedItemIds: ctx.snapshot.selection?.itemIds || [],
      disabled: true,
      showCorrectAnswers: true,
      reviewItems: ctx.reviewItems,
      onLocateAudioEvidence: partTranscript.length ? (item) => locateLine(item) : null,
      onPlayAudioEvidence: (item, audioEv) => {
        const segment = (ctx.paper.listening?.timeline || []).find((s) => s.id === audioEv.segmentId);
        if (!segment) {
          toast("找不到对应的听力音频段。", "error");
          return;
        }
        const no = segPartNo.get(audioEv.segmentId) || partIndex + 1;
        playMiniClip(segment.assetId, audioEv.startMs, audioEv.endMs, `Part ${no}`);
      },
    }));
  }
  const targetAssetId = shouldRestoreL && savedL?.audioAssetId ? savedL.audioAssetId : partSegment?.assetId;
  const restoreMs = shouldRestoreL && savedL?.audioAssetId && savedL.audioAssetId === targetAssetId
    ? Number(savedL.audioMs || 0)
    : 0;
  if (targetAssetId) {
    const targetPartIdx = timelineAudio.findIndex((s) => s.assetId === targetAssetId);
    const targetLabel = `Part ${targetPartIdx >= 0 ? targetPartIdx + 1 : partIndex + 1}`;
    const player = ensureListeningReviewPlayer(targetAssetId, targetLabel);
    if (player) {
      if (player.audio.paused && (player.assetId !== targetAssetId || shouldRestoreL)) {
        player.prepare({ assetId: targetAssetId, startMs: restoreMs, label: targetLabel });
      } else {
        player._ensureUi();
        player._updateHeader();
        markNowPlayingLine({ assetId: player.assetId, ms: (player.audio.currentTime || 0) * 1000 });
      }
    }
  }
  applyAllHighlights();
  bindQuestionSelection(document.getElementById("listen-transcript"), ctx);
  bindQuestionSelection(content, ctx);
  bindStrikethrough(content, ctx);
  requestAnimationFrame(() => {
    if (shouldRestoreL) {
      if (restoreMs > 0) {
        markNowPlayingLine({ assetId: targetAssetId, ms: restoreMs }, { instant: true });
      }
      const nowLine = trBox && restoreMs > 0 ? trBox.querySelector(".tr-line.tr-now") : null;
      if (trBox && nowLine) {
        trBox.scrollTop = Math.max(0, nowLine.offsetTop - trBox.offsetTop - Math.round(trBox.clientHeight * 0.35));
      } else if (trBox && Number(savedL?.transcriptScroll) > 0) {
        trBox.scrollTop = Number(savedL.transcriptScroll);
      }
      if (Number(savedL?.pageScroll) > 0) {
        window.scrollTo(0, Number(savedL.pageScroll));
      }
    } else if (trBox) {
      const currentHead = trBox.querySelector(".tr-part-head.current");
      if (currentHead) trBox.scrollTop = Math.max(0, currentHead.offsetTop - trBox.offsetTop);
    }
  });
}

function renderAudioBar(segment) {
  if (!segment) return "";
  const practice = STATE.ctx.snapshot.mode === "practice";
  const position = STATE.audio?.positionMs || 0;
  const duration = STATE.audio?.durationMs || segment.durationMs || 0;
  const playingPart = activeAudioPartNumber(segment);
  const currentRate = String(STATE.audio?.playbackRate || 1);
  return `<div class="audio-bar">
    <button class="play-btn" id="audio-toggle" title="播放 / 暂停">${STATE.audio && !STATE.audio.paused ? "❚❚" : "▶"}</button>
    ${playingPart ? `<span class="audio-part-badge">正在播放第 ${playingPart} 部分</span>` : ""}
    <span class="audio-title">${practice ? "练习音频" : "全真听力（支持暂停，不可拖动/调速）"}</span>
    ${practice ? `<button type="button" class="btn small" id="audio-back-5" title="后退 5 秒">-5s</button><button type="button" class="btn small" id="audio-fwd-5" title="前进 5 秒">+5s</button><input type="range" id="audio-seek" min="0" max="${duration}" value="${position}" step="250">` : ""}
    <span class="audio-time" id="audio-time">${fmtClock(position, { ceil: false })} / ${fmtClock(duration, { ceil: false })}</span>
    ${practice ? `<select class="audio-speed" id="audio-rate" aria-label="播放倍速">
      ${[["0.8", "0.8x"], ["0.9", "0.9x"], ["1", "1.0x"], ["1.15", "1.15x"], ["1.25", "1.25x"]].map(([val, lbl]) => `<option value="${val}" ${currentRate === val ? "selected" : ""}>${lbl}</option>`).join("")}
    </select>` : ""}
    <label class="small muted">音量</label><input class="vol" id="audio-volume" type="range" min="0" max="1" step="0.05" value="${state.settings.volume}">
    <span id="audio-error" class="small" style="color:var(--danger)"></span>
  </div>`;
}

function bindAudioBar(segment) {
  if (!segment || segment.kind !== "audio") return;
  const ctx = STATE.ctx;
  const practice = ctx.snapshot.mode === "practice";
  if (!STATE.audio) STATE.audio = audioController();
  STATE.audio.setVolume(state.settings.volume);
  if (!practice) STATE.audio.setPlaybackRate(1.0);
  if (STATE.audioSegmentId !== segment.id) {
    STATE.audio.load(mediaUrl(ctx.snapshot.versionId, segment.assetId), ctx.snapshot.mediaPositionMs || 0);
    STATE.audioSegmentId = segment.id;
  }
  document.getElementById("audio-toggle")?.addEventListener("click", async () => {
    if (STATE.audio.paused) {
      try {
        await STATE.audio.play();
      } catch {
        toast("音频播放失败，请检查文件或音量。", "error");
      }
    } else {
      STATE.audio.pause();
    }
  });
  if (practice) {
    document.getElementById("audio-seek")?.addEventListener("input", (event) => {
      STATE.audio.seek(Number(event.target.value));
    });
    document.getElementById("audio-back-5")?.addEventListener("click", () => STATE.audio?.skip(-5000));
    document.getElementById("audio-fwd-5")?.addEventListener("click", () => STATE.audio?.skip(5000));
    document.getElementById("audio-rate")?.addEventListener("change", (event) => {
      STATE.audio?.setPlaybackRate(Number(event.target.value) || 1.0);
    });
  }
  const saveVolume = debounce((value) => {
    api.put("/api/settings", { volume: value }).catch(() => {});
  }, 300);
  document.getElementById("audio-volume")?.addEventListener("input", (event) => {
    const value = Number(event.target.value);
    state.settings.volume = value;
    STATE.audio?.setVolume(value);
    saveVolume(value);
  });
  updateAudioBar();
}

function updateAudioBar() {
  const time = document.getElementById("audio-time");
  const seek = document.getElementById("audio-seek");
  const toggle = document.getElementById("audio-toggle");
  if (!STATE.audio) return;
  const pos = STATE.audio.positionMs;
  const dur = STATE.audio.durationMs || 0;
  if (time) time.textContent = `${fmtClock(pos, { ceil: false })} / ${fmtClock(dur, { ceil: false })}`;
  if (seek && !seek.matches(":active")) seek.value = String(pos);
  if (toggle) toggle.textContent = STATE.audio.paused ? "▶" : "❚❚";
}

function handleAudioTime() {
  updateAudioBar();
}

function handleAudioState() {
  updateAudioBar();
}

async function handleAudioEnded() {
  if (!STATE.ctx || STATE.ctx.advancing) return;
  await advanceAudio();
}

async function advanceAudio() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.advancing || ctx.submitting) return;
  ctx.advancing = true;
  try {
    const segmentId = ctx.snapshot.segmentId;
    const result = await api.post(`/api/attempts/${ctx.attemptId}/audio-next`, {
      segmentId,
      finalDraft: buildDraft(),
    });
    if (result.completed) {
      await afterSubmit(result);
      return;
    }
    if (result.segment) {
      ctx.snapshot.segmentId = result.segment.id;
      ctx.snapshot.mediaPositionMs = 0;
      if (result.remainingMs !== undefined && result.remainingMs !== null) {
        ctx.timerDeadline = performance.now() + Number(result.remainingMs);
      }
      if (result.segment.kind === "silence") {
        STATE.audio?.pause();
        ctx.checkSegmentId = null;
        ctx.viewPartId = normalizeViewPart(ctx);
        renderListeningBody();
        renderFooter();
      } else {
        const index = (ctx.paper.listening?.timeline || []).filter((s) => s.kind === "audio").findIndex((s) => s.id === result.segment.id);
        const part = (ctx.paper.listening?.parts || [])[index];
        if (part) ctx.viewPartId = part.id;
        STATE.audioSegmentId = null;
        renderListeningBody();
        renderFooter();
        if (STATE.audio) {
          STATE.audio.load(mediaUrl(ctx.snapshot.versionId, result.segment.assetId), 0);
          STATE.audioSegmentId = result.segment.id;
          try { await STATE.audio.play(); } catch { toast("请点击播放按钮继续下一段音频。", "error"); }
        }
      }
    }
  } catch (err) {
    toast(err.message, "error");
  } finally {
    ctx.advancing = false;
  }
}

function pauseCheckClock() {
  const ctx = STATE.ctx;
  if (!ctx || !ctx.checkSegmentId || ctx.checkPausedAt) return;
  clearInterval(STATE.checkTimer);
  ctx.checkPausedAt = performance.now();
}

function resumeCheckClock() {
  const ctx = STATE.ctx;
  if (!ctx || !ctx.checkPausedAt) return;
  ctx.checkStart += performance.now() - ctx.checkPausedAt;
  ctx.checkPausedAt = null;
}

function bindCheckCountdown(segment) {
  const ctx = STATE.ctx;
  clearInterval(STATE.checkTimer);
  if (ctx.checkSegmentId !== segment.id) {
    const already = Number(ctx.snapshot.mediaPositionMs || 0);
    ctx.checkStart = performance.now() - already;
    ctx.checkDuration = Number(segment.durationMs || 0);
    ctx.checkSegmentId = segment.id;
  }
  const tick = () => {
    if (!STATE.ctx || STATE.ctx.checkSegmentId !== segment.id) return;
    const elapsed = performance.now() - ctx.checkStart;
    const remaining = Math.max(0, ctx.checkDuration - elapsed);
    const node = document.getElementById("check-count");
    if (node) node.textContent = fmtClock(remaining);
    if (remaining <= 0) {
      clearInterval(STATE.checkTimer);
      advanceAudio();
    }
  };
  STATE.checkTimer = setInterval(tick, 250);
  tick();
}

// ---------------------------------------------------------------- reading

function extractParagraphAnchors(passage) {
  const anchors = [];
  const seenLabels = new Set();
  for (const block of passage.blocks || []) {
    const text = blockText(block).trim();
    const match = /^(?:Paragraph\s+)?([A-L])(?:\b|[\.\:\s])/.exec(text);
    if (match && !seenLabels.has(match[1])) {
      seenLabels.add(match[1]);
      anchors.push({ blockId: block.id, label: match[1] });
    }
  }
  return anchors.length >= 2 ? anchors : [];
}

function filteredVocabHitsForBlock(ctx, blockId) {
  if (!ctx?.review || !ctx.vocabEnabled || !ctx.vocabData?.hitsByBlock) return [];
  const raw = ctx.vocabData.hitsByBlock[blockId] || [];
  if (!raw.length) return [];
  return raw.filter((h) => {
    if (ctx.vocabOnlyVariants && h.t === "exact") return false;
    if (ctx.vocabHideMastered && ctx.vocabMastered?.has(h.lk)) return false;
    return true;
  });
}

function updateVocabReviewBarStats() {
  const ctx = STATE.ctx;
  const statsEl = document.getElementById("vocab-stats");
  if (!ctx?.review || !statsEl) return;
  if (ctx.vocabLoading && !ctx.vocabData) {
    statsEl.textContent = "真经词库扫描中…";
    return;
  }
  if (!ctx.vocabData?.hitsByBlock) {
    statsEl.textContent = ctx.vocabError ? `标注加载失败：${ctx.vocabError}` : "";
    return;
  }
  const passages = ctx.paper.reading?.passages || [];
  const passage = passages.find((p) => p.id === ctx.viewPartId) || passages[0];
  if (!passage) return;
  const uniqueAll = new Set();
  const uniqueVar = new Set();
  const uniqueShown = new Set();
  for (const b of passage.blocks || []) {
    const raw = ctx.vocabData.hitsByBlock[b.id] || [];
    for (const h of raw) {
      uniqueAll.add(h.k);
      if (h.t !== "exact") uniqueVar.add(h.k);
    }
    for (const h of filteredVocabHitsForBlock(ctx, b.id)) {
      uniqueShown.add(h.k);
    }
  }
  statsEl.textContent = ctx.vocabEnabled
    ? `本篇真经 ${uniqueAll.size} 词（变形 ${uniqueVar.size}）· 当前显示 ${uniqueShown.size} 词`
    : `本篇真经 ${uniqueAll.size} 词（已关闭标注）`;
}

function renderReadingBody() {
  const ctx = STATE.ctx;
  const body = document.getElementById("exam-body");
  if (!body) return;
  STATE.notePreviewCleanup?.hide?.();
  closeVocabCard();
  const passages = ctx.paper.reading?.passages || [];
  const passage = passages.find((p) => p.id === ctx.viewPartId) || passages[0];
  if (!passage) return;
  if (!ctx.review) {
    setActivePartTiming("reading", Math.max(0, passages.indexOf(passage)));
  }
  const selectedIds = new Set(ctx.snapshot.selection?.itemIds || []);
  const groups = (passage.groupIds || [])
    .map((gid) => (ctx.paper.groups || []).find((g) => g.id === gid))
    .filter((group) => group && (selectedIds.size === 0 || (group.items || []).some((item) => selectedIds.has(item.id))));
  const blocks = (passage.blocks || []).map((block) => renderBlock(block, {
    answers: ctx.snapshot.answers,
    items: ctx.items.items,
    versionId: ctx.snapshot.versionId,
    disabled: true,
  })).join("");
  const anchors = extractParagraphAnchors(passage);
  const anchorBar = anchors.length
    ? `<div class="para-jump-bar" id="para-jump-bar"><span class="tiny muted">段落跳转：</span>${anchors.map((a) => `<button type="button" class="para-jump-btn" data-jump-block="${esc(a.blockId)}">${esc(a.label)}</button>`).join("")}</div>`
    : "";
  const allowSearch = Boolean(ctx.review || ctx.snapshot.mode === "practice");
  const searchBar = allowSearch
    ? `<div class="passage-search-bar">
        <input type="search" id="passage-search" value="${esc(ctx.passageSearch || "")}" placeholder="查找" autocomplete="off" aria-label="在本文查找关键词">
        <span class="small muted mono" id="passage-search-count"></span>
        <button type="button" class="btn small" id="passage-search-prev" title="上一个匹配">↑</button>
        <button type="button" class="btn small" id="passage-search-next" title="下一个匹配">↓</button>
      </div>`
    : "";
  const vocabBar = ctx.review
    ? `<div class="vocab-review-bar" id="vocab-review-bar">
        <label class="vocab-toggle-label"><input type="checkbox" id="vocab-toggle" ${ctx.vocabEnabled ? "checked" : ""}> <span>真经词汇标注</span></label>
        <label class="vocab-opt-label"><input type="checkbox" id="vocab-variants-only" ${ctx.vocabOnlyVariants ? "checked" : ""} ${ctx.vocabEnabled ? "" : "disabled"}> <span>仅看变形/派生</span></label>
        <label class="vocab-opt-label"><input type="checkbox" id="vocab-hide-mastered" ${ctx.vocabHideMastered ? "checked" : ""} ${ctx.vocabEnabled ? "" : "disabled"}> <span>隐藏已掌握</span></label>
        <span class="vocab-legend">
          <span class="vocab-legend-item"><span class="vocab-swatch exact"></span>原型</span>
          <span class="vocab-legend-item"><span class="vocab-swatch variant"></span>变形/派生</span>
        </span>
        <span class="tiny muted vocab-stats" id="vocab-stats"></span>
      </div>`
    : "";
  const initialWidth = Number(localStorage.getItem("reading-left") || 50);
  body.innerHTML = `<div class="reading-wrap" id="reading-wrap" style="--reading-left:${Math.max(30, Math.min(70, initialWidth))}%">
    <article class="passage-pane" id="passage-pane">
      <div class="passage-head">
        <div>
          <div class="eyebrow">阅读原文</div>
          <h2 class="passage-title">${esc(passage.title || "")}</h2>
        </div>
        ${searchBar}
      </div>
      ${anchorBar}
      ${vocabBar}
      <div class="passage" id="passage-text" data-passage-id="${esc(passage.id)}">${blocks}</div>
    </article>
    <div class="splitter" id="splitter" role="separator" aria-orientation="vertical" title="拖动调整左右栏宽度"></div>
    <section class="questions-pane" id="questions-pane">
      <div class="eyebrow">题目</div>
      <div id="reading-groups"></div>
    </section>
  </div>`;
  const questionRoot = document.getElementById("reading-groups");
  for (const group of groups) {
    questionRoot.append(renderGroup(group, ctx.snapshot.answers, onAnswer, {
      items: ctx.items.items,
      versionId: ctx.snapshot.versionId,
      selectedItemIds: ctx.snapshot.selection?.itemIds || [],
      disabled: Boolean(ctx.review),
      showCorrectAnswers: Boolean(ctx.review),
      reviewItems: ctx.reviewItems,
      onLocateEvidence: (_item, ev) => locateReadingEvidence(ev),
    }));
  }
  applyAllHighlights();
  bindStrikethrough(questionRoot, ctx);
  document.getElementById("para-jump-bar")?.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-jump-block]");
    if (!btn) return;
    const blockEl = document.querySelector(`#passage-text [data-block-id="${CSS.escape(btn.dataset.jumpBlock)}"]`);
    if (!blockEl) return;
    blockEl.scrollIntoView({ behavior: "smooth", block: "start" });
    blockEl.classList.remove("evidence-pulse");
    void blockEl.offsetWidth;
    blockEl.classList.add("evidence-pulse");
  });
  if (allowSearch) {
    const searchInput = document.getElementById("passage-search");
    const stepSearch = (delta) => {
      const total = Number(ctx.searchMatchTotal || 0);
      if (!total) return;
      ctx.searchActiveIdx = ((ctx.searchActiveIdx + delta) % total + total) % total;
      applyAllHighlights();
      const activeEl = document.querySelector("#passage-text mark.hl-search.active");
      activeEl?.scrollIntoView({ behavior: "smooth", block: "center" });
    };
    searchInput?.addEventListener("input", () => {
      ctx.passageSearch = searchInput.value || "";
      ctx.searchActiveIdx = 0;
      applyAllHighlights();
    });
    searchInput?.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        stepSearch(event.shiftKey ? -1 : 1);
      }
    });
    document.getElementById("passage-search-prev")?.addEventListener("click", () => stepSearch(-1));
    document.getElementById("passage-search-next")?.addEventListener("click", () => stepSearch(1));
  }
  if (!ctx.review) {
    bindReadingInteractions();
  } else {
    STATE.reviewScrollCleanup?.();
    STATE.reviewScrollCleanup = null;
    bindQuestionSelection(document.getElementById("passage-text"), ctx);
    bindQuestionSelection(questionRoot, ctx);
    document.getElementById("splitter")?.addEventListener("mousedown", (e) => startSplitDrag(e, "reading-wrap", "--reading-left", "reading-left"));
    const leftPane = document.getElementById("passage-pane");
    const rightPane = document.getElementById("questions-pane");
    const saveRScroll = debounce(() => saveReviewProgress(), 300);
    leftPane?.addEventListener("scroll", saveRScroll, { passive: true });
    rightPane?.addEventListener("scroll", saveRScroll, { passive: true });
    STATE.reviewScrollCleanup = () => {
      leftPane?.removeEventListener("scroll", saveRScroll);
      rightPane?.removeEventListener("scroll", saveRScroll);
    };
    const vocabToggle = document.getElementById("vocab-toggle");
    const variantsOnly = document.getElementById("vocab-variants-only");
    const hideMastered = document.getElementById("vocab-hide-mastered");
    vocabToggle?.addEventListener("change", () => {
      ctx.vocabEnabled = Boolean(vocabToggle.checked);
      try { localStorage.setItem("ielts:vocab-enabled", ctx.vocabEnabled ? "1" : "0"); } catch { /* ignore */ }
      if (variantsOnly) variantsOnly.disabled = !ctx.vocabEnabled;
      if (hideMastered) hideMastered.disabled = !ctx.vocabEnabled;
      closeVocabCard();
      updateVocabReviewBarStats();
      applyAllHighlights();
    });
    variantsOnly?.addEventListener("change", () => {
      ctx.vocabOnlyVariants = Boolean(variantsOnly.checked);
      try { localStorage.setItem("ielts:vocab-variants-only", ctx.vocabOnlyVariants ? "1" : "0"); } catch { /* ignore */ }
      closeVocabCard();
      updateVocabReviewBarStats();
      applyAllHighlights();
    });
    hideMastered?.addEventListener("change", () => {
      ctx.vocabHideMastered = Boolean(hideMastered.checked);
      try { localStorage.setItem("ielts:vocab-hide-mastered", ctx.vocabHideMastered ? "1" : "0"); } catch { /* ignore */ }
      closeVocabCard();
      updateVocabReviewBarStats();
      applyAllHighlights();
    });
    updateVocabReviewBarStats();
  }
  const savedR = ctx.review
    ? (ctx.reviewProgress?.bySection?.reading?.byPassage?.[passage.id]
      || (ctx.reviewProgress?.bySection?.reading?.viewPartId === passage.id ? ctx.reviewProgress.bySection.reading : null))
    : null;
  if (ctx.review && ctx.pendingRestoreSection === "reading") ctx.pendingRestoreSection = null;
  const view = savedR || ctx.snapshot.views?.[passage.id];
  requestAnimationFrame(() => {
    const left = document.getElementById("passage-pane");
    const right = document.getElementById("questions-pane");
    if (left && view?.leftScroll) left.scrollTop = Number(view.leftScroll) || 0;
    if (right && view?.rightScroll) right.scrollTop = Number(view.rightScroll) || 0;
  });
}

function locateReadingEvidence(ev) {
  const ctx = STATE.ctx;
  if (!ctx || !ev?.blockId) return;
  const owningPassage = (ctx.paper.reading?.passages || []).find((p) => (p.blocks || []).some((b) => b.id === ev.blockId));
  ctx.activeEvidence = { blockId: ev.blockId, start: Number(ev.start || 0), end: Number(ev.end || 0) };
  if (owningPassage && owningPassage.id !== ctx.viewPartId) {
    ctx.viewPartId = owningPassage.id;
    renderSectionBody();
    renderFooter();
  } else {
    applyAllHighlights();
  }
  requestAnimationFrame(() => {
    const blockEl = document.querySelector(`#passage-text [data-block-id="${CSS.escape(ev.blockId)}"]`);
    const target = blockEl?.querySelector("mark.hl-evidence") || blockEl;
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    const pulseTarget = blockEl || target;
    pulseTarget.classList.remove("evidence-pulse");
    void pulseTarget.offsetWidth;
    pulseTarget.classList.add("evidence-pulse");
  });
}

function applyAllHighlights() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const annotations = ctx.snapshot.annotations || [];
  const passage = document.getElementById("passage-text");
  const wordReferences = repeatedNoteReferences(passage, annotations);
  const ev = ctx.activeEvidence;
  const query = (ctx.passageSearch || "").trim().toLowerCase();
  const blockSearchMap = new Map();
  let totalMatches = 0;

  if (query && passage && (ctx.review || ctx.snapshot.mode === "practice")) {
    const passageBlocks = Array.from(passage.querySelectorAll("[data-block-id]"));
    const allRanges = [];
    for (const blockEl of passageBlocks) {
      const target = blockEl.querySelector("p") || blockEl;
      const lower = (target.textContent || "").toLowerCase();
      let from = 0;
      while (from <= lower.length - query.length) {
        const idx = lower.indexOf(query, from);
        if (idx < 0) break;
        const range = { blockId: blockEl.dataset.blockId, start: idx, end: idx + query.length, active: false };
        allRanges.push(range);
        from = idx + Math.max(1, query.length);
      }
    }
    totalMatches = allRanges.length;
    if (totalMatches > 0) {
      const activeIdx = Math.max(0, Math.min(totalMatches - 1, Number(ctx.searchActiveIdx || 0)));
      ctx.searchActiveIdx = activeIdx;
      allRanges[activeIdx].active = true;
    }
    for (const r of allRanges) {
      if (!blockSearchMap.has(r.blockId)) blockSearchMap.set(r.blockId, []);
      blockSearchMap.get(r.blockId).push(r);
    }
  }
  ctx.searchMatchTotal = totalMatches;
  const countEl = document.getElementById("passage-search-count");
  if (countEl) {
    countEl.textContent = query ? (totalMatches ? `${(ctx.searchActiveIdx || 0) + 1}/${totalMatches}` : "0 匹配") : "";
  }

  $$("#exam-body [data-block-id]").forEach((blockEl) => {
    const blockId = blockEl.dataset.blockId;
    const blockAnnotations = annotations.filter((a) => a.blockId === blockId);
    const evRanges = ev && ev.blockId === blockId ? [{ start: ev.start, end: ev.end }] : [];
    const srRanges = passage && passage.contains(blockEl) ? (blockSearchMap.get(blockId) || []) : [];
    const vocabHits = ctx.review && passage && passage.contains(blockEl)
      ? filteredVocabHitsForBlock(ctx, blockId)
      : [];
    applyHighlights(blockEl, blockAnnotations, wordReferences.get(blockId) || [], evRanges, srRanges, vocabHits);
  });
}

function selectedBlockInfo() {
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed) return { error: null, info: null };
  const blockFrom = (node) => {
    const element = node?.nodeType === Node.TEXT_NODE ? node.parentElement : node;
    return element?.closest?.("[data-block-id]") || null;
  };
  const anchorBlock = blockFrom(selection.anchorNode);
  const focusBlock = blockFrom(selection.focusNode);
  if (anchorBlock && focusBlock && anchorBlock !== focusBlock) {
    return { error: "请在同一段落内划选文本。", info: null };
  }
  const blockEl = anchorBlock || focusBlock;
  if (!blockEl) return { error: null, info: null };
  return { error: null, info: selectionInfo(blockEl) };
}

function bindQuestionSelection(container, ctx) {
  if (!container) return;
  container.addEventListener("mouseup", () => {
    window.setTimeout(() => {
      const { error, info } = selectedBlockInfo();
      if (error) {
        toast(error, "error");
        return;
      }
      if (!info) return;
      showSelectionMenu(info.rect, {
        preferredColor: preferredHighlightColor(info, ctx.snapshot.annotations),
        onHighlight: (color) => addAnnotation(info, "", color || "yellow"),
        onNote: () => promptAnnotation(info),
        onCopy: async () => {
          try {
            await navigator.clipboard?.writeText(info.quote);
            toast("已复制选中文本", "ok");
          } catch {
            toast("复制失败", "error");
          }
        },
      });
    }, 0);
  });
  container.addEventListener("click", (event) => {
    const selection = window.getSelection();
    const noteTarget = event.target.closest?.("mark.hl, .hl-reference");
    const optionTarget = event.target.closest?.(".option");
    if (optionTarget && ((selection && !selection.isCollapsed) || noteTarget)) {
      event.preventDefault();
      if (selection && !selection.isCollapsed) return;
    }
    if (!noteTarget) {
      if (!ctx.review || (selection && !selection.isCollapsed)) return;
      const vocabTarget = event.target.closest?.(".hl-vocab");
      if (!vocabTarget) return;
      const blockEl = vocabTarget.closest?.("[data-block-id]");
      const blockId = blockEl?.dataset?.blockId;
      const startOffset = Number(vocabTarget.dataset.vocabStart);
      const endOffset = Number(vocabTarget.dataset.vocabEnd);
      const rawHits = blockId ? (ctx.vocabData?.hitsByBlock?.[blockId] || []) : [];
      const hit = rawHits.find((h) => h.s === startOffset && h.e === endOffset) || {
        s: startOffset,
        e: endOffset,
        w: vocabTarget.textContent || vocabTarget.dataset.vocabKey || "",
        k: vocabTarget.dataset.vocabKey || "",
        l: vocabTarget.dataset.vocabLemma || "",
        lk: vocabTarget.dataset.vocabLemmaKey || "",
        t: vocabTarget.dataset.vocabType || "exact",
        c: vocabTarget.dataset.vocabChange || "",
      };
      const blockObj = (ctx.paper.reading?.passages || [])
        .flatMap((p) => p.blocks || [])
        .find((b) => b.id === blockId);
      const fullBlockText = blockObj ? blockText(blockObj) : (blockEl?.textContent || "");
      const contextSentence = extractSentenceAround(fullBlockText, startOffset, endOffset);
      STATE.notePreviewCleanup?.hide?.();
      openVocabCard(vocabTarget, hit, {
        contextSentence,
        onToggleMastered: async (lemmaKey, mastered) => {
          await api.put("/api/vocab/mastered", { lemmaKey, mastered });
          if (mastered) ctx.vocabMastered.add(lemmaKey);
          else ctx.vocabMastered.delete(lemmaKey);
          updateVocabReviewBarStats();
          applyAllHighlights();
          toast(mastered ? `已将「${hit.l}」标记为已掌握` : `已取消「${hit.l}」的已掌握标记`, "ok");
        },
        onSaveAsNote: blockId && Number.isInteger(startOffset) && endOffset > startOffset
          ? async (noteText) => {
            await addAnnotation(
              { blockId, startOffset, endOffset, quote: hit.w },
              noteText,
              "pink",
            );
          }
          : null,
      });
      return;
    }
    if (selection && !selection.isCollapsed) return;
    const annotation = (ctx.snapshot.annotations || []).find((a) => String(a.id) === String(noteTarget.dataset.annotationId));
    if (!annotation) return;
    STATE.notePreviewCleanup?.hide?.();
    noteDialog(annotation, {
      onSave: (values) => updateAnnotation(annotation.id, values),
      onDelete: () => deleteAnnotation(annotation.id),
      onUnhighlight: ({ note } = {}) => note?.trim()
        ? updateAnnotation(annotation.id, { note, color: "none" })
        : deleteAnnotation(annotation.id),
    });
  });
}

function bindReadingInteractions() {
  const ctx = STATE.ctx;
  const pane = document.getElementById("passage-pane");
  const questions = document.getElementById("questions-pane");
  if (!pane) return;
  const save = debounce(saveView, 600);
  pane.addEventListener("scroll", save, { passive: true });
  questions?.addEventListener("scroll", save, { passive: true });
  questions?.addEventListener("focusin", (event) => {
    const item = event.target.closest?.(".q-item") || event.target.closest?.("[data-item-id]");
    if (!item) return;
    const itemId = item.dataset.itemId;
    if (!itemId) return;
    ctx.currentItemId = itemId;
    ctx.currentNumber = Number(item.dataset.number?.split("–")[0])
      || ctx.items.items.get(itemId)?.numbers?.[0]
      || null;
    updateNav();
  });
  bindQuestionSelection(pane, ctx);
  bindQuestionSelection(questions, ctx);
  document.getElementById("splitter")?.addEventListener("mousedown", (e) => startSplitDrag(e, "reading-wrap", "--reading-left", "reading-left"));
}

function saveView() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.section !== "reading" || !ctx.viewPartId) return;
  const left = document.getElementById("passage-pane");
  const right = document.getElementById("questions-pane");
  api.put(`/api/attempts/${ctx.attemptId}/view`, {
    partId: ctx.viewPartId,
    leftScroll: left?.scrollTop || 0,
    rightScroll: right?.scrollTop || 0,
    focusedItem: ctx.currentItemId,
  }).then((result) => {
    if (result?.saved) {
      ctx.snapshot.views = { ...(ctx.snapshot.views || {}), [ctx.viewPartId]: { leftScroll: left?.scrollTop || 0, rightScroll: right?.scrollTop || 0, focusedItem: ctx.currentItemId } };
    }
  }).catch(() => {});
}

async function addAnnotation(info, note = "", color = "yellow") {
  const ctx = STATE.ctx;
  try {
    const result = await api.put(`/api/attempts/${ctx.attemptId}/annotations`, {
      operations: [{ op: "add", blockId: info.blockId, startOffset: info.startOffset, endOffset: info.endOffset, quote: info.quote, note, color }],
    });
    ctx.snapshot.annotations = result.items;
    applyAllHighlights();
    updateHighlightCounts();
    renderNotesDrawerList();
    toast("已添加高亮", "ok");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function promptAnnotation(info) {
  const body = document.createElement("div");
  body.innerHTML = `<p class="small muted">${esc(info.quote)}</p>`;
  const noteField = document.createElement("div");
  noteField.className = "field";
  const noteLabel = document.createElement("span");
  noteLabel.textContent = "笔记内容（可选）";
  const editor = createNoteEditor({ initialValue: "", id: "new-note" });
  noteField.append(noteLabel, editor.el);
  const colorWrap = document.createElement("div");
  const preferred = preferredHighlightColor(info, STATE.ctx?.snapshot?.annotations);
  colorWrap.innerHTML = `
    <label class="field mt-2"><span>高亮用途</span>
      <select id="new-note-color">
        <option value="yellow"${preferred === "yellow" ? " selected" : ""}>不理解</option>
        <option value="blue"${preferred === "blue" ? " selected" : ""}>做题关键</option>
        <option value="pink"${preferred === "pink" ? " selected" : ""}>句中单词</option>
      </select>
    </label>`;
  body.append(noteField, colorWrap.firstElementChild);
  let note = "";
  let color = preferred;
  const action = await showModal({
    title: "高亮并添加笔记",
    body,
    actions: [
      { label: "取消", value: null },
      { label: "保存", value: true, primary: true, onClick: () => {
        note = editor.getValue();
        color = document.getElementById("new-note-color")?.value || "yellow";
        return true;
      } },
    ],
    onMount: () => editor.focus(),
  });
  if (!action) return;
  await addAnnotation(info, note, color);
}

async function updateAnnotation(id, values) {
  const ctx = STATE.ctx;
  if (values.color === "none" && !String(values.note || "").trim()) return deleteAnnotation(id);
  try {
    const result = await api.put(`/api/attempts/${ctx.attemptId}/annotations`, {
      operations: [{ op: "update", id, note: values.note || "", color: values.color || "yellow" }],
    });
    ctx.snapshot.annotations = result.items;
    applyAllHighlights();
    updateHighlightCounts();
    renderNotesDrawerList();
    toast(values.color === "none" ? "已取消高亮，保留笔记" : "笔记已保存", "ok");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function deleteAnnotation(id) {
  const ctx = STATE.ctx;
  try {
    const result = await api.put(`/api/attempts/${ctx.attemptId}/annotations`, {
      operations: [{ op: "delete", id }],
    });
    ctx.snapshot.annotations = result.items;
    applyAllHighlights();
    updateHighlightCounts();
    renderNotesDrawerList();
    toast("已删除高亮", "ok");
  } catch (err) {
    toast(err.message, "error");
  }
}

function startSplitDrag(event, wrapId, cssVar, storageKey) {
  event.preventDefault();
  const wrap = document.getElementById(wrapId);
  if (!wrap) return;
  let lastPct = null;
  const move = (moveEvent) => {
    const rect = wrap.getBoundingClientRect();
    const pct = Math.max(28, Math.min(72, ((moveEvent.clientX - rect.left) / rect.width) * 100));
    lastPct = pct;
    wrap.style.setProperty(cssVar, `${pct}%`);
  };
  const up = () => {
    document.removeEventListener("mousemove", move);
    document.removeEventListener("mouseup", up);
    if (lastPct !== null) localStorage.setItem(storageKey, String(lastPct));
  };
  document.addEventListener("mousemove", move);
  document.addEventListener("mouseup", up);
}

// ---------------------------------------------------------------- writing

function renderWritingBody() {
  const ctx = STATE.ctx;
  const body = document.getElementById("exam-body");
  if (!body) return;
  const tasks = ctx.paper.writing?.tasks || [];
  const task = tasks.find((t) => t.id === ctx.viewPartId) || tasks[0];
  if (!task) return;
  const taskIndex = tasks.indexOf(task);
  const minWords = Number(task.minWords || 150);
  const essay = ctx.snapshot.essays?.[task.id]?.text || "";
  const prompt = (task.blocks || []).map((block) => renderBlock(block, {
    answers: ctx.snapshot.answers,
    items: ctx.items.items,
    versionId: ctx.snapshot.versionId,
    disabled: true,
  })).join("");
  const initialWidth = Number(localStorage.getItem("writing-left") || 44);
  const showSpellToggle = !ctx.review && ctx.snapshot.mode === "practice";
  body.innerHTML = `<div class="writing-wrap" id="writing-wrap" style="--writing-left:${Math.max(28, Math.min(72, initialWidth))}%">
    <section class="writing-prompt">
      <div class="eyebrow">写作</div>
      <h2 class="prompt-text">任务 ${taskIndex + 1}</h2>
      <div class="small muted">建议至少 ${minWords} 词 · ${taskIndex === 0 && minWords < 250 ? "建议用时 20 分钟" : "建议用时 40 分钟"}</div>
      <div class="mt-2">${prompt}</div>
    </section>
    <div class="splitter" id="writing-splitter" role="separator" aria-orientation="vertical" title="拖动调整左右栏宽度"></div>
    <section class="writing-editor">
      <div class="editor-head">
        <div class="row" style="gap:12px">
          <strong>作答区</strong>
          ${showSpellToggle ? `<label class="check tiny"><input type="checkbox" id="writing-spellcheck" ${ctx.writingSpellcheck ? "checked" : ""}> 拼写检查</label>` : ""}
        </div>
        <div class="row" style="gap:10px">
          <div class="word-progress" title="最低词数进度"><div class="word-progress-bar" id="word-progress-bar" style="width:0%"></div></div>
          <span class="word-count" id="word-count">0 / ${minWords} 词</span>
        </div>
      </div>
      <textarea id="essay-text" spellcheck="${showSpellToggle && ctx.writingSpellcheck ? "true" : "false"}" autocomplete="off" placeholder="在这里输入你的英文作文…" ${ctx.review ? "disabled" : ""}>${esc(essay)}</textarea>
    </section>
  </div>`;
  applyAllHighlights();
  bindQuestionSelection(document.querySelector(".writing-prompt"), ctx);
  document.getElementById("writing-splitter")?.addEventListener("mousedown", (e) => startSplitDrag(e, "writing-wrap", "--writing-left", "writing-left"));

  const textarea = document.getElementById("essay-text");
  if (showSpellToggle) {
    document.getElementById("writing-spellcheck")?.addEventListener("change", (event) => {
      const enabled = Boolean(event.target.checked);
      ctx.writingSpellcheck = enabled;
      if (textarea) textarea.spellcheck = enabled;
    });
  }
  const counter = document.getElementById("word-count");
  const bar = document.getElementById("word-progress-bar");
  const syncWordUi = (words) => {
    const pct = Math.min(100, Math.round((words / minWords) * 100));
    if (counter) {
      counter.textContent = `${words} / ${minWords} 词`;
      counter.classList.toggle("low", words < minWords);
    }
    if (bar) {
      bar.style.width = `${pct}%`;
      bar.classList.toggle("done", words >= minWords);
    }
    const tabBadge = document.getElementById(`writing-tab-words-${task.id}`);
    if (tabBadge) tabBadge.textContent = `${words}w`;
  };
  if (ctx.review) {
    syncWordUi(countWords(essay));
    return;
  }
  const update = () => {
    const text = textarea.value;
    const words = countWords(text);
    syncWordUi(words);
    ctx.snapshot.essays = { ...(ctx.snapshot.essays || {}), [task.id]: { text, wordCount: words } };
    STATE.saveQueue?.queue({ essays: { [task.id]: { text } } });
  };
  textarea.addEventListener("input", update);
  syncWordUi(countWords(essay));
  textarea.focus({ preventScroll: true });
}

// ---------------------------------------------------------------- submit / pause

function buildDraft() {
  const ctx = STATE.ctx;
  if (!ctx) return {};
  const answers = {};
  const marks = {};
  const essays = {};
  for (const item of currentSectionItems()) {
    if (ctx.snapshot.answers?.[item.id]) answers[item.id] = ctx.snapshot.answers[item.id];
    if (ctx.snapshot.marks?.[item.id] !== undefined) marks[item.id] = Boolean(ctx.snapshot.marks[item.id]);
  }
  if (ctx.section === "writing") {
    for (const task of ctx.paper.writing?.tasks || []) {
      if (ctx.snapshot.essays?.[task.id]) essays[task.id] = { text: ctx.snapshot.essays[task.id].text || "" };
    }
  }
  return { answers, essays, marks };
}

async function submitExam(auto = false) {
  const ctx = STATE.ctx;
  if (!ctx || ctx.submitting) return;
  if (!auto) {
    const isWriting = ctx.section === "writing";
    const title = isWriting ? "确认结束考试并交卷？" : `确认提交 ${sectionLabel(ctx.section)}？`;
    let bodyHtml = "";
    if (isWriting) {
      const tasks = ctx.paper.writing?.tasks || [];
      const selected = new Set(ctx.snapshot.selection?.taskIds || []);
      const activeTasks = tasks.filter((t) => !selected.size || selected.has(t.id));
      const rows = activeTasks.map((t) => {
        const idx = tasks.indexOf(t) + 1;
        const wc = countWords(ctx.snapshot.essays?.[t.id]?.text || "");
        const minW = Number(t.minWords || 150);
        return `<li>任务 ${idx}：<strong>${wc}</strong> / ${minW} 词 ${wc < minW ? '<span class="badge warn">低于建议字数</span>' : '<span class="badge ok">已达标</span>'}</li>`;
      }).join("");
      bodyHtml = `<p>提交后写作模块将锁定，整场考试结束。写作不自动评分。</p><ul>${rows}</ul>`;
    } else {
      const nums = currentSectionNumbers();
      const unansweredNums = nums.filter((e) => !isAnswered(e.itemId)).map((e) => e.number);
      const flaggedNums = nums.filter((e) => ctx.snapshot.marks?.[e.itemId]).map((e) => e.number);
      bodyHtml = `<p>${unansweredNums.length ? `当前还有 <strong>${unansweredNums.length}</strong> 个题号未作答；` : "全部题号均已填写；"}提交后将无法返回修改。</p>`;
      if (unansweredNums.length) {
        bodyHtml += `<div class="mt-1"><span class="small muted">未答题号（点击跳转）：</span><div class="submit-chip-list">${unansweredNums.map((n) => `<button type="button" class="submit-chip" data-jump-q="${n}">Q${n}</button>`).join("")}</div></div>`;
      }
      if (flaggedNums.length) {
        bodyHtml += `<div class="mt-2"><span class="small muted">已标旗题号（点击跳转）：</span><div class="submit-chip-list">${flaggedNums.map((n) => `<button type="button" class="submit-chip flagged" data-jump-q="${n}">Q${n}</button>`).join("")}</div></div>`;
      }
    }
    const confirmed = await showModal({
      title,
      body: bodyHtml,
      actions: [
        { label: "返回检查", value: false },
        { label: isWriting ? "确认交卷" : "确认提交", value: true, primary: true },
      ],
      onMount: (modal, close) => {
        modal.querySelectorAll("[data-jump-q]").forEach((chip) => {
          chip.addEventListener("click", () => {
            const num = Number(chip.dataset.jumpQ);
            close(false);
            jumpToNumber(num);
          });
        });
      },
    });
    if (!confirmed) return;
  }
  ctx.submitting = true;
  const submitBtn = document.getElementById("submit-btn");
  if (submitBtn) submitBtn.disabled = true;
  try {
    const ok = await STATE.saveQueue?.flush();
    if (!ok) toast("最后一次自动保存未完成，本次提交将直接携带屏幕上的当前答案。", "error");
    const partTimings = currentSectionPartTimings();
    const submitBody = { section: ctx.section, finalDraft: buildDraft() };
    if (partTimings) submitBody.partTimings = partTimings;
    const result = await api.post(`/api/attempts/${ctx.attemptId}/submit`, submitBody);
    await afterSubmit(result);
  } catch (err) {
    ctx.submitting = false;
    if (submitBtn) submitBtn.disabled = false;
    toast(err.message, "error");
  }
}

async function afterSubmit(result) {
  const ctx = STATE.ctx;
  if (!ctx) return;
  const attemptId = ctx.attemptId;
  clearInterval(STATE.ticker);
  clearInterval(STATE.heartbeat);
  clearInterval(STATE.checkTimer);
  STATE.audio?.pause();
  if (result.completed) {
    destroyExam();
    navigate(`#/report/${attemptId}`);
    return;
  }
  const snapshot = result.snapshot || await api.get(`/api/attempts/${attemptId}`);
  ctx.submitting = false;
  ctx.expired = false;
  ctx.snapshot = snapshot;
  ctx.section = snapshot.currentSection;
  ctx.viewPartId = null;
  ctx.currentItemId = null;
  ctx.currentNumber = null;
  ctx.checkSegmentId = null;
  ctx.activePartTiming = null;
  ctx.partTimings = initPartTimings(snapshot.partTimings);
  STATE.pageAttempt = attemptId;
  STATE.audioSegmentId = null;
  if (snapshot.currentSection) toast(`已进入 ${sectionLabel(snapshot.currentSection)} 模块`, "ok");
  renderCurrentSection({ restartClock: true });
}

async function saveAndExit() {
  const ctx = STATE.ctx;
  if (!ctx || ctx.submitting) return;
  const ok = await showModal({
    title: "保存并退出？",
    body: `<p>当前所有作答会自动保存，考试将标记为中断，之后可从首页「未完成考试」继续。${ctx.snapshot.mode === "full" ? "全真模拟中断后会在报告中标记为“中断后恢复”。" : ""}</p>`,
    actions: [{ label: "取消", value: false }, { label: "保存并退出", value: true, primary: true }],
  });
  if (!ok) return;
  clearInterval(STATE.ticker);
  clearInterval(STATE.heartbeat);
  ctx.submitting = true;
  try {
    await STATE.saveQueue?.flush();
    const interruptBody = { finalDraft: buildDraft() };
    const partTimings = currentSectionPartTimings();
    if (partTimings) interruptBody.partTimings = partTimings;
    ctx.activePartTiming = null;
    await api.post(`/api/attempts/${ctx.attemptId}/interrupt`, interruptBody);
    destroyExam();
    toast("已保存并退出。", "ok");
    navigate("#/");
  } catch (err) {
    ctx.submitting = false;
    toast(err.message, "error");
    startClock();
  }
}

async function pausePractice() {
  const ctx = STATE.ctx;
  if (!ctx || (ctx.snapshot.mode !== "practice" && ctx.section !== "listening")) return;
  const wasPlaying = Boolean(STATE.audio && !STATE.audio.paused);
  STATE.audio?.pause();
  const payload = ctx.section === "listening"
    ? { segmentId: ctx.snapshot.segmentId, positionMs: listeningPositionMs() }
    : {};
  const partTimings = currentSectionPartTimings();
  if (partTimings) payload.partTimings = partTimings;
  ctx.activePartTiming = null;
  try {
    await STATE.saveQueue?.flush();
    const snapshot = await api.post(`/api/attempts/${ctx.attemptId}/pause`, payload);
    pauseCheckClock();
    clearInterval(STATE.ticker);
    clearInterval(STATE.heartbeat);
    ctx.snapshot = snapshot;
    showPauseModal(wasPlaying);
  } catch (err) {
    if (wasPlaying) STATE.audio?.play().catch(() => {});
    toast(err.message, "error");
  }
}

function showPauseModal(wasPlaying = false) {
  const isFull = STATE.ctx?.snapshot.mode === "full";
  showModal({
    title: isFull ? "听力已暂停" : "练习已暂停",
    body: `<p>计时与音频已暂停，暂停期间不计入答题时间。</p>`,
    actions: [{ label: isFull ? "继续考试" : "继续练习", value: true, primary: true }],
    dismissible: false,
  }).then(async (resumed) => {
    if (!resumed || !STATE.ctx) return;
    try {
      const snapshot = await api.post(`/api/attempts/${STATE.ctx.attemptId}/resume`);
      if (!STATE.ctx) return;
      resumeCheckClock();
      STATE.ctx.snapshot = snapshot;
      renderCurrentSection({ restartClock: true });
      if (STATE.ctx.section === "listening" && wasPlaying && currentSegment()?.kind === "audio" && STATE.audio) {
        STATE.audio.play().catch(() => {});
      } else {
        STATE.audio?.pause();
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

function showInterrupted() {
  const ctx = STATE.ctx;
  if (!ctx) return;
  showModal({
    title: "考试已中断",
    body: `<p>超过 10 秒未收到心跳，为防止离开页面继续计时，系统已自动暂停本场考试。</p><p class="small muted">已作答内容完整保留，点击下方按钮即可恢复计时。</p>`,
    actions: [{ label: "恢复考试", value: true, primary: true }],
    dismissible: false,
  }).then(async (resumed) => {
    if (!resumed || !STATE.ctx) return;
    try {
      const snapshot = await api.post(`/api/attempts/${STATE.ctx.attemptId}/resume`);
      STATE.audio?.pause();
      destroyExam();
      STATE.pageAttempt = snapshot.attemptId;
      enter(snapshot);
    } catch (err) {
      toast(err.message, "error");
    }
  });
}

// ---------------------------------------------------------------- global & shortcuts

function bindStrikethrough(container, ctx) {
  if (!container || !ctx?.struckKeys) return;
  const keyFor = (target) => {
    const opt = target.closest?.(".option");
    if (opt) {
      const input = opt.querySelector("[data-item-id]");
      const itemId = input?.dataset.itemId;
      const optId = opt.dataset.option;
      if (itemId && optId) return { el: opt, key: `option:${itemId}:${optId}` };
    }
    const bankItem = target.closest?.(".matching-bank > div");
    if (bankItem) {
      const groupId = bankItem.closest(".question-group")?.dataset.groupId || "";
      const span = bankItem.querySelector("[data-block-id]");
      const key = span?.dataset.blockId || `${groupId}:${bankItem.textContent.trim()}`;
      return { el: bankItem, key: `bank:${key}` };
    }
    return null;
  };
  container.querySelectorAll(".option").forEach((el) => {
    const info = keyFor(el);
    if (info && ctx.struckKeys.has(info.key)) el.classList.add("struck");
  });
  container.querySelectorAll(".matching-bank > div").forEach((el) => {
    const info = keyFor(el);
    if (info && ctx.struckKeys.has(info.key)) el.classList.add("struck");
  });
  container.addEventListener("contextmenu", (event) => {
    const info = keyFor(event.target);
    if (!info) return;
    const selection = window.getSelection();
    if (selection && !selection.isCollapsed) return;
    event.preventDefault();
    if (ctx.struckKeys.has(info.key)) {
      ctx.struckKeys.delete(info.key);
      info.el.classList.remove("struck");
    } else {
      ctx.struckKeys.add(info.key);
      info.el.classList.add("struck");
    }
  });
}

function bindQuestionFocus(root) {
  root.addEventListener("focusin", (event) => {
    const item = event.target.closest?.(".q-item") || event.target.closest?.("[data-item-id]");
    if (!item) return;
    const ctx = STATE.ctx;
    if (!ctx) return;
    const itemId = item.dataset.itemId;
    if (!itemId) return;
    ctx.currentItemId = itemId;
    ctx.currentNumber = Number(item.dataset.number?.split("–")[0])
      || ctx.items.items.get(itemId)?.numbers?.[0]
      || null;
    updateNav();
  });
}

function bindShortcuts(reviewMode = false) {
  if (STATE.keyDown) window.removeEventListener("keydown", STATE.keyDown);
  STATE.keyDown = (event) => {
    const ctx = STATE.ctx;
    if (!ctx) return;
    if (event.key === "Escape" && ctx.drawerOpen && !document.querySelector(".modal-backdrop")) {
      event.preventDefault();
      toggleNotesDrawer(false);
      return;
    }
    if (!event.altKey || event.ctrlKey || event.metaKey) return;
    if (document.querySelector(".modal-backdrop")) return;
    if (!reviewMode && ctx.section === "listening" && STATE.audio && !ctx.checkSegmentId) {
      if (event.code === "Space") {
        event.preventDefault();
        if (STATE.audio.paused) STATE.audio.play().catch(() => toast("音频播放失败，请检查文件或音量。", "error"));
        else STATE.audio.pause();
        return;
      }
      if (ctx.snapshot.mode === "practice" && event.key === "[") {
        event.preventDefault();
        STATE.audio.skip(-5000);
        return;
      }
      if (ctx.snapshot.mode === "practice" && event.key === "]") {
        event.preventDefault();
        STATE.audio.skip(5000);
        return;
      }
    }
    const key = event.key.toLowerCase();
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      stepQuestion(-1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      stepQuestion(1);
    } else if (key === "f" && !reviewMode && ctx.section !== "writing") {
      event.preventDefault();
      toggleFlag();
    } else if (key === "n") {
      event.preventDefault();
      toggleNotesDrawer();
    } else if (key === "h") {
      const { error, info } = selectedBlockInfo();
      if (error) {
        toast(error, "error");
      } else if (info) {
        event.preventDefault();
        hideSelectionMenu();
        void addAnnotation(info, "", preferredHighlightColor(info, STATE.ctx?.snapshot?.annotations));
      }
    }
  };
  window.addEventListener("keydown", STATE.keyDown);
}

function bindGlobal() {
  bindShortcuts(false);
  STATE.beforeUnload = (event) => {
    if (!STATE.ctx || STATE.ctx.submitting) return;
    event.preventDefault();
    event.returnValue = "";
  };
  STATE.pageHide = () => {
    if (!STATE.ctx || STATE.ctx.submitting) return;
    try {
      const payload = buildDraft();
      const hasData = Object.keys(payload.answers || {}).length
        || Object.keys(payload.essays || {}).length
        || Object.keys(payload.marks || {}).length;
      if (!hasData) return;
      fetch(`/api/attempts/${STATE.ctx.attemptId}/draft`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        keepalive: true,
      }).catch(() => {});
    } catch {
      // Best-effort only.
    }
  };
  STATE.visibility = () => {
    if (document.hidden && STATE.ctx) STATE.saveQueue?.flush();
  };
  window.addEventListener("beforeunload", STATE.beforeUnload);
  window.addEventListener("pagehide", STATE.pageHide);
  document.addEventListener("visibilitychange", STATE.visibility);
}

function destroyExam() {
  if (STATE.destroyed) return;
  STATE.destroyed = true;
  if (STATE.ctx?.review) saveReviewProgress({ keepalive: true });
  STATE.reviewScrollCleanup?.();
  STATE.reviewScrollCleanup = null;
  clearInterval(STATE.ticker);
  clearInterval(STATE.heartbeat);
  clearInterval(STATE.checkTimer);
  STATE.ticker = null;
  STATE.heartbeat = null;
  STATE.checkTimer = null;
  STATE.saveQueue?.destroy();
  STATE.audio?.destroy();
  STATE.audio = null;
  STATE.audioSegmentId = null;
  STATE.miniPlayer?.destroy();
  STATE.miniPlayer = null;
  STATE.notePreviewCleanup?.();
  STATE.notePreviewCleanup = null;
  closeVocabCard();
  STATE.ctx = null;
  STATE.saveQueue = null;
  STATE.submitting = false;
  hideSelectionMenu();
  if (STATE.beforeUnload) window.removeEventListener("beforeunload", STATE.beforeUnload);
  if (STATE.pageHide) window.removeEventListener("pagehide", STATE.pageHide);
  if (STATE.visibility) document.removeEventListener("visibilitychange", STATE.visibility);
  if (STATE.keyDown) window.removeEventListener("keydown", STATE.keyDown);
  if (STATE.fullscreenChange) document.removeEventListener("fullscreenchange", STATE.fullscreenChange);
  STATE.beforeUnload = null;
  STATE.pageHide = null;
  STATE.visibility = null;
  STATE.keyDown = null;
  STATE.fullscreenChange = null;
  STATE.pageAttempt = null;
  clearPageController(STATE.pageController);
  STATE.pageController = null;
  state.examAttemptId = null;
  state.examLeave = null;
  state.examCleanup = null;
}

async function leaveExamForNavigation() {
  const ctx = STATE.ctx;
  if (!ctx) return true;
  const ok = await showModal({
    title: "离开当前考试？",
    body: `<p>考试正在进行中。「保存、中断并离开」会将当前作答存盘并暂停计时，之后可从首页未完成列表继续。</p>
      <p class="small muted">若不保存直接离开，未落盘的最后几秒输入可能丢失。</p>`,
    actions: [
      { label: "留在考试页面", value: false },
      { label: "保存、中断并离开", value: true, primary: true },
    ],
  });
  if (!ok) return false;
  clearInterval(STATE.ticker);
  clearInterval(STATE.heartbeat);
  ctx.submitting = true;
  try {
    await STATE.saveQueue?.flush();
    const interruptBody = { finalDraft: buildDraft() };
    const partTimings = currentSectionPartTimings();
    if (partTimings) interruptBody.partTimings = partTimings;
    ctx.activePartTiming = null;
    await api.post(`/api/attempts/${ctx.attemptId}/interrupt`, interruptBody);
    destroyExam();
    toast("已保存并中断，可从首页继续。", "ok");
    return true;
  } catch (err) {
    ctx.submitting = false;
    toast(err.message, "error");
    startClock();
    return false;
  }
}
