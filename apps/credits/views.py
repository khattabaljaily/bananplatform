import json
from functools import wraps
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction as db_transaction
from django.db.models import F
from django.contrib.auth.views import redirect_to_login
from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import docai_bridge
from .models import PointsConfig, UserCredits, PointsTransaction, ServiceCost
from .utils import format_usd, get_or_create_credits, usd_to_points

User = get_user_model()


def admin_required(view):
    """Staff or superusers (the dashboard itself is open to superusers, so its buttons must be too).
    A POST that is refused gets a JSON answer: a redirect to a login page would be read by the page's script as a broken reply."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if user.is_authenticated and user.is_active and (user.is_staff or user.is_superuser):
            return view(request, *args, **kwargs)
        if request.method == 'POST':
            return JsonResponse({'ok': False, 'error': _('You do not have permission for this action.')}, status=403)
        return redirect_to_login(request.get_full_path())
    return wrapper


@admin_required
def admin_credits(request):
    """Main credits management dashboard for admin."""
    q = request.GET.get('q', '').strip()
    users_qs = User.objects.all().order_by('username')
    if q:
        users_qs = users_qs.filter(
            username__icontains=q
        ) | User.objects.filter(email__icontains=q)
        users_qs = users_qs.order_by('username')

    paginator   = Paginator(users_qs, 50)
    page_number = request.GET.get('page', 1)
    page_obj    = paginator.get_page(page_number)

    # Fetch existing UserCredits for this page in one query
    page_user_ids = [u.pk for u in page_obj]
    credits_map = {
        uc.user_id: uc
        for uc in UserCredits.objects.filter(user_id__in=page_user_ids)
    }

    user_credits = []
    for u in page_obj:
        creds = credits_map.get(u.pk)
        if creds is None:
            # Lazy-create only for displayed users
            creds = get_or_create_credits(u)
        user_credits.append({'user': u, 'credits': creds})

    ServiceCost.ensure_defaults()
    service_costs = ServiceCost.objects.order_by('service_key')
    config        = PointsConfig.get()
    recent_txn    = PointsTransaction.objects.select_related('user').order_by('-created_at')[:50]

    return render(request, 'credits/admin_credits.html', {
        'user_credits':  user_credits,
        'page_obj':      page_obj,
        'q':             q,
        'service_costs': service_costs,
        'config':        config,
        'recent_txn':    recent_txn,
    })


@admin_required
@require_POST
def admin_add_points(request):
    """Add/remove points for one or multiple users — fully atomic."""
    try:
        body        = json.loads(request.body)
        user_ids    = body.get('user_ids', [])   # list of PKs or 'all'
        username    = body.get('username', '').strip()
        amount      = usd_to_points(body['amount_usd']) if 'amount_usd' in body else int(body.get('amount', 0))
        description = body.get('description', '') or _('Admin top-up')
        action      = PointsTransaction.ACTION_ADMIN_GRANT if amount >= 0 else PointsTransaction.ACTION_REFUND

        if not amount:
            return JsonResponse({'ok': False, 'error': _('Amount cannot be zero.')}, status=400)

        if username:
            users_qs = User.objects.filter(username=username)
            if not users_qs.exists():
                return JsonResponse({'ok': False, 'error': _('User not found: ') + username}, status=404)
        elif user_ids == 'all':
            users_qs = User.objects.all()
        else:
            users_qs = User.objects.filter(pk__in=user_ids)

        with db_transaction.atomic():
            if user_ids == 'all' or users_qs.count() > 10:
                # ── Bulk path: ensure every user has a UserCredits row ──────
                existing_ids = set(UserCredits.objects.filter(
                    user__in=users_qs
                ).values_list('user_id', flat=True))
                missing = [u for u in users_qs.only('pk') if u.pk not in existing_ids]
                if missing:
                    UserCredits.objects.bulk_create(
                        [UserCredits(user=u, balance=0) for u in missing],
                        ignore_conflicts=True,
                    )
                # Single atomic SQL UPDATE — no stale-read race possible
                updated = UserCredits.objects.filter(user__in=users_qs).update(
                    balance=F('balance') + amount
                )
                # Bulk-create one transaction per user
                all_user_ids = list(users_qs.values_list('pk', flat=True))
                PointsTransaction.objects.bulk_create([
                    PointsTransaction(
                        user_id=uid,
                        delta=amount,
                        action=action,
                        description=description,
                    )
                    for uid in all_user_ids
                ])
                count = updated
            else:
                # ── Single / small-list path: row-level lock ─────────────────
                count = 0
                for u in users_qs:
                    creds, _created = UserCredits.objects.select_for_update().get_or_create(user=u)
                    creds.balance = F('balance') + amount
                    creds.save(update_fields=['balance'])
                    PointsTransaction.objects.create(
                        user=u,
                        delta=amount,
                        action=action,
                        description=description,
                    )
                    count += 1

        return JsonResponse({'ok': True, 'count': count, 'username': username or None})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)


@admin_required
@require_POST
def admin_set_exempt(request):
    """Set/clear the exempt flag for a user."""
    try:
        body    = json.loads(request.body)
        user_id = body.get('user_id')
        exempt  = bool(body.get('exempt', False))
        user    = get_object_or_404(User, pk=user_id)
        creds   = get_or_create_credits(user)
        creds.is_exempt = exempt
        creds.save(update_fields=['is_exempt'])
        return JsonResponse({'ok': True, 'is_exempt': creds.is_exempt})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)


@admin_required
@require_POST
def admin_set_free_period(request):
    """Set a free-access period for one user or bulk (or clear it)."""
    try:
        body     = json.loads(request.body)
        user_ids = body.get('user_ids', [])   # list or 'all'
        until    = body.get('until', None)     # ISO date string or null

        if until:
            from django.utils.dateparse import parse_datetime
            until_dt = parse_datetime(until)
            if not until_dt:
                # try date-only
                from datetime import datetime
                until_dt = datetime.strptime(until[:10], '%Y-%m-%d')
                until_dt = timezone.make_aware(until_dt)
        else:
            until_dt = None

        if user_ids == 'all':
            users = User.objects.all()
        else:
            users = User.objects.filter(pk__in=user_ids)

        for u in users:
            creds = get_or_create_credits(u)
            creds.free_until = until_dt
            creds.save(update_fields=['free_until'])

        return JsonResponse({'ok': True, 'count': users.count()})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)


@admin_required
@require_POST
def admin_update_config(request):
    """Update global PointsConfig (exchange rate, new user gift)."""
    try:
        body              = json.loads(request.body)
        config            = PointsConfig.get()
        ppd = int(body.get('points_per_dollar', config.points_per_dollar))
        nug = usd_to_points(body['new_user_gift_usd']) if 'new_user_gift_usd' in body else int(body.get('new_user_gift', config.new_user_gift))
        if ppd != 1000 or nug < 0:
            raise ValueError('Points per dollar is fixed at 1000 (1 point = $0.001); prices and floors rely on it.')
        config.points_per_dollar = ppd
        config.new_user_gift     = nug
        config.save()
        return JsonResponse({'ok': True})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)


@admin_required
@require_POST
def admin_update_service_cost(request):
    """Update the base cost for a single service."""
    try:
        body     = json.loads(request.body)
        svc_key  = body.get('service_key', '').strip()
        new_cost = usd_to_points(body['cost_usd']) if 'cost_usd' in body else int(body.get('cost', 5))
        if new_cost < 0:
            raise ValueError('Cost must be ≥ 0')
        obj = ServiceCost.objects.filter(service_key=svc_key).first()
        if not obj:
            return JsonResponse({'ok': False, 'error': _('Unknown service key')}, status=404)
        floor = obj.floor_cost
        if floor is not None and new_cost < floor:
            return JsonResponse({'ok': False, 'error': _('Below the guaranteed minimum price (%(floor)s): it would not cover the worst-case cost + fees + margin.')
                                 % {'floor': format_usd(floor)}}, status=400)
        obj.base_cost = new_cost
        obj.save(update_fields=['base_cost'])
        return JsonResponse({'ok': True, 'cost': new_cost, 'cost_display': format_usd(new_cost)})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)


@login_required
def user_credits_info(request):
    """AJAX: return current user's balance and is_free status."""
    creds = get_or_create_credits(request.user)
    return JsonResponse({
        'balance':  creds.balance,
        'is_free':  creds.is_free_now,
        'is_exempt': creds.is_exempt,
        'free_until': creds.free_until.isoformat() if creds.free_until else None,
    })


CV_BUILDER_KEYS = {
    'summary', 'headline', 'exp_description', 'proj_description',
    'skill_suggestions', 'ats_score', 'ats_improve', 'jd_match',
    'rewrite', 'cover_letter', 'skills_gap', 'interview_questions',
    'translate_resume', 'upload_cv',
    'intake_doc', 'intake_vision', 'intake_voice', 'coach_polish', 'design_ai',
}
CONTRACT_KEYS    = {'generate_contract'}
CV_ANALYZER_KEYS = {'cv_analyze'}
SUMMARIZER_KEYS  = {'summarize', 'summarize_pdf', 'summarize_premium'}
COMPARATOR_KEYS  = {'compare', 'car_compare'}
DOCUMENT_TOOLS_KEYS = {'ocr_extract', 'pdf_to_word_cleaner', 'translate', 'translate_pdf', 'translate_premium', 'pdf_cleaner_premium'}


@login_required
def user_credits_history(request):
    """User's own balance and transaction history page."""
    creds = get_or_create_credits(request.user)
    txns  = PointsTransaction.objects.filter(user=request.user).order_by('-created_at')[:100]
    return render(request, 'credits/user_credits.html', {
        'credits':      creds,
        'transactions': txns,
    })


@login_required
def pricing(request):
    """Every service's price, grouped by application."""
    ServiceCost.ensure_defaults()
    all_costs = ServiceCost.objects.order_by('service_key')
    config = PointsConfig.get()
    return render(request, 'credits/pricing.html', {
        'cv_builder_costs':   [s for s in all_costs if s.service_key in CV_BUILDER_KEYS],
        'contract_costs':     [s for s in all_costs if s.service_key in CONTRACT_KEYS],
        'cv_analyzer_costs':  [s for s in all_costs if s.service_key in CV_ANALYZER_KEYS],
        'summarizer_costs':   [s for s in all_costs if s.service_key in SUMMARIZER_KEYS],
        'document_tools_costs': [s for s in all_costs if s.service_key in DOCUMENT_TOOLS_KEYS],
        'comparator_costs':   [s for s in all_costs if s.service_key in COMPARATOR_KEYS],
        'config':             config,
        'per_page_keys':      list(docai_bridge.SERVICES),       # document services: the price of a dense page
    })
