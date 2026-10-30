from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pdf_cleaner', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='pdfcleanerjob',
            name='quality',
            field=models.CharField(choices=[('standard', 'Standard'), ('premium', 'Premium')], default='standard', max_length=10),
        ),
        migrations.AddField(
            model_name='pdfcleanerjob',
            name='page_count',
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='pdfcleanerjob',
            name='output_pdf',
            field=models.FileField(blank=True, upload_to='pdf_cleaner/previews/%Y/%m/%d/'),
        ),
        migrations.AddField(
            model_name='pdfcleanerjob',
            name='started_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='pdfcleanerjob',
            name='status',
            field=models.CharField(choices=[('pending', 'Pending'), ('processing', 'Processing'), ('complete', 'Complete'), ('failed', 'Failed')], default='pending', max_length=10),
        ),
    ]
