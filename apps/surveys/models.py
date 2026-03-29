import uuid

from django.db import models
from django.utils.text import slugify


class Survey(models.Model):
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='surveys', verbose_name='المستخدم')
    title = models.CharField(max_length=180, verbose_name='العنوان')
    description = models.TextField(blank=True, default='', verbose_name='الوصف')
    public_slug = models.SlugField(max_length=50, unique=True, editable=False, verbose_name='الرابط العام')
    is_active = models.BooleanField(default=True, verbose_name='نشط')
    allow_anonymous = models.BooleanField(default=True, verbose_name='يسمح بالرد بدون حساب')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='آخر تحديث')

    class Meta:
        verbose_name = 'استبيان'
        verbose_name_plural = 'الاستبيانات'
        ordering = ['-updated_at']

    def save(self, *args, **kwargs):
        if not self.public_slug:
            base = slugify(self.title)[:24] or 'survey'
            self.public_slug = f"{base}-{uuid.uuid4().hex[:8]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class SurveyQuestion(models.Model):
    TYPE_TEXT = 'text'
    TYPE_LONG_TEXT = 'textarea'
    TYPE_SINGLE = 'single'
    TYPE_MULTIPLE = 'multiple'
    TYPE_RATING = 'rating'
    TYPE_BOOLEAN = 'boolean'

    TYPE_CHOICES = [
        (TYPE_TEXT, 'Short text'),
        (TYPE_LONG_TEXT, 'Long text'),
        (TYPE_SINGLE, 'Single choice'),
        (TYPE_MULTIPLE, 'Multiple choice'),
        (TYPE_RATING, 'Rating'),
        (TYPE_BOOLEAN, 'Yes / No'),
    ]

    survey = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name='questions', verbose_name='الاستبيان')
    prompt = models.CharField(max_length=255, verbose_name='السؤال')
    help_text = models.CharField(max_length=255, blank=True, default='', verbose_name='نص مساعد')
    question_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_TEXT, verbose_name='نوع السؤال')
    is_required = models.BooleanField(default=True, verbose_name='إجباري')
    sort_order = models.PositiveIntegerField(default=1, verbose_name='الترتيب')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')

    class Meta:
        verbose_name = 'سؤال'
        verbose_name_plural = 'الأسئلة'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.prompt


class SurveyChoice(models.Model):
    question = models.ForeignKey(SurveyQuestion, on_delete=models.CASCADE, related_name='choices', verbose_name='السؤال')
    text = models.CharField(max_length=180, verbose_name='الخيار')
    sort_order = models.PositiveIntegerField(default=1, verbose_name='الترتيب')

    class Meta:
        verbose_name = 'خيار'
        verbose_name_plural = 'الخيارات'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.text


class SurveyResponse(models.Model):
    survey = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name='responses', verbose_name='الاستبيان')
    submitted_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='survey_responses', verbose_name='تم بواسطة')
    respondent_name = models.CharField(max_length=120, blank=True, default='', verbose_name='اسم المشارك')
    respondent_email = models.EmailField(blank=True, default='', verbose_name='البريد الإلكتروني')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإرسال')

    class Meta:
        verbose_name = 'رد'
        verbose_name_plural = 'الردود'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.survey.title} #{self.pk}"


class SurveyAnswer(models.Model):
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name='answers', verbose_name='الرد')
    question = models.ForeignKey(SurveyQuestion, on_delete=models.CASCADE, related_name='answers', verbose_name='السؤال')
    text_answer = models.TextField(blank=True, default='', verbose_name='الإجابة النصية')
    selected_choices = models.JSONField(default=list, blank=True, verbose_name='الخيارات المحددة')

    class Meta:
        verbose_name = 'إجابة'
        verbose_name_plural = 'الإجابات'

    def __str__(self):
        return f"{self.question.prompt}"
