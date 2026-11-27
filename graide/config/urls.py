from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("", include("grading.urls")),
]

if settings.DEBUG:  # development only; static() is a no-op when DEBUG is off
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
