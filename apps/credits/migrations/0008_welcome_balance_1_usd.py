from django.db import migrations, models


def set_gift(apps, schema_editor):
    PointsConfig = apps.get_model('credits', 'PointsConfig')
    obj, _ = PointsConfig.objects.get_or_create(pk=1)
    obj.new_user_gift = 1000        # $1 for every new user (1 point = $0.001)
    obj.save()


class Migration(migrations.Migration):
    dependencies = [('credits', '0007_price_levels')]
    operations = [
        migrations.AlterField(
            model_name='pointsconfig', name='new_user_gift',
            field=models.PositiveIntegerField(default=1000, help_text='Points given automatically to every newly registered user.', verbose_name='New User Gift'),
        ),
        migrations.RunPython(set_gift, migrations.RunPython.noop),
    ]
