// One playback clock for both views. Pure: driven by tick(dt), no timers.
import { progressAt } from './route.js';

export class PlaybackClock {
  constructor() {
    this.timing = null;
    this.key = null;          // route key the clock is running for
    this.elapsed = 0;
    this.speed = 1;
    this.playing = true;
    this.loop = false;
    this.runs = 0;            // completed cycles (loop mode)
    this._fired = new Set();  // arrivals already emitted in this run
    this._listeners = new Set();
  }

  /** Attach a route timing. Same key = keep position (a view toggle never restarts). */
  setRoute(key, timing, { loop = false, keepPosition = false } = {}) {
    const same = key === this.key;
    this.timing = timing;
    this.loop = loop;
    if (!same || !keepPosition) {
      if (!same) { this.elapsed = 0; this._fired.clear(); this.runs = 0; }
    }
    this.key = key;
  }

  on(fn) { this._listeners.add(fn); return () => this._listeners.delete(fn); }
  get listenerCount() { return this._listeners.size; }
  _emit(ev) { for (const fn of this._listeners) fn(ev); }

  get state() {
    if (!this.timing) return { hop: -1, t: 0, phase: 'idle', done: false };
    return progressAt(this.timing, this.elapsed);
  }

  tick(dtMs) {
    if (!this.timing || !this.playing) return;
    const before = this.elapsed;
    this.elapsed += dtMs * this.speed;
    this._fireArrivals(before, this.elapsed);
    if (this.elapsed >= this.timing.total) {
      if (this.loop) {
        this.elapsed = this.elapsed % this.timing.total;
        this.runs += 1;
        this._fired.clear();
        this._emit({ type: 'loop', runs: this.runs });
        this._fireArrivals(0, this.elapsed);
      } else {
        this.elapsed = this.timing.total;
        this.playing = false;
        this._emit({ type: 'ended' });
      }
    }
  }

  _fireArrivals(from, to) {
    this.timing.segs.forEach((s, i) => {
      if (s.end > from && s.end <= to && !this._fired.has(i)) {
        this._fired.add(i);
        this._emit({ type: 'arrive', hop: i, at: s.end });
      }
    });
  }

  play() {
    if (!this.timing) return;
    if (this.elapsed >= this.timing.total && !this.loop) this.restart();
    this.playing = true; this._emit({ type: 'play' });
  }
  pause() { this.playing = false; this._emit({ type: 'pause' }); }
  toggle() { this.playing ? this.pause() : this.play(); }
  setSpeed(x) { this.speed = Math.min(10, Math.max(0.5, x)); this._emit({ type: 'speed', speed: this.speed }); }

  /** Seek without firing arrivals behind the cursor; arrivals ahead will fire once. */
  seek(ms) {
    if (!this.timing) return;
    this.elapsed = Math.max(0, Math.min(this.timing.total, ms));
    this._fired = new Set(this.timing.segs.map((s, i) => (s.end <= this.elapsed ? i : -1)).filter(i => i >= 0));
    this._emit({ type: 'seek', elapsed: this.elapsed });
  }
  restart() { this.seek(0); this._emit({ type: 'restart' }); }

  /** Jump to the start of the next / previous hop. */
  stepHop(dir) {
    if (!this.timing) return;
    const segs = this.timing.segs, { hop, phase } = this.state;
    let target;
    if (dir > 0) target = phase === 'rest' ? this.timing.total : (segs[hop + 1] ? segs[hop + 1].start : this.timing.restStart);
    else target = (phase === 'travel' && this.elapsed - segs[hop].start > 120) ? segs[hop].start
                : (segs[hop - 1] ? segs[hop - 1].start : 0);
    this.seek(target);
  }

  snapshot() {
    return { key: this.key, elapsed: this.elapsed, speed: this.speed, playing: this.playing,
             loop: this.loop, fired: [...this._fired] };
  }
}

/** Shared animation loop: every view registers here; inactive views unregister. */
export class FrameLoop {
  constructor() { this._fns = new Map(); this._id = 0; }
  add(name, fn) {
    if (this._fns.has(name)) return () => this.remove(name);     // never duplicate a subscription
    this._fns.set(name, fn);
    return () => this.remove(name);
  }
  remove(name) { this._fns.delete(name); }
  has(name) { return this._fns.has(name); }
  get size() { return this._fns.size; }
  tick(now, dt) { for (const fn of this._fns.values()) fn(now, dt); }
}
