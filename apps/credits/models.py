from django.db import models
from django.conf import settings
from django.db.models import F
from django.utils.translation import gettext_lazy as _
from django.utils import timezone


# Default cost map: service_key → (display name, base points). 1 point = $0.001; the smallest price is $0.1 (100 points).
SERVICE_COST_DEFAULTS = {
    'summary':             (_('Generate Summary'),            100),
    'headline':            (_('Generate Headline'),           100),
    'exp_description':     (_('Experience Description'),      100),
    'proj_description':    (_('Project Description'),         100),
    'skill_suggestions':   (_('Suggest Skills'),              100),
    'ats_score':           (_('ATS Score'),                  200),
    'ats_improve':         (_('ATS Improvement'),            200),
    'jd_match':            (_('JD Match'),                   200),
    'rewrite':             (_('Rewrite Text'),                100),
    'cover_letter':        (_('Cover Letter'),               500),
    'skills_gap':          (_('Skills Gap Analysis'),        200),
    'interview_questions': (_('Interview Questions'),        500),
    'translate':           (_('Translate Document'),         None),  # document services: a dense page (docai_bridge)
    'translate_pdf':       (_('Translate Document – formatted PDF'), None),
    'translate_premium':   (_('Translate Document – premium (original design)'), None),
    'translate_resume':    (_('Translate Resume'),           1000),
    'upload_cv':           (_('Upload & Parse CV'),          200),
    'design_ai':           (_('AI design pick'),                  100),
    'coach_polish':        (_('Resume coach – write from your answers'), 100),
    'intake_voice':        (_('Voice note – build from speech'), 1000),
    'intake_vision':       (_('Read a photo or scan with AI'),   500),
    'intake_doc':          (_('Read a document (smart start)'), 200),
    'generate_contract':   (_('Generate Contract'),          2000),
    'cv_analyze':          (_('CV Analysis'),                1000),
    'summarize':           (_('Summarize Document'),          None),
    'summarize_pdf':       (_('Summarize Document – formatted PDF'), None),
    'summarize_premium':   (_('Summarize Document – premium'), None),
    'compare':             (_('Compare Devices'),            1000),
    'car_compare':         (_('Compare Cars'),               1000),
    'ocr_extract':         (_('OCR to Editable Text'),        None),
    'pdf_to_word_cleaner': (_('PDF to Word Cleaner'),        None),
    'pdf_cleaner_premium': (_('PDF to Word – premium (original design)'), None),
}


def default_cost(service_key: str) -> int:
    """The default price in points: a document service's comes from enjaz-docai (the price of a dense page)."""
    name_cost = SERVICE_COST_DEFAULTS.get(service_key)
    if name_cost is None:
        return 5
    if name_cost[1] is None:
        from .docai_bridge import page_price_points
        return page_price_points(service_key)
    return name_cost[1]


class PointsConfig(models.Model):
    """Singleton: global credits / pricing configuration."""
    points_per_dollar = models.PositiveIntegerField(
        default=1000,
        verbose_name=_('Points per Dollar'),
        help_text=_('How many points equal 1 USD.  e.g. 1000 → $1 = 1000 pts'),
    )
    new_user_gift = models.PositiveIntegerField(
        default=1000,
        verbose_name=_('New User Gift'),
        help_text=_('Points given automatically to every newly registered user.'),
    )

    class Meta:
        verbose_name = _('Points Configuration')

    def save(self, *args, **kwargs):
        self.pk = 1  # enforce singleton
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return f'PointsConfig: {self.points_per_dollar} pts/$'


class UserCredits(models.Model):
    """Per-user point balance and exemption flags."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='credits',
    )
    balance = models.IntegerField(default=0, verbose_name=_('Balance'))
    # The money the balance is in: it counts THOUSANDTHS of this currency (USD for Enjaz/JOVIA customers, QAR for Banan's).
    # Fixed when the account is created by the operator that serves it; never changed by hand once there are payments.
    currency = models.CharField(max_length=3, default='USD', verbose_name=_('Currency'))
    is_exempt = models.BooleanField(
        default=False,
        verbose_name=_('Exempt'),
        help_text=_('User is never charged points for any AI service.'),
    )
    free_until = models.DateTimeField(
        null=True, blank=True,
        verbose_name=_('Free Until'),
        help_text=_('User has unlimited free access until this datetime.'),
    )

    class Meta:
        verbose_name = _('User Credits')
        verbose_name_plural = _('User Credits')

    def __str__(self):
        return f'{self.user.username}: {self.balance} pts'

    @property
    def is_free_now(self):
        if self.is_exempt:
            return True
        if self.free_until and self.free_until > timezone.now():
            return True
        return False

    def can_afford(self, cost: int) -> bool:
        return self.is_free_now or self.balance >= cost

    def deduct(self, cost: int, service_key: str = '', description: str = '') -> bool:
        """Deduct points; skip silently if user is free. Returns True on success."""
        if self.is_free_now:
            return True
        if self.balance < cost:
            return False
        self.balance -= cost
        self.save(update_fields=['balance'])
        PointsTransaction.objects.create(
            user=self.user,
            delta=-cost,
            action=PointsTransaction.ACTION_AI_SERVICE,
            service_key=service_key,
            description=description,
        )
        return True

    def add(self, amount: int, description: str = '', action: str = 'admin_grant'):
        """Add points to balance atomically."""
        UserCredits.objects.filter(pk=self.pk).update(balance=F('balance') + amount)
        self.refresh_from_db(fields=['balance'])  # keep instance in sync
        PointsTransaction.objects.create(
            user=self.user,
            delta=amount,
            action=action,
            description=description,
        )


class PointsTransaction(models.Model):
    ACTION_RECHARGE    = 'recharge'
    ACTION_AI_SERVICE  = 'ai_service'
    ACTION_ADMIN_GRANT = 'admin_grant'
    ACTION_REFUND      = 'refund'
    ACTION_GIFT        = 'gift'

    ACTION_CHOICES = [
        (ACTION_RECHARGE,    _('Recharge')),
        (ACTION_AI_SERVICE,  _('AI Service')),
        (ACTION_ADMIN_GRANT, _('Top Up')),
        (ACTION_REFUND,      _('Refund')),
        (ACTION_GIFT,        _('Welcome Gift')),
    ]

    user        = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='points_transactions',
    )
    delta       = models.IntegerField(verbose_name=_('Points'))
    action      = models.CharField(max_length=20, choices=ACTION_CHOICES)
    service_key = models.CharField(max_length=30, blank=True)
    description = models.TextField(blank=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = _('Points Transaction')
        verbose_name_plural = _('Points Transactions')

    def __str__(self):
        sign = '+' if self.delta >= 0 else ''
        return f'{self.user.username}: {sign}{self.delta} ({self.action})'


class ServiceCost(models.Model):
    """Configurable point cost for each AI service action."""
    service_key  = models.CharField(max_length=30, unique=True, verbose_name=_('Service Key'))
    service_name = models.CharField(max_length=120, verbose_name=_('Service Name'))
    base_cost    = models.PositiveIntegerField(default=5, verbose_name=_('Cost (Points)'))

    class Meta:
        ordering = ['service_key']
        verbose_name = _('Service Cost')
        verbose_name_plural = _('Service Costs')

    def __str__(self):
        return f'{self.service_name}: {self.base_cost} pts (floor {self.floor_cost})'

    @classmethod
    def ensure_defaults(cls):
        """Ensure all default service-cost rows exist without overwriting custom admin values."""
        for key, (name, _cost) in SERVICE_COST_DEFAULTS.items():
            cls.objects.get_or_create(
                service_key=key,
                defaults={'service_name': name, 'base_cost': default_cost(key)},
            )

    @property
    def floor_cost(self):
        """Minimum price (points) that covers the worst case + failures + fees + margin, or None if unlimited-risk."""
        from . import pricing
        return pricing.floor_points(self.service_key)

    @property
    def effective_cost(self) -> int:
        """What users are really charged per unit: the configured price, never below the floor."""
        from . import edition, pricing
        if edition.is_gulf():
            return edition.gulf_cost(self.service_key)
        return pricing.effective_points(self.service_key, self.base_cost)

    @classmethod
    def get_cost(cls, service_key: str, units: int = 1) -> int:
        """
        Price in points for `units` of the service (never below the guaranteed floor).
        Multi-unit services (limits.Limit.max_units > 1, e.g. translation chunks) cost the larger of the
        configured price and units × the per-unit floor, so a big job can never be undercharged.
        """
        from . import edition, limits, pricing
        if edition.is_gulf():                       # the Gulf edition has its own list, in whole riyals (edition.py)
            return edition.gulf_cost(service_key, units)
        defaults = SERVICE_COST_DEFAULTS.get(service_key)
        fallback = default_cost(service_key)
        if defaults:
            cls.objects.get_or_create(
                service_key=service_key,
                defaults={'service_name': defaults[0], 'base_cost': fallback},
            )
        try:
            base = cls.objects.get(service_key=service_key).base_cost
        except cls.DoesNotExist:
            base = fallback
        limit = limits.for_service(service_key)
        floor = pricing.floor_points(service_key)
        if floor is None:
            return base
        if limit.per_unit:
            return max(base, floor) * max(1, units)
        if limit.max_units > 1:
            return max(base, floor * max(1, units))
        return max(base, floor)


class AIUsage(models.Model):
    """One row per LLM call: real provider cost vs. points charged to the user."""
    user           = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='ai_usage',
    )
    service_key    = models.CharField(max_length=30, blank=True, db_index=True)
    model          = models.CharField(max_length=60)
    prompt_tokens  = models.PositiveIntegerField(default=0)
    cache_hit_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    audio_seconds  = models.PositiveIntegerField(default=0, help_text='Speech-to-text: seconds of audio processed')
    cost_usd       = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    points_charged = models.PositiveIntegerField(default=0)
    success        = models.BooleanField(default=True)
    created_at     = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = _('AI Usage')
        verbose_name_plural = _('AI Usage')

    def __str__(self):
        return f'{self.service_key or "-"} {self.model} ${self.cost_usd}'

    @property
    def total_tokens(self):
        return self.prompt_tokens + self.completion_tokens


class TopUp(models.Model):
    """One online balance purchase (Stripe Checkout, or SADAD for riyal accounts). Credited exactly once, only after a verified payment."""
    STATUS_PENDING   = 'pending'
    STATUS_PAID      = 'paid'
    STATUS_FAILED    = 'failed'
    STATUS_EXPIRED   = 'expired'
    STATUS_PARTIAL   = 'partially_refunded'
    STATUS_REFUNDED  = 'refunded'
    STATUS_DISPUTED  = 'disputed'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'), (STATUS_PAID, 'Paid'), (STATUS_FAILED, 'Failed'), (STATUS_EXPIRED, 'Expired'),
        (STATUS_PARTIAL, 'Partially refunded'), (STATUS_REFUNDED, 'Refunded'), (STATUS_DISPUTED, 'Disputed'),
    ]

    PROVIDER_STRIPE = 'stripe'
    # PayPal was removed as a payment option; its choice and fields stay so past PayPal top-ups keep their records.
    PROVIDER_PAYPAL = 'paypal'
    PROVIDER_SADAD  = 'sadad'      # Qatar riyals (Banan); its ORDER_ID is kept in stripe_session_id, its transaction number in payment_intent
    PROVIDER_CHOICES = [(PROVIDER_STRIPE, 'Stripe'), (PROVIDER_PAYPAL, 'PayPal'), (PROVIDER_SADAD, 'SADAD')]

    user              = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='topups')
    provider          = models.CharField(max_length=10, choices=PROVIDER_CHOICES, default=PROVIDER_STRIPE)
    # For PayPal top-ups this holds a unique placeholder ("paypal-<uuid>"); the real ids are below.
    stripe_session_id = models.CharField(max_length=255, unique=True)
    paypal_order_id   = models.CharField(max_length=64, unique=True, null=True, blank=True)
    paypal_capture_id = models.CharField(max_length=64, blank=True, db_index=True)
    paypal_refund_ids = models.TextField(blank=True, help_text='Space-separated PayPal refund ids already applied')
    payment_intent    = models.CharField(max_length=255, blank=True, db_index=True)
    amount_cents      = models.PositiveIntegerField()
    currency          = models.CharField(max_length=3, default='usd')
    # The operator whose account collected this top-up (enjaz-operators): counted in its monthly settlement. Every
    # top-up so far went through JOVIA SAT's Stripe account, the platform's operator.
    operator          = models.CharField(max_length=20, default='banan', db_index=True)
    # The country the payer's connection came from (Cloudflare's CF-IPCountry), kept as a record next to the card/payment country.
    ip_country        = models.CharField(max_length=2, blank=True)
    points            = models.PositiveIntegerField(help_text='Balance added when paid (1 point = $0.001)')
    refunded_cents    = models.PositiveIntegerField(default=0)
    points_taken_back = models.PositiveIntegerField(default=0, help_text='Points removed because of refunds/disputes')
    status            = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    note              = models.TextField(blank=True)
    created_at        = models.DateTimeField(auto_now_add=True)
    paid_at           = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user} ${self.amount_cents / 100:.2f} {self.status}'

    @property
    def amount_major(self):
        """The amount in whole currency units (dollars or riyals)."""
        return self.amount_cents / 100

    @property
    def amount_usd(self):
        return self.amount_cents / 100

    @property
    def refunded_usd(self):
        return self.refunded_cents / 100
