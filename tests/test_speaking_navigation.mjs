import assert from "node:assert/strict";

// Minimal isolated browser-global harness so real practice.js / preflight.js / exam.js modules execute in Node.
class FakeClassList {
  constructor() {
    this.set = new Set();
  }
  add(...names) { names.forEach((n) => this.set.add(n)); }
  remove(...names) { names.forEach((n) => this.set.delete(n)); }
  toggle(name, force) {
    if (force === undefined) {
      if (this.set.has(name)) { this.set.delete(name); return false; }
      this.set.add(name); return true;
    }
    if (force) this.set.add(name);
    else this.set.delete(name);
    return Boolean(force);
  }
  contains(name) { return this.set.has(name); }
}

class FakeElement {
  constructor(tag = "div", id = "") {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.className = "";
    this.classList = new FakeClassList();
    this.dataset = {};
    this.style = { setProperty() {} };
    this.children = [];
    this.listeners = new Map();
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.textContent = "";
    this._innerHTML = "";
    this.attributes = new Map();
    this.parent = null;
  }
  setAttribute(k, v) { this.attributes.set(k, String(v)); }
  removeAttribute(k) { this.attributes.delete(k); }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(html) {
    this._innerHTML = String(html || "");
    this.children = [];
    if (this._innerHTML.includes('class="modal-body"')) {
      const body = new FakeElement("div");
      body.className = "modal-body";
      this.children.push(body);
    }
    if (this._innerHTML.includes('class="modal-actions"')) {
      const actions = new FakeElement("div");
      actions.className = "modal-actions";
      this.children.push(actions);
    }
    if (this.id === "app") {
      this._ownerDoc?._indexHtml(this._innerHTML);
    }
  }
  append(...nodes) {
    for (const n of nodes) {
      if (n && typeof n === "object") {
        n.parent = this;
        this.children.push(n);
      }
    }
  }
  remove() {
    if (this.parent) {
      this.parent.children = this.parent.children.filter((c) => c !== this);
      this.parent = null;
    }
  }
  addEventListener(type, fn, opts = {}) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push({ fn, once: Boolean(opts?.once) });
  }
  removeEventListener(type, fn) {
    const list = this.listeners.get(type);
    if (!list) return;
    this.listeners.set(type, list.filter((item) => item.fn !== fn));
  }
  dispatchEvent(event) {
    const list = [...(this.listeners.get(event.type) || [])];
    for (const entry of list) {
      if (entry.once) this.removeEventListener(event.type, entry.fn);
      entry.fn(event);
    }
    return true;
  }
  async click() {
    this.dispatchEvent({ type: "click", currentTarget: this, target: this, preventDefault() {} });
    await Promise.resolve();
  }
  querySelector(selector) {
    if (selector.startsWith(".")) {
      const cls = selector.slice(1);
      for (const child of this.children) {
        if (child.className.split(/\s+/).includes(cls)) return child;
        const nested = child.querySelector(selector);
        if (nested) return nested;
      }
    }
    return null;
  }
  querySelectorAll() { return []; }
  focus() {}
  insertAdjacentElement() {}
  pause() {}
  load() {}
  play() { return Promise.resolve(); }
}

function createBrowserEnv() {
  const byId = new Map();
  const docListeners = new Map();
  const winListeners = new Map();
  let nextTimerId = 1;
  const activeTimers = new Map();
  const activeIntervals = new Map();

  const appEl = new FakeElement("div", "app");
  const modalRoot = new FakeElement("div", "modal-root");
  const toastRoot = new FakeElement("div", "toast-root");
  const docEl = new FakeElement("html");

  const document = {
    documentElement: docEl,
    title: "",
    _indexHtml(html) {
      byId.clear();
      byId.set("app", appEl);
      byId.set("modal-root", modalRoot);
      byId.set("toast-root", toastRoot);
      const tagRe = /<([a-z0-9-]+)\b([^>]*)>/gi;
      let match;
      while ((match = tagRe.exec(html)) !== null) {
        const tag = match[1].toLowerCase();
        const attrs = match[2];
        const idMatch = /\bid="([^"]+)"/i.exec(attrs);
        if (!idMatch) continue;
        const id = idMatch[1];
        const el = new FakeElement(tag, id);
        el.disabled = /\bdisabled\b/i.test(attrs);
        el.hidden = /\bhidden\b/i.test(attrs);
        const valMatch = /\bvalue="([^"]*)"/i.exec(attrs);
        if (valMatch) el.value = valMatch[1];
        byId.set(id, el);
      }
    },
    getElementById: (id) => byId.get(id) ?? null,
    createElement: (tag) => {
      const el = new FakeElement(tag);
      el._ownerDoc = document;
      return el;
    },
    createTextNode: (t) => String(t),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener(t, fn) {
      if (!docListeners.has(t)) docListeners.set(t, []);
      docListeners.get(t).push(fn);
    },
    removeEventListener(t, fn) {
      docListeners.set(t, (docListeners.get(t) || []).filter((f) => f !== fn));
    },
  };
  appEl._ownerDoc = document;
  modalRoot._ownerDoc = document;
  toastRoot._ownerDoc = document;
  byId.set("app", appEl);
  byId.set("modal-root", modalRoot);
  byId.set("toast-root", toastRoot);

  const window = {
    scrollTo() {},
    setTimeout(fn, _ms) {
      const id = nextTimerId++;
      activeTimers.set(id, fn);
      return id;
    },
    clearTimeout(id) { activeTimers.delete(id); },
    setInterval(fn, _ms) {
      const id = nextTimerId++;
      activeIntervals.set(id, fn);
      return id;
    },
    clearInterval(id) { activeIntervals.delete(id); },
    addEventListener(type, fn, opts = {}) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push({ fn, once: Boolean(opts?.once) });
    },
    removeEventListener(type, fn) {
      winListeners.set(type, (winListeners.get(type) || []).filter((x) => x.fn !== fn));
    },
    dispatchEvent(evt) {
      for (const entry of [...(winListeners.get(evt.type) || [])]) {
        if (entry.once) window.removeEventListener(evt.type, entry.fn);
        entry.fn(evt);
      }
    },
    speechSynthesis: {
      cancel() {},
      speak() {},
      getVoices() { return [{ localService: true, lang: "en-US", name: "Local EN" }]; },
      addEventListener() {},
      removeEventListener() {},
    },
    confirm: () => true,
  };

  let recorderStartCount = 0;
  let trackStopCount = 0;
  let nextBlobUrl = 1;
  let deferredMic = null;
  let audioDeferreds = [];

  class FakeMediaRecorder {
    static isTypeSupported() { return true; }
    constructor(stream) {
      this.stream = stream;
      this.state = "inactive";
      this.mimeType = "audio/webm";
      this.listeners = new Map();
    }
    addEventListener(t, fn) {
      if (!this.listeners.has(t)) this.listeners.set(t, []);
      this.listeners.get(t).push(fn);
    }
    start() {
      recorderStartCount += 1;
      this.state = "recording";
    }
    stop() {
      this.state = "inactive";
      for (const fn of this.listeners.get("dataavailable") || []) {
        fn({ data: { size: 16 } });
      }
      for (const fn of this.listeners.get("stop") || []) {
        fn({});
      }
    }
  }

  class FakeAudio {
    constructor() {
      this.readyState = 0;
      this.listeners = new Map();
      this.src = "";
    }
    addEventListener(t, fn) {
      if (!this.listeners.has(t)) this.listeners.set(t, []);
      this.listeners.get(t).push(fn);
    }
    load() {
      audioDeferreds.push(() => {
        for (const fn of this.listeners.get("canplaythrough") || []) fn({});
      });
    }
    pause() {}
    removeAttribute() {}
  }

  globalThis.window = window;
  globalThis.document = document;
  globalThis.Node = FakeElement;
  globalThis.HTMLElement = FakeElement;
  globalThis.HTMLMediaElement = { HAVE_FUTURE_DATA: 3 };
  globalThis.MediaRecorder = FakeMediaRecorder;
  globalThis.Audio = FakeAudio;
  globalThis.CustomEvent = class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
  globalThis.HashChangeEvent = class HashChangeEvent { constructor(type) { this.type = type; } };
  globalThis.SpeechSynthesisUtterance = class SpeechSynthesisUtterance { constructor(text) { this.text = text; } };
  globalThis.File = class File { constructor(parts, name, opts = {}) { this.name = name; this.type = opts.type || ""; this.size = parts.length; } };
  globalThis.Blob = class Blob { constructor(parts = [], opts = {}) { this.type = opts.type || ""; this.size = parts.reduce((n, p) => n + (p?.size || String(p).length), 0) || 16; } };
  globalThis.URL = { createObjectURL: () => `blob:test-${nextBlobUrl++}`, revokeObjectURL() {} };
  globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
  globalThis.location = { hash: "#/speaking" };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      mediaDevices: {
        getUserMedia: () => new Promise((resolve) => { deferredMic = resolve; }),
      },
      sendBeacon: () => true,
    },
  });

  const makeStream = () => ({
    getTracks: () => [{ stop: () => { trackStopCount += 1; } }],
  });

  return {
    document,
    window,
    appEl,
    makeStream,
    getDeferredMic: () => deferredMic,
    triggerAudioLoads: () => {
      const pending = [...audioDeferreds];
      audioDeferreds = [];
      pending.forEach((fn) => fn());
    },
    counts: () => ({
      recorderStartCount,
      trackStopCount,
      activeIntervals: activeIntervals.size,
      activeTimers: activeTimers.size,
    }),
    resetCounts: () => {
      recorderStartCount = 0;
      trackStopCount = 0;
      activeIntervals.clear();
      activeTimers.clear();
      deferredMic = null;
      audioDeferreds = [];
    },
  };
}

const env = createBrowserEnv();
let reportDeferred = null;
let fetchBehavior = "normal";

globalThis.fetch = async (url, init = {}) => {
  const path = String(url);
  if (path === "/api/speaking/settings") {
    return { json: async () => ({ ok: true, data: { targetBand: 7, helpLanguage: "zh", asrModel: "small", asrModelPath: "", codexModel: "", fontSize: 16 } }) };
  }
  if (path === "/api/speaking/asr/status") {
    return { json: async () => ({ ok: true, data: { ready: true, device: "cpu", computeType: "int8" } }) };
  }
  if (path === "/api/speaking/sessions/s-practice") {
    const submitted = fetchBehavior === "submitted";
    return {
      json: async () => ({
        ok: true,
        data: {
          id: "s-practice",
          mode: "practice",
          status: submitted ? "completed" : "running",
          answers: [{
            id: "a1",
            inputType: "audio",
            draftText: "",
            submittedText: submitted ? "Submitted text answer." : "",
            submittedAt: submitted ? "2026-01-01T00:00:00Z" : null,
            audioUrl: submitted ? null : "/api/speaking/answers/a1/audio",
            durationMs: 2000,
          }],
        },
      }),
    };
  }
  if (path === "/api/speaking/sessions/s-practice/report" && init.method === "POST") {
    return new Promise((resolve) => {
      reportDeferred = (ok = true) => resolve({
        status: ok ? 201 : 503,
        json: async () => ok
          ? { ok: true, data: { id: "rep-1" } }
          : { ok: false, error: { message: "Mock codex error" } },
      });
    });
  }
  if (path === "/api/speaking/sessions/s-pre") {
    return { json: async () => ({ ok: true, data: { id: "s-pre", mode: "mock", status: "draft", answers: [] } }) };
  }
  if (path === "/api/speaking/sessions/s-pre/preflight") {
    return {
      json: async () => ({
        ok: true,
        data: {
          sessionId: "s-pre",
          setTitle: "Mock Set 1",
          missingQuestionAudio: 0,
          preflightReady: false,
          preparedQuestions: [{ answerId: "pa1", questionAudioUrl: "/api/speaking/media/q1" }],
        },
      }),
    };
  }
  if (path.startsWith("/api/speaking/sessions/s-exam/exam")) {
    return {
      json: async () => ({
        ok: true,
        data: {
          session: {
            id: "s-exam",
            mode: "mock",
            status: "running",
            plan: { p1Questions: [{ id: "q1" }] },
            answers: [{ id: "ea1", questionSnapshot: { prompt: "Talk about home", part: 1 }, prepNotes: "" }],
          },
          state: { stage: "P1_ANSWER", stateId: "st-ans-1", currentOrdinal: 0, currentAnswerId: "ea1", part: 1 },
          remainingSeconds: 120,
          preflight: { preparedQuestions: [] },
        },
      }),
    };
  }
  if (path.endsWith("/abort")) {
    return { json: async () => ({ ok: true, data: {} }) };
  }
  return { json: async () => ({ ok: true, data: {} }) };
};

const { leaveCurrentPage, nextRouteSeq, registerPageController, state } = await import("../static/js/ui.js");
const { speakingPracticeView } = await import("../static/js/speaking/practice.js");
const { speakingPreflightView } = await import("../static/js/speaking/preflight.js");
const { speakingExamView } = await import("../static/js/speaking/exam.js");

// Test 1 (R02): Delayed getUserMedia resolving AFTER leaving practice, preflight, and exam starts 0 recorders & stops tracks
{
  env.resetCounts();
  fetchBehavior = "normal";
  const seq1 = nextRouteSeq();
  await speakingPracticeView("s-practice", seq1);
  const startPromise = env.document.getElementById("sp-record-start").click();
  await Promise.resolve();
  nextRouteSeq();
  await leaveCurrentPage("#/history");
  env.getDeferredMic()(env.makeStream());
  await startPromise;
  assert.deepEqual(env.counts(), { recorderStartCount: 0, trackStopCount: 1, activeIntervals: 0, activeTimers: 0 });
}

{
  env.resetCounts();
  const seq2 = nextRouteSeq();
  const viewPromise = speakingPreflightView("s-pre", seq2);
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
  env.triggerAudioLoads();
  await viewPromise;
  const micPromise = env.document.getElementById("sp-mic-start").click();
  await Promise.resolve();
  nextRouteSeq();
  await leaveCurrentPage("#/speaking/sets");
  env.getDeferredMic()(env.makeStream());
  await micPromise;
  assert.deepEqual(env.counts(), { recorderStartCount: 0, trackStopCount: 1, activeIntervals: 0, activeTimers: 0 });
}

{
  env.resetCounts();
  const seq3 = nextRouteSeq();
  const examPromise = speakingExamView("s-exam", "tok-1", seq3);
  // Wait microtasks so applyState reaches getUserMedia
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
  assert.ok(env.getDeferredMic(), "exam should request mic during P1_ANSWER");
  nextRouteSeq();
  const leaveExamPromise = leaveCurrentPage("#/speaking");
  for (let i = 0; i < 4; i += 1) await Promise.resolve();
  const examModalActions = env.document.getElementById("modal-root").children[0]?.children[0]?.querySelector(".modal-actions");
  assert.ok(examModalActions, "exam leave confirmation modal should open");
  examModalActions.children[1].click(); // "中止并离开"
  await leaveExamPromise;
  env.getDeferredMic()(env.makeStream());
  await examPromise;
  assert.deepEqual(env.counts(), { recorderStartCount: 0, trackStopCount: 1, activeIntervals: 0, activeTimers: 0 });
}

// Test 2 (R02): Switching practice to text mode while waiting for mic blocks delayed recording & stops tracks
{
  env.resetCounts();
  const seq = nextRouteSeq();
  await speakingPracticeView("s-practice", seq);
  const startPromise = env.document.getElementById("sp-record-start").click();
  await Promise.resolve();
  await env.document.getElementById("sp-mode-text").click();
  env.getDeferredMic()(env.makeStream());
  await startPromise;
  assert.equal(env.counts().recorderStartCount, 0);
  assert.equal(env.counts().trackStopCount, 1);
  assert.equal(env.document.getElementById("sp-text-panel").hidden, false);
  assert.equal(env.document.getElementById("sp-audio-panel").hidden, true);
  await leaveCurrentPage("#/speaking");
}

// Test 3 (R02): Normal start -> stop in practice starts 1 recorder, stops tracks, clears interval
{
  env.resetCounts();
  const seq = nextRouteSeq();
  await speakingPracticeView("s-practice", seq);
  const startPromise = env.document.getElementById("sp-record-start").click();
  await Promise.resolve();
  env.getDeferredMic()(env.makeStream());
  await startPromise;
  assert.equal(env.counts().recorderStartCount, 1);
  assert.equal(env.counts().activeIntervals, 1);
  await env.document.getElementById("sp-record-stop").click();
  assert.equal(env.counts().trackStopCount, 1);
  assert.equal(env.counts().activeIntervals, 0);
  await leaveCurrentPage("#/speaking");
}

// Test 4 (R04): Delayed feedback & delayed preflight audio do NOT overwrite the newly navigated page
{
  env.resetCounts();
  fetchBehavior = "submitted";
  const seqA = nextRouteSeq();
  await speakingPracticeView("s-practice", seqA);
  const sel = env.document.getElementById("sp-feedback-source");
  const genBtn = env.document.getElementById("sp-feedback-generate");
  sel.value = "submittedText";
  genBtn.disabled = false;
  const feedbackPromise = genBtn.click();
  for (let i = 0; i < 8; i += 1) await Promise.resolve();

  // Navigate to History page BEFORE report returns
  await leaveCurrentPage("#/history");
  nextRouteSeq();
  let histDestroyed = 0;
  const histCtrl = registerPageController({ id: "history", destroy: () => { histDestroyed += 1; } });
  env.appEl.innerHTML = "<div id=\"history-marker\">HISTORY_PAGE</div>";

  reportDeferred(true);
  await feedbackPromise;
  assert.equal(state.activePage, histCtrl);
  assert.equal(histDestroyed, 0);
  assert.ok(env.appEl.innerHTML.includes("HISTORY_PAGE"));
  assert.ok(!env.appEl.innerHTML.includes("单题口语练习"));
  await leaveCurrentPage("#/next");
}

{
  env.resetCounts();
  const seqPre = nextRouteSeq();
  const prePromise = speakingPreflightView("s-pre", seqPre);
  for (let i = 0; i < 8; i += 1) await Promise.resolve();

  // Navigate away BEFORE source audio finishes preloading
  await leaveCurrentPage("#/speaking/exam/new");
  nextRouteSeq();
  const examCtrl = registerPageController({ id: "speaking-exam" });
  env.appEl.innerHTML = "<div id=\"exam-marker\">EXAM_PAGE</div>";

  env.triggerAudioLoads();
  await prePromise;
  assert.equal(state.activePage, examCtrl);
  assert.ok(env.appEl.innerHTML.includes("EXAM_PAGE"));
}

console.log("Speaking R02 mic guard & R04 stale-page guard tests passed.");
