"""
Hypha project base settings.
"""

import os

import dj_database_url
import djp
from django.core.exceptions import ImproperlyConfigured
from environs import EnvValidationError, env

from .django import *  # noqa

env.read_env()

# Build paths inside the project like this: os.path.join(BASE_DIR, ...)
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_DIR = os.path.dirname(PROJECT_DIR)


# Hypha custom settings

# Set the currency symbol to be used.
CURRENCY_CODE = env.str("CURRENCY_CODE", "USD")
CURRENCY_LOCALE = env.str("CURRENCY_LOCALE", "en_US")

# Default page pagination value.
DEFAULT_PER_PAGE = 20

# Form Rate-Limit Configuration
# DEFAULT_RATE_LIMIT is used by login, password, 2FA, etc
DEFAULT_RATE_LIMIT = env.str("DEFAULT_RATE_LIMIT", "5/m")

# If Hypha should enforce 2FA for all users.
# Users that login with passkeys are excluded since that is even more secure.
ENFORCE_TWO_FACTOR = env.bool("ENFORCE_TWO_FACTOR", False)

# WebAuthn / Passkey settings.
# Passkeys are disabled in production unless WEBAUTHN_RP_ID is set. In local
# development (DEBUG=True) they fall back to the request host so the feature
# can be tried without extra configuration.
#
# WEBAUTHN_RP_ID: the relying party domain, e.g. "example.com" (no port, no scheme).
# WEBAUTHN_ORIGIN: the full origin, e.g. "https://example.com".
#   Defaults to the request origin if not set.
# WEBAUTHN_RP_NAME: display name shown in the browser passkey UI.
#   Defaults to ORG_LONG_NAME.
WEBAUTHN_RP_ID = env.str("WEBAUTHN_RP_ID", None)
WEBAUTHN_ORIGIN = env.str("WEBAUTHN_ORIGIN", None)
WEBAUTHN_RP_NAME = env.str("WEBAUTHN_RP_NAME", None)

# Set the allowed file extension for all uploads fields. The file inputs
# "accept" attribute and help text are derived from this list.
FILE_ALLOWED_EXTENSIONS = [
    "doc",
    "docx",
    "odp",
    "ods",
    "odt",
    "pdf",
    "ppt",
    "pptx",
    "rtf",
    "txt",
    "xls",
    "xlsx",
]

# Make it possible for staff to anonymise users and applications.
SUBMISSION_ANONYMIZATION_ENABLED = env.bool("SUBMISSION_ANONYMIZATION_ENABLED", False)

# Give staff lead permissions.
# Only effects setting external reviewers for now.
GIVE_STAFF_LEAD_PERMS = env.bool("GIVE_STAFF_LEAD_PERMS", False)

# Provide permissions for viewing archived submissions
SUBMISSIONS_ARCHIVED_VIEW_ACCESS_STAFF = env.bool(
    "SUBMISSIONS_ARCHIVED_ACCESS_STAFF", False
)
SUBMISSIONS_ARCHIVED_VIEW_ACCESS_STAFF_ADMIN = env.bool(
    "SUBMISSIONS_ARCHIVED_ACCESS_STAFF_ADMIN", True
)

# Possible values are: "application_id", "fund_name", "round" and "title"
SUBMISSION_TITLE_TEXT_TEMPLATE = env(
    "SUBMISSION_TITLE_TEMPLATE", default="{title} (#{application_id})"
)

# Provide permissions for archiving submissions
SUBMISSIONS_ARCHIVED_ACCESS_STAFF = env.bool("SUBMISSIONS_ARCHIVED_ACCESS_STAFF", False)
SUBMISSIONS_ARCHIVED_ACCESS_STAFF_ADMIN = env.bool(
    "SUBMISSIONS_ARCHIVED_ACCESS_STAFF_ADMIN", True
)

# Enable staff to "hijack" (become) other users.
# Good for testing, might not be a good idea in production.
HIJACK_ENABLE = env.bool("HIJACK_ENABLE", False)
HIJACK_INSERT_BEFORE = None

# Organisation name and e-mail address etc., used in e-mail templates etc.
ORG_EMAIL = env.str("ORG_EMAIL", "info@example.org")
ORG_GUIDE_URL = env.str("ORG_GUIDE_URL", "https://guide.example.org/")
ORG_LONG_NAME = env.str("ORG_LONG_NAME", "Acme Corporation")
ORG_SHORT_NAME = env.str("ORG_SHORT_NAME", "ACME")
ORG_URL = env.str("ORG_URL", "https://www.example.org/")

# Project settings.

# Enable Projects in Hypha. Contracts and invoicing that comes after a submission is approved.
PROJECTS_ENABLED = env.bool("PROJECTS_ENABLED", False)

# Auto create projects for approved applications.
PROJECTS_AUTO_CREATE = env.bool("PROJECTS_AUTO_CREATE", False)

# Allow a submission to have multiple projects associated.
PROJECTS_ALLOW_MULTIPLE = env.bool("PROJECTS_ALLOW_MULTIPLE", False)

# Default status for projects, must be a string literal of "draft" (default), "contracting", "invoicing_and_reporting" or "closing"
# Will be used for auto-create or be the default selection in the project creation form
PROJECTS_DEFAULT_STATUS = env.str("PROJECTS_DEFAULT_STATUS", "draft")

# When enabled, the project start date will be set and displayed after the contracting phase, if disabled it is set on project creation
PROJECTS_START_AFTER_CONTRACTING = env.bool("PROJECTS_START_AFTER_CONTRACTING", True)

# Columns/filters to exclude from the projects table.
# Each value hides both the table column and its matching filter (where one exists).
# Possible values are: status, lead, fund, reporting, last_payment_request, end_date
# and contract_number
PROJECTS_TABLE_EXCLUDED_FIELDS = env.list(
    "PROJECTS_TABLE_EXCLUDED_FIELDS", ["contract_number"]
)

# Send out e-mail, slack messages etc. from Hypha. Set to true for production.
SEND_MESSAGES = env.bool("SEND_MESSAGES", False)

# If automatic e-mails should be sent out to reviewers when submissions are ready for review.
SEND_READY_FOR_REVIEW = env.bool("SEND_READY_FOR_REVIEW", True)

# If automatic e-mails should be sent out to applicants when their submission changes status.
SEND_TRANSITION_EMAIL = env.bool("SEND_TRANSITION_EMAIL", True)

# Staff can upload the contract
STAFF_UPLOAD_CONTRACT = env.bool("STAFF_UPLOAD_CONTRACT", False)

# Slack settings.
SLACK_TOKEN = env.str("SLACK_TOKEN", None)
SLACK_USERNAME = env.str("SLACK_USERNAME", "Hypha")
SLACK_DESTINATION_ROOM = env.str("SLACK_DESTINATION_ROOM", None)
SLACK_DESTINATION_ROOM_COMMENTS = env.str("SLACK_DESTINATION_ROOM_COMMENTS", None)
SLACK_TYPE_COMMENTS = env.list("SLACK_TYPE_COMMENTS", [])
SLACK_ENDPOINT_URL = env.str(
    "SLACK_ENDPOINT_URL", "https://slack.com/api/chat.postMessage"
)
SLACK_BACKEND = (
    "django_slack.backends.CeleryBackend"  # UrllibBackend can be used for sync
)

# Activities email digest
ACTIVITY_DIGEST_RECIPIENT_EMAILS = env.list(
    "ACTIVITY_DIGEST_RECIPIENT_EMAILS", default=[]
)

# Staff e-mail domains. Used as the default value for the OAuth2 whitelists.
STAFF_EMAIL_DOMAINS = env.list("STAFF_EMAIL_DOMAINS", [], subcast=str.strip)

# Should staff identities be obscured from Applicants (ie. comments will be ORG_LONG_NAME rather than John Doe).
HIDE_STAFF_IDENTITY = env.bool("HIDE_STAFF_IDENTITY", False)

# Should Applicant identities be obscured from External Reviewers
HIDE_IDENTITY_FROM_REVIEWERS = env.bool("HIDE_IDENTITY_FROM_REVIEWERS", False)

# Should form authors be able to mark application form fields as containing
# personally identifiable information. Answers to marked fields are only shown
# to the applicant, their co-applicants and staff.
PII_FIELD_MARKING_ENABLED = env.bool("PII_FIELD_MARKING_ENABLED", False)

# Should applicants be able to see the detailed answers of the determinations on
# their own applications. The determination message is always shown to them.
DETERMINATION_DETAILS_ACCESS_APPLICANT = env.bool(
    "DETERMINATION_DETAILS_ACCESS_APPLICANT", True
)

# Should staff be able to access/see draft submissions.
SUBMISSIONS_DRAFT_ACCESS_STAFF = env.bool("SUBMISSIONS_DRAFT_ACCESS_STAFF", False)

# Should staff admins be able to access/see draft submissions.
SUBMISSIONS_DRAFT_ACCESS_STAFF_ADMIN = env.bool(
    "SUBMISSIONS_DRAFT_ACCESS_STAFF_ADMIN", False
)

# Should staff be able to export submissions.
SUBMISSIONS_EXPORT_ACCESS_STAFF = env.bool("SUBMISSIONS_EXPORT_ACCESS_STAFF", False)

# Should staff admins be able to export submissions.
SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN = env.bool(
    "SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN", True
)

# Columns to exclude from the submission tables.
# Possible values are: fund, round, status, lead, reviewers, screening_statuses, category_options, meta_terms, organization_name
SUBMISSIONS_TABLE_EXCLUDED_FIELDS = env.list(
    "SUBMISSIONS_TABLE_EXCLUDED_FIELDS", ["organization_name"]
)

# No of co-applicants can be added to a submission (default 10)
SUBMISSIONS_COAPPLICANT_INVITES_LIMIT = env.int(
    "SUBMISSIONS_COAPPLICANT_INVITES_LIMIT", 10
)

# Should submission automatically transition after all reviewer roles are assigned.
TRANSITION_AFTER_ASSIGNED = env.bool("TRANSITION_AFTER_ASSIGNED", False)

# Should submission automatically transition after n number of reviews.
# Possible values are: 0 (off), 1, 2, 3, …
try:
    TRANSITION_AFTER_REVIEWS = env.int("TRANSITION_AFTER_REVIEWS", 0)
except EnvValidationError:
    # Backwards compatibility: "true" was the same as 1 and "false" as 0.
    TRANSITION_AFTER_REVIEWS = int(env.bool("TRANSITION_AFTER_REVIEWS"))

# Default visibility for reviews.
REVIEW_VISIBILITY_DEFAULT = env.str("REVIEW_VISIBILITY_DEFAULT", "private")

# Show the total (sum) of a review's scored answers instead of the average of
# them, wherever a review score is shown.
REVIEW_SCORE_SHOW_TOTAL = env.bool("REVIEW_SCORE_SHOW_TOTAL", False)

# Can reviewers and community reviewers see other people's reviews, opinions,
# scores and recommendations on a submission: "always" (the visibility set on
# each review decides), "after_own_review" (only once they have submitted their
# own review of it) or "never". Staff always see them.
REVIEW_OTHERS_VISIBLE = env.str("REVIEW_OTHERS_VISIBLE", "always")
if REVIEW_OTHERS_VISIBLE not in ("always", "after_own_review", "never"):
    raise ImproperlyConfigured(
        'REVIEW_OTHERS_VISIBLE must be "always", "after_own_review" or "never".'
    )

# Override labels of, or disable, review score choices. JSON object keyed by
# score value; a string sets a new label, null/false/"" disables the choice.
# Disabling the n/a choice (99) makes reviewers pick a score in required fields.
# Example: {"0": null, "3": "3. Okay", "99": "n/a"}
REVIEW_RATE_CHOICES = env.json("REVIEW_RATE_CHOICES", {})

# Require an applicant to view their rendered application before submitting
SUBMISSION_PREVIEW_REQUIRED = env.bool("SUBMISSION_PREVIEW_REQUIRED", True)

# SECRET_KEY is required
SECRET_KEY = env.str("SECRET_KEY", None)

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", [])

# Database
# https://docs.djangoproject.com/en/stable/ref/settings/#databases
APP_NAME = env.str("APP_NAME", "hypha")
DATABASES = {
    "default": dj_database_url.config(
        default=f"postgres:///{APP_NAME}", conn_max_age=600, conn_health_checks=True
    )
}

# Language code in standard language id format: en, en-gb, en-us
# The corresponding locale dir is named: en, en_GB, en_US
# Make sure the set lang code is included in LANGUAGES setting.
LANGUAGE_CODE = env.str("LANGUAGE_CODE", "en")

LOCALE_PATHS = (PROJECT_DIR + "/locale",)

# Optional language switcher
# Set LANGUAGE setting to limit the languages available.
LANGUAGE_SWITCHER = env.bool("LANGUAGE_SWITCHER", False)

# By default only English is active.
# When LANGUAGE_SWITCHER is on we activate all the languages there are complete translations for.
if LANGUAGE_SWITCHER:
    LANGUAGES = [
        ("en", "English"),
        ("cs", "Czech"),
        ("ru", "Russian"),
        ("zh-hans", "Simplified Chinese"),
    ]
else:
    LANGUAGES = [("en", "English")]

# Number of seconds that password reset are valid (default 900, 15 minutes).
PASSWORD_RESET_TIMEOUT = env.int("PASSWORD_RESET_TIMEOUT", 900)

# Number of seconds that account activation links are valid (default 900, 15 minutes).
PASSWORD_ACTIVATION_TIMEOUT = env.int("PASSWORD_ACTIVATION_TIMEOUT", 900)

# Timeout for passwordless login links (default 900, 15 minutes).
PASSWORDLESS_LOGIN_TIMEOUT = env.int("PASSWORDLESS_LOGIN_TIMEOUT", 900)

# Timeout for passwordless signup links (default 900, 15 minutes).
PASSWORDLESS_SIGNUP_TIMEOUT = env.int("PASSWORDLESS_SIGNUP_TIMEOUT", 900)

# Number of seconds that co-applicant invite links are valid (default 259200, 3 days).
COAPPLICANT_INVITE_TIMEOUT = env.int("COAPPLICANT_INVITE_TIMEOUT", 60 * 60 * 24 * 3)

# Number of seconds that email change confirmation links are valid (default 900, 15 minutes).
EMAIL_CHANGE_TIMEOUT = env.int("EMAIL_CHANGE_TIMEOUT", 900)

# Enable users to create accounts without submitting an application.
ENABLE_PUBLIC_SIGNUP = env.bool("ENABLE_PUBLIC_SIGNUP", True)

# Forces users to log in first in order to make an application.  This is particularly useful in conjunction
# with ENABLE_PUBLIC_SIGNUP
# @deprecated: This setting is deprecated and will be removed in a future release.
FORCE_LOGIN_FOR_APPLICATION = env.bool("FORCE_LOGIN_FOR_APPLICATION", True)

#  Template engines and options to be used with Django.
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            os.path.join(PROJECT_DIR, "templates_custom"),
            os.path.join(PROJECT_DIR, "templates"),
            os.path.join(PROJECT_DIR, "apply", "templates"),
        ],
        # "APP_DIRS": True,
        "OPTIONS": {
            "loaders": [
                "django_cotton.cotton_loader.Loader",
                "django.template.loaders.filesystem.Loader",
                "django.template.loaders.app_directories.Loader",
            ],
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "wagtail.contrib.settings.context_processors.settings",
                "social_django.context_processors.backends",
                "social_django.context_processors.login_redirect",
                "hypha.apply.projects.context_processors.projects_enabled",
                "hypha.cookieconsent.context_processors.cookies_accepted",
                "hypha.core.context_processors.global_vars",
            ],
            "builtins": [
                "django_cotton.templatetags.cotton",
            ],
        },
    },
]


# Email settings

EMAIL_HOST = env.str("EMAIL_HOST", None)
EMAIL_PORT = env.int("EMAIL_PORT", None)
EMAIL_HOST_USER = env.str("EMAIL_HOST_USER", None)
EMAIL_HOST_PASSWORD = env.str("EMAIL_HOST_PASSWORD", None)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", False)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", False)
EMAIL_SUBJECT_PREFIX = env.str("EMAIL_SUBJECT_PREFIX", "")
SERVER_EMAIL = DEFAULT_FROM_EMAIL = env.str("SERVER_EMAIL", None)


# Cache settings

# Set X-Frame-Options header for every outgoing HttpResponse
X_FRAME_OPTIONS = "SAMEORIGIN"

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "database_cache",
    },
}

# Use a more permanent cache for django-file-form.
# It uses it to store metadata about files while they are being uploaded.
# This might reduce the likelihood of any interruptions on heroku.
# NB It doesn't matter what the `KEY_PREFIX` is,
# `clear_cache` will clear all caches with the same `LOCATION`.
CACHES["django_file_form"] = {
    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
    "LOCATION": "database_cache",
    "KEY_PREFIX": "django_file_form",
}


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/stable/howto/static-files/

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

STATICFILES_DIRS = [
    os.path.join(PROJECT_DIR, "static_compiled"),
    os.path.join(PROJECT_DIR, "../public"),
]

STATIC_ROOT = env.str("STATIC_DIR", os.path.join(BASE_DIR, "static"))
STATIC_URL = env.str("STATIC_URL", "/static/")

MEDIA_ROOT = env.str("MEDIA_DIR", os.path.join(BASE_DIR, "media"))
MEDIA_URL = env.str("MEDIA_URL", "/media/")


# Wagtail settings

# Send Wagtail logins (private pages, admin and admin logout) to the Hypha login view.
WAGTAIL_FRONTEND_LOGIN_URL = LOGIN_URL  # noqa: F405
WAGTAILADMIN_LOGIN_URL = LOGIN_URL  # noqa: F405
WAGTAIL_SITE_NAME = "hypha"
WAGTAILIMAGES_IMAGE_MODEL = "images.CustomImage"
WAGTAILIMAGES_FEATURE_DETECTION_ENABLED = False
WAGTAIL_PASSWORD_MANAGEMENT_ENABLED = False
WAGTAILUSERS_PASSWORD_ENABLED = False
WAGTAILUSERS_PASSWORD_REQUIRED = False
WAGTAILEMBEDS_RESPONSIVE_HTML = True
PASSWORD_REQUIRED_TEMPLATE = "password_required.html"

WAGTAILADMIN_RICH_TEXT_EDITORS = {
    "default": {
        "WIDGET": "wagtail.admin.rich_text.DraftailRichTextArea",
        "OPTIONS": {
            "features": [
                "bold",
                "italic",
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "ol",
                "ul",
                "link",
            ]
        },
    },
}

WAGTAILSEARCH_BACKENDS = {
    "default": {
        "BACKEND": "wagtail.search.backends.database",
    },
}

# Cloudflare cache invalidation.
# See https://docs.wagtail.io/en/v2.8/reference/contrib/frontendcache.html
if env.str("CLOUDFLARE_BEARER_TOKEN", None) and env.str("CLOUDFLARE_API_ZONEID"):
    INSTALLED_APPS += ("wagtail.contrib.frontend_cache",)  # noqa
    WAGTAILFRONTENDCACHE = {
        "cloudflare": {
            "BACKEND": "wagtail.contrib.frontend_cache.backends.CloudflareBackend",
            "BEARER_TOKEN": env.str("CLOUDFLARE_BEARER_TOKEN"),
            "ZONEID": env.str("CLOUDFLARE_API_ZONEID"),
        },
    }


# Social Auth settings

# OAuth logins get the same default as long session age, set only when the login succeeds.
SOCIAL_AUTH_MAX_SESSION_LENGTH = env.int(
    "SOCIAL_AUTH_MAX_SESSION_LENGTH", 60 * 60 * 24 * 7 * 2
)  # 2 weeks

# Users with an email address in these domains must log in with OAuth, all other
# login methods are refused. Only applies to domains that a fully configured
# provider below accepts. Set to an empty list to let everyone choose how to log in.
SOCIAL_AUTH_FORCE_OAUTH_DOMAINS = env.list(
    "SOCIAL_AUTH_FORCE_OAUTH_DOMAINS", STAFF_EMAIL_DOMAINS, subcast=str.strip
)

# Set the Google OAuth2 credentials in ENV variables or local.py
# To create a new set of credentials, go to https://console.developers.google.com/apis/credentials
# Make sure the Google+ API is enabled for your API project
SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS = env.list(
    "SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS",
    STAFF_EMAIL_DOMAINS,
    subcast=str.strip,
)

SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = env.str("SOCIAL_AUTH_GOOGLE_OAUTH2_KEY", "")
SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET = env.str("SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET", "")

# Set the Okta OAuth2 credentials in ENV variables or local.py
# Create an OIDC "Web" app in the Okta admin console and grant it the
# openid, profile and email scopes.
# SOCIAL_AUTH_OKTA_OAUTH2_API_URL should point at the Okta authorization
# server, e.g. https://your-org.okta.com/oauth2/default
SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS = env.list(
    "SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS",
    STAFF_EMAIL_DOMAINS,
    subcast=str.strip,
)

SOCIAL_AUTH_OKTA_OAUTH2_KEY = env.str("SOCIAL_AUTH_OKTA_OAUTH2_KEY", "")
SOCIAL_AUTH_OKTA_OAUTH2_SECRET = env.str("SOCIAL_AUTH_OKTA_OAUTH2_SECRET", "")
SOCIAL_AUTH_OKTA_OAUTH2_API_URL = env.str("SOCIAL_AUTH_OKTA_OAUTH2_API_URL", "")

SOCIAL_AUTH_URL_NAMESPACE = "social"
SOCIAL_AUTH_LOGIN_ERROR_URL = "users:login"
SOCIAL_AUTH_NEW_ASSOCIATION_REDIRECT_URL = "users:account"

# For pipelines, see http://python-social-auth.readthedocs.io/en/latest/pipeline.html?highlight=pipelines#authentication-pipeline
# Create / associate accounts (including by email)
SOCIAL_AUTH_PIPELINE = (
    "social_core.pipeline.social_auth.social_details",
    "social_core.pipeline.social_auth.social_uid",
    "social_core.pipeline.social_auth.auth_allowed",
    "social_core.pipeline.social_auth.social_user",
    "social_core.pipeline.social_auth.associate_by_email",
    "social_core.pipeline.user.create_user",
    "social_core.pipeline.social_auth.associate_user",
    "social_core.pipeline.social_auth.load_extra_data",
)

# NH3 Settings

NH3_ALLOWED_TAGS = [
    "a",
    "b",
    "q",
    "big",
    "blockquote",
    "br",
    "cite",
    "code",
    "col",
    "colgroup",
    "dd",
    "del",
    "dl",
    "dt",
    "em",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "i",
    "ins",
    "li",
    "ol",
    "p",
    "pre",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "table",
    "tbody",
    "td",
    "th",
    "thead",
    "tr",
    "ul",
]

NH3_ALLOWED_ATTRIBUTES = {
    "*": [
        "class",
        "colspan",
        "href",
        "rowspan",
        "target",
        "title",
        "width",
        "data-tippy-content",
    ]
}

NH3_STRIP_COMMENTS = True

# TinyMCE settings

TINYMCE_EXTRA_MEDIA = {
    "js": ["js/tinymce-dark-mode.js", "js/tinymce-word-count.js"],
}


# Hijack Settings

HIJACK_LOGIN_REDIRECT_URL = "/dashboard/"
HIJACK_LOGOUT_REDIRECT_URL = "/account/"
HIJACK_DECORATOR = "hypha.apply.users.decorators.superuser_decorator"
HIJACK_PERMISSION_CHECK = "hijack.permissions.superusers_and_staff"

# Redis settings

# Env var used by Heroku to set & update the Redis URL
REDIS_URL = env.str("REDIS_URL", None)

# Used to set the cert verification mode - needs to be `CERT_REQUIRED`, `CERT_OPTIONAL` or `CERT_NONE`
REDIS_SSL_CERT_REQS = env.str("REDIS_SSL_CERT_REQS", "CERT_REQUIRED")

# Celery settings
# Sync by default - set `CELERY_TASK_ALWAYS_EAGER` to false and the celery broker URLs to the configured broker to enabled async
# https://docs.celeryq.dev/en/stable/getting-started/first-steps-with-celery.html

CELERY_BROKER_URL = env.str("CELERY_BROKER_URL", None)
CELERY_RESULT_BACKEND = env.str("CELERY_RESULT_BACKEND", None)

# Logic is somewhat Heroku specific as Heroku's Key-Value Store addon auto sets the REDIS_URL env var.
# If `CELERY_BROKER_URL` or `CELERY_RESULT_BACKEND` is set, it will ignore `REDIS_URL`
if REDIS_URL and not (CELERY_BROKER_URL or CELERY_RESULT_BACKEND):
    cert_param = ""
    if REDIS_URL.startswith("rediss") and REDIS_SSL_CERT_REQS:
        check_hostname = str(REDIS_SSL_CERT_REQS != "CERT_NONE").lower()
        cert_param = (
            f"?ssl_cert_reqs={REDIS_SSL_CERT_REQS}&ssl_check_hostname={check_hostname}"
        )
    CELERY_BROKER_URL = f"{REDIS_URL}/0{cert_param}"
    CELERY_RESULT_BACKEND = f"{REDIS_URL}{cert_param}"
    # Manipulation of the environ vars is needed due to how celery processes & prioritizes settings
    # for more info, see https://github.com/celery/celery/issues/4284
    os.environ["CELERY_BROKER_URL"] = CELERY_BROKER_URL
    os.environ["CELERY_RESULT_BACKEND"] = CELERY_RESULT_BACKEND

CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", True)

# Max connections allowed to Redis - defaulted to 20
CELERY_REDIS_MAX_CONNECTIONS = env.int("CELERY_REDIS_MAX_CONNECTIONS", 20)


# S3 settings

if env.str("AWS_STORAGE_BUCKET_NAME", None):
    STORAGES["default"] = {
        "BACKEND": "hypha.storage_backends.PublicMediaStorage",
    }
    STORAGES["private_media_storage"] = {
        "BACKEND": "hypha.storage_backends.PrivateMediaStorage",
    }

    AWS_STORAGE_BUCKET_NAME = env.str("AWS_STORAGE_BUCKET_NAME")
    AWS_PUBLIC_BUCKET_NAME = env.str("AWS_PUBLIC_BUCKET_NAME", AWS_STORAGE_BUCKET_NAME)
    AWS_PRIVATE_BUCKET_NAME = env.str(
        "AWS_PRIVATE_BUCKET_NAME", AWS_STORAGE_BUCKET_NAME
    )
    AWS_PRIVATE_CUSTOM_DOMAIN = env.str("AWS_PRIVATE_CUSTOM_DOMAIN", None)
    AWS_QUERYSTRING_EXPIRE = env.int("AWS_QUERYSTRING_EXPIRE", 3600)
    AWS_PUBLIC_CUSTOM_DOMAIN = env.str("AWS_PUBLIC_CUSTOM_DOMAIN", None)
    INSTALLED_APPS += ("storages",)


# Apply nav items settings

APPLY_NAV_MENU_ITEMS = env.json("APPLY_NAV_MENU_ITEMS", {})
APPLY_NAV_SUBMISSIONS_ITEMS = env.json("APPLY_NAV_SUBMISSIONS_ITEMS", {})

# Basic auth settings
if env.bool("BASIC_AUTH_ENABLED", False):
    MIDDLEWARE.insert(0, "baipw.middleware.BasicAuthIPWhitelistMiddleware")
    BASIC_AUTH_LOGIN = env.str("BASIC_AUTH_LOGIN", None)
    BASIC_AUTH_PASSWORD = env.str("BASIC_AUTH_PASSWORD", None)
    BASIC_AUTH_WHITELISTED_HTTP_HOSTS = env.list(
        "BASIC_AUTH_WHITELISTED_HTTP_HOSTS", []
    )
    BASIC_AUTH_WHITELISTED_IP_NETWORKS = env.list(
        "BASIC_AUTH_WHITELISTED_IP_NETWORKS", []
    )

# Sessions
# https://docs.djangoproject.com/en/stable/ref/settings/#sessions

# The default age of session cookies, in seconds.
SESSION_COOKIE_AGE = env.int("SESSION_COOKIE_AGE", 60 * 60 * 12)  # 12 hours

# The age of session cookies when users check "Remember me" etc., in seconds.
SESSION_COOKIE_AGE_LONG = env.int(
    "SESSION_COOKIE_AGE_LONG", 60 * 60 * 24 * 7 * 2
)  # 2 weeks

# This is used by Wagtail's email notifications for constructing absolute URLs.
PRIMARY_HOST = env.str("PRIMARY_HOST", None)
WAGTAILADMIN_BASE_URL = env.str("WAGTAILADMIN_BASE_URL", None) or (
    f"https://{PRIMARY_HOST}" if PRIMARY_HOST else None
)


# Security settings
# https://docs.djangoproject.com/en/stable/ref/middleware/#module-django.middleware.security

SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", True)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", None)
SECURE_CONTENT_TYPE_NOSNIFF = env.bool("SECURE_CONTENT_TYPE_NOSNIFF", True)
SECURE_REFERRER_POLICY = env.str(
    "SECURE_REFERRER_POLICY", "strict-origin-when-cross-origin"
)


# Django Elevate settings
# https://django-elevate.readthedocs.io/en/latest/config/index.html
# ------------------------------------------------------------------------------
# How long should Elevate mode be active for?
ELEVATE_COOKIE_AGE = env.int("ELEVATE_COOKIE_AGE", 900)  # 15 minutes

# An extra salt to be added into the cookie signature.
ELEVATE_COOKIE_SALT = env.str("ELEVATE_COOKIE_SALT", SECRET_KEY)


# django-file-form settings
# ------------------------------------------------------------------------------
FILE_FORM_CACHE = "django_file_form"
FILE_FORM_UPLOAD_DIR = "temp_uploads"
# Ensure FILE_FORM_UPLOAD_DIR exists:
os.makedirs(os.path.join(MEDIA_ROOT, FILE_FORM_UPLOAD_DIR), exist_ok=True)
# Store temporary files on S3 too (files are still uploaded to local filesystem first)
if env.str("AWS_STORAGE_BUCKET_NAME", None):
    FILE_FORM_TEMP_STORAGE = "hypha.storage_backends.PrivateMediaStorage"


# Misc settings
# ------------------------------------------------------------------------------
# Use Pillow to create QR codes so they are PNG and not SVG.
# Apples Safari on iOS and macOS can then recognise them automatically.
# TWO_FACTOR_QR_FACTORY = 'qrcode.image.pil.PilImage'

DEBUG = False
DEBUGTOOLBAR = False

if not SEND_MESSAGES:
    from django.contrib.messages import constants as message_constants

    MESSAGE_LEVEL = message_constants.DEBUG

# Django countries package provides ISO 3166-1 countries which does not contain Kosovo.
COUNTRIES_OVERRIDE = {
    "KV": "Kosovo",
}


# Sentry configuration.
# -----------------------------------------------------------------------------
SENTRY_DSN = env.str("SENTRY_DSN", None)
SENTRY_PUBLIC_KEY = env.str("SENTRY_PUBLIC_KEY", None)
SENTRY_TRACES_SAMPLE_RATE = env.float("SENTRY_TRACES_SAMPLE_RATE", default=0)
SENTRY_PROFILE_SESSION_SAMPLE_RATE = env.float(
    "SENTRY_PROFILE_SESSION_SAMPLE_RATE", default=0
)
SENTRY_ENVIRONMENT = env.str("SENTRY_ENVIRONMENT", "production")
SENTRY_DEBUG = env.bool("SENTRY_DEBUG", False)
SENTRY_DENY_URLS = env.list("SENTRY_DENY_URLS", default=[])

if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=SENTRY_ENVIRONMENT,
        traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
        profile_session_sample_rate=SENTRY_PROFILE_SESSION_SAMPLE_RATE,
        profile_lifecycle="trace",
        debug=SENTRY_DEBUG,
        integrations=[DjangoIntegration()],
    )

# Load settings from any djp plugins.
djp.settings(globals())
