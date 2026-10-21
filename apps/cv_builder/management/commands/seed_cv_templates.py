from django.core.management.base import BaseCommand

from apps.cv_builder.views.helpers import _ensure_default_resume_templates


class Command(BaseCommand):
    help = 'Create the CV Builder design (Smart Design) if it is missing'

    def handle(self, *args, **options):
        for template in _ensure_default_resume_templates():
            self.stdout.write(self.style.SUCCESS(f'OK: {template.name}'))
