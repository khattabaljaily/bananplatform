from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('translator', '0002_background_jobs'),
    ]

    operations = [
        migrations.AddField(
            model_name='translation',
            name='quality',
            field=models.CharField(choices=[('standard', 'Standard'), ('formatted', 'Formatted PDF'), ('premium', 'Premium')], default='standard', max_length=10),
        ),
        migrations.AddField(
            model_name='translation',
            name='page_count',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='translation',
            name='source_file',
            field=models.FileField(blank=True, upload_to='translator_inputs/%Y/%m/'),
        ),
        migrations.AddField(
            model_name='translation',
            name='output_pdf',
            field=models.FileField(blank=True, upload_to='translator_outputs/%Y/%m/'),
        ),
        migrations.AlterField(
            model_name='translation',
            name='original_text',
            field=models.TextField(blank=True),
        ),
    ]
