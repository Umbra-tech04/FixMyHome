from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.staticfiles.views import serve as serve_static
from django.urls import include, path, re_path
from django.views.i18n import JavaScriptCatalog
from django.views.static import serve as serve_media

from config import pwa
from listings import views as listings_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
    path("sw.js", pwa.service_worker, name="service_worker"),
    path("nincs-internet/", pwa.offline, name="offline"),
    path("", include("accounts.urls")),
    path("", include("listings.urls")),
    path("", include("tickets.urls")),
    path("", listings_views.home, name="home"),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

if settings.DEMO_SERVE_FILES:
    # DEBUG=0 mellett is kiszolgálja a static és a media fájlokat (bemutató alagúthoz, DEMO_SERVE_FILES=1).
    urlpatterns += [
        re_path(
            rf"^{settings.MEDIA_URL.strip('/')}/(?P<path>.*)$",
            serve_media,
            {"document_root": settings.MEDIA_ROOT},
        ),
        re_path(
            rf"^{settings.STATIC_URL.strip('/')}/(?P<path>.*)$",
            serve_static,
            {"insecure": True},
        ),
    ]
