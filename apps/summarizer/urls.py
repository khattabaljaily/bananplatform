from django.urls import path
from . import views

app_name = 'summarizer'

urlpatterns = [
    path('',                             views.summarize_view, name='summarize'),
    path('<int:pk>/do/',                 views.do_summarize,   name='do_summarize'),
    path('<int:pk>/',                    views.result_view,    name='result'),
    path('<int:pk>/download/<str:fmt>/', views.download_view,  name='download'),
    path('history/',                     views.history_view,   name='history'),
]
