from django.contrib import admin
from .models import (
    ResumeTemplate, Resume, PersonalInfo, WorkExperience,
    Education, Skill, Certification, Language, Project, SocialLink, AILog, SourceDocument
)


class PersonalInfoInline(admin.StackedInline):
    model = PersonalInfo
    extra = 0


class WorkExperienceInline(admin.TabularInline):
    model = WorkExperience
    extra = 0


class EducationInline(admin.TabularInline):
    model = Education
    extra = 0


class SkillInline(admin.TabularInline):
    model = Skill
    extra = 0


@admin.register(ResumeTemplate)
class ResumeTemplateAdmin(admin.ModelAdmin):
    list_display  = ['name', 'slug', 'is_active', 'order']
    list_editable  = ['is_active', 'order']
    prepopulated_fields = {'slug': ('name',)}


@admin.register(Resume)
class ResumeAdmin(admin.ModelAdmin):
    list_display  = ['title', 'user', 'target_job_title', 'status', 'ats_score', 'is_public', 'updated_at']
    list_filter   = ['status', 'is_public', 'template']
    search_fields = ['title', 'user__email', 'target_job_title']
    readonly_fields = ['slug', 'ats_score', 'created_at', 'updated_at']
    inlines       = [PersonalInfoInline, WorkExperienceInline, EducationInline, SkillInline]


@admin.register(AILog)
class AILogAdmin(admin.ModelAdmin):
    list_display  = ['resume', 'action', 'tokens_used', 'created_at']
    list_filter   = ['action']
    readonly_fields = ['resume', 'action', 'prompt', 'response', 'tokens_used', 'created_at']


@admin.register(SourceDocument)
class SourceDocumentAdmin(admin.ModelAdmin):
    list_display  = ['original_name', 'user', 'doc_type', 'status', 'size', 'created_at', 'file_deleted_at']
    list_filter   = ['doc_type', 'status']
    search_fields = ['original_name', 'user__email']
    raw_id_fields = ['user', 'resume']
    # Extracted text may contain personal data: keep it out of the admin form.
    exclude       = ['extracted_text']
