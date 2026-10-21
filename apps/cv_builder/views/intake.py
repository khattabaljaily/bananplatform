"""Smart start: upload documents (or paste text) → read → merge → review → create the resume."""
import json
import logging
import uuid

from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from .. import services
from ..coach.gaps import analyze as analyze_gaps
from ..intake import apply as intake_apply
from ..intake import vision, voice
from ..intake import extract
from ..intake.extract import MAX_TEXT_CHARS, extract_text, validate_upload
from ..intake.merge import merge_documents
from ..intake.passport import age_from, looks_like_passport, parse_mrz
from ..models import Resume, SourceDocument
from .ai import ai_endpoint
from apps.credits.utils import get_service_cost
from .helpers import _refund_credits, _topup_credits

logger = logging.getLogger(__name__)

MAX_DOCS_PER_BATCH = 8
SECTION_KEYS = ('experiences', 'educations', 'certifications', 'skills', 'languages', 'projects')


def _batch_or_none(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _summary(doc: SourceDocument) -> dict:
    data = doc.extracted_data or {}
    counts = {k: len(data.get(k) or []) for k in SECTION_KEYS}
    return {
        'id': doc.pk, 'name': doc.original_name, 'type': doc.doc_type,
        'type_label': str(doc.get_doc_type_display()),
        'counts': {k: v for k, v in counts.items() if v},
        'identity': (data.get('identity') or {}).get('full_name', '') if doc.doc_type == SourceDocument.TYPE_PASSPORT else '',
    }


@login_required
def start(request):
    return render(request, 'cv_builder/start.html', {
        'batch': uuid.uuid4(),
        'max_docs': MAX_DOCS_PER_BATCH,
        'vision_enabled': vision.is_enabled(),
        'costs': {k: get_service_cost(k) for k in ('intake_doc', 'intake_vision', 'intake_voice')},
        'voice_enabled': voice.is_enabled(),
        'voice_max_seconds': 180,
        'voice_max_clock': '3:00',
    })


def _upload_service_key(request) -> str:
    """Photos are read with AI vision (pricier than text), so the price depends on the file type."""
    f = request.FILES.get('file')
    if f and extract.kind_of(f.name) == 'image' and vision.is_enabled():
        return 'intake_vision'
    return 'intake_doc'


def _failed(request, batch, name, mime, size, message, reason) -> JsonResponse:
    """Report an unreadable document and keep a record (no file, no text) so the failure rate is measurable."""
    logger.warning('intake read failure user=%s file=%s reason=%s', request.user.pk, name, reason)
    SourceDocument.objects.create(
        user=request.user, batch=batch, original_name=name[:255], mime_type=mime, size=size,
        status=SourceDocument.STATUS_FAILED, error=str(reason)[:255],
    )
    return JsonResponse({'ok': False, 'error': message})


def _save_identity(request, batch, name, mime, size, identity, free) -> JsonResponse:
    """An identity document (passport, ID, residence permit): only the general personal details are kept, never the file."""
    identity = services.sanitize_identity(identity)
    if not (identity.get('full_name') or identity.get('birth_date')):
        return _failed(request, batch, name, mime, size,
                       _('This identity document could not be read. Upload a clearer photo of the photo page, or enter the details manually.'),
                       'identity document unreadable')
    age = age_from(identity.get('birth_date', ''))
    if age is not None:
        identity['age'] = age
    doc = SourceDocument.objects.create(
        user=request.user, batch=batch, original_name=name, mime_type=mime,
        size=size, doc_type=SourceDocument.TYPE_PASSPORT,
        status=SourceDocument.STATUS_EXTRACTED, extracted_data={'identity': identity},
    )
    return JsonResponse({'ok': True, 'doc': _summary(doc), 'free': free})


def _local_identity(request, batch, text, name, mime, size) -> JsonResponse | None:
    """
    Free path: parse the MRZ of a passport on this server (no AI, nothing charged). Returns None when the MRZ
    cannot be read, so the document goes to AI reading instead.
    """
    mrz = parse_mrz(text, lenient=True)
    if not mrz:
        return None
    _refund_credits(request, 'intake_doc')
    identity = {k: v for k, v in {
        'full_name': mrz['full_name'], 'nationality': mrz['nationality'],
        'birth_date': mrz['birth_date'], 'gender': mrz['gender'],
    }.items() if v}
    return _save_identity(request, batch, name, mime, size, identity, free=True)


def _save_document(request, batch, name, mime, size, raw, doc_type, data, text='') -> JsonResponse:
    doc = SourceDocument(
        user=request.user, batch=batch, original_name=name, mime_type=mime, size=size,
        doc_type=doc_type, status=SourceDocument.STATUS_EXTRACTED, extracted_text=text, extracted_data=data,
    )
    if raw is not None:
        doc.file.save(name, ContentFile(raw), save=False)
    doc.save()
    return JsonResponse({'ok': True, 'doc': _summary(doc)})


@ai_endpoint(_upload_service_key)
def intake_upload(request):
    """
    One file (or pasted text) per request so the page can show progress per document.

    Paths: text (DOCX, PDF with a text layer, pasted text) → DeepSeek; photo / scanned PDF → DeepSeek vision
    (priced as `intake_vision`); passports/IDs → free local MRZ parse first, else the AI reads the general personal details. Without a vision key, photos fall back to local OCR
    behind a confidence gate (poor OCR is refused, not charged).
    """
    batch = _batch_or_none(request.POST.get('batch'))
    if not batch:
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    if request.POST.get('consent') != '1':
        return JsonResponse({'ok': False, 'error': _('Please accept the privacy notice first.')}, status=400)
    if SourceDocument.objects.filter(user=request.user, batch=batch).exclude(status=SourceDocument.STATUS_FAILED).count() >= MAX_DOCS_PER_BATCH:
        return JsonResponse({'ok': False, 'error': _('Maximum %(n)s files per resume.') % {'n': MAX_DOCS_PER_BATCH}}, status=400)

    upload = request.FILES.get('file')
    pasted = (request.POST.get('text') or '').strip()
    raw = None
    images = None            # set when the document has to be read as pictures
    if upload:
        err = validate_upload(upload.name, upload.size)
        if err:
            return JsonResponse({'ok': False, 'error': _(err)}, status=400)
        name, mime, raw = upload.name[:255], upload.content_type or '', upload.read()
        kind = extract.kind_of(name)
        if kind == 'pdf' and len(extract.pdf_text_layer(raw)) >= extract.MIN_TEXT_LAYER_CHARS:
            kind = 'pdf-text'
        if kind in ('image', 'pdf'):
            try:
                images = vision.prepare_images(name, raw)
            except ValueError as exc:
                return _failed(request, batch, name, mime, len(raw), _('Could not open this file. Make sure it is a valid image or PDF.'), exc)
            text = ''
        else:
            res = extract_text(name, raw)
            if not res['ok']:
                return _failed(request, batch, name, mime, len(raw), _(res['error']), res['error'])
            text = res['text']
    elif pasted:
        name, mime, text = _('Pasted text'), 'text/plain', pasted[:MAX_TEXT_CHARS]
    else:
        return JsonResponse({'ok': False, 'error': _('Choose a file or paste some text.')}, status=400)

    size = len(raw) if raw is not None else len(text)

    if images is None:                                       # ── text path ──
        if looks_like_passport(text) and (local := _local_identity(request, batch, text, name, mime, size)):
            return local
        result = services.extract_document(text, name)
        if not result['ok']:
            return JsonResponse({'ok': False, 'error': result.get('error') or _('Could not read this document.')})
        if result['doc_type'] == 'passport':
            return _save_identity(request, batch, name, mime, size, result['data'].get('identity') or {}, free=False)
        return _save_document(request, batch, name, mime, size, raw, result['doc_type'], result['data'], text)

    # ── picture path: screen for passports locally, then read with AI vision ──
    screen = '\n'.join(extract.ocr_quick(img) for img in images)        # every page, not only the first
    screen += '\n' + extract.mrz_text(name, raw)                        # high-resolution pass over the MRZ area
    if looks_like_passport(screen, from_image=True) and (local := _local_identity(request, batch, screen, name, mime, size)):
        return local

    if vision.is_enabled():
        if (low := _topup_credits(request, 'intake_vision')):   # scanned PDF was charged as a text document
            return low
        result = vision.read_document(images, name)
        if not result['ok']:
            return _failed(request, batch, name, mime, size, _(result['error']), result['error'])
        if result['doc_type'] == 'passport':                  # identity document: keep the personal details, not the file
            return _save_identity(request, batch, name, mime, size, result['data'].get('identity') or {}, free=False)
        return _save_document(request, batch, name, mime, size, raw, result['doc_type'], result['data'])

    # no vision key: local OCR, but only when it is trustworthy
    text, confidence, words = extract.ocr_with_confidence(images)
    if confidence < extract.MIN_OCR_CONFIDENCE or words < extract.MIN_OCR_WORDS:
        return _failed(request, batch, name, mime, size, _(
            'This photo or scan cannot be read reliably without AI reading, which is not enabled yet. '
            'Upload a PDF or Word file, or paste the text.'), f'ocr confidence {confidence:.0f}, words {words}')
    result = services.extract_document(text, name)
    if not result['ok']:
        return JsonResponse({'ok': False, 'error': result.get('error') or _('Could not read this document.')})
    return _save_document(request, batch, name, mime, size, raw, result['doc_type'], result['data'], text)


@ai_endpoint('intake_voice')
def intake_voice(request):
    """A recorded voice note → transcript → the same extraction as any document. Audio is never stored."""
    if not voice.is_enabled():
        return JsonResponse({'ok': False, 'error': _('Voice input is not available right now.')}, status=503)
    batch = _batch_or_none(request.POST.get('batch'))
    if not batch:
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    if request.POST.get('consent') != '1':
        return JsonResponse({'ok': False, 'error': _('Please accept the privacy notice first.')}, status=400)
    if SourceDocument.objects.filter(user=request.user, batch=batch).exclude(status=SourceDocument.STATUS_FAILED).count() >= MAX_DOCS_PER_BATCH:
        return JsonResponse({'ok': False, 'error': _('Maximum %(n)s files per resume.') % {'n': MAX_DOCS_PER_BATCH}}, status=400)
    audio = request.FILES.get('audio')
    if not audio:
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    err = voice.validate_upload(audio.name, audio.size)
    if err:
        return JsonResponse({'ok': False, 'error': _(err)}, status=400)

    stt = voice.transcribe(audio.read(), audio.name[:100], request.POST.get('lang', ''))
    if not stt['ok']:
        return JsonResponse({'ok': False, 'error': _(stt['error'])})
    if len(stt['text']) < voice.MIN_TEXT_CHARS:
        return JsonResponse({'ok': False, 'error': _('We could not hear enough. Please speak a little longer and closer to the microphone.')})

    result = services.extract_document(stt['text'], 'voice-note', source='voice')
    if not result['ok']:
        return JsonResponse({'ok': False, 'error': result.get('error') or _('Could not read this document.')})
    doc = SourceDocument.objects.create(
        user=request.user, batch=batch, original_name=_('Voice note'), mime_type=audio.content_type or '',
        size=audio.size, doc_type=SourceDocument.TYPE_VOICE, status=SourceDocument.STATUS_EXTRACTED,
        extracted_text=stt['text'], extracted_data=result['data'],
    )
    summary = _summary(doc)
    summary['transcript'] = stt['text'][:600]
    return JsonResponse({'ok': True, 'doc': summary})


@login_required
@require_POST
def intake_remove(request, pk):
    doc = SourceDocument.objects.filter(pk=pk, user=request.user, resume__isnull=True).first()
    if not doc:
        return JsonResponse({'ok': False, 'error': _('Not found.')}, status=404)
    doc.purge_file()
    doc.delete()
    return JsonResponse({'ok': True})


def _guess_language(merged: dict) -> str:
    sample = ' '.join([
        (merged['personal'].get('full_name') or ''), (merged['personal'].get('summary') or ''),
        ' '.join((e.get('description') or '') for e in merged['experiences']),
    ])
    arabic = sum(1 for ch in sample if '؀' <= ch <= 'ۿ')
    return Resume.LANG_AR if arabic > len(sample) * 0.3 and arabic > 10 else Resume.LANG_EN


@login_required
def intake_review(request, batch):
    docs = list(SourceDocument.objects.filter(user=request.user, batch=batch, resume__isnull=True).exclude(status=SourceDocument.STATUS_FAILED))
    if not docs:
        return redirect('cv_builder:start')
    merged = merge_documents([{'id': d.pk, 'doc_type': d.doc_type, 'data': d.extracted_data} for d in docs])
    return render(request, 'cv_builder/intake_review.html', {
        'batch': batch,
        'merged': merged,
        'docs': {d.pk: {'name': d.original_name, 'type': str(d.get_doc_type_display())} for d in docs},
        'language': _guess_language(merged),
        'create_url': reverse('cv_builder:intake_create', args=[batch]),
    })


@login_required
@require_POST
def intake_create(request, batch):
    try:
        body = json.loads(request.body)
        data = body['data']
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'ok': False, 'error': _('Invalid request.')}, status=400)
    if not SourceDocument.objects.filter(user=request.user, batch=batch).exists():
        return JsonResponse({'ok': False, 'error': _('Not found.')}, status=404)
    errors = intake_apply.validate(data)
    if errors:
        return JsonResponse({'ok': False, 'error': _('Please complete the highlighted fields.'), 'errors': errors}, status=422)
    resume = intake_apply.build_resume(request.user, data, body.get('language', 'en'))
    has_gaps = any(g['type'] != 'contact' for g in analyze_gaps(resume))
    next_view = 'cv_builder:coach' if has_gaps else 'cv_builder:preview_resume'
    return JsonResponse({
        'ok': True, 'message': _('Your resume is ready.'),
        'data': {'url': reverse(next_view, args=[resume.pk])},
    })
