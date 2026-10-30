from django.urls import path
from . import views

app_name = 'summarizer'

urlpatterns = [
    path('',                             views.summarize_view, name='summarize'),
    path('<int:pk>/do/',                 views.do_summarize,   name='do_summarize'),
    path('<int:pk>/status/', views.status_view, name='status'),
    path('<int:pk>/',                    views.result_view,    name='result'),
    path('<int:pk>/download/<str:fmt>/', views.download_view,  name='download'),
    path('<int:pk>/preview/',            views.preview_view,   name='preview'),
    path('<int:pk>/pdf/',                views.pdf_view,       name='pdf'),
    path('history/',                     views.history_view,   name='history'),
]
