from django.urls import path
from . import views

app_name = 'encryption_tool'

urlpatterns = [
    path('', views.home, name='home'),
    path('translate/', views.translate, name='translate'),
    path('notes/', views.notes, name='notes'),
    path('api/translate/', views.api_translate, name='api_translate'),
    path('learn/', views.learn, name='learn'),
    path('practice/', views.practice, name='practice'),
    path('history/', views.history, name='history'),
    path('api/clear-history/', views.clear_history, name='clear_history'),
    path('api/process-file/', views.process_file, name='process_file'),
    path('api/notes/', views.api_notes_list, name='api_notes_list'),
    path('api/notes/set-key/', views.api_notes_set_key, name='api_notes_set_key'),
    path('api/notes/clear-key/', views.api_notes_clear_key, name='api_notes_clear_key'),
    path('api/notes/create/', views.api_notes_create, name='api_notes_create'),
    path('api/notes/decrypt/', views.api_notes_decrypt, name='api_notes_decrypt'),
    path('api/notes/delete/', views.api_notes_delete, name='api_notes_delete'),
]
