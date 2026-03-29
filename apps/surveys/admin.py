from django.contrib import admin

from .models import Survey, SurveyAnswer, SurveyChoice, SurveyQuestion, SurveyResponse


class SurveyChoiceInline(admin.TabularInline):
    model = SurveyChoice
    extra = 1


class SurveyQuestionInline(admin.StackedInline):
    model = SurveyQuestion
    extra = 0


@admin.register(Survey)
class SurveyAdmin(admin.ModelAdmin):
    list_display = ('title', 'user', 'is_active', 'allow_anonymous', 'created_at')
    list_filter = ('is_active', 'allow_anonymous', 'created_at')
    search_fields = ('title', 'description', 'user__username')
    readonly_fields = ('public_slug', 'created_at', 'updated_at')
    inlines = [SurveyQuestionInline]


@admin.register(SurveyQuestion)
class SurveyQuestionAdmin(admin.ModelAdmin):
    list_display = ('prompt', 'survey', 'question_type', 'is_required', 'sort_order')
    list_filter = ('question_type', 'is_required')
    search_fields = ('prompt', 'survey__title')
    inlines = [SurveyChoiceInline]


@admin.register(SurveyResponse)
class SurveyResponseAdmin(admin.ModelAdmin):
    list_display = ('survey', 'respondent_name', 'respondent_email', 'submitted_by', 'created_at')
    list_filter = ('survey', 'created_at')
    search_fields = ('survey__title', 'respondent_name', 'respondent_email', 'submitted_by__username')
    readonly_fields = ('created_at',)


@admin.register(SurveyAnswer)
class SurveyAnswerAdmin(admin.ModelAdmin):
    list_display = ('question', 'response')
    search_fields = ('question__prompt', 'response__survey__title', 'text_answer')
