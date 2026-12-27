import { api } from "../api.js";
import { clearPageController, confirmDialog, esc, isRouteCurrent, mount, navigate, registerPageController, setDocumentTitle, shell, state, toast } from "../ui.js";
import { attachSpeedControls } from "./audio_tools.js";

const statusLabels = { draft: "未开始", running: "进行中", completed: "已完成", aborted: "已中止" };

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export async function speakingHistoryView(params = new URLSearchParams(), seq = state.routeSeq) {
  setDocumentTitle("口语练习历史");
  const mode = params.get("mode") || "";
  const status = params.get("status") || "";
  const offset = Math.max(0, Number(params.get("offset") || 0));
  const limit = 25;
  const query = new URLSearchParams({ mode, status, limit: String(limit), offset: String(offset) });
  const data = await api.get(`/api/speaking/sessions?${query.toString()}`);
  if (!isRouteCurrent(seq)) return;
  const items = data.items || [];
  const rows = items.length ? items.map((item) => {
    const promptPreview = item.questionPrompt
      ? (item.questionPrompt.length > 110 ? `${item.questionPrompt.slice(0, 110)}…` : item.questionPrompt)
      : "单题练习";
    const title = item.mode === "mock" ? (item.setTitle || "口语模考") : promptPreview;
    const partBadge = item.mode !== "mock" && item.questionPart
      ? `<span class="badge accent">Part ${esc(item.questionPart)}${item.topicTitle ? ` · ${esc(item.topicTitle)}` : ""}</span>`
      : "";
    const target = item.mode === "mock"
      ? `#/speaking/review/${encodeURIComponent(item.id)}`
      : `#/speaking/practice/${encodeURIComponent(item.id)}`;
    const canReview = item.mode !== "mock" || ["completed", "aborted"].includes(item.status);
    const canDelete = !(item.mode === "mock" && item.status === "running");
    return `<article class="card sp-history-item">
      <div class="sp-history-item-main"><div class="sp-history-tags"><span class="badge">${item.mode === "mock" ? "模考" : "单题练习"}</span>${partBadge}<span class="badge ${item.status === "completed" ? "ok" : item.status === "aborted" ? "warn" : ""}">${statusLabels[item.status] || esc(item.status)}</span>${item.hasTranscript ? '<span class="badge">已转写</span>' : ""}${item.hasReport ? '<span class="badge ok">已有反馈</span>' : ""}</div>
        <h2>${esc(title)}</h2><p class="small muted">${formatDate(item.finishedAt || item.startedAt || item.createdAt)} · 已保存 ${item.submittedCount}/${item.answerCount} 个回答</p></div>
      <div class="row">${canReview ? `<a class="btn primary small" href="${target}">${item.mode === "mock" ? "查看模考记录" : item.status === "running" ? "继续练习" : "查看练习"}</a>` : '<span class="small muted">考试仍在进行</span>'}${canDelete ? `<button class="btn small danger" type="button" data-sp-delete-session="${esc(item.id)}">删除</button>` : ""}</div>
    </article>`;
  }).join("") : '<div class="empty">还没有符合筛选条件的口语记录。</div>';
  mount(shell("speaking", `
    <div class="page-head"><div><h1>练习历史</h1><div class="sub">录音、转写、准备笔记和反馈都保存在本机。</div></div><div class="row"><a class="btn" href="#/speaking">返回题库</a><a class="btn" href="#/speaking/sets">模考套题</a></div></div>
    <section class="card sp-history-filters"><label class="field"><span>类型</span><select id="sp-history-mode"><option value="" ${mode === "" ? "selected" : ""}>全部</option><option value="practice" ${mode === "practice" ? "selected" : ""}>单题练习</option><option value="mock" ${mode === "mock" ? "selected" : ""}>整场模考</option></select></label><label class="field"><span>状态</span><select id="sp-history-status"><option value="" ${status === "" ? "selected" : ""}>全部</option>${Object.entries(statusLabels).map(([value, label]) => `<option value="${value}" ${status === value ? "selected" : ""}>${label}</option>`).join("")}</select></label><span class="small muted">共 ${data.total} 条</span></section>
    <div class="sp-history-list">${rows}</div>
    <div class="sp-history-pagination"><button class="btn" id="sp-history-prev" ${offset === 0 ? "disabled" : ""}>上一页</button><span class="small muted">${data.total ? `${offset + 1}–${Math.min(offset + items.length, data.total)} / ${data.total}` : "0 条"}</span><button class="btn" id="sp-history-next" ${offset + items.length >= data.total ? "disabled" : ""}>下一页</button></div>
  `));
  document.querySelectorAll("[data-sp-delete-session]").forEach((button) => {
    button.addEventListener("click", async () => {
      const ok = await confirmDialog("删除口语记录？", "将删除本次练习的录音、转写、反馈与对话记录，操作不可撤销。", { okLabel: "删除", danger: true });
      if (!ok) return;
      button.disabled = true;
      try {
        await api.delete(`/api/speaking/sessions/${encodeURIComponent(button.dataset.spDeleteSession)}`);
        toast("口语记录已删除", "ok");
        await speakingHistoryView(params);
      } catch (err) {
        button.disabled = false;
        toast(err.message || "删除失败", "error");
      }
    });
  });
  const go = (nextOffset) => {
    const next = new URLSearchParams();
    if (mode) next.set("mode", mode);
    if (status) next.set("status", status);
    if (nextOffset) next.set("offset", String(nextOffset));
    navigate(`#/speaking/history${next.toString() ? `?${next.toString()}` : ""}`);
  };
  document.getElementById("sp-history-mode")?.addEventListener("change", (event) => {
    const next = new URLSearchParams();
    if (event.target.value) next.set("mode", event.target.value);
    if (status) next.set("status", status);
    navigate(`#/speaking/history${next.toString() ? `?${next.toString()}` : ""}`);
  });
  document.getElementById("sp-history-status")?.addEventListener("change", (event) => {
    const next = new URLSearchParams();
    if (mode) next.set("mode", mode);
    if (event.target.value) next.set("status", event.target.value);
    navigate(`#/speaking/history${next.toString() ? `?${next.toString()}` : ""}`);
  });
  document.getElementById("sp-history-prev")?.addEventListener("click", () => go(Math.max(0, offset - limit)));
  document.getElementById("sp-history-next")?.addEventListener("click", () => go(offset + limit));
}

function renderMockReport(savedReport) {
  const report = savedReport?.report;
  if (!report) return '<div class="empty">尚未生成整场反馈。转写并选择每道已答题目的文本后，可以让 Codex 按回答逐项点评。</div>';
  const answerSourceMap = new Map((savedReport.inputSnapshot?.answerSources || []).map((item) => [item.answerOrdinal, item.answerTextSourceLabel]));
  const parts = (report.parts || []).map((item) => `<article><h3>Part ${esc(item.part)}</h3><p>${esc(item.summary)}</p></article>`).join("");
  const priorities = (report.priorities || []).map((item) => `<article class="sp-mock-priority"><div class="sp-history-tags"><span class="badge">回答 ${Number(item.answerOrdinal) + 1}</span><span class="small muted">使用：${esc(answerSourceMap.get(item.answerOrdinal) || "已选文本")}</span><button class="btn small" type="button" data-mock-scroll="${Number(item.answerOrdinal)}">查看这段回答</button></div><strong>${esc(item.issue)}</strong><blockquote>${esc(item.quote)}</blockquote><p>${esc(item.explanation)}</p><p><b>建议：</b>${esc(item.suggestion)}</p></article>`).join("");
  return `<div class="sp-mock-report"><div class="notice ok">根据所选转写文本生成 · ${esc(savedReport.model || "Codex")}</div><section><h3>整场总结</h3><p>${esc(report.summary || "")}</p></section>${report.strengths?.length ? `<section><h3>已经做得好的地方</h3><ul>${report.strengths.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></section>` : ""}<section class="sp-mock-part-summaries">${parts}</section>${priorities ? `<section><h3>优先改进（引用原回答）</h3>${priorities}</section>` : ""}<section><h3>下一步练习计划</h3><ol>${(report.practicePlan || []).map((item) => `<li>${esc(item)}</li>`).join("")}</ol></section><p class="small muted">这不是雅思成绩，也不评价发音；反馈依据每道题所选的文本版本。</p></div>`;
}

function answerTextSources(answer) {
  const options = ['<option value="">选择反馈文本版本</option>'];
  if (typeof answer.submittedText === "string" && answer.submittedText.trim()) options.push('<option value="submittedText">提交原稿</option>');
  if (typeof answer.transcriptRaw === "string" && answer.transcriptRaw.trim()) options.push('<option value="transcriptRaw">ASR 原始转写</option>');
  if (typeof answer.transcriptCorrected === "string" && answer.transcriptCorrected.trim()) options.push('<option value="transcriptCorrected">ASR 人工校对稿</option>');
  return options.join("");
}

function hasSelectedAnswerText(answer, source) {
  if (source === "submittedText") return typeof answer.submittedText === "string" && Boolean(answer.submittedText.trim());
  if (source === "transcriptRaw") return typeof answer.transcriptRaw === "string" && Boolean(answer.transcriptRaw.trim());
  if (source === "transcriptCorrected") return typeof answer.transcriptCorrected === "string" && Boolean(answer.transcriptCorrected.trim());
  return false;
}

export async function speakingMockReviewView(sessionId, seq = state.routeSeq) {
  setDocumentTitle("模考记录与反馈");
  let [session, asrStatus] = await Promise.all([
    api.get(`/api/speaking/sessions/${encodeURIComponent(sessionId)}`),
    api.get("/api/speaking/asr/status").catch(() => ({ ready: false, message: "无法读取本地识别状态。" })),
  ]);
  if (!isRouteCurrent(seq)) return;
  if (session.mode !== "mock") {
    mount(shell("speaking", '<div class="empty">该记录不是整场模考。<a href="#/speaking/history">返回历史</a></div>'));
    return;
  }
  const answerSources = new Map();
  for (const saved of session.report?.inputSnapshot?.answerSources || []) answerSources.set(saved.answerId, saved.answerTextSource);
  let busy = false;
  let cancelled = false;
  let pageController = null;
  const onLeave = () => {
    cancelled = true;
    clearPageController(pageController);
    pageController = null;
    if (state.speakingCleanup === onLeave) state.speakingCleanup = null;
  };
  state.speakingCleanup = null;
  pageController = registerPageController({
    id: "speaking-mock-review",
    destroy: onLeave,
  });

  const syncReportControls = () => {
    const answered = session.answers.filter((item) => item.submittedAt);
    const ready = answered.length > 0 && answered.every((item) => hasSelectedAnswerText(item, answerSources.get(item.id)));
    const genBtn = document.getElementById("sp-mock-generate-report");
    if (genBtn) genBtn.disabled = !ready || busy;
    const rawBtn = document.getElementById("sp-mock-select-raw");
    if (rawBtn) rawBtn.disabled = !(answered.length && answered.every((item) => hasSelectedAnswerText(item, "transcriptRaw")));
    const corrBtn = document.getElementById("sp-mock-select-corrected");
    if (corrBtn) corrBtn.disabled = !(answered.length && answered.every((item) => hasSelectedAnswerText(item, "transcriptCorrected")));
  };

  const render = (progressText = "") => {
    if (cancelled || !isRouteCurrent(seq)) return;
    const answered = session.answers.filter((item) => item.submittedAt);
    const missingTranscripts = answered.filter((item) => item.audioUrl && !hasSelectedAnswerText(item, "transcriptRaw"));
    const selectedSourcesReady = answered.length > 0 && answered.every((item) => hasSelectedAnswerText(item, answerSources.get(item.id)));
    const answerCards = session.answers.map((answer) => {
      const question = answer.questionSnapshot || {};
      const textValue = answer.transcriptCorrected ?? answer.transcriptRaw ?? "";
      const transcription = answer.transcriptRaw !== null && answer.transcriptRaw !== undefined
        ? `<div class="sp-mock-transcript"><strong>ASR 原文</strong><pre>${esc(answer.transcriptRaw || "未识别到文本")}</pre><label class="field"><span>人工校对稿</span><textarea rows="4" maxlength="20000" data-mock-correction="${esc(answer.id)}">${esc(textValue)}</textarea></label><button class="btn small" type="button" data-save-correction="${esc(answer.id)}">保存校对稿</button><span class="small muted" data-correction-status="${esc(answer.id)}">${answer.transcriptCorrected !== null && answer.transcriptCorrected !== undefined ? "已保存" : "尚未单独保存校对稿"}</span></div>`
        : '<p class="small muted">尚未转写。</p>';
      const selector = answer.submittedAt
        ? `<label class="field sp-mock-source"><span>整场反馈使用的文本</span><select data-mock-source="${esc(answer.id)}">${answerTextSources(answer)}</select></label>`
        : '<p class="small muted">此题没有已提交回答。</p>';
      const notes = answer.prepNotes ? `<details><summary>Part 2 准备笔记</summary><pre>${esc(answer.prepNotes)}</pre></details>` : "";
      return `<article class="card sp-mock-answer" id="mock-answer-${esc(answer.ordinal)}"><div class="sp-question-meta"><span class="badge">Part ${esc(question.part || "?")}</span><span>${esc(question.topicTitle || "")}</span><span class="small muted">回答序号 ${Number(answer.ordinal) + 1}</span></div><h2>${esc(question.prompt || "题目快照不可用")}</h2>${notes}${answer.audioUrl ? `<audio class="sp-record-player" controls preload="metadata" data-speed-control src="${esc(answer.audioUrl)}" aria-label="播放回答 ${Number(answer.ordinal) + 1} 的本地录音"></audio><p class="small muted">本地录音 · ${Math.max(0, Number(answer.durationMs || 0) / 1000).toFixed(1)} 秒</p>` : '<p class="small muted">没有已保存录音。</p>'}${transcription}${selector}</article>`;
    }).join("");
    const statusText = { completed: "已完成", aborted: "已中止", running: "进行中", draft: "未开始" }[session.status] || session.status;
    mount(shell("speaking", `
      <div class="page-head"><div><h1>${esc(session.plan?.setTitle || "口语模考记录")}</h1><div class="sub">${statusText} · ${answered.length}/${session.answers.length} 个回答已保存</div></div><div class="row"><a class="btn" href="#/speaking/history">返回历史</a><a class="btn" href="/api/speaking/sessions/${encodeURIComponent(sessionId)}/export.md">导出 Markdown</a></div></div>
      ${session.status === "running" || session.status === "draft" ? '<div class="notice warn">本场尚未结束，考后转写和报告操作不可用。</div>' : `
        <section class="card sp-mock-review-tools"><div class="row-between"><div><h2>考后转写</h2><p class="small muted">录音在本机逐题识别，按答题顺序显示进度；不会调用云端语音服务。</p></div><button class="btn primary" id="sp-mock-transcribe" type="button" ${asrStatus.ready && missingTranscripts.length && !busy ? "" : "disabled"}>${missingTranscripts.length ? `转写剩余 ${missingTranscripts.length} 段录音` : "录音已完成转写"}</button></div><div class="small muted" id="sp-mock-progress" role="status">${esc(progressText || (asrStatus.ready ? "" : `${asrStatus.message || "本地语音识别尚未就绪。"} 请先到口语设置查看。`))}</div>${asrStatus.ready ? "" : '<a class="small" href="#/speaking/settings">打开口语设置</a>'}</section>
        <section class="card sp-mock-report-tools"><div class="row-between"><div><h2>整场反馈</h2><p class="small muted">先完成已答录音转写，再为每道题选择原始转写或人工校对稿。</p></div><button class="btn primary" id="sp-mock-generate-report" type="button" ${selectedSourcesReady && !busy ? "" : "disabled"}>${session.report ? "重新生成整场反馈" : "生成整场反馈"}</button></div><div class="row"><button class="btn small" id="sp-mock-select-raw" type="button" ${answered.length && answered.every((item) => hasSelectedAnswerText(item, "transcriptRaw")) ? "" : "disabled"}>全部使用 ASR 原文</button><button class="btn small" id="sp-mock-select-corrected" type="button" ${answered.length && answered.every((item) => hasSelectedAnswerText(item, "transcriptCorrected")) ? "" : "disabled"}>全部使用校对稿</button></div><span id="sp-mock-report-status" class="small muted" role="status"></span>${renderMockReport(session.report)}</section>
      `}
      <section class="sp-mock-answer-list">${answerCards || '<div class="empty">本场没有回答记录。</div>'}</section>
    `));
    attachSpeedControls(document.querySelector(".sp-mock-answer-list"));

    document.querySelectorAll("select[data-mock-source]").forEach((select) => {
      select.value = answerSources.get(select.dataset.mockSource) || "";
      select.addEventListener("change", () => {
        if (select.value) answerSources.set(select.dataset.mockSource, select.value);
        else answerSources.delete(select.dataset.mockSource);
        syncReportControls();
      });
    });
    document.querySelectorAll("button[data-mock-scroll]").forEach((button) => button.addEventListener("click", () => {
      document.getElementById(`mock-answer-${button.dataset.mockScroll}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }));
    document.querySelectorAll("button[data-save-correction]").forEach((button) => button.addEventListener("click", async () => {
      const id = button.dataset.saveCorrection;
      const input = document.querySelector(`[data-mock-correction="${CSS.escape(id)}"]`);
      const line = document.querySelector(`[data-correction-status="${CSS.escape(id)}"]`);
      button.disabled = true;
      if (line) line.textContent = "正在保存…";
      try {
        const result = await api.put(`/api/speaking/answers/${encodeURIComponent(id)}/transcript`, { correctedText: input?.value || "" });
        if (cancelled || !isRouteCurrent(seq)) return;
        const answer = session.answers.find((item) => item.id === id);
        if (answer) answer.transcriptCorrected = result.correctedText;
        if (result.correctedText === null && answerSources.get(id) === "transcriptCorrected") answerSources.delete(id);
        const select = document.querySelector(`select[data-mock-source="${CSS.escape(id)}"]`);
        if (select && answer) {
          const prevValue = answerSources.get(id) || "";
          select.innerHTML = answerTextSources(answer);
          select.value = prevValue;
        }
        if (line) line.textContent = result.correctedText === null ? "校对稿已清空" : "校对稿已保存";
        syncReportControls();
        toast("校对稿已保存在本机。", "success");
      } catch (error) {
        if (line) line.textContent = error.message || "保存失败";
      } finally {
        button.disabled = false;
      }
    }));

    document.getElementById("sp-mock-select-raw")?.addEventListener("click", () => {
      for (const answer of answered) answerSources.set(answer.id, "transcriptRaw");
      document.querySelectorAll("select[data-mock-source]").forEach((select) => {
        select.value = answerSources.get(select.dataset.mockSource) || "";
      });
      syncReportControls();
    });
    document.getElementById("sp-mock-select-corrected")?.addEventListener("click", () => {
      for (const answer of answered) answerSources.set(answer.id, "transcriptCorrected");
      document.querySelectorAll("select[data-mock-source]").forEach((select) => {
        select.value = answerSources.get(select.dataset.mockSource) || "";
      });
      syncReportControls();
    });
    document.getElementById("sp-mock-transcribe")?.addEventListener("click", async () => {
      const remaining = session.answers.filter((item) => item.submittedAt && item.audioUrl && !hasSelectedAnswerText(item, "transcriptRaw"));
      if (!remaining.length || !asrStatus.ready || busy) return;
      busy = true;
      render(`准备按题序转写 ${remaining.length} 段录音…`);
      let done = 0;
      try {
        for (const answer of remaining) {
          if (cancelled || !isRouteCurrent(seq)) return;
          const progressEl = document.getElementById("sp-mock-progress");
          if (progressEl) progressEl.textContent = `正在转写回答 ${Number(answer.ordinal) + 1}（${done + 1}/${remaining.length}）…`;
          const result = await api.post(`/api/speaking/answers/${encodeURIComponent(answer.id)}/transcribe`, {});
          if (cancelled || !isRouteCurrent(seq)) return;
          answer.transcriptRaw = result.rawText;
          answer.asrSegments = result.segments;
          answer.asrMetadata = { model: result.model, engine: result.engine, device: result.device, computeType: result.computeType, elapsedSeconds: result.elapsedSeconds };
          done += 1;
          const progressDoneEl = document.getElementById("sp-mock-progress");
          if (progressDoneEl) progressDoneEl.textContent = `已完成 ${done}/${remaining.length} 段；当前回答序号 ${Number(answer.ordinal) + 1}。`;
        }
        toast(`已按题序转写 ${done} 段录音。`, "success");
      } catch (error) {
        if (cancelled || !isRouteCurrent(seq)) return;
        const progressErrEl = document.getElementById("sp-mock-progress");
        if (progressErrEl) {
          progressErrEl.textContent = `已完成 ${done}/${remaining.length} 段；在回答 ${Number(remaining[done]?.ordinal || 0) + 1} 处停止：${error.message || "转写失败"}。可以再次点击继续。`;
        }
      } finally {
        busy = false;
        if (!cancelled && isRouteCurrent(seq)) {
          render(document.getElementById("sp-mock-progress")?.textContent || "");
        }
      }
    });
    document.getElementById("sp-mock-generate-report")?.addEventListener("click", async () => {
      const answerSourcesPayload = answered.map((answer) => ({ answerId: answer.id, source: answerSources.get(answer.id) || "" }));
      if (answerSourcesPayload.some((item) => !item.source) || busy) return;
      busy = true;
      const status = document.getElementById("sp-mock-report-status");
      const button = document.getElementById("sp-mock-generate-report");
      button.disabled = true;
      status.textContent = "正在请求 Codex 分析已选文本…";
      try {
        const saved = await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/mock-report`, { answerSources: answerSourcesPayload });
        if (cancelled || !isRouteCurrent(seq)) return;
        session.report = saved;
        for (const item of saved.inputSnapshot?.answerSources || []) answerSources.set(item.answerId, item.answerTextSource);
        toast("整场反馈已保存在本机。", "success");
        busy = false;
        render("整场反馈已保存。");
      } catch (error) {
        if (cancelled || !isRouteCurrent(seq)) return;
        status.textContent = error.message || "生成整场反馈失败。请检查 Codex 连接后重试。";
        button.disabled = false;
      } finally {
        busy = false;
      }
    });
  };
  render();
}
