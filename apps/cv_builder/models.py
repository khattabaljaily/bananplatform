import uuid
from django.db import models
from django.db.models import F
from django.contrib.auth import get_user_model
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ─────────────────────────────────────────────────────
#  Resume Template (القوالب)
# ─────────────────────────────────────────────────────
class ResumeTemplate(models.Model):
    name           = models.CharField(max_length=80)
    slug           = models.SlugField(unique=True)
    description    = models.TextField(blank=True)
    preview_image  = models.ImageField(upload_to='cv_templates/', blank=True, null=True)
    template_file  = models.CharField(max_length=120, help_text='Template filename inside cv_builder/templates/')
    is_active      = models.BooleanField(default=True)
    order          = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return self.name

    @property
    def translated_name(self):
        slug_map = {
            'smart': _('Smart Design'),
            'modern': _('Modern'),
            'executive': _('Executive'),
            'classic': _('Classic'),
            'clean': _('Clean'),
            'sidebar': _('Sidebar'),
            'timeline': _('Timeline'),
        }
        return slug_map.get(self.slug, self.name)

    @property
    def translated_description(self):
        desc_map = {
            'smart': _('A design generated for your profession: colors, fonts and layout adapt to you. Reshuffle anytime.'),
            'modern': _('A clean, modern resume with a purple accent color. ATS-friendly layout.'),
            'executive': _('A polished executive resume with a structured side panel and ATS-friendly layout.'),
            'classic': _('Traditional layout with photo, narrow section-label column on the left, and progress-bar skills.'),
            'clean': _('Bordered header box, bulleted list sections, and progress-bar skills. Crisp and minimal.'),
            'sidebar': _('Photo float with definition-list layout: section labels on the left, content on the right.'),
            'timeline': _('Centered header with single-column timeline design and star-rated languages.'),
        }
        return desc_map.get(self.slug, self.description)


# ─────────────────────────────────────────────────────
#  Resume (السيرة الذاتية الرئيسية)
# ─────────────────────────────────────────────────────
class Resume(models.Model):
    STATUS_DRAFT     = 'draft'
    STATUS_COMPLETE  = 'complete'
    STATUS_ARCHIVED  = 'archived'
    STATUS_CHOICES   = [
        (STATUS_DRAFT,    'Draft'),
        (STATUS_COMPLETE, 'Complete'),
        (STATUS_ARCHIVED, 'Archived'),
    ]
    LANG_EN = 'en'
    LANG_AR = 'ar'
    LANGUAGE_CHOICES = [
        (LANG_EN, _('English')),
        (LANG_AR, _('Arabic')),
    ]

    user             = models.ForeignKey(User, on_delete=models.CASCADE, related_name='resumes')
    title            = models.CharField(max_length=120, help_text='Internal name, e.g. "Software Engineer – Google"')
    target_job_title = models.CharField(max_length=120, blank=True)
    language         = models.CharField(max_length=2, choices=LANGUAGE_CHOICES, default=LANG_EN, db_index=True)
    template         = models.ForeignKey(ResumeTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    status           = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    ats_score        = models.PositiveSmallIntegerField(null=True, blank=True)
    ats_feedback     = models.JSONField(default=dict, blank=True)
    section_order    = models.JSONField(
        default=list,
        blank=True,
        help_text='Custom section display order for the editor (list of slugs)'
    )
    design           = models.JSONField(default=dict, blank=True, help_text='Smart design overrides (see apps/cv_builder/design.py)')
    is_public        = models.BooleanField(default=False)
    slug             = models.SlugField(unique=True, blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)
    updated_at       = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(f"{self.user.pk}-{self.title}")
            slug = base
            counter = 1
            while Resume.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user} – {self.title}"

    @property
    def is_rtl(self):
        return self.language == self.LANG_AR

    @property
    def completion_pct(self):
        """Completion percentage for dashboard progress bar."""
        info = PersonalInfo.objects.filter(resume=self).first()
        checks = [
            bool(info and info.full_name and (info.email or info.phone)),
            bool(info and info.summary),
            self.experiences.exists(),
            self.educations.exists(),
            self.skills.exists(),
            self.languages.exists(),
        ]
        return int(sum(checks) / len(checks) * 100)


# ─────────────────────────────────────────────────────
#  Source documents (files the user uploads to build a resume)
# ─────────────────────────────────────────────────────
class SourceDocument(models.Model):
    TYPE_CV        = 'cv'
    TYPE_ACADEMIC  = 'academic'
    TYPE_COURSE    = 'course'
    TYPE_PASSPORT  = 'passport'
    TYPE_LINKEDIN  = 'linkedin'
    TYPE_VOICE     = 'voice'
    TYPE_OTHER     = 'other'
    TYPE_UNKNOWN   = 'unknown'
    TYPE_CHOICES = [
        (TYPE_CV,       _('Resume / CV')),
        (TYPE_ACADEMIC, _('Academic certificate')),
        (TYPE_COURSE,   _('Course / training certificate')),
        (TYPE_PASSPORT, _('Passport')),
        (TYPE_LINKEDIN, _('LinkedIn profile')),
        (TYPE_VOICE,    _('Voice note')),
        (TYPE_OTHER,    _('Other')),
        (TYPE_UNKNOWN,  _('Not classified yet')),
    ]

    STATUS_UPLOADED  = 'uploaded'
    STATUS_EXTRACTED = 'extracted'
    STATUS_APPLIED   = 'applied'
    STATUS_FAILED    = 'failed'
    STATUS_CHOICES = [
        (STATUS_UPLOADED,  _('Uploaded')),
        (STATUS_EXTRACTED, _('Extracted')),
        (STATUS_APPLIED,   _('Applied to resume')),
        (STATUS_FAILED,    _('Failed')),
    ]

    # Originals are deleted after this many days; extracted data stays with the resume.
    RETENTION_DAYS = 30

    user           = models.ForeignKey(User, on_delete=models.CASCADE, related_name='source_documents')
    resume         = models.ForeignKey(Resume, null=True, blank=True, on_delete=models.SET_NULL, related_name='source_documents')
    batch          = models.UUIDField(null=True, blank=True, db_index=True, help_text='Groups files uploaded together on the Start page')
    file           = models.FileField(upload_to='cv_sources/%Y/%m/', blank=True)
    original_name  = models.CharField(max_length=255)
    mime_type      = models.CharField(max_length=100, blank=True)
    size           = models.PositiveIntegerField(default=0)
    doc_type       = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_UNKNOWN)
    status         = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_UPLOADED)
    extracted_text = models.TextField(blank=True)
    extracted_data = models.JSONField(default=dict, blank=True)
    error          = models.CharField(max_length=255, blank=True)
    file_deleted_at = models.DateTimeField(null=True, blank=True)
    created_at     = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.original_name} ({self.get_doc_type_display()})"

    def purge_file(self, clear_text: bool = True):
        """Delete the uploaded original (and optionally its raw text). Keeps extracted_data."""
        from django.utils import timezone
        if self.file:
            self.file.delete(save=False)
        if clear_text:
            self.extracted_text = ''
        self.file_deleted_at = timezone.now()
        self.save(update_fields=['file', 'extracted_text', 'file_deleted_at'])


class ProvenanceMixin(models.Model):
    """Where a resume item came from: typed by the user, read from a document, or written by AI."""
    ORIGIN_MANUAL   = 'manual'
    ORIGIN_DOCUMENT = 'document'
    ORIGIN_AI       = 'ai'
    ORIGIN_CHOICES = [
        (ORIGIN_MANUAL,   _('Entered manually')),
        (ORIGIN_DOCUMENT, _('From a document')),
        (ORIGIN_AI,       _('Written by AI')),
    ]

    origin = models.CharField(max_length=10, choices=ORIGIN_CHOICES, default=ORIGIN_MANUAL)
    source = models.ForeignKey(
        'cv_builder.SourceDocument', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='+',
    )

    class Meta:
        abstract = True


# ─────────────────────────────────────────────────────
#  Personal Info
# ─────────────────────────────────────────────────────
class PersonalInfo(models.Model):
    resume     = models.OneToOneField(Resume, on_delete=models.CASCADE, related_name='personal_info')
    full_name  = models.CharField(max_length=120)
    headline   = models.CharField(max_length=160, blank=True, help_text='e.g. Senior Software Engineer')
    summary    = models.TextField(blank=True)
    email      = models.EmailField(blank=True)
    phone      = models.CharField(max_length=30, blank=True)
    location   = models.CharField(max_length=120, blank=True)
    website    = models.URLField(blank=True)
    photo      = models.ImageField(upload_to='cv_photos/', blank=True, null=True)

    def __str__(self):
        return self.full_name


# ─────────────────────────────────────────────────────
#  Work Experience
# ─────────────────────────────────────────────────────
class WorkExperience(ProvenanceMixin):
    resume      = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='experiences')
    company     = models.CharField(max_length=120)
    position    = models.CharField(max_length=120)
    location    = models.CharField(max_length=100, blank=True)
    start_date  = models.DateField()
    end_date    = models.DateField(null=True, blank=True)
    is_current  = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    order       = models.PositiveSmallIntegerField(default=0)

    class Meta:
        # Newest first: current job on top, then latest end date, then latest start date.
        ordering = ['-is_current', F('end_date').desc(nulls_first=True), '-start_date', '-pk']

    def __str__(self):
        return f"{self.position} @ {self.company}"


# ─────────────────────────────────────────────────────
#  Education
# ─────────────────────────────────────────────────────
class Education(ProvenanceMixin):
    resume      = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='educations')
    institution = models.CharField(max_length=150)
    degree      = models.CharField(max_length=100)
    field       = models.CharField(max_length=100, blank=True)
    start_date  = models.DateField()
    end_date    = models.DateField(null=True, blank=True)
    grade       = models.CharField(max_length=30, blank=True)
    description = models.TextField(blank=True)
    order       = models.PositiveSmallIntegerField(default=0)

    class Meta:
        # Newest first: ongoing study on top, then latest end date, then latest start date.
        ordering = [F('end_date').desc(nulls_first=True), '-start_date', '-pk']

    def __str__(self):
        return f"{self.degree} – {self.institution}"


# ─────────────────────────────────────────────────────
#  Skill
# ─────────────────────────────────────────────────────
class Skill(ProvenanceMixin):
    LEVEL_CHOICES = [
        (1, _('Beginner')),
        (2, _('Elementary')),
        (3, _('Intermediate')),
        (4, _('Advanced')),
        (5, _('Expert')),
    ]

    CATEGORY_TECHNICAL  = 'technical'
    CATEGORY_SOFT       = 'soft'
    CATEGORY_LANGUAGE   = 'language'
    CATEGORY_OTHER      = 'other'
    CATEGORY_CHOICES    = [
        (CATEGORY_TECHNICAL, _('Technical')),
        (CATEGORY_SOFT,      _('Soft Skills')),
        (CATEGORY_OTHER,     _('Other')),
    ]

    resume   = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='skills')
    name     = models.CharField(max_length=80)
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default=CATEGORY_TECHNICAL)
    level    = models.PositiveSmallIntegerField(choices=LEVEL_CHOICES, default=3)
    order    = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order', 'category', 'name']

    def __str__(self):
        return self.name


# ─────────────────────────────────────────────────────
#  Certification
# ─────────────────────────────────────────────────────
class Certification(ProvenanceMixin):
    resume         = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='certifications')
    name           = models.CharField(max_length=150)
    issuer         = models.CharField(max_length=120)
    issue_date     = models.DateField()
    expiry_date    = models.DateField(null=True, blank=True)
    credential_url = models.URLField(blank=True)
    order          = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['-issue_date', '-pk']

    def __str__(self):
        return f"{self.name} – {self.issuer}"


# ─────────────────────────────────────────────────────
#  Language
# ─────────────────────────────────────────────────────
class Language(ProvenanceMixin):
    LEVEL_CHOICES = [
        ('basic',          _('Basic')),
        ('conversational', _('Conversational')),
        ('professional',   _('Professional')),
        ('native',         _('Native / Bilingual')),
    ]

    resume   = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='languages')
    name     = models.CharField(max_length=60)
    level    = models.CharField(max_length=20, choices=LEVEL_CHOICES, default='professional')
    order    = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f"{self.name} ({self.get_level_display()})"


# ─────────────────────────────────────────────────────
#  Project
# ─────────────────────────────────────────────────────
class Project(ProvenanceMixin):
    resume      = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='projects')
    name        = models.CharField(max_length=120)
    role        = models.CharField(max_length=100, blank=True)
    url         = models.URLField(blank=True)
    start_date  = models.DateField(null=True, blank=True)
    end_date    = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    order       = models.PositiveSmallIntegerField(default=0)

    class Meta:
        # Newest first: ongoing projects on top, then latest end date, then latest start date.
        ordering = [F('end_date').desc(nulls_first=True), F('start_date').desc(nulls_last=True), '-pk']

    def __str__(self):
        return self.name


# ─────────────────────────────────────────────────────
#  Social Link
# ─────────────────────────────────────────────────────
class SocialLink(models.Model):
    PLATFORM_CHOICES = [
        ('linkedin',  'LinkedIn'),
        ('github',    'GitHub'),
        ('twitter',   'Twitter / X'),
        ('portfolio', 'Portfolio'),
        ('behance',   'Behance'),
        ('dribbble',  'Dribbble'),
        ('other',     'Other'),
    ]

    resume   = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='social_links')
    platform = models.CharField(max_length=30, choices=PLATFORM_CHOICES, default='linkedin')
    url      = models.URLField()
    order    = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f"{self.get_platform_display()}: {self.url}"


# ─────────────────────────────────────────────────────
#  AI Log
# ─────────────────────────────────────────────────────
class AILog(models.Model):
    ACTION_SUMMARY       = 'summary'
    ACTION_HEADLINE      = 'headline'
    ACTION_EXP_DESC      = 'exp_description'
    ACTION_SKILL_SUGG    = 'skill_suggestions'
    ACTION_ATS           = 'ats_score'
    ACTION_ATS_IMPROVE   = 'ats_improve'
    ACTION_JD_MATCH      = 'jd_match'
    ACTION_REWRITE       = 'rewrite'
    ACTION_COVER_LETTER  = 'cover_letter'
    ACTION_SKILLS_GAP    = 'skills_gap'
    ACTION_INTERVIEW_QS  = 'interview_questions'
    ACTION_TRANSLATE     = 'translate'

    ACTION_CHOICES = [
        (ACTION_SUMMARY,      'Generate Summary'),
        (ACTION_HEADLINE,     'Generate Headline'),
        (ACTION_EXP_DESC,     'Generate Experience Description'),
        (ACTION_SKILL_SUGG,   'Suggest Skills'),
        (ACTION_ATS,          'ATS Score'),
        (ACTION_ATS_IMPROVE,  'ATS Improvement'),
        (ACTION_JD_MATCH,     'JD Match'),
        (ACTION_REWRITE,      'Rewrite Text'),
        (ACTION_COVER_LETTER, 'Generate Cover Letter'),
        (ACTION_SKILLS_GAP,   'Skills Gap Analysis'),
        (ACTION_INTERVIEW_QS, 'Interview Questions'),
        (ACTION_TRANSLATE,    'Translate Resume'),
    ]

    resume     = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name='ai_logs')
    action     = models.CharField(max_length=30, choices=ACTION_CHOICES)
    prompt     = models.TextField()
    response   = models.TextField()
    tokens_used = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.get_action_display()} – {self.resume}"
