"""
Rebuild a PDF page by page as HTML + CSS with Claude, then lay it out safely on one page of the same size.

Shared by the document translator (premium tier) and the PDF to Word cleaner (premium tier). A caller supplies the prompts
(what the model should do with each page); this module provides everything that makes the result dependable:

    render_pages     page images + extracted text, for the model to look at
    clean_html       the model's HTML made safe (no scripts, external files, absolute positioning, fixed heights…) and its
                     logos cut as real pixels from the original page (data-crop tags, snapped to the real graphic)
    page_pdf         one PDF page of exactly the source size holding ALL the content (measured; scaled down, never clipped)
    rebuild_page     build with one call, review against the original with a second, accept only what fits
    rebuild_pdf      all pages (in parallel), merged; also returns each page's design for the Word copy (core/design_docx.py)
"""
import contextvars
import io
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings

from apps.credits import claude

from . import languages, textdoc

logger = logging.getLogger(__name__)

MAX_PAGES = 10
PREMIUM_MAX_PAGES = MAX_PAGES
_PAGE_EDGE_PX = 1568           # longest side of the page image sent to Claude
_PAGE_TEXT_CHARS = 7000        # extracted-text hint per page (the image stays the authority)
_PREMIUM_TIMEOUT = 600         # Opus at high effort may think for minutes on a dense page


def pdf_page_count(pdf_bytes: bytes) -> int:
    import fitz
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        return len(doc)


def render_pages(pdf_bytes: bytes) -> list:
    """[{'jpeg', 'text', 'w_mm', 'h_mm'}] for each page of the PDF."""
    import fitz
    from PIL import Image
    pages = []
    with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
        for page in list(doc)[:PREMIUM_MAX_PAGES]:
            scale = _PAGE_EDGE_PX / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            buf = io.BytesIO()
            Image.frombytes('RGB', (pix.width, pix.height), pix.samples).save(buf, 'JPEG', quality=85)
            pages.append({
                'index': len(pages),
                'jpeg': buf.getvalue(),
                'text': textdoc._normalize(page.get_text())[:_PAGE_TEXT_CHARS].strip(),
                'w_mm': round(page.rect.width * 25.4 / 72, 1),
                'h_mm': round(page.rect.height * 25.4 / 72, 1),
            })
    return pages



_FENCE = re.compile(r'^```(?:html)?\s*|\s*```$', re.I)
_BAD_URL = re.compile(r'url\s*\((?!\s*[\'"]?data:image/)[^)]*\)', re.I)
_LENGTH_MM = {'mm': 1, 'cm': 10, 'in': 25.4, 'pt': 25.4 / 72, 'px': 25.4 / 96}


def _width_exceeds_page(value: str, w_mm) -> bool:
    """A fixed width as wide as the page (or wider) cannot stay fixed: with the page margins it would run off the page."""
    m = re.fullmatch(r'\s*([\d.]+)(mm|cm|in|pt|px)\s*', value)
    return bool(m) and float(m.group(1)) * _LENGTH_MM[m.group(2)] >= w_mm - 30


def _safe_declarations(decls, w_mm, is_root: bool, dropped: set | None = None) -> str:
    """Keep only declarations that cannot make blocks overlap or leave the page."""
    import tinycss2
    out = []
    for d in decls:
        if d.type != 'declaration':
            continue
        name, value = d.lower_name, tinycss2.serialize(d.value).strip()
        low = value.lower()
        if dropped is not None and (
                (name == 'position' and low in ('absolute', 'fixed', 'sticky')) or name in ('float', 'transform')
                or (name.startswith('margin') and re.search(r'(^|\s)-\s*[\d.]', value))):
            dropped.add(name if name != 'position' else f'position:{low}')
        if name in ('position', 'float', 'transform', 'top', 'left', 'right', 'bottom', 'inset', 'z-index', 'clip',
                    'clip-path', 'overflow', 'overflow-x', 'overflow-y', 'max-height', 'zoom', 'filter', 'mask'):
            continue
        if name.startswith('margin') and re.search(r'(^|\s)-\s*[\d.]', value):
            continue
        if name == 'height' or name == 'min-height':
            if is_root:
                continue
            name = 'min-height'
        if name in ('width', 'min-width', 'max-width') and _width_exceeds_page(value, w_mm):
            value = '100%'
        if 'expression' in low or '@import' in low or _BAD_URL.search(value):
            continue
        out.append(f'{name}:{value}{" !important" if d.important else ""}')
    return ';'.join(out)


def _clean_css(css: str, w_mm, dropped: set | None = None) -> str:
    import tinycss2
    rules = []
    for rule in tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True):
        if rule.type != 'qualified-rule':          # @import, @page, @media, @font-face… are ours to define, not the model's
            continue
        selector = tinycss2.serialize(rule.prelude).strip()
        is_root = bool(re.fullmatch(r'(html|body|:root)(\s*,\s*(html|body|:root))*', selector, re.I))
        body = _safe_declarations(tinycss2.parse_declaration_list(rule.content, skip_comments=True, skip_whitespace=True),
                                  w_mm, is_root, dropped)
        if body:
            rules.append(f'{selector}{{{body}}}')
    return '\n'.join(rules)


_MAX_CROPS = 4
_BLOCK_TAGS = {'div', 'p', 'section', 'header', 'footer', 'article', 'main', 'aside', 'ul', 'ol', 'table', 'blockquote',
               'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}


def _squash(node) -> str:
    text = ' '.join(node.get_text(' ', strip=True).split())
    return re.sub(r'\s+([.,;:!?)\u060c\u061b\u061f])', r'\1', text)         # inline tags must not detach punctuation


def _html_to_markup(node, out: list):
    """The page's structure as the light markup (# headings, - / 1. lists, | tables |) used by the Word and text output."""
    for child in node.children:
        if not getattr(child, 'name', None):
            text = ' '.join(str(child).split())
            if text:
                out.append(text)
            continue
        name = child.name.lower()
        if name in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            if (text := _squash(child)):
                out.append('#' * min(int(name[1]), 3) + ' ' + text)
        elif name in ('ul', 'ol'):
            items = [_squash(li) for li in child.find_all('li', recursive=False)]
            lines = [(f'{i}. ' if name == 'ol' else '- ') + t for i, t in enumerate((t for t in items if t), 1)]
            if lines:
                out.append('\n'.join(lines))
        elif name == 'table':
            rows = [[_squash(c) for c in tr.find_all(['td', 'th'])] for tr in child.find_all('tr')]
            rows = [r for r in rows if any(r)]
            if rows:
                out.append('\n'.join('| ' + ' | '.join(r) + ' |' for r in rows))
        elif name in _BLOCK_TAGS and child.find(list(_BLOCK_TAGS)):
            _html_to_markup(child, out)
        elif (text := _squash(child)):
            out.append(text)
_MAX_CROP_AREA = 0.30      # a logo is small; a big region is a photo, a stamp or the whole page


def _parse_crop(value):
    try:
        l, t, r, b = (float(x) for x in str(value).split(','))
    except (TypeError, ValueError):
        return None
    l, t, r, b = (min(max(v, 0.0), 1.0) for v in (l, t, r, b))
    if r - l < 0.01 or b - t < 0.01 or (r - l) * (b - t) > _MAX_CROP_AREA:
        return None
    return l, t, r, b


def _snap_to_graphic(page, rect):
    """
    Claude's box is approximate. If it mostly covers one real graphic of the page (an embedded image or a group of vector
    shapes: how logos are stored) the crop is that graphic's exact bounds; otherwise the requested box is used.
    """
    import fitz
    page_area = page.rect.width * page.rect.height
    candidates = [fitz.Rect(info['bbox']) for info in page.get_image_info()]
    try:
        candidates += [fitz.Rect(r) for r in page.cluster_drawings(x_tolerance=3, y_tolerance=3)]
    except Exception:
        pass
    best, best_score = None, 0.25                     # at least a quarter overlap, or keep the requested box
    for cand in candidates:
        area = cand.width * cand.height
        if area <= 0 or area > _MAX_CROP_AREA * page_area:
            continue
        inter = cand & rect
        if inter.is_empty:
            continue
        score = (inter.width * inter.height) / (area + rect.width * rect.height - inter.width * inter.height)
        if score > best_score:
            best, best_score = cand, score
    if best is None:
        return rect
    pad = 1.5
    return fitz.Rect(best.x0 - pad, best.y0 - pad, best.x1 + pad, best.y1 + pad) & page.rect


def _crop_from_pdf(pdf_bytes: bytes, index: int):
    """A function that cuts a fractional box out of one page as a sharp PNG data: URI (the logo's real pixels)."""
    def crop(l, t, r, b):
        import base64
        import fitz
        with fitz.open(stream=pdf_bytes, filetype='pdf') as doc:
            page = doc[index]
            rect = fitz.Rect(page.rect.x0 + l * page.rect.width, page.rect.y0 + t * page.rect.height,
                             page.rect.x0 + r * page.rect.width, page.rect.y0 + b * page.rect.height)
            rect = _snap_to_graphic(page, rect)
            zoom = min(6.0, max(2.0, 1000 / max(rect.width, rect.height)))
            png = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect, alpha=False).tobytes('png')
        return 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')
    return crop


def _clean_html(raw: str, w_mm, h_mm, target_lang: str, crop=None, note: str = ''):
    """
    Model HTML → (parts for `_page_document`, plain text). Scripts, external references and event handlers are removed
    (the HTML is rendered server-side) and the CSS is rewritten so blocks stay in flow and cannot overlap.
    """
    import tinycss2
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(_FENCE.sub('', raw.strip()), 'html.parser')
    for tag in soup(['script', 'iframe', 'object', 'embed', 'link', 'meta', 'base', 'form', 'audio', 'video']):
        tag.decompose()
    dropped, crops = set(), 0
    for img in soup.find_all('img'):                           # logos: real pixels cut from the original page
        box = _parse_crop(img.attrs.get('data-crop'))
        uri = crop(*box) if (box and crop and crops < _MAX_CROPS) else None
        if uri:
            crops += 1
            img.attrs['src'] = uri
            img.attrs.pop('data-crop', None)
        else:
            img.decompose()
    for tag in soup.find_all(True):
        for attr in list(tag.attrs):
            val = ' '.join(tag.attrs[attr]) if isinstance(tag.attrs[attr], list) else str(tag.attrs[attr])
            if attr.lower().startswith('on') or (attr.lower() in ('src', 'href', 'srcset', 'poster')
                                                 and not val.strip().lower().startswith(('data:image/', '#'))):
                del tag.attrs[attr]
            elif attr.lower() == 'style':
                safe = _safe_declarations(tinycss2.parse_declaration_list(val, skip_comments=True, skip_whitespace=True),
                                          w_mm, False, dropped)
                if safe:
                    tag.attrs['style'] = safe
                else:
                    del tag.attrs['style']
    css = '\n'.join(_clean_css(st.get_text(), w_mm, dropped) for st in soup.find_all('style'))
    for st in soup.find_all('style'):
        st.decompose()
    body = soup.body or soup
    root_dir = (body.attrs.get('dir') or languages.direction(target_lang)) if hasattr(body, 'attrs') else 'ltr'
    blocks: list = []
    _html_to_markup(body, blocks)
    text = '\n\n'.join(blocks)
    return {'css': css, 'html': body.decode_contents(), 'dir': 'rtl' if root_dir == 'rtl' else 'ltr',
            'lang': target_lang, 'note': note, 'dropped': sorted(dropped)}, text


def _page_document(parts: dict, w_mm, h_mm, scale: float = 1.0, extra_width_mm: float = 0) -> str:
    """A full HTML document laid out on a canvas 1/scale larger than the page (the PDF is scaled back down to fit)."""
    font_dir = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo')
    cw, ch = round(w_mm / scale, 2), round(h_mm / scale, 2)
    note = (parts.get('note') or '').replace("'", '')
    footer = ("@bottom-center{content:'%s';font:%spt 'Cairo',sans-serif;color:#8a86a0;vertical-align:middle}" % (note, round(6.5 / scale, 2))
              if note else '')
    return (
        '<!DOCTYPE html><html lang="%(lang)s" dir="ltr"><head><meta charset="UTF-8"><style>'
        "@font-face{font-family:'Cairo';font-weight:400;src:url('file://%(fonts)s/Cairo-Regular.ttf')}"
        "@font-face{font-family:'Cairo';font-weight:600;src:url('file://%(fonts)s/Cairo-SemiBold.ttf')}"
        "@font-face{font-family:'Cairo';font-weight:700;src:url('file://%(fonts)s/Cairo-Bold.ttf')}"
        '@page{size:%(sw)smm %(ch)smm;margin:0 0 %(mb)smm 0;%(footer)s}'
        '*,*::before,*::after{box-sizing:border-box}html,body{margin:0;padding:0;width:%(cw)smm}'
        '.tr-premium-page{width:%(cw)smm}img,table,div,p,section,header,footer,ul,ol{max-width:100%%}'
        '%(css)s</style></head><body dir="%(dir)s"><div class="tr-premium-page">%(html)s</div></body></html>'
    ) % {'lang': parts['lang'], 'dir': parts['dir'], 'fonts': font_dir, 'cw': cw, 'ch': ch, 'sw': cw + extra_width_mm,
         'mb': round(8 / scale, 2) if note else 0, 'footer': footer,
         'css': parts['css'], 'html': parts['html']}


def _fetched(url: str, data: bytes, mime: str):
    """A fetcher result in the form the installed WeasyPrint expects (a response object in recent versions, a dict before)."""
    try:
        from weasyprint.urls import URLFetcherResponse
    except ImportError:
        return {'string': data, 'mime_type': mime}
    return URLFetcherResponse(url, body=data, headers={'Content-Type': mime})


def _offline_fetcher(url, *args, **kwargs):
    """Only the bundled fonts and inline data: images may be loaded while rendering model-written HTML."""
    font_dir = os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo')
    if url.startswith('data:image/'):
        from urllib.request import urlopen
        with urlopen(url) as resp:                   # a data: URL never touches the network
            return _fetched(url, resp.read(), resp.headers.get_content_type())
    if url.startswith('file://'):
        path = os.path.realpath(url[len('file://'):])
        if path.startswith(font_dir + os.sep) and path.endswith('.ttf'):
            with open(path, 'rb') as f:
                return _fetched(url, f.read(), 'font/ttf')
    raise ValueError('blocked resource: %s' % url[:60])


def _text_outside(parts: dict, w_mm, h_mm, scale: float) -> bool:
    """
    True if any text would run past the left/right edge of the page (it would be cut off when printed).
    Measured by laying the same page out on a much wider sheet, where overflowing text is still visible.
    """
    import fitz
    from weasyprint import HTML
    pdf = HTML(string=_page_document(parts, w_mm, h_mm, scale, extra_width_mm=400), url_fetcher=_offline_fetcher).write_pdf()
    width = (w_mm / scale) * 72 / 25.4
    footer_top = ((h_mm - 8) / scale) * 72 / 25.4 if parts.get('note') else float('inf')   # the note sits in the bottom margin, centred on the sheet
    with fitz.open(stream=pdf, filetype='pdf') as doc:
        for page in doc:
            for word in page.get_text('words'):
                if word[1] < footer_top and (word[2] > width + 1 or word[0] < -1):
                    return True
    return False


_FIT_SCALES = (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.65)


def _page_pdf(parts: dict, w_mm, h_mm) -> bytes:
    """
    One PDF page of exactly w×h mm holding ALL the content. The page is laid out and measured; if it runs past one page
    it is laid out on a larger canvas and scaled down uniformly (never clipped). Raises ValueError if it cannot fit.
    """
    import fitz
    from weasyprint import HTML
    for scale in _FIT_SCALES:
        doc = HTML(string=_page_document(parts, w_mm, h_mm, scale), url_fetcher=_offline_fetcher).render()
        if len(doc.pages) != 1:
            continue
        data = doc.write_pdf()
        if _text_outside(parts, w_mm, h_mm, scale):
            continue
        if scale == 1.0:
            return data
        with fitz.open(stream=data, filetype='pdf') as src, fitz.open() as out:
            page = out.new_page(width=w_mm * 72 / 25.4, height=h_mm * 72 / 25.4)
            page.show_pdf_page(page.rect, src, 0)
            return out.tobytes(garbage=3, deflate=True)
    raise ValueError('page content does not fit on one page')


def _render_jpeg(pdf: bytes) -> bytes:
    """The one-page PDF as a JPEG, for the reviewer to look at."""
    import fitz
    from PIL import Image
    with fitz.open(stream=pdf, filetype='pdf') as doc:
        page = doc[0]
        scale = _PAGE_EDGE_PX / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    buf = io.BytesIO()
    Image.frombytes('RGB', (pix.width, pix.height), pix.samples).save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def _build(html: str, page: dict, target_lang: str, crop, note: str = '') -> dict:
    """Model HTML → {'pdf', 'text'}, or {'error'} when it cannot be laid out safely on one page."""
    try:
        parts, text = _clean_html(html, page['w_mm'], page['h_mm'], target_lang, crop, note)
        return {'pdf': _page_pdf(parts, page['w_mm'], page['h_mm']), 'text': text, 'dropped': parts['dropped'], 'parts': parts}
    except Exception as exc:
        logger.warning('Premium page could not be rendered: %s', exc)
        return {'error': str(exc)}



def layout_rules(w_mm, h_mm) -> str:
    """The layout contract every page prompt carries: flow layout only, so translated or reflowed text can never overlap."""
    return (
        f"LAYOUT RULES (the result is checked automatically and rejected if text can overlap):\n"
        f"- Use normal document flow only. Put things side by side with flexbox, CSS grid or tables "
        f"(e.g. a header with the date on one side and the logo on the other: display:flex; justify-content:space-between).\n"
        f"- NEVER use position:absolute, position:fixed, float, transform, negative margins, or any fixed/max height or overflow:hidden "
        f"on text. Translated text has a different length, so anything fixed will collide with the next block. "
        f"Space blocks with margins and padding (in mm or pt).\n"
        f"- Your <body> is placed inside a block exactly as wide as the page ({w_mm}mm x {h_mm}mm): do not set the page width or height; "
        f"use width:100% and padding for the page margins. Keep text to a size that reads like the original (typically 9-12pt).\n"
        f"- Font: font-family:'Cairo', sans-serif for every element (it covers Arabic and Latin; other scripts fall back to a matching font on their own).\n"
    )


def asset_rules() -> str:
    """Stamps and signatures are never reproduced; logos are cut from the original; output format."""
    return (
        f"- Do NOT reproduce stamps, seals or handwritten signatures: leave that area blank (keep the space). "
        f"This is mandatory; never draw, imitate or describe them.\n"
        f"- LOGOS: for every logo, emblem or brand mark (NOT stamps, seals, signatures, handwriting or photos of people), place "
        f"<img data-crop=\"left,top,right,bottom\" style=\"width:..mm\"> where the logo is. The four numbers are fractions from 0 to 1 of the ORIGINAL page "
        f"image (left, top, right, bottom) drawn TIGHTLY around the logo alone, with no text next to it. The system replaces it with the real "
        f"logo pixels. Give the img the logo's size in mm (width only; the height follows). Never draw or describe a logo yourself.\n"
        f"- Other pictures (photos, charts): leave an empty box of the same size and colour.\n"
        f"- Output ONE complete HTML document with all CSS in a single <style> tag. No JavaScript, no external files, "
        f"no images or links to URLs, no explanations, no markdown fences. Output ONLY the HTML.\n"
    )


def _size(page: dict) -> dict:
    return {'w_mm': page['w_mm'], 'h_mm': page['h_mm']}


def rebuild_page(page: dict, *, lang: str, pdf_bytes: bytes, system: str, review_system: str, user: str, service_key: str,
                 note: str = '') -> dict:
    """
    Build the page with Claude (Opus, high effort), then have it reviewed against the original and corrected if anything
    differs. A correction replaces the first build only if it also lays out cleanly. Returns {'ok', 'pdf', 'text', 'parts', 'w_mm',
    'h_mm'} or {'ok': False, 'error'}.
    """
    crop = _crop_from_pdf(pdf_bytes, page['index']) if pdf_bytes else None
    first = claude.chat(system, user, service_key=service_key, images=[page['jpeg']], effort='high', timeout=_PREMIUM_TIMEOUT)
    if not first['ok']:
        return {'ok': False, 'error': first['error']}
    built = _build(first['content'], page, lang, crop, note)

    if 'pdf' in built:
        shown = [page['jpeg'], _render_jpeg(built['pdf'])]
        review_note = 'Review the render and correct any difference.'
        if built['dropped']:
            review_note += (f" WARNING: your HTML used {', '.join(built['dropped'])}. The renderer removes those, so blocks you meant to place "
                            f"(e.g. a logo or a header item at the opposite end of the line) were pushed into the normal flow. Rebuild those parts "
                            f"with flexbox or grid (display:flex; justify-content:space-between; align-items:...) so the layout matches the original; "
                            f"you must not answer OK.")
    else:                                                      # did not fit: the reviewer sees the original only and must fix it
        shown = [page['jpeg']]
        review_note = ('The HTML below could NOT be laid out on one page without overflow or overlap. Produce a corrected version '
                       'with tighter spacing and slightly smaller text so everything fits on one page.')
    review = claude.chat(review_system,
                         f"{review_note}\n\nCurrent HTML:\n{first['content']}\n\nExtracted text of the original page:\n<<<\n{page['text'] or '(none)'}\n>>>",
                         service_key=service_key, images=shown, effort='high', timeout=_PREMIUM_TIMEOUT)
    if review['ok'] and review['content'].strip().upper().rstrip('.') != 'OK':
        fixed = _build(review['content'], page, lang, crop, note)
        if 'pdf' in fixed:
            return {'ok': True, 'pdf': fixed['pdf'], 'text': fixed['text'], 'parts': fixed['parts'], **_size(page)}
    if 'pdf' in built:                                         # reviewer approved, or its correction could not be used
        return {'ok': True, 'pdf': built['pdf'], 'text': built['text'], 'parts': built['parts'], **_size(page)}
    return {'ok': False, 'error': 'The page design could not be produced. Please try again.'}


def rebuild_pdf(pdf_bytes: bytes, build_one, pages: list | None = None) -> dict:
    """
    Run `build_one(page)` (a call to rebuild_page with the caller's prompts) for every page, in parallel, and merge the pages.
    All pages must succeed: a half-converted document is never delivered.
    Returns {'ok', 'pdf', 'text', 'design': [{css, html, dir, lang, note, w_mm, h_mm}], 'error'}.
    """
    import fitz
    pages = pages if pages is not None else render_pages(pdf_bytes)
    workers = max(1, min(getattr(settings, 'TRANSLATE_PREMIUM_WORKERS', 5), len(pages)))
    if workers == 1:
        results = [build_one(p) for p in pages]
    else:
        def run(page):
            from django.db import close_old_connections
            try:
                return contextvars.copy_context().run(build_one, page)
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run, pages))
    for r in results:
        if not r['ok']:
            return {'ok': False, 'pdf': b'', 'text': '', 'design': [], 'error': r['error']}
    out = fitz.open()
    for r in results:
        with fitz.open(stream=r['pdf'], filetype='pdf') as one:
            out.insert_pdf(one)
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    design = [{'css': r['parts']['css'], 'html': r['parts']['html'], 'dir': r['parts']['dir'], 'lang': r['parts']['lang'],
               'w_mm': r['w_mm'], 'h_mm': r['h_mm'], 'note': r['parts'].get('note', '')} for r in results]
    return {'ok': True, 'pdf': data, 'text': '\n\n'.join(r['text'] for r in results), 'design': design, 'error': None}
