// Moving pulses for the live overview (map/app/js/flow.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Flow, along } from '../../map/app/js/flow.js';

const seq = xs => { let i = 0; return () => xs[i++ % xs.length]; };

test('cyan pulse rates share the budget in proportion to (per-minute rate)^0.6', () => {
  const f = new Flow({ budget: 100 });
  f.set('a', [{ key: 'x', perMin: 1000 }, { key: 'y', perMin: 10 }]);
  const [x, y] = f.lists.a;
  assert.ok(Math.abs(x.rate + y.rate - 100) < 1e-9);
  assert.ok(Math.abs(x.rate / y.rate - Math.pow(100, 0.6)) < 1e-6);
});

test('leaks pulse faster with a higher score; long links take longer', () => {
  const f = new Flow();
  f.set('l', [{ key: 1, s: 0, km: 100 }, { key: 2, s: 90, km: 9000 }]);
  const [lo, hi] = f.lists.l;
  assert.ok(hi.rate > lo.rate && hi.dur > lo.dur && hi.dur <= 3200 && lo.dur >= 900);
});

test('direction follows the measured share; unknown share is 50/50', () => {
  const f = new Flow({ rand: seq([0, 0.7]) });            // spawn draw 0 (< rate), direction draw 0.7
  f.set('a', [{ key: 'k', perMin: 60, share: 0.9 }]);
  f.on.l = false;
  f.tick(1000, 16);
  assert.equal(f.pulses.length, 1);
  assert.equal(f.pulses[0].rev, false);                     // 0.7 < 0.9: goes a -> b
  const g = new Flow({ rand: seq([0, 0.7]) });
  g.set('a', [{ key: 'k', perMin: 60, share: null }]);
  g.tick(1000, 16);
  assert.equal(g.pulses[0].rev, true);                      // 0.7 >= 0.5
});

test('pulses follow their link across updates and vanish with it; dim stops new ones', () => {
  const f = new Flow({ rand: () => 0 });
  f.set('l', [{ key: 7, s: 50 }, { key: 8, s: 50 }]);
  f.tick(0, 16);
  assert.equal(f.pulses.length, 2);
  f.set('l', [{ key: 8, s: 50 }]);                          // 7 gone, 8 moved to index 0
  assert.deepEqual(f.pulses.map(p => [p.key, p.i]), [[8, 0]]);
  f.dim = true; f.tick(10, 16);
  assert.equal(f.pulses.length, 1);
  f.tick(10000, 16);                                        // finished, none spawned
  assert.equal(f.pulses.length, 0);
});

test('screen gives head-last points and reverses for reverse pulses', () => {
  const f = new Flow({ rand: () => 0 });
  f.set('l', [{ key: 1, s: 60, km: 0 }]);                   // dur 900 ms
  f.tick(0, 16);
  const seen = [];
  const out = f.screen(450, (list, i, us) => { seen.push(us); return us.map(u => [u, 0, true]); });
  assert.equal(out.length, 1);
  assert.equal(out[0].kind, 'suspect');
  const us = seen[0];
  assert.ok(us[us.length - 1] > us[0]);                     // head is the last point, a -> b
  assert.deepEqual(along([[0, 0], [10, 20]], 0.5), [5, 10]);
});
