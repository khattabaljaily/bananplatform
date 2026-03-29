from django.urls import path

from . import views

app_name = 'surveys'

urlpatterns = [
    path('', views.home, name='home'),
    path('<int:survey_id>/', views.builder, name='builder'),
    path('<int:survey_id>/results/', views.results, name='results'),
    path('f/<slug:slug>/', views.take_survey, name='take'),
]
