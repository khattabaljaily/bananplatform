"""
Word (.docx) export of a contract, laid out like the PDF.
Arabic contracts are written as true right-to-left documents (bidi paragraphs,
RTL runs and tables) so they stay correct when edited in Word.
"""

import io

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from apps.core.docx_utils import el as _el, put as _put

from . import document

ACCENT = RGBColor(0x6C, 0x3F, 0xC5)
INK    = RGBColor(0x1C, 0x17, 0x33)
TEXT   = RGBColor(0x2B, 0x28, 0x38)
MUTED  = RGBColor(0x6B, 0x68, 0x80)
SOFT_FILL = 'F6F4FB'
LINE_HEX  = 'E4E1EE'

LATIN_FONT = 'Calibri'
ARABIC_FONT = 'Arial'


class _Writer:
    def __init__(self, doc_data):
        self.d = doc_data
        self.rtl = doc_data['rtl']
        self.doc = Document()
        self._setup()

    # ── setup ──
    def _setup(self):
        normal = self.doc.styles['Normal']
        normal.font.name = LATIN_FONT
        normal.font.size = Pt(10.5)
        normal.font.color.rgb = TEXT
        rfonts = normal.element.get_or_add_rPr().get_or_add_rFonts()
        rfonts.set(qn('w:cs'), ARABIC_FONT)
        _put(normal.element.get_or_add_rPr(), _el('w:szCs', **{'w:val': 21}))
        if self.rtl:
            # Arabic by default, so new lines typed in Word are right-to-left too.
            _put(normal.element.get_or_add_pPr(), _el('w:bidi'))
            _put(normal.element.get_or_add_rPr(), _el('w:rtl'))
            _put(normal.element.get_or_add_rPr(), _el('w:lang', **{'w:bidi': 'ar-SA'}))
        pf = normal.paragraph_format
        pf.space_after = Pt(5)
        pf.line_spacing = 1.25

        for section in self.doc.sections:
            section.page_height, section.page_width = Cm(29.7), Cm(21)
            section.top_margin = Cm(1.8)
            section.bottom_margin = Cm(2)
            section.left_margin = section.right_margin = Cm(1.9)
            if self.rtl:
                _put(section._sectPr, _el('w:bidi'))
            self._footer(section)

    # ── low-level helpers ──
    def para(self, align=None, before=0, after=5, keep_next=False, indent=None, hanging=None):
        p = self.doc.add_paragraph()
        self._format_para(p, align, before, after, keep_next, indent, hanging)
        return p

    def _format_para(self, p, align=None, before=0, after=5, keep_next=False, indent=None, hanging=None):
        pf = p.paragraph_format
        pf.space_before = Pt(before)
        pf.space_after = Pt(after)
        if keep_next:
            pf.keep_with_next = True
        if self.rtl:
            _put(p._p.get_or_add_pPr(), _el('w:bidi'))
        # Start alignment is left unset: "left"/"right" in a right-to-left paragraph
        # mean different sides in different apps, but no value is always the start edge.
        if align == 'center':
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif align == 'justify':
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if indent is not None:
            # In a bidi paragraph Word reads w:left as the leading (right) edge.
            ind = _el('w:ind', **{'w:left': int(indent * 567)})
            if hanging:
                ind.set(qn('w:hanging'), str(int(hanging * 567)))
            _put(p._p.get_or_add_pPr(), ind)

    def run(self, p, text, size=10.5, bold=False, color=TEXT, italic=False, caps=False):
        r = p.add_run(text)
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.italic = italic
        r.font.color.rgb = color
        r.font.all_caps = caps
        rpr = r._r.get_or_add_rPr()
        _put(rpr, _el('w:szCs', **{'w:val': int(size * 2)}))
        if bold:
            _put(rpr, _el('w:bCs'))
        if self.rtl:
            _put(rpr, _el('w:rtl'))
        return r

    def _rule(self, p, color='6C3FC5', size=12, space=6):
        pbdr = _el('w:pBdr')
        pbdr.append(_el('w:bottom', **{'w:val': 'single', 'w:sz': size, 'w:space': space, 'w:color': color}))
        _put(p._p.get_or_add_pPr(), pbdr)

    def _table(self, rows, cols):
        t = self.doc.add_table(rows=rows, cols=cols)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        tblPr = t._tbl.tblPr
        if self.rtl:
            _put(tblPr, _el('w:bidiVisual'))
        borders = _el('w:tblBorders')
        for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            borders.append(_el(f'w:{edge}', **{'w:val': 'single', 'w:sz': 4, 'w:space': 0, 'w:color': LINE_HEX}))
        _put(tblPr, borders)
        mar = _el('w:tblCellMar')
        for edge, v in (('top', 90), ('left', 160), ('bottom', 90), ('right', 160)):
            mar.append(_el(f'w:{edge}', **{'w:w': v, 'w:type': 'dxa'}))
        _put(tblPr, mar)
        width = (21 - 3.8) / cols
        for row in t.rows:
            for cell in row.cells:
                cell.width = Cm(width)
        return t

    def _cell_para(self, cell, first=False, after=1):
        p = cell.paragraphs[0] if first else cell.add_paragraph()
        self._format_para(p, after=after)
        return p

    def _shade(self, cell, fill=SOFT_FILL):
        _put(cell._tc.get_or_add_tcPr(), _el('w:shd', **{'w:val': 'clear', 'w:color': 'auto', 'w:fill': fill}))

    def _field(self, p, instr, size=8):
        r = self.run(p, '', size=size, color=MUTED)
        r._r.append(_el('w:fldChar', **{'w:fldCharType': 'begin'}))
        r2 = self.run(p, '', size=size, color=MUTED)
        it = _el('w:instrText')
        it.set(qn('xml:space'), 'preserve')
        it.text = f' {instr} '
        r2._r.append(it)
        r3 = self.run(p, '', size=size, color=MUTED)
        r3._r.append(_el('w:fldChar', **{'w:fldCharType': 'separate'}))
        self.run(p, '1', size=size, color=MUTED)
        r4 = self.run(p, '', size=size, color=MUTED)
        r4._r.append(_el('w:fldChar', **{'w:fldCharType': 'end'}))

    def _footer(self, section):
        L = self.d['L']
        p = section.footer.paragraphs[0]
        self._format_para(p, align='center', after=0)
        self.run(p, f"{L['reference']} {self.d['reference']}   ·   {L['page']} ", size=8, color=MUTED)
        self._field(p, 'PAGE')
        self.run(p, f" {L['of']} ", size=8, color=MUTED)
        self._field(p, 'NUMPAGES')
        p2 = section.footer.add_paragraph()
        self._format_para(p2, align='center', after=0)
        a, b = ('أ', 'ب') if self.rtl else ('A', 'B')
        self.run(p2, f"{L['initials']}:  {a} ________     {b} ________", size=8, color=MUTED)

    # ── sections ──
    def section_title(self, text):
        p = self.para(before=14, after=6, keep_next=True)
        self._rule(p, color=LINE_HEX, size=6, space=3)
        self.run(p, text, size=11.5, bold=True, color=INK)

    def header(self):
        d = self.d
        p = self.para(after=0)
        self.run(p, d['type_name'], size=9.5, bold=True, color=ACCENT, caps=not self.rtl)
        p = self.para(after=4)
        self.run(p, d['title'], size=20, bold=True, color=INK)
        p = self.para(after=10)
        self._rule(p)
        L = d['L']
        self.run(p, f"{L['reference']}: ", size=9, color=MUTED)
        self.run(p, d['reference'], size=9, bold=True, color=INK)
        self.run(p, '      ')
        self.run(p, f"{L['date']}: ", size=9, color=MUTED)
        self.run(p, d['date'], size=9, bold=True, color=INK)

    def _party_label(self, p, party):
        label = party['label'] + (f" · {party['role']}" if party['role'] else '')
        self.run(p, label, size=8.5, bold=True, color=ACCENT, caps=not self.rtl)

    def parties(self):
        L = self.d['L']
        self.section_title(L['parties'])
        t = self._table(1, 2)
        for cell, party in zip(t.rows[0].cells, self.d['parties']):
            self._shade(cell)
            self._party_label(self._cell_para(cell, first=True, after=0), party)
            self.run(self._cell_para(cell, after=2), party['name'] or '—', size=12, bold=True, color=INK)
            for key in ('id', 'address'):
                if party[key]:
                    p = self._cell_para(cell, after=0)
                    self.run(p, f"{L[key]}: ", size=9, color=MUTED)
                    self.run(p, party[key], size=9)

    def key_terms(self):
        terms = self.d['key_terms']
        if not terms:
            return
        self.section_title(self.d['L']['key_terms'])
        cols = 3
        rows = (len(terms) + cols - 1) // cols
        t = self._table(rows, cols)
        for i, (label, value) in enumerate(terms):
            cell = t.rows[i // cols].cells[i % cols]
            self.run(self._cell_para(cell, first=True, after=0), label, size=8, color=MUTED)
            self.run(self._cell_para(cell, after=0), value, size=10, bold=True, color=INK)

    def block(self, b):
        if b['kind'] == 'clause':
            p = self.para(align='justify', after=4, indent=0.9, hanging=0.9)
            self.run(p, b['num'] + '\t', bold=True, color=ACCENT)
            self.run(p, b['text'])
        elif b['kind'] == 'item':
            p = self.para(align='justify', after=3, indent=1.7, hanging=0.8)
            self.run(p, b['num'] + '\t', color=MUTED, bold=True)
            self.run(p, b['text'])
        elif b['kind'] == 'field':
            p = self.para(align='justify')
            self.run(p, b['label'] + ': ', bold=True, color=INK)
            self.run(p, b['text'])
        else:
            p = self.para(align='justify')
            self.run(p, b['text'])

    def body(self):
        self.section_title(self.d['L']['terms'])
        for b in self.d['intro']:
            self.block(b)
        for art in self.d['articles']:
            p = self.para(before=10, after=3, keep_next=True)
            if art['title']:
                self.run(p, art['label'], size=8.5, bold=True, color=ACCENT, caps=not self.rtl)
                p.add_run().add_break(WD_BREAK.LINE)
                self.run(p, art['title'], size=11.5, bold=True, color=INK)
            else:
                self.run(p, art['label'], size=11.5, bold=True, color=INK)
            for b in art['blocks']:
                self.block(b)

    def signatures(self):
        L = self.d['L']
        for line in self.d['closing']:
            p = self.para(before=12, align='justify', keep_next=True)
            self.run(p, line, color=MUTED, italic=not self.rtl)
        self.section_title(L['signatures'])
        t = self._table(1, 2)
        t.rows[0]._tr.get_or_add_trPr().append(_el('w:cantSplit'))
        for cell, party in zip(t.rows[0].cells, self.d['parties']):
            self._party_label(self._cell_para(cell, first=True, after=0), party)
            self.run(self._cell_para(cell, after=14), party['name'] or '—', size=12, bold=True, color=INK)
            for key in ('signature', 'sign_date'):
                p = self._cell_para(cell, after=12)
                self.run(p, f"{L[key]}:  ", size=9, color=MUTED)
                self.run(p, '_' * 26, size=9, color=MUTED)

    def build(self):
        self.header()
        self.parties()
        self.key_terms()
        self.body()
        self.signatures()
        self.doc.core_properties.title = self.d['title']
        buf = io.BytesIO()
        self.doc.save(buf)
        return buf.getvalue()


def build_docx(contract) -> bytes:
    return _Writer(document.build(contract)).build()
