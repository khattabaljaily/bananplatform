import logging
import os
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from apps.core.downloads import attachment
from apps.core import jobs
from apps.credits.utils import check_and_deduct, credit_error_response, credit_message, refund_service
from apps.credits.charging import InsufficientCredits, charged
from django.conf import settings
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language, gettext as _
from django.views.decorators.http import require_POST
from weasyprint import HTML

from . import document, services
from .docx_export import build_docx
from .forms import ContractCreateForm, ContractPartiesForm, DETAILS_FORM_MAP
from .models import Contract
from .tasks import fail_if_stale, run_contract_generation

logger = logging.getLogger(__name__)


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
                step = request.POST.get('step', '3')
                try:
                    with charged(request.user, 'generate_contract') as ch:
                        result = services.generate_contract(contract)
                        if result['ok']:
                            ch.success()
                except InsufficientCredits as exc:
                    messages.error(request, credit_message(exc.code, exc.cost, exc.balance))
                    return redirect('{}?step={}'.format(reverse('contracts:edit', args=[contract.pk]), step))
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
def _generation_payload(contract):
    failed = contract.gen_status == Contract.GEN_FAILED
    return JsonResponse({
        'ok':         not failed,
        'done':       not contract.is_generating,
        'error':      (contract.gen_error or _('Generation failed. Please try again.')) if failed else '',
        'status_url': reverse('contracts:generation_status', args=[contract.pk]),
        'result_url': reverse('contracts:preview', args=[contract.pk]),
    })


@login_required
@require_POST
def generate_contract(request, pk):
    """AJAX: charge and start generating in the background worker. The page then polls the status."""
    contract = get_object_or_404(Contract, pk=pk, user=request.user)

    if not contract.party_a_name or not contract.party_b_name or not contract.contract_date:
        return JsonResponse({'ok': False, 'error': _('Please fill in all required fields first.')})
    if contract.is_generating:                       # already running: follow it, never charge twice
        return _generation_payload(contract)

    cr = check_and_deduct(request.user, 'generate_contract')
    if not cr['ok']:
        return credit_error_response(cr)
    started = Contract.objects.filter(pk=pk).exclude(gen_status=Contract.GEN_PROCESSING).update(
        gen_status=Contract.GEN_PROCESSING, gen_error='', gen_started_at=timezone.now(), gen_paid=cr['cost'])
    if not started:                                  # another click won the race: give this charge back
        refund_service(request.user, 'generate_contract', cr['cost'])
    else:
        jobs.enqueue(run_contract_generation, pk)
    contract.refresh_from_db()
    return _generation_payload(contract)


@login_required
def generation_status(request, pk):
    """AJAX: where the generation is at; polled by the editor while the worker runs it."""
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    fail_if_stale(contract)
    return _generation_payload(contract)


# ─────────────────────────────────────────────────────
#  Preview
# ─────────────────────────────────────────────────────
@login_required
def preview_contract(request, pk):
    if request.user.is_superuser:
        contract = get_object_or_404(Contract, pk=pk)
    else:
        contract = get_object_or_404(Contract, pk=pk, user=request.user)
    doc = document.build(contract) if contract.generated_content else None
    return render(request, 'contracts/preview.html', {'contract': contract, 'doc': doc})


# ─────────────────────────────────────────────────────
#  Export PDF / Word
# ─────────────────────────────────────────────────────
def _download_name(contract, ext):
    safe_title = re.sub(r'[^\w\-]+', '_', contract.title, flags=re.UNICODE).strip('_')[:60] or 'contract'
    return f"{safe_title}.{ext}"


def _pdf_response(contract):
    html_str = render_to_string('contracts/pdf.html', {
        'doc':      document.build(contract),
        'font_dir': os.path.join(settings.BASE_DIR, 'static', 'fonts', 'cairo'),
    })
    pdf = HTML(string=html_str).write_pdf()
    return attachment(pdf, 'application/pdf', _download_name(contract, 'pdf'))


def _docx_response(contract):
    return attachment(
        build_docx(contract),
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        _download_name(contract, 'docx'),
    )


def _owned_generated(request, pk):
    contract = get_object_or_404(Contract, pk=pk, user=request.user)
    if not contract.generated_content:
        messages.error(request, _('Generate the contract first.'))
        return None
    return contract


@login_required
def export_pdf(request, pk):
    contract = _owned_generated(request, pk)
    if contract is None:
        return redirect('contracts:preview', pk=pk)
    return _pdf_response(contract)


@login_required
def export_docx(request, pk):
    contract = _owned_generated(request, pk)
    if contract is None:
        return redirect('contracts:preview', pk=pk)
    return _docx_response(contract)


def public_pdf(request, slug):
    contract = get_object_or_404(Contract, slug=slug, is_public=True)
    if not contract.generated_content:
        raise Http404
    return _pdf_response(contract)


def public_docx(request, slug):
    contract = get_object_or_404(Contract, slug=slug, is_public=True)
    if not contract.generated_content:
        raise Http404
    return _docx_response(contract)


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
    doc = document.build(contract) if contract.generated_content else None
    return render(request, 'contracts/public.html', {'contract': contract, 'doc': doc})
