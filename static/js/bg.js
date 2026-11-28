// Animated "liquid" backdrop behind the glass UI: a few soft colour fields drift, swell and blend like an aurora,
// and one of them leans gently toward the pointer. They are painted on a tiny canvas that CSS stretches to the
// whole screen: cheap to draw, and the upscale itself makes the colours soft. Over them drifts a fine web: small
// points that wander and join with thin lines when near each other (and to the pointer), drawn sharp on a canvas of
// its own, so the glass has something moving behind it. ~30 frames a second, paused while the tab is hidden, and a
// single still frame for people who ask for reduced motion.

const SCALE = 0.1;          // aurora canvas pixels per screen pixel
const FPS = 30;
// each field: its own centre, drift (fraction of the screen), period of its two motions (seconds) and size
const FIELDS = [
  { c: 0, ox: .80, oy: .16, ax: .22, ay: .16, px: 16, py: 21, r: .62 },
  { c: 1, ox: .28, oy: .88, ax: .26, ay: .14, px: 19, py: 14, r: .58 },
  { c: 2, ox: .06, oy: .42, ax: .18, ay: .24, px: 23, py: 17, r: .55 },
  { c: 3, ox: .52, oy: .02, ax: .24, ay: .18, px: 15, py: 24, r: .52 },
  { c: 2, ox: .96, oy: .78, ax: .16, ay: .20, px: 20, py: 16, r: .42 },
];

const rgb = hex => {
  const h = (hex || '').trim().replace('#', '');
  const n = parseInt(h.length === 3 ? h.replace(/./g, c => c + c) : h, 16) || 0;
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};

/** The web: points drifting slowly (wrapping at the edges), a line between any two closer than `link`. */
function makeWeb(after) {
  const cv = document.createElement('canvas');
  cv.id = 'web'; cv.setAttribute('aria-hidden', 'true');
  after.after(cv);
  const ctx = cv.getContext('2d');
  let w = 0, h = 0, link = 130, pts = [], color = '255,255,255', a = .4;
  const add = () => {
    const ang = Math.random() * Math.PI * 2, v = 6 + Math.random() * 9;            // 6-15 px a second
    return { x: Math.random() * w, y: Math.random() * h, vx: Math.cos(ang) * v, vy: Math.sin(ang) * v, r: 1 + Math.random() * 1.3 };
  };
  return {
    resize() {
      const dpr = Math.min(devicePixelRatio || 1, 1.5);
      w = innerWidth; h = innerHeight;
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      link = Math.max(100, Math.min(150, w / 9));
      const n = Math.round(Math.max(22, Math.min(80, w * h / 17000)));              // fewer on a phone
      while (pts.length < n) pts.push(add());
      pts.length = n;
      pts.forEach(p => { p.x = Math.min(p.x, w); p.y = Math.min(p.y, h); });
    },
    colors(cs) {
      color = cs.getPropertyValue('--web').trim() || '255,255,255';
      a = parseFloat(cs.getPropertyValue('--web-a')) || .4;
    },
    frame(dt, pointer) {
      const m = 20;                                                                // wrap a little off-screen
      pts.forEach(p => {
        p.x += p.vx * dt; p.y += p.vy * dt;
        if (p.x < -m) p.x = w + m; else if (p.x > w + m) p.x = -m;
        if (p.y < -m) p.y = h + m; else if (p.y > h + m) p.y = -m;
      });
      ctx.clearRect(0, 0, w, h);
      ctx.lineWidth = 1.2;
      const L2 = link * link;
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        for (let j = i + 1; j < pts.length; j++) {
          const q = pts[j], dx = p.x - q.x, dy = p.y - q.y, d2 = dx * dx + dy * dy;
          if (d2 > L2) continue;
          ctx.strokeStyle = `rgba(${color},${(a * (1 - Math.sqrt(d2) / link)).toFixed(3)})`;
          ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
        }
        if (pointer) {                                                             // threads reach for the pointer
          const dx = p.x - pointer.x, dy = p.y - pointer.y, d = Math.sqrt(dx * dx + dy * dy), r = link * 1.3;
          if (d < r) {
            ctx.strokeStyle = `rgba(${color},${(a * (1 - d / r)).toFixed(3)})`;
            ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(pointer.x, pointer.y); ctx.stroke();
          }
        }
      }
      ctx.fillStyle = `rgba(${color},${Math.min(1, a * 1.6).toFixed(3)})`;
      pts.forEach(p => { ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fill(); });
    },
  };
}

export function initBackground() {
  const cv = document.getElementById('bg');
  if (!cv) return;
  const ctx = cv.getContext('2d', { alpha: false });
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const web = makeWeb(cv);
  let w = 0, h = 0, colors = [], page = '#04050b', alpha = .55, size = 1, dark = true, raf = 0, last = 0;
  let px = .5, py = .35, tx = .5, ty = .35, pointerOn = false;          // the pointer field, eased

  function readColors() {
    const cs = getComputedStyle(document.documentElement);
    colors = ['--orb-1', '--orb-2', '--orb-3', '--orb-4'].map(v => rgb(cs.getPropertyValue(v)));
    page = cs.getPropertyValue('--page').trim() || '#04050b';
    alpha = parseFloat(cs.getPropertyValue('--aurora-a')) || .55;
    size = parseFloat(cs.getPropertyValue('--aurora-size')) || 1;          // smaller in the dark: depth between fields
    dark = document.documentElement.dataset.theme === 'dark' ||
      (!document.documentElement.dataset.theme && matchMedia('(prefers-color-scheme: dark)').matches);
    web.colors(cs);
    draw(performance.now());
    if (reduced) web.frame(0, null);
  }
  function resize() {
    w = Math.max(16, Math.ceil(innerWidth * SCALE)); h = Math.max(16, Math.ceil(innerHeight * SCALE));
    cv.width = w; cv.height = h;
    web.resize();
    draw(performance.now());
    if (reduced) web.frame(0, null);
  }
  function blob(x, y, r, [cr, cg, cb], a) {
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, `rgba(${cr},${cg},${cb},${a})`);
    g.addColorStop(.45, `rgba(${cr},${cg},${cb},${a * .55})`);
    g.addColorStop(1, `rgba(${cr},${cg},${cb},0)`);
    ctx.fillStyle = g;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }
  function draw(now) {
    if (!w || !colors.length) return;
    const t = reduced ? 0 : now / 1000, D = Math.max(w, h), TAU = Math.PI * 2;
    ctx.globalCompositeOperation = 'source-over';
    ctx.fillStyle = page; ctx.fillRect(0, 0, w, h);
    // in the dark, overlapping colours lighten softly (screen) instead of adding up to a muddy glare
    ctx.globalCompositeOperation = dark ? 'screen' : 'source-over';
    FIELDS.forEach((f, i) => {
      const x = (f.ox + f.ax * Math.sin(TAU * t / f.px + i)) * w;
      const y = (f.oy + f.ay * Math.cos(TAU * t / f.py + i * 1.7)) * h;
      const r = f.r * size * D * (1 + .14 * Math.sin(TAU * t / (f.px * .7) + i));   // slow swell
      blob(x, y, r, colors[f.c], alpha);
    });
    if (pointerOn) blob(px * w, py * h, .3 * size * D, colors[0], alpha * .7);
  }
  function tick(now) {
    raf = requestAnimationFrame(tick);
    if (now - last < 1000 / FPS) return;
    const dt = last ? Math.min((now - last) / 1000, .1) : 0;                   // seconds; a long pause never jumps
    last = now;
    px += (tx - px) * .04; py += (ty - py) * .04;
    draw(now);
    web.frame(dt, pointerOn ? { x: px * innerWidth, y: py * innerHeight } : null);
  }
  const start = () => { if (!raf && !reduced && !document.hidden) { last = 0; raf = requestAnimationFrame(tick); } };
  const stop = () => { if (raf) { cancelAnimationFrame(raf); raf = 0; } };

  addEventListener('resize', resize, { passive: true });
  if (!reduced) {
    addEventListener('pointermove', e => {
      if (e.pointerType === 'touch') return;
      if (!pointerOn) { pointerOn = true; px = e.clientX / innerWidth; py = e.clientY / innerHeight; }
      tx = e.clientX / innerWidth; ty = e.clientY / innerHeight;
    }, { passive: true });
    document.addEventListener('mouseleave', () => { pointerOn = false; });
    document.addEventListener('visibilitychange', () => (document.hidden ? stop() : start()));
  }
  new MutationObserver(readColors).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', readColors);
  resize(); readColors(); start();
}
