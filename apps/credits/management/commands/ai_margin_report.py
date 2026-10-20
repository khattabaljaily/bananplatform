from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db.models import Count, Sum
from django.utils import timezone

from apps.credits.models import AIUsage, PointsConfig


class Command(BaseCommand):
    help = 'Per-service AI cost vs. revenue (points converted to USD) and margin.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=30)

    def handle(self, *args, **opts):
        since = timezone.now() - timedelta(days=opts['days'])
        cfg = PointsConfig.objects.first()
        ppd = Decimal(cfg.points_per_dollar if cfg else 1000)
        rows = (
            AIUsage.objects.filter(created_at__gte=since)
            .values('service_key')
            .annotate(calls=Count('id'), cost=Sum('cost_usd'), points=Sum('points_charged'))
            .order_by('-cost')
        )
        self.stdout.write(f'AI margin report – last {opts["days"]} days ({ppd} points = $1)')
        self.stdout.write(f'{"service":<22}{"calls":>7}{"cost $":>11}{"points":>9}{"revenue $":>11}{"margin":>9}')
        tot_cost = tot_rev = Decimal(0)
        for r in rows:
            cost = r['cost'] or Decimal(0)
            rev = Decimal(r['points'] or 0) / ppd
            tot_cost += cost
            tot_rev += rev
            margin = f'{(rev - cost) / rev * 100:.0f}%' if rev else 'n/a'
            self.stdout.write(f'{(r["service_key"] or "-"):<22}{r["calls"]:>7}{cost:>11.4f}{r["points"] or 0:>9}{rev:>11.4f}{margin:>9}')
        margin = f'{(tot_rev - tot_cost) / tot_rev * 100:.0f}%' if tot_rev else 'n/a'
        self.stdout.write(f'{"TOTAL":<22}{"":>7}{tot_cost:>11.4f}{"":>9}{tot_rev:>11.4f}{margin:>9}')
