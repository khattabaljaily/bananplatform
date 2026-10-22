from django.core.management.base import BaseCommand

from apps.core.retention import purge_documents, retention_days


class Command(BaseCommand):
    help = 'Delete uploaded documents and the results made from them once they are older than the retention period.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=None, help=f'Default: settings.DOCUMENT_RETENTION_DAYS ({retention_days()}).')
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        days = opts['days'] if opts['days'] is not None else retention_days()
        counts = purge_documents(days=days, dry_run=opts['dry_run'])
        verb = 'Would delete' if opts['dry_run'] else 'Deleted'
        for what, n in counts.items():
            self.stdout.write(f'{verb} {n} × {what} (older than {days} days)')
