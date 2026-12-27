import { api } from "../api.js";
import { SaveQueue } from "../autosave.js";
import { clearPageController, countWords, esc, isRouteCurrent, mount, navigate, registerPageController, setDocumentTitle, shell, showModal, state, toast } from "../ui.js";
import { attachSpeedControls, attachVuMeter } from "./audio_tools.js";
import { loadSpeakingSettings } from "./settings.js";

const formatDuration = (ms) => {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
};

function recordingExtension(mime) {
  const type = (mime || "").split(";", 1)[0].toLowerCase();
  return ({
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "audio/wav": ".wav",
    "audio/mpeg": ".mp3",
  })[type] || ".webm";
}

function renderFeedbackReport(savedReport) {
  const report = savedReport?.report;
  if (!report) return "";
  const snapshot = savedReport.inputSnapshot || {};
  const strengths = Array.isArray(report.strengths) ? report.strengths : [];
  const priorities = Array.isArray(report.priorities) ? report.priorities : [];
  return `
    <div class="sp-feedback-saved">
      <div class="notice ok">本次反馈使用：${esc(snapshot.answerTextSourceLabel || snapshot.answerTextSource || "已选文本")} · ${esc(savedReport.model || "Codex")}</div>
      <section><h3>整体反馈</h3><p>${esc(report.summary || "")}</p></section>
      ${strengths.length ? `<section><h3>你已经做到的</h3><ul>${strengths.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></section>` : ""}
      ${priorities.length ? `<section><h3>优先改进</h3>${priorities.map((item) => `
        <article class="sp-feedback-issue"><strong>${esc(item.issue)}</strong><blockquote>${esc(item.quote)}</blockquote><p>${esc(item.explanation)}</p><p><b>可以这样说：</b>${esc(item.suggestion)}</p></article>`).join("")}</section>` : ""}
      <section><h3>更简单自然的表达</h3><p class="sp-feedback-rewrite">${esc(report.simpleRewrite || "")}</p></section>
      <section><h3>向目标7分靠近</h3><p class="sp-feedback-rewrite">${esc(report.band7Upgrade || "")}</p></section>
      <section><h3>下一次练习</h3><p>${esc(report.retryTask || "")}</p></section>
      <p class="small muted">此反馈不是考试成绩，也不评价发音；依据以上所选文本生成。</p>
    </div>`;
}

function renderFeedbackChat(savedReport, messages = []) {
  if (!savedReport?.id) return "";
  const chatMessages = Array.isArray(messages) ? messages : [];
  const rows = chatMessages.length
    ? chatMessages.map((item) => `<article class="sp-coach-message ${item.role === "assistant" ? "assistant" : "user"}"><span>${item.role === "assistant" ? "教练" : "你"}</span><p>${esc(item.text || "")}</p></article>`).join("")
    : '<p class="small muted" id="sp-coach-empty">生成反馈后，可以继续追问；对话只属于当前这份反馈。</p>';
  return `
    <section class="sp-coach-chat" aria-labelledby="sp-coach-chat-title">
      <div class="row-between"><div><h3 id="sp-coach-chat-title">继续问教练</h3><p class="small muted">只会使用上方报告中的题目、已选文本和反馈。</p></div></div>
      <div id="sp-coach-history" class="sp-coach-history" aria-live="polite">${rows}</div>
      <div class="sp-coach-quick-actions">
        <button class="btn small" type="button" data-coach-action="explain">解释这条建议</button>
        <button class="btn small" type="button" data-coach-action="simpler">简单改写</button>
        <button class="btn small" type="button" data-coach-action="followup">像考官一样追问</button>
      </div>
      <form id="sp-coach-form" class="sp-coach-form">
        <label class="field" for="sp-coach-input"><span>继续提问</span></label>
        <textarea id="sp-coach-input" rows="3" maxlength="2000" placeholder="例如：为什么这里要用过去式？"></textarea>
        <div class="row-between"><span id="sp-coach-status" class="small muted" role="status"></span><button class="btn primary" id="sp-coach-send" type="submit">发送问题</button></div>
      </form>
    </section>`;
}

function renderRetryComparison(comparison, currentText) {
  if (!comparison) return "";
  const previous = comparison.previousAnswer || {};
  const reportSummary = comparison.previousReport?.report?.summary || "";
  const current = currentText || comparison.currentAnswer?.text || "";
  return `
    <section class="card sp-retry-card">
      <div><h2>两次回答对比</h2><p class="small muted">新回答单独保存；上次的原稿和反馈保持不变。</p></div>
      <div class="sp-retry-comparison">
        <article><div class="sp-retry-label">上一次</div><pre>${esc(previous.text || "没有可比较的文本；可以打开录音回放。")}</pre>${reportSummary ? `<p class="small muted">上次反馈：${esc(reportSummary)}</p>` : ""}</article>
        <article><div class="sp-retry-label">这一次</div><pre id="sp-retry-current">${esc(current || "写下或录下新回答后，这里会显示本次内容。")}</pre></article>
      </div>
    </section>`;
}

export async function speakingPracticeView(sessionId, seq = state.routeSeq) {
  setDocumentTitle("口语单题练习");
  const [session, , asrStatus] = await Promise.all([
    api.get(`/api/speaking/sessions/${encodeURIComponent(sessionId)}`),
    loadSpeakingSettings(),
    api.get("/api/speaking/asr/status").catch(() => ({
      ready: false,
      code: "status_unavailable",
      message: "无法读取本地识别状态。请检查服务后重试。",
    })),
  ]);
  if (!isRouteCurrent(seq)) return;
  const answer = session.answers?.[0];
  if (!answer) {
    mount(shell("speaking", '<div class="empty">这个练习没有可用的回答记录。<a href="#/speaking">返回题库</a></div>'));
    return;
  }
  const question = answer.questionSnapshot || {};
  const submitted = Boolean(answer.submittedAt) || session.status === "completed";
  const initialText = submitted ? (answer.submittedText || "") : (answer.draftText || "");
  const initialMode = answer.inputType === "audio" ? "audio" : "text";
  const hasTranscript = answer.transcriptRaw !== null && answer.transcriptRaw !== undefined;
  const initialTranscript = hasTranscript ? answer.transcriptRaw : "";
  const initialCorrected = answer.transcriptCorrected ?? initialTranscript;
  const savedASR = answer.asrMetadata || {};
  const savedASRLabel = hasTranscript && savedASR.engine
    ? `${savedASR.model || "本地模型"} · ${savedASR.device || "cpu"}/${savedASR.computeType || "int8"} · 识别耗时 ${Number(savedASR.elapsedSeconds || 0).toFixed(1)} 秒`
    : (hasTranscript ? "已保存在本机" : "");
  const submittedAudioNeedsTranscript = Boolean(
    submitted
    && answer.audioUrl
    && !(answer.submittedText || "").trim()
    && !(answer.transcriptRaw || "").trim()
    && !(answer.transcriptCorrected || "").trim()
  );
  const showTranscribeBtn = !submitted || submittedAudioNeedsTranscript;
  const canTranscribe = Boolean(answer.audioUrl && asrStatus.ready && showTranscribeBtn);
  const feedbackOptions = [];
  if (answer.submittedText?.trim()) feedbackOptions.push(["submittedText", "提交原稿"]);
  if (typeof answer.transcriptRaw === "string" && answer.transcriptRaw.trim()) feedbackOptions.push(["transcriptRaw", "ASR原始转写"]);
  if (typeof answer.transcriptCorrected === "string" && answer.transcriptCorrected.trim()) feedbackOptions.push(["transcriptCorrected", "ASR人工校对稿"]);
  const savedFeedbackSource = session.report?.inputSnapshot?.answerTextSource || "";
  const feedbackReportMarkup = renderFeedbackReport(session.report);
  const retryComparisonMarkup = renderRetryComparison(session.retryComparison, initialText);
  const asrMessage = asrStatus.ready
    ? `本机识别已就绪 · ${esc(asrStatus.device || "cpu")} / ${esc(asrStatus.computeType || "int8")}。录音不会上传到识别服务。`
    : `${esc(asrStatus.message || "本地识别尚未就绪。")} <a href="#/speaking/settings">查看口语设置</a>`;
  const cue = Array.isArray(question.cue) && question.cue.length
    ? `<section class="sp-practice-cue"><h3>提示点</h3><ul>${question.cue.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></section>`
    : "";
  mount(shell("speaking", `
    <div class="page-head">
      <div>
        <div class="eyebrow">口语练习</div>
        <h1>单题口语练习</h1>
        <div class="sub">文字草稿和录音保存在本机；先把想法完整表达出来。</div>
      </div>
      <div class="row">
        <a class="btn" href="/api/speaking/sessions/${encodeURIComponent(sessionId)}/export.md">导出 Markdown</a>
        <a class="btn" href="#/speaking">返回题库</a>
      </div>
    </div>
    <div class="sp-practice-layout">
      <section class="card sp-practice-question">
        <div class="sp-question-meta">
          <span class="badge">Part ${esc(question.part || "?")}</span>
          <span>${esc(question.topicTitle || "")}</span>
        </div>
        <h2>${esc(question.prompt || "题目暂不可用").replaceAll("\n", "<br>")}</h2>
        ${cue}
      </section>
      <section class="card sp-practice-answer">
        <div class="row-between">
          <h2>你的回答</h2>
          <span id="sp-save-status" class="small muted">${submitted ? "原始回答已锁定" : (initialText ? "已恢复本机草稿" : "自动保存已开启")}</span>
        </div>
        <div class="sp-mode-switch" role="tablist" aria-label="回答方式">
          <button class="btn small ${initialMode === "text" ? "active" : ""}" id="sp-mode-text" type="button" role="tab" aria-selected="${initialMode === "text"}">文字回答</button>
          <button class="btn small ${initialMode === "audio" ? "active" : ""}" id="sp-mode-audio" type="button" role="tab" aria-selected="${initialMode === "audio"}">语音录音</button>
        </div>
        <div id="sp-text-panel" class="sp-mode-panel" ${initialMode === "audio" ? "hidden" : ""}>
          <label class="field" for="sp-answer-text"><span>${submitted ? "已提交的原始回答" : "在这里输入你的英文回答"}</span></label>
          <textarea id="sp-answer-text" rows="14" placeholder="用英文回答。可以先写简单句，再逐步补充原因和例子。" ${submitted ? "readonly" : ""}>${esc(initialText)}</textarea>
          <div class="row-between sp-practice-meta">
            <span id="sp-word-count" class="small muted">${countWords(initialText)} words</span>
            <span class="small muted">提交后会保存原稿，后续改写不会覆盖。</span>
          </div>
          ${submitted
            ? '<div class="notice sp-submitted-notice">已提交。原文已保存并锁定；如需再答一次，请从题库重新开始。</div>'
            : '<div class="sp-practice-submit"><button class="btn primary" id="sp-submit-answer" type="button">提交原始回答</button></div>'}
        </div>
        <div id="sp-audio-panel" class="sp-mode-panel" ${initialMode === "text" ? "hidden" : ""}>
          <p class="small muted">录音只保存在本机。停止后先试听，再点“上传并保存录音”。</p>
          <div class="sp-recorder-controls">
            <button class="btn primary" id="sp-record-start" type="button" ${submitted ? "disabled" : ""}>开始录音</button>
            <button class="btn" id="sp-record-stop" type="button" disabled>停止录音</button>
            <span id="sp-record-timer" class="sp-record-timer">00:00</span>
          </div>
          <div id="sp-mic-status" class="small muted" role="status">${answer.audioUrl ? `已有本机录音 · ${formatDuration(answer.durationMs || 0)}` : "尚未录音"}</div>
          <div id="sp-practice-vu" class="vu-meter" hidden></div>
          <audio id="sp-record-preview" class="sp-record-player" controls preload="metadata" data-speed-control hidden></audio>
          <div class="sp-recorder-actions">
            <button class="btn" id="sp-record-reset" type="button" disabled>重新录制</button>
            <button class="btn primary" id="sp-record-upload" type="button" disabled ${submitted ? "hidden" : ""}>上传并保存录音</button>
          </div>
          <div id="sp-saved-audio">
            ${answer.audioUrl ? `<div class="notice ok">录音已保存到本机 · ${formatDuration(answer.durationMs || 0)}</div><audio class="sp-record-player" controls preload="metadata" data-speed-control src="${esc(answer.audioUrl)}" aria-label="播放本次口语录音"></audio>` : ""}
          </div>
          <div class="sp-asr-panel">
            <div id="sp-asr-status" class="small muted" role="status">${asrMessage}</div>
            <div class="row" style="flex-wrap:wrap">
              <button class="btn primary" id="sp-transcribe" type="button" ${canTranscribe ? "" : "disabled"} ${showTranscribeBtn ? "" : "hidden"}>${canTranscribe ? (submitted ? "补转写录音" : "在本机识别录音") : (answer.audioUrl ? "配置识别模型后可用" : "保存录音后可用")}</button>
              ${submitted ? "" : `<button class="btn" id="sp-submit-audio" type="button" ${answer.audioUrl ? "" : "disabled"}>提交语音回答</button>`}
            </div>
            <div id="sp-transcript-result" class="sp-transcript-result" ${hasTranscript ? "" : "hidden"}>
              <div class="row-between"><strong>本地识别原文</strong><span id="sp-transcript-meta" class="small muted">${esc(savedASRLabel)}</span></div>
              <pre id="sp-transcript-text">${esc(initialTranscript || "未识别到可用语音文本。请试听录音或重新录制。")}</pre>
              ${initialTranscript && !submitted ? '<button class="btn small" id="sp-copy-transcript" type="button">复制到回答草稿</button>' : ""}
              <label class="field sp-transcript-correction-field" for="sp-transcript-corrected"><span>校对稿（不会改写上方原始转写）</span></label>
              <textarea id="sp-transcript-corrected" rows="5" maxlength="20000">${esc(initialCorrected)}</textarea>
              <div class="row-between sp-transcript-correction-actions">
                <span id="sp-correction-status" class="small muted">${answer.transcriptCorrected !== null && answer.transcriptCorrected !== undefined ? "校对稿已保存在本机。" : "这里默认显示原始转写；修改后点保存才会生成校对版。"}</span>
                <div class="sp-transcript-buttons">
                  <button class="btn small primary" id="sp-save-correction" type="button">保存校对版</button>
                  ${submitted ? "" : '<button class="btn small" id="sp-copy-corrected" type="button">复制校对稿到回答草稿</button>'}
                </div>
              </div>
              <p class="small muted">生成AI反馈时会要求明确选择“原始转写”或“校对稿”，不会自动替换原文。</p>
            </div>
          </div>
        </div>
      </section>
    </div>
    ${retryComparisonMarkup}
    ${submitted ? `
      <section class="card sp-feedback-card">
        <div class="row-between"><div><h2>单题反馈</h2><p class="small muted">先明确选择给Codex分析的文本版本。录音文件不会发送给Codex。</p></div></div>
        <div class="sp-feedback-controls">
          <label class="field" for="sp-feedback-source"><span>反馈使用的文本</span></label>
          <select id="sp-feedback-source">
            <option value="">请选择一个版本</option>
            ${feedbackOptions.map(([value, label]) => `<option value="${esc(value)}" ${savedFeedbackSource === value ? "selected" : ""}>${esc(label)}</option>`).join("")}
          </select>
          <button class="btn primary" id="sp-feedback-generate" type="button" ${savedFeedbackSource && feedbackOptions.some(([value]) => value === savedFeedbackSource) ? "" : "disabled"}>${session.report ? "重新生成反馈" : "生成单题反馈"}</button>
          <span id="sp-feedback-status" class="small muted" role="status"></span>
        </div>
        ${feedbackReportMarkup}
        ${renderFeedbackChat(session.report, session.messages)}
        ${session.report ? '<div class="sp-retry-actions"><span id="sp-retry-status" class="small muted" role="status"></span><button class="btn" id="sp-start-retry" type="button">再练一次（新记录）</button></div>' : ""}
      </section>` : ""}
  `));

  const textarea = document.getElementById("sp-answer-text");
  const wordCount = document.getElementById("sp-word-count");
  const status = document.getElementById("sp-save-status");
  let cleanupStarted = false;
  let textDirty = false;
  let lastSavedText = initialText;
  const queue = new SaveQueue(
    async ({ text }) => {
      await api.put(`/api/speaking/answers/${encodeURIComponent(answer.id)}/draft`, { text });
      lastSavedText = text;
      if (textarea && textarea.value === text) textDirty = false;
    },
    (value) => {
      if (cleanupStarted || !status) return;
      status.textContent = value === "saving"
        ? "保存中…"
        : value === "saved"
          ? "已保存到本机"
          : value === "error"
            ? "自动保存失败，请检查服务后重试"
            : (initialText ? "已恢复本机草稿" : "自动保存已开启");
      status.classList.toggle("sp-save-error", value === "error");
    },
  );

  let activeStream = null;
  let recorder = null;
  let vuHandle = null;
  let chunks = [];
  let recordedBlob = null;
  let recordedDurationMs = 0;
  let previewUrl = null;
  let timer = null;
  let startedAt = 0;
  let micRequestId = 0;
  let currentMode = initialMode;
  const micStatus = document.getElementById("sp-mic-status");
  const previewPlayer = document.getElementById("sp-record-preview");
  const recordStart = document.getElementById("sp-record-start");
  const recordStop = document.getElementById("sp-record-stop");
  const recordTimer = document.getElementById("sp-record-timer");
  const uploadButton = document.getElementById("sp-record-upload");
  const resetButton = document.getElementById("sp-record-reset");
  const transcribeButton = document.getElementById("sp-transcribe");
  const asrStatusLine = document.getElementById("sp-asr-status");
  const transcriptResult = document.getElementById("sp-transcript-result");
  const transcriptText = document.getElementById("sp-transcript-text");
  const transcriptMeta = document.getElementById("sp-transcript-meta");
  const correctedTextarea = document.getElementById("sp-transcript-corrected");
  const correctionStatus = document.getElementById("sp-correction-status");
  const saveCorrectionButton = document.getElementById("sp-save-correction");
  const feedbackSourceSelect = document.getElementById("sp-feedback-source");
  const feedbackGenerateButton = document.getElementById("sp-feedback-generate");
  const feedbackStatus = document.getElementById("sp-feedback-status");
  const coachForm = document.getElementById("sp-coach-form");
  const coachInput = document.getElementById("sp-coach-input");
  const coachSendButton = document.getElementById("sp-coach-send");
  const coachStatus = document.getElementById("sp-coach-status");
  let currentTranscriptRaw = initialTranscript;

  const stopTracks = () => {
    vuHandle?.stop();
    vuHandle = null;
    activeStream?.getTracks().forEach((track) => track.stop());
    activeStream = null;
  };
  const clearTimer = () => {
    if (timer !== null) window.clearInterval(timer);
    timer = null;
  };
  const clearPreview = () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    recordedBlob = null;
    recordedDurationMs = 0;
    previewPlayer.removeAttribute("src");
    previewPlayer.hidden = true;
    uploadButton.disabled = true;
    resetButton.disabled = true;
  };

  let pageController = null;
  const isPageActive = (owner) => !cleanupStarted && (!owner || state.activePage === owner) && isRouteCurrent(seq);
  const cleanup = async () => {
    if (cleanupStarted) return;
    cleanupStarted = true;
    micRequestId += 1;
    clearPageController(pageController);
    pageController = null;
    clearTimer();
    if (recorder?.state === "recording") {
      try { recorder.stop(); } catch { /* stream is released below */ }
    }
    stopTracks();
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }
    window.removeEventListener("beforeunload", onBeforeUnload);
    window.removeEventListener("pagehide", onPageHide);
    queue.destroy();
    if (state.speakingCleanup === cleanup) state.speakingCleanup = null;
  };
  const onPageHide = () => {
    if (!submitted && (textDirty || queue.hasPending())) {
      try {
        fetch(`/api/speaking/answers/${encodeURIComponent(answer.id)}/draft`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: textarea.value }),
          keepalive: true,
        }).catch(() => {});
      } catch {
        // Best-effort flush on tab close.
      }
    }
    void cleanup();
  };
  const onBeforeUnload = (event) => {
    if (!submitted && (textDirty || queue.hasPending())) {
      event.preventDefault();
      event.returnValue = "";
    }
  };
  state.speakingCleanup = null;
  pageController = registerPageController({
    id: "speaking-practice",
    matchPath: (p) => p === `/speaking/practice/${sessionId}`,
    restoreHash: `#/speaking/practice/${encodeURIComponent(sessionId)}`,
    beforeLeave: async () => {
      if (submitted || cleanupStarted) return true;
      if (textDirty && textarea.value !== lastSavedText) {
        queue.queue({ text: textarea.value }, { immediate: true });
      }
      if (!queue.hasPending() && !textDirty) return true;
      while (!(await queue.flush())) {
        const choice = await showModal({
          title: "草稿尚未保存",
          body: "<p>草稿还没保存。可以留在这里重试，也可以放弃本次修改。</p>",
          dismissible: false,
          actions: [
            { label: "重试保存", value: "retry", primary: true },
            { label: "继续编辑", value: "stay" },
            { label: "放弃并离开", value: "discard", danger: true },
          ],
        });
        if (cleanupStarted || !isRouteCurrent(seq)) return false;
        if (choice === "discard") {
          textDirty = false;
          queue.pending = {};
          queue.error = null;
          return true;
        }
        if (choice === "retry") {
          if (textarea.value !== lastSavedText) {
            queue.queue({ text: textarea.value }, { immediate: true });
          }
          continue;
        }
        return false;
      }
      textDirty = false;
      return true;
    },
    destroy: () => cleanup(),
  });
  window.addEventListener("beforeunload", onBeforeUnload);
  window.addEventListener("pagehide", onPageHide, { once: true });

  attachSpeedControls(document.getElementById("sp-audio-panel"));
  const setMode = (mode) => {
    currentMode = mode;
    document.getElementById("sp-text-panel").hidden = mode !== "text";
    document.getElementById("sp-audio-panel").hidden = mode !== "audio";
    const textButton = document.getElementById("sp-mode-text");
    const audioButton = document.getElementById("sp-mode-audio");
    textButton.classList.toggle("active", mode === "text");
    audioButton.classList.toggle("active", mode === "audio");
    textButton.setAttribute("aria-selected", String(mode === "text"));
    audioButton.setAttribute("aria-selected", String(mode === "audio"));
    if (mode === "text") {
      micRequestId += 1;
      if (recorder?.state === "recording") stopRecording();
    }
  };
  const copyTranscriptToDraft = () => {
    if (!currentTranscriptRaw) return;
    setMode("text");
    textarea.value = currentTranscriptRaw;
    textDirty = true;
    wordCount.textContent = `${countWords(textarea.value)} words`;
    queue.queue({ text: textarea.value }, { immediate: true });
    toast("识别原文已复制到回答草稿；原始转写仍单独保存在本机。");
  };
  document.getElementById("sp-mode-text").addEventListener("click", () => setMode("text"));
  document.getElementById("sp-mode-audio").addEventListener("click", () => setMode("audio"));
  document.getElementById("sp-copy-corrected")?.addEventListener("click", copyCorrectedToDraft);
  saveCorrectionButton?.addEventListener("click", saveTranscriptCorrection);
  feedbackSourceSelect?.addEventListener("change", () => {
    feedbackGenerateButton.disabled = !feedbackSourceSelect.value;
  });
  feedbackGenerateButton?.addEventListener("click", generateFeedback);
  document.getElementById("sp-start-retry")?.addEventListener("click", startRetry);
  if (showTranscribeBtn) {
    transcribeButton?.addEventListener("click", transcribeRecording);
  }
  coachForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    void sendCoachMessage({ message: coachInput.value.trim() });
  });
  document.querySelectorAll("[data-coach-action]").forEach((button) => {
    button.addEventListener("click", () => {
      void sendCoachMessage({ action: button.dataset.coachAction });
    });
  });

  if (!submitted) {
    textarea.addEventListener("input", () => {
      textDirty = true;
      wordCount.textContent = `${countWords(textarea.value)} words`;
      const retryCurrent = document.getElementById("sp-retry-current");
      if (retryCurrent) retryCurrent.textContent = textarea.value || "写下或录下新回答后，这里会显示本次内容。";
      queue.queue({ text: textarea.value });
    });
    textarea.addEventListener("blur", () => {
      if (textDirty) queue.queue({ text: textarea.value }, { immediate: true });
    });
    document.getElementById("sp-submit-answer")?.addEventListener("click", async (event) => {
      const owner = pageController;
      const button = event.currentTarget;
      const text = textarea.value;
      if (!text.trim()) {
        toast("请先写下至少一个词，再提交答案。", "error");
        textarea.focus();
        return;
      }
      button.disabled = true;
      const saved = await queue.flush();
      if (!isPageActive(owner)) return;
      if (!saved) {
        button.disabled = false;
        toast("草稿暂未保存成功，请确认本地服务正常后重试。", "error");
        return;
      }
      try {
        await api.post(`/api/speaking/answers/${encodeURIComponent(answer.id)}/submit`, { text });
        if (!isPageActive(owner)) return;
        textDirty = false;
        toast("原始回答已提交并保存在本机。");
        await cleanup();
        await speakingPracticeView(sessionId, seq);
      } catch (error) {
        if (!isPageActive(owner)) return;
        button.disabled = false;
        toast(error.message || "提交失败，请重试。", "error");
      }
    });
    document.getElementById("sp-submit-audio")?.addEventListener("click", async (event) => {
      const owner = pageController;
      const button = event.currentTarget;
      if (!answer.audioUrl) {
        toast("请先录制并保存一段录音。", "error");
        return;
      }
      if (!currentTranscriptRaw?.trim()) {
        const actions = [];
        if (asrStatus.ready) actions.push({ label: "先转写", value: "transcribe", primary: true });
        actions.push({ label: "仅提交录音", value: "submit", primary: !asrStatus.ready });
        actions.push({ label: "返回", value: "cancel" });
        const choice = await showModal({
          title: "提交语音回答？",
          body: "<p>这段录音尚未在本机转写为文字。提交后录音将锁定；仍可在页面内补做一次本机转写，用于后续 AI 反馈。</p>",
          actions,
        });
        if (!isPageActive(owner)) return;
        if (choice === "transcribe") {
          void transcribeRecording();
          return;
        }
        if (choice !== "submit") return;
      }
      button.disabled = true;
      try {
        await api.post(`/api/speaking/answers/${encodeURIComponent(answer.id)}/submit`, { useAudio: true });
        if (!isPageActive(owner)) return;
        textDirty = false;
        toast("语音回答已提交并锁定；如需获取 AI 反馈，请选择已保存的转写或校对稿。");
        await cleanup();
        await speakingPracticeView(sessionId, seq);
      } catch (error) {
        if (!isPageActive(owner)) return;
        button.disabled = false;
        toast(error.message || "语音回答提交失败，请重试。", "error");
      }
    });

    recordStart.addEventListener("click", startRecording);
    recordStop.addEventListener("click", stopRecording);
    resetButton.addEventListener("click", () => {
      micRequestId += 1;
      clearPreview();
      recordTimer.textContent = "00:00";
      micStatus.textContent = answer.audioUrl ? "已有录音保存在本机；新的录音上传后会替换它。" : "可以重新录制。";
      recordStart.disabled = false;
    });
    uploadButton.addEventListener("click", uploadRecording);
    document.getElementById("sp-copy-transcript")?.addEventListener("click", copyTranscriptToDraft);
  }

  function stopRecording() {
    if (recorder?.state !== "recording") return;
    clearTimer();
    recordStop.disabled = true;
    recordStop.textContent = "正在结束录音…";
    try { recorder.stop(); } catch (error) {
      stopTracks();
      recordStart.disabled = false;
      micStatus.textContent = error.message || "录音停止失败。";
    }
  }

  async function startRecording() {
    if (typeof MediaRecorder === "undefined") {
      micStatus.textContent = "此浏览器不支持录音，请改用文字回答。";
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      micStatus.textContent = "当前页面无法访问麦克风；请通过本地应用地址打开并检查浏览器权限。";
      return;
    }
    const owner = pageController;
    const ticket = ++micRequestId;
    clearPreview();
    recordTimer.textContent = "00:00";
    recordStart.disabled = true;
    micStatus.textContent = "等待麦克风权限…";
    let stream = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!isPageActive(owner) || ticket !== micRequestId || currentMode !== "audio" || submitted) {
        stream.getTracks().forEach((track) => track.stop());
        if (isPageActive(owner)) recordStart.disabled = false;
        return;
      }
      activeStream = stream;
      const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
      const mimeType = candidates.find((type) => MediaRecorder.isTypeSupported?.(type));
      recorder = mimeType ? new MediaRecorder(activeStream, { mimeType }) : new MediaRecorder(activeStream);
      chunks = [];
      startedAt = performance.now();
      recorder.addEventListener("dataavailable", (event) => {
        if (event.data?.size) chunks.push(event.data);
      });
      recorder.addEventListener("stop", () => {
        if (!isPageActive(owner)) return;
        clearTimer();
        stopTracks();
        recordStop.disabled = true;
        recordStop.textContent = "停止录音";
        recordStart.disabled = false;
        recordedDurationMs = Math.max(0, Math.round(performance.now() - startedAt));
        recordedBlob = new Blob(chunks, { type: recorder.mimeType || chunks[0]?.type || "audio/webm" });
        recordTimer.textContent = formatDuration(recordedDurationMs);
        if (!recordedBlob.size) {
          micStatus.textContent = "没有收到录音数据，请检查麦克风后重试。";
          return;
        }
        previewUrl = URL.createObjectURL(recordedBlob);
        previewPlayer.src = previewUrl;
        previewPlayer.hidden = false;
        uploadButton.disabled = false;
        resetButton.disabled = false;
        micStatus.textContent = `录音已完成（${formatDuration(recordedDurationMs)}），试听后保存。`;
      });
      recorder.addEventListener("error", (event) => {
        if (!isPageActive(owner)) return;
        micStatus.textContent = event.error?.message || "录音遇到问题，请重试。";
      });
      recorder.start(250);
      vuHandle = attachVuMeter(activeStream, document.getElementById("sp-practice-vu"));
      recordStop.disabled = false;
      recordStop.textContent = "停止录音";
      micStatus.textContent = "正在录音…";
      timer = window.setInterval(() => {
        if (!isPageActive(owner)) {
          clearTimer();
          return;
        }
        recordTimer.textContent = formatDuration(performance.now() - startedAt);
      }, 250);
    } catch (error) {
      stream?.getTracks().forEach((track) => track.stop());
      stopTracks();
      if (!isPageActive(owner)) return;
      recordStart.disabled = false;
      micStatus.textContent = error.name === "NotAllowedError"
        ? "麦克风权限未允许。请在浏览器地址栏允许本地应用使用麦克风后重试。"
        : (error.message || "无法启动麦克风录音，请检查设备连接。");
    }
  }

  async function uploadRecording() {
    if (!recordedBlob?.size) {
      micStatus.textContent = "没有可上传的录音，请先完成一段录音。";
      return;
    }
    const owner = pageController;
    uploadButton.disabled = true;
    micStatus.textContent = "正在把录音保存到本机…";
    try {
      const savedDraft = await queue.flush();
      if (!isPageActive(owner)) return;
      if (!savedDraft) throw new Error("文字草稿未保存成功，请重试。");
      const mime = recordedBlob.type || "audio/webm";
      const audioFile = new File(
        [recordedBlob],
        `speaking-answer${recordingExtension(mime)}`,
        { type: mime },
      );
      const result = await api.upload(
        `/api/speaking/answers/${encodeURIComponent(answer.id)}/audio`,
        audioFile,
        { durationMs: recordedDurationMs },
      );
      if (!isPageActive(owner)) return;
      answer.audioUrl = result.audioUrl;
      currentTranscriptRaw = "";
      transcriptResult.hidden = true;
      transcribeButton.disabled = !asrStatus.ready;
      const submitAudioBtn = document.getElementById("sp-submit-audio");
      if (submitAudioBtn) submitAudioBtn.disabled = false;
      const savedAudioWrap = document.getElementById("sp-saved-audio");
      savedAudioWrap.innerHTML = `
        <div class="notice ok">录音已保存到本机 · ${formatDuration(result.durationMs)}</div>
        <audio class="sp-record-player" controls preload="metadata" data-speed-control src="${esc(result.audioUrl)}" aria-label="播放本次口语录音"></audio>`;
      attachSpeedControls(savedAudioWrap);
      if (asrStatus.ready) transcribeButton.textContent = "在本机识别录音";
      asrStatusLine.textContent = asrStatus.ready
        ? "录音已保存到本机，可以开始识别。"
        : asrStatus.message;
      micStatus.textContent = "本地录音已保存，可刷新页面后回放。";
      toast("录音已保存在本机。");
    } catch (error) {
      if (!isPageActive(owner)) return;
      uploadButton.disabled = false;
      micStatus.textContent = error.message || "录音上传失败，请重试。";
    }
  }

  async function transcribeRecording() {
    if (!answer.audioUrl || !asrStatus.ready || !transcribeButton) return;
    const owner = pageController;
    const submitAudioBtn = document.getElementById("sp-submit-audio");
    const wasRecordDisabled = recordStart.disabled;
    const wasUploadDisabled = uploadButton.disabled;
    const wasResetDisabled = resetButton.disabled;
    transcribeButton.disabled = true;
    if (!submitted) {
      recordStart.disabled = true;
      uploadButton.disabled = true;
      resetButton.disabled = true;
      if (submitAudioBtn) submitAudioBtn.disabled = true;
    }
    transcribeButton.textContent = "本机识别中…";
    asrStatusLine.textContent = "正在本机处理录音。较长录音可能需要一些时间。";
    let refreshedOnConflict = false;
    let lockedSubmittedTranscript = false;
    try {
      const result = await api.post(
        `/api/speaking/answers/${encodeURIComponent(answer.id)}/transcribe`,
      );
      if (!isPageActive(owner)) return;
      currentTranscriptRaw = result.rawText || "";
      transcriptText.textContent = result.rawText || "未识别到可用语音文本。请试听录音或重新录制。";
      correctedTextarea.value = result.rawText || "";
      correctionStatus.textContent = "新识别原文已保存；旧校对稿已清除。对照录音修改后再保存。";
      transcriptMeta.textContent = `${result.model} · ${result.device}/${result.computeType} · 识别耗时 ${Number(result.elapsedSeconds || 0).toFixed(1)} 秒 · 录音 ${Number(result.durationSeconds || 0).toFixed(1)} 秒`;
      transcriptResult.hidden = false;
      asrStatusLine.textContent = result.rawText
        ? "识别完成，原始文本和片段已保存在本机。请对照录音校对。"
        : "识别完成，但没有得到可用文字。请试听录音或重新录制。";
      if (result.rawText && !submitted && !document.getElementById("sp-copy-transcript")) {
        const copy = document.createElement("button");
        copy.type = "button";
        copy.id = "sp-copy-transcript";
        copy.className = "btn small";
        copy.textContent = "复制到回答草稿";
        copy.addEventListener("click", copyTranscriptToDraft);
        transcriptText.insertAdjacentElement("afterend", copy);
      }
      if (submitted && result.rawText?.trim()) {
        lockedSubmittedTranscript = true;
        transcribeButton.hidden = true;
        if (feedbackSourceSelect && !feedbackSourceSelect.querySelector('option[value="transcriptRaw"]')) {
          const opt = document.createElement("option");
          opt.value = "transcriptRaw";
          opt.textContent = "ASR原始转写";
          feedbackSourceSelect.append(opt);
        }
      }
      toast("本机语音识别完成。");
    } catch (error) {
      if (!isPageActive(owner)) return;
      if (error?.status === 409 && String(error.message || "").includes("录音已更换")) {
        refreshedOnConflict = true;
        toast("录音已更换，请重新识别", "error");
        await cleanup();
        await speakingPracticeView(sessionId, seq);
        return;
      }
      asrStatusLine.textContent = error.message || "本机识别失败，请检查模型设置后重试。";
    } finally {
      if (isPageActive(owner) && !refreshedOnConflict) {
        if (!submitted) {
          recordStart.disabled = wasRecordDisabled;
          uploadButton.disabled = wasUploadDisabled;
          resetButton.disabled = wasResetDisabled;
          if (submitAudioBtn) submitAudioBtn.disabled = !answer.audioUrl;
        }
        if (!lockedSubmittedTranscript) {
          transcribeButton.disabled = false;
          transcribeButton.textContent = submitted ? "重新补转写" : "重新识别录音";
        }
      }
    }
  }

  async function saveTranscriptCorrection() {
    if (!correctedTextarea || !saveCorrectionButton) return;
    const owner = pageController;
    saveCorrectionButton.disabled = true;
    correctionStatus.textContent = "正在保存校对稿…";
    try {
      const saved = await api.put(
        `/api/speaking/answers/${encodeURIComponent(answer.id)}/transcript`,
        { correctedText: correctedTextarea.value },
      );
      if (!isPageActive(owner)) return;
      if (feedbackSourceSelect) {
        const existingOpt = feedbackSourceSelect.querySelector('option[value="transcriptCorrected"]');
        if (saved.correctedText && !existingOpt) {
          const opt = document.createElement("option");
          opt.value = "transcriptCorrected";
          opt.textContent = "ASR人工校对稿";
          feedbackSourceSelect.append(opt);
        } else if (!saved.correctedText && existingOpt) {
          if (feedbackSourceSelect.value === "transcriptCorrected") {
            feedbackSourceSelect.value = "";
            if (feedbackGenerateButton) feedbackGenerateButton.disabled = true;
          }
          existingOpt.remove();
        }
      }
      correctionStatus.textContent = saved.correctedText
        ? "校对稿已保存在本机。原始识别文本和录音保持不变。"
        : "已清除校对稿；原始识别文本仍保留。";
      toast("转写校对稿已保存在本机。");
    } catch (error) {
      if (!isPageActive(owner)) return;
      correctionStatus.textContent = error.message || "校对稿保存失败，请重试。";
    } finally {
      if (isPageActive(owner)) saveCorrectionButton.disabled = false;
    }
  }

  function copyCorrectedToDraft() {
    const text = correctedTextarea?.value || "";
    if (!text.trim()) {
      toast("请先填写校对稿，再复制到回答草稿。", "error");
      return;
    }
    setMode("text");
    textarea.value = text;
    textDirty = true;
    wordCount.textContent = `${countWords(textarea.value)} words`;
    queue.queue({ text: textarea.value }, { immediate: true });
    toast("校对稿已复制到回答草稿；原始转写仍单独保存在本机。");
  }

  async function generateFeedback() {
    const owner = pageController;
    const answerTextSource = feedbackSourceSelect?.value || "";
    if (!answerTextSource) {
      toast("请先选择要交给Codex分析的文本版本。", "error");
      return;
    }
    feedbackGenerateButton.disabled = true;
    feedbackStatus.textContent = "正在请求Codex生成反馈…";
    try {
      await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/report`, {
        answerId: answer.id,
        answerTextSource,
      });
      if (!isPageActive(owner)) return;
      toast("单题反馈已保存在本机。");
      await cleanup();
      await speakingPracticeView(sessionId, seq);
    } catch (error) {
      if (!isPageActive(owner)) return;
      feedbackStatus.textContent = error.message || "Codex反馈请求失败，请检查连接后重试。";
      feedbackGenerateButton.disabled = !feedbackSourceSelect.value;
    }
  }

  async function sendCoachMessage(request) {
    if (!session.report?.id || !coachSendButton) return;
    if (request.message !== undefined && !request.message) {
      toast("请先写下想问教练的问题。", "error");
      coachInput?.focus();
      return;
    }
    const owner = pageController;
    coachSendButton.disabled = true;
    document.querySelectorAll("[data-coach-action]").forEach((button) => { button.disabled = true; });
    coachStatus.textContent = "教练正在回复…";
    try {
      const data = await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/chat`, {
        answerId: answer.id,
        ...request,
      });
      if (!isPageActive(owner)) return;
      const history = document.getElementById("sp-coach-history");
      if (history) {
        history.innerHTML = (data.messages || []).map((item) => `<article class="sp-coach-message ${item.role === "assistant" ? "assistant" : "user"}"><span>${item.role === "assistant" ? "教练" : "你"}</span><p>${esc(item.text || "")}</p></article>`).join("");
        history.scrollTop = history.scrollHeight;
      }
      if (coachInput && request.message !== undefined) coachInput.value = "";
      coachStatus.textContent = "本轮对话已保存在本机。";
    } catch (error) {
      if (!isPageActive(owner)) return;
      coachStatus.textContent = error.message || "教练暂时无法回复，请检查Codex连接后重试。";
    } finally {
      if (isPageActive(owner)) {
        coachSendButton.disabled = false;
        document.querySelectorAll("[data-coach-action]").forEach((button) => { button.disabled = false; });
      }
    }
  }

  async function startRetry() {
    const button = document.getElementById("sp-start-retry");
    const retryStatus = document.getElementById("sp-retry-status");
    if (!button) return;
    const owner = pageController;
    button.disabled = true;
    if (retryStatus) retryStatus.textContent = "正在建立新的练习记录…";
    try {
      const created = await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/retry`, {
        answerId: answer.id,
      });
      if (!isPageActive(owner)) return;
      navigate(`#/speaking/practice/${encodeURIComponent(created.id)}`);
    } catch (error) {
      if (!isPageActive(owner)) return;
      if (retryStatus) retryStatus.textContent = error.message || "暂时无法开始重练，请重试。";
      button.disabled = false;
    }
  }
}
