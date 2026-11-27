"""Where a visitor connects from: Cloudflare adds the ISO country of the client's address to every request it forwards
(CF-IPCountry). Empty when the request did not come through Cloudflare (local development) or Cloudflare could not tell."""


def visitor_country(request) -> str:
    code = (request.META.get('HTTP_CF_IPCOUNTRY') or '').strip().upper()
    return code if len(code) == 2 and code not in ('XX', 'T1') else ''
