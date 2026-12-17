// node --test tests/js/   (pure modules only: no browser needed)
import test from 'node:test';
import assert from 'node:assert/strict';
import { PlaybackClock, FrameLoop } from '../../map/app/js/clock.js';
import { simRoute, routeTiming, buildRoute, progressAt, neighbourhood } from '../../map/app/js/route.js';
import { createStore, loadPrefs, savePrefs, DEFAULT_PREFS } from '../../map/app/js/state.js';
import { curve2D, haversineKm, arcPeak } from '../../map/app/js/geo.js';

const sim = () => { const r = simRoute(); return { r, t: routeTiming(r, { cycleMs: 4000 }) }; };

test('simulation route is Dublin, London, Frankfurt, Warsaw with the last hop suspect', () => {
  const { r } = sim();
  assert.deepEqual(r.hops.map(h => h.asn), [64512, 64513, 64514, 64515]);
  assert.deepEqual(r.segs.map(s => s.kind), ['announce', 'announce', 'suspect']);
  assert.equal(r.simulation, true);
});

test('sim timing: hops are distance-based, Warsaw lands at about 90% of a 4 s cycle', () => {
  const { t } = sim();
  assert.equal(t.total, 4000);
  const ends = t.segs.map(s => s.end / t.total);
  assert.ok(ends[0] < ends[1] && ends[1] < ends[2]);
  assert.ok(Math.abs(ends[2] - 0.90) < 0.02, `warsaw at ${ends[2]}`);
  const d = t.segs.map(s => s.end - s.start);
  assert.ok(d[2] > d[0], 'longer hop travels longer');
});

test('each arrival fires exactly once per run', () => {
  const { r, t } = sim(); const c = new PlaybackClock(); const got = [];
  c.on(e => e.type === 'arrive' && got.push(e.hop));
  c.setRoute(r.key, t, { loop: false });
  for (let i = 0; i < 400; i++) c.tick(16);
  assert.deepEqual(got, [0, 1, 2]);
});

test('pause half way along Frankfurt to Warsaw, toggle state 10 times, resume: one Warsaw arrival', () => {
  const { r, t } = sim(); const c = new PlaybackClock(); const got = [];
  c.on(e => e.type === 'arrive' && got.push(e.hop));
  c.setRoute(r.key, t, { loop: false });
  const mid = (t.segs[2].start + t.segs[2].end) / 2;
  while (c.elapsed < mid) c.tick(10);
  c.pause();
  const snap = c.snapshot();
  for (let i = 0; i < 10; i++) { c.setRoute(r.key, t, { loop: false }); c.tick(100); }   // a view toggle re-attaches the same route
  assert.equal(c.elapsed, snap.elapsed, 'position kept while paused');
  assert.equal(c.state.hop, 2);
  c.play();
  for (let i = 0; i < 200; i++) c.tick(16);
  assert.deepEqual(got.filter(h => h === 2), [2]);
});

test('seek marks arrivals behind the cursor as already fired', () => {
  const { r, t } = sim(); const c = new PlaybackClock(); const got = [];
  c.on(e => e.type === 'arrive' && got.push(e.hop));
  c.setRoute(r.key, t); c.seek(t.segs[1].end + 1);
  for (let i = 0; i < 400; i++) c.tick(16);
  assert.deepEqual(got, [2]);
});

test('loop mode emits loop and re-fires arrivals once per cycle', () => {
  const { r, t } = sim(); const c = new PlaybackClock(); const got = []; let loops = 0;
  c.on(e => { if (e.type === 'arrive') got.push(e.hop); if (e.type === 'loop') loops++; });
  c.setRoute(r.key, t, { loop: true });
  for (let i = 0; i < 500; i++) c.tick(16);     // 8 s = 2 cycles
  assert.equal(loops, 2);
  assert.equal(got.length, 6);
});

test('speed is clamped to 0.5..10', () => {
  const c = new PlaybackClock(); c.setSpeed(50); assert.equal(c.speed, 10); c.setSpeed(0.1); assert.equal(c.speed, 0.5);
});

test('FrameLoop never duplicates a subscription', () => {
  const l = new FrameLoop(); let n = 0;
  for (let i = 0; i < 10; i++) { l.add('3d', () => n++); l.remove('3d'); l.add('3d', () => n++); }
  assert.equal(l.size, 1); l.tick(0, 16); assert.equal(n, 1);
});

test('store unsubscribe removes the listener', () => {
  const s = createStore({ a: 1 }); const off = s.subscribe(() => {});
  assert.equal(s.listenerCount, 1); off(); assert.equal(s.listenerCount, 0);
});

test('prefs survive a save/load round trip and bad JSON falls back to defaults', () => {
  const mem = new Map(); const st = { getItem: k => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
  savePrefs(st, { ...DEFAULT_PREFS, mode: '3d', speed: 2 });
  assert.equal(loadPrefs(st).mode, '3d'); assert.equal(loadPrefs(st).speed, 2);
  mem.set('bgp-map-prefs', '{bad'); assert.deepEqual(loadPrefs(st), DEFAULT_PREFS);
});

test('real route: unlocated hop stays in the path but its links are undrawable', () => {
  const ases = { 1: { cc: 'DE', pos: [50, 8] }, 2: { cc: null, pos: null }, 3: { cc: 'PL', pos: [52, 21] } };
  const ev = { id: 7, status: 'open', paths: [{ raw: [3, 2, 1], ann: [1, 2, 3], segments: [['announce', null], ['unknown', 'unlocated']],
               suspect_edge: null, suspect_status: 'edge-unlocated', leak_type: null, loop_asns: [], unknown_links: 0 }] };
  const r = buildRoute(ev, 0, ases);
  assert.equal(r.hops.length, 3);
  assert.equal(r.segs.some(s => !s.drawable), true);
  const t = routeTiming(r);
  assert.ok(t.total >= 3600 && t.total <= 11000);
});

test('progressAt walks travel then pause then rest', () => {
  const { t } = sim();
  assert.equal(progressAt(t, t.segs[0].start + 1).phase, 'travel');
  assert.equal(progressAt(t, t.total - 1).phase, 'rest');
});

test('neighbourhood depth grows the set', () => {
  const e = [[1, 2, 1], [2, 3, 1], [3, 4, 1]];
  assert.deepEqual([...neighbourhood(e, 1, 1)].sort(), [1, 2]);
  assert.deepEqual([...neighbourhood(e, 1, 3)].sort(), [1, 2, 3, 4]);
});

test('geo: 2D curve ends on its endpoints, arc peak is bounded', () => {
  const c = curve2D([53.35, -6.26], [52.23, 21.01], 48, 0.2);
  assert.ok(Math.abs(c[0][0] + 6.26) < 1e-6 && Math.abs(c.at(-1)[1] - 52.23) < 1e-6);
  assert.ok(arcPeak(3) <= 0.11 && arcPeak(0.001) >= 0.012);
  assert.ok(Math.abs(haversineKm([53.35, -6.26], [51.5, -0.13]) - 464) < 10);
});
