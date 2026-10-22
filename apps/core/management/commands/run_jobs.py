from django.core.management.base import BaseCommand, CommandError

from apps.core import jobs


class Command(BaseCommand):
    help = 'Run the background job worker (RQ). Needs RQ_REDIS_URL in secrets.json.'

    def add_arguments(self, parser):
        parser.add_argument('--burst', action='store_true', help='Run the queued jobs, then exit (for testing).')

    def handle(self, *args, **opts):
        if not jobs.enabled():
            raise CommandError('RQ_REDIS_URL is not set: jobs run inside the web request, no worker is needed.')
        from rq import Worker
        conn = jobs.connection()
        worker = Worker([jobs.queue()], connection=conn)
        self.stdout.write(f'Worker listening on "{jobs.QUEUE_NAME}"…')
        worker.work(burst=opts['burst'], with_scheduler=False, logging_level='INFO')
