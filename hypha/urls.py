import djp
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from two_factor.urls import urlpatterns as tf_urls
from wagtail import urls as wagtail_urls
from wagtail.admin import urls as wagtailadmin_urls
from wagtail.contrib.sitemaps.views import sitemap
from wagtail.documents import urls as wagtaildocs_urls
from wagtail.images.views.serve import ServeView

from hypha.apply.dashboard import urls as dashboard_urls
from hypha.apply.users.urls import urlpatterns as user_urls
from hypha.apply.users.views import (
    BackupTokensView,
    TWOFADisableView,
    TWOFASetupView,
    become,
    login_redirect_view,
)
from hypha.apply.utils.views import custom_wagtail_page_delete
from hypha.home.views import home

from .api import urls as api_urls
from .health import health

urlpatterns = [
    path("", home, name="home"),
    path("apply/", include("hypha.apply.funds.urls", "apply")),
    path("activity/", include("hypha.apply.activity.urls", "activity")),
    path("api/", include(api_urls)),
    path("todo/", include("hypha.apply.todo.urls", "todo")),
    # Replace the Wagtail and Django admin login views, they do not handle 2FA.
    # These must come before the admin url includes to shadow their login views.
    path("admin/login/", login_redirect_view),
    path("_util/login/", login_redirect_view),
    path("django-admin/login/", login_redirect_view),
    path("django-admin/", admin.site.urls),
    path("admin/pages/<int:page_id>/delete/", custom_wagtail_page_delete),
    path("admin/", include(wagtailadmin_urls)),
    path("documents/", include(wagtaildocs_urls)),
    path("dashboard/", include(dashboard_urls)),
    path("sitemap.xml", sitemap),
    path("upload/", include("django_file_form.tus.urls")),
    path(
        "", include("social_django.urls", namespace=settings.SOCIAL_AUTH_URL_NAMESPACE)
    ),
    # Replace the two factor login view, it lacks rate limiting.
    path("account/login/", login_redirect_view),
    # Replace these two factor views with the stricter Hypha ones.
    # These must come before the two factor include to shadow its views.
    path("account/two_factor/setup/", TWOFASetupView.as_view()),
    path("account/two_factor/disable/", TWOFADisableView.as_view()),
    path("account/two_factor/backup/tokens/", BackupTokensView.as_view()),
    path("", include(tf_urls, "two_factor")),
    path("", include((user_urls, "users"))),
    path("health/", health, name="health"),
]

if settings.LANGUAGE_SWITCHER:
    urlpatterns = [
        path("i18n/", include("django.conf.urls.i18n")),
    ] + urlpatterns

if settings.HIJACK_ENABLE:
    urlpatterns = [
        path("hijack/", include("hijack.urls", "hijack")),
        path("account/become/", become, name="hijack-become"),
    ] + urlpatterns

if settings.DEBUG:
    from django.conf.urls.static import static
    from django.contrib.staticfiles.urls import staticfiles_urlpatterns
    from django.urls import get_callable
    from django.views import defaults as dj_default_views

    # Serve static and media files from development server
    urlpatterns += staticfiles_urlpatterns()
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

    urlpatterns += [
        path(
            "test400/",
            dj_default_views.bad_request,
            kwargs={"exception": Exception("Bad Request!")},
        ),
        path(
            "test403/",
            dj_default_views.permission_denied,
            kwargs={"exception": Exception("Permission Denied!")},
        ),
        path("test403_csrf/", get_callable(settings.CSRF_FAILURE_VIEW)),
        path(
            "test404/",
            dj_default_views.page_not_found,
            kwargs={"exception": Exception("Not Found!")},
        ),
        path("test500/", dj_default_views.server_error),
    ]

urlpatterns += [
    re_path(
        r"^images/([^/]*)/(\d*)/([^/]*)/[^/]*$",
        ServeView.as_view(),
        name="wagtailimages_serve",
    ),
]

# Load urls from any djp plugins.
urlpatterns += djp.urlpatterns()

# Need to be last.
urlpatterns += [
    path("", include(wagtail_urls)),
]

if settings.DEBUG:
    import debug_toolbar

    urlpatterns = [
        path("__debug__/", include(debug_toolbar.urls)),
        path("__reload__/", include("django_browser_reload.urls")),
    ] + urlpatterns


base_urlpatterns = [*urlpatterns]
