from django.urls import path

from . import views

app_name = 'todo'

urlpatterns = [
    path('', views.home, name='home'),
    path('api/todo/', views.api_todo_list, name='api_todo_list'),
    path('api/todo/create/', views.api_todo_create, name='api_todo_create'),
    path('api/todo/update/', views.api_todo_update, name='api_todo_update'),
    path('api/todo/delete/', views.api_todo_delete, name='api_todo_delete'),
]
