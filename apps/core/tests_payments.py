from datetime import datetime, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.credits.models import TopUp

User = get_user_model()


def at(day):
    return datetime(2026, 10, day, 12, 0, tzinfo=dt_timezone.utc)


class AdminPaymentsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', 'x')
        self.buyer = User.objects.create_user('buyer', 'buyer@example.com', 'x', first_name='Sara', last_name='Ali')
        self.other = User.objects.create_user('other', 'other@example.com', 'x')
        self.paid = self.topup('cs_1', self.buyer, 500, 'paid', at(5), intent='pi_paid')
        self.refunded = self.topup('cs_2', self.other, 2500, 'partially_refunded', at(10), refunded=1000)
        self.topup('cs_3', self.buyer, 1000, 'pending', None)
        self.topup('cs_4', self.buyer, 5000, 'expired', None)
        self.client.force_login(self.admin)

    def topup(self, sid, user, cents, status, paid_at, refunded=0, intent=''):
        return TopUp.objects.create(user=user, stripe_session_id=sid, amount_cents=cents, points=cents * 10,
                                    status=status, paid_at=paid_at, refunded_cents=refunded, payment_intent=intent)

    def get(self, **params):
        return self.client.get(reverse('core:admin_payments'), params)

    def test_only_superusers_can_open_it(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.get().status_code, 302)

    def test_lists_received_payments_with_user_and_date_and_totals(self):
        page = self.get()
        self.assertEqual(page.status_code, 200)
        self.assertEqual([t.pk for t in page.context['page_obj']], [self.refunded.pk, self.paid.pk])   # newest first
        self.assertContains(page, 'buyer@example.com')
        self.assertContains(page, 'Sara Ali')
        self.assertContains(page, '2026-10-05 12:00')
        self.assertContains(page, 'pi_paid')
        ctx = page.context
        self.assertEqual((ctx['count'], ctx['gross'], ctx['refunded'], ctx['net']), (2, 30.0, 10.0, 20.0))
        self.assertContains(self.client.get('/dashboard/'), reverse('core:admin_payments'))   # in the sidebar

    def test_filters_by_date_user_and_status(self):
        ids = lambda **p: [t.pk for t in self.get(**p).context['page_obj']]
        self.assertEqual(ids(**{'from': '2026-10-06'}), [self.refunded.pk])
        self.assertEqual(ids(to='2026-10-06'), [self.paid.pk])
        self.assertEqual(ids(q='sara'), [self.paid.pk])
        self.assertEqual(len(ids(status='all')), 4)
        self.assertEqual(self.get(status='pending').context['count'], 0)           # totals count received money only

    def test_csv_export_has_every_filtered_payment(self):
        r = self.get(q='buyer', export='csv')
        self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('attachment; filename="payments-', r['Content-Disposition'])
        text = r.content.decode('utf-8')
        self.assertTrue(text.startswith('\ufeff'))                                   # Excel reads UTF-8 correctly
        rows = text.lstrip('\ufeff').strip().splitlines()
        self.assertEqual(rows[0].split(',')[:4], ['Payment ID', 'Paid at (UTC)', 'Created at (UTC)', 'Username'])
        self.assertEqual(len(rows), 2)
        self.assertIn('buyer,Sara Ali,buyer@example.com,5.00,0.00,5.00,USD,Paid', rows[1])

