# Configuration

Under hypha/settings/ there are several python configuration files:

We highly recommend using environment variables since it is more secure. It is also possible to add values to settings in a `local.py` files, see below.

* base.py – Base settings file. Other settings file start by loading this in.
* django-py - Django settings, loaded by base.py. Separated out to make base.py more manageable.
* dev.py – This is settings for development work.
* example.py – Example settings, not loaded anywhere. (This file should be expanded to cover more settings.)
* local.py.example – Copy and rename to "local.py" and it will be loaded by both production and dev settings. Main use is to allow developers an easy way to set and test settings. Can also be used in production but environment variables are the preferred and more secure way.
* production.py – This is settings for production use.
* test.py – This is the settings file for running tests.


## Project settings

SECRET_KEY is required

    SECRET_KEY = env.str('SECRET_KEY', None)

ALLOWED_HOSTS is required

    ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', [])

### Database

See <https://docs.djangoproject.com/en/stable/ref/settings/#databases>

We use `dj-database-url` so also see <https://github.com/jazzband/dj-database-url>

Be default Hypha looks for a database with the name "hypha". Set `APP_NAME` to change the database name.

    APP_NAME = env.str('APP_NAME', 'hypha')
    DATABASES = {
        'default': dj_database_url.config(
            conn_max_age=600,
            default=f'postgres:///{APP_NAME}'
        )
    }

----
Language code in standard language id format: en, en-gb, en-us

The corresponding locale dir is named: en, en_GB, en_US

    LANGUAGE_CODE = env.str('LANGUAGE_CODE', 'en')

----

Number of seconds that password reset links are valid (default 900, 15 minutes).

    PASSWORD_RESET_TIMEOUT = env.int('PASSWORD_RESET_TIMEOUT', 900)

----

Number of seconds that account activation links are valid (default 900, 15 minutes).

    PASSWORD_ACTIVATION_TIMEOUT = env.int("PASSWORD_ACTIVATION_TIMEOUT", 900)

----

Number of seconds that co-applicant invite links are valid (default 259200, 3 days).

    COAPPLICANT_INVITE_TIMEOUT = env.int("COAPPLICANT_INVITE_TIMEOUT", 60 * 60 * 24 * 3)

----

Number of seconds that email change confirmation links are valid (default 900, 15 minutes).

    EMAIL_CHANGE_TIMEOUT = env.int("EMAIL_CHANGE_TIMEOUT", 900)

----

The age of session cookies, in seconds.

This determines the length of time for which the user will remain logged in. The default value is 12 hours.

    SESSION_COOKIE_AGE = env.int("SESSION_COOKIE_AGE", 60 * 60 * 12)

The age of session cookies when users login with OAuth or check "Remember me" etc., in seconds. The default value is 2 weeks.

    SESSION_COOKIE_AGE_LONG = env.int("SESSION_COOKIE_AGE_LONG", 60 * 60 * 24 * 7 * 2)

If both session value are equal the "Remember me" feature are disabled.

## Hypha custom settings

----

Set the currency symbol to be used.

    CURRENCY_SYMBOL = env.str('CURRENCY_SYMBOL', '$')

----

Default page pagination value.

    DEFAULT_PER_PAGE = 20

----

If Hypha should enforce 2FA for all users.

    ENFORCE_TWO_FACTOR = env.bool('ENFORCE_TWO_FACTOR', False)

----

If users should be able to register accounts without first creating applications

    ENABLE_PUBLIC_SIGNUP = env.bool('ENABLE_PUBLIC_SIGNUP', True)

----

If users are forced to log in before creating applications

    FORCE_LOGIN_FOR_APPLICATION = env.bool('FORCE_LOGIN_FOR_APPLICATION', True)

----

If applicants should be forced to preview their application before submitting

    SUBMISSION_PREVIEW_REQUIRED = env.bool('SUBMISSION_PREVIEW_REQUIRED', True)

----

Set the allowed file extension for all uploads fields. The file inputs "accept" attribute and the "Accepted file types" help text are derived from this list.

    FILE_ALLOWED_EXTENSIONS = ['doc', 'docx', 'odp', 'ods', 'odt', 'pdf', 'ppt', 'pptx', 'rtf', 'txt', 'xls', 'xlsx']

----

Give staff lead permissions.

Only effects setting external reviewers for now.

    GIVE_STAFF_LEAD_PERMS = env.bool('GIVE_STAFF_LEAD_PERMS', False)

----

Enable staff to "hijack" (become) other users.

Good for testing, might not be a good idea in production.

    HIJACK_ENABLE = env.bool('HIJACK_ENABLE', False)

----

Celery settings for operations such as email/slack sending

When enabled (default), all celery tasks will run synchronously and do not require a broker.

    CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", True)


Env var used by Heroku to set & update the Redis URL

    REDIS_URL =  env.str("REDIS_URL", None)

Used to set the TLS cert verification mode - needs to be `CERT_REQUIRED`, `CERT_OPTIONAL` or `CERT_NONE`
    
    REDIS_SSL_CERT_REQS = env.str("REDIS_SSL_CERT_REQS", "CERT_REQUIRED")

Max connections allowed to Redis - defaulted to 20

    CELERY_REDIS_MAX_CONNECTIONS = env.int("CELERY_REDIS_MAX_CONNECTIONS", 20)

Used to specify the broker Celery should use, for more info see the [Celery getting started docs](https://docs.celeryq.dev/en/stable/getting-started/first-steps-with-celery.html)

    CELERY_BROKER_URL = env.str("CELERY_BROKER_URL", None)
    CELERY_RESULT_BACKEND = env.str("CELERY_RESULT_BACKEND", None)

!!! note

    If a `REDIS_URL` value is specified it will automatically be set as both `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND`. This can be overridden by manually setting either `CELERY_BROKER_URL` or `CELERY_RESULT_BACKEND`. `REDIS_URL` & `REDIS_SSL_CERT_REQS` is primarily intended for use with Heroku's Key-Value Store, for more complex TLS needs it is recommend to manually set the result backend and broker url and configure TLS via URL params.

----

Organisation name and e-mail address etc., used in e-mail templates etc.

    ORG_EMAIL = env.str('ORG_EMAIL', 'info@example.org')
    ORG_GUIDE_URL = env.str('ORG_GUIDE_URL', 'https://guide.example.org/')
    ORG_LONG_NAME = env.str('ORG_LONG_NAME', 'Acme Corporation')
    ORG_SHORT_NAME = env.str('ORG_SHORT_NAME', 'ACME')
    ORG_URL = env.str('ORG_URL', 'https://www.example.org/')

----

Enable Projects in Hypha. Contracts and invoicing that comes after a submission is approved.

    PROJECTS_ENABLED = env.bool('PROJECTS_ENABLED', False)

----

Auto create projects for approved applications.

    PROJECTS_AUTO_CREATE = env.bool('PROJECTS_AUTO_CREATE', False)

----

Default status for projects, must be a string literal of "draft" (default), "contracting", "invoicing_and_reporting" or "closing".

Will be used for auto-create or be the default selection in the project creation form.
    
    PROJECTS_DEFAULT_STATUS = env.str('PROJECTS_DEFAULT_STATUS', 'draft')

----

Send out e-mail, slack messages etc. from Hypha. Set to true for production.

    SEND_MESSAGES = env.bool('SEND_MESSAGES', False)

----

Show the total (sum) of a review's scored answers instead of the average of them. Affects the "Reviews & assignees" block on the submission detail page, the review detail page and the all-reviews comparison table. The overall score in the "Reviews & assignees" block is then the sum of every review's total, rather than the average of their averages.

    REVIEW_SCORE_SHOW_TOTAL = env.bool('REVIEW_SCORE_SHOW_TOTAL', False)

----

Change the labels of, or disable, review score choices. A JSON object keyed by score value (0-5 and 99 for "n/a - choose not to answer"). A string sets a new label, `null`, `false` or `""` disables the choice. If the n/a choice is disabled, score fields start out empty ("---------") instead of at n/a, so in required score fields reviewers have to pick a score. An optional score field left empty still counts as n/a. Existing reviews that used a disabled choice still show its label. Labels set here are not translated.

Example: `REVIEW_RATE_CHOICES='{"0": null, "3": "3. Okay", "99": "n/a"}'`

    REVIEW_RATE_CHOICES = env.json('REVIEW_RATE_CHOICES', {})

----

If automatic e-mails should be sent out to reviewers when submissions are ready for review.

    SEND_READY_FOR_REVIEW = env.bool('SEND_READY_FOR_REVIEW', True)

----

If automatic e-mails should be sent out to applicants when their submission changes status. Determination e-mails are not affected by this setting.

    SEND_TRANSITION_EMAIL = env.bool('SEND_TRANSITION_EMAIL', True)

----

Staff e-mail domains. Used as the default value for the OAuth2 whitelists.

    STAFF_EMAIL_DOMAINS = env.list('STAFF_EMAIL_DOMAINS', [])

----

Google OAuth2 credentials. Create them at <https://console.developers.google.com/apis/credentials>. When a key is set a "Log in with your email" button is shown on the login page. The whitelist defaults to `STAFF_EMAIL_DOMAINS`.

    SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = env.str('SOCIAL_AUTH_GOOGLE_OAUTH2_KEY', '')
    SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET = env.str('SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET', '')
    SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS = env.list('SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS', STAFF_EMAIL_DOMAINS)

----

Okta OAuth2 credentials. Create an OIDC "Web" application in the Okta admin console and grant it the `openid`, `profile` and `email` scopes. `SOCIAL_AUTH_OKTA_OAUTH2_API_URL` must point at the Okta authorization server, e.g. `https://your-org.okta.com/oauth2/default`. When a key is set a "Log in with Okta" button is shown on the login page. The whitelist defaults to `STAFF_EMAIL_DOMAINS`.

    SOCIAL_AUTH_OKTA_OAUTH2_KEY = env.str('SOCIAL_AUTH_OKTA_OAUTH2_KEY', '')
    SOCIAL_AUTH_OKTA_OAUTH2_SECRET = env.str('SOCIAL_AUTH_OKTA_OAUTH2_SECRET', '')
    SOCIAL_AUTH_OKTA_OAUTH2_API_URL = env.str('SOCIAL_AUTH_OKTA_OAUTH2_API_URL', '')
    SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS = env.list('SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS', STAFF_EMAIL_DOMAINS)

----

Should staff identities be obscured from Applicants (ie. comments will be ORG_LONG_NAME rather than "John Doe").

   HIDE_STAFF_IDENTITY = env.bool('HIDE_STAFF_IDENTITY', False)

----

Should Applicant identities be obscured from External Reviewers

    HIDE_IDENTITY_FROM_REVIEWERS = env.bool('HIDE_IDENTITY_FROM_REVIEWERS', False)

----

Should applicants be able to see the detailed answers of the determinations on their own applications. The determination message is always shown to them.

    DETERMINATION_DETAILS_ACCESS_APPLICANT = env.bool('DETERMINATION_DETAILS_ACCESS_APPLICANT', True)

----

Should staff be able to access/see draft submissions.

    SUBMISSIONS_DRAFT_ACCESS_STAFF = env.bool('SUBMISSIONS_DRAFT_ACCESS_STAFF', False)

----

Should staff admins be able to access/see draft submissions.

    SUBMISSIONS_DRAFT_ACCESS_STAFF_ADMIN = env.bool('SUBMISSIONS_DRAFT_ACCESS_STAFF_ADMIN', False)

----

Should staff be able to export submissions.

    SUBMISSIONS_EXPORT_ACCESS_STAFF = env.bool('SUBMISSIONS_EXPORT_ACCESS_STAFF', False)

----

Should staff admins be able to export submissions.

    SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN = env.bool('SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN', False)

----

Columns to exclude from the submission tables.

Possible values are: fund, round, status, lead, reviewers, screening_statuses, category_options, tags, organization_name

    SUBMISSIONS_TABLE_EXCLUDED_FIELDS = env.list('SUBMISSIONS_TABLE_EXCLUDED_FIELDS', [])

----

Should submission automatically transition after all reviewer roles are assigned.

    TRANSITION_AFTER_ASSIGNED = env.bool('TRANSITION_AFTER_ASSIGNED', False)

----

Should submission automatically transition after n number of reviews.

Possible values are: False, 1,2,3,…

    TRANSITION_AFTER_REVIEWS = env.bool('TRANSITION_AFTER_REVIEWS', False)

----

On Heroku, set to true if deploying to Heroku.

    env.bool('ON_HEROKU', False)

----

Machine translation settings for applications

See [here](machine-translations.md) for more information on setting up machine translations

    APPLICATION_TRANSLATIONS_ENABLED = env.bool("APPLICATION_TRANSLATIONS_ENABLED", False)

----

Should submission anonymization be enabled. Allows for both manual anonymization and utilization of cleanup commands to anonymize by time thresholds.

    SUBMISSION_ANONYMIZATION_ENABLED = env.bool("SUBMISSION_ANONYMIZATION_ENABLED", False)

----

Should form authors be able to mark application form fields as containing personally identifiable information (PII). Answers to marked fields are only shown to the applicant, their co-applicants and staff.

See [here](pii-fields.md) for more information.

    PII_FIELD_MARKING_ENABLED = env.bool("PII_FIELD_MARKING_ENABLED", False)

----

## Slack settings

    SLACK_TOKEN = env.str('SLACK_TOKEN', None)
    SLACK_USERNAME = env.str('SLACK_USERNAME', 'Hypha')
    SLACK_DESTINATION_ROOM = env.str('SLACK_DESTINATION_ROOM', None)
    SLACK_DESTINATION_ROOM_COMMENTS = env.str('SLACK_DESTINATION_ROOM_COMMENTS', None)
    SLACK_TYPE_COMMENTS = env.list('SLACK_TYPE_COMMENTS', [])
    SLACK_ENDPOINT_URL = env.str('SLACK_ENDPOINT_URL', 'https://slack.com/api/chat.postMessage')
    SLACK_BACKEND = 'django_slack.backends.CeleryBackend'  # UrllibBackend can be used for sync

----

## E-mail settings

----

From e-mail address

    SERVER_EMAIL = DEFAULT_FROM_EMAIL = env.str('SERVER_EMAIL', None)

----

E-mail subject prefix

    EMAIL_SUBJECT_PREFIX = env.str('EMAIL_SUBJECT_PREFIX', None)

----

Anymail

Hypha uses the Anymail packaged so a number of mail backends are supported. Mailgun settings are present in the production file by default.

Read more about Anymail: <https://anymail.dev/en/stable/>

    MAILGUN_API_KEY = env.str('MAILGUN_API_KEY')
    MAILGUN_SENDER_DOMAIN = env.str('EMAIL_HOST', None)
    MAILGUN_API_URL = env.str('MAILGUN_API_URL', 'https://api.mailgun.net/v3')
    WEBHOOK_SECRET = env.str('ANYMAIL_WEBHOOK_SECRET', None)

----

Local e-mail server

It is also possible to use a local e-mail server.

    EMAIL_HOST = env.str('EMAIL_HOST', None)
    EMAIL_PORT = env.int('EMAIL_PORT', None)
    EMAIL_HOST_USER = env.str('EMAIL_HOST_USER', None)
    EMAIL_HOST_PASSWORD = env.str('EMAIL_HOST_PASSWORD', None)
    EMAIL_USE_TLS = env.bool('EMAIL_USE_TLS', False)
    EMAIL_USE_SSL = env.bool('EMAIL_USE_SSL', False)

## Sentry

----

Track errors from your Hypha installation.

    SENTRY_DSN = env.str('SENTRY_DSN', None)
    SENTRY_PUBLIC_KEY = env.str('SENTRY_PUBLIC_KEY', None)
    SENTRY_TRACES_SAMPLE_RATE = env.float('SENTRY_TRACES_SAMPLE_RATE', default=0)
    SENTRY_ENVIRONMENT = env.str('SENTRY_ENVIRONMENT', 'unknown')
    SENTRY_DEBUG = env.bool('SENTRY_DEBUG', False)
    SENTRY_DENY_URLS = env.list('SENTRY_DENY_URLS', default=[])

See [setup guide](./setup-error-performance-monitoring.md) for sentry.

## S3 settings

----

    AWS_ACCESS_KEY_ID = env.str('AWS_ACCESS_KEY_ID', None)
    AWS_SECRET_ACCESS_KEY = env.str('AWS_SECRET_ACCESS_KEY', None)
    AWS_STORAGE_BUCKET_NAME = env.str('AWS_STORAGE_BUCKET_NAME', None)
    AWS_PRIVATE_CUSTOM_DOMAIN = env.str('AWS_PRIVATE_CUSTOM_DOMAIN', None)
    AWS_QUERYSTRING_EXPIRE = env.str('AWS_QUERYSTRING_EXPIRE', None)


## Basic auth settings

----

It is possible to set Hypha behind basic authentication with IP whitelisting support. Good for test sites etc.

See <https://github.com/tm-kn/django-basic-auth-ip-whitelist>

    BASIC_AUTH_LOGIN = env.str('BASIC_AUTH_LOGIN', None)
    BASIC_AUTH_PASSWORD = env.str('BASIC_AUTH_PASSWORD', None)
    BASIC_AUTH_WHITELISTED_HTTP_HOSTS = env.list('BASIC_AUTH_WHITELISTED_HTTP_HOSTS', [])
    BASIC_AUTH_WHITELISTED_IP_NETWORKS = env.list('BASIC_AUTH_WHITELISTED_IP_NETWORKS', [])


## Django Elevate settings

----

[How this works?](https://django-elevate.readthedocs.io/en/latest/how/index.html) 

How long should Elevate mode be active for?

    ELEVATE_COOKIE_AGE = env.int("ELEVATE_COOKIE_AGE", 900)  # 15 minutes

----

An extra salt to be added into the cookie signature.
    
    ELEVATE_COOKIE_SALT = env.str("ELEVATE_COOKIE_SALT", SECRET_KEY)
