from django.urls import path

from . import pwa, seo, views

app_name = 'core'

urlpatterns = [
    path('manifest.webmanifest', pwa.manifest, name='pwa_manifest'),
    path('sw.js', pwa.service_worker, name='pwa_sw'),
    path('offline/', pwa.offline, name='pwa_offline'),
    path('robots.txt', seo.robots_txt, name='robots_txt'),
    path('sitemap.xml', seo.sitemap_xml, name='sitemap_xml'),
    path('', views.home, name='home'),
    path('about/', views.about, name='about'),
    path('contact/', views.contact, name='contact'),
    path('terms/', views.terms, name='terms'),
    path('privacy/', views.privacy, name='privacy'),
    path('refund-policy/', views.refund_policy, name='refund_policy'),
    path('dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('dashboard/apps/', views.admin_apps_center, name='admin_apps_center'),
    path('dashboard/apps/<str:app_key>/', views.admin_apps_center_records, name='admin_apps_center_records'),
    path('dashboard/activity/', views.admin_activity_center, name='admin_activity_center'),
    path('dashboard/activity/<int:user_id>/', views.admin_activity_user_timeline, name='admin_activity_user_timeline'),
    path('dashboard/system/', views.admin_system_center, name='admin_system_center'),
    path('dashboard/insights/', views.admin_insights_center, name='admin_insights_center'),
    path('dashboard/users/', views.admin_users_points, name='admin_users_points'),
    path('dashboard/payments/', views.admin_payments, name='admin_payments'),
    path('dashboard/cv/<int:pk>/preview/', views.admin_preview_resume, name='admin_preview_resume'),
    path('dashboard/cv/<int:pk>/preview/template/<int:template_id>/', views.admin_preview_resume, name='admin_preview_resume_with_template'),
    path('dashboard/cv/<int:pk>/preview/template/<int:template_id>/document/', views.admin_preview_resume_document, name='admin_preview_resume_document'),
]
