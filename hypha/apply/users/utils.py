import html
import string
import unicodedata
import zoneinfo
from datetime import timedelta

import nh3
from django.conf import settings
from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.sessions.models import Session
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import formats, timezone
from django.utils.crypto import get_random_string
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import get_text_list
from django.utils.timesince import timesince
from django.utils.translation import gettext as _
from django_ratelimit.core import _get_ip

from .tokens import ActivationTokenGenerator, EmailChangeTokenGenerator


def humanize_timeout(seconds):
    """
    Return a timeout in seconds as a translated duration, e.g. "15 minutes"
    or "1 day", for telling users how long a one time link or code is valid.
    Replace none breaking space chars for plain text e-mails.
    """
    now = timezone.now()
    return timesince(now - timedelta(seconds=seconds), now).replace("\xa0", " ")


def emails_match(email_a, email_b) -> bool:
    """Return True if two email addresses are the same address.

    Case and surrounding whitespace are ignored. Use this for every comparison
    of two addresses, and get_users_by_email() to look up accounts.
    """
    # Lowercase as bytes, that only changes ASCII letters. str.lower() also turns
    # the look-alike Kelvin sign, "\u212a", into "k", but it is another address.
    a, b = ((email or "").strip().encode().lower() for email in (email_a, email_b))
    return a == b


def get_users_by_email(email):
    """Return all accounts with this address, ignoring case and whitespace around it.

    There is more than one only for legacy accounts.

    The database compares the case. Depending on its collation that may also match
    non-ASCII letters, such as "ü" and "Ü", which emails_match() never does.
    """
    users = get_user_model().objects.all()
    email = (email or "").strip()
    return users.filter(email__iexact=email) if email else users.none()


def get_user_by_email(email):
    qs = get_users_by_email(email)  # case insensitive matching

    # if multiple accounts then check with case sensitive search
    if len(qs) > 1:
        qs = qs.filter(email=email.strip())  # case sensitive matching

    if len(qs) == 0:
        return

    user = qs[0]
    return user


def is_user_already_registered(email: str) -> tuple[bool, str]:
    """
    Checks if a specified user is already registered.
    Returns a tuple containing a boolean value that indicates if the user exists
    and in case he does whats the duplicated attribute
    """
    if get_users_by_email(email).exists():
        return (True, _("Email is already in use."))

    return (False, "")


def can_use_oauth_check(user):
    """
    Checks that the user belongs to the whitelisted domains.
    Anonymous or non-whitelisted email domains cannot log in
    or associate OAuth accounts
    """
    try:
        domain = user.email.split("@")[-1]
        whitelisted_domains = {
            *settings.SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS,
            *settings.SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS,
        }
        return domain in whitelisted_domains
    except AttributeError:
        # Anonymous user or setting not defined
        pass
    return False


def get_configured_oauth_providers() -> dict[str, list[str]]:
    """Return the domain whitelist of each fully configured OAuth provider."""
    providers = {}
    if (
        settings.SOCIAL_AUTH_GOOGLE_OAUTH2_KEY
        and settings.SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET
    ):
        providers["Google"] = settings.SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS
    if (
        settings.SOCIAL_AUTH_OKTA_OAUTH2_KEY
        and settings.SOCIAL_AUTH_OKTA_OAUTH2_SECRET
        and settings.SOCIAL_AUTH_OKTA_OAUTH2_API_URL
    ):
        providers["Okta"] = settings.SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS
    return providers


def force_oauth_enabled() -> bool:
    """
    Whether there can be users that must log in with OAuth. Most sites do not use
    OAuth, check this before doing any work just to find an email address.
    """
    return bool(
        settings.SOCIAL_AUTH_FORCE_OAUTH_DOMAINS and get_configured_oauth_providers()
    )


def get_required_oauth_providers(email: str) -> list[str]:
    """
    Return the names of the OAuth providers the owner of `email` must log in
    with, empty if they may log in any way they like.

    Only looks at the domain of the address, so telling a visitor about the
    result does not reveal whether there is an account. Providers that the user
    could not log in with, not fully configured or not accepting the domain,
    are skipped. That way nobody is locked out.
    """
    if not force_oauth_enabled():
        return []

    # Domains are case insensitive, as when social_core checks the whitelist.
    domain = email.split("@")[-1].lower()
    if domain not in {d.lower() for d in settings.SOCIAL_AUTH_FORCE_OAUTH_DOMAINS}:
        return []

    return [
        name
        for name, whitelist in get_configured_oauth_providers().items()
        # An empty whitelist accepts all domains.
        if not whitelist or domain in {d.lower() for d in whitelist}
    ]


def oauth_required(email: str) -> bool:
    """Whether the owner of `email` must log in with OAuth."""
    return bool(get_required_oauth_providers(email))


def oauth_required_message(email: str) -> str:
    return _(
        "Users with an @{domain} email address must log in with {providers}."
    ).format(
        domain=email.split("@")[-1].lower(),
        providers=get_text_list(get_required_oauth_providers(email), _("or")),
    )


def get_email_context(user=None, site=None, **extra):
    """
    Build the template context shared by the account emails: organisation
    details, plus the recipient's names and the site when given.
    """
    context = {
        "ORG_EMAIL": settings.ORG_EMAIL,
        "ORG_LONG_NAME": settings.ORG_LONG_NAME,
        "ORG_SHORT_NAME": settings.ORG_SHORT_NAME,
    }
    if user:
        context.update(
            user=user, name=user.get_full_name(), username=user.get_username()
        )
    if site:
        context.update(site=site)
    context.update(extra)
    return context


def get_other_sessions(request):
    """Yield the user's unexpired sessions, except the current one. Session data is encoded, so each one is decoded to check the user."""
    sessions = Session.objects.filter(expire_date__gt=timezone.now()).exclude(
        session_key=request.session.session_key
    )
    for session in sessions.iterator():
        if session.get_decoded().get(SESSION_KEY) == str(request.user.pk):
            yield session


def single_line(subject):
    """Force an email subject to a single line to avoid header-injection issues."""
    return "".join(subject.splitlines())


def send_activation_email(
    user,
    site=None,
    email_template="users/activation/email.txt",
    email_subject_template="users/activation/email_subject.txt",
    redirect_url="",
):
    """
    Send the activation email, with a link made by ActivationTokenGenerator.
    """
    token_generator = ActivationTokenGenerator()
    activation_path = reverse(
        "users:activate", kwargs=token_generator.make_url_kwargs(user)
    )
    if redirect_url:
        activation_path = f"{activation_path}?next={redirect_url}"

    context = get_email_context(
        user=user,
        site=site,
        activation_path=activation_path,
        timeout=humanize_timeout(token_generator.TIMEOUT),
    )

    subject = single_line(render_to_string(email_subject_template, context))
    message = render_to_string(email_template, context)
    user.email_user(subject, message, settings.DEFAULT_FROM_EMAIL)


def send_confirmation_email(user, updated_email, site=None):
    """
    Send the confirmation email to the new address, with a link made by
    EmailChangeTokenGenerator. The link only works for this user while they
    still hold their current email.
    """
    token_generator = EmailChangeTokenGenerator()
    activation_path = reverse(
        "users:confirm_email",
        kwargs={"token": token_generator.make_token(user, updated_email)},
    )

    context = get_email_context(
        user=user,
        site=site,
        unverified_email=updated_email,
        activation_path=activation_path,
        timeout=humanize_timeout(token_generator.TIMEOUT),
    )

    subject = single_line(
        _("Confirmation email for {unverified_email} at {ORG_LONG_NAME}").format(
            **context
        )
    )
    message = render_to_string("users/email_change/confirm_email.txt", context)
    send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [updated_email])


def send_email_in_use_email(updated_email, site=None):
    """
    Notify an address that someone tried to change their account email to it,
    when it already belongs to another account.
    """
    context = get_email_context(site=site, unverified_email=updated_email)

    subject = single_line(
        _("Email change request at {ORG_LONG_NAME}").format(**context)
    )
    message = render_to_string("users/email_change/email_in_use.txt", context)
    send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [updated_email])


def get_redirect_url(
    request, redirect_field: str, success_url_allowed_hosts=None
) -> str:
    """
    Return the user-originating redirect URL if it's safe.

    Args:
        request (HttpRequest): The request object.
        redirect_field (str): The name of a field containing the redirect URL.
        success_url_allowed_hosts (set): A set of allowed hosts for the redirect URL.
    """
    # If no allowed hosts are provided, use settings.ALLOWED_HOSTS
    if success_url_allowed_hosts is None:
        success_url_allowed_hosts = set(settings.ALLOWED_HOSTS)

    # Try to get the redirect URL from the request's POST data, and if it's not
    # there, try to get it from the request's GET data. If it's not in either,
    # default to an empty string.
    redirect_to = request.POST.get(redirect_field, request.GET.get(redirect_field, ""))

    # Check if the redirect URL is safe. If it is, return it. Otherwise, return
    # an empty string.
    url_is_safe = url_has_allowed_host_and_scheme(
        url=redirect_to,
        allowed_hosts={request.get_host(), *success_url_allowed_hosts},
        require_https=request.is_secure(),
    )
    return redirect_to if url_is_safe else ""


def generate_numeric_token(length=6):
    """
    Generate a random 6 digit string of numbers.
    We use this formatting to allow leading 0s.
    """
    return get_random_string(length, allowed_chars=string.digits)


def _account_ratelimit_key(request, field):
    """Return the address posted in `field`, or the client IP if there is none.

    The address is normalised, so another spelling of it does not get a bucket of
    its own. NFKC, since the login form does the same before it looks up the
    account: the Kelvin sign, "\\u212a", becomes "K". Uppercase, since that is how
    Postgres compares in an `iexact` lookup: the look-alike "ı" becomes "I" just
    like "i" does.

    Never return a constant for the missing-field case: django-ratelimit hashes
    whatever it is given, so every such request would land in a single bucket
    and any one client could exhaust login for everybody.
    """
    email = unicodedata.normalize("NFKC", request.POST.get(field, "")).strip().upper()
    return email or f"ip:{_get_ip(request)}"


def email_ratelimit_key(group, request):
    """Per-account rate-limit key for views that post a plain `email` field."""
    return _account_ratelimit_key(request, "email")


def login_ratelimit_key(group, request):
    """Per-account rate-limit key for the two-factor login wizard.

    The wizard prefixes its fields, so the account identifier arrives as
    `auth-username`, not `email`. The later steps (OTP, backup token) post no
    username at all, and neither do the passwordless views that share this
    decorated `dispatch` — those fall back to the client IP.
    """
    return _account_ratelimit_key(request, "auth-username")


def update_is_staff(request, user):
    """Determine if the user should have `is_staff`

    Django Admin is the only use for `is_staff`

    Args:
        request: The edit request object (unused)
        user: [`User`][hypha.apply.users.models.User] to modify

    """

    if not user.is_staff and user.is_apply_staff_admin:
        user.is_staff = True
        user.save()
    elif user.is_staff and not user.is_apply_staff_admin:
        user.is_staff = False
        user.save()


def get_zoneinfo(tz_name):
    """Return a ZoneInfo for tz_name, or None if invalid/empty."""
    if not tz_name or len(tz_name) > 64:
        return None
    try:
        return zoneinfo.ZoneInfo(tz_name)
    except (ValueError, OSError, KeyError):
        return None


def local_event_time(request):
    """Return a human-readable "now", localised to the user's timezone.

    Shared by the account-security notification emails (login, passkey
    added/removed) so the timestamp line reads the same across them.
    """
    tz_name = (
        getattr(request, "session", {}).get("user_timezone", "") if request else ""
    )
    user_tz = get_zoneinfo(tz_name)
    return "{} ({})".format(
        formats.date_format(
            timezone.localtime(timezone=user_tz), "SHORT_DATETIME_FORMAT"
        ),
        str(user_tz) if user_tz else timezone.get_current_timezone_name(),
    )


def passkeys_enabled() -> bool:
    """Passkeys require WEBAUTHN_RP_ID in production. In DEBUG (local/dev)
    we fall back to the request host so the feature can be exercised locally.
    """
    return bool(getattr(settings, "WEBAUTHN_RP_ID", None)) or settings.DEBUG


def strip_html_and_nerf_urls(value: str) -> str:
    """Return the value as plain text, without HTML tags, colons and slashes.

    The result reads the same if it ends up in HTML unescaped: it has no tags, and
    no entities that would turn into something else, e.g. "&#58;" into a colon.
    """
    while True:
        # Remove all HTML tags. This prohibits HTML without creating hurdles. nh3
        # returns HTML, unescape it so e.g. "&" does not come back as "&amp;".
        cleaned_value = html.unescape(nh3.clean(value, tags=set()))
        # Remove all colons and slashes to nerf URLs regardless of HTML tags.
        cleaned_value = cleaned_value.replace(":", "").replace("/", "")
        # Both steps can form new tags or entities, e.g. from "&lt;b&gt;" or
        # "&:#58;", so go on until there is nothing left to remove.
        if cleaned_value == value:
            return cleaned_value
        value = cleaned_value
