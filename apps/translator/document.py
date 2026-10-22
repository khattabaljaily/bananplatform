"""
Reads uploaded .docx files into the light markup described in apps.core.textdoc,
so headings, lists and tables survive translation.
"""

import re

# ── Reading .docx ─────────────────────────────────────────────────────────
_HEADING_STYLE = re.compile(r'^(?:heading|عنوان)\s*(\d)', re.I)


def _numbering_formats(doc):
    """{(numId, ilvl): numFmt} so list paragraphs know if they are bullets or numbers."""
    try:
        numbering = doc.part.numbering_part.element
    except Exception:
        return {}
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    abstract = {}
    for an in numbering.findall('w:abstractNum', ns):
        aid = an.get('{%s}abstractNumId' % ns['w'])
        for lvl in an.findall('w:lvl', ns):
            fmt = lvl.find('w:numFmt', ns)
            abstract[(aid, lvl.get('{%s}ilvl' % ns['w']))] = fmt.get('{%s}val' % ns['w']) if fmt is not None else 'decimal'
    formats = {}
    for num in numbering.findall('w:num', ns):
        nid = num.get('{%s}numId' % ns['w'])
        aid_el = num.find('w:abstractNumId', ns)
        if aid_el is None:
            continue
        aid = aid_el.get('{%s}val' % ns['w'])
        for (a, ilvl), fmt in abstract.items():
            if a == aid:
                formats[(nid, ilvl)] = fmt
    return formats


def _num_pr(p):
    """List numbering of a paragraph, set on the paragraph itself or inherited from its style."""
    pPr = p._p.pPr
    if pPr is not None and pPr.numPr is not None:
        return pPr.numPr
    style = p.style
    while style is not None:
        spPr = style.element.pPr
        if spPr is not None and spPr.numPr is not None:
            return spPr.numPr
        style = style.base_style
    return None


def _paragraph_markup(p, formats, counters):
    text = ' '.join(p.text.split())
    if not text:
        return None
    style = (p.style.name if p.style is not None else '') or ''
    if style.lower() == 'title':
        return f'# {text}'
    m = _HEADING_STYLE.match(style)
    if m:
        return '#' * min(int(m.group(1)), 3) + ' ' + text

    numPr = _num_pr(p)
    if numPr is not None and numPr.numId is not None:
        nid = str(numPr.numId.val)
        ilvl = str(numPr.ilvl.val) if numPr.ilvl is not None else '0'
        if formats.get((nid, ilvl), 'bullet') == 'bullet':
            return f'- {text}'
        counters[(nid, ilvl)] = counters.get((nid, ilvl), 0) + 1
        return f'{counters[(nid, ilvl)]}. {text}'
    if style.lower().startswith('list bullet'):
        return f'- {text}'
    if style.lower().startswith('list number'):
        counters[style] = counters.get(style, 0) + 1
        return f'{counters[style]}. {text}'

    # A short paragraph that is entirely bold reads as a heading.
    runs = [r for r in p.runs if r.text.strip()]
    if runs and len(text) < 120 and all(r.bold for r in runs) and not text.endswith(('.', ':', '،')):
        return f'### {text}'
    return text


def _table_markup(table):
    rows = []
    for row in table.rows:
        cells, last = [], None
        for cell in row.cells:
            if cell._tc is last:          # merged cells repeat; keep one
                continue
            last = cell._tc
            cells.append(' '.join(cell.text.split()).replace('|', '/'))
        if any(cells):
            rows.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(rows)


def extract_docx(file_obj) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(file_obj)
    formats, counters = _numbering_formats(doc), {}
    parts = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit('}', 1)[-1]
        if tag == 'p':
            markup = _paragraph_markup(Paragraph(child, doc), formats, counters)
        elif tag == 'tbl':
            markup = _table_markup(Table(child, doc))
        else:
            continue
        if markup:
            parts.append(markup)
    return '\n\n'.join(parts)
