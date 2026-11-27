"""
Progressive Web App support: web manifest, service worker and offline page.

Privacy rule: the service worker caches ONLY static files and the offline page. Pages and API answers contain
the user's own data (documents, balance), so they always go to the network and are never stored on the device.
"""
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

SW_VERSION = 'v1'          # bump to drop old caches when the worker logic changes

SERVICE_WORKER = """
const VERSION = '%(version)s';
const STATIC_CACHE = 'enjaz-static-' + VERSION;
const OFFLINE_URL = '/offline/';

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) => cache.addAll([OFFLINE_URL, '%(icon)s'])).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== STATIC_CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;                       // never touch forms / uploads / payments
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (req.mode === 'navigate') {                          // pages: network only, offline page as the fallback
    event.respondWith(fetch(req).catch(() => caches.match(OFFLINE_URL)));
    return;
  }
  if (url.pathname.startsWith('/static/')) {              // static files: serve from cache, refresh in background
    event.respondWith(
      caches.open(STATIC_CACHE).then((cache) =>
        cache.match(req).then((hit) => {
          const fresh = fetch(req).then((res) => { if (res.ok) cache.put(req, res.clone()); return res; }).catch(() => hit);
          return hit || fresh;
        })
      )
    );
  }
});
"""


def manifest(request):
    from . import branding
    from enjaz_operators import web
    from django.utils import translation
    brand = branding.for_operator(web.operator_of(request).key, translation.get_language())
    name, short = brand.manifest or (_('Enjaz Platform'), _('Enjaz'))
    data = {
        'name': name,
        'short_name': short,
        'description': _('AI services for documents, CVs and contracts.'),
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'background_color': '#ffffff',
        'theme_color': brand.theme_color,
        'icons': [
            {'src': static(brand.icon_192), 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': static(brand.icon_512), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': static(brand.icon_maskable), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }
    return JsonResponse(data, content_type='application/manifest+json', json_dumps_params={'ensure_ascii': False})


@never_cache
def service_worker(request):
    from . import branding
    from enjaz_operators import web
    body = SERVICE_WORKER % {'version': SW_VERSION, 'icon': static(branding.for_operator(web.operator_of(request).key).icon_192)}
    response = HttpResponse(body, content_type='application/javascript')
    response['Service-Worker-Allowed'] = '/'
    return response


def offline(request):
    return render(request, 'core/offline.html')
