from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Avg, Count
from django.utils import timezone

from apps.credits import limits, pricing
from apps.credits.models import SERVICE_COST_DEFAULTS, AIUsage, ServiceCost


class Command(BaseCommand):
    help = 'Per-service worst-case cost, guaranteed minimum price, price charged and margins (worst case and measured).'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=30)

    def handle(self, *args, **opts):
        since = timezone.now() - timedelta(days=opts['days'])
        measured = {r['service_key']: r for r in AIUsage.objects.filter(created_at__gte=since, success=True)
                    .values('service_key').annotate(avg=Avg('cost_usd'), n=Count('id'))}
        ServiceCost.ensure_defaults()
        self.stdout.write(f'multiplier ×{pricing.multiplier():.3f}  (failures {pricing.settings.PRICING_FAILURE_ALLOWANCE:.0%}, '
                          f'fees {pricing.settings.PRICING_FEE_ALLOWANCE:.0%}, margin {pricing.settings.PRICING_MARGIN:.0%})\n')
        header = f'{"service":22}{"worst $":>10}{"floor $":>10}{"price $":>10}{"worst margin":>14}{"avg cost $":>12}{"avg margin":>12}  status'
        self.stdout.write(header)
        problems = 0
        for sc in ServiceCost.objects.order_by('service_key'):
            worst = pricing.max_cost_usd(sc.service_key)
            floor = pricing.floor_points(sc.service_key)
            price_pts = sc.effective_cost
            price = Decimal(price_pts) / pricing.POINTS_PER_DOLLAR
            if worst is None:
                status = 'NO LIMITS DECLARED'
                problems += 1
                self.stdout.write(f'{sc.service_key:22}{"-":>10}{"-":>10}{price:>10.3f}{"-":>14}{"-":>12}{"-":>12}  {status}')
                continue
            worst_margin = (price - worst) / worst if worst else Decimal('Infinity')
            m = measured.get(sc.service_key)
            avg = m['avg'] if m else None
            avg_margin = f'{(price - avg) / price:.0%}' if avg is not None and price else '-'
            if sc.base_cost < floor:
                status = f'RAISED to floor (configured {sc.base_cost} pts)'
                problems += 1
            else:
                status = 'ok'
            wm = 'n/a' if worst == 0 else f'{worst_margin:.0%}'
            self.stdout.write(f'{sc.service_key:22}{float(worst):>10.5f}{pricing.floor_usd(sc.service_key):>10.4f}{price:>10.3f}{wm:>14}'
                              f'{(f"{float(avg):.5f}" if avg is not None else "-"):>12}{avg_margin:>12}  {status}')
        self.stdout.write(f'\n{problems} service(s) need attention.' if problems else '\nAll services are at or above their guaranteed floor.')
