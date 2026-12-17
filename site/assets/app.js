// Refgrove site. No libraries. GROVE (assets/data.js) is exported from the demo library; nothing here is a real paper.
(() => {
  const G = window.GROVE, $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
  document.documentElement.classList.add("js");

  /* ------------------------------------------------------------ the map */
  const cv = $("#grove"), cx = cv.getContext("2d"), hero = $("#top");
  const P = G.points.map((p, i) => ({ i, x: p[0], y: p[1], z: p[2], f: p[3], t: p[4], cited: p[5], title: p[6], by: p[7], seed: (i * 7919 % 997) / 997, ox: 0, oy: 0, lit: 0 }));
  const links = G.cites, kin = P.map(() => []);
  links.forEach(([a, b]) => { kin[a].push(b); kin[b].push(a); });
  $("#hero-count").textContent = P.length;
  let W = 0, H = 0, dpr = 1, yaw = -.5, pitch = .22, mouse = null, hover = null, pin = null, aim = null, t0 = 0, raf = 0, seen = true, small = false;
  const fields = G.fields.map((f, i) => { const q = P.filter(p => p.f === i), m = k => q.reduce((s, p) => s + p[k], 0) / q.length; return { ...f, x: m("x"), y: m("y"), z: m("z") }; });

  function size() {
    const r = cv.getBoundingClientRect(); dpr = Math.min(2, devicePixelRatio || 1);
    W = r.width; H = r.height; small = innerWidth <= 860;
    cv.width = W * dpr; cv.height = H * dpr; if (still || !raf) draw(1e9);
  }
  function project(q) {
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const x = q.x * cy + q.z * sy, z0 = -q.x * sy + q.z * cy, y = q.y * cp - z0 * sp, z = q.y * sp + z0 * cp;
    const R = small ? Math.min(W * .3, H * .4) : Math.min(H * .4, W * .22), k = 2.9 / (2.9 - z);
    return { x: (small ? W * .5 : W * .7) + x * R * k * 1.12, y: H * (small ? .53 : .5) - y * R * k, k, z };
  }
  const ease = u => u >= 1 ? 1 : 1 - Math.pow(1 - u, 3);

  function draw(now) {
    const t = now - t0; cx.setTransform(dpr, 0, 0, dpr, 0, 0); cx.clearRect(0, 0, W, H);
    const S = P.map(p => {
      const s = project(p), u = still ? 1 : ease(Math.max(0, Math.min(1, (t - 150 - p.seed * 900) / 650)));
      s.y -= (1 - u) * (H * .35 + p.seed * 120); s.x += (1 - u) * Math.sin(p.seed * 20) * 60; s.a = u;
      let dx = 0, dy = 0;
      if (mouse && !drag) { const ax = s.x - mouse.x, ay = s.y - mouse.y, d = Math.hypot(ax, ay) || 1; if (d < 110) { const m = (1 - d / 110) * 12; dx = ax / d * m; dy = ay / d * m; } }
      p.ox += (dx - p.ox) * .15; p.oy += (dy - p.oy) * .15; s.x += p.ox; s.y += p.oy;
      s.r = (2.6 + Math.sqrt(p.cited) * 1.25) * s.k * (small ? .8 : 1); s.p = p; return s;
    });
    if (mouse && !drag) { hover = null; let best = 18; for (const s of S) { const d = Math.hypot(s.x - mouse.x, s.y - mouse.y) - s.r * .5; if (d < best && s.z > -.6) { best = d; hover = s.p; } } }
    cv.style.cursor = hover && !drag ? "pointer" : "";
    const focus = hover ? new Set([hover.i, ...kin[hover.i]]) : pin ? new Set(pin.near.map(n => n.i)) : null;
    cx.lineWidth = 1;
    for (const [a, b] of links) {
      const A = S[a], B = S[b], on = hover && (a === hover.i || b === hover.i);
      cx.strokeStyle = on ? "#FF9DB0" : "#8FA396"; cx.globalAlpha = Math.min(A.a, B.a) * (on ? .85 : focus ? .03 : .055);
      cx.beginPath(); cx.moveTo(A.x, A.y); cx.lineTo(B.x, B.y); cx.stroke();
    }
    for (const s of [...S].sort((a, b) => a.z - b.z)) {
      const on = !focus || focus.has(s.p.i);
      cx.globalAlpha = s.a * (on ? Math.min(1, .55 + (s.z + 1) * .3) : .26);
      cx.fillStyle = G.fields[s.p.f].color; cx.beginPath(); cx.arc(s.x, s.y, s.r * (hover === s.p ? 1.5 : 1), 0, 7); cx.fill();
    }
    cx.textAlign = "center"; cx.lineJoin = "round";
    const la = still ? 1 : Math.max(0, Math.min(1, (t - 1300) / 500));
    if (la > 0 && !small || la > 0 && W > 340) {
      const placed = [];
      for (const f of fields.map(f => ({ f, s: project({ x: f.x, y: f.y + .2, z: f.z }) })).sort((a, b) => b.s.z - a.s.z)) {
        cx.font = `600 ${small ? 13 : 15}px "Bricolage Grotesque", Inter, sans-serif`;
        const w = cx.measureText(f.f.name).width / 2 + 8, x = Math.max(w + 4, Math.min(W - w - 4, f.s.x));
        if (placed.some(q => Math.abs(q.x - x) < q.w + w && Math.abs(q.y - f.s.y) < 20)) continue;
        if (!small && x - w < textEdge && f.s.y > H * .3) continue;
        if (f.s.y < 92) continue;                           // not under the nav bar
        placed.push({ x, y: f.s.y, w });
        cx.globalAlpha = la * (focus ? .35 : Math.min(1, .6 + (f.s.z + 1) * .25)); label(f.f.name, x, f.s.y, f.f.color);
      }
    }
    if (pin) {
      const s = project(pin), u = still ? 1 : ease(Math.min(1, (now - pin.at) / 450)), y = s.y - (1 - u) * 160;
      cx.globalAlpha = .8; cx.strokeStyle = "#EEF1EA"; cx.lineWidth = 1;
      if (u === 1) for (const n of pin.near.slice(0, 3)) { cx.beginPath(); cx.moveTo(s.x, y); cx.lineTo(S[n.i].x, S[n.i].y); cx.stroke(); }
      cx.globalAlpha = u; cx.fillStyle = "#EEF1EA"; cx.beginPath(); cx.moveTo(s.x, y); cx.bezierCurveTo(s.x - 3, y - 12, s.x - 12, y - 16, s.x - 12, y - 26); cx.arc(s.x, y - 26, 12, Math.PI, 0); cx.bezierCurveTo(s.x + 12, y - 16, s.x + 3, y - 12, s.x, y); cx.fill();
      cx.fillStyle = "#0D110E"; cx.beginPath(); cx.arc(s.x, y - 26, 4.5, 0, 7); cx.fill();
    }
    if (hover) {
      const s = S[hover.i]; cx.globalAlpha = 1; cx.font = '500 15px "Source Serif 4", Georgia, serif';
      const lines = wrapText(hover.title, 260), x = Math.max(140, Math.min(W - 140, s.x)), y = s.y - s.r - 16 - (lines.length - 1) * 19;
      lines.forEach((l, i) => label(l, x, y + i * 19, "#EEF1EA"));
    }
    cx.globalAlpha = 1;
  }
  let textEdge = 0;
  const edge = () => { const r = $(".hero-copy").getBoundingClientRect(); textEdge = r.left + Math.min(r.width, 520); };
  function label(s, x, y, color) { cx.strokeStyle = "#0D110E"; cx.lineWidth = 5; cx.strokeText(s, x, y); cx.fillStyle = color; cx.fillText(s, x, y); }
  function wrapText(s, w) { const out = [""]; for (const word of s.split(" ")) { const n = out[out.length - 1]; if (n && cx.measureText(n + " " + word).width > w) out.push(word); else out[out.length - 1] = n ? n + " " + word : word; } return out; }

  function loop(now) { if (!t0) t0 = now; if (aim !== null && !drag) { yaw += (aim - yaw) * .09; if (Math.abs(aim - yaw) < .004) aim = null; } else if (!drag && !hover && !pin) yaw += .0011; draw(now); raf = seen && !document.hidden ? requestAnimationFrame(loop) : 0; }
  const wake = () => { if (!still && !raf && seen && !document.hidden) raf = requestAnimationFrame(loop); if (still) draw(1e9); };
  let drag = null;
  cv.addEventListener("pointermove", e => {
    const r = cv.getBoundingClientRect();
    if (drag) { yaw = drag.yaw + (e.clientX - drag.x) * .006; if (e.pointerType === "mouse") pitch = Math.max(-.9, Math.min(.9, drag.pitch + (e.clientY - drag.y) * .004)); }
    else if (e.pointerType === "mouse") mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
    if (still) draw(1e9);
  });
  cv.addEventListener("pointerdown", e => { drag = { x: e.clientX, y: e.clientY, yaw, pitch }; hover = null; aim = null; cv.classList.add("drag"); cv.setPointerCapture(e.pointerId); });
  const drop = () => { drag = null; cv.classList.remove("drag"); };
  cv.addEventListener("pointerup", drop); cv.addEventListener("pointercancel", drop);
  cv.addEventListener("pointerleave", () => { mouse = null; hover = null; if (still) draw(1e9); });
  new IntersectionObserver(([e]) => { seen = e.isIntersecting; wake(); }).observe(cv);
  document.addEventListener("visibilitychange", wake);
  addEventListener("resize", () => { size(); edge(); });

  /* ---------------------------------------------- "type a thought" */
  const stem = w => w.replace(/(ations?|ings?|ies|es|ed|s)$/, m => m === "ies" ? "y" : "");
  function locate(text) {
    const score = new Map();
    for (const w of new Set((text.toLowerCase().match(/[a-z]{3,}/g) || []).map(stem))) for (const [i, v] of G.words[w] || []) score.set(i, (score.get(i) || 0) + v);
    const near = [...score].sort((a, b) => b[1] - a[1]).slice(0, 6).map(([i, v]) => ({ i, v }));
    if (!near.length) return null;
    const top = near.slice(0, 4), sum = top.reduce((s, n) => s + n.v * n.v, 0), at = k => top.reduce((s, n) => s + P[n.i][k] * n.v * n.v, 0) / sum;
    return { x: at("x"), y: at("y"), z: at("z"), near, at: performance.now() };
  }
  function think(text) {
    const box = $("#near"); pin = locate(text); box.hidden = false; box.style.animation = "none"; void box.offsetWidth; box.style.animation = "";
    if (!pin) box.replaceChildren(el("h3", { textContent: "None of those words are in this little library. Try one of the examples." }));
    else box.replaceChildren(el("h3", { textContent: "Closest to your thought" }), el("ol", {}, ...pin.near.slice(0, 3).map(n => { const p = P[n.i], d = el("i"); d.style.background = G.fields[p.f].color; return el("li", {}, d, el("div", {}, p.title, el("span", { textContent: `${p.by} · ${G.fields[p.f].name}` }))); })));
    // turn the map so the thought faces you, clear of the list
    if (pin) { let to = (small ? 0 : -.75) - Math.atan2(pin.x, pin.z); to += Math.round((yaw - to) / 6.28318) * 6.28318; aim = to; pitch = .22; if (still) { yaw = to; aim = null; } }
    wake();
  }
  $("#thought").addEventListener("submit", e => { e.preventDefault(); const v = $("#idea").value.trim() || $("#idea").placeholder; $("#idea").value = v; think(v); });
  $("#idea").placeholder = G.thoughts[0];
  $("#tries").append(...G.thoughts.slice(1).map(t => el("button", { type: "button", textContent: t, onclick: () => { $("#idea").value = t; think(t); } })));

  size(); edge(); wake();
  document.fonts?.ready.then(() => { size(); edge(); });

  /* ------------------------------------------------- names, the pdf */
  const names = $("#names");
  for (let k = 0; k < 2; k++) G.names.forEach(([file, title]) => { const li = el("li", {}, file, el("span", { textContent: title })); if (k) li.setAttribute("aria-hidden", "true"); names.append(li); });
  const H1 = G.example;
  $("#s-file").textContent = H1.file; $("#s-venue").textContent = H1.venue; $("#s-title").textContent = H1.title; $("#s-by").textContent = H1.by;
  H1.refs.forEach((r, i) => { const li = el("li", { className: r[1] ? "own" : "" }, el("span", { textContent: `[${i + 1}]` }), el("span", { textContent: r[0] }), el("b", { textContent: r[1] ? "in your library" : "link" })); $("#s-refs").append(li); });
  H1.candidates.forEach(([src, txt, ok]) => $("#s-cands").append(el("li", {}, el("b", { textContent: src }), ok ? txt : el("s", { textContent: txt }))));
  const ns = "http://www.w3.org/2000/svg", sv = (n, a, txt) => { const e = document.createElementNS(ns, n); for (const k in a) e.setAttribute(k, a[k]); if (txt) e.textContent = txt; return e; };
  const spot = $("#s-spot"), ring = [[92, 118], [306, 96], [322, 262], [96, 290], [214, 330], [170, 62]];
  ring.forEach(([x, y], i) => { if (i < 4) spot.append(sv("path", { class: "th", d: `M200 200L${x} ${y}` })); });
  ring.forEach(([x, y], i) => { const n = H1.near[i]; spot.append(sv("circle", { cx: x, cy: y, r: i < 4 ? 10 : 6, fill: "#8FD694", opacity: i < 4 ? 1 : .45 })); if (i < 4 && n) two(n).forEach((l, k) => spot.append(sv("text", { x, y: y + (y > 200 ? 30 : -34) + k * 17, "text-anchor": "middle" }, l))); });
  spot.append(sv("circle", { class: "new", cx: 200, cy: 200, r: 17, fill: "#FF9DB0" }), sv("text", { class: "f", x: 200, y: 246, "text-anchor": "middle" }, H1.topic));
  function two(s) { const w = s.split(" "); let a = ""; while (w.length && (a + " " + w[0]).length < 25) a += (a ? " " : "") + w.shift(); let b = w.join(" "); if (b.length > 25) b = b.slice(0, 23).replace(/\s\S*$/, "") + "…"; return b ? [a, b] : [a]; }
  const steps = $$("#steps li"), stage = $("#stage");
  const onStep = () => { const mid = innerHeight * (innerWidth <= 860 ? .74 : .5); let best = steps[0], d = 1e9; for (const s of steps) { const r = s.getBoundingClientRect(), q = Math.abs((r.top + r.bottom) / 2 - mid); if (q < d) { d = q; best = s; } } if (!best.classList.contains("on")) { steps.forEach(s => s.classList.toggle("on", s === best)); stage.dataset.step = best.dataset.step; } };
  addEventListener("scroll", onStep, { passive: true }); onStep();

  const b = G.bib; $("#bib-key").textContent = b.key; $("#bib-title").textContent = b.title; $("#bib-author").textContent = b.author; $("#bib-venue").textContent = b.venue; $("#bib-year").textContent = b.year;

  /* -------------------------------------------------------- screens */
  const frame = $("#shot-frame"), tabs = $("#tabs");
  G.screens.forEach((s, i) => {
    const btn = el("button", { type: "button", role: "tab", textContent: s.name, id: `tab-${i}`, onclick: () => show(i) }); btn.setAttribute("aria-controls", "shot"); tabs.append(btn);
    if (s.phones) s.node = el("div", { className: "phones" }, ...s.phones.map(([src, alt]) => el("img", { src: `assets/shots/phone/${src}`, alt, loading: "lazy", width: 540, height: 1205 })));
    else s.node = el("img", { src: `assets/shots/${s.src}`, alt: s.alt, loading: "lazy", width: 1440, height: 900 });
    frame.append(s.node);
  });
  function show(i, focus) { G.screens.forEach((s, k) => { s.node.classList.toggle("on", k === i); s.node.toggleAttribute("aria-hidden", k !== i); const t = tabs.children[k]; t.setAttribute("aria-selected", k === i); t.tabIndex = k === i ? 0 : -1; }); $("#shot-say").textContent = G.screens[i].say; $("#shot").setAttribute("aria-labelledby", `tab-${i}`); if (focus) tabs.children[i].focus(); }
  tabs.addEventListener("keydown", e => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!d) return; e.preventDefault(); const n = G.screens.length, at = [...tabs.children].indexOf(document.activeElement); show((at + d + n) % n, true); });
  show(0);

  /* -------------------------------------------------- missing + ask */
  G.missing.forEach(m => {
    const act = el("div", { className: "act" }), li = el("li", {}, el("h4", { textContent: m.title }), el("p", { className: "by", textContent: `${m.by} · cited by ${m.n} of your papers` }), el("div", { className: "dots" }, ...Array.from({ length: m.n }, () => el("i"))), act);
    $("p", li).style.margin = 0;
    if (m.open) act.append(el("button", { type: "button", textContent: "Get it", onclick: () => { li.classList.add("got"); act.textContent = "In your library"; } }));
    else act.append(el("span", { className: "link", textContent: "Link only" }));
    $("#missing").append(li);
  });
  let typing = 0;
  function ask(i) {
    clearInterval(typing); $$("#ask-qs button").forEach((q, k) => q.setAttribute("aria-pressed", k === i));
    const a = G.answers[i], box = $("#ask-a"), src = $("#ask-src"); box.replaceChildren(); src.replaceChildren();
    const parts = a.answer.split(/(\[\d+\])/).flatMap(p => /^\[\d+\]$/.test(p) ? [p] : p.split(/(?<= )/));
    const add = p => { if (!/^\[\d+\]$/.test(p)) return box.append(p); const n = +p.slice(1, -1); box.append(el("button", { type: "button", textContent: n, ariaLabel: `Source ${n}`, onclick: e => cite(n, e.currentTarget) })); };
    const cite = (n, btn) => { $$("button", box).forEach(q => q.setAttribute("aria-pressed", q === btn)); const s = a.sources[n - 1]; src.replaceChildren(el("q", { textContent: s.text }), `${s.paper}, page ${s.page}`); };
    const done = () => { const f = $("button", box); if (f) cite(+f.textContent, f); else src.textContent = a.none || ""; };
    if (still) { parts.forEach(add); return done(); }
    let k = 0; typing = setInterval(() => { if (k < parts.length) add(parts[k++]); else { clearInterval(typing); done(); } }, 28);
  }
  $("#ask-qs").append(...G.answers.map((a, i) => el("button", { type: "button", textContent: a.q, onclick: () => ask(i) })));
  new IntersectionObserver((es, o) => { if (es.some(e => e.isIntersecting)) { o.disconnect(); ask(0); } }, { threshold: .2 }).observe($(".ask"));

  /* ---------------------------------------------------- small things */
  $$(".code").forEach(c => {
    const btn = el("button", { type: "button", className: "copy", textContent: "Copy" });
    btn.onclick = async () => { const t = $("pre", c).textContent; try { await navigator.clipboard.writeText(t); } catch { const a = el("textarea", { value: t }); document.body.append(a); a.select(); document.execCommand("copy"); a.remove(); } btn.textContent = "Copied"; setTimeout(() => btn.textContent = "Copy", 1600); };
    c.append(btn);
  });
  const nav = $("#nav"), stick = () => nav.classList.toggle("stuck", scrollY > 20); addEventListener("scroll", stick, { passive: true }); stick();
  const rv = $$(".head,.film video,.facts dl>div,.card,.miss,.ask,.node,.two>div,.how>li,.also>div,.qa,.last h2"); rv.forEach(n => n.classList.add("rv"));
  const io = new IntersectionObserver(es => es.forEach(e => { if (!e.isIntersecting) return; io.unobserve(e.target); const sib = [...e.target.parentNode.children].indexOf(e.target); setTimeout(() => e.target.classList.add("in"), still ? 0 : Math.min(sib, 4) * 60); }), { rootMargin: "0px 0px -8% 0px" });
  rv.forEach(n => io.observe(n));
  if (!still) $$("[data-count]").forEach(n => { const to = +n.dataset.count; if (!to) return; new IntersectionObserver((es, o) => { if (!es[0].isIntersecting) return; o.disconnect(); const s = performance.now(); (function go(t) { const u = Math.min(1, (t - s) / 600); n.textContent = Math.round(to * ease(u)); if (u < 1) requestAnimationFrame(go); })(s); }).observe(n); });
})();
