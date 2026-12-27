function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function merge(base, overlay) {
  const out = { ...(base || {}) };
  for (const [key, value] of Object.entries(overlay || {})) {
    if (isObject(value) && isObject(out[key])) out[key] = merge(out[key], value);
    else out[key] = value;
  }
  return out;
}

function hasKeys(value) {
  return isObject(value) && Object.keys(value).length > 0;
}

/**
 * One in-flight draft request; edits made while a request is running are merged
 * and sent afterwards.  An ACK only marks the exact generation it saved.
 */
export class SaveQueue {
  constructor(sendFn, onStatus = () => {}) {
    this.sendFn = sendFn;
    this.onStatus = onStatus;
    this.pending = {};
    this.gen = 0;
    this.savedGen = 0;
    this.inFlight = false;
    this.inFlightPromise = null;
    this.timer = null;
    this.maxTimer = null;
    this.error = null;
  }

  get status() {
    if (this.error) return "error";
    if (this.inFlight || hasKeys(this.pending)) return "saving";
    if (this.savedGen > 0) return "saved";
    return "idle";
  }

  queue(patch, { immediate = false } = {}) {
    this.pending = merge(this.pending, patch);
    this.gen += 1;
    this.error = null;
    this.onStatus(this.status);
    if (immediate) this._send();
    else this._schedule();
  }

  _schedule() {
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this._send(), 300);
    if (!this.maxTimer) {
      this.maxTimer = window.setTimeout(() => this._send(), 1000);
    }
  }

  _clearTimers() {
    window.clearTimeout(this.timer);
    window.clearTimeout(this.maxTimer);
    this.timer = null;
    this.maxTimer = null;
  }

  async _send() {
    this._clearTimers();
    if (this.inFlight || !hasKeys(this.pending)) return;
    const gen = this.gen;
    const payload = this.pending;
    this.pending = {};
    this.inFlight = true;
    this.error = null;
    this.onStatus("saving");
    this.inFlightPromise = (async () => {
      try {
        await this.sendFn(payload);
        this.savedGen = gen;
        if (this.gen === gen && !hasKeys(this.pending)) {
          this.onStatus("saved");
        } else {
          this.onStatus("saving");
          this._schedule();
        }
      } catch (err) {
        this.pending = merge(payload, this.pending);
        this.error = err;
        this.onStatus("error");
      } finally {
        this.inFlight = false;
        this.inFlightPromise = null;
      }
    })();
    await this.inFlightPromise;
  }

  hasPending() {
    return this.inFlight || hasKeys(this.pending) || Boolean(this.error);
  }

  async flush() {
    this._clearTimers();
    let guard = 0;
    while ((this.inFlight || hasKeys(this.pending)) && guard < 20) {
      guard += 1;
      if (this.inFlight) {
        await this.inFlightPromise;
        if (this.error) break;
      } else {
        await this._send();
        if (this.error) break;
      }
    }
    return !this.error && !hasKeys(this.pending);
  }

  retry() {
    this.error = null;
    return this._send();
  }

  destroy() {
    this._clearTimers();
  }
}
