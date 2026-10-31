from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('cv_analyzer', '0002_background_jobs'),
    ]

    operations = [
        migrations.AlterField(
            model_name='cvanalysis',
            name='output_lang',
            field=models.CharField(choices=[('en', 'English'), ('ar', 'العربية'), ('tr', 'Türkçe'), ('de', 'Deutsch'), ('fr', 'Français'), ('es', 'Español'), ('pt', 'Português'), ('it', 'Italiano'), ('ru', 'Русский'), ('zh-hans', '简体中文'), ('ja', '日本語'), ('ko', '한국어'), ('hi', 'हिन्दी'), ('id', 'Bahasa Indonesia'), ('fa', 'فارسی'), ('am', 'አማርኛ')], default='ar', max_length=10),
        ),
    ]
