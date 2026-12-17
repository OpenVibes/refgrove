// A made-up grove: dots drift to their own kind. Still when reduced motion is asked for.
(() => {
  const c = document.getElementById('grove'), g = c.getContext('2d');
  const colours = ['#FF9DB0', '#7FC8F8', '#F2C14E', '#8FD694', '#C9A6FF', '#FF9F6B'];
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let seed = 11;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const homes = [[.62, .24], [.86, .2], [.74, .48], [.93, .55], [.6, .74], [.84, .82]];
  const dots = Array.from({ length: 170 }, (_, i) => {
    const k = i % 6, a = rnd() * 6.283, r = Math.sqrt(rnd()) * (.07 + .03 * rnd());
    return { k, x: homes[k][0] + Math.cos(a) * r, y: homes[k][1] + Math.sin(a) * r * 1.5, sx: .5 + rnd() * .5, sy: rnd(), s: 1.6 + rnd() * rnd() * 5 };
  });
  const links = dots.map((d, i) => [i, dots.findIndex((e, j) => j > i && e.k === d.k)]).filter(l => l[1] > 0);
  const t0 = performance.now();
  function draw(now) {
    const w = innerWidth, h = innerHeight, q = devicePixelRatio || 1;
    if (c.width !== Math.round(w * q) || c.height !== Math.round(h * q)) { c.width = w * q; c.height = h * q; }
    g.setTransform(q, 0, 0, q, 0, 0); g.clearRect(0, 0, w, h);
    const t = still ? 1 : Math.min(1, (now - t0) / 2600), e = 1 - Math.pow(1 - t, 4);
    const at = d => [(d.sx + (d.x - d.sx) * e) * w, (d.sy + (d.y - d.sy) * e) * h];
    g.strokeStyle = 'rgba(147,160,150,' + .16 * e + ')'; g.lineWidth = 1; g.beginPath();
    for (const [a, b] of links) { g.moveTo(...at(dots[a])); g.lineTo(...at(dots[b])); }
    g.stroke();
    for (const d of dots) { g.fillStyle = colours[d.k]; g.globalAlpha = .35 + .55 * e; g.beginPath(); g.arc(...at(d), d.s, 0, 6.283); g.fill(); }
    g.globalAlpha = 1;
    if (t < 1) requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
  addEventListener('resize', () => requestAnimationFrame(draw));
})();
