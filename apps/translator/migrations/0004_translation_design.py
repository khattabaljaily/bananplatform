from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('translator', '0003_translation_quality_tiers'),
    ]

    operations = [
        migrations.AddField(
            model_name='translation',
            name='design',
            field=models.TextField(blank=True),
        ),
    ]
