from django.db import models
import random
import secrets
import string


class TranslationLog(models.Model):
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='translation_logs', null=True, blank=True, verbose_name="المستخدم")
    original_text = models.TextField(verbose_name="النص الأصلي")
    translated_text = models.TextField(verbose_name="النص المترجم")
    direction = models.CharField(
        max_length=10,
        choices=[('encode', 'عربي → رِماز'), ('decode', 'رِماز → عربي')],
        verbose_name="اتجاه الترجمة"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="وقت الترجمة")

    class Meta:
        verbose_name = "سجل ترجمة"
        verbose_name_plural = "سجل الترجمات"
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.direction}] {self.original_text[:30]}…"


class ChatUser(models.Model):
    display_id = models.CharField(max_length=5, unique=True, verbose_name="الرقم الفريد")
    username = models.CharField(max_length=30, unique=True, verbose_name="اسم المستخدم")
    key_hash = models.CharField(max_length=200, verbose_name="المفتاح المشفر")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاريخ التسجيل")
    last_seen = models.DateTimeField(auto_now=True, verbose_name="آخر ظهور")

    class Meta:
        verbose_name = "مستخدم الدردشة"
        verbose_name_plural = "مستخدمي الدردشة"
        ordering = ['-created_at']

    def __str__(self):
        return f"@{self.username}#{self.display_id}"

    @staticmethod
    def generate_display_id():
        """توليد رقم فريد من 5 خانات"""
        while True:
            display_id = ''.join(random.choices(string.digits, k=5))
            if not ChatUser.objects.filter(display_id=display_id).exists():
                return display_id


class ChatPairKey(models.Model):
    user_one = models.ForeignKey(ChatUser, on_delete=models.CASCADE, related_name='pair_keys_as_one', verbose_name="العضو الأول")
    user_two = models.ForeignKey(ChatUser, on_delete=models.CASCADE, related_name='pair_keys_as_two', verbose_name="العضو الثاني")
    current_key = models.CharField(max_length=40, verbose_name="مفتاح الدردشة الحالي")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="آخر تحديث")

    class Meta:
        verbose_name = "مفتاح دردشة"
        verbose_name_plural = "مفاتيح الدردشة"
        unique_together = ('user_one', 'user_two')
        ordering = ['-updated_at']

    def __str__(self):
        return f"{self.user_one} <-> {self.user_two}: {self.current_key}"

    @staticmethod
    def normalize_pair(user_a, user_b):
        if user_a.id <= user_b.id:
            return user_a, user_b
        return user_b, user_a

    @staticmethod
    def generate_key(length=10):
        alphabet = string.ascii_uppercase + string.digits
        return ''.join(secrets.choice(alphabet) for _ in range(length))


class ChatMessage(models.Model):
    sender = models.ForeignKey(ChatUser, on_delete=models.CASCADE, related_name='sent_messages', verbose_name="المرسل")
    recipient = models.ForeignKey(
        ChatUser,
        on_delete=models.CASCADE,
        related_name='received_messages',
        verbose_name="المستلم",
        null=True,
        blank=True
    )
    content = models.TextField(verbose_name="المحتوى")
    is_encrypted = models.BooleanField(default=False, verbose_name="مشفر؟")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="وقت الإرسال")
    
    class Meta:
        verbose_name = "رسالة"
        verbose_name_plural = "الرسائل"
        ordering = ['created_at']

    def __str__(self):
        target = self.recipient or "unknown"
        return f"{self.sender} -> {target}: {self.content[:50]}..."


class EncryptedNote(models.Model):
    CATEGORY_PERSONAL = 'personal'
    CATEGORY_WORK = 'work'
    CATEGORY_IDEAS = 'ideas'

    CATEGORY_CHOICES = [
        (CATEGORY_PERSONAL, 'Personal'),
        (CATEGORY_WORK, 'Work'),
        (CATEGORY_IDEAS, 'Ideas'),
    ]

    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='encrypted_notes', null=True, blank=True, verbose_name="المستخدم")
    title = models.CharField(max_length=120, blank=True, verbose_name="العنوان")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default=CATEGORY_PERSONAL, verbose_name="التصنيف")
    key_hint = models.CharField(max_length=120, blank=True, default='', verbose_name="تلميح المفتاح")
    encrypted_content = models.TextField(verbose_name="المحتوى المشفر")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="وقت الإنشاء")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="آخر تحديث")

    class Meta:
        verbose_name = "ملاحظة مشفرة"
        verbose_name_plural = "الملاحظات المشفرة"
        ordering = ['-updated_at']

    def __str__(self):
        return self.title
