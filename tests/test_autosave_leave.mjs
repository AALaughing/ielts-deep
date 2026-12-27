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
    this.value = "";
    this.textContent = "";
    this._innerHTML = "";
    this.parent = null;
  }
  setAttribute() {}
  removeAttribute() {}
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
  addEventListener(type, fn, opts = {}) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push({ fn, once: Boolean(opts?.once) });
  }
  removeEventListener(type, fn) {
    this.listeners.set(type, (this.listeners.get(type) || []).filter((e) => e.fn !== fn));
  }
  dispatchEvent(event) {
    for (const entry of [...(this.listeners.get(event.type) || [])]) {
      if (entry.once) this.removeEventListener(event.type, entry.fn);
      entry.fn(event);
    }
    return true;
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
  focus() {}
}

const byId = new Map();
const winListeners = new Map();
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
      const tag = m[1].toLowerCase();
      const idM = /\bid="([^"]+)"/i.exec(m[2]);
      if (!idM) continue;
      const el = new FakeElement(tag, idM[1]);
      byId.set(idM[1], el);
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
byId.set("modal-root", modalRoot);
byId.set("toast-root", toastRoot);

const timers = new Map();
let timerSeq = 1;
const window = {
  scrollTo() {},
  setTimeout(fn) { const id = timerSeq++; timers.set(id, fn); return id; },
  clearTimeout(id) { timers.delete(id); },
  setInterval() { return timerSeq++; },
  clearInterval() {},
  addEventListener(type, fn, opts = {}) {
    if (!winListeners.has(type)) winListeners.set(type, []);
    winListeners.get(type).push({ fn, once: Boolean(opts?.once) });
  },
  removeEventListener(type, fn) {
    winListeners.set(type, (winListeners.get(type) || []).filter((e) => e.fn !== fn));
  },
  dispatchEvent(evt) {
    for (const entry of [...(winListeners.get(evt.type) || [])]) {
      if (entry.once) window.removeEventListener(evt.type, entry.fn);
      entry.fn(evt);
    }
  },
};

globalThis.window = window;
globalThis.document = document;
globalThis.Node = FakeElement;
globalThis.HTMLElement = FakeElement;
globalThis.CustomEvent = class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
globalThis.HashChangeEvent = class HashChangeEvent { constructor(type) { this.type = type; } };
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.location = { hash: "#/speaking/practice/s-draft" };

let failDraftPut = true;
const putCalls = [];
let savedServerText = "initial draft";

globalThis.fetch = async (url, init = {}) => {
  const path = String(url);
  if (path === "/api/speaking/settings") {
    return { json: async () => ({ ok: true, data: { targetBand: 7, helpLanguage: "zh", fontSize: 16 } }) };
  }
  if (path === "/api/speaking/asr/status") {
    return { json: async () => ({ ok: true, data: { ready: false, message: "not ready" } }) };
  }
  if (path === "/api/speaking/sessions/s-draft") {
    return {
      json: async () => ({
        ok: true,
        data: {
          id: "s-draft",
          mode: "practice",
          status: "running",
          answers: [{ id: "ans-1", inputType: "text", draftText: savedServerText, submittedText: "", submittedAt: null }],
        },
      }),
    };
  }
  if (path === "/api/speaking/answers/ans-1/draft" && init.method === "PUT") {
    const body = JSON.parse(init.body);
    putCalls.push({ text: body.text, keepalive: Boolean(init.keepalive) });
    if (failDraftPut) {
      return { status: 500, json: async () => ({ ok: false, error: { message: "offline" } }) };
    }
    savedServerText = body.text;
    return { status: 200, json: async () => ({ ok: true, data: { id: "ans-1", draftText: body.text } }) };
  }
  return { json: async () => ({ ok: true, data: {} }) };
};

const { SaveQueue } = await import("../static/js/autosave.js");
const { leaveCurrentPage, nextRouteSeq, state } = await import("../static/js/ui.js");
const { speakingPracticeView } = await import("../static/js/speaking/practice.js");

// 1. Unit check: SaveQueue stops on first failure (1 call, NOT 20) & preserves newer input on retry
{
  let calls = 0;
  let shouldFail = true;
  const q = new SaveQueue(async (payload) => {
    calls += 1;
    if (shouldFail) throw new Error("fail");
    return payload;
  });
  q.queue({ text: "v1" });
  const ok1 = await q.flush();
  assert.equal(ok1, false);
  assert.equal(calls, 1);
  assert.equal(q.hasPending(), true);
  q.queue({ text: "v2" });
  shouldFail = false;
  const ok2 = await q.flush();
  assert.equal(ok2, true);
  assert.equal(calls, 2);
  assert.equal(q.pending.text, undefined);
}

// 2. Practice page beforeLeave with failed PUT shows modal, stops at 1 PUT, and keeps user on page on "继续编辑"
{
  putCalls.length = 0;
  failDraftPut = true;
  const seq = nextRouteSeq();
  await speakingPracticeView("s-draft", seq);
  const textarea = document.getElementById("sp-answer-text");
  textarea.value = "unsaved local edit 1";
  textarea.dispatchEvent({ type: "input" });

  let restoredHash = null;
  const leavePromise = leaveCurrentPage("/history", (h) => { restoredHash = h; });
  for (let i = 0; i < 6; i += 1) await Promise.resolve();

  // Only 1 failed PUT attempted (no 20x retry storm)
  assert.equal(putCalls.length, 1);
  assert.equal(putCalls[0].text, "unsaved local edit 1");

  // Modal rendered inside modal-root; click "继续编辑"
  assert.equal(modalRoot.children.length, 1);
  const buttons = modalRoot.children[0].children[0].querySelector(".modal-actions").children;
  assert.deepEqual(buttons.map((b) => b.textContent), ["重试保存", "继续编辑", "放弃并离开"]);
  buttons[1].click();

  const resStay = await leavePromise;
  assert.equal(resStay.cancelled, true);
  assert.equal(restoredHash, "#/speaking/practice/s-draft");
  assert.ok(state.activePage, "controller must stay registered when user cancels leave");
  assert.equal(textarea.value, "unsaved local edit 1");

  // 3. beforeunload while dirty sets returnValue without tearing down pagehide listener
  const unloadEvt = {
    type: "beforeunload",
    defaultPrevented: false,
    returnValue: undefined,
    preventDefault() { this.defaultPrevented = true; },
  };
  window.dispatchEvent(unloadEvt);
  assert.equal(unloadEvt.defaultPrevented, true);
  assert.ok(state.activePage, "beforeunload cancel must not destroy page");
  assert.equal((winListeners.get("pagehide") || []).length, 1, "pagehide listener must stay attached");

  // 4. Edit latest text, service recovers, retry inside modal saves latest text cleanly and leaves
  textarea.value = "latest recovered draft";
  textarea.dispatchEvent({ type: "input" });
  const leaveRetryPromise = leaveCurrentPage("/history");
  for (let i = 0; i < 6; i += 1) await Promise.resolve();
  assert.equal(putCalls.length, 2); // fails once before user clicks retry
  failDraftPut = false;
  const retryButtons = modalRoot.children[0].children[0].querySelector(".modal-actions").children;
  retryButtons[0].click(); // "重试保存"
  const resRecovered = await leaveRetryPromise;
  assert.equal(resRecovered.cancelled, false);
  assert.equal(putCalls.length, 3);
  assert.equal(putCalls[2].text, "latest recovered draft");
  assert.equal(savedServerText, "latest recovered draft");
  assert.equal(state.activePage, null);
}

// 5. Explicit "放弃并离开" when save fails leaves without saving, and pagehide sends 1 keepalive PUT
{
  putCalls.length = 0;
  failDraftPut = true;
  await speakingPracticeView("s-draft", nextRouteSeq());
  const textarea = document.getElementById("sp-answer-text");
  textarea.value = "throwaway draft";
  textarea.dispatchEvent({ type: "input" });
  const leaveDiscardPromise = leaveCurrentPage("/history");
  for (let i = 0; i < 6; i += 1) await Promise.resolve();
  const discardBtns = modalRoot.children[0].children[0].querySelector(".modal-actions").children;
  discardBtns[2].click(); // "放弃并离开"
  const resDiscard = await leaveDiscardPromise;
  assert.equal(resDiscard.cancelled, false);
  assert.equal(state.activePage, null);

  // Fresh open -> edit -> pagehide sends keepalive PUT once
  putCalls.length = 0;
  await speakingPracticeView("s-draft", nextRouteSeq());
  const ta2 = document.getElementById("sp-answer-text");
  ta2.value = "tab-close keepalive text";
  ta2.dispatchEvent({ type: "input" });
  window.dispatchEvent({ type: "pagehide" });
  assert.equal(putCalls.length, 1);
  assert.equal(putCalls[0].text, "tab-close keepalive text");
  assert.equal(putCalls[0].keepalive, true);
}

console.log("Speaking R05 autosave & leave guard tests passed.");
