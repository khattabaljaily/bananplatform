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
    path('', include('translator.urls', namespace='translator')),
)
