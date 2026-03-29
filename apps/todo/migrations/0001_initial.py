from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name='SmartTask',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=180, verbose_name='العنوان')),
                ('description', models.TextField(blank=True, default='', verbose_name='الوصف')),
                ('status', models.CharField(choices=[('todo', 'To Do'), ('in_progress', 'In Progress'), ('done', 'Done')], default='todo', max_length=20, verbose_name='الحالة')),
                ('importance', models.PositiveSmallIntegerField(default=3, verbose_name='الأهمية')),
                ('urgency', models.PositiveSmallIntegerField(default=3, verbose_name='الاستعجال')),
                ('energy', models.CharField(choices=[('low', 'Low'), ('medium', 'Medium'), ('high', 'High')], default='medium', max_length=10, verbose_name='الطاقة')),
                ('progress', models.PositiveSmallIntegerField(default=0, verbose_name='نسبة الإنجاز')),
                ('estimated_minutes', models.PositiveIntegerField(default=30, verbose_name='الوقت المتوقع')),
                ('actual_minutes', models.PositiveIntegerField(default=0, verbose_name='الوقت الفعلي')),
                ('due_date', models.DateField(blank=True, null=True, verbose_name='تاريخ الاستحقاق')),
                ('completed_at', models.DateTimeField(blank=True, null=True, verbose_name='تاريخ الإنجاز')),
                ('is_recurring', models.BooleanField(default=False, verbose_name='مهمة متكررة')),
                ('recurrence_rule', models.CharField(blank=True, default='', max_length=80, verbose_name='قاعدة التكرار')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')),
                ('updated_at', models.DateTimeField(auto_now=True, verbose_name='آخر تحديث')),
            ],
            options={
                'verbose_name': 'مهمة ذكية',
                'verbose_name_plural': 'المهام الذكية',
                'ordering': ['-updated_at'],
            },
        ),
    ]
