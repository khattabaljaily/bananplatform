from django.urls import path

from . import views

app_name = 'qrtool'

urlpatterns = [
    path('', views.home, name='home'),
]
