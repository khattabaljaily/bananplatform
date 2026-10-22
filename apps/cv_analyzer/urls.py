from django.urls import path
from . import views

app_name = 'cv_analyzer'

urlpatterns = [
    path('',            views.analyze_view, name='analyze'),
    path('<int:pk>/do/', views.do_analyze,  name='do_analyze'),
    path('<int:pk>/status/', views.status_view, name='status'),
    path('<int:pk>/',    views.result_view, name='result'),
    path('<int:pk>/pdf/', views.pdf_view,   name='pdf'),
    path('history/',     views.history_view, name='history'),
]
