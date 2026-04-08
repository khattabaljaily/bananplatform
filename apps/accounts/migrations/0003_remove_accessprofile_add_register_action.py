from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0002_alter_auditlog_action'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.DeleteModel(
            name='AccessProfile',
        ),
        migrations.AlterField(
            model_name='auditlog',
            name='action',
            field=models.CharField(
                choices=[
                    ('login_success',    'Successful Login'),
                    ('login_failure',    'Failed Login'),
                    ('login_locked',     'Account Locked'),
                    ('logout',           'Logout'),
                    ('register',         'Registration'),
                    ('user_created',     'User Created'),
                    ('user_updated',     'User Updated'),
                    ('user_reset',       'Credentials Reset'),
                    ('user_deleted',     'User Deleted'),
                    ('user_activated',   'User Activated'),
                    ('user_deactivated', 'User Deactivated'),
                ],
                max_length=20,
            ),
        ),
    ]
