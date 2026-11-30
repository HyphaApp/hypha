"""Callbacks for Hypha's `{% hook %}` template extension points, registered in apps.py."""

from django.template.loader import render_to_string

from .views import can_translate, get_translation_params


def submission_admin_actions(context, *args, **kwargs):
    """The "Translate" button in the staff submission actions."""
    request = context.get("request")
    if not request or not can_translate(request.user):
        return ""
    return render_to_string(
        "hypha_translate/admin_action.html",
        {"object": context["object"]},
        request=request,
    )


def submission_answers_before(context, *args, **kwargs):
    """Loading indicator and, for "?fl=..&tl=.." URLs, loading of the translation."""
    request = context.get("request")
    if not request or not can_translate(request.user):
        return ""
    params = get_translation_params(request.GET)
    return render_to_string(
        "hypha_translate/answers_before.html",
        {"object": context["object"], "lang": "_".join(params) if params else ""},
        request=request,
    )
