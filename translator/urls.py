from django.urls import path
from . import views

app_name = 'translator'

urlpatterns = [
    path('', views.home, name='home'),
    path('translate/', views.translate, name='translate'),
    path('api/translate/', views.api_translate, name='api_translate'),
    path('learn/', views.learn, name='learn'),
    path('practice/', views.practice, name='practice'),
    path('history/', views.history, name='history'),
    path('api/clear-history/', views.clear_history, name='clear_history'),
    path('api/process-file/', views.process_file, name='process_file'),
    
    path('chat/register/', views.chat_register, name='chat_register'),
    path('chat/login/', views.chat_login, name='chat_login'),
    path('chat/logout/', views.chat_logout, name='chat_logout'),
    path('chat/room/', views.chat_room, name='chat_room'),
    path('chat/api/send/', views.chat_send_message, name='chat_send_message'),
    path('chat/api/messages/', views.chat_get_messages, name='chat_get_messages'),
    path('chat/api/clear/', views.chat_clear_messages, name='chat_clear_messages'),
    
    path('admin/chatuser/<int:user_id>/reset-key/', views.admin_reset_user_key, name='admin_reset_user_key'),
]
