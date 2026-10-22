from django.urls import path
from . import views

app_name = 'cv_builder'

urlpatterns = [
    # ── Dashboard ──────────────────────────────────────────────
    path('', views.dashboard, name='dashboard'),

    # ── Smart start (documents → resume) ───────────────────────
    path('start/', views.start, name='start'),
    path('start/upload/', views.intake_upload, name='intake_upload'),
    path('start/voice/', views.intake_voice, name='intake_voice'),
    path('start/doc/<int:pk>/remove/', views.intake_remove, name='intake_remove'),
    path('start/<uuid:batch>/review/', views.intake_review, name='intake_review'),
    path('start/<uuid:batch>/create/', views.intake_create, name='intake_create'),

    # ── Resume coach ───────────────────────────────────────────
    path('<int:pk>/coach/', views.coach, name='coach'),
    path('<int:pk>/coach/draft/', views.coach_draft, name='coach_draft'),
    path('<int:pk>/coach/apply/', views.coach_apply, name='coach_apply'),

    # ── Create / Choose template ───────────────────────────────
    path('new/', views.create_resume, name='create_resume'),
    path('new/upload/', views.upload_cv, name='upload_cv'),
    path('new/template/<int:template_id>/', views.create_resume, name='create_resume_with_template'),
    path('<int:pk>/template/', views.choose_template, name='choose_template'),

    # ── Editor sections ────────────────────────────────────────
    path('<int:pk>/edit/', views.edit_resume, name='edit_resume'),
    path('<int:pk>/edit/personal/', views.edit_personal, name='edit_personal'),
    path('<int:pk>/photo/', views.resume_photo, name='resume_photo'),
    path('<int:pk>/edit/experience/', views.edit_experience, name='edit_experience'),
    path('<int:pk>/edit/education/', views.edit_education, name='edit_education'),
    path('<int:pk>/edit/skills/', views.edit_skills, name='edit_skills'),
    path('<int:pk>/edit/certifications/', views.edit_certifications, name='edit_certifications'),
    path('<int:pk>/edit/languages/', views.edit_languages, name='edit_languages'),
    path('<int:pk>/edit/projects/', views.edit_projects, name='edit_projects'),
    path('<int:pk>/edit/social/', views.edit_social, name='edit_social'),

    # ── Delete sub-items ──────────────────────────────────────
    path('<int:pk>/experience/<int:exp_id>/delete/', views.delete_experience, name='delete_experience'),
    path('<int:pk>/education/<int:edu_id>/delete/', views.delete_education, name='delete_education'),
    path('<int:pk>/skill/<int:skill_id>/delete/', views.delete_skill, name='delete_skill'),
    path('<int:pk>/certification/<int:cert_id>/delete/', views.delete_certification, name='delete_certification'),
    path('<int:pk>/language/<int:lang_id>/delete/', views.delete_language, name='delete_language'),
    path('<int:pk>/project/<int:proj_id>/delete/', views.delete_project, name='delete_project'),
    path('<int:pk>/social/<int:link_id>/delete/', views.delete_social, name='delete_social'),

    # ── Preview & Export ───────────────────────────────────────
    path('<int:pk>/preview/', views.preview_resume, name='preview_resume'),
    path('<int:pk>/preview/live/', views.preview_live, name='preview_live'),
    path('<int:pk>/design/', views.design_update, name='design_update'),
    path('<int:pk>/design/shuffle/', views.design_shuffle, name='design_shuffle'),
    path('<int:pk>/design/ai/', views.design_ai, name='design_ai'),
    path('<int:pk>/design/fit/', views.design_fit, name='design_fit'),
    path('<int:pk>/preview/template/<int:template_id>/', views.preview_resume, name='preview_resume_with_template'),
    path('<int:pk>/preview/template/<int:template_id>/document/', views.preview_resume_document, name='preview_resume_document'),
    path('<int:pk>/pdf/', views.export_pdf, name='export_pdf'),
    path('<int:pk>/pdf/template/<int:template_id>/', views.export_pdf, name='export_pdf_with_template'),
    path('<int:pk>/duplicate/', views.duplicate_resume, name='duplicate_resume'),
    path('<int:pk>/rename/', views.rename_resume, name='rename_resume'),
    path('<int:pk>/delete/', views.delete_resume, name='delete_resume'),
    path('<int:pk>/toggle-public/', views.toggle_public, name='toggle_public'),

    # ── Public view ───────────────────────────────────────────
    path('public/<slug:slug>/', views.public_resume, name='public_resume'),
    path('public/<slug:slug>/photo/', views.public_resume_photo, name='public_resume_photo'),

    # ── AI endpoints (AJAX) ──────────────────────────────────
    path('ai/generate-summary/', views.ai_generate_summary, name='ai_generate_summary'),
    path('ai/generate-headline/', views.ai_generate_headline, name='ai_generate_headline'),
    path('ai/generate-exp-desc/', views.ai_generate_exp_desc, name='ai_generate_exp_desc'),
    path('ai/generate-proj-desc/', views.ai_generate_proj_desc, name='ai_generate_proj_desc'),
    path('ai/suggest-skills/', views.ai_suggest_skills, name='ai_suggest_skills'),
    path('ai/ats-score/', views.ai_ats_score, name='ai_ats_score'),
    path('ai/jd-match/', views.ai_jd_match, name='ai_jd_match'),
    path('ai/rewrite/', views.ai_rewrite, name='ai_rewrite'),
    path('ai/cover-letter/', views.ai_cover_letter, name='ai_cover_letter'),
    path('ai/skills-gap/', views.ai_skills_gap, name='ai_skills_gap'),
    path('ai/interview-questions/', views.ai_interview_questions, name='ai_interview_questions'),

    # ── Resume actions ───────────────────────────────────────────────────
    path('<int:pk>/translate/', views.translate_resume, name='translate_resume'),
    path('<int:pk>/reorder-sections/', views.reorder_sections, name='reorder_sections'),

    # ── LinkedIn import ──────────────────────────────────────────────────
    path('new/linkedin/', views.import_linkedin, name='import_linkedin'),

    # ── Public QR code ──────────────────────────────────────────────────
    path('public/<slug:slug>/qr/', views.public_resume_qr, name='public_resume_qr'),
]
