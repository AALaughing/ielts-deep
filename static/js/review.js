import { api } from "./api.js";
import { applyHighlights, blockText } from "./highlights.js";
import { renderBlock } from "./questions.js";
import { closeVocabCard, extractSentenceAround, openVocabCard } from "./vocab_review.js";
import {
  $, confirmDialog, countWords, esc, fmtClock, fmtDate, isRouteCurrent, mediaUrl, mount, navigate,
  registerPageController, sectionLabelZh, shell, showModal, state, toast,
} from "./ui.js";

let current = null;
let activeSection = null;
let activeAttemptId = null;
let onlyWrong = false;

export class EvidenceMiniPlayer {
  constructor(mountRoot, versionId, { persistent = false } = {}) {
    this.mountRoot = mountRoot;
    this.versionId = versionId;
    this.persistent = persistent;
    this.audio = new Audio();
    this.audio.volume = state.settings.volume ?? 0.8;
    this.rate = 1.0;
    this.startSec = 0;
    this.endSec = 0;
    this.el = null;
    this.labelText = "";
    this.bound = false;
    this.assetId = null;
    this.onTick = null;
    this._pendingMeta = null;
    this._stopRaf = null;
    this._stopTimer = null;
    this.audio.addEventListener("timeupdate", () => this._onTimeUpdate());
    this.audio.addEventListener("loadedmetadata", () => this._onTimeUpdate());
    this.audio.addEventListener("seeked", () => this._emitTick());
    this.audio.addEventListener("play", () => {
      this._syncPlayButton();
      this._armStopWatch();
    });
    this.audio.addEventListener("pause", () => {
      this._syncPlayButton();
      this._clearStopWatch();
    });
  }

  _clearStopWatch() {
    if (this._stopRaf !== null) {
      cancelAnimationFrame(this._stopRaf);
      this._stopRaf = null;
    }
    if (this._stopTimer !== null) {
      clearTimeout(this._stopTimer);
      this._stopTimer = null;
    }
  }

  _checkClipEnd() {
    if (!this.endSec) return false;
    const stopAt = Math.max(this.startSec + 0.05, this.endSec - 0.03);
    if ((this.audio.currentTime || 0) < stopAt) return false;
    const clipEnd = this.endSec;
    this.endSec = 0;
    this._clearStopWatch();
    this.audio.pause();
    const highlightMs = Math.max(this.startSec, clipEnd - 0.001) * 1000;
    if (typeof this.onTick === "function" && this.assetId) {
      try { this.onTick({ assetId: this.assetId, ms: highlightMs }); } catch { /* ignore */ }
    }
    this._syncUiProgress();
    return true;
  }

  _armStopWatch() {
    this._clearStopWatch();
    if (!this.endSec || this.audio.paused) return;
    const stopAt = Math.max(this.startSec + 0.05, this.endSec - 0.03);
    const rate = Math.max(0.25, Number(this.audio.playbackRate || this.rate || 1));
    const remainingMs = Math.max(0, ((stopAt - (this.audio.currentTime || 0)) / rate) * 1000);
    this._stopTimer = window.setTimeout(() => {
      this._checkClipEnd();
    }, remainingMs);
    const tick = () => {
      if (!this.endSec || this.audio.paused) {
        this._stopRaf = null;
        return;
      }
      if (!this._checkClipEnd()) {
        this._stopRaf = requestAnimationFrame(tick);
      }
    };
    this._stopRaf = requestAnimationFrame(tick);
  }

  _emitTick(overrideSec = null) {
    if (this._pendingMeta) return;
    if (typeof this.onTick === "function" && this.assetId) {
      const sec = overrideSec !== null ? overrideSec : (this.audio.currentTime || 0);
      try { this.onTick({ assetId: this.assetId, ms: sec * 1000 }); } catch { /* ignore */ }
    }
  }

  skip(seconds) {
    const dur = Number.isFinite(this.audio.duration) ? this.audio.duration : Infinity;
    const target = Math.max(0, Math.min(dur, (this.audio.currentTime || 0) + seconds));
    this._freeIfOutside(target);
    this.audio.currentTime = target;
    this._onTimeUpdate();
  }

  _freeIfOutside(target) {
    // Moving outside the current clip switches to free playback (keeps playing past the sentence).
    if (this.endSec && (target < this.startSec - 0.05 || target >= this.endSec)) {
      this.endSec = 0;
      this._clearStopWatch();
    }
  }

  prepare({ assetId, startMs = 0, label = "Part 1" }) {
    this.play({ assetId, startMs, endMs: 0, label, autoplay: false });
  }

  play({ assetId, startMs = 0, endMs = 0, label = "听力证据", autoplay = true }) {
    if (!assetId) return;
    this._clearStopWatch();
    this.assetId = assetId;
    const start = Math.max(0, Number(startMs || 0) / 1000);
    const rawEnd = Number(endMs || 0) / 1000;
    this.startSec = start;
    this.endSec = rawEnd > start ? rawEnd : 0;
    this.labelText = label;
    this._ensureUi();
    this._updateHeader();

    if (this._pendingMeta) {
      this.audio.removeEventListener("loadedmetadata", this._pendingMeta);
      this._pendingMeta = null;
    }

    const src = mediaUrl(this.versionId, assetId);
    const seekAndPlay = () => {
      this._pendingMeta = null;
      const targetSec = Math.max(0, this.startSec);
      try {
        this.audio.currentTime = targetSec;
      } catch {
        // Ignore before metadata ready.
      }
      this.audio.playbackRate = this.rate;
      this._emitTick(targetSec);
      this._syncUiProgress(targetSec);
      if (autoplay) {
        this.audio.play().catch(() => toast("音频播放失败，请检查文件。", "error"));
      }
    };
    this.audio.pause();
    if (!this.audio.src || !this.audio.src.endsWith(src)) {
      this.audio.src = src;
      this._pendingMeta = seekAndPlay;
      this.audio.addEventListener("loadedmetadata", seekAndPlay, { once: true });
      this.audio.load();
    } else if (this.audio.readyState >= 1) {
      seekAndPlay();
    } else {
      this._pendingMeta = seekAndPlay;
      this.audio.addEventListener("loadedmetadata", seekAndPlay, { once: true });
    }
  }

  _ensureUi() {
    if (this.el?.isConnected) return;
    const box = document.createElement("div");
    box.className = "mini-player";
    box.innerHTML = `
      <button type="button" class="play-btn" data-mp-toggle aria-label="播放或暂停">▶</button>
      <span class="mini-player-label" data-mp-label></span>
      <button type="button" class="btn small" data-mp-back title="后退 3 秒">-3s</button>
      <input type="range" data-mp-seek min="0" max="100" value="0" step="0.1" aria-label="音频进度">
      <button type="button" class="btn small" data-mp-fwd title="前进 3 秒">+3s</button>
      <span class="audio-time" data-mp-time>00:00 / --:--</span>
      <select class="audio-speed" data-mp-rate aria-label="倍速">
        <option value="0.75">0.75x</option>
        <option value="1" selected>1.0x</option>
        <option value="1.25">1.25x</option>
      </select>
      ${this.persistent ? "" : `<button type="button" class="btn small" data-mp-close aria-label="关闭播放器">✕</button>`}`;
    (this.mountRoot || document.body).append(box);
    this.el = box;

    box.querySelector("[data-mp-toggle]")?.addEventListener("click", () => {
      if (this.audio.paused) {
        // Bottom-bar Play always enters continuous playback until the end of the audio.
        this.endSec = 0;
        this.audio.playbackRate = this.rate;
        if (Number.isFinite(this.audio.duration) && this.audio.currentTime >= this.audio.duration - 0.05) {
          this.audio.currentTime = 0;
        }
        this.audio.play().catch(() => {});
      } else {
        this.audio.pause();
      }
    });
    box.querySelector("[data-mp-seek]")?.addEventListener("input", (e) => {
      const target = Number(e.target.value) || 0;
      this._freeIfOutside(target);
      this.audio.currentTime = target;
    });
    box.querySelector("[data-mp-back]")?.addEventListener("click", () => this.skip(-3));
    box.querySelector("[data-mp-fwd]")?.addEventListener("click", () => this.skip(3));
    const rateSelect = box.querySelector("[data-mp-rate]");
    if (rateSelect) {
      rateSelect.value = String(this.rate);
      rateSelect.addEventListener("change", () => {
        this.rate = Number(rateSelect.value) || 1.0;
        this.audio.playbackRate = this.rate;
        this._armStopWatch();
      });
    }
    box.querySelector("[data-mp-close]")?.addEventListener("click", () => this.destroy());
  }

  _updateHeader() {
    if (!this.el) return;
    const label = this.el.querySelector("[data-mp-label]");
    if (label) {
      label.textContent = this.labelText;
      label.title = this.labelText;
    }
  }

  _syncPlayButton() {
    const btn = this.el?.querySelector("[data-mp-toggle]");
    if (btn) btn.textContent = this.audio.paused ? "▶" : "❚❚";
  }

  _onTimeUpdate() {
    if (this._pendingMeta) return;
    if (this._checkClipEnd()) return;
    this._emitTick();
    this._syncUiProgress();
  }

  _syncUiProgress(overrideSec = null) {
    if (!this.el) return;
    const seek = this.el.querySelector("[data-mp-seek]");
    const time = this.el.querySelector("[data-mp-time]");
    const cur = overrideSec !== null ? overrideSec : (this.audio.currentTime || 0);
    const dur = Number.isFinite(this.audio.duration) ? this.audio.duration : (this.endSec || 0);
    if (seek) {
      seek.max = String(dur || 100);
      if (!seek.matches(":active")) seek.value = String(cur);
    }
    if (time) {
      const totalStr = dur > 0 ? fmtClock(dur * 1000, { ceil: false }) : "--:--";
      time.textContent = `${fmtClock(cur * 1000, { ceil: false })} / ${totalStr}`;
    }
  }

  destroy() {
    this._clearStopWatch();
    try {
      this.audio.pause();
      this.audio.removeAttribute("src");
      this.audio.load();
    } catch {
      // Ignore cleanup errors.
    }
    this.el?.remove();
    this.el = null;
    if (typeof this.onTick === "function") {
      try { this.onTick({ assetId: null, ms: 0 }); } catch { /* ignore */ }
    }
  }
}

let activePlayer = null;

function stopEvidenceAudio() {
  activePlayer?.destroy();
  activePlayer = null;
}

export async function reportView(attemptId, seq = state.routeSeq) {
  stopEvidenceAudio();
  const report = await api.get(`/api/attempts/${attemptId}/report`);
  if (!isRouteCurrent(seq)) return;
  registerPageController({ id: "report", destroy: stopEvidenceAudio });
  current = report;
  const attempt = report.attempt;
  const paper = report.paper;
  const sections = attempt.sections || Object.keys(report.results || {});
  if (activeAttemptId !== attemptId) {
    activeAttemptId = attemptId;
    activeSection = null;
    onlyWrong = false;
  }
  if (!activeSection || !sections.includes(activeSection)) activeSection = sections[0];
  const scoreCards = ["listening", "reading", "writing"].map((section) => {
    if (!sections.includes(section)) return "";
    const result = report.results?.[section];
    if (!result) return "";
    if (section === "writing") {
      return `<div class="score-card"><div class="label">写作</div><div class="value" style="font-size:24px">未批改</div><div class="small muted">保留原稿、词数与修改稿，不自动打分。</div></div>`;
    }
    return `<div class="score-card"><div class="label">${section === "listening" ? "听力" : "阅读"}</div><div class="value">${result.rawScore}<small> / ${result.maxScore}</small></div><div class="small muted">客观题原始分</div></div>`;
  }).join("");
  const objectiveSections = sections.filter((section) => section !== "writing");
  const wrongCount = Object.values(report.reviewItems || {}).filter((item) => item.reason !== "correct").length;
  const canRedo = attempt.mode === "practice" && objectiveSections.length > 0;
  const content = `
    <div class="page-head">
      <div>
        <h1>${esc(paper.title)}</h1>
        <div class="sub">${attempt.mode === "full" ? "全真模拟" : "单项练习"} · ${fmtDate(attempt.finishedAt)} · ${attempt.interrupted ? "中断后恢复" : "正常完成"}</div>
      </div>
      <div class="row">
        <a class="btn primary" href="#/review/${attempt.id}">精读复盘</a>
        ${canRedo && wrongCount ? `<label class="check small" title="取消勾选则不限时精做错题"><input type="checkbox" id="report-retry-timed" ${attempt.timed ? "checked" : ""}> 计时</label><button class="btn" id="retry-wrong">重做错题（${wrongCount}）</button>` : ""}
        <div class="report-more-wrap">
          <button type="button" class="btn" id="report-more-btn" aria-expanded="false" aria-controls="report-more-menu">更多</button>
          <div class="report-more-menu" id="report-more-menu" hidden>
            ${report.highlightCount ? `<button type="button" class="btn" id="export-highlights">导出高亮（${report.highlightCount}）</button>` : ""}
            ${canRedo ? `<button type="button" class="btn" id="redo-set">重做本套</button>` : ""}
            <button type="button" class="btn danger" id="delete-attempt">删除记录</button>
          </div>
        </div>
      </div>
    </div>
    <div class="score-cards">${scoreCards}</div>
    ${attempt.interrupted ? `<div class="notice warn mb-2">本场记录包含中断恢复；成绩仍是已提交内容的原始分。</div>` : ""}
    ${report.snapshotMeta && !report.snapshotMeta.hasSnapshot && report.snapshotMeta.notice ? `<div class="notice warn mb-2">${esc(report.snapshotMeta.notice)}</div>` : ""}
    <div class="notice mb-2">本报告不自动给写作打分，也不合并口语成绩。点击「精读复盘」可在原卷中定位原文证据并听原句。</div>
    <div class="row-between mb-2">
      <div class="report-tabs" id="report-tabs">${sections.map((section) => `<button class="tab ${section === activeSection ? "active" : ""}" data-section="${section}">${sectionLabelZh(section)}</button>`).join("")}</div>
      ${objectiveSections.length ? `<button class="btn small" id="only-wrong">只看错题</button>` : ""}
    </div>
    <div id="report-body"></div>`;
  mount(shell("history", content));
  $$("#report-tabs [data-section]").forEach((button) => button.addEventListener("click", () => {
    activeSection = button.dataset.section;
    $$("#report-tabs [data-section]").forEach((node) => node.classList.toggle("active", node === button));
    renderSection(button.dataset.section);
  }));
  renderSection(activeSection);
  document.getElementById("only-wrong")?.addEventListener("click", () => {
    onlyWrong = !onlyWrong;
    renderSection(activeSection);
  });
  document.getElementById("redo-set")?.addEventListener("click", redoSet);
  document.getElementById("retry-wrong")?.addEventListener("click", retryWrong);
  document.getElementById("delete-attempt")?.addEventListener("click", deleteReport);
  document.getElementById("export-highlights")?.addEventListener("click", exportHighlights);
  const moreBtn = document.getElementById("report-more-btn");
  const moreMenu = document.getElementById("report-more-menu");
  moreBtn?.addEventListener("click", (event) => {
    event.stopPropagation();
    const open = moreMenu?.hidden;
    if (moreMenu) moreMenu.hidden = !open;
    moreBtn.setAttribute("aria-expanded", String(Boolean(open)));
  });
  moreMenu?.addEventListener("click", (event) => event.stopPropagation());
  if (!window.__IELTS_REPORT_MORE_BOUND__) {
    window.__IELTS_REPORT_MORE_BOUND__ = true;
    document.addEventListener("click", () => {
      const menu = document.getElementById("report-more-menu");
      const btn = document.getElementById("report-more-btn");
      if (!menu || menu.hidden) return;
      menu.hidden = true;
      btn?.setAttribute("aria-expanded", "false");
    });
  }
}

function $$(selector, root = document) { return Array.from(root.querySelectorAll(selector)); }

function renderSection(section) {
  const root = document.getElementById("report-body");
  if (!root || !current) return;
  if (section === "writing") {
    renderWriting(root);
    return;
  }
  const allEntries = Object.values(current.reviewItems || {})
    .filter((item) => item.section === section)
    .sort((a, b) => (a.numbers?.[0] || 0) - (b.numbers?.[0] || 0));
  const wrongCount = allEntries.filter((item) => item.reason !== "correct").length;
  const entries = onlyWrong ? allEntries.filter((item) => item.reason !== "correct") : allEntries;
  let pacingHtml = "";
  if (section === "reading" && current.readingPacing?.passages?.length) {
    const pacing = current.readingPacing;
    const fmtMinSec = (sec) => {
      const s = Math.max(0, Math.round(Number(sec || 0)));
      const m = Math.floor(s / 60);
      const r = s % 60;
      return `${m}m${String(r).padStart(2, "0")}s`;
    };
    const statusLabel = {
      fast: "偏快（余量充足）",
      on_target: "节奏达标",
      slow: "偏慢（超出 20 分钟）",
      untracked: "旧记录无分篇计时",
    };
    pacingHtml = `<section class="card pacing-card mb-2">
      <div class="row-between mb-1">
        <strong>阅读配速分析（每篇建议 20 分钟）</strong>
        <span class="small muted">${pacing.totalTrackedSeconds > 0 ? `分篇累计 ${fmtMinSec(pacing.totalTrackedSeconds)}` : "新交卷记录将自动统计每篇阅读实际停留耗时"}</span>
      </div>
      <div class="pacing-grid">
        ${pacing.passages.map((p) => {
          const sec = Number(p.elapsedSeconds || 0);
          const pct = Math.min(100, Math.round((sec / 1600) * 100));
          const acc = p.maxScore ? `${p.correctCount}/${p.maxScore}` : "—";
          const perQ = p.secondsPerQuestion ? `${Math.round(p.secondsPerQuestion)}s/题` : "—";
          return `<div class="pacing-item status-${esc(p.status)}">
            <div class="pacing-head">
              <span class="pacing-title">第 ${p.passageIndex + 1} 篇${p.questionRange ? ` · ${esc(p.questionRange)}` : ""}</span>
              <span class="pacing-badge">${esc(statusLabel[p.status] || "")}</span>
            </div>
            <div class="small muted pacing-sub">${esc(p.title)}</div>
            <div class="pacing-metrics">
              <span class="mono"><b>${p.status === "untracked" ? "—" : fmtMinSec(sec)}</b></span>
              <span class="small muted">正确率 ${esc(acc)} · ${esc(perQ)}</span>
            </div>
            <div class="pacing-bar-track" title="标准线：20 分钟">
              <div class="pacing-bar-fill" style="width:${p.status === "untracked" ? 0 : Math.max(4, pct)}%"></div>
              <div class="pacing-target-line" style="left:75%"></div>
            </div>
          </div>`;
        }).join("")}
      </div>
    </section>`;
  }
  const toggle = document.getElementById("only-wrong");
  if (toggle) {
    toggle.disabled = wrongCount === 0;
    toggle.textContent = onlyWrong ? "显示全部" : "只看错题";
  }
  if (!entries.length) {
    root.innerHTML = `${pacingHtml}<div class="empty">${onlyWrong ? "本模块没有错题。" : "本模块没有可显示的客观题结果。"}</div>`;
    return;
  }
  const isDemoPaper = String(current.paper?.paperId || "").includes("demo");
  const transcriptHtml = section === "listening" && current.transcript?.length
    ? `<details class="card mt-2"><summary><strong>听力原文</strong> <span class="small muted">（${isDemoPaper ? "合成语音；" : ""}点击行内按钮可用底部播放器精听、调速或循环该句）</span></summary>
        <div class="transcript mt-2">${current.transcript.map((block) => {
          const text = blockText(block);
          const segment = (current.paper.listening?.timeline || []).find((s) => s.id === block.segmentId);
          const play = segment && block.startMs !== undefined
            ? `<button class="btn small" data-audio-segment="${esc(segment.id)}" data-audio-asset="${esc(segment.assetId)}" data-audio-start="${block.startMs}" data-audio-end="${block.endMs}" data-audio-label="${esc(text.slice(0, 32))}">▶</button>`
            : "";
          return `<div class="tr-line">${play}<span>${esc(text)}</span></div>`;
        }).join("")}</div></details>`
    : "";
  root.innerHTML = `${pacingHtml}<div class="row-between mb-2">
      <div class="small muted">${onlyWrong ? "错题" : "共"} ${entries.length} 个题组 / ${entries.reduce((sum, item) => sum + (item.numbers?.length || 0), 0)} 个题号。点击“查看原文”可定位阅读证据；听力可唤醒底部播放器跟听。</div>
      ${section === "reading" ? `<button class="btn small" id="view-passages">查看本套阅读</button>` : ""}
    </div>
    ${entries.map((item) => renderReviewItem(item, section)).join("")}${transcriptHtml}`;
  document.getElementById("view-passages")?.addEventListener("click", showPassages);
  $$("#report-body [data-evidence]").forEach((button) => button.addEventListener("click", () => showEvidence(button.dataset.evidence, Number(button.dataset.start), Number(button.dataset.end))));
  $$("#report-body [data-audio-segment]").forEach((button) => button.addEventListener("click", () => playEvidence(button)));
}

function renderReviewItem(item, section) {
  const numbers = (item.numbers || []).join("–");
  const reasonClass = item.reason === "correct" ? "ok" : item.reason === "blank" ? "warn" : "danger";
  const reasonText = {
    correct: "正确",
    wrong: "错误",
    blank: "未作答",
    word_limit: "超出字数",
    invalid: "答案无效",
  }[item.reason] || item.reason;
  const correct = displayCorrect(item.correctAnswer);
  let evidence = "";
  if (item.evidence?.length) {
    for (const ev of item.evidence) {
      const quote = quoteFromEvidence(section, ev);
      if (!quote) continue;
      evidence += `<div class="evidence"><div class="row-between"><span>原文证据：${esc(quote.blockTitle || "")}</span><button class="btn small" data-evidence="${esc(ev.blockId)}" data-start="${ev.start}" data-end="${ev.end}">查看原文</button></div><blockquote>${esc(quote.text)}</blockquote></div>`;
    }
  }
  let audio = "";
  if (item.audioEvidence?.length) {
    const segment = (current.paper.listening?.timeline || []).find((s) => s.id === item.audioEvidence[0].segmentId);
    if (segment) {
      audio = `<div class="evidence"><div class="row"><button class="btn small" data-audio-segment="${esc(segment.id)}" data-audio-asset="${esc(segment.assetId)}" data-audio-start="${item.audioEvidence[0].startMs}" data-audio-end="${item.audioEvidence[0].endMs}" data-audio-label="Q${esc(numbers)} 听力证据">▶ 播放对应片段</button><span class="small muted">支持底部播放器调速与循环精听</span></div></div>`;
    }
  }
  return `<article class="review-item">
    <div class="review-head">
      <div><span class="q">Q${esc(numbers)}</span> <span>${esc(item.prompt || "")}</span></div>
      <span class="badge ${reasonClass}">${esc(reasonText)} · ${item.score}/${item.maxScore}</span>
    </div>
    <div class="review-answer">
      <div><div class="label">你的答案</div><div class="${item.reason === "correct" ? "right" : "wrong"}">${esc(item.userDisplay || "未作答")}</div></div>
      <div><div class="label">正确答案</div><div class="right">${esc(correct)}</div></div>
    </div>
    ${(() => {
      const detail = `${item.explanation ? `<div class="explanation">${esc(item.explanation)}</div>` : ""}${evidence}${audio}`;
      if (!detail) return "";
      if (item.reason === "correct") {
        return `<details class="review-more"><summary>展开解析</summary>${detail}</details>`;
      }
      return detail;
    })()}
  </article>`;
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

function blockById(blockId) {
  for (const passage of current.paper.reading?.passages || []) {
    const block = (passage.blocks || []).find((b) => b.id === blockId);
    if (block) return { block, title: passage.title };
  }
  return null;
}

function quoteFromEvidence(section, ev) {
  const found = blockById(ev.blockId);
  if (!found || !found.block.runs) return null;
  const text = blockText(found.block);
  return { text: text.slice(ev.start, ev.end), blockTitle: found.title };
}

function showEvidence(blockId, start, end) {
  const found = blockById(blockId);
  if (!found) return;
  const text = blockText(found.block);
  const before = esc(text.slice(0, start));
  const quote = esc(text.slice(start, end));
  const after = esc(text.slice(end));
  showModal({
    title: `${found.title} · 证据定位`,
    body: `<div class="passage" style="max-height:55vh;overflow:auto"><p>${before}<mark class="hl-evidence">${quote}</mark>${after}</p></div>`,
    actions: [{ label: "关闭", value: true, primary: true }],
    wide: true,
  });
}

function playEvidence(button) {
  if (!current) return;
  if (!activePlayer) {
    activePlayer = new EvidenceMiniPlayer(document.body, current.attempt.versionId);
  }
  activePlayer.play({
    assetId: button.dataset.audioAsset,
    startMs: Number(button.dataset.audioStart),
    endMs: Number(button.dataset.audioEnd),
    label: button.dataset.audioLabel || "听力片段",
  });
}

async function showPassages() {
  const selected = new Set(current?.attempt?.selection?.passageIds || []);
  const passages = (current?.paper?.reading?.passages || []).filter((passage) => !selected.size || selected.has(passage.id));
  if (!passages.length) {
    toast("本套没有可显示的阅读原文。", "error");
    return;
  }
  const body = document.createElement("div");
  const blocksHtml = passages.map((passage) => {
    const paras = (passage.blocks || [])
      .map((block) => {
        const txt = blockText(block);
        if (!txt) return "";
        return `<div class="block" data-block-id="${esc(block.id)}"><p>${esc(txt)}</p></div>`;
      })
      .filter(Boolean)
      .join("");
    return `<section class="mb-2"><h3>${esc(passage.title)}</h3>${paras}</section>`;
  }).join("");
  body.innerHTML = `
    <div class="vocab-review-bar mb-2">
      <label class="vocab-toggle-label"><input type="checkbox" id="modal-vocab-toggle" checked> <span>真经词汇标注</span></label>
      <label class="vocab-opt-label"><input type="checkbox" id="modal-vocab-variants"> <span>仅看变形/派生</span></label>
      <span class="vocab-legend">
        <span class="vocab-legend-item"><span class="vocab-swatch exact"></span>原型</span>
        <span class="vocab-legend-item"><span class="vocab-swatch variant"></span>变形/派生</span>
      </span>
    </div>
    <div class="passage" id="modal-passages-box" style="max-height:60vh;overflow:auto">${blocksHtml}</div>`;

  let vocabData = null;
  let masteredSet = new Set();
  const renderModalVocab = () => {
    const enabled = Boolean(body.querySelector("#modal-vocab-toggle")?.checked);
    const onlyVar = Boolean(body.querySelector("#modal-vocab-variants")?.checked);
    body.querySelectorAll("#modal-passages-box [data-block-id]").forEach((blockEl) => {
      const bid = blockEl.dataset.blockId;
      const raw = (enabled && vocabData?.hitsByBlock?.[bid]) || [];
      const hits = raw.filter((h) => (!onlyVar || h.t !== "exact") && !masteredSet.has(h.lk));
      applyHighlights(blockEl, [], [], [], [], hits);
    });
  };

  showModal({
    title: "本套阅读原文（复盘真经标注）",
    body,
    actions: [{ label: "关闭", value: true, primary: true }],
    wide: true,
    onMount: () => {
      body.querySelector("#modal-vocab-toggle")?.addEventListener("change", () => {
        closeVocabCard();
        renderModalVocab();
      });
      body.querySelector("#modal-vocab-variants")?.addEventListener("change", () => {
        closeVocabCard();
        renderModalVocab();
      });
      body.querySelector("#modal-passages-box")?.addEventListener("click", (event) => {
        const vocabTarget = event.target.closest?.(".hl-vocab");
        if (!vocabTarget) return;
        const blockEl = vocabTarget.closest?.("[data-block-id]");
        const bid = blockEl?.dataset?.blockId;
        const startOffset = Number(vocabTarget.dataset.vocabStart);
        const endOffset = Number(vocabTarget.dataset.vocabEnd);
        const hit = (vocabData?.hitsByBlock?.[bid] || []).find((h) => h.s === startOffset && h.e === endOffset) || {
          s: startOffset,
          e: endOffset,
          w: vocabTarget.textContent || "",
          k: vocabTarget.dataset.vocabKey || "",
          l: vocabTarget.dataset.vocabLemma || "",
          lk: vocabTarget.dataset.vocabLemmaKey || "",
          t: vocabTarget.dataset.vocabType || "exact",
          c: vocabTarget.dataset.vocabChange || "",
        };
        const contextSentence = extractSentenceAround(blockEl?.textContent || "", startOffset, endOffset);
        openVocabCard(vocabTarget, hit, {
          contextSentence,
          onToggleMastered: async (lemmaKey, mastered) => {
            await api.put("/api/vocab/mastered", { lemmaKey, mastered });
            if (mastered) masteredSet.add(lemmaKey);
            else masteredSet.delete(lemmaKey);
            renderModalVocab();
          },
        });
      });
      api.get(`/api/attempts/${current.attempt.id}/review-vocab`).then((data) => {
        vocabData = data;
        masteredSet = new Set(data?.mastered || []);
        renderModalVocab();
      }).catch(() => {});
    },
  }).then(() => closeVocabCard());
}

async function exportHighlights() {
  const button = document.getElementById("export-highlights");
  if (!current || !button) return;
  button.disabled = true;
  try {
    const result = await api.post(`/api/attempts/${current.attempt.id}/highlights/export-to-desktop`);
    await showModal({
      title: "高亮已导出",
      body: `<p>文件已保存到：</p><p class="mono">${esc(result.path)}</p>`,
      actions: [{ label: "知道了", value: true, primary: true }],
    });
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function deleteReport() {
  if (!current) return;
  const confirmed = await showModal({
    title: "删除这次考试记录？",
    body: "<p>会删除这场考试的答案、报告、标注和错题记录；<strong>试卷本身不会删除</strong>。</p><p class=\"small muted\">此操作不能撤销。</p>",
    actions: [
      { label: "取消", value: false },
      { label: "删除记录", value: true, danger: true },
    ],
  });
  if (!confirmed) return;
  try {
    await api.delete(`/api/attempts/${current.attempt.id}`);
    toast("考试记录已删除", "ok");
    navigate("#/history");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function redoSet() {
  const button = document.getElementById("redo-set");
  if (!current || !button) return;
  button.disabled = true;
  try {
    const result = await api.post("/api/attempts", {
      versionId: current.attempt.versionId,
      mode: "practice",
      sections: current.attempt.sections,
      timed: current.attempt.timed,
      selection: current.attempt.selection || {},
    });
    navigate(`#/exam/${result.attemptId}`);
  } catch (err) {
    button.disabled = false;
    toast(err.message, "error");
  }
}

async function retryWrong() {
  const button = document.getElementById("retry-wrong");
  if (!current || !button) return;
  const itemIds = Object.entries(current.reviewItems || {})
    .filter(([, item]) => item.reason !== "correct")
    .map(([itemId]) => itemId);
  if (!itemIds.length) {
    toast("本场没有错题。", "ok");
    return;
  }
  button.disabled = true;
  const timed = Boolean(document.getElementById("report-retry-timed")?.checked);
  try {
    const result = await api.post("/api/retries", {
      attemptId: current.attempt.id,
      itemIds,
      timed,
    });
    navigate(`#/exam/${result.attemptId}`);
  } catch (err) {
    button.disabled = false;
    toast(err.message, "error");
  }
}

function tokenizeForDiff(text) {
  return String(text || "").match(/\s+|[^\s]+/g) || [];
}

function renderWordDiff(original, revised) {
  const a = tokenizeForDiff(original);
  const b = tokenizeForDiff(revised);
  let added = 0;
  let removed = 0;
  if (a.length * b.length > 400000) {
    const pA = String(original || "").split(/\r?\n/);
    const pB = String(revised || "").split(/\r?\n/);
    const setA = new Set(pA);
    const setB = new Set(pB);
    const html = pB.map((line) => (setA.has(line) ? esc(line) : `<ins class="diff-ins">${esc(line)}</ins>`)).join("\n")
      + "\n"
      + pA.filter((line) => !setB.has(line)).map((line) => `<del class="diff-del">${esc(line)}</del>`).join("\n");
    return { html, summary: "篇幅较长，已切换段落级对比" };
  }
  const m = a.length;
  const n = b.length;
  const dp = Array.from({ length: m + 1 }, () => new Int32Array(n + 1));
  for (let i = m - 1; i >= 0; i -= 1) {
    for (let j = n - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? 1 + dp[i + 1][j + 1] : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const chunks = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      chunks.push(esc(a[i]));
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      if (a[i].trim()) removed += 1;
      chunks.push(`<del class="diff-del">${esc(a[i])}</del>`);
      i += 1;
    } else {
      if (b[j].trim()) added += 1;
      chunks.push(`<ins class="diff-ins">${esc(b[j])}</ins>`);
      j += 1;
    }
  }
  while (i < m) {
    if (a[i].trim()) removed += 1;
    chunks.push(`<del class="diff-del">${esc(a[i])}</del>`);
    i += 1;
  }
  while (j < n) {
    if (b[j].trim()) added += 1;
    chunks.push(`<ins class="diff-ins">${esc(b[j])}</ins>`);
    j += 1;
  }
  return { html: chunks.join(""), summary: `新增 ${added} 处 · 删除 ${removed} 处` };
}

function renderWriting(root) {
  const allTasks = current.paper.writing?.tasks || [];
  let tasks = allTasks;
  const selectedTasks = new Set(current.attempt.selection?.taskIds || []);
  if (selectedTasks.size) tasks = tasks.filter((task) => selectedTasks.has(task.id));
  root.innerHTML = tasks.map((task) => {
    const essay = current.essays?.[task.id];
    const text = essay?.text || "";
    const words = essay?.wordCount ?? 0;
    const revisions = (current.essayRevisions || []).filter((r) => r.taskId === task.id);
    const fullPromptHtml = (task.blocks || []).map((block) => renderBlock(block, {
      versionId: current.attempt.versionId,
      disabled: true,
    })).join("");
    const preview = (task.blocks || []).map((block) => blockText(block)).filter(Boolean).join(" ");
    return `<section class="card mb-2">
      <div class="row-between"><h2 class="mb-0">Task ${allTasks.indexOf(task) + 1} <span class="badge warn">未批改</span></h2><span class="small muted">${words} 词 · 建议至少 ${task.minWords || 150} 词</span></div>
      <details class="mt-2">
        <summary class="small" style="cursor:pointer">查看完整题目与图表${preview ? ` <span class="muted">（${esc(preview.slice(0, 90))}${preview.length > 90 ? "…" : ""}）</span>` : ""}</summary>
        <div class="mt-1">${fullPromptHtml}</div>
      </details>
      <div class="essay-box mt-2">${esc(text) || '<span class="muted">未作答</span>'}</div>
      <div class="row mt-2">
        <button class="btn" data-new-revision="${esc(task.id)}">新建修改稿</button>
        <a class="btn" href="/api/attempts/${current.attempt.id}/writing/export.md?taskId=${encodeURIComponent(task.id)}">导出 Markdown</a>
      </div>
      ${revisions.length ? `<div class="mt-2"><h3>修改稿</h3><div class="revision-list">${revisions.map((revision) => `
        <div class="card" data-rev-card="${revision.id}">
          <div class="row-between">
            <span class="small muted">${fmtDate(revision.createdAt)} · ${countWords(revision.text || "")} 词 · ${esc(revision.note || "无备注")}</span>
            <div class="row" style="gap:6px">
              <button type="button" class="btn small" data-toggle-diff="${revision.id}" data-task-id="${esc(task.id)}">对比原稿 Diff</button>
              <button type="button" class="btn small" data-edit-revision="${revision.id}" data-task-id="${esc(task.id)}">编辑</button>
              <button type="button" class="btn small danger" data-delete-revision="${revision.id}">删除</button>
            </div>
          </div>
          <div class="essay-box mt-1" data-rev-plain="${revision.id}">${esc(revision.text)}</div>
          <div class="essay-box diff-box mt-1" data-rev-diff="${revision.id}" hidden></div>
        </div>`).join("")}</div></div>` : ""}
    </section>`;
  }).join("");
  $$("[data-new-revision]").forEach((button) => button.addEventListener("click", () => newRevision(button.dataset.newRevision)));
  $$("[data-edit-revision]").forEach((button) => button.addEventListener("click", () => {
    const rev = (current.essayRevisions || []).find((r) => String(r.id) === String(button.dataset.editRevision));
    if (rev) newRevision(button.dataset.taskId, rev);
  }));
  $$("[data-delete-revision]").forEach((button) => button.addEventListener("click", async () => {
    const revId = button.dataset.deleteRevision;
    const confirmed = await confirmDialog("删除这条修改稿？", "原稿和其他修改稿不受影响，删除后不可恢复。", { okLabel: "删除", danger: true });
    if (!confirmed) return;
    button.disabled = true;
    try {
      await api.delete(`/api/attempts/${current.attempt.id}/essay-revisions/${revId}`);
      toast("修改稿已删除", "ok");
      await reportView(current.attempt.id);
    } catch (err) {
      button.disabled = false;
      toast(err.message, "error");
    }
  }));
  $$("[data-toggle-diff]").forEach((button) => button.addEventListener("click", () => {
    const id = button.dataset.toggleDiff;
    const taskId = button.dataset.taskId;
    const plain = root.querySelector(`[data-rev-plain="${id}"]`);
    const diffBox = root.querySelector(`[data-rev-diff="${id}"]`);
    const rev = (current.essayRevisions || []).find((r) => String(r.id) === String(id));
    if (!plain || !diffBox || !rev) return;
    const showingDiff = !diffBox.hidden;
    if (showingDiff) {
      diffBox.hidden = true;
      plain.hidden = false;
      button.textContent = "对比原稿 Diff";
      return;
    }
    if (!diffBox.dataset.rendered) {
      const original = current.essays?.[taskId]?.text || "";
      const { html, summary } = renderWordDiff(original, rev.text || "");
      diffBox.innerHTML = `<div class="tiny muted mb-1">${esc(summary)}（红色删除线为原稿删去内容，绿色加粗为修改稿新增内容）</div><div>${html}</div>`;
      diffBox.dataset.rendered = "1";
    }
    plain.hidden = true;
    diffBox.hidden = false;
    button.textContent = "查看纯文本";
  }));
}

async function newRevision(taskId, existingRevision = null) {
  const essay = current.essays?.[taskId];
  const initialText = existingRevision ? (existingRevision.text || "") : (essay?.text || "");
  const initialNote = existingRevision ? (existingRevision.note || "") : "";
  const body = document.createElement("div");
  body.innerHTML = `<div class="row-between mb-1"><span class="small muted">${existingRevision ? "修改已保存的修改稿，原稿保持不变。" : "修改稿会另存，不覆盖原稿。"}</span><span class="small muted mono" id="revision-word-count">${countWords(initialText)} 词</span></div>
    <label class="field"><span>修改稿</span><textarea id="revision-text" style="min-height:260px">${esc(initialText)}</textarea></label>
    <label class="field mt-2"><span>人工备注</span><input id="revision-note" type="text" value="${esc(initialNote)}" placeholder="例如：第二段需要例子"></label>`;
  let draftText = initialText;
  let draftNote = initialNote;
  const ok = await showModal({
    title: existingRevision ? "编辑作文修改稿" : "新建作文修改稿",
    body,
    wide: true,
    onMount: (modal) => {
      const ta = modal.querySelector("#revision-text");
      const wc = modal.querySelector("#revision-word-count");
      ta?.addEventListener("input", () => {
        if (wc) wc.textContent = `${countWords(ta.value)} 词`;
      });
    },
    actions: [
      { label: "取消", value: false },
      { label: "保存修改稿", value: true, primary: true, onClick: () => {
        draftText = document.getElementById("revision-text")?.value || "";
        draftNote = document.getElementById("revision-note")?.value || "";
        return true;
      } },
    ],
  });
  if (!ok) return;
  try {
    if (existingRevision) {
      await api.put(`/api/attempts/${current.attempt.id}/essay-revisions/${existingRevision.id}`, {
        text: draftText,
        note: draftNote,
      });
    } else {
      await api.post(`/api/attempts/${current.attempt.id}/essay-revisions`, {
        taskId,
        text: draftText,
        note: draftNote,
      });
    }
    toast("修改稿已保存", "ok");
    await reportView(current.attempt.id);
  } catch (err) {
    toast(err.message, "error");
  }
}
