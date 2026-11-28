// "Liquid glass" refraction (the iOS 26 look) for Banan's glass panes. Each pane gets a displacement map made from its own
// size and corner radius: near the edge the backdrop is bent inward like the rim of a lens (strong at the very edge,
// none in the middle), which is what separates liquid glass from plain frosted blur. Done with an SVG filter used as a
// backdrop-filter, which Chromium supports; other browsers keep the plain blurred glass from glass.css.
(function () {
  var isChromium = /Chrome\/|Chromium\/|Edg\//.test(navigator.userAgent) && !/OPR\//.test(navigator.userAgent) || false;
  var refract = isChromium && !matchMedia('(prefers-reduced-transparency: reduce)').matches;
  var SEL = '.auth-shell, .navbar, .card, .pf-panel, .pf-hero, .pf-tile, .modal-content, .dropdown-menu, .home-hero-main, .home-hero-side, .home-service-card, .home-metric, footer, #appFooter';
  var NS = 'http://www.w3.org/2000/svg', svg, uid = 0, ro, done = new WeakMap(), timers = new WeakMap();

  function mapUrl(W, H, R, B) {
    var S = Math.min(1, 320 / Math.max(W, H)), w = Math.max(2, Math.round(W * S)), h = Math.max(2, Math.round(H * S));
    var r = R * S, b = Math.max(2, B * S), c = document.createElement('canvas'); c.width = w; c.height = h;
    var ctx = c.getContext('2d'), img = ctx.createImageData(w, h), d = img.data, hx = w / 2, hy = h / 2, i = 0, x, y;
    for (y = 0; y < h; y++) for (x = 0; x < w; x++, i += 4) {
      var px = x + .5 - hx, py = y + .5 - hy, qx = Math.abs(px) - (hx - r), qy = Math.abs(py) - (hy - r);
      var ox = Math.max(qx, 0), oy = Math.max(qy, 0), len = Math.sqrt(ox * ox + oy * oy);
      var sd = len + Math.min(Math.max(qx, qy), 0) - r, dist = -sd, nx = 0, ny = 0, mag = 0;
      if (dist < b) {
        if (qx > 0 && qy > 0) { nx = ox / len; ny = oy / len; } else if (qx > qy) { nx = 1; } else { ny = 1; }
        nx *= px < 0 ? -1 : 1; ny *= py < 0 ? -1 : 1;
        var t = 1 - Math.max(dist, 0) / b; mag = t * t;                 // lens profile: strongest at the rim
      }
      d[i] = 128 - nx * mag * 127; d[i + 1] = 128 - ny * mag * 127; d[i + 2] = 128; d[i + 3] = 255;   // sample from inward
    }
    ctx.putImageData(img, 0, 0); return c.toDataURL('image/png');
  }
  function rim(el) {                                    // the thin lit edge: a gradient ring drawn inside the pane
    if (el.querySelector(':scope > .lg-rim')) return;
    if (getComputedStyle(el).position === 'static') el.style.position = 'relative';
    var r = document.createElement('span'); r.className = 'lg-rim'; r.setAttribute('aria-hidden', 'true'); el.appendChild(r);
  }
  function apply(el) {
    rim(el);
    if (!refract) return;
    var W = Math.round(el.offsetWidth), H = Math.round(el.offsetHeight);
    if (W < 60 || H < 40) return;
    var key = W + 'x' + H, old = done.get(el); if (old && old.key === key) return;
    var cs = getComputedStyle(el), R = parseFloat(cs.borderTopLeftRadius) || 0;
    if (/%/.test(cs.borderTopLeftRadius)) R = Math.min(W, H) * parseFloat(cs.borderTopLeftRadius) / 100;
    R = Math.min(R, Math.min(W, H) / 2);
    var B = Math.max(10, Math.min(34, Math.min(W, H) * .22)), scale = Math.round(B * .85);
    var id = old ? old.id : 'lg' + (++uid), f = old ? old.f : document.createElementNS(NS, 'filter');
    if (!old) { f.setAttribute('id', id); f.setAttribute('color-interpolation-filters', 'sRGB'); svg.firstChild.appendChild(f); }
    f.innerHTML = '<feImage href="' + mapUrl(W, H, R, B) + '" x="0" y="0" width="' + W + '" height="' + H + '" preserveAspectRatio="none" result="m"/>' +
      '<feDisplacementMap in="SourceGraphic" in2="m" scale="' + scale + '" xChannelSelector="R" yChannelSelector="G"/>';
    el.style.backdropFilter = 'url(#' + id + ') blur(8px) saturate(150%)';
    el.style.webkitBackdropFilter = el.style.backdropFilter;
    done.set(el, { key: key, id: id, f: f });
  }
  function later(el) { clearTimeout(timers.get(el)); timers.set(el, setTimeout(function () { apply(el); }, 120)); }
  function scan(root) {
    (root.matches && root.matches(SEL) ? [root] : []).concat([].slice.call(root.querySelectorAll ? root.querySelectorAll(SEL) : [])).forEach(function (el) {
      if (!done.has(el)) { done.set(el, null); ro.observe(el); } apply(el);
    });
  }
  function init() {
    svg = document.createElementNS(NS, 'svg'); svg.setAttribute('width', 0); svg.setAttribute('height', 0);
    svg.setAttribute('aria-hidden', 'true'); svg.style.cssText = 'position:absolute;width:0;height:0;pointer-events:none';
    svg.appendChild(document.createElementNS(NS, 'defs')); document.body.appendChild(svg);
    ro = new ResizeObserver(function (es) { es.forEach(function (e) { later(e.target); }); });
    scan(document.body); document.documentElement.classList.add('has-liquid');
    new MutationObserver(function (ms) { ms.forEach(function (m) { m.addedNodes.forEach(function (n) { if (n.nodeType === 1) scan(n); }); }); }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState !== 'loading') init(); else document.addEventListener('DOMContentLoaded', init);
})();
