import { api } from "../api.js";
import { clearPageController, esc, isRouteCurrent, mount, navigate, registerPageController, setDocumentTitle, shell, state, toast } from "../ui.js";
import { attachVuMeter } from "./audio_tools.js";

function localEnglishVoice() {
  if (!window.speechSynthesis) return null;
  return window.speechSynthesis.getVoices().find((voice) =>
    voice.localService && /^en(-|_|$)/i.test(voice.lang || "")
  ) || null;
}

export async function speakingPreflightView(sessionId, seq = state.routeSeq) {
  setDocumentTitle("模考考前检查");
  const [session, preflight] = await Promise.all([
    api.get(`/api/speaking/sessions/${encodeURIComponent(sessionId)}`),
    api.get(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/preflight`),
  ]);
  if (!isRouteCurrent(seq)) return;
  if (session.mode !== "mock") {
    mount(shell("speaking", '<div class="empty">这个会话不是模考。<a href="#/speaking/sets">返回模考套题</a></div>'));
    return;
  }

  const questions = preflight.preparedQuestions || [];
  const sourceAudio = questions.filter((item) => item.questionAudioUrl);
  const fallbackCount = questions.length - sourceAudio.length;
  let voice = localEnglishVoice();
  let voiceReady = Boolean(voice);
  let soundPlayed = false;
  let soundConfirmed = false;
  let micRecorded = false;
  let micPlaybackConfirmed = false;
  let micPlaybackEnded = false;
  let activeStream = null;
  let recorder = null;
  let vuHandle = null;
  let chunks = [];
  let previewUrl = null;
  let audioSourcesLoaded = 0;
  let recordingStarted = 0;
  let cleanupStarted = false;
  let micRequestId = 0;
  let pageController = null;
  const isPageActive = (owner) => !cleanupStarted && (!owner || state.activePage === owner) && isRouteCurrent(seq);

  let preflightReady = Boolean(preflight.preflightReady);
  mount(shell("speaking", `
    <div class="page-head">
      <div><div class="eyebrow">口语模考</div><h1>模考考前检查</h1><div class="sub">先确认题目声音、本机英语语音和麦克风回放，再开始模考。</div></div>
      <a class="btn" href="#/speaking/sets">返回模考套题</a>
    </div>
    <section class="card sp-preflight-card">
      <div class="row-between"><div><h2>${esc(preflight.setTitle)}</h2><p class="small muted">${questions.length} 个按固定顺序保存的问题位置；预检页不会展示考题全文或范文。</p></div><span class="badge">${preflightReady ? "检查已完成" : "尚未开考"}</span></div>
      <div class="sp-preflight-checks">
        <article class="sp-preflight-step">
          <h3>1. 题目语音准备</h3>
          <p id="sp-question-audio-status" class="small muted">正在检查 ${sourceAudio.length} 条题库录音，其余 ${fallbackCount} 条将使用本机英语语音。</p>
          <div class="sp-preflight-progress"><span id="sp-question-audio-count">0 / ${sourceAudio.length} 条题库录音已加载</span></div>
        </article>
        <article class="sp-preflight-step">
          <h3>2. 播放声音测试</h3>
          <p id="sp-voice-status" class="small muted">${voiceReady ? `找到本机英语语音：${esc(voice.name)}（${esc(voice.lang)}）` : "正在检查本机英语语音…"}</p>
          <div class="row"><button id="sp-play-sound-check" class="btn" type="button" ${voiceReady ? "" : "disabled"}>播放声音测试</button><button id="sp-confirm-sound" class="btn small" type="button" disabled>我听清了</button><span id="sp-sound-confirmed" class="small muted" role="status"></span></div>
        </article>
        <article class="sp-preflight-step">
          <h3>3. 麦克风短录与回放</h3>
          <p id="sp-mic-status" class="small muted">点击开始后录制一段短音频；录音只在本机内存试听，不上传。</p>
          <div class="row"><button id="sp-mic-start" class="btn" type="button">开始试录</button><button id="sp-mic-stop" class="btn" type="button" disabled>停止并试听</button></div>
          <div id="sp-preflight-vu" class="vu-meter" hidden></div>
          <audio id="sp-mic-preview" class="sp-record-player" controls preload="metadata" hidden aria-label="试听考前测试录音"></audio>
          <div class="row"><button id="sp-confirm-mic" class="btn small" type="button" disabled>我听到了自己的录音</button><span id="sp-mic-confirmed" class="small muted" role="status"></span></div>
        </article>
      </div>
      <div class="sp-preflight-footer"><span id="sp-preflight-result" class="small muted" role="status">请逐项完成检查。麦克风或声音设备不可用时，模考不会开始。</span><button id="sp-preflight-finish" class="btn primary" type="button" disabled>${preflightReady ? "进入考试" : "确认完成，进入考试"}</button></div>
      <p class="small muted">模考中的题目回答会保存为本地录音。考前试听文件关闭页面后清除，不会写入你的练习记录。</p>
    </section>
  `));

  const audioStatus = document.getElementById("sp-question-audio-status");
  const audioCount = document.getElementById("sp-question-audio-count");
  const voiceStatus = document.getElementById("sp-voice-status");
  const playSoundButton = document.getElementById("sp-play-sound-check");
  const confirmSoundButton = document.getElementById("sp-confirm-sound");
  const soundConfirmedLine = document.getElementById("sp-sound-confirmed");
  const micStatus = document.getElementById("sp-mic-status");
  const micStartButton = document.getElementById("sp-mic-start");
  const micStopButton = document.getElementById("sp-mic-stop");
  const micPreview = document.getElementById("sp-mic-preview");
  const confirmMicButton = document.getElementById("sp-confirm-mic");
  const micConfirmedLine = document.getElementById("sp-mic-confirmed");
  const finishButton = document.getElementById("sp-preflight-finish");
  const resultLine = document.getElementById("sp-preflight-result");

  const stopTracks = () => {
    vuHandle?.stop();
    vuHandle = null;
    activeStream?.getTracks().forEach((track) => track.stop());
    activeStream = null;
  };
  let cleanup = () => {};
  state.speakingCleanup = null;
  pageController = registerPageController({
    id: "speaking-preflight",
    destroy: () => cleanup(),
  });
  const readiness = () => {
    if (!isPageActive(pageController)) return;
    const audioReady = audioSourcesLoaded === sourceAudio.length && preflight.missingQuestionAudio === 0;
    const deviceChecksReady = preflightReady
      ? audioReady && voiceReady
      : audioReady && voiceReady && soundPlayed && soundConfirmed && micRecorded && micPlaybackConfirmed;
    finishButton.disabled = !deviceChecksReady;
    if (preflightReady && deviceChecksReady) {
      finishButton.textContent = "进入考试";
      resultLine.textContent = "之前的考前检查已保存；本机题目声音仍可用。";
    }
    if (audioStatus) {
      audioStatus.textContent = audioReady
        ? `题目语音已准备：${sourceAudio.length} 条题库录音，${fallbackCount} 条使用本机英语语音。`
        : `可用 ${audioSourcesLoaded} / ${sourceAudio.length} 条题库录音；请检查缺失文件。`;
    }
    if (!finishButton.disabled) resultLine.textContent = "设备检查通过。确认后保存本次准备状态，进入模考。";
  };

  const loadSourceAudio = async (item) => {
    if (!isPageActive(pageController)) return;
    const audio = new Audio();
    audio.preload = "auto";
    audio.src = item.questionAudioUrl;
    audio.load();
    try {
      await new Promise((resolve, reject) => {
        if (audio.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA) return resolve();
        const timer = window.setTimeout(() => reject(new Error("加载超时")), 15000);
        audio.addEventListener("canplaythrough", () => { window.clearTimeout(timer); resolve(); }, { once: true });
        audio.addEventListener("error", () => { window.clearTimeout(timer); reject(new Error("音频不可用")); }, { once: true });
      });
      if (!isPageActive(pageController)) return;
      audioSourcesLoaded += 1;
    } catch {
      if (!isPageActive(pageController)) return;
      // An unavailable source recording is not silently substituted during strict mock.
    }
    audioCount.textContent = `${audioSourcesLoaded} / ${sourceAudio.length} 条题库录音已加载`;
    readiness();
  };
  if (preflight.missingQuestionAudio) {
    audioStatus.textContent = `有 ${preflight.missingQuestionAudio} 条题库录音文件不存在；请返回题库检查本地资料，不能带着缺失题目开始。`;
  } else {
    await Promise.all(sourceAudio.map(loadSourceAudio));
    if (!isPageActive(pageController)) return;
    if (!sourceAudio.length) readiness();
  }

  const updateVoice = () => {
    if (!isPageActive(pageController)) return;
    voice = localEnglishVoice();
    voiceReady = Boolean(voice);
    playSoundButton.disabled = !voiceReady;
    voiceStatus.textContent = voiceReady
      ? `找到本机英语语音：${voice.name}（${voice.lang}）`
      : "没有找到可用的本机英语语音。请在系统中安装英语语音后重试。";
    readiness();
  };
  window.speechSynthesis?.addEventListener?.("voiceschanged", updateVoice);
  updateVoice();

  playSoundButton.addEventListener("click", () => {
    if (!voice || !isPageActive(pageController)) return;
    const owner = pageController;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance("This is a local audio check. If you can hear me clearly, the speaking test audio is ready.");
    utterance.voice = voice;
    utterance.lang = voice.lang;
    utterance.onend = () => {
      if (!isPageActive(owner)) return;
      soundPlayed = true;
      confirmSoundButton.disabled = false;
      soundConfirmedLine.textContent = "测试语音已播放，请确认实际听清。";
      readiness();
    };
    utterance.onerror = () => {
      if (!isPageActive(owner)) return;
      soundPlayed = false;
      soundConfirmedLine.textContent = "系统语音播放失败，请检查输出设备。";
      readiness();
    };
    window.speechSynthesis.speak(utterance);
    soundConfirmedLine.textContent = "正在播放本机语音测试…";
  });
  confirmSoundButton.addEventListener("click", () => {
    soundConfirmed = true;
    confirmSoundButton.disabled = true;
    soundConfirmedLine.textContent = "已确认听清本机英语语音。";
    readiness();
  });

  micStartButton.addEventListener("click", async () => {
    if (typeof MediaRecorder === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      micStatus.textContent = "浏览器不支持本机录音。请使用支持麦克风的桌面浏览器打开应用。";
      return;
    }
    const owner = pageController;
    const ticket = ++micRequestId;
    micStartButton.disabled = true;
    micStatus.textContent = "等待你允许访问麦克风…";
    let stream = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!isPageActive(owner) || ticket !== micRequestId) {
        stream.getTracks().forEach((track) => track.stop());
        if (isPageActive(owner)) micStartButton.disabled = false;
        return;
      }
      activeStream = stream;
      const formats = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
      const mimeType = formats.find((type) => MediaRecorder.isTypeSupported?.(type));
      recorder = mimeType ? new MediaRecorder(activeStream, { mimeType }) : new MediaRecorder(activeStream);
      chunks = [];
      recordingStarted = performance.now();
      recorder.addEventListener("dataavailable", (event) => { if (event.data?.size) chunks.push(event.data); });
      recorder.addEventListener("stop", () => {
        if (!isPageActive(owner)) return;
        stopTracks();
        const duration = performance.now() - recordingStarted;
        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        micStartButton.disabled = false;
        micStopButton.disabled = true;
        if (blob.size === 0 || duration < 500) {
          micRecorded = false;
          micStatus.textContent = "没有录到足够长的声音。请重新录制至少一秒。";
          readiness();
          return;
        }
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        previewUrl = URL.createObjectURL(blob);
        micPreview.src = previewUrl;
        micPreview.hidden = false;
        confirmMicButton.disabled = false;
        micRecorded = true;
        micPlaybackConfirmed = false;
        micPlaybackEnded = false;
        micStatus.textContent = `短录完成，${(duration / 1000).toFixed(1)} 秒。请试听后确认。`;
        readiness();
      }, { once: true });
      recorder.addEventListener("error", () => {
        stopTracks();
        if (!isPageActive(owner)) return;
        micStartButton.disabled = false;
        micStopButton.disabled = true;
        micStatus.textContent = "浏览器录音失败，请检查设备权限或改用文字练习。";
      }, { once: true });
      recorder.start();
      vuHandle = attachVuMeter(activeStream, document.getElementById("sp-preflight-vu"));
      micStopButton.disabled = false;
      micStatus.textContent = "正在录制考前短音频…说一句话后点“停止并试听”。";
    } catch (error) {
      stream?.getTracks().forEach((track) => track.stop());
      stopTracks();
      if (!isPageActive(owner)) return;
      micStartButton.disabled = false;
      micStatus.textContent = error.name === "NotAllowedError"
        ? "没有麦克风权限。允许浏览器访问后再试；不开启麦克风就不能开始模考。"
        : (error.message || "无法访问麦克风，请检查输入设备。" );
    }
  });
  micStopButton.addEventListener("click", () => {
    if (recorder?.state === "recording") recorder.stop();
  });
  confirmMicButton.addEventListener("click", () => {
    if (!micPreview.paused && !micPreview.ended) {
      micStatus.textContent = "请先听完回放，再确认听到了自己的录音。";
      return;
    }
    if (!micPlaybackEnded) {
      micStatus.textContent = "请先完整播放一遍，再确认麦克风工作正常。";
      return;
    }
    micPlaybackConfirmed = true;
    confirmMicButton.disabled = true;
    micConfirmedLine.textContent = "已确认短录回放可听见。";
    readiness();
  });
  micPreview.addEventListener("ended", () => {
    micPlaybackEnded = true;
    micStatus.textContent = "回放结束。确认你听到了自己的声音后继续。";
  });

  finishButton.addEventListener("click", async () => {
    const owner = pageController;
    if (preflightReady) {
      finishButton.disabled = true;
      resultLine.textContent = "正在进入模考…";
      try {
        const started = await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/start`, {});
        if (!isPageActive(owner)) return;
        navigate(`#/speaking/exam/${encodeURIComponent(sessionId)}?instance=${encodeURIComponent(started.instanceToken)}`);
      } catch (error) {
        if (!isPageActive(owner)) return;
        resultLine.textContent = error.message || "无法开始模考。请重新创建会话并检查预检状态。";
        finishButton.disabled = false;
      }
      return;
    }
    finishButton.disabled = true;
    resultLine.textContent = "正在保存考前检查…";
    try {
      await api.post(`/api/speaking/sessions/${encodeURIComponent(sessionId)}/preflight`, {
        soundCheckPlayed: soundPlayed,
        soundConfirmed,
        micRecorded,
        micPlaybackConfirmed,
        localEnglishVoice: voiceReady,
        preparedAnswerIds: questions.map((item) => item.answerId),
      });
      if (!isPageActive(owner)) return;
      preflightReady = true;
      resultLine.textContent = "考前检查完成。现在可以开始这场模考。";
      finishButton.textContent = "进入考试";
      finishButton.disabled = false;
      toast("考前设备检查已保存在本机。", "success");
    } catch (error) {
      if (!isPageActive(owner)) return;
      resultLine.textContent = error.message || "保存考前检查失败，请检查题目音频后重试。";
      finishButton.disabled = false;
    }
  });

  cleanup = () => {
    if (cleanupStarted) return;
    cleanupStarted = true;
    micRequestId += 1;
    clearPageController(pageController);
    pageController = null;
    stopTracks();
    if (recorder?.state === "recording") {
      try { recorder.stop(); } catch { /* release stream above */ }
    }
    window.speechSynthesis?.cancel();
    window.speechSynthesis?.removeEventListener?.("voiceschanged", updateVoice);
    window.removeEventListener("beforeunload", cleanup);
    if (previewUrl) {
      URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }
    if (state.speakingCleanup === cleanup) state.speakingCleanup = null;
  };
  window.addEventListener("beforeunload", cleanup, { once: true });
}
