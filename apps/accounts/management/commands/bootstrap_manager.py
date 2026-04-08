from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

User = get_user_model()


class Command(BaseCommand):
    help = 'Create or update the superuser account (sadmina).'

    def add_arguments(self, parser):
        parser.add_argument('--password', required=True, help='Password for sadmina')
        parser.add_argument('--email', default='', help='Email for sadmina')

    def handle(self, *args, **options):
        password = options['password'].strip()
        email = options['email'].strip()

        user, created = User.objects.get_or_create(
            username='sadmina',
            defaults={
                'email': email or '',
                'is_staff': True,
                'is_superuser': True,
                'is_active': True,
            },
        )

        user.email = email or user.email or ''
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.set_password(password)
        user.save()

        verb = 'Created' if created else 'Updated'
        self.stdout.write(self.style.SUCCESS(f'{verb} superuser: sadmina'))
