import uuid
from django.db import models
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class Contract(models.Model):
    # ── Contract types ─────────────────────────────────────────
    # Real-estate
    TYPE_REAL_ESTATE_RENT = 'real_estate_rent'
    TYPE_REAL_ESTATE_SALE = 'real_estate_sale'
    # Vehicle
    TYPE_CAR_SALE         = 'car_sale'
    TYPE_CAR_RENTAL       = 'car_rental'
    # Business / professional
    TYPE_FREELANCE        = 'freelance'
    TYPE_PARTNERSHIP      = 'partnership'
    TYPE_SERVICE          = 'service'
    TYPE_EMPLOYMENT       = 'employment'
    # General
    TYPE_RENTAL           = 'rental'
    TYPE_SALE             = 'sale'
    TYPE_NDA              = 'nda'
    # Custom (unrestricted)
    TYPE_CUSTOM           = 'custom'

    TYPE_CHOICES = [
        # ── Real Estate ──
        (TYPE_REAL_ESTATE_RENT, _('Real Estate Rental Agreement')),
        (TYPE_REAL_ESTATE_SALE, _('Real Estate Sale Contract')),
        # ── Vehicle ──
        (TYPE_CAR_SALE,         _('Car Sale Contract')),
        (TYPE_CAR_RENTAL,       _('Car Rental Agreement')),
        # ── Business / Professional ──
        (TYPE_FREELANCE,        _('Freelance Contract')),
        (TYPE_PARTNERSHIP,      _('Partnership Agreement')),
        (TYPE_SERVICE,          _('Service Agreement')),
        (TYPE_EMPLOYMENT,       _('Employment Contract')),
        # ── General ──
        (TYPE_RENTAL,           _('General Rental Agreement')),
        (TYPE_SALE,             _('General Sale Contract')),
        (TYPE_NDA,              _('Non-Disclosure Agreement (NDA)')),
        # ── Custom ──
        (TYPE_CUSTOM,           _('Custom Contract')),
    ]

    # ── Language ───────────────────────────────────────────────
    LANG_EN = 'en'
    LANG_AR = 'ar'
    LANGUAGE_CHOICES = [
        (LANG_EN, _('English')),
        (LANG_AR, _('Arabic')),
    ]

    # ── Status ─────────────────────────────────────────────────
    STATUS_DRAFT    = 'draft'
    STATUS_COMPLETE = 'complete'
    STATUS_CHOICES  = [
        (STATUS_DRAFT,    _('Draft')),
        (STATUS_COMPLETE, _('Complete')),
    ]

    # ── Fields ─────────────────────────────────────────────────
    user          = models.ForeignKey(User, on_delete=models.CASCADE, related_name='contracts')
    title         = models.CharField(max_length=120)
    contract_type = models.CharField(max_length=20, choices=TYPE_CHOICES, db_index=True)
    language      = models.CharField(max_length=2, choices=LANGUAGE_CHOICES, default=LANG_EN)
    status        = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    is_public     = models.BooleanField(default=False)
    slug          = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    # ── Party A ────────────────────────────────────────────────
    party_a_name    = models.CharField(max_length=120, blank=True, default='', verbose_name=_('Party A – Name'))
    party_a_id      = models.CharField(max_length=60, blank=True, verbose_name=_('Party A – ID / CR Number'))
    party_a_address = models.CharField(max_length=200, blank=True, verbose_name=_('Party A – Address'))

    # ── Party B ────────────────────────────────────────────────
    party_b_name    = models.CharField(max_length=120, blank=True, default='', verbose_name=_('Party B – Name'))
    party_b_id      = models.CharField(max_length=60, blank=True, verbose_name=_('Party B – ID / CR Number'))
    party_b_address = models.CharField(max_length=200, blank=True, verbose_name=_('Party B – Address'))

    # ── Dates ──────────────────────────────────────────────────
    contract_date = models.DateField(null=True, blank=True, verbose_name=_('Contract Date'))

    # ── Type-specific flexible data ────────────────────────────
    details = models.JSONField(default=dict, blank=True)

    # ── AI-generated contract body ─────────────────────────────
    generated_content = models.TextField(blank=True)

    # ── Background generation (apps/contracts/tasks.py) ──────
    GEN_PROCESSING = 'processing'
    GEN_FAILED     = 'failed'
    gen_status     = models.CharField(max_length=10, blank=True)   # '' idle | processing | failed
    gen_error      = models.TextField(blank=True)
    gen_started_at = models.DateTimeField(null=True, blank=True)
    gen_paid       = models.PositiveIntegerField(default=0)        # charged for the generation in progress

    # ── Timestamps ─────────────────────────────────────────────
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.get_contract_type_display()} – {self.title}'

    @property
    def is_generated(self):
        return bool(self.generated_content)

    @property
    def is_generating(self):
        return self.gen_status == self.GEN_PROCESSING
