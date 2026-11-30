import json
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from ..models import ApplicationSubmission


def get_translation_params(query: QueryDict) -> tuple[str, str] | None:
    """Get the `fl` (from language) & `tl` (to language) params, not validated."""
    if (from_code := query.get("fl")) and (to_code := query.get("tl")):
        return from_code, to_code
    return None


def get_translatable_submission(request: HttpRequest, pk: int) -> ApplicationSubmission:
    if not settings.APPLICATION_TRANSLATIONS_ENABLED:
        raise Http404
    if not request.user.is_org_faculty:
        raise PermissionDenied
    return get_object_or_404(ApplicationSubmission, pk=pk)


def current_url_query(request: HttpRequest) -> QueryDict:
    """The query params of the page making the htmx request."""
    return QueryDict(
        urlparse(request.headers.get("Hx-Current-Url", "")).query, mutable=True
    )


@login_required
@require_GET
def translate_submission_modal(request: HttpRequest, pk: int) -> HttpResponse:
    """Modal with the form to select a translation."""
    from hypha.apply.translate.translate import get_language_pairs

    submission = get_translatable_submission(request, pk)
    return render(
        request,
        "funds/includes/translate_application_form.html",
        {
            "object": submission,
            "language_pairs": get_language_pairs(),
            "current": "_".join(
                get_translation_params(current_url_query(request)) or []
            ),
        },
    )


@login_required
@require_GET
def partial_translate_answers(request: HttpRequest, pk: int) -> HttpResponse:
    """Partial with the submission's answers, translated if a `lang` ("<from>_<to>") is given."""
    from hypha.apply.translate.utils import translate_submission

    submission = get_translatable_submission(request, pk)
    url_params = current_url_query(request)
    url_params.pop("fl", None)
    url_params.pop("tl", None)
    context = {"object": submission}

    if lang := request.GET.get("lang"):
        from_code, _sep, to_code = lang.partition("_")
        try:
            context.update(translate_submission(submission, from_code, to_code))
        except ValueError:
            message = _("Submission translation failed. Contact your Administrator.")
            return HttpResponse(
                status=400, headers={"HX-Trigger": json.dumps({"showMessage": message})}
            )
        url_params.update({"fl": from_code, "tl": to_code})
        message = _("Submission translated from {fl} to {tl}.").format(
            fl=context["from_lang_name"], tl=context["to_lang_name"]
        )
    else:
        message = _("Translation cleared.")

    url = submission.get_absolute_url()
    if url_params:
        url = f"{url}?{url_params.urlencode()}"

    response = render(request, "funds/includes/rendered_answers.html", context)
    response["HX-Replace-Url"] = url
    response["HX-Trigger"] = json.dumps(
        {
            "showMessage": message,
            "translatedSubmission": {
                "appTitle": submission.title,
                "docTitle": submission.title_text_display,
            },
        }
    )
    return response
