from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('summarizer', '0002_background_jobs'),
    ]

    operations = [
        migrations.AddField(
            model_name='summary',
            name='quality',
            field=models.CharField(choices=[('standard', 'Standard'), ('formatted', 'Formatted PDF'), ('premium', 'Premium')], default='standard', max_length=10),
        ),
        migrations.AddField(
            model_name='summary',
            name='output_pdf',
            field=models.FileField(blank=True, upload_to='summarizer_outputs/%Y/%m/'),
        ),
        migrations.AddField(
            model_name='summary',
            name='design',
            field=models.TextField(blank=True),
        ),
    ]
