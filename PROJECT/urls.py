from django.conf import settings
from django.contrib import admin
from django.urls import include, path

handler400 = 'PROJECT.error_views.bad_request'
handler403 = 'PROJECT.error_views.permission_denied'
handler404 = 'PROJECT.error_views.page_not_found'
handler500 = 'PROJECT.error_views.server_error'

urlpatterns = [
    path('i18n/', include('django.conf.urls.i18n')),
    path('', include('apps.core.urls')),
    path('auth/', include('apps.accounts.urls')),
    path('cv/', include('apps.cv_builder.urls', namespace='cv_builder')),
    path('contracts/', include('apps.contracts.urls', namespace='contracts')),
    path('credits/', include('apps.credits.urls', namespace='credits')),
    path('translate/', include('apps.translator.urls', namespace='translator')),
    path('summarize/', include('apps.summarizer.urls', namespace='summarizer')),
    path('compare/',    include('apps.comparator.urls',  namespace='comparator')),
    path('car-compare/', include('apps.car_comparator.urls', namespace='car_comparator')),
    path('ocr/', include('apps.ocr_tools.urls', namespace='ocr_tools')),
    path('pdf-cleaner/', include('apps.pdf_cleaner.urls', namespace='pdf_cleaner')),
    path('cv-analyze/', include('apps.cv_analyzer.urls',  namespace='cv_analyzer')),
    path(f"{settings.SECRET_URL_PREFIX}/", admin.site.urls),
]

# Uploaded files under MEDIA_ROOT are private: they are served only through views that check
# who is asking (downloads, resume photos), never as a public /media/ folder.
