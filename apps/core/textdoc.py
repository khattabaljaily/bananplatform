"""
Plain text with light structure, shared by the translator and OCR.

The text uses a light markup that the AI is asked to keep:

    # Heading          (##, ### for lower levels)
    - bullet item
    1. numbered item
    | cell | cell |    (one line per table row)

Blank lines separate paragraphs; single line breaks inside a paragraph are kept.
`parse()` turns that text into blocks for the web page, Word (textdoc_docx) and PDF
(core/textdoc/pdf.html) output. `extract_pdf()` reads a PDF's text layer into it.
"""

import re
import unicodedata

# ── Reading .pdf ──────────────────────────────────────────────────────────
_ARABIC = re.compile(r'[\u0600-\u06FF]')
_PERSIAN_TO_ARABIC = str.maketrans({'\u06CC': '\u064A', '\u06BE': '\u0647', '\u06A9': '\u0643'})


def _normalize(text):
    """Plain letters: PDFs often store Arabic as presentation forms (ﻋﻘد) with
    justification stretch marks (ـ), and Latin text with ligatures (ﬁ)."""
    text = unicodedata.normalize('NFKC', text).replace('\u0640', '')
    if _ARABIC.search(text):
        # Presentation forms normalise to the Persian yeh/heh/kaf; this app reads Arabic.
        text = text.translate(_PERSIAN_TO_ARABIC)
    return text


def _pdf_lines(page):
    """Visual lines of a page, top to bottom, with pieces on the same baseline joined in reading order."""
    pieces = []
    for block in page.get_text('dict')['blocks']:
        if block.get('type') != 0:            # image block
            continue
        for line in block['lines']:
            text = _normalize(''.join(span['text'] for span in line['spans'])).strip()
            if text:
                x0, y0, x1, y1 = line['bbox']
                pieces.append({'text': text, 'size': max(span['size'] for span in line['spans']),
                               'x0': x0, 'y0': y0, 'y1': y1})
    pieces.sort(key=lambda p: (round(p['y0']), p['x0']))

    rows = []
    for piece in pieces:
        row = rows[-1] if rows else None
        if row and abs(row[0]['y0'] - piece['y0']) < 2.5 and abs(row[0]['y1'] - piece['y1']) < 2.5:
            row.append(piece)
        else:
            rows.append([piece])

    lines = []
    for row in rows:
        rtl = sum(bool(_ARABIC.search(p['text'])) for p in row) * 2 > len(row)
        row.sort(key=lambda p: -p['x0'] if rtl else p['x0'])
        lines.append({'text': ' '.join(p['text'] for p in row),
                      'size': max(p['size'] for p in row),
                      'y0': min(p['y0'] for p in row), 'y1': max(p['y1'] for p in row),
                      'page_h': page.rect.height})
    return lines


def _repeated_margins(pages):
    """Header/footer lines that repeat on most pages (ignoring page numbers)."""
    if len(pages) < 2:
        return set()
    seen = {}
    for lines in pages:
        keys = set()
        for l in lines:
            if l['y0'] < l['page_h'] * 0.1 or l['y1'] > l['page_h'] * 0.9:
                keys.add(re.sub(r'\d+', '#', l['text']))
        for k in keys:
            seen[k] = seen.get(k, 0) + 1
    return {k for k, n in seen.items() if n >= max(2, len(pages) // 2)}


_LIST_START = re.compile(r'^(?:[-•●▪*]|\d{1,3}(?:\.\d{1,3})*[.)]?|\(?[a-z]\))\s', re.I)


def extract_pdf(file_obj) -> str:
    """Paragraphs rebuilt from line spacing: the PDF's hard line wraps are joined back up."""
    import fitz  # PyMuPDF
    pdf = fitz.open(stream=file_obj.read(), filetype='pdf')
    pages = [_pdf_lines(page) for page in pdf]
    repeated = _repeated_margins(pages)
    paragraphs = []
    for lines in pages:
        current, prev = '', None
        for line in lines:
            text = line['text']
            if re.sub(r'\d+', '#', text) in repeated:
                continue
            if re.fullmatch(r'\d{1,4}(?:\s*/\s*\d{1,4})?', text):      # bare page number
                continue
            new_para = (
                prev is None
                or line['y0'] - prev['y1'] > 0.45 * (prev['y1'] - prev['y0'])   # vertical gap
                or abs(line['size'] - prev['size']) > 0.8                         # font size change
                or _LIST_START.match(text)
            )
            if new_para:
                if current:
                    paragraphs.append(current)
                current = text
            elif current.endswith('-') and not current.endswith(' -'):
                current = current[:-1] + text                # re-join a hyphenated word
            else:
                current += ' ' + text
            prev = line
        if current:
            paragraphs.append(current)
    return '\n\n'.join(paragraphs)


# ── Parsing ───────────────────────────────────────────────
_H_RE      = re.compile(r'^(#{1,6})\s+(.+)$')
_BULLET_RE = re.compile(r'^[-•●▪*]\s+(.+)$')
_NUM_RE    = re.compile(r'^(\d{1,3})[.)]\s+(.+)$')
_ROW_RE    = re.compile(r'^\|(.*)\|$')
_SEP_RE    = re.compile(r'^\|?[\s:|-]+\|?$')
_MD_BOLD   = re.compile(r'\*\*(.+?)\*\*')


def _clean(text):
    return _MD_BOLD.sub(r'\1', text).strip()


def parse(text):
    """
    Blocks: {'kind': 'heading', 'level', 'text'} | {'kind': 'para', 'lines'}
            | {'kind': 'item', 'mark', 'text'} | {'kind': 'table', 'rows'}
    """
    blocks, para, table = [], [], []

    def flush():
        if para:
            blocks.append({'kind': 'para', 'lines': list(para)})
            para.clear()
        if table:
            width = max(len(r) for r in table)
            blocks.append({'kind': 'table', 'rows': [r + [''] * (width - len(r)) for r in table]})
            table.clear()

    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        row = _ROW_RE.match(line)
        if row:
            if para:
                flush()
            if not _SEP_RE.match(line):
                table.append([_clean(c) for c in row.group(1).split('|')])
            continue
        if table:
            flush()
        m = _H_RE.match(line)
        if m:
            flush()
            blocks.append({'kind': 'heading', 'level': min(len(m.group(1)), 3), 'text': _clean(m.group(2))})
            continue
        m = _BULLET_RE.match(line)
        if m:
            flush()
            blocks.append({'kind': 'item', 'mark': '•', 'text': _clean(m.group(1))})
            continue
        m = _NUM_RE.match(line)
        if m:
            flush()
            blocks.append({'kind': 'item', 'mark': m.group(1) + '.', 'text': _clean(m.group(2))})
            continue
        para.append(_clean(line))
    flush()
    return blocks


def plain_text(blocks):
    """Readable text without markup, for copying and the .txt download."""
    out = []
    for b in blocks:
        if b['kind'] == 'heading':
            out.append(b['text'])
        elif b['kind'] == 'para':
            out.append('\n'.join(b['lines']))
        elif b['kind'] == 'item':
            out.append(f"{b['mark']} {b['text']}")
        elif b['kind'] == 'table':
            out.append('\n'.join('\t'.join(r) for r in b['rows']))
    # Keep list items together, blank lines between everything else.
    text = ''
    for i, chunk in enumerate(out):
        if i:
            together = blocks[i]['kind'] == 'item' and blocks[i - 1]['kind'] == 'item'
            text += '\n' if together else '\n\n'
        text += chunk
    return text


def is_rtl(text):
    """True when most letters are Arabic."""
    arabic = len(_ARABIC.findall(text or ''))
    latin = len(re.findall(r'[A-Za-z]', text or ''))
    return arabic > latin
