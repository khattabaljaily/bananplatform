from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('translator', '0008_alter_chatmessage_id_alter_chatpairkey_id_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='EncryptedNote',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=120, verbose_name='العنوان')),
                ('category', models.CharField(choices=[('personal', 'Personal'), ('work', 'Work'), ('ideas', 'Ideas')], default='personal', max_length=20, verbose_name='التصنيف')),
                ('encrypted_content', models.TextField(verbose_name='المحتوى المشفر')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='وقت الإنشاء')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='آخر تحديث')),
            ],
            options={
                'verbose_name': 'ملاحظة مشفرة',
                'verbose_name_plural': 'الملاحظات المشفرة',
                'ordering': ['-updated_at'],
            },
        ),
    ]
