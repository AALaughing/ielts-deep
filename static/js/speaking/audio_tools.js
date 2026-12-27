const SPEED_OPTIONS = [
  ["0.8", "0.8x"],
  ["1", "1.0x"],
  ["1.25", "1.25x"],
  ["1.5", "1.5x"],
];

export function attachVuMeter(stream, containerEl) {
  if (!stream || !containerEl) return { stop() {} };
  containerEl.hidden = false;
  containerEl.innerHTML = `
    <div class="vu-head"><span>麦克风电平</span><span data-vu-label>正在监听…</span></div>
    <div class="vu-track"><div class="vu-fill" data-vu-fill></div></div>`;
  const fill = containerEl.querySelector("[data-vu-fill]");
  const label = containerEl.querySelector("[data-vu-label]");

  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) {
    if (label) label.textContent = "录音中";
    return {
      stop() {
        containerEl.hidden = true;
      },
    };
  }

  let ctx = null;
  let source = null;
  let analyser = null;
  let rafId = null;
  let stopped = false;

  try {
    ctx = new AudioCtx();
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    source = ctx.createMediaStreamSource(stream);
    analyser = ctx.createAnalyser();
    analyser.fftSize = 256;
    source.connect(analyser);
    const buf = new Uint8Array(analyser.frequencyBinCount);
    let smooth = 0;

    const tick = () => {
      if (stopped || !analyser) return;
      analyser.getByteTimeDomainData(buf);
      let sumSq = 0;
      for (let i = 0; i < buf.length; i += 1) {
        const v = (buf[i] - 128) / 128;
        sumSq += v * v;
      }
      const rms = Math.sqrt(sumSq / buf.length);
      const targetPct = Math.min(100, Math.round(rms * 280));
      smooth = smooth * 0.55 + targetPct * 0.45;
      const pct = Math.min(100, Math.round(smooth));
      if (fill) {
        fill.style.width = `${pct}%`;
        fill.classList.toggle("mid", pct >= 60 && pct < 88);
        fill.classList.toggle("peak", pct >= 88);
      }
      if (label) {
        label.textContent = pct < 5 ? "声音较小，可靠近麦克风" : pct >= 88 ? "音量较高" : "输入正常";
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
  } catch {
    if (label) label.textContent = "录音中";
  }

  return {
    stop() {
      if (stopped) return;
      stopped = true;
      if (rafId !== null) window.cancelAnimationFrame(rafId);
      rafId = null;
      try { source?.disconnect(); } catch { /* ignore */ }
      try { analyser?.disconnect(); } catch { /* ignore */ }
      if (ctx && ctx.state !== "closed") ctx.close().catch(() => {});
      ctx = null;
      if (fill) fill.style.width = "0%";
      containerEl.hidden = true;
    },
  };
}

export function attachSpeedControls(root = document) {
  if (!root) return;
  let saved = "1";
  try {
    const stored = localStorage.getItem("sp-audio-speed");
    if (SPEED_OPTIONS.some(([val]) => val === stored)) saved = stored;
  } catch {
    // Ignore storage errors.
  }

  root.querySelectorAll("audio[data-speed-control]").forEach((audio) => {
    audio.playbackRate = Number(saved) || 1;
    if (audio.nextElementSibling?.classList?.contains("audio-speed-group")) return;

    const bar = document.createElement("div");
    bar.className = "audio-speed-group";
    bar.innerHTML = `<span class="speed-label">倍速</span>${SPEED_OPTIONS.map(([val, text]) =>
      `<button type="button" class="audio-speed-btn ${val === saved ? "active" : ""}" data-speed="${val}">${text}</button>`
    ).join("")}`;

    bar.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-speed]");
      if (!btn) return;
      const val = btn.dataset.speed;
      const rate = Number(val) || 1;
      audio.playbackRate = rate;
      try { localStorage.setItem("sp-audio-speed", val); } catch { /* ignore */ }
      bar.querySelectorAll("[data-speed]").forEach((item) => {
        item.classList.toggle("active", item.dataset.speed === val);
      });
    });

    audio.addEventListener("loadedmetadata", () => {
      const active = bar.querySelector(".audio-speed-btn.active");
      audio.playbackRate = Number(active?.dataset.speed || saved) || 1;
    });

    audio.insertAdjacentElement("afterend", bar);
  });
}
