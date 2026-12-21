// Exercise the offline canvas controller with real sample rows and no browser dependencies.
// Run from the project root with node tests/test_tracks.cjs.
'use strict';

const assert = require('node:assert/strict');
const sample = require('../planetary_transport/studio/sample.json');
const run = sample.run;
const tracks = sample.track_fields
  ? sample.tracks.map(row => Object.fromEntries(sample.track_fields.map((k, i) => [k, row[i]])))
  : sample.tracks;
const queued = new Map();
let nextID = 0;
function flush() {
  const frames = [...queued.values()];
  queued.clear();
  frames.forEach(fn => fn());
  assert.equal(queued.size, 0, 'The view should be idle after rendering');
}

class Events {
  listeners = {};
  addEventListener(k, fn) { this.listeners[k] = fn; }
  removeEventListener(k) { delete this.listeners[k]; }
  send(type, event = {}) {
    this.listeners[type]({type, preventDefault() {}, ...event});
  }
}

global.window = Object.assign(new Events(), {
  devicePixelRatio: 2,
  requestAnimationFrame(fn) { queued.set(++nextID, fn); return nextID; },
  cancelAnimationFrame(id) { queued.delete(id); },
});

function finite(...values) {
  assert.ok(values.every(Number.isFinite), 'Invalid projected coordinates');
}
class Canvas extends Events {
  constructor() {
    super();
    this.style = {};
    this.ownerDocument = {createElement: () => new Canvas()};
    this.rect = {left: 0, top: 0, width: 780, height: 390};
    this.ctx = {
      setTransform: finite, fillRect: finite, moveTo: finite, lineTo: finite, arc: finite,
      fillText(t, x, y) { finite(x, y); },
      strokeText(t, x, y) { finite(x, y); },
      measureText(t) { return {width: t.length * 6}; },
      createRadialGradient(...args) { finite(...args); return {addColorStop() {}}; },
      drawImage() {}, beginPath() {}, closePath() {}, clip() {}, setLineDash() {},
      save() {}, restore() {}, stroke() {}, fill() {},
    };
  }
  hasAttribute() { return true; }
  getContext() { return this.ctx; }
  getBoundingClientRect() { return this.rect; }
}

require('../planetary_transport/studio/tracks.js');
const canvas = new Canvas();
let selected = null;
const view = new window.TrackView(canvas, row => { selected = row; });
view.setData(run, tracks);
flush();
assert.equal(canvas.width, 1560);
assert.equal(canvas.height, 780);
assert.ok(view.visible.length > 0 && view.visible.length <= tracks.length);
const original = new Set(tracks);
assert.ok(view.visible.every(s => original.has(s.row)), 'Every displayed step is measured');
assert.ok(view.visible.some(s => s.hit), 'Sample should cross the detector');
view.setFilter({particle: 'neutron', event: 0});
flush();
assert.ok(view.visible.length > 0);
assert.ok(view.visible.every(s => s.row.event === 0 && s.row.particle === 'neutron'));
canvas.send('keydown', {key: ']'});
assert.equal(selected, view.visible[0].row);
canvas.send('keydown', {key: 'ArrowLeft'});
assert.equal(selected, null);
canvas.send('keydown', {key: '+'});
assert.ok(view.zoom > 1);
canvas.send('keydown', {key: 'Home'});
assert.equal(view.zoom, 1);
flush();

const config = {height_m: 1, detector_mm: 10, radius_m: 1};
const crossing = {
  event: 2, track: 1, step: 1, parent: 0, particle: 'gamma',
  x0_m: 0, y0_m: 0, z0_m: 1, x1_m: 0, y1_m: 0, z1_m: 0.011,
};
const continuation = {...crossing, step: 2, z0_m: 0.011, z1_m: 0.001};
const through = {...crossing, x0_m: -100000, x1_m: 100000, z0_m: 0.45, z1_m: 0.45};
const distant = {...through, y0_m: 20000, y1_m: 20000};
view.setData({config}, [crossing, continuation, through, distant]);
flush();
assert.equal(view.visible.length, 3, 'Clip a crossing segment with both endpoints outside');
assert.equal(view.visible.filter(s => s.hit).length, 1, 'A shared boundary endpoint counts once');
assert.ok(!view.visible[2].start && !view.visible[2].end, 'Clipping must not invent endpoints');
const {p, q} = view.visible[0];
const touch = {pointerId: 1, pointerType: 'touch', button: 0,
               clientX: (p[0] + q[0])/2, clientY: (p[1] + q[1])/2};
canvas.send('pointerdown', touch);
canvas.send('pointerup', touch);
canvas.send('pointerleave', touch);
assert.equal(selected, crossing, 'Touch selection must survive implicit pointer leave');
canvas.send('pointerdown', touch);
const yaw = view.yaw;
canvas.send('pointermove', {...touch, clientX: touch.clientX + 50});
canvas.send('pointerup', touch);
assert.notEqual(view.yaw, yaw);
assert.equal(selected, null);
flush();
canvas.rect = {left: 0, top: 0, width: 340, height: 300};
window.send('resize');
flush();
assert.equal(canvas.width, 680);
assert.equal(canvas.height, 600);
view.setData({config, status: 'stopped'}, [crossing]);
flush();
assert.equal(view.visible.length, 0);
view.setData(run, []);
flush();
assert.equal(view.visible.length, 0);
view.destroy();
assert.equal(Object.keys(canvas.listeners).length, 0);
assert.equal(Object.keys(window.listeners).length, 0);
console.log('Track projection, clipping, picking, filters, controls and empty states passed.');
