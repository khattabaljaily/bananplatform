from django.urls import path
from . import views

app_name = 'translator'

urlpatterns = [
    path('',                            views.translate_view, name='translate'),
    path('<int:pk>/do/',                views.do_translate,   name='do_translate'),
    path('<int:pk>/status/',            views.status_view,    name='status'),
    path('<int:pk>/',                   views.result_view,    name='result'),
    path('<int:pk>/download/<str:fmt>/', views.download_view,  name='download'),
    path('<int:pk>/preview/',           views.preview_view,   name='preview'),
    path('history/',                    views.history_view,   name='history'),
]
