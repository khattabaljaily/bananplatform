"""
Word (.docx) output of structured text (see apps.core.textdoc): headings, lists
and tables, written right-to-left for Arabic.
"""

import io

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .docx_utils import el, put
from . import textdoc

INK   = RGBColor(0x1C, 0x17, 0x33)
TEXT  = RGBColor(0x2B, 0x28, 0x38)
MUTED = RGBColor(0x6B, 0x68, 0x80)
LINE_HEX, HEAD_FILL = 'D9D5E6', 'F3F1F8'
HEADING_SIZES = {1: 18, 2: 15, 3: 12.5}


class _Writer:
    def __init__(self, rtl):
        self.rtl = rtl
        self.doc = Document()
        normal = self.doc.styles['Normal']
        normal.font.name = 'Calibri'
        normal.font.size = Pt(11)
        normal.font.color.rgb = TEXT
        rpr = normal.element.get_or_add_rPr()
        rpr.get_or_add_rFonts().set(qn('w:cs'), 'Arial')
        put(rpr, el('w:szCs', **{'w:val': 22}))
        normal.paragraph_format.space_after = Pt(8)
        normal.paragraph_format.line_spacing = 1.3
        if rtl:
            put(normal.element.get_or_add_pPr(), el('w:bidi'))
            put(rpr, el('w:rtl'))
            put(rpr, el('w:lang', **{'w:bidi': 'ar-SA'}))
        for section in self.doc.sections:
            section.page_height, section.page_width = Cm(29.7), Cm(21)
            section.top_margin = section.bottom_margin = Cm(2.2)
            section.left_margin = section.right_margin = Cm(2.2)
            if rtl:
                put(section._sectPr, el('w:bidi'))
            self._page_numbers(section)

    def _para(self, style=None, after=None, before=None, keep_next=False, indent=None, hanging=None, justify=False):
        p = self.doc.add_paragraph(style=style)
        if self.rtl:
            put(p._p.get_or_add_pPr(), el('w:bidi'))
        pf = p.paragraph_format
        if after is not None:
            pf.space_after = Pt(after)
        if before is not None:
            pf.space_before = Pt(before)
        if keep_next:
            pf.keep_with_next = True
        # Start alignment stays unset: "left"/"right" mean different sides in right-to-left
        # paragraphs depending on the app, but no value is always the start edge.
        if justify:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if indent is not None:
            ind = el('w:ind', **{'w:left': int(indent * 567)})    # w:left is the start side
            if hanging:
                ind.set(qn('w:hanging'), str(int(hanging * 567)))
            put(p._p.get_or_add_pPr(), ind)
        return p

    def _run(self, p, text, size=None, bold=False, color=None):
        r = p.add_run(text)
        rpr = r._r.get_or_add_rPr()
        if size:
            r.font.size = Pt(size)
            put(rpr, el('w:szCs', **{'w:val': int(size * 2)}))
        if bold:
            r.font.bold = True
            put(rpr, el('w:bCs'))
        if color is not None:
            r.font.color.rgb = color
        if self.rtl:
            put(rpr, el('w:rtl'))
        return r

    def _page_numbers(self, section):
        p = section.footer.paragraphs[0]
        if self.rtl:
            put(p._p.get_or_add_pPr(), el('w:bidi'))
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for kind, text in (('begin', None), ('instr', ' PAGE '), ('separate', None), ('text', '1'), ('end', None)):
            r = self._run(p, '' if kind != 'text' else text, size=9, color=MUTED)
            if kind == 'instr':
                it = el('w:instrText')
                it.set(qn('xml:space'), 'preserve')
                it.text = text
                r._r.append(it)
            elif kind != 'text':
                r._r.append(el('w:fldChar', **{'w:fldCharType': kind}))

    # ── blocks ──
    def heading(self, b):
        p = self._para(style=f"Heading {b['level']}", before=14 if b['level'] == 1 else 10, after=4, keep_next=True)
        self._run(p, b['text'], size=HEADING_SIZES[b['level']], bold=True, color=INK)
        for r in p.runs:
            r.font.name = 'Calibri'

    def para(self, b):
        p = self._para(justify=True)
        for i, line in enumerate(b['lines']):
            if i:
                p.add_run().add_break()
            self._run(p, line)

    def item(self, b):
        p = self._para(after=3, indent=0.9, hanging=0.6)
        self._run(p, b['mark'] + '\t', bold=b['mark'] != '•', color=MUTED)
        self._run(p, b['text'])

    def table(self, b):
        rows = b['rows']
        t = self.doc.add_table(rows=len(rows), cols=len(rows[0]))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        tblPr = t._tbl.tblPr
        if self.rtl:
            put(tblPr, el('w:bidiVisual'))
        borders = el('w:tblBorders')
        for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            borders.append(el(f'w:{edge}', **{'w:val': 'single', 'w:sz': 4, 'w:space': 0, 'w:color': LINE_HEX}))
        put(tblPr, borders)
        mar = el('w:tblCellMar')
        for edge, v in (('top', 60), ('left', 110), ('bottom', 60), ('right', 110)):
            mar.append(el(f'w:{edge}', **{'w:w': v, 'w:type': 'dxa'}))
        put(tblPr, mar)
        for i, row in enumerate(rows):
            for cell, text in zip(t.rows[i].cells, row):
                p = cell.paragraphs[0]
                if self.rtl:
                    put(p._p.get_or_add_pPr(), el('w:bidi'))
                p.paragraph_format.space_after = Pt(0)
                self._run(p, text, size=10, bold=(i == 0))
                if i == 0:
                    put(cell._tc.get_or_add_tcPr(),
                        el('w:shd', **{'w:val': 'clear', 'w:color': 'auto', 'w:fill': HEAD_FILL}))
        self._para(after=4)   # breathing room; Word also needs a paragraph between adjacent tables

    def build(self, blocks):
        for b in blocks:
            getattr(self, b['kind'])(b)
        buf = io.BytesIO()
        self.doc.save(buf)
        return buf.getvalue()


def build_docx(text, rtl) -> bytes:
    return _Writer(rtl).build(textdoc.parse(text))
