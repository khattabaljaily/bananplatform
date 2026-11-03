"""Bring the stored prices of the document services in line with enjaz-docai (the price of a dense page).

A service's price is copied into the database the first time it is used and then follows the admin's edits, so a
change of cost in enjaz-docai (or of settings.DOC_PRICE_RULES) reaches the customers only through this command.
Without --yes it only shows the differences."""
from django.core.management.base import BaseCommand

from apps.credits import docai_bridge
from apps.credits.models import SERVICE_COST_DEFAULTS, ServiceCost


class Command(BaseCommand):
    help = 'Show (and with --yes apply) the differences between the stored document-service prices and enjaz-docai.'

    def add_arguments(self, parser):
        parser.add_argument('--yes', action='store_true', help='apply the changes')

    def handle(self, *args, **options):
        changes = 0
        for key in docai_bridge.SERVICES:
            wanted = docai_bridge.page_price_points(key)
            row = ServiceCost.objects.filter(service_key=key).first()
            if row is not None and row.base_cost == wanted:
                continue
            changes += 1
            was = 'new' if row is None else f'{row.base_cost / 1000:.3f}'
            self.stdout.write(f'{key:22} {was:>8} -> {wanted / 1000:.3f} a dense page'
                              f' (+ {docai_bridge.fixed_points(key) / 1000:.3f} a file)')
            if options['yes']:
                ServiceCost.objects.update_or_create(service_key=key, defaults={
                    'service_name': str(SERVICE_COST_DEFAULTS[key][0]), 'base_cost': wanted})
        if not changes:
            self.stdout.write('All document-service prices are in line with enjaz-docai.')
        elif options['yes']:
            self.stdout.write(self.style.SUCCESS(f'{changes} price(s) updated.'))
        else:
            self.stdout.write('Nothing changed. Run again with --yes to apply.')
