"""
One-off reset of every user's balance and points history (requested by the owner: everyone starts at $1).

    manage.py reset_credits                 # dry run: only reports what would change
    manage.py reset_credits --apply         # do it (take a DB backup first)

What it does, in one transaction:
  * deletes ALL points transactions (the credit history shown to users),
  * sets every user's balance to --balance points (default 1000 = $1),
  * writes one new history row per user ("Starting balance") so the history adds up to the balance.
It does NOT touch resumes, uploaded files, jobs/operations, top-ups (Stripe) or AIUsage (our provider-cost log, which
the monthly spend guard reads).
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.credits.models import PointsTransaction, UserCredits


class Command(BaseCommand):
    help = 'Reset all balances to a fixed amount and rebuild the points history.'

    def add_arguments(self, parser):
        parser.add_argument('--balance', type=int, default=1000, help='points per user (1000 = $1)')
        parser.add_argument('--apply', action='store_true', help='actually write the changes')

    def handle(self, *args, balance, apply, **opts):
        users = UserCredits.objects.count()
        txns = PointsTransaction.objects.count()
        total_before = sum(UserCredits.objects.values_list('balance', flat=True))
        self.stdout.write(f'users: {users}, history rows: {txns}, total balance now: {total_before} pts '
                          f'(${total_before / 1000:.2f}) -> {users * balance} pts (${users * balance / 1000:.2f})')
        if not apply:
            self.stdout.write(self.style.WARNING('Dry run. Nothing changed. Add --apply to execute.'))
            return
        with transaction.atomic():
            PointsTransaction.objects.all().delete()
            UserCredits.objects.update(balance=balance)
            rows = [PointsTransaction(user_id=uid, delta=balance, action=PointsTransaction.ACTION_GIFT,
                                      description='Starting balance')
                    for uid in UserCredits.objects.values_list('user_id', flat=True)]
            PointsTransaction.objects.bulk_create(rows, batch_size=500)
        self.stdout.write(self.style.SUCCESS(f'Done: {users} balances set to {balance} pts, history rebuilt.'))
