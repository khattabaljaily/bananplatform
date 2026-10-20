from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.cv_builder.models import SourceDocument


class Command(BaseCommand):
    help = 'Delete uploaded original files (and raw text) older than the retention period.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=SourceDocument.RETENTION_DAYS)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        cutoff = timezone.now() - timedelta(days=opts['days'])
        qs = SourceDocument.objects.filter(created_at__lt=cutoff, file_deleted_at__isnull=True)
        count = qs.count()
        if opts['dry_run']:
            self.stdout.write(f'{count} document(s) would be purged (older than {opts["days"]} days).')
            return
        for doc in qs.iterator():
            doc.purge_file()
        self.stdout.write(f'Purged {count} document(s).')
