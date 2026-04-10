from django.urls import path

from . import views

app_name = 'core'

urlpatterns = [
    path('', views.home, name='home'),
    path('dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('dashboard/cv-builder/', views.admin_cv_builder, name='admin_cv_builder'),
    path('dashboard/users/', views.admin_users_points, name='admin_users_points'),
    path('dashboard/cv/<int:pk>/preview/', views.admin_preview_resume, name='admin_preview_resume'),
    path('dashboard/cv/<int:pk>/preview/template/<int:template_id>/', views.admin_preview_resume, name='admin_preview_resume_with_template'),
    path('dashboard/cv/<int:pk>/preview/template/<int:template_id>/document/', views.admin_preview_resume_document, name='admin_preview_resume_document'),
]
