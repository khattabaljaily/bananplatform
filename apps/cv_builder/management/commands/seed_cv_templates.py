from django.core.management.base import BaseCommand
from apps.cv_builder.models import ResumeTemplate


class Command(BaseCommand):
    help = 'Seed default CV Builder resume templates'

    def handle(self, *args, **options):
        templates = [
            {
                'name': 'Modern',
                'slug': 'modern',
                'description': 'A clean, modern resume with a purple accent color. ATS-friendly layout.',
                'template_file': 'modern.html',
                'is_active': True,
                'order': 1,
            },
        ]
        for t in templates:
            obj, created = ResumeTemplate.objects.update_or_create(
                slug=t['slug'],
                defaults={k: v for k, v in t.items() if k != 'slug'},
            )
            status = 'Created' if created else 'Updated'
            self.stdout.write(self.style.SUCCESS(f'{status}: {obj.name}'))

        self.stdout.write(self.style.SUCCESS('Done.'))
