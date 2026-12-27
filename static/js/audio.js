/** Thin wrapper around HTMLAudioElement with segment loading, rate control, and seek-on-metadata. */
export class AudioController {
  constructor({ onEnded, onTime, onState } = {}) {
    this.audio = new Audio();
    this.audio.preload = "auto";
    this.audio.volume = 0.8;
    this.playbackRate = 1.0;
    this.onEnded = onEnded || (() => {});
    this.onTime = onTime || (() => {});
    this.onState = onState || (() => {});
    this.seekTo = null;
    this.audio.addEventListener("ended", () => this.onEnded());
    this.audio.addEventListener("timeupdate", () => this.onTime(this.positionMs, this.durationMs));
    this.audio.addEventListener("play", () => this.onState(true));
    this.audio.addEventListener("pause", () => this.onState(false));
    this.audio.addEventListener("loadedmetadata", () => {
      this.audio.playbackRate = this.playbackRate;
      if (this.seekTo !== null) {
        try {
          this.audio.currentTime = Math.max(0, this.seekTo);
        } catch {
          // Ignore a seek before the media is ready.
        }
        this.seekTo = null;
      }
    });
  }

  get positionMs() {
    return Math.round((this.audio.currentTime || 0) * 1000);
  }

  get durationMs() {
    return Number.isFinite(this.audio.duration) ? Math.round(this.audio.duration * 1000) : null;
  }

  get paused() {
    return this.audio.paused;
  }

  load(src, positionMs = 0) {
    this.pause();
    this.seekTo = Math.max(0, Number(positionMs) || 0) / 1000;
    this.audio.src = src;
    this.audio.playbackRate = this.playbackRate;
    this.audio.load();
  }

  async play() {
    this.audio.playbackRate = this.playbackRate;
    return this.audio.play();
  }

  pause() {
    try {
      this.audio.pause();
    } catch {
      // No-op.
    }
  }

  setVolume(value) {
    this.audio.volume = Math.max(0, Math.min(1, Number(value)));
  }

  setPlaybackRate(rate) {
    const clamped = Math.max(0.5, Math.min(2.0, Number(rate) || 1.0));
    this.playbackRate = clamped;
    this.audio.playbackRate = clamped;
  }

  seek(ms) {
    if (!Number.isFinite(this.audio.duration)) {
      this.seekTo = Math.max(0, Number(ms) || 0) / 1000;
      return;
    }
    this.audio.currentTime = Math.max(0, Math.min(this.audio.duration, Number(ms) / 1000));
  }

  skip(deltaMs) {
    this.seek(this.positionMs + (Number(deltaMs) || 0));
  }

  destroy() {
    this.pause();
    this.audio.removeAttribute("src");
    this.audio.load();
  }
}
