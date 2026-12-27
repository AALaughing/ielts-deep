import assert from "node:assert/strict";

class FakeElement {
  constructor(tag = "div", id = "") {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.className = "";
    this.classList = { add() {}, remove() {}, toggle() {} };
    this.dataset = {};
    this.style = { setProperty() {} };
    this.children = [];
    this.listeners = new Map();
    this.hidden = false;
    this.disabled = false;
    this.textContent = "";
    this._innerHTML = "";
    this.src = "";
    this.onended = null;
    this.onerror = null;
    this.parent = null;
  }
  setAttribute() {}
  removeAttribute(k) { if (k === "src") this.src = ""; }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(html) {
    this._innerHTML = String(html || "");
    this.children = [];
    if (this._innerHTML.includes('class="modal-body"')) {
      const b = new FakeElement("div"); b.className = "modal-body"; this.children.push(b);
    }
    if (this._innerHTML.includes('class="modal-actions"')) {
      const a = new FakeElement("div"); a.className = "modal-actions"; this.children.push(a);
    }
    if (this.id === "app") this._ownerDoc?._indexHtml(this._innerHTML);
  }
  append(...nodes) {
    for (const n of nodes) if (n && typeof n === "object") { n.parent = this; this.children.push(n); }
  }
  remove() {
    if (this.parent) {
      this.parent.children = this.parent.children.filter((c) => c !== this);
      this.parent = null;
    }
  }
  addEventListener(t, fn, o = {}) {
    if (!this.listeners.has(t)) this.listeners.set(t, []);
    this.listeners.get(t).push({ fn, once: Boolean(o?.once) });
  }
  removeEventListener(t, fn) {
    this.listeners.set(t, (this.listeners.get(t) || []).filter((e) => e.fn !== fn));
  }
  dispatchEvent(evt) {
    for (const entry of [...(this.listeners.get(evt.type) || [])]) {
      if (entry.once) this.removeEventListener(evt.type, entry.fn);
      entry.fn(evt);
    }
  }
  click() { this.dispatchEvent({ type: "click", currentTarget: this, target: this }); }
  querySelector(selector) {
    if (selector.startsWith(".")) {
      const cls = selector.slice(1);
      for (const c of this.children) {
        if (c.className.split(/\s+/).includes(cls)) return c;
        const n = c.querySelector(selector);
        if (n) return n;
      }
    }
    return null;
  }
  querySelectorAll() { return []; }
  pause() { this.pausedCount = (this.pausedCount || 0) + 1; }
  play() { return Promise.resolve(); }
  focus() {}
}

let fakeNowMs = 1000;
globalThis.performance = { now: () => fakeNowMs };

const byId = new Map();
const appEl = new FakeElement("div", "app");
const modalRoot = new FakeElement("div", "modal-root");
const toastRoot = new FakeElement("div", "toast-root");
const document = {
  documentElement: new FakeElement("html"),
  title: "",
  _indexHtml(html) {
    byId.clear();
    byId.set("app", appEl);
    byId.set("modal-root", modalRoot);
    byId.set("toast-root", toastRoot);
    const re = /<([a-z0-9-]+)\b([^>]*)>/gi;
    let m;
    while ((m = re.exec(html)) !== null) {
      const idM = /\bid="([^"]+)"/i.exec(m[2]);
      if (!idM) continue;
      byId.set(idM[1], new FakeElement(m[1].toLowerCase(), idM[1]));
    }
  },
  getElementById: (id) => byId.get(id) ?? null,
  createElement: (tag) => { const e = new FakeElement(tag); e._ownerDoc = document; return e; },
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener() {},
  removeEventListener() {},
};
appEl._ownerDoc = document;
byId.set("app", appEl);

const intervals = new Map();
let intervalSeq = 1;
let speechCancelCount = 0;

const window = {
  scrollTo() {},
  setTimeout: () => intervalSeq++,
  clearTimeout() {},
  setInterval(fn) { const id = intervalSeq++; intervals.set(id, fn); return id; },
  clearInterval(id) { intervals.delete(id); },
  addEventListener() {},
  removeEventListener() {},
  speechSynthesis: {
    cancel() { speechCancelCount += 1; },
    speak() {},
    getVoices() { return [{ localService: true, lang: "en-US", name: "Local EN" }]; },
    addEventListener() {},
    removeEventListener() {},
  },
};

let recorderStops = 0;
let micCalls = 0;
class FakeMediaRecorder {
  static isTypeSupported() { return true; }
  constructor() {
    this.state = "inactive";
    this.mimeType = "audio/webm";
    this.listeners = new Map();
  }
  addEventListener(t, fn) {
    if (!this.listeners.has(t)) this.listeners.set(t, []);
    this.listeners.get(t).push(fn);
  }
  start() { this.state = "recording"; }
  stop() {
    recorderStops += 1;
    this.state = "inactive";
    for (const fn of this.listeners.get("dataavailable") || []) fn({ data: { size: 32 } });
    for (const fn of this.listeners.get("stop") || []) fn({});
  }
}

globalThis.window = window;
globalThis.document = document;
globalThis.Node = FakeElement;
globalThis.HTMLElement = FakeElement;
globalThis.MediaRecorder = FakeMediaRecorder;
globalThis.CustomEvent = class CustomEvent { constructor(t, i = {}) { this.type = t; this.detail = i.detail; } };
globalThis.HashChangeEvent = class HashChangeEvent { constructor(t) { this.type = t; } };
globalThis.SpeechSynthesisUtterance = class SpeechSynthesisUtterance { constructor(t) { this.text = t; } };
globalThis.File = class File { constructor(p, n, o = {}) { this.name = n; this.type = o.type || ""; this.size = 32; } };
globalThis.Blob = class Blob { constructor(_p = [], o = {}) { this.type = o.type || ""; this.size = 32; } };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { hash: "#/speaking/exam/s-p2" };
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: {
    mediaDevices: {
      getUserMedia: async () => {
        micCalls += 1;
        return { getTracks: () => [{ stop() {} }] };
      },
    },
    sendBeacon: () => true,
  },
});

let initialStage = "P2_CLOSE_ANSWER";
const eventsSent = [];

globalThis.fetch = async (url, init = {}) => {
  const path = String(url);
  if (path.includes("/exam?instance=")) {
    return {
      json: async () => ({
        ok: true,
        data: {
          session: {
            id: "s-p2",
            mode: "mock",
            status: "running",
            plan: { p1Questions: [{ id: "q1" }] },
            answers: [
              { id: "a-p1", questionSnapshot: { prompt: "Q1", part: 1 } },
              { id: "a-p2", questionSnapshot: { prompt: "Card", part: 2 }, prepNotes: "" },
              { id: "a-c1", questionSnapshot: { prompt: "Close 1?", part: 2 } },
            ],
          },
          state: {
            stage: initialStage,
            stateId: `st-${initialStage}`,
            part: 2,
            currentOrdinal: 2,
            currentAnswerId: initialStage === "P2_CLOSE_ANSWER" ? "a-c1" : null,
          },
          remainingSeconds: 1,
          preflight: { preparedQuestions: [{ answerId: "a-c1", questionAudioUrl: "/api/speaking/media/c1" }] },
        },
      }),
    };
  }
  if (path.endsWith("/audio")) {
    return { json: async () => ({ ok: true, data: { id: "a-c1" } }) };
  }
  if (path.endsWith("/event")) {
    const body = JSON.parse(init.body);
    eventsSent.push(body);
    return {
      json: async () => ({
        ok: true,
        data: {
          state: {
            stage: "P3_INTRO",
            stateId: "st-p3-intro",
            part: 3,
            guidePrompt: "Now part 3",
            currentOrdinal: 3,
          },
          remainingSeconds: 300,
        },
      }),
    };
  }
  return { json: async () => ({ ok: true, data: {} }) };
};

const { leaveCurrentPage, nextRouteSeq } = await import("../static/js/ui.js");
const { speakingExamView } = await import("../static/js/speaking/exam.js");

const tickIntervals = async () => {
  for (const fn of [...intervals.values()]) fn();
  for (let i = 0; i < 6; i += 1) await Promise.resolve();
};

const confirmLeaveExam = async () => {
  const p = leaveCurrentPage("#/speaking");
  for (let i = 0; i < 4; i += 1) await Promise.resolve();
  const actions = modalRoot.children[0]?.children[0]?.querySelector(".modal-actions");
  if (actions?.children?.[1]) actions.children[1].click();
  await p;
};

// Case 1: P2_CLOSE_ANSWER hits 240s hard deadline -> stops recording ONCE & transitions to P3_INTRO
{
  initialStage = "P2_CLOSE_ANSWER";
  eventsSent.length = 0;
  recorderStops = 0;
  micCalls = 0;
  fakeNowMs = 1000;
  await speakingExamView("s-p2", "tok-1", nextRouteSeq());
  assert.equal(micCalls, 1);
  assert.equal(document.getElementById("sp-exam-clock-label").textContent, "Part 2 剩余时间");

  fakeNowMs = 2100; // past remainingSeconds=1 (<=250ms left)
  await tickIntervals();
  // Fire a second tick immediately to confirm no duplicate stop/event
  await tickIntervals();

  assert.equal(recorderStops, 1);
  assert.deepEqual(eventsSent, [{ type: "answer_saved", expectedStateId: "st-P2_CLOSE_ANSWER", answerId: "a-c1" }]);
  assert.equal(document.getElementById("sp-exam-clock-label").textContent, "Part 3 剩余时间");
  await confirmLeaveExam();
}

// Case 2: P2_CLOSE_ASK hits 240s hard deadline while playing audio -> cancels playback, sends audio_ended ONCE, 0 mic opens
{
  initialStage = "P2_CLOSE_ASK";
  eventsSent.length = 0;
  recorderStops = 0;
  micCalls = 0;
  speechCancelCount = 0;
  fakeNowMs = 5000;
  await speakingExamView("s-p2", "tok-2", nextRouteSeq());
  const audioEl = document.getElementById("sp-exam-audio");
  const pausedBefore = audioEl.pausedCount || 0;
  assert.equal(micCalls, 0);

  fakeNowMs = 6050; // remainingMs <= 0
  await tickIntervals();
  // Late playback ended callback from old audio element is ignored
  if (typeof audioEl.onended === "function") audioEl.onended();
  await Promise.resolve();

  assert.equal((audioEl.pausedCount || 0) - pausedBefore, 1);
  assert.ok(speechCancelCount >= 1);
  assert.equal(micCalls, 0);
  assert.deepEqual(eventsSent, [{ type: "audio_ended", expectedStateId: "st-P2_CLOSE_ASK" }]);
  assert.equal(document.getElementById("sp-exam-clock-label").textContent, "Part 3 剩余时间");
  await confirmLeaveExam();
}

console.log("Speaking R07 Part 2 exam clock tests passed.");
