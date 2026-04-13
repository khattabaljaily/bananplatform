import logging
import io
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import get_language, gettext as _
from django.views.decorators.http import require_POST
from docx import Document
from docx.shared import Cm, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from weasyprint import HTML

from . import services
from .forms import ContractCreateForm, ContractPartiesForm, DETAILS_FORM_MAP
from .models import Contract

logger = logging.getLogger(__name__)


def _deduct_credits(request):
    """Check & deduct credits for contract generation. Returns None on success, 402 JsonResponse on failure."""
    try:
        from apps.credits.utils import check_and_deduct
        r = check_and_deduct(request.user, 'generate_contract')
        if not r['ok']:
            return JsonResponse({
                'ok': False,
                'error_code': 'insufficient_credits',
                'cost': r['cost'],
                'balance': r['balance'],
            }, status=402)
        return None
    except Exception:
        return None


# ─────────────────────────────────────────────────────
#  Dashboard
# ─────────────────────────────────────────────────────
@login_required
def dashboard(request):
    contracts = Contract.objects.filter(user=request.user)
    return render(request, 'contracts/dashboard.html', {'contracts': contracts})


# ─────────────────────────────────────────────────────
#  Create
# ─────────────────────────────────────────────────────
@login_required
def create_contract(request):
    current_lang = (get_language() or '').lower()
    selected_language = Contract.LANG_AR if current_lang.startswith('ar') else Contract.LANG_EN

    if request.method == 'POST':
        post_data = request.POST.copy()
        post_data['language'] = selected_language
        form = ContractCreateForm(post_data)
        if form.is_valid():
            contract = form.save(commit=False)
            contract.user = request.user
            contract.language = selected_language
            contract.save()
            return redirect('contracts:edit', pk=contract.pk)
    else:
        form = ContractCreateForm(initial={'language': selected_language})
    return render(request, 'contracts/create.html', {'form': form, 'selected_language': selected_language})


# ─────────────────────────────────────────────────────
#  Edit
# ─────────────────────────────────────────────────────
@login_required
def edit_contract(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    DetailsFormClass = DETAILS_FORM_MAP.get(contract.contract_type)

    if request.method == 'POST':
        parties_form  = ContractPartiesForm(request.POST, instance=contract)
        details_form  = DetailsFormClass(request.POST) if DetailsFormClass else None

        parties_ok = parties_form.is_valid()
        details_ok = details_form.is_valid() if details_form else True

        if parties_ok and details_ok:
            parties_form.save()
            if details_form:
                contract.details = details_form.cleaned_data
                import datetime
                for k, v in contract.details.items():
                    if isinstance(v, (datetime.date, datetime.datetime)):
                        contract.details[k] = v.isoformat()
            contract.generated_content = ''
            contract.status = Contract.STATUS_DRAFT
            contract.save()

            if request.POST.get('generate') == '1':
                # Credits check
                from apps.credits.utils import check_and_deduct
                cr = check_and_deduct(request.user, 'generate_contract')
                if not cr['ok']:
                    messages.error(request, _('Insufficient credits. This service costs %(cost)s pts (you have %(bal)s pts).') % {'cost': cr['cost'], 'bal': cr['balance']})
                    step = request.POST.get('step', '3')
                    return redirect('{}?step={}'.format(reverse('contracts:edit', args=[contract.pk]), step))
                result = services.generate_contract(contract)
                if result['ok']:
                    contract.generated_content = result['content']
                    contract.status = Contract.STATUS_COMPLETE
                    contract.save(update_fields=['generated_content', 'status', 'updated_at'])
                    return redirect('contracts:preview', pk=contract.pk)
                else:
                    messages.error(request, result['error'] or _('Generation failed. Please try again.'))
                    step = request.POST.get('step', '3')
                    return redirect('{}?step={}'.format(reverse('contracts:edit', args=[contract.pk]), step))

            messages.success(request, _('Contract details saved.'))
            step = request.POST.get('step', '1')
            return redirect('{}?step={}'.format(reverse('contracts:edit', args=[contract.pk]), step))
    else:
        parties_form = ContractPartiesForm(instance=contract)
        initial = contract.details or {}
        details_form = DetailsFormClass(initial=initial) if DetailsFormClass else None

    return render(request, 'contracts/edit.html', {
        'contract':     contract,
        'parties_form': parties_form,
        'details_form': details_form,
    })


# ─────────────────────────────────────────────────────
#  Generate (AJAX)
# ─────────────────────────────────────────────────────
@login_required
@require_POST
def generate_contract(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)

    if not contract.party_a_name or not contract.party_b_name or not contract.contract_date:
        return JsonResponse({'ok': False, 'error': _('Please fill in all required fields first.')})

    # Credits check
    if (cr_err := _deduct_credits(request)): return cr_err

    result = services.generate_contract(contract)
    if result['ok']:
        contract.generated_content = result['content']
        contract.status = Contract.STATUS_COMPLETE
        contract.save(update_fields=['generated_content', 'status', 'updated_at'])
        return JsonResponse({'ok': True})
    return JsonResponse({'ok': False, 'error': result['error']})


# ─────────────────────────────────────────────────────
#  Preview
# ─────────────────────────────────────────────────────
@login_required
def preview_contract(request, pk):
    if request.user.is_superuser:
        contract = get_object_or_404(Contract, pk=pk)
    else:
        contract = get_object_or_404(Contract, pk=pk, user=request.user)
    return render(request, 'contracts/preview.html', {'contract': contract})


# ─────────────────────────────────────────────────────
#  Export PDF
# ─────────────────────────────────────────────────────
@login_required
def export_pdf(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    if not contract.generated_content:
        messages.error(request, _('Generate the contract first.'))
        return redirect('contracts:preview', pk=pk)

    html_str = render(request, 'contracts/pdf.html', {'contract': contract}).content.decode('utf-8')
    pdf      = HTML(string=html_str, base_url=request.build_absolute_uri('/')).write_pdf()

    filename = f"contract_{contract.pk}.pdf"
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


# ─────────────────────────────────────────────────────
#  Export Word (.docx)
# ─────────────────────────────────────────────────────
def _build_docx(contract) -> bytes:
    """Build a .docx file from the contract and return raw bytes."""
    doc = Document()
    is_rtl = (contract.language == 'ar')
    arabic_font = 'Arial'

    # ── Page margins (2 cm all sides) ──
    for section in doc.sections:
        section.top_margin    = Cm(2)
        section.bottom_margin = Cm(2)
        section.left_margin   = Cm(2)
        section.right_margin  = Cm(2)

    def _align(para):
        para.paragraph_format.alignment = (
            WD_ALIGN_PARAGRAPH.RIGHT if is_rtl else WD_ALIGN_PARAGRAPH.LEFT
        )

    def _add_heading(text, level=1):
        h = doc.add_heading(text.strip(), level=level)
        _align(h)
        for run in h.runs:
            run.font.name = arabic_font
            if level == 1:
                run.font.size = Pt(14)
            elif level == 2:
                run.font.size = Pt(12)
            else:
                run.font.size = Pt(11)
        return h

    _BOLD_SPLIT = re.compile(r'(\*\*.+?\*\*)')

    def _add_paragraph(text):
        text = text.strip()
        if not text:
            return
        p = doc.add_paragraph()
        _align(p)
        segments = _BOLD_SPLIT.split(text)
        for seg in segments:
            if seg.startswith('**') and seg.endswith('**'):
                run = p.add_run(seg[2:-2])
                run.bold = True
            else:
                # strip single * italic markers
                seg = re.sub(r'\*(.+?)\*', r'\1', seg)
                run = p.add_run(seg)
            run.font.name = arabic_font
            run.font.size = Pt(11)
        return p

    # ── Title ──
    title_para = doc.add_heading(contract.get_contract_type_display(), 0)
    title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in title_para.runs:
        run.font.name = arabic_font
        run.font.size = Pt(16)

    # ── Meta ──
    date_label = 'تاريخ العقد' if is_rtl else 'Contract Date'
    meta = doc.add_paragraph(f"{contract.title}  |  {date_label}: {contract.contract_date or '—'}")
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in meta.runs:
        run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
        run.font.name = arabic_font
        run.font.size = Pt(10)

    doc.add_paragraph()  # spacer

    # ── Body ──
    lines = contract.generated_content.splitlines()
    for line in lines:
        stripped = line.strip()
        if re.match(r'^#{3,} ', stripped):
            _add_heading(stripped.lstrip('#').strip(), level=3)
        elif re.match(r'^## ', stripped):
            _add_heading(stripped[3:], level=2)
        elif re.match(r'^# ', stripped):
            _add_heading(stripped[2:], level=1)
        elif re.match(r'^-{3,}$', stripped):
            doc.add_paragraph('─' * 40)  # horizontal divider
        else:
            _add_paragraph(stripped)

    # ── Signature row ──
    doc.add_paragraph()
    table = doc.add_table(rows=2, cols=2)
    party_a_label = 'الطرف الأول' if is_rtl else 'Party A'
    party_b_label = 'الطرف الثاني' if is_rtl else 'Party B'
    table.cell(0, 0).text = '_' * 30
    table.cell(0, 1).text = '_' * 30
    table.cell(1, 0).text = f"{party_a_label}\n{contract.party_a_name}"
    table.cell(1, 1).text = f"{party_b_label}\n{contract.party_b_name}"
    for row in table.rows:
        for cell in row.cells:
            for para in cell.paragraphs:
                para.alignment = WD_ALIGN_PARAGRAPH.CENTER

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@login_required
def export_docx(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    if not contract.generated_content:
        messages.error(request, _('Generate the contract first.'))
        return redirect('contracts:preview', pk=pk)

    docx_bytes = _build_docx(contract)
    safe_title = re.sub(r'[^\w\-]', '_', contract.title)[:40]
    filename = f"contract_{safe_title}.docx"
    response = HttpResponse(
        docx_bytes,
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


# ─────────────────────────────────────────────────────
#  Delete
# ─────────────────────────────────────────────────────
@login_required
@require_POST
def delete_contract(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    contract.delete()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': True, 'message': _('Deleted successfully.')})
    messages.success(request, _('Deleted successfully.'))
    return redirect('contracts:dashboard')


# ─────────────────────────────────────────────────────
#  Toggle public
# ─────────────────────────────────────────────────────
@login_required
@require_POST
def toggle_public(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    contract.is_public = not contract.is_public
    contract.save(update_fields=['is_public'])
    return JsonResponse({'ok': True, 'is_public': contract.is_public})


# ─────────────────────────────────────────────────────
#  Public view
# ─────────────────────────────────────────────────────
def public_contract(request, slug):
    contract = get_object_or_404(Contract, slug=slug, is_public=True)
    return render(request, 'contracts/public.html', {'contract': contract})
