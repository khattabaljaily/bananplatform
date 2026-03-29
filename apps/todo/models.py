from django.db import models


class SmartTask(models.Model):
    STATUS_TODO = 'todo'
    STATUS_PROGRESS = 'in_progress'
    STATUS_DONE = 'done'

    ENERGY_LOW = 'low'
    ENERGY_MEDIUM = 'medium'
    ENERGY_HIGH = 'high'

    STATUS_CHOICES = [
        (STATUS_TODO, 'To Do'),
        (STATUS_PROGRESS, 'In Progress'),
        (STATUS_DONE, 'Done'),
    ]

    ENERGY_CHOICES = [
        (ENERGY_LOW, 'Low'),
        (ENERGY_MEDIUM, 'Medium'),
        (ENERGY_HIGH, 'High'),
    ]

    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='smart_tasks', null=True, blank=True, verbose_name='المستخدم')
    title = models.CharField(max_length=180, verbose_name='العنوان')
    description = models.TextField(blank=True, default='', verbose_name='الوصف')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_TODO, verbose_name='الحالة')
    importance = models.PositiveSmallIntegerField(default=3, verbose_name='الأهمية')
    urgency = models.PositiveSmallIntegerField(default=3, verbose_name='الاستعجال')
    energy = models.CharField(max_length=10, choices=ENERGY_CHOICES, default=ENERGY_MEDIUM, verbose_name='الطاقة')
    progress = models.PositiveSmallIntegerField(default=0, verbose_name='نسبة الإنجاز')
    estimated_minutes = models.PositiveIntegerField(default=30, verbose_name='الوقت المتوقع')
    actual_minutes = models.PositiveIntegerField(default=0, verbose_name='الوقت الفعلي')
    due_date = models.DateField(null=True, blank=True, verbose_name='تاريخ الاستحقاق')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإنجاز')
    is_recurring = models.BooleanField(default=False, verbose_name='مهمة متكررة')
    recurrence_rule = models.CharField(max_length=80, blank=True, default='', verbose_name='قاعدة التكرار')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='آخر تحديث')

    class Meta:
        verbose_name = 'مهمة ذكية'
        verbose_name_plural = 'المهام الذكية'
        ordering = ['-updated_at']

    def __str__(self):
        return self.title
