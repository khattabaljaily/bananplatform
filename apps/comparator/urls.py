from django.urls import path
from . import views

app_name = 'comparator'

urlpatterns = [
    path('',              views.compare_view, name='compare'),
    path('<int:pk>/do/',  views.do_compare,   name='do_compare'),
    path('<int:pk>/',     views.result_view,  name='result'),
    path('<int:pk>/pdf/', views.pdf_view,     name='pdf'),
    path('history/',      views.history_view, name='history'),
    path('history/clear/', views.clear_history_view, name='clear_history'),
]
