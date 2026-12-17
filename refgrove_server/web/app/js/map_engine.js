// High-performance Canvas 2D interactive map engine (2D/3D morph, non-overlapping labels with hysteresis,
// animated citation curves, glide/drop-in updates, thought pin, between path, year fade, touch & trackpad).

import { FIELD_COLORS_DARK, resolvedTheme, reducedMotion } from "./state.js";

const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
const easeInOutCubic = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
  if (!m) return [150, 165, 155];
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function rgbStr(rgb, a = 1) {
  return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${a})`;
}

// Darken pastel palette colors slightly on light canvas so dots & outlines maintain crisp contrast.
function adaptColor(hex, isLight) {
  const [r, g, b] = hexToRgb(hex);
  if (!isLight) return [r, g, b];
  const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  if (lum <= 0.52) return [r, g, b];
  const k = 0.62;
  return [Math.round(r * k), Math.round(g * k), Math.round(b * k)];
}

function yearColorRgb(year, minY, maxY, isLight) {
  if (!year) return isLight ? [120, 130, 124] : [115, 128, 120];
  const t = maxY > minY ? clamp((year - minY) / (maxY - minY), 0, 1) : 1;
  // Smooth botanical sage -> teal -> blossom ramp
  const a = isLight ? [72, 118, 92] : [110, 178, 140];
  const b = isLight ? [184, 58, 87] : [255, 157, 176];
  return [
    Math.round(a[0] + (b[0] - a[0]) * t),
    Math.round(a[1] + (b[1] - a[1]) * t),
    Math.round(a[2] + (b[2] - a[2]) * t),
  ];
}

function statusColorRgb(status, isLight) {
  if (status === "read") return isLight ? [35, 107, 48] : [143, 214, 148];
  if (status === "reading") return isLight ? [184, 58, 87] : [255, 157, 176];
  if (status === "to_read") return isLight ? [148, 95, 0] : [242, 193, 78];
  return isLight ? [116, 128, 120] : [132, 146, 137];
}

function shortTitle(s, max = 30) {
  if (!s) return "";
  return s.length > max ? s.slice(0, max - 1).trimEnd() + "…" : s;
}

export function createMapEngine(canvas, callbacks = {}) {
  const ctx = canvas.getContext("2d", { alpha: false });
  let W = 800;
  let H = 600;
  let dpr = Math.min(window.devicePixelRatio || 1, 2.5);

  // Data state
  let points = [];       // enriched point records
  let byId = new Map();  // id -> point
  let fields = [];       // Field[]
  let fieldById = new Map();
  let topicById = new Map();
  let similarEdges = []; // [[idA, idB, score]]
  let citesEdges = [];   // [[fromId, toId]]
  let adjSimilar = new Map(); // id -> Set<id>
  let adjCites = new Map();   // id -> Set<id> (outgoing)
  let adjCitedBy = new Map(); // id -> Set<id> (incoming)
  let minYear = 2015;
  let maxYear = 2026;

  // View state
  let camX = 0;
  let camY = 0;
  let zoom = 1;
  let mode3d = false;
  let morphT = 0;       // 0 = 2D, 1 = 3D
  let morphStart = 0;
  let morphFrom = 0;
  let morphTo = 0;
  const MORPH_MS = 600;

  // 3D orbit
  let yaw = 0.42;
  let pitch = 0.28;
  let vyaw = 0;
  let vpitch = 0;

  // Display options
  let showSimilar = false;
  let showCites = false;
  let colorBy = "field"; // field | topic | year | status
  let activeFields = new Set(); // empty = all shown
  let yearCutoff = null; // null = all

  // Interactive selection / overlays
  let hoveredId = null;
  let selectedId = null;
  let edgeAnimStart = 0;
  const EDGE_ANIM_MS = 460;
  let thought = null;    // { text, x, y, p3, near:[{id, score}], dropAt }
  let between = null;    // { ids: Set, pathIds: int[], coords: [[x,y]] }
  let ripples = [];      // [{ x, y, p3, start, color }]

  // Glide animation on map updates
  let glideStart = 0;
  const GLIDE_MS = 700;
  let gliding = false;

  // Label hysteresis memory
  let prevLabels = new Set();
  let labelCacheFrame = 0;

  // Camera fit animation
  let camAnim = null; // { start, dur, x0, y0, z0, x1, y1, z1 }

  // Pointer & touch interaction
  const pointers = new Map();
  let dragStart = null;
  let lastPtr = null;
  let dragged = false;
  let pinchStartDist = 0;
  let pinchStartZoom = 1;
  let lastClientX = 0;
  let lastClientY = 0;

  // Render scheduling (only draw when dirty or animating)
  let dirty = true;
  let rafId = 0;
  let destroyed = false;
  let lastFrameMs = 0;
  let frameTimes = [];

  function markDirty() {
    dirty = true;
    if (!rafId && !destroyed) {
      rafId = requestAnimationFrame(tick);
    }
  }

  function resize() {
    const rect = canvas.getBoundingClientRect();
    W = Math.max(1, Math.floor(rect.width));
    H = Math.max(1, Math.floor(rect.height));
    dpr = Math.min(window.devicePixelRatio || 1, 2.5);
    canvas.width = Math.floor(W * dpr);
    canvas.height = Math.floor(H * dpr);
    markDirty();
  }

  function baseScale() {
    return Math.min(W, H) * 0.41;
  }

  function project2D(wx, wy) {
    const s = baseScale() * zoom;
    return [W * 0.5 + (wx - camX) * s, H * 0.5 - (wy - camY) * s];
  }

  function project3D(p3) {
    const x = p3[0];
    const y = p3[1];
    const z = p3[2];
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    const x1 = x * cy - z * sy;
    const z1 = x * sy + z * cy;
    const y2 = y * cp - z1 * sp;
    const z2 = y * sp + z1 * cp;
    const dist = 3.5;
    const persp = dist / Math.max(0.8, dist - z2);
    const s = baseScale() * zoom * 0.78 * persp;
    return [W * 0.5 + x1 * s, H * 0.5 - y2 * s, z2, persp];
  }

  function projectPoint(wx, wy, p3, mt) {
    if (mt <= 0.001) {
      const [sx, sy] = project2D(wx, wy);
      return [sx, sy, 0, 1];
    }
    const [sx3, sy3, z3, p3scale] = project3D(p3 || [wx, wy, 0]);
    if (mt >= 0.999) return [sx3, sy3, z3, p3scale];
    const [sx2, sy2] = project2D(wx, wy);
    return [
      sx2 + (sx3 - sx2) * mt,
      sy2 + (sy3 - sy2) * mt,
      z3 * mt,
      1 + (p3scale - 1) * mt,
    ];
  }

  function screenToWorld2D(sx, sy) {
    const s = baseScale() * zoom;
    return [(sx - W * 0.5) / s + camX, (H * 0.5 - sy) / s + camY];
  }

  function rebuildIndexes() {
    adjSimilar.clear();
    adjCites.clear();
    adjCitedBy.clear();
    for (const e of similarEdges) {
      const a = e[0], b = e[1];
      if (!adjSimilar.has(a)) adjSimilar.set(a, new Set());
      if (!adjSimilar.has(b)) adjSimilar.set(b, new Set());
      adjSimilar.get(a).add(b);
      adjSimilar.get(b).add(a);
    }
    for (const e of citesEdges) {
      const from = e[0], to = e[1];
      if (!adjCites.has(from)) adjCites.set(from, new Set());
      if (!adjCitedBy.has(to)) adjCitedBy.set(to, new Set());
      adjCites.get(from).add(to);
      adjCitedBy.get(to).add(from);
    }
  }

  function setData(data, { animate = true } = {}) {
    const now = performance.now();
    const hadPrev = points.length > 0;
    const prevMap = new Map();
    for (const p of points) prevMap.set(p.id, p);

    fields = data.fields || [];
    fieldById.clear();
    topicById.clear();
    fields.forEach((f, idx) => {
      const col = f.color || FIELD_COLORS_DARK[idx % FIELD_COLORS_DARK.length];
      const fObj = { ...f, color: col };
      fieldById.set(f.id, fObj);
      for (const t of f.topics || []) {
        topicById.set(t.id, { ...t, field_id: f.id, color: t.color || col });
      }
    });

    const rawPts = data.points || [];
    let loY = Infinity, hiY = -Infinity;
    for (const rp of rawPts) {
      if (rp.year) {
        if (rp.year < loY) loY = rp.year;
        if (rp.year > hiY) hiY = rp.year;
      }
    }
    if (loY <= hiY) { minYear = loY; maxYear = hiY; }

    const doAnim = animate && hadPrev && !reducedMotion();
    const nextPts = [];
    byId.clear();
    let anyMoved = false;

    for (const rp of rawPts) {
      const old = prevMap.get(rp.id);
      const p3 = Array.isArray(rp.p3) && rp.p3.length === 3 ? rp.p3 : [rp.x, rp.y, 0];
      const rec = {
        ...rp,
        p3,
        x0: old ? old.cx : rp.x,
        y0: old ? old.cy + (doAnim && !old ? 0.18 : 0) : rp.y,
        p30: old ? [...old.cp3] : [p3[0], p3[1] + (doAnim ? 0.18 : 0), p3[2]],
        cx: old ? old.cx : rp.x,
        cy: old ? old.cy : rp.y,
        cp3: old ? [...old.cp3] : [...p3],
        sx: 0,
        sy: 0,
        sz: 0,
        sp: 1,
        r: 4.2,
        yearAlpha: (yearCutoff === null || !rp.year || rp.year <= yearCutoff) ? 1 : 0,
        hoverT: old ? old.hoverT : 0,
        isNew: doAnim && !old,
      };
      if (doAnim && !old) {
        rec.y0 = rp.y + 0.18;
        rec.cy = rec.y0;
        rec.p30 = [p3[0], p3[1] + 0.18, p3[2]];
        rec.cp3 = [...rec.p30];
        const fCol = fieldById.get(rp.field)?.color || "#FF9DB0";
        ripples.push({ x: rp.x, y: rp.y, p3, start: now, color: fCol });
        anyMoved = true;
      } else if (doAnim && old && (Math.hypot(old.cx - rp.x, old.cy - rp.y) > 0.002)) {
        anyMoved = true;
      }
      nextPts.push(rec);
      byId.set(rec.id, rec);
    }

    points = nextPts;
    similarEdges = data.similar || [];
    citesEdges = data.cites || [];
    rebuildIndexes();

    if (anyMoved) {
      gliding = true;
      glideStart = now;
    } else {
      gliding = false;
    }

    // Compute 3D centroids for fields and topics so 3D labels follow groups
    for (const f of fieldById.values()) { f._sx = 0; f._sy = 0; f._sz = 0; f._n = 0; }
    for (const t of topicById.values()) { t._sx = 0; t._sy = 0; t._sz = 0; t._n = 0; }
    for (const p of points) {
      const f = fieldById.get(p.field);
      if (f) { f._sx += p.p3[0]; f._sy += p.p3[1]; f._sz += p.p3[2]; f._n++; }
      const t = topicById.get(p.topic);
      if (t) { t._sx += p.p3[0]; t._sy += p.p3[1]; t._sz += p.p3[2]; t._n++; }
    }
    for (const f of fieldById.values()) {
      f.p3 = f._n ? [f._sx / f._n, f._sy / f._n, f._sz / f._n] : [f.x || 0, f.y || 0, 0];
    }
    for (const t of topicById.values()) {
      t.p3 = t._n ? [t._sx / t._n, t._sy / t._n, t._sz / t._n] : [t.x || 0, t.y || 0, 0];
    }

    if (!hadPrev) fit(false);
    markDirty();
  }

  let fitZoom = 1;                              // names change with how far you are in from the whole map

  function fit(animate = true) {
    if (!points.length) {
      camX = 0; camY = 0; zoom = 1;
      markDirty();
      return;
    }
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const p of points) {
      if (activeFields.size && !activeFields.has(p.field)) continue;
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    }
    if (!Number.isFinite(minX)) { minX = -1; maxX = 1; minY = -1; maxY = 1; }
    const tx = (minX + maxX) * 0.5;
    const ty = (minY + maxY) * 0.5;
    const spanX = Math.max(0.25, maxX - minX);
    const spanY = Math.max(0.25, maxY - minY);
    const bs = baseScale();
    const zx = (W * 0.78) / (spanX * bs);
    const zy = (H * 0.74) / (spanY * bs);
    const tz = clamp(Math.min(zx, zy), 0.55, 4.5);
    if (!activeFields.size) fitZoom = tz;

    if (mode3d) {
      yaw = 0.42;
      pitch = 0.28;
      vyaw = 0;
      vpitch = 0;
    }

    if (animate && !reducedMotion()) {
      camAnim = { start: performance.now(), dur: 380, x0: camX, y0: camY, z0: zoom, x1: tx, y1: ty, z1: tz };
    } else {
      camAnim = null;
      camX = tx; camY = ty; zoom = tz;
    }
    markDirty();
  }

  function focusPaper(id, targetZoom = 2.6) {
    const p = byId.get(id);
    if (!p) return;
    setSelected(id);
    const tz = Math.max(zoom, targetZoom);
    if (!reducedMotion()) {
      camAnim = { start: performance.now(), dur: 420, x0: camX, y0: camY, z0: zoom, x1: p.cx, y1: p.cy, z1: tz };
    } else {
      camX = p.cx; camY = p.cy; zoom = tz;
    }
    markDirty();
  }

  function set3D(on) {
    if (mode3d === !!on) return;
    mode3d = !!on;
    if (reducedMotion()) {
      morphT = mode3d ? 1 : 0;
      morphStart = 0;
    } else {
      morphFrom = morphT;
      morphTo = mode3d ? 1 : 0;
      morphStart = performance.now();
    }
    vyaw = 0; vpitch = 0;
    markDirty();
  }

  function setSelected(id) {
    if (selectedId === id) return;
    selectedId = id;
    edgeAnimStart = reducedMotion() ? 0 : performance.now();
    markDirty();
  }

  function setThought(th) {
    thought = th ? {
      ...th,
      p3: Array.isArray(th.p3) && th.p3.length === 3 ? th.p3 : [th.x, th.y, 0],
      nearSet: new Set((th.near || []).map((n) => n.id)),
      dropAt: performance.now(),
    } : null;
    if (thought && !reducedMotion()) {
      ripples.push({ x: thought.x, y: thought.y, p3: thought.p3, start: performance.now(), color: "#FF9DB0" });
    }
    if (thought) {
      camAnim = reducedMotion() ? null : { start: performance.now(), dur: 420, x0: camX, y0: camY, z0: zoom, x1: thought.x, y1: thought.y, z1: Math.max(zoom, 1.8) };
      if (!camAnim) { camX = thought.x; camY = thought.y; zoom = Math.max(zoom, 1.8); }
    }
    markDirty();
  }

  function setBetween(bt) {
    if (!bt || !bt.path?.length) {
      between = null;
      markDirty();
      return;
    }
    const pathIds = bt.path.map((p) => p.id);
    between = {
      pathIds,
      idSet: new Set(pathIds),
      coords: bt.points || pathIds.map((id) => {
        const pt = byId.get(id);
        return pt ? [pt.cx, pt.cy] : [0, 0];
      }),
    };
    markDirty();
  }

  function isPointVisibleInFilter(p) {
    if (activeFields.size && !activeFields.has(p.field)) return false;
    return true;
  }

  function getVisibleInView() {
    const out = [];
    for (const p of points) {
      if (!isPointVisibleInFilter(p)) continue;
      if (p.yearAlpha < 0.05) continue;
      if (p.sx >= -12 && p.sx <= W + 12 && p.sy >= -12 && p.sy <= H + 12) {
        out.push(p);
      }
    }
    out.sort((a, b) => (b.cited_by || 0) - (a.cited_by || 0));
    return out;
  }

  function hitTest(sx, sy) {
    let best = null;
    let bestDist = 18;
    // Check front-to-back (higher z first in 3D)
    for (let i = points.length - 1; i >= 0; i--) {
      const p = points[i];
      if (!isPointVisibleInFilter(p) || p.yearAlpha < 0.08) continue;
      const dx = p.sx - sx;
      const dy = p.sy - sy;
      const hitR = Math.max(10, p.r + 5);
      const d = Math.hypot(dx, dy);
      if (d <= hitR && d < bestDist) {
        bestDist = d;
        best = p;
      }
    }
    return best;
  }

  // ---- Drawing helpers
  function drawSmoothHull(hullPts, fillCol, strokeCol) {
    if (!hullPts || hullPts.length < 3) return;
    const screenPts = hullPts.map(([hx, hy]) => project2D(hx, hy));
    ctx.beginPath();
    const n = screenPts.length;
    const firstMidX = (screenPts[n - 1][0] + screenPts[0][0]) * 0.5;
    const firstMidY = (screenPts[n - 1][1] + screenPts[0][1]) * 0.5;
    ctx.moveTo(firstMidX, firstMidY);
    for (let i = 0; i < n; i++) {
      const cur = screenPts[i];
      const nxt = screenPts[(i + 1) % n];
      ctx.quadraticCurveTo(cur[0], cur[1], (cur[0] + nxt[0]) * 0.5, (cur[1] + nxt[1]) * 0.5);
    }
    ctx.closePath();
    ctx.fillStyle = fillCol;
    ctx.fill();
    ctx.strokeStyle = strokeCol;
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  function drawCurvedArrow(x1, y1, x2, y2, progress, color, width = 1.4, drawHead = true) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 6) return;
    const curve = Math.min(36, len * 0.18);
    const cx = (x1 + x2) * 0.5 - (dy / len) * curve;
    const cy = (y1 + y2) * 0.5 + (dx / len) * curve;

    // Sub-bezier for progress in [0, 1] using De Casteljau
    const t = clamp(progress, 0, 1);
    const q0x = x1 + (cx - x1) * t;
    const q0y = y1 + (cy - y1) * t;
    const q1x = cx + (x2 - cx) * t;
    const q1y = cy + (y2 - cy) * t;
    const ex = q0x + (q1x - q0x) * t;
    const ey = q0y + (q1y - q0y) * t;

    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.quadraticCurveTo(q0x, q0y, ex, ey);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();

    if (drawHead && t > 0.15) {
      const ang = Math.atan2(ey - q0y, ex - q0x);
      const hl = 5.5 + width;
      ctx.beginPath();
      ctx.moveTo(ex, ey);
      ctx.lineTo(ex - hl * Math.cos(ang - 0.42), ey - hl * Math.sin(ang - 0.42));
      ctx.lineTo(ex - hl * Math.cos(ang + 0.42), ey - hl * Math.sin(ang + 0.42));
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
    }
  }

  function render(now) {
    const t0 = performance.now();
    let keepRunning = false;
    const isLight = document.documentElement.dataset.theme === "light" || resolvedTheme() === "light";
    const bgHex = isLight ? "#F6F5EF" : "#0D110E";
    const blossomRgb = isLight ? [184, 58, 87] : [255, 157, 176];
    const leafRgb = isLight ? [35, 107, 48] : [143, 214, 148];
    const textRgb = isLight ? [23, 32, 26] : [238, 241, 234];
    const mutedRgb = isLight ? [82, 97, 87] : [147, 160, 150];

    // 1. Update animations
    if (camAnim) {
      const u = clamp((now - camAnim.start) / camAnim.dur, 0, 1);
      const e = easeOutCubic(u);
      camX = camAnim.x0 + (camAnim.x1 - camAnim.x0) * e;
      camY = camAnim.y0 + (camAnim.y1 - camAnim.y0) * e;
      zoom = camAnim.z0 + (camAnim.z1 - camAnim.z0) * e;
      if (u < 1) keepRunning = true;
      else camAnim = null;
    }

    if (morphStart) {
      const u = clamp((now - morphStart) / MORPH_MS, 0, 1);
      morphT = morphFrom + (morphTo - morphFrom) * easeInOutCubic(u);
      if (u < 1) keepRunning = true;
      else { morphT = morphTo; morphStart = 0; }
    }

    if (mode3d && !dragStart && (Math.abs(vyaw) > 0.0002 || Math.abs(vpitch) > 0.0002)) {
      yaw += vyaw;
      pitch = clamp(pitch + vpitch, -1.38, 1.38);
      vyaw *= 0.91;
      vpitch *= 0.91;
      keepRunning = true;
    }

    if (gliding) {
      const u = clamp((now - glideStart) / GLIDE_MS, 0, 1);
      const e = easeOutCubic(u);
      for (const p of points) {
        p.cx = p.x0 + (p.x - p.x0) * e;
        p.cy = p.y0 + (p.y - p.y0) * e;
        p.cp3[0] = p.p30[0] + (p.p3[0] - p.p30[0]) * e;
        p.cp3[1] = p.p30[1] + (p.p3[1] - p.p30[1]) * e;
        p.cp3[2] = p.p30[2] + (p.p3[2] - p.p30[2]) * e;
      }
      if (u < 1) keepRunning = true;
      else gliding = false;
    }

    let edgeProgress = 1;
    if (selectedId && edgeAnimStart) {
      const u = clamp((now - edgeAnimStart) / EDGE_ANIM_MS, 0, 1);
      edgeProgress = easeOutCubic(u);
      if (u < 1) keepRunning = true;
      else edgeAnimStart = 0;
    }

    // Update hover scales and year fade smoothly
    const denseFactor = points.length > 1200 ? 0.68 : 1;
    for (const p of points) {
      const wantYear = (yearCutoff === null || !p.year || p.year <= yearCutoff) ? 1 : 0;
      if (Math.abs(p.yearAlpha - wantYear) > 0.01) {
        p.yearAlpha += (wantYear - p.yearAlpha) * (reducedMotion() ? 1 : 0.24);
        keepRunning = true;
      } else {
        p.yearAlpha = wantYear;
      }
      const wantHover = p.id === hoveredId ? 1 : 0;
      if (Math.abs(p.hoverT - wantHover) > 0.01) {
        p.hoverT += (wantHover - p.hoverT) * (reducedMotion() ? 1 : 0.3);
        keepRunning = true;
      } else {
        p.hoverT = wantHover;
      }
      const [sx, sy, sz, sp] = projectPoint(p.cx, p.cy, p.cp3, morphT);
      p.sx = sx;
      p.sy = sy;
      p.sz = sz;
      p.sp = sp;
      const baseR = (4.1 * denseFactor + Math.min(7.2, Math.sqrt(p.cited_by || 0) * 1.75 * denseFactor));
      const zoomBoost = clamp(0.85 + Math.log2(Math.max(1, zoom)) * 0.22, 0.78, 1.45);
      p.r = baseR * zoomBoost * (0.68 + 0.32 * sp) * (1 + 0.42 * p.hoverT);
    }

    // Depth sort when in 3D
    if (morphT > 0.01) {
      points.sort((a, b) => a.sz - b.sz);
    }

    // Focus/dim set calculation
    let focusSet = null;
    if (between) {
      focusSet = between.idSet;
    } else if (thought) {
      focusSet = thought.nearSet;
    } else if (selectedId && byId.has(selectedId)) {
      focusSet = new Set([selectedId]);
      for (const n of adjSimilar.get(selectedId) || []) focusSet.add(n);
      for (const n of adjCites.get(selectedId) || []) focusSet.add(n);
      for (const n of adjCitedBy.get(selectedId) || []) focusSet.add(n);
    }

    // 2. Clear canvas
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = bgHex;
    ctx.fillRect(0, 0, W, H);

    // 3. Draw topic hulls (2D only, fade out during 3D morph)
    if (morphT < 0.85) {
      const hullFade = 1 - morphT / 0.85;
      for (const t of topicById.values()) {
        if (!t.hull || t.hull.length < 3) continue;
        if (activeFields.size && !activeFields.has(t.field_id)) continue;
        const rgb = adaptColor(t.color, isLight);
        drawSmoothHull(
          t.hull,
          rgbStr(rgb, (isLight ? 0.075 : 0.05) * hullFade),
          rgbStr(rgb, (isLight ? 0.24 : 0.17) * hullFade),
        );
      }
    }

    // 4. Similar edges
    if (showSimilar) {
      const onlyFocal = zoom < 2.15 || points.length > 1000;
      const focalId = selectedId || hoveredId;
      ctx.lineWidth = 1;
      ctx.beginPath();
      let drawn = 0;
      for (let i = 0; i < similarEdges.length; i++) {
        const e = similarEdges[i];
        const a = byId.get(e[0]);
        const b = byId.get(e[1]);
        if (!a || !b || a.yearAlpha < 0.1 || b.yearAlpha < 0.1) continue;
        if (!isPointVisibleInFilter(a) || !isPointVisibleInFilter(b)) continue;
        if (onlyFocal && focalId) {
          if (a.id !== focalId && b.id !== focalId) continue;
        } else if (onlyFocal && !focalId) {
          if (i > 220) break;
        }
        if ((a.sx < -40 && b.sx < -40) || (a.sx > W + 40 && b.sx > W + 40) ||
            (a.sy < -40 && b.sy < -40) || (a.sy > H + 40 && b.sy > H + 40)) continue;
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(b.sx, b.sy);
        if (++drawn > 900) break;
      }
      ctx.strokeStyle = rgbStr(mutedRgb, isLight ? 0.22 : 0.16);
      ctx.stroke();
    }

    // 5. Global Cites edges (when toggle on, faint background arrows)
    if (showCites) {
      const cap = points.length > 1000 ? 450 : 900;
      let drawn = 0;
      const baseCol = rgbStr(mutedRgb, focusSet ? 0.08 : (isLight ? 0.22 : 0.17));
      for (let i = 0; i < citesEdges.length && drawn < cap; i++) {
        const [fromId, toId] = citesEdges[i];
        if (selectedId && (fromId === selectedId || toId === selectedId)) continue; // drawn highlighted below
        const a = byId.get(fromId);
        const b = byId.get(toId);
        if (!a || !b || a.yearAlpha < 0.1 || b.yearAlpha < 0.1) continue;
        if (!isPointVisibleInFilter(a) || !isPointVisibleInFilter(b)) continue;
        if ((a.sx < -40 && b.sx < -40) || (a.sx > W + 40 && b.sx > W + 40) ||
            (a.sy < -40 && b.sy < -40) || (a.sy > H + 40 && b.sy > H + 40)) continue;
        drawCurvedArrow(a.sx, a.sy, b.sx, b.sy, 1, baseCol, 0.9, zoom >= 1.3);
        drawn++;
      }
    }

    // 6. Selected paper animated citation curves ("cites" = leaf, "cited by" = blossom)
    if (selectedId && byId.has(selectedId)) {
      const selPt = byId.get(selectedId);
      for (const toId of adjCites.get(selectedId) || []) {
        const b = byId.get(toId);
        if (!b || b.yearAlpha < 0.1) continue;
        drawCurvedArrow(selPt.sx, selPt.sy, b.sx, b.sy, edgeProgress, rgbStr(leafRgb, 0.88), 1.65, true);
      }
      for (const fromId of adjCitedBy.get(selectedId) || []) {
        const a = byId.get(fromId);
        if (!a || a.yearAlpha < 0.1) continue;
        drawCurvedArrow(a.sx, a.sy, selPt.sx, selPt.sy, edgeProgress, rgbStr(blossomRgb, 0.88), 1.65, true);
      }
    }

    // 7. Thought pin radiating lines
    if (thought) {
      const [tx, ty] = projectPoint(thought.x, thought.y, thought.p3, morphT);
      for (const n of thought.near || []) {
        const p = byId.get(n.id);
        if (!p || p.yearAlpha < 0.1) continue;
        ctx.beginPath();
        ctx.moveTo(tx, ty);
        ctx.lineTo(p.sx, p.sy);
        ctx.strokeStyle = rgbStr(blossomRgb, 0.25 + (n.score || 0.5) * 0.45);
        ctx.lineWidth = 1.25;
        ctx.stroke();
      }
    }

    // 8. Between path curve
    if (between && between.pathIds.length >= 2) {
      const pts = between.pathIds.map((id) => byId.get(id)).filter(Boolean);
      if (pts.length >= 2) {
        ctx.beginPath();
        ctx.moveTo(pts[0].sx, pts[0].sy);
        for (let i = 1; i < pts.length; i++) {
          ctx.lineTo(pts[i].sx, pts[i].sy);
        }
        ctx.strokeStyle = rgbStr(blossomRgb, 0.92);
        ctx.lineWidth = 2.4;
        ctx.setLineDash([6, 4]);
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    // 9. Ripples (one-shot expanding rings for dropped papers or thought pin)
    if (ripples.length) {
      const alive = [];
      for (const rp of ripples) {
        const u = (now - rp.start) / 680;
        if (u >= 1) continue;
        alive.push(rp);
        keepRunning = true;
        const [rx, ry] = projectPoint(rp.x, rp.y, rp.p3, morphT);
        const rgb = adaptColor(rp.color, isLight);
        ctx.beginPath();
        ctx.arc(rx, ry, 5 + easeOutCubic(u) * 26, 0, Math.PI * 2);
        ctx.strokeStyle = rgbStr(rgb, (1 - u) * 0.78);
        ctx.lineWidth = 1.8;
        ctx.stroke();
      }
      ripples = alive;
    }

    // 10. Draw dots
    for (let i = 0; i < points.length; i++) {
      const p = points[i];
      if (!isPointVisibleInFilter(p) || p.yearAlpha < 0.02) continue;
      if (p.sx < -24 || p.sx > W + 24 || p.sy < -24 || p.sy > H + 24) continue;

      let rgb;
      if (colorBy === "year") {
        rgb = yearColorRgb(p.year, minYear, maxYear, isLight);
      } else if (colorBy === "status") {
        rgb = statusColorRgb(p.status, isLight);
      } else if (colorBy === "topic") {
        const t = topicById.get(p.topic);
        rgb = adaptColor(t?.color || fieldById.get(p.field)?.color || "#FF9DB0", isLight);
      } else {
        rgb = adaptColor(fieldById.get(p.field)?.color || "#FF9DB0", isLight);
      }

      const depthAlpha = morphT > 0.01 ? clamp(0.32 + (p.sz + 1.1) * 0.34, 0.24, 1) : 1;
      const missingYearDim = (yearCutoff !== null && !p.year) ? 0.72 : 1;
      const focusDim = focusSet && !focusSet.has(p.id) && p.id !== hoveredId ? 0.16 : 1;
      const alpha = p.yearAlpha * depthAlpha * missingYearDim * focusDim;

      ctx.beginPath();
      ctx.arc(p.sx, p.sy, p.r, 0, Math.PI * 2);
      ctx.fillStyle = rgbStr(rgb, alpha);
      ctx.fill();

      // Thin ring for "yours" (mine)
      if (p.mine && alpha > 0.12) {
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, p.r + 2.5, 0, Math.PI * 2);
        ctx.strokeStyle = rgbStr(textRgb, alpha * 0.78);
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }

      // Starred diamond notch at top-right
      if (p.starred && alpha > 0.12) {
        const nx = p.sx + p.r * 0.85;
        const ny = p.sy - p.r * 0.85;
        ctx.beginPath();
        ctx.moveTo(nx, ny - 3.2);
        ctx.lineTo(nx + 3.2, ny);
        ctx.lineTo(nx, ny + 3.2);
        ctx.lineTo(nx - 3.2, ny);
        ctx.closePath();
        ctx.fillStyle = isLight ? "#945F00" : "#F2C14E";
        ctx.fill();
      }

      // Selected blossom ring
      if (p.id === selectedId) {
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, p.r + 4.5, 0, Math.PI * 2);
        ctx.strokeStyle = rgbStr(blossomRgb, 1);
        ctx.lineWidth = 2.2;
        ctx.stroke();
      } else if (p.id === hoveredId) {
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, p.r + 3.2, 0, Math.PI * 2);
        ctx.strokeStyle = rgbStr(textRgb, 0.85);
        ctx.lineWidth = 1.5;
        ctx.stroke();
      }
    }

    // Between step number badges
    if (between) {
      ctx.font = '600 10.5px "JetBrains Mono", monospace';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      between.pathIds.forEach((id, idx) => {
        const p = byId.get(id);
        if (!p) return;
        const bx = p.sx;
        const by = p.sy - p.r - 11;
        ctx.beginPath();
        ctx.arc(bx, by, 8.5, 0, Math.PI * 2);
        ctx.fillStyle = rgbStr(blossomRgb, 1);
        ctx.fill();
        ctx.fillStyle = isLight ? "#FFFFFF" : "#0D110E";
        ctx.fillText(String(idx + 1), bx, by + 0.5);
      });
    }

    // Thought pin marker
    if (thought) {
      const dropU = reducedMotion() ? 1 : clamp((now - thought.dropAt) / 360, 0, 1);
      const dropOff = (1 - easeOutCubic(dropU)) * 28;
      if (dropU < 1) keepRunning = true;
      const [tx, ty] = projectPoint(thought.x, thought.y, thought.p3, morphT);
      const py = ty - dropOff;
      ctx.beginPath();
      ctx.arc(tx, py - 11, 7.5, 0, Math.PI * 2);
      ctx.fillStyle = rgbStr(blossomRgb, 1);
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(tx - 5.2, py - 6.5);
      ctx.lineTo(tx, py + 2);
      ctx.lineTo(tx + 5.2, py - 6.5);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      ctx.arc(tx, py - 11, 2.6, 0, Math.PI * 2);
      ctx.fillStyle = isLight ? "#FFFFFF" : "#0D110E";
      ctx.fill();
    }

    // 11. Greedy Non-Overlapping Labels with Hysteresis
    drawLabels(isLight, textRgb, mutedRgb, blossomRgb, focusSet);

    // Record perf metric
    const dt = performance.now() - t0;
    lastFrameMs = dt;
    frameTimes.push(dt);
    if (frameTimes.length > 60) frameTimes.shift();

    dirty = false;
    if (keepRunning && !destroyed) {
      rafId = requestAnimationFrame(tick);
    } else {
      rafId = 0;
    }
  }

  function drawLabels(isLight, textRgb, mutedRgb, blossomRgb, focusSet) {
    const candidates = [];
    const nextVisible = new Set();

    // Always place hovered and selected labels with highest priority
    const addPaperLabel = (p, priority, bold = false) => {
      if (!p || p.yearAlpha < 0.1 || !isPointVisibleInFilter(p)) return;
      if (p.sx < 10 || p.sx > W - 10 || p.sy < 14 || p.sy > H - 14) return;
      const text = shortTitle(p.title, bold ? 38 : 26);
      candidates.push({
        key: `p:${p.id}`,
        kind: "paper",
        text,
        x: p.sx + p.r + 6,
        y: p.sy,
        align: "left",
        font: bold ? '600 12px "Inter", sans-serif' : '500 11.5px "Inter", sans-serif',
        color: bold ? rgbStr(textRgb, 0.96) : rgbStr(textRgb, focusSet && !focusSet.has(p.id) ? 0.25 : 0.82),
        w: text.length * 6.4 + 8,
        h: 16,
        priority,
      });
    };

    if (selectedId && byId.has(selectedId)) addPaperLabel(byId.get(selectedId), 10000, true);
    if (hoveredId && hoveredId !== selectedId && byId.has(hoveredId)) addPaperLabel(byId.get(hoveredId), 9900, true);

    // Far zoom: Field names large and quiet
    const near = zoom / fitZoom;
    if (near < 1.42) {
      const alpha = clamp(1 - (near - 1.22) / 0.20, 0, 1);
      if (alpha > 0.05) {
        for (const f of fieldById.values()) {
          if (activeFields.size && !activeFields.has(f.id)) continue;
          const [sx, sy] = projectPoint(f.x || 0, f.y || 0, f.p3, morphT);
          if (sx < -60 || sx > W + 60 || sy < -30 || sy > H + 30) continue;
          const rgb = adaptColor(f.color, isLight);
          candidates.push({
            key: `f:${f.id}`,
            kind: "field",
            text: f.name,
            x: sx,
            y: sy,
            align: "center",
            font: '700 17px "Bricolage Grotesque", sans-serif',
            color: rgbStr(rgb, focusSet ? alpha * 0.45 : alpha),
            w: f.name.length * 9.5 + 14,
            h: 24,
            priority: 600 + (f.papers || 0),
          });
        }
      }
    }

    // Middle zoom: Topic names
    if (near >= 1.30 && near < 3.6) {
      const fadeIn = clamp((near - 1.30) / 0.20, 0, 1);
      const fadeOut = clamp(1 - (near - 2.9) / 0.7, 0, 1);
      const alpha = fadeIn * fadeOut * (isLight ? 0.90 : 0.92);
      if (alpha > 0.05) {
        for (const t of topicById.values()) {
          if (activeFields.size && !activeFields.has(t.field_id)) continue;
          const [sx, sy] = projectPoint(t.x || 0, t.y || 0, t.p3, morphT);
          if (sx < -40 || sx > W + 40 || sy < -20 || sy > H + 20) continue;
          candidates.push({
            key: `t:${t.id}`,
            kind: "topic",
            text: t.name,
            x: sx,
            y: sy,
            align: "center",
            font: '600 12px "Inter", sans-serif',
            color: rgbStr(textRgb, focusSet ? alpha * 0.4 : alpha),
            w: t.name.length * 6.8 + 10,
            h: 18,
            priority: 400 + (t.papers || 0) * 2,
          });
        }
      }
    }

    // Near zoom: short paper titles
    if (near >= 2.35) {
      let added = 0;
      for (let i = 0; i < points.length; i++) {
        const p = points[i];
        if (p.id === selectedId || p.id === hoveredId) continue;
        if (!isPointVisibleInFilter(p) || p.yearAlpha < 0.2) continue;
        if (p.sx < 10 || p.sx > W - 60 || p.sy < 14 || p.sy > H - 14) continue;
        addPaperLabel(p, 100 + (p.cited_by || 0) * 8 + (p.mine ? 15 : 0), false);
        if (++added > 140) break;
      }
    }

    // Hysteresis bonus for labels visible in previous frame
    for (const c of candidates) {
      if (prevLabels.has(c.key)) c.priority += 35;
    }
    candidates.sort((a, b) => b.priority - a.priority);

    const placed = [];
    ctx.textBaseline = "middle";
    const bgHalo = isLight ? "rgba(246,245,239,0.82)" : "rgba(13,17,14,0.82)";

    for (const c of candidates) {
      const pad = prevLabels.has(c.key) ? 2 : 5;
      const x1 = c.align === "center" ? c.x - c.w * 0.5 - pad : c.x - pad;
      const x2 = c.align === "center" ? c.x + c.w * 0.5 + pad : c.x + c.w + pad;
      const y1 = c.y - c.h * 0.5 - pad;
      const y2 = c.y + c.h * 0.5 + pad;

      let overlaps = false;
      for (let j = 0; j < placed.length; j++) {
        const b = placed[j];
        if (x1 < b[2] && x2 > b[0] && y1 < b[3] && y2 > b[1]) {
          overlaps = true;
          break;
        }
      }
      if (overlaps) continue;
      placed.push([x1, y1, x2, y2]);
      nextVisible.add(c.key);

      ctx.font = c.font;
      ctx.textAlign = c.align;
      ctx.lineWidth = c.kind === "field" ? 6 : 3.5;
      ctx.strokeStyle = bgHalo;
      ctx.lineJoin = "round";
      ctx.strokeText(c.text, c.x, c.y);
      ctx.fillStyle = c.color;
      ctx.fillText(c.text, c.x, c.y);
    }

    prevLabels = nextVisible;
    labelCacheFrame++;
  }

  function tick(now) {
    rafId = 0;
    if (destroyed) return;
    render(now);
  }

  // ---- Pointer, Wheel & Touch Events
  function onPointerDown(e) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    canvas.setPointerCapture?.(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    camAnim = null;

    if (pointers.size === 1) {
      dragStart = { x: e.clientX, y: e.clientY, camX, camY, yaw, pitch };
      lastPtr = { x: e.clientX, y: e.clientY, t: performance.now() };
      dragged = false;
      vyaw = 0;
      vpitch = 0;
    } else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinchStartDist = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      pinchStartZoom = zoom;
      dragged = true;
    }
  }

  function onPointerMove(e) {
    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    lastClientX = e.clientX;
    lastClientY = e.clientY;

    if (pointers.has(e.pointerId)) {
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    }

    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      zoom = clamp(pinchStartZoom * (dist / pinchStartDist), 0.35, 18);
      markDirty();
      return;
    }

    if (dragStart && pointers.size === 1) {
      const dx = e.clientX - dragStart.x;
      const dy = e.clientY - dragStart.y;
      if (Math.hypot(dx, dy) > 4) {
        dragged = true;
        canvas.classList.add("dragging");
      }
      if (dragged) {
        if (mode3d) {
          const now = performance.now();
          const stepX = e.clientX - (lastPtr?.x ?? e.clientX);
          const stepY = e.clientY - (lastPtr?.y ?? e.clientY);
          yaw += stepX * 0.0075;
          pitch = clamp(pitch + stepY * 0.0065, -1.38, 1.38);
          if (lastPtr && now - lastPtr.t < 80) {
            vyaw = stepX * 0.0045;
            vpitch = stepY * 0.0038;
          }
          lastPtr = { x: e.clientX, y: e.clientY, t: now };
        } else {
          const s = baseScale() * zoom;
          camX = dragStart.camX - dx / s;
          camY = dragStart.camY + dy / s;
        }
        if (hoveredId !== null) {
          hoveredId = null;
          callbacks.onHover?.(null, 0, 0);
        }
        markDirty();
      }
      return;
    }

    // Hover detection
    const hit = hitTest(sx, sy);
    const nextHover = hit ? hit.id : null;
    canvas.classList.toggle("pointer", !!hit);
    if (nextHover !== hoveredId) {
      hoveredId = nextHover;
      callbacks.onHover?.(hit, e.clientX, e.clientY);
      markDirty();
    } else if (hit) {
      callbacks.onHoverMove?.(hit, e.clientX, e.clientY);
    }
  }

  function onPointerUp(e) {
    pointers.delete(e.pointerId);
    canvas.classList.remove("dragging");
    if (pointers.size === 0) {
      if (!dragged && dragStart) {
        const rect = canvas.getBoundingClientRect();
        const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top);
        callbacks.onClick?.(hit);
      }
      dragStart = null;
      lastPtr = null;
      if (mode3d && (Math.abs(vyaw) > 0.0005 || Math.abs(vpitch) > 0.0005)) markDirty();
    }
  }

  function onPointerLeave() {
    if (hoveredId !== null) {
      hoveredId = null;
      callbacks.onHover?.(null, 0, 0);
      markDirty();
    }
  }

  function onDblClick(e) {
    const rect = canvas.getBoundingClientRect();
    const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top);
    if (hit) callbacks.onOpen?.(hit);
  }

  function onWheel(e) {
    e.preventDefault();
    camAnim = null;
    const rect = canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;
    const factor = e.ctrlKey
      ? Math.exp(-e.deltaY * 0.012)
      : Math.exp(-e.deltaY * 0.0022);
    const nextZoom = clamp(zoom * factor, 0.35, 18);
    if (!mode3d) {
      const [wx, wy] = screenToWorld2D(sx, sy);
      zoom = nextZoom;
      const s = baseScale() * zoom;
      camX = wx - (sx - W * 0.5) / s;
      camY = wy + (sy - H * 0.5) / s;
    } else {
      zoom = nextZoom;
    }
    markDirty();
  }

  canvas.addEventListener("pointerdown", onPointerDown);
  canvas.addEventListener("pointermove", onPointerMove);
  canvas.addEventListener("pointerup", onPointerUp);
  canvas.addEventListener("pointercancel", onPointerUp);
  canvas.addEventListener("pointerleave", onPointerLeave);
  canvas.addEventListener("dblclick", onDblClick);
  canvas.addEventListener("wheel", onWheel, { passive: false });

  const ro = new ResizeObserver(resize);
  ro.observe(canvas);
  resize();

  const api = {
    setData,
    fit,
    focusPaper,
    set3D,
    setSelected,
    setThought,
    setBetween,
    setShowSimilar(v) { showSimilar = !!v; markDirty(); },
    setShowCites(v) { showCites = !!v; markDirty(); },
    setColorBy(v) { colorBy = v; markDirty(); },
    setActiveFields(set) { activeFields = new Set(set); markDirty(); },
    setYearCutoff(y) { yearCutoff = y; markDirty(); },
    panBy(dxScreen, dyScreen) {
      camAnim = null;
      if (mode3d) {
        yaw += dxScreen * 0.004;
        pitch = clamp(pitch + dyScreen * 0.004, -1.38, 1.38);
      } else {
        const s = baseScale() * zoom;
        camX += dxScreen / s;
        camY -= dyScreen / s;
      }
      markDirty();
    },
    zoomBy(factor) {
      camAnim = null;
      zoom = clamp(zoom * factor, 0.35, 18);
      markDirty();
    },
    getVisibleInView,
    getPoint: (id) => byId.get(id) || null,
    getBoundsYears: () => [minYear, maxYear],
    markDirty,
    // Perf diagnostics for automated frame-time benchmarking
    benchmark(frames = 45) {
      return new Promise((res) => {
        const times = [];
        let i = 0;
        const step = () => {
          const t0 = performance.now();
          camX += (i % 2 === 0 ? 0.003 : -0.003);
          render(performance.now());
          times.push(performance.now() - t0);
          if (++i < frames && !destroyed) requestAnimationFrame(step);
          else {
            times.sort((a, b) => a - b);
            const avg = times.reduce((a, b) => a + b, 0) / times.length;
            const p95 = times[Math.floor(times.length * 0.95)] || avg;
            res({ count: points.length, frames: times.length, avgMs: +avg.toFixed(2), p95Ms: +p95.toFixed(2), maxMs: +times[times.length - 1].toFixed(2) });
          }
        };
        requestAnimationFrame(step);
      });
    },
    destroy() {
      destroyed = true;
      if (rafId) cancelAnimationFrame(rafId);
      ro.disconnect();
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", onPointerUp);
      canvas.removeEventListener("pointercancel", onPointerUp);
      canvas.removeEventListener("pointerleave", onPointerLeave);
      canvas.removeEventListener("dblclick", onDblClick);
      canvas.removeEventListener("wheel", onWheel);
    },
  };

  return api;
}
