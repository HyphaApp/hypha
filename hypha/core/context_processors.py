from django.conf import settings

from hypha.apply.users.utils import passkeys_enabled
from hypha.home.models import ApplyHomePage


def submissions_table_excluded_fields(request):
    """The submission table columns to hide from the user.

    Community reviewers never see the reviews column, they can't load it (see
    partial_reviews_decisions) unless they are reviewers as well. When
    REVIEW_OTHERS_VISIBLE is not "always" reviewers don't see it either, it would
    show them other people's reviews. Staff always see it, also when they have a
    reviewer role as well.
    """
    excluded_fields = settings.SUBMISSIONS_TABLE_EXCLUDED_FIELDS
    # Emails and management commands call global_vars() with no request, or
    # one without a user.
    user = getattr(request, "user", None)
    if getattr(user, "is_apply_staff", False):
        return excluded_fields
    if getattr(user, "is_reviewer", False):
        hide_reviews = settings.REVIEW_OTHERS_VISIBLE != "always"
    else:
        hide_reviews = getattr(user, "is_community_reviewer", False)
    if hide_reviews:
        excluded_fields = [*excluded_fields, "reviews"]
    return excluded_fields


def global_vars(request):
    return {
        "APPLY_SITE": ApplyHomePage.objects.first().get_site(),
        "ORG_LONG_NAME": settings.ORG_LONG_NAME,
        "ORG_SHORT_NAME": settings.ORG_SHORT_NAME,
        "ORG_EMAIL": settings.ORG_EMAIL,
        "ORG_GUIDE_URL": settings.ORG_GUIDE_URL,
        "ORG_URL": settings.ORG_URL,
        "HIDE_STAFF_IDENTITY": settings.HIDE_STAFF_IDENTITY,
        "HIDE_IDENTITY_FROM_REVIEWERS": settings.HIDE_IDENTITY_FROM_REVIEWERS,
        "GOOGLE_OAUTH2": settings.SOCIAL_AUTH_GOOGLE_OAUTH2_KEY,
        "OKTA_OAUTH2": settings.SOCIAL_AUTH_OKTA_OAUTH2_KEY,
        "ENABLE_PUBLIC_SIGNUP": settings.ENABLE_PUBLIC_SIGNUP,
        "PASSKEYS_ENABLED": passkeys_enabled(),
        "SENTRY_TRACES_SAMPLE_RATE": settings.SENTRY_TRACES_SAMPLE_RATE,
        "SENTRY_ENVIRONMENT": settings.SENTRY_ENVIRONMENT,
        "SENTRY_DENY_URLS": settings.SENTRY_DENY_URLS,
        "SENTRY_DEBUG": settings.SENTRY_DEBUG,
        "SENTRY_PUBLIC_KEY": settings.SENTRY_PUBLIC_KEY,
        "SUBMISSIONS_TABLE_EXCLUDED_FIELDS": submissions_table_excluded_fields(request),
        "HIJACK_ENABLE": settings.HIJACK_ENABLE,
        "LANGUAGE_SWITCHER": settings.LANGUAGE_SWITCHER,
        "SUBMISSION_ANONYMIZATION_ENABLED": settings.SUBMISSION_ANONYMIZATION_ENABLED,
    }
