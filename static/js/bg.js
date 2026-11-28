// Moving backdrop behind Banan's glass UI (the same idea as leadbook): soft blue and gold colour fields drift on a tiny
// canvas that CSS stretches over the screen, and a fine web of drifting points joined by thin lines moves over them,
// so the blurred glass always has something moving behind it. The pointer pulls one colour field and the threads.
// ~30 fps, paused while the tab is hidden, a single still frame for reduced motion.
(function () {
  var SCALE = 0.2, FPS = 30, TAU = Math.PI * 2;
  // A slowly flowing gradient: five large colour fields (orb-1..5) that drift, swell and blend into each other.
  // `a` is each field's opacity; they overlap so the colours merge instead of sitting side by side.
  var FIELDS = [
    { c: 0, ox: .15, oy: .20, ax: .20, ay: .18, px: 24, py: 31, r: .66, a: .95 },
    { c: 1, ox: .85, oy: .25, ax: .18, ay: .20, px: 29, py: 22, r: .60, a: .90 },
    { c: 2, ox: .78, oy: .88, ax: .20, ay: .14, px: 33, py: 27, r: .58, a: .85 },
    { c: 3, ox: .18, oy: .85, ax: .18, ay: .16, px: 27, py: 35, r: .58, a: .85 },
    { c: 4, ox: .50, oy: .50, ax: .26, ay: .22, px: 37, py: 25, r: .46, a: .80 }
  ];
  // small soft light dots (bokeh) drifting across the fields: tiny, quiet moving things that show through the glass
  var DOTS = [], DOT_N = 9;
  for (var di = 0; di < DOT_N; di++) DOTS.push({ x: (di * .137 + .08) % 1, y: (di * .291 + .12) % 1, r: .025 + (di % 4) * .014, vx: (di % 2 ? 1 : -1) * (.004 + (di % 3) * .002), vy: (di % 3 - 1) * .003, a: .16 + (di % 3) * .06 });
  var root = document.documentElement;
  var reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

  var bg = document.createElement('canvas'), web = document.createElement('canvas');
  bg.id = 'bg'; web.id = 'web';
  bg.setAttribute('aria-hidden', 'true'); web.setAttribute('aria-hidden', 'true');
  var ctx = bg.getContext('2d', { alpha: false }), wctx = web.getContext('2d');

  var w = 0, h = 0, W = 0, H = 0, link = 130, pts = [];
  var dotColor = 'rgba(190,215,255,', colors = ['#1f4fe0', '#6a3df0', '#14b8e6', '#8fd3ff', '#ff9f1c'], page = '#070a14', alpha = 1, dark = true;
  var webColor = '200,215,255', webA = .5;
  var raf = 0, last = 0, px = .5, py = .35, tx = .5, ty = .35, pointerOn = false;

  function rgb(hex) {
    var s = (hex || '').trim().replace('#', ''), n = parseInt(s.length === 3 ? s.replace(/./g, function (c) { return c + c; }) : s, 16) || 0;
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function readColors() {
    var cs = getComputedStyle(root);
    colors = ['--orb-1', '--orb-2', '--orb-3', '--orb-4', '--orb-5'].map(function (v) { return cs.getPropertyValue(v).trim(); });
    page = cs.getPropertyValue('--g-base').trim() || page;
    alpha = parseFloat(cs.getPropertyValue('--aurora-a')) || 1;
    webColor = cs.getPropertyValue('--web').trim() || webColor;
    webA = parseFloat(cs.getPropertyValue('--web-a')); if (isNaN(webA)) webA = .5;
    dotColor = (cs.getPropertyValue('--dot').trim() || '190,215,255').replace(/^/, 'rgba(') + ',';
    dark = root.getAttribute('data-theme') !== 'light';
    draw(performance.now()); if (reduced) drawWeb(0, null);
  }
  function newPoint() {
    var a = Math.random() * TAU, v = 6 + Math.random() * 9;
    return { x: Math.random() * W, y: Math.random() * H, vx: Math.cos(a) * v, vy: Math.sin(a) * v, r: 1 + Math.random() * 1.3 };
  }
  function resize() {
    W = innerWidth; H = innerHeight;
    w = Math.max(16, Math.ceil(W * SCALE)); h = Math.max(16, Math.ceil(H * SCALE));
    bg.width = w; bg.height = h;
    var dpr = Math.min(devicePixelRatio || 1, 1.5);
    web.width = Math.round(W * dpr); web.height = Math.round(H * dpr); wctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    link = Math.max(100, Math.min(150, W / 9));
    var n = Math.round(Math.max(22, Math.min(55, W * H / 24000)));
    while (pts.length < n) pts.push(newPoint());
    pts.length = n;
    draw(performance.now()); if (reduced) drawWeb(0, null);
  }
  function field(f, i, t, D) {
    var x = (f.ox + f.ax * Math.sin(TAU * t / f.px + i)) * w, y = (f.oy + f.ay * Math.cos(TAU * t / f.py + i * 1.7)) * h;
    var r = f.r * D * (1 + .1 * Math.sin(TAU * t / (f.px * .7) + i)), g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, colors[f.c]); g.addColorStop(.55, colors[f.c] + '99'); g.addColorStop(1, colors[f.c] + '00');
    ctx.fillStyle = g; ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }
  function draw(now) {
    var t = reduced ? 0 : now / 1000, D = Math.max(w, h);
    ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
    ctx.fillStyle = page; ctx.fillRect(0, 0, w, h);
    FIELDS.forEach(function (f, i) { ctx.globalAlpha = f.a; field(f, i, t, D); });
    DOTS.forEach(function (d) {
      var x = (((d.x + d.vx * t) % 1) + 1) % 1 * w, y = (((d.y + d.vy * t) % 1) + 1) % 1 * h, r = d.r * h;
      var g = ctx.createRadialGradient(x, y, 0, x, y, r);
      g.addColorStop(0, dotColor + (d.a * 1.4).toFixed(2) + ')'); g.addColorStop(.7, dotColor + d.a.toFixed(2) + ')'); g.addColorStop(1, dotColor + '0)');
      ctx.globalAlpha = 1; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill();
    });
    ctx.globalAlpha = 1;
  }
  function drawWeb(dt, ptr) {
    if (webA <= 0) return;                                  // the web is switched off in the theme tokens
    var m = 20, L2 = link * link, i, j, p, q;
    for (i = 0; i < pts.length; i++) {
      p = pts[i]; p.x += p.vx * dt; p.y += p.vy * dt;
      if (p.x < -m) p.x = W + m; else if (p.x > W + m) p.x = -m;
      if (p.y < -m) p.y = H + m; else if (p.y > H + m) p.y = -m;
    }
    wctx.clearRect(0, 0, W, H); wctx.lineWidth = 1.2;
    for (i = 0; i < pts.length; i++) {
      p = pts[i];
      for (j = i + 1; j < pts.length; j++) {
        q = pts[j]; var dx = p.x - q.x, dy = p.y - q.y, d2 = dx * dx + dy * dy;
        if (d2 > L2) continue;
        wctx.strokeStyle = 'rgba(' + webColor + ',' + (webA * (1 - Math.sqrt(d2) / link)).toFixed(3) + ')';
        wctx.beginPath(); wctx.moveTo(p.x, p.y); wctx.lineTo(q.x, q.y); wctx.stroke();
      }
      if (ptr) {
        var ex = p.x - ptr.x, ey = p.y - ptr.y, d = Math.sqrt(ex * ex + ey * ey), r = link * 1.3;
        if (d < r) {
          wctx.strokeStyle = 'rgba(' + webColor + ',' + (webA * (1 - d / r)).toFixed(3) + ')';
          wctx.beginPath(); wctx.moveTo(p.x, p.y); wctx.lineTo(ptr.x, ptr.y); wctx.stroke();
        }
      }
    }
    wctx.fillStyle = 'rgba(' + webColor + ',' + Math.min(1, webA * 1.6).toFixed(3) + ')';
    pts.forEach(function (p) { wctx.beginPath(); wctx.arc(p.x, p.y, p.r, 0, TAU); wctx.fill(); });
  }
  function tick(now) {
    raf = requestAnimationFrame(tick);
    if (now - last < 1000 / FPS) return;
    var dt = last ? Math.min((now - last) / 1000, .1) : 0; last = now;
    px += (tx - px) * .04; py += (ty - py) * .04;
    draw(now); drawWeb(dt, pointerOn ? { x: px * W, y: py * H } : null);
  }
  function start() { if (!raf && !reduced && !document.hidden) { last = 0; raf = requestAnimationFrame(tick); } }
  function stop() { if (raf) { cancelAnimationFrame(raf); raf = 0; } }

  function init() {
    document.body.insertBefore(web, document.body.firstChild); document.body.insertBefore(bg, web);
    root.classList.add('has-bg');
    addEventListener('resize', resize, { passive: true });
    if (!reduced) {
      addEventListener('pointermove', function (e) {
        if (e.pointerType === 'touch') return;
        if (!pointerOn) { pointerOn = true; px = e.clientX / innerWidth; py = e.clientY / innerHeight; }
        tx = e.clientX / innerWidth; ty = e.clientY / innerHeight;
      }, { passive: true });
      document.addEventListener('mouseleave', function () { pointerOn = false; });
      document.addEventListener('visibilitychange', function () { document.hidden ? stop() : start(); });
    }
    new MutationObserver(readColors).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
    resize(); readColors(); start();
  }
  if (document.body) init(); else document.addEventListener('DOMContentLoaded', init);
})();
