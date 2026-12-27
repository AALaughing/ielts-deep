import { api } from "../api.js";
import { clearPageController, confirmDialog, esc, isRouteCurrent, mount, navigate, registerPageController, setDocumentTitle, shell, state, toast } from "../ui.js";
import { attachVuMeter } from "./audio_tools.js";

function findLocalEnglishVoice() {
  if (!window.speechSynthesis) return null;
  return window.speechSynthesis.getVoices().find((voice) =>
    voice.localService && /^en(-|_|$)/i.test(voice.lang || "")
  ) || null;
}

function recordingExtension(mime) {
  const type = (mime || "").split(";", 1)[0].toLowerCase();
  return ({ "audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/wav": ".wav" })[type] || ".webm";
}

export async function speakingExamView(sessionId, instanceToken, seq = state.routeSeq) {
  setDocumentTitle("口语模考");
  if (!instanceToken) throw new Error("模考启动凭证缺失；请从考前检查页重新进入。");
  const opened = await api.get(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/exam?instance=${encodeURIComponent(instanceToken)}`);
  if (!isRouteCurrent(seq)) return;
  const session = opened.session;
  let examState = opened.state;
  let remainingSeconds = opened.remainingSeconds;
  let clockStartedAt = performance.now();
  let activeStream = null;
  let recorder = null;
  let vuHandle = null;
  let recordingStartedAt = 0;
  let chunks = [];
  let timer = null;
  let eventPending = false;
  let cleanupStarted = false;
  let discardRecordingOnStop = false;
  let examCompleted = false;
  let micRequestId = 0;
  let playbackToken = 0;
  let stoppingAnswer = false;
  let pageController = null;
  const isPageActive = (owner) => !cleanupStarted && (!owner || state.activePage === owner) && isRouteCurrent(seq);
  let localVoice = findLocalEnglishVoice();
  const refreshVoice = () => {
    localVoice = findLocalEnglishVoice() || localVoice;
  };
  window.speechSynthesis?.addEventListener?.("voiceschanged", refreshVoice);
  const getLocalVoice = () => {
    refreshVoice();
    return localVoice;
  };
  const promptAudio = new Map((opened.preflight.preparedQuestions || []).map((item) => [item.answerId, item.questionAudioUrl]));

  mount(shell("speaking", `
    <div class="sp-exam-page">
      <header class="sp-exam-header">
        <div><div class="eyebrow">口语模考</div><h1>口语模考</h1><p id="sp-exam-status" class="small muted">正在准备考官声音…</p></div>
        <div class="sp-exam-clock" aria-live="polite"><span id="sp-exam-clock-label">Part 1 剩余时间</span><strong id="sp-exam-clock">05:00</strong></div>
      </header>
      <main class="sp-exam-main card">
        <div class="sp-exam-examiner" aria-hidden="true"><div class="sp-exam-avatar">E</div><span>Examiner</span></div>
        <div id="sp-exam-instruction" class="sp-exam-instruction" aria-live="polite">请听考官提问。</div>
        <section id="sp-exam-cue" class="sp-exam-cue" hidden></section>
        <div id="sp-exam-vu" class="vu-meter" hidden></div>
        <audio id="sp-exam-audio" preload="auto" hidden></audio>
        <div class="sp-exam-controls">
          <button id="sp-exam-finish-answer" class="btn primary" type="button" hidden>我说完了</button>
          <button id="sp-exam-abort" class="btn" type="button">结束本场</button>
        </div>
      </main>
      <p class="sp-exam-note">模考中不会显示 Part 1/3 题目文字、答案或纠错提示。每段录音保存后才进入下一题。</p>
    </div>
  `));
  const statusLine = document.getElementById("sp-exam-status");
  const instruction = document.getElementById("sp-exam-instruction");
  const clock = document.getElementById("sp-exam-clock");
  const clockLabel = document.getElementById("sp-exam-clock-label");
  const cueCard = document.getElementById("sp-exam-cue");
  const finishButton = document.getElementById("sp-exam-finish-answer");
  const abortButton = document.getElementById("sp-exam-abort");
  const player = document.getElementById("sp-exam-audio");
  let prepNotesDraft = session.answers[session.plan.p1Questions.length]?.prepNotes || "";
  let prepNotesSaved = prepNotesDraft;
  let prepNotesSaveTimer = null;
  let prepNotesSavePromise = null;

  const updatePrepNotesStatus = (message) => {
    const line = document.getElementById("sp-p2-notes-status");
    if (line) line.textContent = message;
  };
  const savePrepNotes = async () => {
    const answer = session.answers[session.plan.p1Questions.length];
    if (!answer || prepNotesDraft === prepNotesSaved) return;
    if (prepNotesSavePromise) {
      await prepNotesSavePromise;
      if (prepNotesDraft !== prepNotesSaved) return savePrepNotes();
      return;
    }
    const text = prepNotesDraft;
    updatePrepNotesStatus("正在保存到本机…");
    prepNotesSavePromise = api.put(
      `/api/speaking/sessions/${encodeURIComponent(sessionId)}/prep-notes`,
      { answerId: answer.id, text },
    ).then(() => {
      prepNotesSaved = text;
      updatePrepNotesStatus(prepNotesDraft === prepNotesSaved ? "笔记已保存到本机。" : "有新内容待保存…");
    }).finally(() => {
      prepNotesSavePromise = null;
    });
    await prepNotesSavePromise;
    if (prepNotesDraft !== prepNotesSaved) return savePrepNotes();
  };
  const renderCueCard = (includeNotes = false, notesReadOnly = false, prepHint = false) => {
    const card = session.answers[examState.currentOrdinal]?.questionSnapshot;
    const cue = Array.isArray(card?.cue) ? card.cue : [];
    const notes = includeNotes
      ? `<label class="sp-exam-notes-label" for="sp-p2-notes">准备笔记 <span class="small muted">仅保存在本机${notesReadOnly ? " · 作答时可查看" : " · 自动保存"}</span></label><textarea id="sp-p2-notes" class="sp-exam-notes" maxlength="2000" ${notesReadOnly ? "readonly" : ""} placeholder="记录关键词或结构，不必写完整句子。">${esc(prepNotesDraft)}</textarea><span id="sp-p2-notes-status" class="small muted sp-exam-notes-status">${prepNotesDraft === prepNotesSaved ? "笔记已保存到本机。" : "有新内容待保存…"}</span>`
      : "";
    const hint = prepHint ? '<p class="small muted">可以使用纸笔列要点；请勿开始口头作答。</p>' : "";
    cueCard.innerHTML = `<div class="eyebrow">Part 2 · Cue Card</div><h2>${esc(card?.prompt || "")}</h2>${cue.length ? `<ul>${cue.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}${notes}${hint}`;
    cueCard.hidden = false;
    const notesInput = document.getElementById("sp-p2-notes");
    notesInput?.addEventListener("input", () => {
      prepNotesDraft = notesInput.value;
      updatePrepNotesStatus("有新内容待保存…");
      if (prepNotesSaveTimer !== null) window.clearTimeout(prepNotesSaveTimer);
      prepNotesSaveTimer = window.setTimeout(() => {
        prepNotesSaveTimer = null;
        void savePrepNotes().catch((error) => updatePrepNotesStatus(error.message || "笔记保存失败。"));
      }, 300);
    });
  };

  const stopTracks = () => {
    vuHandle?.stop();
    vuHandle = null;
    activeStream?.getTracks().forEach((track) => track.stop());
    activeStream = null;
  };
  const clockLabelForStage = () => {
    if (examState.stage.startsWith("P1_")) return "Part 1 剩余时间";
    if (examState.stage === "P2_PREP") return "Part 2 准备时间";
    if (examState.stage === "P2_TALK") return "Part 2 独白剩余时间";
    if (examState.stage.startsWith("P2_")) return "Part 2 剩余时间";
    if (examState.stage.startsWith("P3_")) return "Part 3 剩余时间";
    return "本阶段时间";
  };
  const updateClock = () => {
    if (cleanupStarted || !isRouteCurrent(seq)) return;
    clockLabel.textContent = clockLabelForStage();
    if (remainingSeconds === null || remainingSeconds === undefined) {
      clock.textContent = "—";
      return;
    }
    const remainingMs = Math.max(0, remainingSeconds * 1000 - (performance.now() - clockStartedAt));
    const remaining = Math.ceil(remainingMs / 1000);
    clock.textContent = `${String(Math.floor(remaining / 60)).padStart(2, "0")}:${String(remaining % 60).padStart(2, "0")}`;
    if (
      remainingMs <= 250
      && ["P1_ANSWER", "P2_TALK", "P2_CLOSE_ANSWER", "P3_ANSWER"].includes(examState.stage)
      && recorder?.state === "recording"
    ) {
      void stopAndSaveAnswer();
    }
    if (remainingMs <= 0 && examState.stage === "P2_PREP" && !eventPending) {
      void sendEvent("prep_ended");
    }
    if (
      remainingMs <= 0
      && ["P1_ASK", "P2_INSTRUCT", "P2_BEGIN", "P2_CLOSE_ASK", "P3_ASK"].includes(examState.stage)
      && !eventPending
    ) {
      playbackToken += 1;
      player.onended = null;
      player.onerror = null;
      try { player.pause(); } catch { /* ignore */ }
      window.speechSynthesis?.cancel();
      void sendEvent("audio_ended");
    }
  };
  const setTimer = (seconds) => {
    remainingSeconds = seconds;
    clockStartedAt = performance.now();
    if (timer !== null) window.clearInterval(timer);
    timer = seconds === null || seconds === undefined ? null : window.setInterval(updateClock, 100);
    updateClock();
  };

  let prepRetryTimer = null;
  const sendEvent = async (type, answerId, prepAttempt = 0) => {
    if (eventPending || cleanupStarted || !isRouteCurrent(seq)) return;
    eventPending = true;
    try {
      if (type === "prep_ended") {
        if (prepNotesSaveTimer !== null) window.clearTimeout(prepNotesSaveTimer);
        prepNotesSaveTimer = null;
        await savePrepNotes();
        if (cleanupStarted || !isRouteCurrent(seq)) return;
      }
      const body = { type, expectedStateId: examState.stateId };
      if (answerId) body.answerId = answerId;
      const result = await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/event`, body);
      if (cleanupStarted || !isRouteCurrent(seq)) return;
      examState = result.state;
      if (examState.stage === "COMPLETE") examCompleted = true;
      setTimer(result.remainingSeconds);
      await applyState();
    } catch (error) {
      if (cleanupStarted || !isRouteCurrent(seq)) return;
      const msg = String(error?.message || "");
      if (
        type === "prep_ended"
        && error?.status === 409
        && msg.includes("preparation time")
        && prepAttempt < 6
        && !cleanupStarted
      ) {
        eventPending = false;
        prepRetryTimer = window.setTimeout(() => {
          prepRetryTimer = null;
          void sendEvent("prep_ended", undefined, prepAttempt + 1);
        }, 300);
        return;
      }
      statusLine.textContent = msg || "考试状态保存失败；请结束本场并保留已保存录音。";
      await abortSession(false);
    } finally {
      eventPending = false;
    }
  };

  const speakLocally = (text, onEnded, token) => {
    const voice = getLocalVoice();
    if (!voice || !window.speechSynthesis) {
      statusLine.textContent = "没有可用的本机英语语音，不能继续模考。";
      void abortSession(false);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    utterance.onend = () => {
      if (token === playbackToken) onEnded();
    };
    utterance.onerror = () => {
      if (token !== playbackToken || cleanupStarted || !isRouteCurrent(seq)) return;
      statusLine.textContent = "考官语音播放失败，本场已停止。";
      void abortSession(false);
    };
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  };

  const playAudio = (url, fallbackText) => {
    const token = ++playbackToken;
    let finished = false;
    const complete = () => {
      if (finished || cleanupStarted || token !== playbackToken || !isRouteCurrent(seq)) return;
      finished = true;
      player.onended = null;
      void sendEvent("audio_ended");
    };
    if (url) {
      player.src = url;
      player.onended = complete;
      player.onerror = () => {
        if (token !== playbackToken || cleanupStarted || !isRouteCurrent(seq)) return;
        statusLine.textContent = "本地题目录音无法播放，本场已停止。";
        void abortSession(false);
      };
      player.play().catch(() => {
        if (token !== playbackToken || cleanupStarted || !isRouteCurrent(seq)) return;
        statusLine.textContent = "浏览器阻止了考官声音播放，请检查声音输出设备。";
        void abortSession(false);
      });
    } else {
      speakLocally(fallbackText, complete, token);
    }
  };

  const startRecording = async () => {
    if (typeof MediaRecorder === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      statusLine.textContent = "此浏览器无法录音，本场模考已停止。";
      await abortSession(false);
      return;
    }
    const owner = pageController;
    const ticket = ++micRequestId;
    let stream = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (
        !isPageActive(owner)
        || ticket !== micRequestId
        || !["P1_ANSWER", "P2_TALK", "P2_CLOSE_ANSWER", "P3_ANSWER"].includes(examState.stage)
      ) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      activeStream = stream;
      stoppingAnswer = false;
      const supported = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"]
        .find((type) => MediaRecorder.isTypeSupported?.(type));
      recorder = supported ? new MediaRecorder(activeStream, { mimeType: supported }) : new MediaRecorder(activeStream);
      chunks = [];
      recordingStartedAt = performance.now();
      recorder.addEventListener("dataavailable", (event) => { if (event.data?.size) chunks.push(event.data); });
      recorder.addEventListener("stop", () => {
        if (!discardRecordingOnStop && isPageActive(owner)) void uploadStoppedAnswer();
      }, { once: true });
      recorder.addEventListener("error", () => {
        stopTracks();
        if (!isPageActive(owner)) return;
        statusLine.textContent = "录音设备发生错误，本场已停止。";
        void abortSession(false);
      }, { once: true });
      recorder.start();
      vuHandle = attachVuMeter(activeStream, document.getElementById("sp-exam-vu"));
      statusLine.textContent = "正在录制回答。说完后点击“我说完了”。";
      finishButton.hidden = false;
      finishButton.disabled = false;
    } catch (error) {
      stream?.getTracks().forEach((track) => track.stop());
      stopTracks();
      if (!isPageActive(owner)) return;
      statusLine.textContent = error.name === "NotAllowedError"
        ? "麦克风权限不可用，本场已停止。"
        : (error.message || "无法启动录音，本场已停止。");
      await abortSession(false);
    }
  };

  const stopAndSaveAnswer = () => {
    if (stoppingAnswer || cleanupStarted || recorder?.state !== "recording") return;
    stoppingAnswer = true;
    finishButton.disabled = true;
    finishButton.hidden = true;
    statusLine.textContent = "正在保存本段录音…";
    try {
      recorder.stop();
    } catch (error) {
      stoppingAnswer = false;
      stopTracks();
      statusLine.textContent = error.message || "录音停止失败。";
    }
  };

  async function uploadStoppedAnswer() {
    stopTracks();
    const durationMs = Math.max(1, Math.round(performance.now() - recordingStartedAt));
    const blob = new Blob(chunks, { type: recorder?.mimeType || "audio/webm" });
    const answerId = examState.currentAnswerId;
    if (!answerId || !blob.size) {
      statusLine.textContent = "本段没有可保存的录音，本场已停止。";
      await abortSession(false);
      return;
    }
    const file = new File([blob], `speaking-${answerId}${recordingExtension(blob.type)}`, { type: blob.type || "audio/webm" });
    try {
      await api.upload(`/api/speaking/answers/${encodeURIComponent(answerId)}/audio`, file, { durationMs });
      await sendEvent("answer_saved", answerId);
    } catch (error) {
      statusLine.textContent = error.message || "录音保存失败，本场已停止。";
      await abortSession(false);
    }
  }

  async function applyState() {
    finishButton.hidden = true;
    cueCard.hidden = true;
    const stage = examState.stage;
    if (["P1_INTRO", "P1_ASK", "P2_INSTRUCT", "P2_BEGIN", "P2_CLOSE_ASK", "P3_INTRO", "P3_ASK"].includes(stage)) {
      statusLine.textContent = stage === "P1_ASK" ? "考官正在提问。" : "考官正在说话。";
      instruction.textContent = "请听考官提问。";
      let text = examState.guidePrompt || "";
      let url = null;
      if (stage === "P1_ASK" || stage === "P2_CLOSE_ASK" || stage === "P3_ASK") {
        const answer = session.answers[examState.currentOrdinal];
        text = answer?.questionSnapshot?.prompt || "";
        url = answer ? promptAudio.get(answer.id) : null;
      }
      if (stage === "P2_INSTRUCT") {
        const card = session.answers[examState.currentOrdinal]?.questionSnapshot;
        const cue = Array.isArray(card?.cue) ? card.cue : [];
        cueCard.innerHTML = `<div class="eyebrow">Part 2 · Cue Card</div><h2>${esc(card?.prompt || "")}</h2>${cue.length ? `<ul>${cue.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}<p class="small muted">准备时间结束后，考官会提示你开始作答。可使用纸笔列要点。</p>`;
        cueCard.hidden = false;
        instruction.textContent = "请看题卡并听考官说明。";
        statusLine.textContent = "Part 1 已完成，接下来有 1 分钟准备时间。";
      } else if (stage === "P2_BEGIN") {
        renderCueCard(true, true);
        instruction.textContent = "请准备开始作答。";
        statusLine.textContent = "考官正在提示你开始。";
      } else if (stage === "P2_CLOSE_ASK") {
        instruction.textContent = "请听考官的简短追问。";
        statusLine.textContent = "Part 2 结束追问。";
      }
      playAudio(url, text);
      return;
    }
    if (stage === "P2_PREP") {
      renderCueCard(true, false, true);
      instruction.textContent = "准备你的 Part 2 独白。";
      statusLine.textContent = "准备时间为 1 分钟，结束后会自动开始录音。";
      return;
    }
    if (stage === "P2_TALK") {
      renderCueCard(true, true);
      instruction.textContent = "请围绕题卡连续作答，最多 2 分钟。";
      statusLine.textContent = "正在准备 Part 2 录音…";
      await startRecording();
      return;
    }
    if (stage === "P1_ANSWER") {
      instruction.textContent = "请用英语回答。";
      statusLine.textContent = "正在准备本段录音…";
      await startRecording();
      return;
    }
    if (stage === "P2_CLOSE_ANSWER") {
      instruction.textContent = "请用英语简短回答。";
      statusLine.textContent = "正在准备追问录音…";
      await startRecording();
      return;
    }
    if (stage === "P3_ANSWER") {
      instruction.textContent = "请用英语回答考官关于该话题的延伸问题。";
      statusLine.textContent = "正在准备 Part 3 录音…";
      await startRecording();
      return;
    }
    if (stage === "COMPLETE") {
      instruction.textContent = "本场三个部分均已完成。";
      statusLine.textContent = "模考已完成。系统没有自动生成分数。";
      abortButton.textContent = "返回口语练习";
      const endingVoice = getLocalVoice();
      if (endingVoice && window.speechSynthesis) {
        const ending = new SpeechSynthesisUtterance(examState.guidePrompt || "Thank you. That is the end of the speaking test.");
        ending.voice = endingVoice;
        ending.lang = endingVoice.lang;
        ending.onend = () => { statusLine.textContent = "模考完成；全部已答录音保存在本机。"; };
        ending.onerror = () => { statusLine.textContent = "模考已完成；全部已答录音保存在本机。"; };
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(ending);
      }
      return;
    }
    instruction.textContent = stage === "ABORTED" ? "本场模考已结束。" : "当前模考阶段正在接入。";
    statusLine.textContent = stage === "ABORTED"
      ? "此场已标记为中止，已保存的录音仍保留。"
      : `当前阶段：${stage}`;
  }

  const abortSession = async (confirm = true) => {
    if (confirm && !window.confirm("结束本场模考吗？已经保存的回答会保留，当前未保存录音可能丢失。")) return false;
    micRequestId += 1;
    playbackToken += 1;
    if (examState.stage === "P2_PREP") {
      if (prepNotesSaveTimer !== null) window.clearTimeout(prepNotesSaveTimer);
      prepNotesSaveTimer = null;
      await savePrepNotes().catch(() => null);
    }
    if (recorder?.state === "recording") {
      discardRecordingOnStop = true;
      try { recorder.stop(); } catch { /* media track is released below */ }
    }
    stopTracks();
    try { await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/abort`, {}); } catch { /* page cleanup is best effort */ }
    cleanup();
    toast("本场模考已结束；已保存回答仍在本机。");
    navigate("#/speaking");
    return true;
  };

  const clearRouterHooks = () => {
    clearPageController(pageController);
    pageController = null;
    if (state.speakingSessionId === sessionId) state.speakingSessionId = null;
    if (state.speakingLeave === onLeaveRoute) state.speakingLeave = null;
    if (state.speakingCleanup === cleanup) state.speakingCleanup = null;
    state.speakingExamHash = null;
  };

  const cleanup = () => {
    if (cleanupStarted) return;
    cleanupStarted = true;
    micRequestId += 1;
    playbackToken += 1;
    clearRouterHooks();
    if (timer !== null) window.clearInterval(timer);
    timer = null;
    if (prepRetryTimer !== null) window.clearTimeout(prepRetryTimer);
    prepRetryTimer = null;
    if (prepNotesSaveTimer !== null) window.clearTimeout(prepNotesSaveTimer);
    prepNotesSaveTimer = null;
    if (recorder?.state === "recording") {
      discardRecordingOnStop = true;
      try { recorder.stop(); } catch { /* release stream below */ }
    }
    stopTracks();
    player.pause();
    player.removeAttribute("src");
    window.speechSynthesis?.cancel();
    window.speechSynthesis?.removeEventListener?.("voiceschanged", refreshVoice);
    window.removeEventListener("beforeunload", onBeforeUnload);
  };
  const onBeforeUnload = () => {
    if (session.status === "running" && !examCompleted) {
      navigator.sendBeacon?.(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/abort`, new Blob(["{}"], { type: "application/json" }));
    }
    cleanup();
  };
  const onLeaveRoute = async () => {
    if (!examCompleted) {
      const ok = await confirmDialog(
        "离开口语模考？",
        "离开当前页面会中止本场严格模考，不能续考。已经保存的回答录音仍会保留在本机。",
        { okLabel: "中止并离开", danger: true },
      );
      if (!ok) return false;
    }
    if (examState.stage === "P2_PREP") {
      if (prepNotesSaveTimer !== null) window.clearTimeout(prepNotesSaveTimer);
      prepNotesSaveTimer = null;
      await savePrepNotes().catch(() => null);
    }
    if (!examCompleted) {
      await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/abort`, {}).catch(() => null);
    }
    cleanup();
    return true;
  };
  window.addEventListener("beforeunload", onBeforeUnload, { once: true });
  finishButton.addEventListener("click", stopAndSaveAnswer);
  abortButton.addEventListener("click", () => {
    if (!examCompleted) {
      void abortSession(true);
      return;
    }
    cleanup();
    toast("模考已完成，全部已答录音保存在本机。", "success");
    navigate("#/speaking");
  });

  state.speakingSessionId = sessionId;
  state.speakingExamHash = location.hash;
  state.speakingLeave = null;
  state.speakingCleanup = null;
  pageController = registerPageController({
    id: "speaking-exam",
    matchPath: (p) => p === `/speaking/exam/${sessionId}`,
    restoreHash: state.speakingExamHash,
    beforeLeave: onLeaveRoute,
    destroy: cleanup,
  });
  setTimer(remainingSeconds);
  await applyState();
}
