"""
Contract generation in the background worker.

Same guarantees as apps/core/background.py, on the contract's own gen_* fields (a contract is a
document the user keeps editing, not a one-off job): charged once when started, refunded on
failure, never run twice, and given up on (and refunded) when its worker is lost.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.credits.charging import job_run
from apps.credits.utils import refund_service

from . import services
from .models import Contract

logger = logging.getLogger(__name__)

SERVICE_KEY = 'generate_contract'


def _processing(pk):
    return Contract.objects.filter(pk=pk, gen_status=Contract.GEN_PROCESSING)


def run_contract_generation(contract_id):
    contract = _processing(contract_id).select_related('user').first()
    if contract is None:                    # finished, failed or given up on already
        return
    try:
        with job_run(contract.user, SERVICE_KEY, paid=contract.gen_paid) as charge:
            result = services.generate_contract(contract)
            if result['ok']:
                charge.success()
    except Exception as exc:
        _processing(contract_id).update(gen_status=Contract.GEN_FAILED, gen_error=str(exc) or exc.__class__.__name__)
        raise
    if result['ok']:
        _processing(contract_id).update(gen_status='', gen_error='', generated_content=result['content'],
                                        status=Contract.STATUS_COMPLETE, updated_at=timezone.now())
    else:
        _processing(contract_id).update(gen_status=Contract.GEN_FAILED, gen_error=result['error'] or '')


def fail_if_stale(contract):
    limit = timezone.now() - timedelta(minutes=getattr(settings, 'JOB_STALE_MINUTES', 20))
    if not contract.is_generating or not contract.gen_started_at or contract.gen_started_at > limit:
        return False
    updated = _processing(contract.pk).update(
        gen_status=Contract.GEN_FAILED,
        gen_error=_('This took too long and was stopped. Your balance has been refunded.'))
    if updated:
        refund_service(contract.user, SERVICE_KEY, contract.gen_paid)
        logger.warning('Contract %s generation was stale and has been refunded', contract.pk)
        contract.refresh_from_db()
    return bool(updated)
