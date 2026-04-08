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
            {
                'name': 'Executive',
                'slug': 'executive',
                'description': 'A polished executive resume with a structured side panel and ATS-friendly layout.',
                'template_file': 'executive.html',
                'is_active': True,
                'order': 2,
            },
            {
                'name': 'Classic',
                'slug': 'classic',
                'description': 'Traditional layout with photo, narrow section-label column on the left, and progress-bar skills.',
                'template_file': 'classic.html',
                'is_active': True,
                'order': 3,
            },
            {
                'name': 'Clean',
                'slug': 'clean',
                'description': 'Bordered header box, bulleted list sections, and progress-bar skills. Crisp and minimal.',
                'template_file': 'clean.html',
                'is_active': True,
                'order': 4,
            },
            {
                'name': 'Sidebar',
                'slug': 'sidebar',
                'description': 'Photo float with definition-list layout: section labels on the left, content on the right.',
                'template_file': 'sidebar.html',
                'is_active': True,
                'order': 5,
            },
            {
                'name': 'Timeline',
                'slug': 'timeline',
                'description': 'Centered header with single-column timeline design and star-rated languages.',
                'template_file': 'timeline.html',
                'is_active': True,
                'order': 6,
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
