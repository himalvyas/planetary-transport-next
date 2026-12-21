/* Offline renderer for recorded Geant4 steps. Coordinates stay in world metres.
 * A dashed arc bounds the local inspection window. A solid arc is the physical rim.
 * We never connect adjacent rows, even when they belong to the same track. */
(() => {
  'use strict';

  const TAU = 2 * Math.PI;
  const palette = {gamma: '#ffad61', neutron: '#48ddc5'};
  const bg = '#0a202c';
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const number = (n, fallback) => Number.isFinite(n) ? n : fallback;
  const length = n => {
    const [x, unit] = n >= 1000 ? [n / 1000, 'km'] : n >= 1 ? [n, 'm'] : [n * 1000, 'mm'];
    return Number(x.toPrecision(4)) + ' ' + unit;
  };
  function spacing(size) {
    const power = Math.pow(10, Math.floor(Math.log10(size)));
    return [1, 2, 2.5, 5, 10].find(x => x * power >= size) * power;
  }

  // Clip a finite segment to a vertical cylinder and two horizontal end planes.
  // Projection onto the line avoids cancellation when one endpoint is many km away.
  function clip(a, b, frame) {
    const x = a[0] - frame.x, y = a[1] - frame.y;
    const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
    let lo = 0, hi = 1;
    const d = Math.hypot(dx, dy);
    if (d > 0) {
      const along = -(x * dx + y * dy) / d;
      const normal = Math.abs(x * dy - y * dx) / d;
      if (normal > frame.r) return null;
      const half = Math.sqrt((frame.r - normal) * (frame.r + normal));
      lo = Math.max(lo, (along - half) / d);
      hi = Math.min(hi, (along + half) / d);
    } else if (Math.hypot(x, y) > frame.r) return null;
    if (dz !== 0) {
      const t0 = (frame.low - a[2]) / dz, t1 = (frame.high - a[2]) / dz;
      lo = Math.max(lo, Math.min(t0, t1));
      hi = Math.min(hi, Math.max(t0, t1));
    } else if (a[2] < frame.low || a[2] > frame.high) return null;
    if (lo > hi) return null;
    const at = t => [a[0] + dx * t, a[1] + dy * t, a[2] + dz * t];
    return {a: lo === 0 ? a : at(lo), b: hi === 1 ? b : at(hi),
            start: lo === 0, end: hi === 1};
  }

  // Portion of a real world-space circle inside another disc. Two complementary
  // arcs bound the lens when an off-axis source only illuminates part of the area.
  function arc(circle, mask, z) {
    const dx = mask.x - circle.x, dy = mask.y - circle.y;
    const d = Math.hypot(dx, dy), r = circle.r;
    if (d >= r + mask.r || (d + mask.r <= r && d + r > mask.r)) return [];
    const angle = Math.atan2(dy, dx);
    const half = d + r <= mask.r ? Math.PI :
      Math.acos(clamp((d * d + r * r - mask.r * mask.r) / (2 * d * r), -1, 1));
    const steps = clamp(Math.ceil(64 * half), 16, 208);
    const points = [];
    for (let i = 0; i <= steps; i++) {
      const t = angle - half + 2 * half * i / steps;
      points.push([circle.x + r * Math.cos(t), circle.y + r * Math.sin(t), z]);
    }
    return points;
  }

  function step(row, plane, radius) {
    if (!row || !Object.hasOwn(palette, row.particle)) return null;
    const a = [row.x0_m, row.y0_m, row.z0_m], b = [row.x1_m, row.y1_m, row.z1_m];
    if (!a.every(Number.isFinite) || !b.every(Number.isFinite)) return null;
    // A downward arrival at the upper face. A step starting on this face must
    // not create a second marker. This geometric annotation is not a tally.
    let hit = null;
    if (a[2] > plane + 1e-8 && b[2] <= plane + 1e-8) {
      const t = Math.min(1, (a[2] - plane) / (a[2] - b[2]));
      const x = a[0] + (b[0] - a[0]) * t, y = a[1] + (b[1] - a[1]) * t;
      if (Math.hypot(x, y) < radius) hit = [x, y, plane];
    }
    return {row, a, b, hit};
  }

  function scene(cfg) {
    const h = cfg.height_m, plane = 0.001 + number(cfg.detector_mm, 10) / 1000;
    const radius = cfg.radius_m;
    if (!(h > plane && radius > 0 && Number.isFinite(h + radius))) return null;
    const sx = number(cfg.offset_x_m, 0), sy = number(cfg.offset_y_m, 0);
    const sourceRadius = Math.max(0, number(cfg.disc_radius_m, 0));
    const reach = Math.max(1.72 * h, 1.25 * sourceRadius);
    const offset = Math.hypot(sx, sy);
    // Keep the origin for centred studies. For displaced beams follow the source
    // without expanding a three-metre experiment into a many-kilometre view.
    const shift = offset > reach ? 1 : offset > 0.7 * reach ? 0.5 : 0;
    const x = sx * shift, y = sy * shift;
    const size = Math.max(reach, 1.12 * (sourceRadius + offset * (1 - shift)));
    return {x, y, size, source: [sx, sy, h], sourceRadius, plane,
            disc: {x: 0, y: 0, r: radius}};
  }

  function camera(model, width, height, yaw, pitch, zoom, pan) {
    const {x, y, size, source} = model;
    const h = source[2], focusZ = 0.40 * h;
    const extent = size / Math.min(1, zoom);
    const frame = {x, y, r: extent, low: -0.45 * extent, high: h + 0.5 * extent};
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const distance = 7.2 * extent;
    const support = Math.min(size, model.disc.r + Math.hypot(x, y));
    const scale = zoom * Math.min(width * 0.455 / size, height / (1.02 * h + 0.93 * support));
    const cx = width / 2 + pan.x, cyScreen = 0.484 * height + pan.y;
    // The same scalar is applied to all three axes. Perspective is the only
    // source of foreshortening. The complete clipped cylinder is in front.
    function project(point) {
      const u = point[0] - x, v = point[1] - y, w = point[2] - focusZ;
      const along = sy * u - cy * v;
      const depth = cp * along + sp * w;
      const k = scale * distance / (distance - depth);
      return [cx + k * (cy * u + sy * v), cyScreen + k * (sp * along - cp * w), depth];
    }
    return {project, frame, scale, cy, sy, cp, sp};
  }

  function path(ctx, points, project) {
    ctx.beginPath();
    for (let i = 0; i < points.length; ++i) {
      const p = project(points[i]);
      if (!i) ctx.moveTo(p[0], p[1]);
      else ctx.lineTo(p[0], p[1]);
    }
  }
  function stroke(ctx, colour, width = 1) {
    ctx.lineWidth = width;
    ctx.strokeStyle = colour;
    ctx.stroke();
  }
  function dot(ctx, point, r) {
    ctx.moveTo(point[0] + r, point[1]);
    ctx.arc(point[0], point[1], r, 0, TAU);
  }
  function line(ctx, a, b) {
    ctx.moveTo(a[0], a[1]);
    ctx.lineTo(b[0], b[1]);
  }

  function surface(ctx, view, model) {
    const {disc, plane} = model;
    const {frame, project, scale} = view;
    const rim = arc(disc, frame, plane);
    const cutoff = arc(frame, disc, plane);
    const boundary = rim.length && disc.r === frame.r && !frame.x && !frame.y
      ? [] : cutoff;
    if (!rim.length && !boundary.length) return;
    const centre = project([frame.x, frame.y, plane]);
    const inside = Math.hypot(frame.x, frame.y);
    const maxR = Math.min(disc.r, inside + frame.r);
    const increment = spacing(Math.min(disc.r, frame.r) / 6);
    ctx.save();
    path(ctx, rim.concat(boundary), project);
    ctx.closePath();
    const fill = ctx.createRadialGradient(centre[0], centre[1], 0, centre[0], centre[1],
                                          Math.max(1, frame.r * scale));
    fill.addColorStop(0, '#1a4756');
    fill.addColorStop(0.68, '#123845');
    fill.addColorStop(1, '#0c2c39');
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.clip();

    // The grid is a metric reference, independent of the experimental binning.
    const first = Math.max(1, Math.ceil((inside - frame.r) / increment));
    for (let k = first; k * increment < maxR; k++) {
      const ring = arc({x: 0, y: 0, r: k * increment}, frame, plane);
      path(ctx, ring, project);
      stroke(ctx, k % 2 ? '#76c3d344' : '#8bcdd960', 0.8);
    }
    for (let i = 0; i < 16; ++i) {
      const t = i * TAU / 16;
      const segment = clip([0, 0, plane], [maxR * Math.cos(t), maxR * Math.sin(t), plane], frame);
      if (!segment) continue;
      ctx.beginPath();
      line(ctx, project(segment.a), project(segment.b));
      stroke(ctx, i % 4 ? '#84c2d029' : '#95d7e46b', i % 4 ? 0.7 : 0.95);
    }
    ctx.restore();
    if (rim.length) {
      path(ctx, rim, project);
      stroke(ctx, '#9fd9e4b3', 1.25);
    }
    if (boundary.length) {
      ctx.setLineDash([4, 5]);
      path(ctx, boundary, project);
      stroke(ctx, '#87c2d286', 1.0);
      ctx.setLineDash([]);
    }
  }

  function label(ctx, value, x, y, align = 'left') {
    ctx.textAlign = align;
    ctx.lineJoin = 'round';
    ctx.lineWidth = 3.5;
    ctx.strokeStyle = '#0a202ce6';
    ctx.strokeText(value, x, y);
    ctx.fillStyle = '#d8ecf0';
    ctx.fillText(value, x, y);
  }

  function reference(ctx, view, model, width, height) {
    const {source, plane, sourceRadius} = model;
    const {project, frame, cy, sy, cp, sp} = view;
    const lamp = project(source), foot = project([source[0], source[1], plane]);
    const small = width < 490;
    ctx.save();
    ctx.font = (small ? '10px' : '11px') + ' system-ui, sans-serif';
    if (sourceRadius > 0) {
      const ring = arc({x: source[0], y: source[1], r: sourceRadius}, frame, source[2]);
      path(ctx, ring, project);
      ctx.fillStyle = '#aadee824';
      ctx.fill();
      stroke(ctx, '#c6edf7a1', 1.1);
    }
    if (Math.abs(foot[1] - lamp[1]) > 16) {
      ctx.beginPath();
      line(ctx, lamp, foot);
      ctx.setLineDash([2, 4]);
      stroke(ctx, '#def5fa94');
      ctx.setLineDash([]);
      ctx.beginPath();
      line(ctx, [foot[0] - 4, foot[1]], [foot[0] + 4, foot[1]]);
      line(ctx, [foot[0], foot[1] - 3], [foot[0], foot[1] + 3]);
      stroke(ctx, '#cbf2ffaa');
    }
    if (lamp[0] >= 0 && lamp[0] < width && lamp[1] > 0 && lamp[1] < height) {
      ctx.beginPath();
      dot(ctx, lamp, 6);
      stroke(ctx, '#f4fcffe0', 1);
      ctx.beginPath();
      dot(ctx, lamp, 2.5);
      ctx.fillStyle = '#fff';
      ctx.fill();
      const text = 'Source  ' + length(source[2]);
      const right = lamp[0] < width - ctx.measureText(text).width - 42;
      const sign = right ? 1 : -1, rise = lamp[1] > 34 ? -18 : 22;
      ctx.beginPath();
      line(ctx, [lamp[0] + sign * 5, lamp[1] + Math.sign(rise) * 5],
           [lamp[0] + sign * 18, lamp[1] + rise]);
      ctx.lineTo(lamp[0] + sign * 28, lamp[1] + rise);
      stroke(ctx, '#d7f1f4a8');
      const labelX = lamp[0] + sign * 33;
      ctx.fillStyle = '#0a202ce0';
      ctx.fillRect(labelX - (right ? 3 : ctx.measureText(text).width + 3), lamp[1] + rise - 9,
                   ctx.measureText(text).width + 6, 18);
      label(ctx, text, labelX, lamp[1] + rise + 3, right ? 'left' : 'right');
    }
    // Small orientation triad uses the same camera basis as the world.
    const origin = [small ? 35 : 41, height - (small ? 33 : 38)];
    const unit = small ? 16 : 21;
    ctx.font = '10px system-ui, sans-serif';
    for (const [name, dx, dy] of [['X', cy, sy * sp], ['Y', sy, -cy * sp], ['Z', 0, -cp]]) {
      if (Math.hypot(dx, dy) < 0.14) continue;
      ctx.beginPath();
      line(ctx, origin, [origin[0] + dx * unit, origin[1] + dy * unit]);
      stroke(ctx, '#bbdfebaa', 1.15);
      label(ctx, name, origin[0] + dx * (unit + 9), origin[1] + dy * (unit + 9) + 3, 'center');
    }
    const physical = spacing((small ? 35 : 50) / view.scale);
    const end = width - 18, start = end - physical * view.scale, bottom = height - 17;
    ctx.beginPath();
    line(ctx, [start, bottom - 4], [start, bottom]);
    ctx.lineTo(end, bottom);
    ctx.lineTo(end, bottom - 4);
    stroke(ctx, '#b8dce4b8');
    label(ctx, length(physical) + ' at focus', end, bottom - 9, 'right');
    ctx.restore();
  }

  const span = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
  function nearest(segments, x, y, limit) {
    let best = null, bestSq = limit * limit;
    for (const segment of segments) {
      const {p, q} = segment;
      const dx = q[0] - p[0], dy = q[1] - p[1];
      const t = clamp(((x - p[0]) * dx + (y - p[1]) * dy) / (dx*dx + dy*dy || 1), 0, 1);
      const distance = (p[0] + t*dx - x) ** 2 + (p[1] + t*dy - y) ** 2;
      if (distance <= bestSq) { best = segment; bestSq = distance; }
    }
    return best;
  }

  // Taper cut ends gently. No cap or endpoint marker is drawn as an interaction.
  function pointBetween(a, b, fraction) {
    return [a[0] + (b[0]-a[0]) * fraction, a[1] + (b[1]-a[1]) * fraction];
  }

  function trajectories(ctx, rows, view, width, height) {
    const visible = [];
    const groups = {neutron: [], gamma: []};
    for (const item of rows) {
      const part = clip(item.a, item.b, view.frame);
      if (!part) continue;
      const p = view.project(part.a), q = view.project(part.b);
      if (Math.max(p[0], q[0]) < -4 || Math.min(p[0], q[0]) > width + 4 ||
          Math.max(p[1], q[1]) < -4 || Math.min(p[1], q[1]) > height + 4) continue;
      const hit = item.hit && Math.hypot(item.hit[0] - view.frame.x, item.hit[1] - view.frame.y) <= view.frame.r
        ? view.project(item.hit) : null;
      const segment = {row: item.row, p, q, hit, start: part.start, end: part.end,
                       depth: p[2] + q[2], pixels: span(p, q)};
      visible.push(segment);
      groups[item.row.particle].push(segment);
    }

    ctx.save();
    ctx.lineCap = 'round';
    for (const [species, group] of Object.entries(groups)) {
      if (group.length === 0) continue;
      const colour = palette[species];
      // Bucket by depth. Batch strokes to keep work bounded in dense showers.
      const buckets = [[], [], [], []], fades = [];
      let weight = 0;
      for (const segment of group) {
        const level = clamp(Math.floor(2 + segment.depth / view.frame.r), 0, 3);
        buckets[level].push(segment);
        weight += Math.min(1, segment.pixels / 55);
      }
      const alpha = clamp(7 / Math.sqrt(weight + 1), 0.26, 0.9);
      for (let i = 0; i < buckets.length; ++i) {
        ctx.beginPath();
        for (const s of buckets[i]) {
          if (s.start && s.end) {
            line(ctx, s.p, s.q);
          } else {
            const t = Math.min(0.24, 28 / (s.pixels || 1));
            const p = s.start ? s.p : pointBetween(s.p, s.q, t);
            const q = s.end ? s.q : pointBetween(s.q, s.p, t);
            line(ctx, p, q);
            if (!s.start) fades.push([p, s.p]);
            if (!s.end) fades.push([q, s.q]);
          }
        }
        if (weight < 100) {
          ctx.globalAlpha = 0.095;
          stroke(ctx, colour, 3.7);
        }
        ctx.globalAlpha = alpha * (0.68 + i * 0.115);
        stroke(ctx, colour, weight > 400 ? 0.82 : 1.23);
      }
      if (fades.length) {
        for (let j = 0; j < 6; j++) {
          ctx.beginPath();
          for (const [a, b] of fades)
            line(ctx, pointBetween(a, b, j / 6), pointBetween(a, b, (j + 1) / 6));
          ctx.globalAlpha = alpha * (5.6 - j) / 6;
          stroke(ctx, colour, weight > 400 ? 0.82 : 1.23);
        }
      }
      ctx.fillStyle = colour;
      ctx.globalAlpha = Math.min(1, alpha + 0.08);
      ctx.beginPath();
      for (const s of group) {
        if (s.end && s.pixels > 4) dot(ctx, s.q, weight > 250 ? 0.91 : 1.45);
      }
      ctx.fill();
      ctx.beginPath();
      for (const s of group) if (s.hit) dot(ctx, s.hit, 2.4);
      ctx.globalAlpha = 0.96;
      stroke(ctx, bg, 1.75);
      ctx.fill();
      ctx.beginPath();
      for (const s of group) if (s.hit) dot(ctx, s.hit, 4.6);
      ctx.globalAlpha = 0.42;
      stroke(ctx, colour, 1);
    }
    ctx.restore();
    return visible;
  }

  function highlight(ctx, visible, selected) {
    const colour = palette[selected.row.particle];
    ctx.save();
    ctx.lineCap = 'round';
    ctx.beginPath();
    for (const {row, p, q} of visible) {
      if (row.event === selected.row.event && row.track === selected.row.track) line(ctx, p, q);
    }
    stroke(ctx, bg, 4.1);
    stroke(ctx, colour, 2.25);
    ctx.beginPath();
    line(ctx, selected.p, selected.q);
    stroke(ctx, '#ffffff', 1.5);
    for (const point of [selected.start && selected.p, selected.end && selected.q]) {
      if (!point) continue;
      ctx.beginPath();
      dot(ctx, point, 3.7);
      ctx.fillStyle = bg;
      ctx.fill();
      stroke(ctx, '#ffffff', 1.4);
    }
    ctx.restore();
  }

  window.TrackView = class TrackView {
    constructor(canvas, onPick) {
      this.canvas = canvas;
      this.ctx = canvas.getContext('2d');
      this.back = canvas.ownerDocument.createElement('canvas');
      this.onPick = typeof onPick === 'function' ? onPick : () => {};
      this.particle = 'all';
      this.event = null;
      this.model = null;
      this.rows = [];
      this.visible = [];
      this.chosen = null;
      this.pointers = new Map();
      this.remove = [];
      this.frame = null;
      this.dirty = true;
      this.dead = false;
      this.width = this.height = 0;
      if (!canvas.hasAttribute('tabindex')) canvas.tabIndex = 0;
      if (!canvas.hasAttribute('aria-label')) canvas.setAttribute('aria-label',
        'Recorded particle paths. Arrow keys rotate, plus or minus zoom, brackets inspect steps and Home resets.');
      canvas.style.touchAction = 'none';
      const listen = (node, type, handler, options) => {
        node.addEventListener(type, handler, options);
        this.remove.push(() => node.removeEventListener(type, handler, options));
      };
      listen(canvas, 'pointerdown', e => this._press(e));
      listen(canvas, 'pointermove', e => this._move(e));
      listen(canvas, 'pointerup', e => this._end(e, true));
      listen(canvas, 'pointercancel', e => this._end(e, false));
      listen(canvas, 'lostpointercapture', e => this._end(e, false));
      listen(canvas, 'pointerleave', e => {
        if (!this.pointers.size && e.pointerType === 'mouse') this._pick(null);
      });
      listen(canvas, 'wheel', e => {
        if (!this.model) return;
        e.preventDefault();
        const [x, y] = this._coords(e);
        const ticks = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? this.height : 1);
        this._zoom(Math.exp(-0.0018 * clamp(ticks, -400, 400)), x, y);
      }, {passive: false});
      listen(canvas, 'dblclick', () => this.reset());
      listen(canvas, 'keydown', e => this._key(e));
      listen(window, 'resize', () => this._schedule());
      if (window.ResizeObserver) {
        this.observer = new window.ResizeObserver(() => this._schedule());
        this.observer.observe(canvas);
      }
      this.reset();
    }

    setData(run, tracks) {
      const ready = run && run.config && (!run.status || run.status === 'complete');
      this.model = ready && Array.isArray(tracks) && tracks.length ? scene(run.config) : null;
      this.rows = this.model ? tracks.slice(0, 12000)
        .map(row => step(row, this.model.plane, this.model.disc.r)).filter(Boolean) : [];
      if (!this.rows.length) this.model = null;
      this.particle = 'all';
      this.event = null;
      this.filtered = this.rows;
      this.visible = [];
      this.reset();
    }

    setFilter({particle = 'all', event = null} = {}) {
      this.particle = particle;
      this.event = event;
      this.filtered = this.rows.filter(({row}) =>
        (particle === 'all' || row.particle === particle) && (event === null || row.event === event));
      this.visible = [];
      this._pick(null);
      this._schedule();
    }

    reset() {
      this.yaw = 0.60;
      this.pitch = 0.395;
      this.zoom = 1;
      this.pan = {x: 0, y: 0};
      this.pointers.clear();
      this._pick(null);
      this.canvas.style.cursor = this.model ? 'grab' : 'default';
      this._schedule();
    }

    destroy() {
      this.dead = true;
      if (this.frame !== null) window.cancelAnimationFrame(this.frame);
      for (const remove of this.remove) remove();
      this.observer?.disconnect();
      this.pointers.clear();
      this.rows = this.visible = this.filtered = [];
      this.chosen = this.model = null;
      this.back.width = this.back.height = 0;
    }

    _schedule() {
      if (this.dead) return;
      this.dirty = true;
      if (this.frame !== null) return;
      this.frame = window.requestAnimationFrame(() => {
        this.frame = null;
        this._draw();
      });
    }

    _draw() {
      const rect = this.canvas.getBoundingClientRect();
      const w = rect.width, h = rect.height;
      if (w < 2 || h < 2) return;
      this.width = w;
      this.height = h;
      const dpr = Math.min(window.devicePixelRatio || 1, 3, Math.sqrt(4000000 / (w * h)));
      const ww = Math.round(w * dpr), hh = Math.round(h * dpr);
      for (const canvas of [this.canvas, this.back]) {
        if (canvas.width !== ww) canvas.width = ww;
        if (canvas.height !== hh) canvas.height = hh;
      }
      const ctx = this.back.getContext('2d');
      this.dpr = dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, w + 1, h + 1);
      this.visible = [];
      if (this.model && this.filtered.length) {
        const view = camera(this.model, w, h, this.yaw, this.pitch, this.zoom, this.pan);
        surface(ctx, view, this.model);
        this.visible = trajectories(ctx, this.filtered, view, w, h);
        reference(ctx, view, this.model, w, h);
      }
      this.dirty = false;
      this._paint();
    }

    _paint() {
      // Hover only repaints the selected track over a cached projection.
      const ctx = this.ctx;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.drawImage(this.back, 0, 0);
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      if (!this.chosen) return;
      const selected = this.visible.find(item => item.row === this.chosen);
      if (selected) highlight(ctx, this.visible, selected);
    }

    _pick(segment) {
      const row = segment?.row ?? null;
      if (row === this.chosen) return;
      this.chosen = row;
      this.canvas.style.cursor = row ? 'pointer' : this.model ? 'grab' : 'default';
      if (!this.dirty) this._paint();
      this.onPick(row);
    }

    _coords(e) {
      const rect = this.canvas.getBoundingClientRect();
      return [e.clientX - rect.left, e.clientY - rect.top];
    }

    _press(e) {
      if (!this.model || e.button !== 0) return;
      const p = this._coords(e);
      this.pointers.set(e.pointerId, {point: p, start: p, drag: false});
      if (this.pointers.size > 1) for (const ptr of this.pointers.values()) ptr.drag = true;
      this.canvas.setPointerCapture?.(e.pointerId);
      this.canvas.style.cursor = 'grabbing';
    }

    _move(e) {
      if (!this.model) return;
      const p = this._coords(e), item = this.pointers.get(e.pointerId);
      if (!item) {
        if (!this.pointers.size && !this.dirty && e.pointerType !== 'touch')
          this._pick(nearest(this.visible, p[0], p[1], 7));
        return;
      }
      if (!item.drag && span(item.start, p) < 3) return;
      item.drag = true;
      const [x, y] = item.point, dx = p[0] - x, dy = p[1] - y;
      this._pick(null);
      this.canvas.style.cursor = 'grabbing';
      if (this.pointers.size > 1) {
        const other = [...this.pointers.values()].find(ptr => ptr !== item).point;
        this._zoom(span(other, p) / Math.max(1, span(other, item.point)),
                   (other[0] + x)/2, (other[1] + y)/2);
        this.pan.x += dx / 2;
        this.pan.y += dy / 2;
      } else if (e.shiftKey) {
        this.pan.x += dx;
        this.pan.y += dy;
      } else {
        this.yaw -= dx * 0.009;
        this.pitch = clamp(this.pitch + dy * 0.006, -1.52, 1.52);
      }
      item.point = p;
      this._schedule();
    }

    _end(e, tap) {
      const ptr = this.pointers.get(e.pointerId);
      if (!ptr) return;
      this.pointers.delete(e.pointerId);
      if (tap && !ptr.drag) {
        const [x, y] = this._coords(e);
        this._pick(nearest(this.visible, x, y, e.pointerType === 'touch' ? 15 : 7));
      }
      this.canvas.style.cursor = this.pointers.size ? 'grabbing' : this.chosen ? 'pointer' : 'grab';
    }

    _zoom(factor, x, y) {
      const zoom = clamp(this.zoom * factor, 0.01, 32);
      const ratio = zoom / this.zoom;
      this.pan.x = (x - this.width / 2) * (1 - ratio) + this.pan.x * ratio;
      this.pan.y = (y - this.height * 0.484) * (1 - ratio) + this.pan.y * ratio;
      this.zoom = zoom;
      this._pick(null);
      this._schedule();
    }

    _key(e) {
      if (!this.model || e.ctrlKey || e.metaKey || e.altKey) return;
      switch (e.key) {
        case 'ArrowLeft': this.yaw += 0.12; break;
        case 'ArrowRight': this.yaw -= 0.12; break;
        case 'ArrowUp': this.pitch = Math.min(1.52, this.pitch + 0.08); break;
        case 'ArrowDown': this.pitch = Math.max(-1.52, this.pitch - 0.08); break;
        case 'Home': case 'r': case 'R': this.reset(); break;
        case '+': case '=': case '-': case '_':
          this._zoom(e.key === '+' || e.key === '=' ? 1.2 : 1 / 1.2,
                     this.width / 2, this.height * 0.484);
          break;
        case '[': case ']': {
          const n = this.visible.length;
          const i = this.visible.findIndex(s => s.row === this.chosen);
          const next = e.key === ']' ? (i + 1) % n : (i <= 0 ? n - 1 : i - 1);
          if (n) this._pick(this.visible[next]);
          e.preventDefault();
          return;
        }
        case 'Escape': this._pick(null); e.preventDefault(); return;
        default: return;
      }
      e.preventDefault();
      this._pick(null);
      this._schedule();
    }
  };
})();
