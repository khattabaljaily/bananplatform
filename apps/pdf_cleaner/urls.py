from django.urls import path

from . import views

app_name = 'pdf_cleaner'

urlpatterns = [
    path('', views.clean_view, name='clean'),
    path('<int:pk>/do/', views.do_clean_view, name='do_clean'),
    path('<int:pk>/status/', views.status_view, name='status'),
    path('<int:pk>/preview/', views.preview_view, name='preview'),
    path('<int:pk>/', views.result_view, name='result'),
    path('<int:pk>/download/', views.download_view, name='download'),
    path('history/', views.history_view, name='history'),
    path('history/clear/', views.clear_history_view, name='clear_history'),
]
