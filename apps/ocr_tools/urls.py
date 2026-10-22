from django.urls import path

from . import views

app_name = 'ocr_tools'

urlpatterns = [
    path('', views.extract_view, name='extract'),
    path('<int:pk>/do/', views.do_extract_view, name='do_extract'),
    path('<int:pk>/status/', views.status_view, name='status'),
    path('<int:pk>/', views.result_view, name='result'),
    path('<int:pk>/download/', views.download_view, name='download'),
    path('<int:pk>/download/<str:fmt>/', views.download_view, name='download_as'),
    path('history/', views.history_view, name='history'),
    path('history/clear/', views.clear_history_view, name='clear_history'),
]
