import djp
from django.urls import include, path


@djp.hookimpl
def installed_apps():
    return ["hypha_translate"]


@djp.hookimpl
def urlpatterns():
    return [path("translate/", include("hypha_translate.urls"))]
