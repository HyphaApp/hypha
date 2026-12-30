# Configuration

Hypha is configured with Django settings. Most of them can be set with environment variables, which is the recommended and most secure way. Environment variables can also be put in a `.env` file in the root of the project, it is read on start-up.

Settings can also be set in a `hypha/settings/local.py` file. Use this for settings that can not be set with environment variables, or for local development.

The settings files are in `hypha/settings/`:

* `base.py` – Base settings. All other settings files start by loading this. Nearly all settings on this page are defined here.
* `django.py` – Django settings that rarely need changing, loaded by `base.py`.
* `dev.py` – Settings for development work. Loads `local.py` if it exists.
* `production.py` – Settings for production use. Loads `local.py` if it exists.
* `test.py` – Settings for running the tests.
* `local.py.example` – Copy it to `local.py` to set settings in Python. Can be used in production, but environment variables are preferred.

Set the `DJANGO_SETTINGS_MODULE` environment variable to pick the settings file, e.g. `hypha.settings.production`.

How environment variable values are read:

* **Boolean**: `true` or `false` (`1`/`0`, `yes`/`no` and `on`/`off` also work).
* **List**: comma separated values, e.g. `pdf,docx,odt`.
* **JSON**: a JSON value, e.g. `{"99": "n/a"}`.
* **Integer** values for time periods are in seconds.

## Required settings

### `SECRET_KEY`

String, no default. **Required.**

The Django secret key, used to sign sessions, tokens and links. Use a long random value and keep it secret.

### `ALLOWED_HOSTS`

List, default empty. **Required.**

The host names this Hypha site can be reached on, e.g. `apply.example.org`.

### `PRIMARY_HOST` and `WAGTAILADMIN_BASE_URL`

String, no default.

The base URL used when Wagtail builds absolute links, e.g. in Wagtail notification e-mails. Set `WAGTAILADMIN_BASE_URL` to a full URL (`https://apply.example.org`) or `PRIMARY_HOST` to a host name (`apply.example.org`), `https://` is then added.

## Database

### `DATABASE_URL`

String, default `postgres:///hypha`.

The database connection as a URL, e.g. `postgres://user:password@host:5432/hypha`. Read by [dj-database-url](https://github.com/jazzband/dj-database-url). Hypha only supports PostgreSQL.

### `APP_NAME`

String, default `hypha`.

The database name to use when `DATABASE_URL` is not set.

## Organisation

Information about your organisation. Used in templates, e-mails and the page footer.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `ORG_LONG_NAME` | `Acme Corporation` | Full name of the organisation. |
| `ORG_SHORT_NAME` | `ACME` | Short name or acronym of the organisation. |
| `ORG_EMAIL` | `info@example.org` | Contact e-mail address shown to users. |
| `ORG_URL` | `https://www.example.org/` | Website of the organisation. |
| `ORG_GUIDE_URL` | `https://guide.example.org/` | Link to a guide for applicants. |

## Language and currency

### `LANGUAGE_CODE`

String, default `en`.

The default language of the site, in standard language id format, e.g. `en`, `en-gb` or `en-us`. The matching locale directory is named `en`, `en_GB` or `en_US`. Must be one of the languages that are active, see `LANGUAGE_SWITCHER`.

### `LANGUAGE_SWITCHER`

Boolean, default `false`.

Show a language switcher so users can pick their language. When enabled, all languages with complete translations are activated (English, Czech, Russian and Simplified Chinese). When disabled only English is active.

### `CURRENCY_CODE` and `CURRENCY_LOCALE`

Strings, defaults `USD` and `en_US`.

The [ISO 4217](https://en.wikipedia.org/wiki/ISO_4217) currency code and the locale used to format amounts, e.g. requested funding and invoice amounts. The locale decides the currency symbol and number format, e.g. `EUR` with `de_DE` gives `1.234,56 €`.

## Accounts and login

### `ENABLE_PUBLIC_SIGNUP`

Boolean, default `true`.

Let anyone create an account from the login page, without first submitting an application. When disabled, the passwordless login form only sends login links to existing accounts.

### `FORCE_LOGIN_FOR_APPLICATION`

Boolean, default `true`. **Deprecated**, will be removed in a future release.

Require users to log in before they can open an application form. When disabled, anonymous users can fill in and submit applications.

### Link timeouts

How long, in seconds, links sent by e-mail are valid.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `PASSWORD_RESET_TIMEOUT` | `900` (15 minutes) | Password reset links. |
| `PASSWORD_ACTIVATION_TIMEOUT` | `900` (15 minutes) | Account activation links, e.g. for accounts created when submitting an application. |
| `PASSWORDLESS_LOGIN_TIMEOUT` | `900` (15 minutes) | Passwordless login links. |
| `PASSWORDLESS_SIGNUP_TIMEOUT` | `900` (15 minutes) | Passwordless signup links. |
| `COAPPLICANT_INVITE_TIMEOUT` | `259200` (3 days) | Co-applicant invite links. |
| `EMAIL_CHANGE_TIMEOUT` | `900` (15 minutes) | E-mail change confirmation links. |

### Session length

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SESSION_COOKIE_AGE` | `43200` (12 hours) | How long users stay logged in. |
| `SESSION_COOKIE_AGE_LONG` | `1209600` (2 weeks) | How long users stay logged in when they check "Remember me" at login. |
| `SOCIAL_AUTH_MAX_SESSION_LENGTH` | `1209600` (2 weeks) | How long users stay logged in after logging in with Google or Okta. |

The "Remember me" checkbox is hidden if `SESSION_COOKIE_AGE` is larger than `SESSION_COOKIE_AGE_LONG`.

### `ENFORCE_TWO_FACTOR`

Boolean, default `false`.

Require all users to set up two-factor authentication (2FA). Users without 2FA are sent to the 2FA setup page after login. Users that log in with a passkey are exempt since passkeys are at least as secure.

See [Two-factor authentication](../../references/security2fa.md).

### Passkeys

Users can log in with passkeys (WebAuthn). Passkeys are only enabled in production when `WEBAUTHN_RP_ID` is set. In development (`DEBUG` on) they are always enabled and use the request host.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `WEBAUTHN_RP_ID` | not set | The relying party domain, e.g. `example.org` (no scheme, no port). Enables passkeys. |
| `WEBAUTHN_ORIGIN` | the request origin | The full origin, e.g. `https://apply.example.org`. |
| `WEBAUTHN_RP_NAME` | `ORG_LONG_NAME` | Name shown in the browser passkey dialog. |

### `DEFAULT_RATE_LIMIT`

String, default `5/m`.

Rate limit for forms and endpoints that can be abused: login, passwordless login, password reset and change, 2FA, passkeys, application submission, comments and the API. The format is `<number>/<period>` where period is `s`, `m`, `h` or `d`, e.g. `10/m` for ten requests per minute.

### Elevated mode

Before sensitive actions, like changing 2FA or passkey settings, users must confirm their identity. They then stay in "elevated" mode for a while. See [django-elevate](https://django-elevate.readthedocs.io/en/latest/how/index.html).

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `ELEVATE_COOKIE_AGE` | `900` (15 minutes) | How long elevated mode lasts, in seconds. |
| `ELEVATE_COOKIE_SALT` | `SECRET_KEY` | Extra salt added to the elevate cookie signature. |

### `HIJACK_ENABLE`

Boolean, default `false`.

Let superusers "become" (log in as) other users, to see Hypha as they do. Superusers can not become other superusers. Useful for testing and support in development and staging environments.

!!! danger "Do not enable in production"
    Becoming another user gives full access to their private data: submissions, reviews, messages and personal details. Actions taken while logged in as someone else look like they were done by that user. Only enable this on sites with test data.

## OAuth login

Staff can log in with Google or Okta accounts. A login button for each provider is shown on the login page when its key is set. Only users with an e-mail address in one of the whitelisted domains can log in this way. New users are created, and existing users are matched by e-mail address.

### `STAFF_EMAIL_DOMAINS`

List, default empty.

E-mail domains of your staff, e.g. `example.org`. Used as the default for the OAuth whitelists and `SOCIAL_AUTH_FORCE_OAUTH_DOMAINS` below.

### `SOCIAL_AUTH_FORCE_OAUTH_DOMAINS`

List, default `STAFF_EMAIL_DOMAINS`.

Users with an e-mail address in these domains must log in with OAuth, also if they have not done so before. Passwords, passwordless login and signup, activation links and passkeys are refused for these users. Other users are not affected.

A domain is only affected if a provider below accepts it and is fully configured: key and secret, for Okta also the API URL. Set to an empty list to let all users choose how to log in.

!!! warning "Check e-mail addresses first"
    The first time a user logs in with OAuth, their account is found by e-mail address. If the provider returns another address than the one in Hypha, e.g. `jane.doe@example.org` instead of `jane@example.org`, a new account without roles is created and the user can not log in to the old one.

    Before this takes effect, compare the addresses of the affected users with those at the provider and correct them in Hypha. Set `SOCIAL_AUTH_FORCE_OAUTH_DOMAINS` to an empty list until that is done.

- Affected users that did not log in with OAuth are logged out when this takes effect.
- Affected users can not log in while the provider is unavailable. Keep a superuser with an address in another domain, or set this to an empty list to make the other login methods work again. Existing passwords and passkeys are kept.
- Users disabled at the provider can no longer log in, but stay logged in until their session ends, see `SOCIAL_AUTH_MAX_SESSION_LENGTH`. Deactivate the user in Hypha to end access at once.
- Users can not change their e-mail address to one in an affected domain. An administrator can do it for them, after that they must log in with OAuth.

### Google

Create the credentials at <https://console.developers.google.com/apis/credentials>.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SOCIAL_AUTH_GOOGLE_OAUTH2_KEY` | empty | OAuth client ID. Shows the "Log in with your email" button. |
| `SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET` | empty | OAuth client secret. |
| `SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS` | `STAFF_EMAIL_DOMAINS` | E-mail domains allowed to log in with Google. |

### Okta

Create an OIDC "Web" application in the Okta admin console and grant it the `openid`, `profile` and `email` scopes.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SOCIAL_AUTH_OKTA_OAUTH2_KEY` | empty | OAuth client ID. Shows the "Log in with Okta" button. |
| `SOCIAL_AUTH_OKTA_OAUTH2_SECRET` | empty | OAuth client secret. |
| `SOCIAL_AUTH_OKTA_OAUTH2_API_URL` | empty | The Okta authorization server, e.g. `https://your-org.okta.com/oauth2/default`. |
| `SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS` | `STAFF_EMAIL_DOMAINS` | E-mail domains allowed to log in with Okta. |

## Submissions

### `SUBMISSION_PREVIEW_REQUIRED`

Boolean, default `true`.

Require applicants to preview their application before they can submit it.

### `SUBMISSION_TITLE_TEMPLATE`

String, default `{title} (#{application_id})`.

How submission titles are shown, e.g. in lists, e-mails and project titles. Available placeholders are `{title}`, `{application_id}`, `{fund_name}` and `{round}`. In `local.py` the setting is named `SUBMISSION_TITLE_TEXT_TEMPLATE`.

### `SUBMISSIONS_COAPPLICANT_INVITES_LIMIT`

Integer, default `10`.

The maximum number of co-applicants that can be invited to a submission.

### `SUBMISSIONS_TABLE_EXCLUDED_FIELDS`

List, default `organization_name`.

Columns and filters to hide in the submission lists. Possible values:

* `fund` – the fund column and filter.
* `round` – the round column and filter.
* `status` – the status filter.
* `lead` – the lead column and filter.
* `reviewers` – the reviewers filter.
* `reviews` – the review count and score column.
* `screening_statuses` – the screening decision filter.
* `category_options` – the category filter.
* `tags` – the tags shown in the list and the tags filter.
* `meta_terms` – the tags filter on the results page.
* `organization_name` – the organisation name shown under the title.

### `FILE_ALLOWED_EXTENSIONS`

List, default `doc, docx, odp, ods, odt, pdf, ppt, pptx, rtf, txt, xls, xlsx`. Can only be set in `local.py`.

The file extensions allowed in all upload fields. The "accept" attribute of the file inputs and the "Accepted file types" help text are derived from this list.

### Draft submissions access

By default only the applicant can see a draft submission.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SUBMISSIONS_DRAFT_ACCESS_STAFF` | `false` | Staff can see draft submissions. |
| `SUBMISSIONS_DRAFT_ACCESS_STAFF_ADMIN` | `false` | Staff admins can see draft submissions. |

### Export access

Who can export submissions to CSV, on top of superusers.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SUBMISSIONS_EXPORT_ACCESS_STAFF` | `false` | Staff can export submissions. |
| `SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN` | `true` | Staff admins can export submissions. |

### Archive access

Who can archive and unarchive submissions and see archived submissions, on top of superusers.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SUBMISSIONS_ARCHIVED_ACCESS_STAFF` | `false` | Staff can archive, unarchive and see archived submissions. |
| `SUBMISSIONS_ARCHIVED_ACCESS_STAFF_ADMIN` | `true` | Staff admins can archive, unarchive and see archived submissions. |

In `local.py` access to see archived submissions can be set on its own with `SUBMISSIONS_ARCHIVED_VIEW_ACCESS_STAFF` and `SUBMISSIONS_ARCHIVED_VIEW_ACCESS_STAFF_ADMIN`.

## Privacy

### `HIDE_STAFF_IDENTITY`

Boolean, default `false`.

Hide the names of staff from applicants and other non-staff users. Comments, determinations and other activity by staff are then shown as made by `ORG_LONG_NAME`, and reviews are shown as made by "Reviewer".

### `HIDE_IDENTITY_FROM_REVIEWERS`

Boolean, default `false`.

Hide the identity of applicants from reviewers that are not staff. The applicant's name, e-mail and other contact details are not shown to them, and the applicant's comments are shown as made by "Applicant".

### `PII_FIELD_MARKING_ENABLED`

Boolean, default `false`.

Let form authors mark application form questions as containing personally identifiable information (PII). Answers to marked questions are only shown to the applicant, their co-applicants and staff. See [PII fields](pii-fields.md).

### `SUBMISSION_ANONYMIZATION_ENABLED`

Boolean, default `false`.

Make it possible to anonymize submissions, by hand or with the `submission_cleanup` command, and when deleting users. See [Anonymizing submissions](anonymizing-submissions.md).

## Machine translations

Machine translation of submitted applications is provided by the `hypha_translate` plugin. There is no setting, the feature is enabled when the plugin is installed. See [Machine translations](machine-translations.md).

## Reviews and determinations

### `GIVE_STAFF_LEAD_PERMS`

Boolean, default `false`.

Let all staff change the external reviewers of a submission. Normally only the lead of the submission and superusers can do this.

### `REVIEW_VISIBILITY_DEFAULT`

String, default `private`.

The pre-selected visibility in review forms. `private` makes reviews visible only to staff, `reviewers` makes them visible to other reviewers and staff.

### `REVIEW_SCORE_SHOW_TOTAL`

Boolean, default `false`.

Show the total (sum) of a review's scored answers instead of their average. Affects the "Reviews & assignees" block on the submission page, the review page and the all-reviews comparison table. The overall score in the "Reviews & assignees" block is then the sum of every review's total, rather than the average of their averages.

### `REVIEW_OTHERS_VISIBLE`

String, default `always`.

Control if reviewers and community reviewers can see other people's reviews, opinions, scores and recommendations on a submission. Staff always see all reviews.

* `always`: the visibility set on each review decides.
* `after_own_review`: hidden until the user has submitted their own review of the submission. Draft reviews do not count. Agreeing with another review, possible if the setting was `always` before, counts as a review.
* `never`: always hidden. The "Reviews & assignees" block only lists the user's own review, once they have submitted it, and the opinions others have added to it.

Both `after_own_review` and `never` override the visibility set on each review, so even reviews shared with "Reviewers and Staff" are hidden. They affect the "Reviews & assignees" block and the review pages. Reviewers can not add opinions either: a reviewer agrees with another review or submits their own, never both, and here they only see other reviews after submitting their own, if at all. The reviews column is removed from all submission lists for reviewers and community reviewers, also on submissions they have reviewed.

### `REVIEW_RATE_CHOICES`

JSON, default `{}`.

Change the labels of, or disable, review score choices. A JSON object keyed by score value (`0`–`5`, and `99` for "n/a - choose not to answer"). A string sets a new label, `null`, `false` or `""` disables the choice.

If the n/a choice is disabled, score fields start out empty instead of at n/a, so reviewers have to pick a score in required score fields. An optional score field left empty still counts as n/a. Existing reviews that used a disabled choice still show its label. Labels set here are not translated.

Example: `REVIEW_RATE_CHOICES='{"0": null, "3": "3. Okay", "99": "n/a"}'`

### `TRANSITION_AFTER_ASSIGNED`

Boolean, default `false`.

Move submissions to internal review automatically when all reviewer roles have been assigned. Applies to new applications and to proposals in discussion.

### `TRANSITION_AFTER_REVIEWS`

Integer, default `0` (off).

Move submissions forward automatically when reviews are submitted:

* The first review moves a new application to internal review, and a proposal in discussion to proposal internal review.
* When a submission in internal review has the set number of reviews, it moves to "Ready for discussion". In external review only reviews by external reviewers are counted.

Set it to the number of reviews required, e.g. `TRANSITION_AFTER_REVIEWS=2`. For backwards compatibility `true` is read as `1` and `false` as `0`.

### `DETERMINATION_DETAILS_ACCESS_APPLICANT`

Boolean, default `true`.

Let applicants see the detailed answers of determinations on their own submissions. The determination message is always shown to them.

## Projects

### `PROJECTS_ENABLED`

Boolean, default `false`.

Enable projects: contracting, invoicing and reporting for approved submissions. When disabled, all project pages and menu items are hidden.

### `PROJECTS_AUTO_CREATE`

Boolean, default `false`.

Create a project automatically when a submission is approved for funding.

### `PROJECTS_ALLOW_MULTIPLE`

Boolean, default `false`.

Allow more than one project to be created from the same submission.

### `PROJECTS_DEFAULT_STATUS`

String, default `draft`.

The status new projects start in, both when created automatically and as the pre-selected status in the project creation form. One of `draft`, `internal_approval`, `contracting`, `invoicing_and_reporting`, `closing` or `complete`. Invalid values fall back to `draft`.

### `PROJECTS_START_AFTER_CONTRACTING`

Boolean, default `true`.

Set the project start date when the contracting phase is completed, and only show it from then on. When disabled, the start date is set when the project is created.

### `STAFF_UPLOAD_CONTRACT`

Boolean, default `false`.

Let staff upload contracts. Normally only the contracting team can do this.

### `PROJECTS_TABLE_EXCLUDED_FIELDS`

List, default `contract_number`.

Columns and filters to hide in the project list. Each value hides the column and its filter, where they exist. Possible values: `status`, `lead` (filter only), `contractor`, `fund`, `reporting`, `last_payment_request`, `end_date` and `contract_number`.

## Navigation

### `APPLY_NAV_MENU_ITEMS`

JSON, default empty (use the built-in menu).

Replace the main menu. A JSON list of menu items. Each item has a `title`, a `url` and a `permission_method` (Python path to a function that takes a user and returns whether the item is shown). Items can have an `active_url_regex` and a list of `sub_items` with the same format.

```json
[
    {
        "title": "My Dashboard",
        "url": "/dashboard/",
        "permission_method": "hypha.apply.users.decorators.has_dashboard_access"
    }
]
```

### `APPLY_NAV_SUBMISSIONS_ITEMS`

JSON, default empty (use the built-in sub menu).

Replace the sub menu of the "Submissions" menu item. A JSON list in the same format as the `sub_items` in `APPLY_NAV_MENU_ITEMS`.

## Notifications

See also [Setting up notifications](setup-notifications.md).

### `SEND_MESSAGES`

Boolean, default `false`.

Send e-mails, Slack messages etc. from Hypha. Set to `true` in production. When disabled, messages are only logged, and their content is shown as a message in the browser.

### `SEND_READY_FOR_REVIEW`

Boolean, default `true`.

E-mail reviewers when submissions are ready for them to review.

### `SEND_TRANSITION_EMAIL`

Boolean, default `true`.

E-mail applicants when the status of their submission changes. Determination e-mails are not affected by this setting.

### `ACTIVITY_DIGEST_RECIPIENT_EMAILS`

List, default empty.

E-mail addresses that get a digest of all activity when the `send_staff_email_digest` management command is run. Run it with e.g. cron to send a daily digest.

## E-mail settings

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SERVER_EMAIL` | not set | The address e-mails are sent from. Also used as `DEFAULT_FROM_EMAIL`. |
| `EMAIL_SUBJECT_PREFIX` | empty | Text added to the start of the subject of all e-mails. |

### SMTP

By default Hypha sends e-mail with SMTP.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `EMAIL_HOST` | not set | The SMTP server. |
| `EMAIL_PORT` | not set | The SMTP port. |
| `EMAIL_HOST_USER` | not set | The SMTP user name. |
| `EMAIL_HOST_PASSWORD` | not set | The SMTP password. |
| `EMAIL_USE_TLS` | `false` | Use STARTTLS, usually on port 587. |
| `EMAIL_USE_SSL` | `false` | Use implicit TLS, usually on port 465. |

### Mailgun

With the production settings, Hypha sends e-mail with the [Mailgun](https://www.mailgun.com/) API when `MAILGUN_API_KEY` is set. This uses [Anymail](https://anymail.dev/en/stable/), so other e-mail services can be set up in `local.py`.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `MAILGUN_API_KEY` | not set | Mailgun API key. Enables Mailgun. |
| `EMAIL_HOST` | not set | The Mailgun sender domain. |
| `MAILGUN_API_URL` | `https://api.mailgun.net/v3` | Mailgun API URL. Use `https://api.eu.mailgun.net/v3` for the EU region. |
| `ANYMAIL_WEBHOOK_SECRET` | not set | Secret for Mailgun tracking webhooks, used to update the delivery status of messages. |

## Slack settings

Hypha can post notifications to Slack channels. Users are mentioned in the messages if their Slack user ID is set on their account. Each fund and lab can set its own Slack channels, which are then used instead of `SLACK_DESTINATION_ROOM`.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SLACK_TOKEN` | not set | Slack bot token. Required to send messages. |
| `SLACK_USERNAME` | `Hypha` | The name messages are posted as. |
| `SLACK_DESTINATION_ROOM` | not set | The default channel to post to, e.g. `#hypha`. |
| `SLACK_DESTINATION_ROOM_COMMENTS` | not set | Extra channel that new comments are also posted to. |
| `SLACK_TYPE_COMMENTS` | empty (all) | Only post comments with these visibilities to `SLACK_DESTINATION_ROOM_COMMENTS`. Possible values: `applicant`, `team`, `reviewers` and `all`. |
| `SLACK_ENDPOINT_URL` | `https://slack.com/api/chat.postMessage` | The Slack API endpoint. |

## Celery and Redis

Celery is used to send e-mails and Slack messages in the background. By default all tasks are run right away, in the web process, and no broker is needed.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `CELERY_TASK_ALWAYS_EAGER` | `true` | Run tasks right away instead of sending them to a broker. Set to `false` to use Celery workers. |
| `CELERY_BROKER_URL` | not set | The broker URL, see the [Celery docs](https://docs.celeryq.dev/en/stable/getting-started/first-steps-with-celery.html). |
| `CELERY_RESULT_BACKEND` | not set | The result backend URL. |
| `CELERY_REDIS_MAX_CONNECTIONS` | `20` | Max number of connections to Redis. |
| `REDIS_URL` | not set | Redis URL, set by Heroku's Key-Value Store. |
| `REDIS_SSL_CERT_REQS` | `CERT_REQUIRED` | TLS certificate verification for `rediss://` URLs: `CERT_REQUIRED`, `CERT_OPTIONAL` or `CERT_NONE`. |

!!! note

    If `REDIS_URL` is set and neither `CELERY_BROKER_URL` nor `CELERY_RESULT_BACKEND` is, both are set from `REDIS_URL`. `REDIS_URL` and `REDIS_SSL_CERT_REQS` are mainly meant for Heroku's Key-Value Store. For more complex TLS needs, set the broker and result backend URLs and configure TLS with URL parameters.

## Static and media files

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `STATIC_DIR` | `static/` in the project root | Where `collectstatic` puts static files (`STATIC_ROOT`). |
| `STATIC_URL` | `/static/` | URL of static files. |
| `MEDIA_DIR` | `media/` in the project root | Where uploaded files are stored (`MEDIA_ROOT`). |
| `MEDIA_URL` | `/media/` | URL of uploaded files. |

### S3 settings

Uploaded files can be stored in an S3 compatible bucket. S3 storage is enabled when `AWS_STORAGE_BUCKET_NAME` is set. Public files (e.g. images on pages) and private files (e.g. application uploads) can be stored in different buckets. Private files are served through Hypha so access can be checked.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `AWS_ACCESS_KEY_ID` | not set | Access key. |
| `AWS_SECRET_ACCESS_KEY` | not set | Secret key. |
| `AWS_STORAGE_BUCKET_NAME` | not set | The bucket. Enables S3 storage. |
| `AWS_PUBLIC_BUCKET_NAME` | `AWS_STORAGE_BUCKET_NAME` | Bucket for public files. |
| `AWS_PRIVATE_BUCKET_NAME` | `AWS_STORAGE_BUCKET_NAME` | Bucket for private files. |
| `AWS_PUBLIC_CUSTOM_DOMAIN` | not set | Custom domain for public file URLs, e.g. a CDN. |
| `AWS_PRIVATE_CUSTOM_DOMAIN` | not set | Custom domain for signed private file URLs. |
| `AWS_QUERYSTRING_EXPIRE` | `3600` | How long signed private file URLs are valid, in seconds. |

Other [django-storages S3 settings](https://django-storages.readthedocs.io/en/latest/backends/amazon-S3.html), like `AWS_S3_REGION_NAME`, can be set in `local.py`.

## Front-end cache

When both are set, Wagtail purges pages from the Cloudflare cache when they are published. See [Wagtail frontend cache](https://docs.wagtail.org/en/stable/reference/contrib/frontendcache.html).

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `CLOUDFLARE_BEARER_TOKEN` | not set | Cloudflare API token with permission to purge the cache. |
| `CLOUDFLARE_API_ZONEID` | not set | Cloudflare zone ID. |

## Security

### HTTPS and headers

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SECURE_SSL_REDIRECT` | `true` | Redirect all HTTP requests to HTTPS. Off in the development settings. |
| `SECURE_HSTS_SECONDS` | not set | Send a `Strict-Transport-Security` header with this max age, in seconds. |
| `SECURE_CONTENT_TYPE_NOSNIFF` | `true` | Send the `X-Content-Type-Options: nosniff` header. |
| `SECURE_REFERRER_POLICY` | `strict-origin-when-cross-origin` | The `Referrer-Policy` header. |

The production settings also make the session, CSRF and elevate cookies secure (HTTPS only).

### Basic auth settings

Put the whole site behind HTTP basic authentication, with IP and host whitelisting. Good for test sites. See [django-basic-auth-ip-whitelist](https://github.com/tm-kn/django-basic-auth-ip-whitelist).

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `BASIC_AUTH_ENABLED` | `false` | Enable basic authentication. |
| `BASIC_AUTH_LOGIN` | not set | User name. |
| `BASIC_AUTH_PASSWORD` | not set | Password. |
| `BASIC_AUTH_WHITELISTED_HTTP_HOSTS` | empty | Host names that do not require basic authentication. |
| `BASIC_AUTH_WHITELISTED_IP_NETWORKS` | empty | IP networks that do not require basic authentication, e.g. `192.168.0.0/24`. |

## Heroku

Only needed if you host Hypha on Heroku, see [Heroku deployment](../deployment/production/heroku.md).

### `ON_HEROKU`

Boolean, default `false`. Only used by the production settings.

Set to `true` when running on Heroku. This sets `ALLOWED_HOSTS` to allow all hosts since the Heroku router takes care of that.

## Sentry

Track errors and performance with [Sentry](https://sentry.io). See [Setting up error and performance monitoring](setup-error-performance-monitoring.md).

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `SENTRY_DSN` | not set | The Sentry DSN. Enables error tracking in Python. |
| `SENTRY_PUBLIC_KEY` | not set | The Sentry public key. Enables error tracking in the browser. |
| `SENTRY_TRACES_SAMPLE_RATE` | `0` | Share of requests to trace for performance monitoring, from `0` to `1`. |
| `SENTRY_PROFILE_SESSION_SAMPLE_RATE` | `0` | Share of sessions to profile, from `0` to `1`. |
| `SENTRY_ENVIRONMENT` | `production` | The environment name reported to Sentry, e.g. `staging`. |
| `SENTRY_DEBUG` | `false` | Turn on Sentry debug logging. |
| `SENTRY_DENY_URLS` | empty | URLs to not track in the browser. |

## Development settings

These can be set in `local.py` when using the development settings.

| Setting | Default | Description |
| ------- | ------- | ----------- |
| `DEBUG` | `true` | Django debug mode. Also enables the Django Debug Toolbar. |
| `RELOAD` | `true` | Reload the browser automatically when files change (only when `DEBUG` is on). |
| `LOCAL_FILE_EMAIL` | `false` | Write e-mails to files in `var/mail/` instead of the console. |
| `LOCAL_FILE_LOGGING` | `false` | Write debug logs to `var/log/debug.log`. |
