from django.contrib import admin
from django.urls import path, include
from django.conf.urls.i18n import i18n_patterns
from django.views.generic import RedirectView

urlpatterns = [
    path('i18n/', include('django.conf.urls.i18n')),
    path('ddQ9r/', admin.site.urls),
]

urlpatterns += i18n_patterns(
    path('ddQ9r/', RedirectView.as_view(pattern_name='admin:index', permanent=False)),
    path('accounts/', include('apps.accounts.urls', namespace='accounts')),
    path('', include('apps.encryption_tool.urls', namespace='encryption_tool')),
    path('tools/qr/', include('apps.qrtool.urls', namespace='qrtool')),
    path('tools/surveys/', include('apps.surveys.urls', namespace='surveys')),
    path('tools/todo/', include('apps.todo.urls', namespace='todo')),
)
