"""
Word (.docx) copy of a premium translation, in the design of the PDF.

The premium tier keeps, for every page, the cleaned HTML + CSS it was rendered from (see services._clean_html). This
module reads that design and writes native Word elements, so the text stays real, editable text in the right order
(PDF text extraction scrambles Arabic) and the look follows the page:

    page size, page colour          → section size, document background
    headings / paragraphs / lists   → paragraphs with the same size, weight, colour, spacing, indent, rules and fill
    boxes, header bands (background or border) → one-cell tables with shading and borders
    flex / grid rows, <table>       → tables (cell fills, borders, widths)
    <img> (the logo cut from the original) → inline picture

Only a CSS subset is understood: what services._clean_html lets through (flow layout, no absolute positioning).
"""
import base64
import io
import re

import tinycss2
from bs4 import BeautifulSoup, NavigableString
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Emu, Mm, Pt, RGBColor

from apps.core.docx_utils import el, put

FONT = 'Arial'                       # present on Windows and macOS, covers Arabic and Latin
PT_PER = {'pt': 1.0, 'px': 0.75, 'mm': 72 / 25.4, 'cm': 72 / 2.54, 'in': 72.0, 'pc': 12.0}
INHERITED = ('color', 'font-size', 'font-weight', 'font-style', 'text-align', 'direction', 'line-height', 'text-decoration')
BLOCKS = {'div', 'p', 'section', 'header', 'footer', 'article', 'main', 'aside', 'ul', 'ol', 'li', 'table', 'blockquote',
          'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'figure', 'nav', 'address'}
DEFAULT_SIZE = 11.0
HEADING_DEFAULTS = {'h1': (2.0, True), 'h2': (1.5, True), 'h3': (1.17, True), 'h4': (1.0, True), 'h5': (0.83, True), 'h6': (0.67, True)}


# ── CSS values ─────────────────────────────────────────────────────────────
def _length(value, font_pt=DEFAULT_SIZE, base=None):
    """A CSS length in points, or None (percentages and keywords are not understood)."""
    m = re.fullmatch(r'\s*(-?[\d.]+)\s*(pt|px|mm|cm|in|pc|em|rem)?\s*', str(value or ''))
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2)
    if unit is None:
        return 0.0 if n == 0 else None
    if unit == 'em':
        return n * font_pt
    if unit == 'rem':
        return n * DEFAULT_SIZE
    return n * PT_PER[unit]


def _color(value):
    """'RRGGBB' or None (also None for transparent / unknown)."""
    if not value:
        return None
    parsed = tinycss2.color3.parse_color(str(value).strip())
    if not parsed or parsed == 'currentColor' or not hasattr(parsed, 'alpha') or parsed.alpha < 0.5:
        return None
    r, g, b = (round(max(0, min(1, c)) * 255) for c in (parsed.red, parsed.green, parsed.blue))
    return f'{r:02X}{g:02X}{b:02X}'


def _box(decl, prop, font_pt):
    """margin / padding as (top, right, bottom, left) points, from the shorthand and the side properties."""
    vals = [0.0, 0.0, 0.0, 0.0]
    short = decl.get(prop)
    if short:
        parts = [_length(p, font_pt) or 0.0 for p in short.split()][:4]
        if len(parts) == 1:
            vals = parts * 4
        elif len(parts) == 2:
            vals = [parts[0], parts[1], parts[0], parts[1]]
        elif len(parts) == 3:
            vals = [parts[0], parts[1], parts[2], parts[1]]
        elif len(parts) == 4:
            vals = parts
    for i, side in enumerate(('top', 'right', 'bottom', 'left')):
        if (v := decl.get(f'{prop}-{side}')) is not None and (n := _length(v, font_pt)) is not None:
            vals[i] = n
    return vals


def _border(decl, side, font_pt):
    """(width_pt, 'RRGGBB') of one border side, or None."""
    spec = decl.get(f'border-{side}') or decl.get('border') or ''
    style = decl.get(f'border-{side}-style') or decl.get('border-style') or ''
    width = decl.get(f'border-{side}-width') or decl.get('border-width') or ''
    color = decl.get(f'border-{side}-color') or decl.get('border-color') or ''
    for tok in re.findall(r'rgba?\([^)]*\)|\S+', spec):
        if tok in ('none', 'hidden'):
            return None
        if tok in ('solid', 'dashed', 'dotted', 'double'):
            style = tok
        elif _length(tok, font_pt) is not None:
            width = tok
        else:
            color = tok
    if style in ('', 'none', 'hidden') and not spec:
        return None
    w = _length(width, font_pt) if width else 1.0
    if not w or w <= 0:
        return None
    return max(0.25, min(w, 12.0)), (_color(color) or '000000')


# ── style computation ──────────────────────────────────────────────────────
def _specificity(selector):
    ids = len(re.findall(r'#[\w-]+', selector))
    cls = len(re.findall(r'\.[\w-]+|\[[^\]]+\]|:[\w-]+', selector))
    tags = len(re.findall(r'(?:^|[\s>+~])[a-zA-Z][\w-]*', selector))
    return ids * 100 + cls * 10 + tags


def _declarations(block):
    out = {}
    for d in tinycss2.parse_declaration_list(block, skip_comments=True, skip_whitespace=True):
        if d.type == 'declaration':
            out[d.lower_name] = tinycss2.serialize(d.value).strip()
    return out


def _apply_styles(soup, css):
    """Attach `computed` (a dict of CSS property → value, with inheritance) to every tag."""
    rules = []
    for order, rule in enumerate(tinycss2.parse_stylesheet(css or '', skip_comments=True, skip_whitespace=True)):
        if rule.type != 'qualified-rule':
            continue
        decls = _declarations(rule.content)
        for selector in tinycss2.serialize(rule.prelude).split(','):
            selector = selector.strip()
            if selector:
                rules.append((_specificity(selector), order, selector, decls))
    rules.sort(key=lambda r: (r[0], r[1]))
    own = {}
    for _, _, selector, decls in rules:
        try:
            matches = soup.select(selector)
        except Exception:
            continue
        for tag in matches:
            own.setdefault(id(tag), {}).update(decls)
    for tag in soup.find_all(True):
        if tag.get('style'):
            own.setdefault(id(tag), {}).update(_declarations(tag['style']))

    def walk(tag, parent):
        computed = {k: v for k, v in (parent or {}).items() if k in INHERITED}
        if tag.name in HEADING_DEFAULTS:
            scale, bold = HEADING_DEFAULTS[tag.name]
            computed['font-size'] = f"{(_length(computed.get('font-size', '11pt')) or DEFAULT_SIZE) * scale}pt"
            computed['font-weight'] = 'bold'
        if tag.name in ('b', 'strong', 'th'):
            computed['font-weight'] = 'bold'
        if tag.name in ('i', 'em'):
            computed['font-style'] = 'italic'
        if tag.name == 'u':
            computed['text-decoration'] = 'underline'
        if tag.get('dir') in ('rtl', 'ltr'):
            computed['direction'] = tag['dir']
        own_decl = dict(own.get(id(tag), {}))
        if 'font-size' in own_decl:                              # em sizes are relative to the parent's size
            parent_pt = _length((parent or {}).get('font-size', '11pt')) or DEFAULT_SIZE
            pt = _length(own_decl['font-size'], parent_pt)
            if pt:
                own_decl['font-size'] = f'{pt}pt'
        computed.update(own_decl)
        tag.computed = computed
        tag.own = own_decl
        for child in tag.children:
            if getattr(child, 'name', None):
                walk(child, computed)
    for child in (soup.body or soup).children:
        if getattr(child, 'name', None):
            walk(child, {})
    return own


# ── the writer ─────────────────────────────────────────────────────────────
class _Ctx:
    """Where we are in the tree: logical indents from ancestors (points), container width, direction."""
    def __init__(self, rtl, width_pt, start=0.0, end=0.0, before=0.0):
        self.rtl, self.width_pt, self.start, self.end, self.before = rtl, width_pt, start, end, before

    def inner(self, start=0.0, end=0.0, width=None, before=0.0):
        return _Ctx(self.rtl, width if width is not None else self.width_pt - start - end,
                    self.start + start, self.end + end, before)


class DesignDocx:
    def __init__(self, first_page):
        self.doc = Document()
        self.page = first_page
        self._set_fonts()
        self.section = self.doc.sections[0]
        self._set_page(first_page, first=True)
        self.first = True

    # setup
    def _set_fonts(self):
        normal = self.doc.styles['Normal']
        normal.font.name = FONT
        normal.font.size = Pt(DEFAULT_SIZE)
        rpr = normal.element.get_or_add_rPr()
        rf = rpr.get_or_add_rFonts()
        for attr in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
            rf.set(qn(attr), FONT)
        normal.paragraph_format.space_after = Pt(0)
        normal.paragraph_format.space_before = Pt(0)

    def _set_page(self, page, first=False):
        sec = self.section if first else self.doc.add_section()
        self.section = sec
        sec.page_width, sec.page_height = Mm(page['w_mm']), Mm(page['h_mm'])
        sec.left_margin = sec.right_margin = Mm(8)
        sec.top_margin, sec.bottom_margin = Mm(8), Mm(12)
        sec.header_distance = sec.footer_distance = Mm(4)
        for old in sec._sectPr.findall(qn('w:bidi')):
            sec._sectPr.remove(old)
        if page['dir'] == 'rtl':
            put(sec._sectPr, el('w:bidi'))
        # footer note on every page of the section
        sec.footer.is_linked_to_previous = False
        p = sec.footer.paragraphs[0]
        for r in list(p.runs):
            r._r.getparent().remove(r._r)
        if page.get('note'):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            self._run(p, page['note'], {'font-size': '6.5pt', 'color': '#8a86a0'}, rtl=page['dir'] == 'rtl')
        return sec

    @property
    def width_pt(self):
        return (self.section.page_width - self.section.left_margin - self.section.right_margin) / 12700.0

    # run / paragraph primitives
    def _run(self, p, text, style, rtl):
        r = p.add_run(text)
        rpr = r._r.get_or_add_rPr()
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        r.font.size = Pt(round(size * 2) / 2)
        put(rpr, el('w:szCs', **{'w:val': int(round(size * 2))}))
        weight = style.get('font-weight', '')
        if weight in ('bold', 'bolder') or (weight.isdigit() and int(weight) >= 600):
            r.font.bold = True
            put(rpr, el('w:bCs'))
        if style.get('font-style') == 'italic':
            r.font.italic = True
        if 'underline' in style.get('text-decoration', ''):
            r.font.underline = True
        if (c := _color(style.get('color'))):
            r.font.color.rgb = RGBColor.from_string(c)
        rf = rpr.get_or_add_rFonts()
        for attr in ('w:ascii', 'w:hAnsi', 'w:cs'):
            rf.set(qn(attr), FONT)
        if rtl:
            put(rpr, el('w:rtl'))
        return r

    def _pformat(self, p, style, ctx, extra_before=0.0, extra_after=0.0, pad=(0, 0, 0, 0), margin=(0, 0, 0, 0), own=None):
        """Direction, alignment, spacing, indents, rules and fill of a paragraph."""
        ppr = p._p.get_or_add_pPr()
        rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
        if rtl:
            put(ppr, el('w:bidi'))
        align = style.get('text-align', '')
        if align == 'center':
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif align == 'justify':
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        elif (align == 'right' and not rtl) or (align == 'left' and rtl):
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if not rtl else WD_ALIGN_PARAGRAPH.LEFT
            if rtl:
                ppr.find(qn('w:jc')).set(qn('w:val'), 'end')
        # an unset alignment is the start edge in both directions (see core/textdoc_docx.py)
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        pf = p.paragraph_format
        pf.space_before = Pt(max(0.0, min(ctx.before + extra_before + margin[0] + pad[0], 400)))
        pf.space_after = Pt(max(0.0, min(extra_after + margin[2] + pad[2], 400)))
        lh = style.get('line-height', '')
        if re.fullmatch(r'[\d.]+', lh or ''):
            pf.line_spacing = max(0.8, min(float(lh), 3.0))
        elif (n := _length(lh, size)):
            pf.line_spacing = max(0.8, min(n / size, 3.0))
        else:
            pf.line_spacing = 1.15
        start_pad, end_pad = (pad[1], pad[3]) if rtl else (pad[3], pad[1])
        start_mar, end_mar = (margin[1], margin[3]) if rtl else (margin[3], margin[1])
        ind_start, ind_end = ctx.start + start_pad + start_mar, ctx.end + end_pad + end_mar
        if ind_start or ind_end:
            put(ppr, el('w:ind', **{'w:left': int(ind_start * 20), 'w:right': int(ind_end * 20)}))
        if own is not None:
            self._paragraph_decor(ppr, own, size)

    def _paragraph_decor(self, ppr, own, size):
        bdr = el('w:pBdr')
        any_border = False
        for side, tag in (('top', 'w:top'), ('left', 'w:left'), ('bottom', 'w:bottom'), ('right', 'w:right')):
            b = _border(own, side, size)
            if b:
                any_border = True
                bdr.append(el(tag, **{'w:val': 'single', 'w:sz': int(b[0] * 8), 'w:space': 1, 'w:color': b[1]}))
        if any_border:
            put(ppr, bdr)
        if (fill := _color(own.get('background-color') or own.get('background'))):
            put(ppr, el('w:shd', **{'w:val': 'clear', 'w:color': 'auto', 'w:fill': fill}))

    # inline content
    def _inline(self, p, node, rtl):
        for child in node.children:
            if isinstance(child, NavigableString):
                text = re.sub(r'\s+', ' ', str(child))
                if text.strip() or (text and p.runs):
                    self._run(p, text, node.computed, rtl)
            elif child.name == 'br':
                p.add_run().add_break()
            elif child.name == 'img':
                self._picture(p, child)
            elif child.name in BLOCKS:
                continue
            else:
                self._inline(p, child, rtl)

    def _picture(self, p, img):
        src = img.get('src', '')
        if not src.startswith('data:image/') or ',' not in src:
            return
        try:
            data = base64.b64decode(src.split(',', 1)[1])
            style = img.computed
            width = _length(style.get('width', ''), DEFAULT_SIZE)
            run = p.add_run()
            if width and width > 4:
                run.add_picture(io.BytesIO(data), width=Pt(min(width, self.width_pt)))
            else:
                run.add_picture(io.BytesIO(data), width=Mm(25))
        except Exception:
            return

    @staticmethod
    def _has_inline_content(node):
        for child in node.children:
            if isinstance(child, NavigableString):
                if str(child).strip():
                    return True
            elif child.name == 'img' or (child.name not in BLOCKS and (child.get_text(strip=True) or child.find('img'))):
                return True
        return False

    @staticmethod
    def _has_block_child(node):
        return any(getattr(c, 'name', None) in BLOCKS for c in node.children)

    # tables
    def _cell_fmt(self, cell, own, size, width_pt=None):
        tcpr = cell._tc.get_or_add_tcPr()
        for child in list(tcpr):                        # python-docx's default width: ours replaces it
            if child.tag in (qn('w:tcW'), qn('w:tcMar'), qn('w:tcBorders'), qn('w:shd')):
                tcpr.remove(child)
        if width_pt:
            put(tcpr, el('w:tcW', **{'w:w': int(width_pt * 20), 'w:type': 'dxa'}))
        borders = el('w:tcBorders')
        has = False
        for side, tag in (('top', 'w:top'), ('left', 'w:left'), ('bottom', 'w:bottom'), ('right', 'w:right')):
            b = _border(own, side, size)
            if b:
                has = True
                borders.append(el(tag, **{'w:val': 'single', 'w:sz': int(b[0] * 8), 'w:space': 0, 'w:color': b[1]}))
        if has:
            put(tcpr, borders)
        if (fill := _color(own.get('background-color') or own.get('background'))):
            put(tcpr, el('w:shd', **{'w:val': 'clear', 'w:color': 'auto', 'w:fill': fill}))
        top, right, bottom, left = _box(own, 'padding', size)
        mar = el('w:tcMar')
        for side, v in (('top', top), ('left', left), ('bottom', bottom), ('right', right)):      # schema order
            mar.append(el(f'w:{side}', **{'w:w': int(v * 20), 'w:type': 'dxa'}))
        put(tcpr, mar)

    def _new_table(self, rows, cols, rtl, widths):
        t = self.doc.add_table(rows=rows, cols=cols)
        tblpr = t._tbl.tblPr
        for child in list(tblpr):                       # python-docx's defaults: ours replace them (no duplicates)
            if child.tag in {qn(f'w:{n}') for n in ('tblStyle', 'tblW', 'tblLayout', 'tblCellMar', 'tblInd', 'bidiVisual')}:
                tblpr.remove(child)
        put(tblpr, el('w:tblW', **{'w:w': int(sum(widths) * 20), 'w:type': 'dxa'}))
        put(tblpr, el('w:tblLayout', **{'w:type': 'fixed'}))
        zero = el('w:tblCellMar')
        for side in ('top', 'left', 'bottom', 'right'):
            zero.append(el(f'w:{side}', **{'w:w': 0, 'w:type': 'dxa'}))
        put(tblpr, zero)
        if rtl:
            put(tblpr, el('w:bidiVisual'))
        grid = t._tbl.tblGrid
        for gc, w in zip(grid.findall(qn('w:gridCol')), widths):
            gc.set(qn('w:w'), str(int(w * 20)))
        return t

    def _after_table_gap(self, pts=0):
        """Word needs a paragraph between two tables (or they merge); keep it invisible."""
        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(max(0, pts))
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.line_spacing = Pt(1)
        return p

    def _boxed(self, node, ctx):
        """A container with a fill or border: a one-cell table, its content written inside the cell."""
        style, own = node.computed, node.own
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        margin = _box(own, 'margin', size)
        pad = _box(own, 'padding', size)
        width = max(60.0, ctx.width_pt - ctx.start - ctx.end - margin[1] - margin[3])
        rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
        t = self._new_table(1, 1, rtl, [width])
        if ctx.start or ctx.end or margin[1] or margin[3]:
            ind = (ctx.start + (margin[1] if rtl else margin[3])) * 20
            put(t._tbl.tblPr, el('w:tblInd', **{'w:w': int(ind), 'w:type': 'dxa'}))
        cell = t.rows[0].cells[0]
        self._cell_fmt(cell, own, size)
        for p in list(cell.paragraphs):
            p._p.getparent().remove(p._p)
        inner = _Ctx(rtl, width - pad[1] - pad[3])
        self._fill_cell(cell, node, inner, strip_box=True)
        self._after_table_gap(margin[2])
        return t

    def _fill_cell(self, cell, node, ctx, strip_box=False):
        """Write a node's content into a table cell using the normal block writer, redirected to the cell."""
        saved = self.doc
        self.doc = _CellDoc(cell)
        try:
            if strip_box:
                node.own = {k: v for k, v in node.own.items() if not k.startswith(('background', 'border', 'padding'))}
            if node.name == 'img':                                   # a picture that is itself the cell's content
                p = self.doc.add_paragraph()
                self._picture(p, node)
                self._pformat(p, node.computed, ctx)
            elif self._has_block_child(node):
                self._children(node, ctx)
            else:
                self._paragraph(node, ctx)
        finally:
            self.doc = saved
        if not cell.paragraphs:
            cell.add_paragraph()
        last = cell._tc.findall(qn('w:p'))
        if not last:
            cell.add_paragraph()

    def _row(self, node, ctx):
        """flex / grid container: a borderless table row, one cell per child."""
        style, own = node.computed, node.own
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        kids = [c for c in node.children if getattr(c, 'name', None)
                and (c.name in BLOCKS or c.get_text(strip=True) or c.name == 'img') and c.computed.get('display') != 'none']
        if not kids:
            return
        margin, pad = _box(own, 'margin', size), _box(own, 'padding', size)
        rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
        total = max(60.0, ctx.width_pt - ctx.start - ctx.end - margin[1] - margin[3])
        widths = []
        for k in kids:
            w = _length(k.own.get('width') or k.own.get('flex-basis', ''), size)
            widths.append(w if w and w > 8 else None)
        free = [i for i, w in enumerate(widths) if w is None]
        used = sum(w for w in widths if w)
        if used > total:
            widths = [None] * len(kids)
            free, used = list(range(len(kids))), 0
        for i in free:
            widths[i] = max(20.0, (total - used) / len(free))
        t = self._new_table(1, len(kids), rtl, widths)
        if ctx.start or margin[1] or margin[3]:
            put(t._tbl.tblPr, el('w:tblInd', **{'w:w': int((ctx.start + (margin[1] if rtl else margin[3])) * 20), 'w:type': 'dxa'}))
        justify = style.get('justify-content', '')
        carried = {k: v for k, v in own.items() if k.startswith(('background', 'border')) or k in ('padding-top', 'padding-bottom')}
        if 'padding' in own:
            top, _r, bottom, _l = _box(own, 'padding', size)
            carried['padding-top'], carried['padding-bottom'] = f'{top}pt', f'{bottom}pt'
        for i, (cell, kid) in enumerate(zip(t.rows[0].cells, kids)):
            cell_own = dict(carried)
            for side in ('left', 'right'):                                   # side rules only at the row's outer edges
                outer = (i == 0) if side == ('right' if rtl else 'left') else (i == len(kids) - 1)
                if not outer:
                    cell_own.pop(f'border-{side}', None)
            cell_own.update({k: v for k, v in kid.own.items()})
            self._cell_fmt(cell, cell_own, size, widths[i])
            for p in list(cell.paragraphs):
                p._p.getparent().remove(p._p)
            inner = _Ctx(rtl, widths[i])
            self._fill_cell(cell, kid, inner, strip_box=True)
            at_end = justify in ('flex-end', 'end') or (justify == 'space-between' and len(kids) > 1 and i == len(kids) - 1)
            for p in cell.paragraphs:
                if p.alignment is not None:
                    continue
                if justify == 'center':
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                elif at_end:
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT if rtl else WD_ALIGN_PARAGRAPH.RIGHT
                    if rtl:
                        p._p.get_or_add_pPr().find(qn('w:jc')).set(qn('w:val'), 'end')
        self._after_table_gap(margin[2] + pad[2])

    def _html_table(self, node, ctx):
        rows = [tr for tr in node.find_all('tr')]
        rows = [tr for tr in rows if tr.find_all(['td', 'th'], recursive=False)]
        if not rows:
            return
        style = node.computed
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        cols = max(len(tr.find_all(['td', 'th'], recursive=False)) for tr in rows)
        rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
        total = max(60.0, ctx.width_pt - ctx.start - ctx.end)
        first = rows[0].find_all(['td', 'th'], recursive=False)
        widths = [(_length(c.own.get('width', ''), size) or None) for c in first] + [None] * (cols - len(first))
        free = [i for i, w in enumerate(widths) if not w]
        used = sum(w for w in widths if w)
        if used > total:
            widths, free, used = [None] * cols, list(range(cols)), 0
        for i in free:
            widths[i] = max(20.0, (total - used) / len(free))
        t = self._new_table(len(rows), cols, rtl, widths)
        if ctx.start:
            put(t._tbl.tblPr, el('w:tblInd', **{'w:w': int(ctx.start * 20), 'w:type': 'dxa'}))
        table_own = node.own
        for r, tr in enumerate(rows):
            row_own = tr.own
            for c, td in enumerate(tr.find_all(['td', 'th'], recursive=False)):
                if c >= cols:
                    break
                cell = t.rows[r].cells[c]
                own = dict(table_own if False else {})
                own.update({k: v for k, v in row_own.items() if k.startswith(('background', 'border'))})
                own.update(td.own)
                if not any(k.startswith('padding') for k in own):
                    own['padding'] = '3pt 5pt'
                self._cell_fmt(cell, own, size, widths[c])
                for p in list(cell.paragraphs):
                    p._p.getparent().remove(p._p)
                self._fill_cell(cell, td, _Ctx(rtl, widths[c] - 10), strip_box=True)
        margin = _box(table_own, 'margin', size)
        self._after_table_gap(margin[2])

    # blocks
    def _paragraph(self, node, ctx, extra_after=0.0):
        style, own = node.computed, node.own
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
        p = self.doc.add_paragraph()
        self._inline(p, node, rtl)
        if not p.runs:
            p.add_run('')
        self._pformat(p, style, ctx, extra_after=extra_after, pad=_box(own, 'padding', size),
                      margin=_box(own, 'margin', size), own=own)
        return p

    def _list(self, node, ctx):
        style = node.computed
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
        margin, pad = _box(node.own, 'margin', size), _box(node.own, 'padding', size)
        given = any(k.startswith('padding') for k in node.own)
        inner = ctx.inner(start=(pad[1] if rtl else pad[3]) if given else 18.0)
        inner.before = margin[0] + ctx.before
        for i, li in enumerate((c for c in node.children if getattr(c, 'name', None) == 'li'), 1):
            li_style = li.computed
            li_size = _length(li_style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
            mark = f'{i}.' if node.name == 'ol' else '•'
            p = self.doc.add_paragraph()
            self._run(p, mark + '\t', li_style, rtl)
            self._inline(p, li, rtl)
            self._pformat(p, li_style, inner, margin=_box(li.own, 'margin', li_size), pad=_box(li.own, 'padding', li_size),
                          own=None)
            ppr = p._p.get_or_add_pPr()
            ind = ppr.find(qn('w:ind'))
            if ind is None:
                ind = el('w:ind')
                put(ppr, ind)
            ind.set(qn('w:hanging'), str(int(16 * 20)))
            ind.set(qn('w:left'), str(int((inner.start + 16) * 20)))
            ind.set(qn('w:right'), ind.get(qn('w:right')) or str(int(inner.end * 20)))
            inner.before = 0.0
        if self.doc.paragraphs:
            self.doc.paragraphs[-1].paragraph_format.space_after = Pt(margin[2])

    def _children(self, node, ctx):
        carry = ctx.before
        for child in node.children:
            if isinstance(child, NavigableString):
                text = str(child).strip()
                if text:
                    p = self.doc.add_paragraph()
                    self._run(p, re.sub(r'\s+', ' ', text), node.computed, ctx.rtl)
                    self._pformat(p, node.computed, ctx)
                continue
            if child.computed.get('display') == 'none' or child.name in ('script', 'style'):
                continue
            ctx.before = carry
            self._block(child, ctx)
            carry = 0.0

    def _block(self, node, ctx):
        style, own = node.computed, node.own
        size = _length(style.get('font-size', ''), DEFAULT_SIZE) or DEFAULT_SIZE
        display = (own.get('display') or '').split()[0] if own.get('display') else ''
        if node.name == 'table':
            return self._html_table(node, ctx)
        if node.name == 'img':
            p = self.doc.add_paragraph()
            self._picture(p, node)
            self._pformat(p, style, ctx)
            return
        if node.name == 'hr':
            p = self.doc.add_paragraph()
            self._paragraph_decor(p._p.get_or_add_pPr(), {'border-bottom': '1px solid #cccccc'}, size)
            return
        if node.name in ('ul', 'ol'):
            return self._list(node, ctx)
        if display in ('flex', 'inline-flex', 'grid', 'inline-grid') and self._has_block_or_many(node):
            return self._row(node, ctx)
        margin, pad = _box(own, 'margin', size), _box(own, 'padding', size)
        has_box = bool(_color(own.get('background-color') or own.get('background'))) or any(
            _border(own, s, size) for s in ('top', 'right', 'bottom', 'left'))
        if self._has_block_child(node) or any(getattr(c, 'name', None) == 'img' for c in node.children) and not self._has_inline_content(node):
            if has_box and node.name not in ('li',):
                return self._boxed(node, ctx)
            rtl = (style.get('direction') or ('rtl' if ctx.rtl else 'ltr')) == 'rtl'
            inner = ctx.inner(start=pad[1] + margin[1] if rtl else pad[3] + margin[3],
                              end=pad[3] + margin[3] if rtl else pad[1] + margin[1], before=ctx.before + margin[0] + pad[0])
            inner.rtl = rtl
            self._children(node, inner)
            if self.doc.paragraphs:
                last = self.doc.paragraphs[-1]
                last.paragraph_format.space_after = Pt((last.paragraph_format.space_after.pt if last.paragraph_format.space_after else 0) + margin[2] + pad[2])
            return
        if not self._has_inline_content(node):
            if margin[0] + margin[2] + pad[0] + pad[2] > 0:           # an empty spacer
                p = self.doc.add_paragraph()
                self._pformat(p, style, ctx, extra_before=0, extra_after=0, pad=pad, margin=margin)
            return
        if has_box and node.name not in ('li', 'span') and (
                _color(own.get('background-color') or own.get('background')) and (pad[0] or pad[2] or pad[1] or pad[3])):
            return self._boxed(node, ctx)
        self._paragraph(node, ctx)

    @staticmethod
    def _has_block_or_many(node):
        kids = [c for c in node.children if getattr(c, 'name', None) or (isinstance(c, NavigableString) and str(c).strip())]
        return len(kids) >= 2 or any(getattr(c, 'name', None) in BLOCKS for c in kids)

    # pages
    def add_page(self, page, index):
        soup = BeautifulSoup(f'<body>{page["html"]}</body>', 'html.parser')
        base = {'direction': page['dir']}
        _apply_styles(soup, page['css'])
        body = soup.body
        body.computed, body.own = dict(base), {}
        for tag in soup.find_all(True):
            if getattr(tag, 'computed', None) is None:
                tag.computed, tag.own = dict(base), {}
        # document background: the first fill found on the outermost wrapper chain
        if index == 0:
            node = body
            while node is not None and (fill := _color(node.own.get('background-color') or node.own.get('background'))) is None:
                kids = [c for c in node.children if getattr(c, 'name', None)]
                node = kids[0] if len(kids) == 1 else None
            if fill:
                self._background(fill)
        if index > 0:
            self._set_page(page)
        ctx = _Ctx(page['dir'] == 'rtl', self.width_pt)
        self.page = page
        self._children(body, ctx)

    def _background(self, fill):
        bg = el('w:background', **{'w:color': fill})
        self.doc.element.insert(0, bg)
        settings = self.doc.settings.element
        after = {qn(f'w:{n}') for n in ('writeProtection', 'view', 'zoom', 'removePersonalInformation', 'removeDateAndTime',
                                         'doNotDisplayPageBoundaries')}
        pos = 0
        for i, child in enumerate(settings):
            if child.tag in after:
                pos = i + 1
        settings.insert(pos, el('w:displayBackgroundShape'))


class _CellDoc:
    """The slice of the Document API the block writer uses, pointed at a table cell."""
    def __init__(self, cell):
        self.cell = cell

    def add_paragraph(self, *args, **kwargs):
        return self.cell.add_paragraph(*args, **kwargs)

    @property
    def paragraphs(self):
        return self.cell.paragraphs

    def add_table(self, rows, cols):
        return self.cell.add_table(rows, cols)

    @property
    def element(self):
        return self.cell._tc


def build(pages: list) -> bytes:
    """pages: [{'css', 'html', 'dir', 'lang', 'w_mm', 'h_mm', 'note'}] → .docx bytes."""
    writer = DesignDocx(pages[0])
    for i, page in enumerate(pages):
        writer.add_page(page, i)
    buf = io.BytesIO()
    writer.doc.save(buf)
    return buf.getvalue()
