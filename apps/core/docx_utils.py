"""
Small helpers for writing raw WordprocessingML with python-docx,
mainly what python-docx has no API for (right-to-left text, borders, shading).
"""

from docx.oxml import OxmlElement
from docx.oxml.ns import qn


# Child order required by the OOXML schema (Word rejects files that break it).
_ORDER = {
    'pPr':  'pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs '
            'suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd '
            'snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc textDirection textAlignment '
            'textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange',
    'rPr':  'rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid '
            'vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs '
            'em lang eastAsianLayout specVanish oMath',
    'tblPr': 'tblStyle tblpPr tblOverlap bidiVisual tblStyleRowBandSize tblStyleColBandSize tblW jc tblCellSpacing '
             'tblInd tblBorders shd tblLayout tblCellMar tblLook',
    'tcPr': 'cnfStyle tcW gridSpan hMerge vMerge tcBorders shd noWrap tcMar textDirection tcFitText vAlign hideMark',
    'sectPr': 'headerReference footerReference footnotePr endnotePr type pgSz pgMar paperSrc pgBorders lnNumType '
              'pgNumType cols formProt vAlign noEndnote titlePg textDirection bidi rtlGutter docGrid printerSettings',
}
_ORDER = {k: v.split() for k, v in _ORDER.items()}


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def put(parent, el):
    """Insert `el` into `parent` at its schema position."""
    order = _ORDER[_local(parent.tag)]
    rank = order.index(_local(el.tag))
    for i, child in enumerate(parent):
        name = _local(child.tag)
        if name in order and order.index(name) > rank:
            parent.insert(i, el)
            return el
    parent.append(el)
    return el


def el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(k), str(v))
    return e
