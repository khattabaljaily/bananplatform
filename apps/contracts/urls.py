from django.urls import path
from . import views

app_name = 'contracts'

urlpatterns = [
    path('',                          views.dashboard,        name='dashboard'),
    path('new/',                      views.create_contract,  name='create'),
    path('<int:pk>/edit/',            views.edit_contract,    name='edit'),
    path('<int:pk>/generate/',        views.generate_contract, name='generate'),
    path('<int:pk>/generate/status/', views.generation_status, name='generation_status'),
    path('<int:pk>/preview/',         views.preview_contract, name='preview'),
    path('<int:pk>/pdf/',             views.export_pdf,       name='export_pdf'),
    path('<int:pk>/docx/',            views.export_docx,      name='export_docx'),
    path('<int:pk>/delete/',          views.delete_contract,  name='delete'),
    path('<int:pk>/toggle-public/',   views.toggle_public,    name='toggle_public'),
    path('public/<uuid:slug>/',       views.public_contract,  name='public'),
    path('public/<uuid:slug>/pdf/',   views.public_pdf,       name='public_pdf'),
    path('public/<uuid:slug>/docx/',  views.public_docx,      name='public_docx'),
]
