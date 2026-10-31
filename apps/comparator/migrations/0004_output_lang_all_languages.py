from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('comparator', '0003_remove_comparison_image_a_and_more'),
    ]

    operations = [
        migrations.AlterField(
            model_name='comparison',
            name='output_lang',
            field=models.CharField(choices=[('en', 'English'), ('ar', 'العربية'), ('tr', 'Türkçe'), ('de', 'Deutsch'), ('fr', 'Français'), ('es', 'Español'), ('pt', 'Português'), ('it', 'Italiano'), ('ru', 'Русский'), ('zh-hans', '简体中文'), ('ja', '日本語'), ('ko', '한국어'), ('hi', 'हिन्दी'), ('id', 'Bahasa Indonesia'), ('fa', 'فارسی'), ('am', 'አማርኛ')], default='ar', max_length=10),
        ),
    ]
