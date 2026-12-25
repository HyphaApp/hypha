import string
import zoneinfo
from datetime import timedelta

import idna
import nh3
from django.conf import settings
from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import EmailValidator
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import formats, timezone
from django.utils.crypto import get_random_string
from django.utils.encoding import punycode
from django.utils.http import url_has_allowed_host_and_scheme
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


# RFC 5321 path limit, and the max_length of User.email.
EMAIL_MAX_LENGTH = 254


def ascii_email(email):
    """Return `email` with a non-ASCII domain in punycode, or None if it has no ASCII form.

    Addresses are stored and looked up in ASCII. A non-ASCII one could be a
    lookalike that `iexact` treats as another address: PostgreSQL compares with
    UPPER(), and with a UTF-8 locale UPPER('ı') is 'I', so "bob@gmaıl.com"
    matches "bob@gmail.com" (CVE-2019-19844). Keeping every address ASCII is
    what makes the plain `iexact` lookups safe.

    A non-ASCII domain has an ASCII form, its punycode ("kalle@sjöboda.se" is
    "kalle@xn--sjboda-xxa.se"). Chromium-based browsers submit that for
    `<input type="email">`, other browsers may submit the address as typed. A
    non-ASCII local part has no ASCII form.

    The conversion is UTS #46 non-transitional (IDNA 2008), like browsers do,
    so "straße.de" is "xn--strae-oqa.de" and not "strasse.de" as Python's
    built-in IDNA 2003 codec would make it.
    """
    # No valid address is longer, and punycode only makes a domain longer. The
    # cap also keeps the IDNA work small for unvalidated input.
    if len(email) > EMAIL_MAX_LENGTH:
        return None
    if email.isascii():
        return email
    local_part, at, domain = email.rpartition("@")
    if not at or not local_part.isascii():
        return None
    labels = []
    for label in domain.split("."):
        if not label.isascii():
            try:
                label = idna.encode(label, uts46=True, transitional=False).decode(
                    "ascii"
                )
            except UnicodeError:
                return None
            # UTS #46 maps some characters to plain ASCII, e.g. fullwidth
            # "ｇｍａｉｌ" to "gmail" and "．" to ".", which could turn a lookalike
            # into the address it imitates.
            if not label.startswith("xn--") or "." in label:
                return None
        labels.append(label)
    email = f"{local_part}@{'.'.join(labels)}"
    # Punycode is longer than what was typed, so check the result too.
    return email if len(email) <= EMAIL_MAX_LENGTH else None


def legacy_ascii_email(email):
    """Return the ASCII form of the stored address `email`, or None if it may be another address.

    For addresses stored before they had to be ASCII, use ascii_email() for what
    a user types. Mail to "straße.de" may have gone to "strasse.de" (IDNA 2003),
    and whoever got it has not shown that they own "xn--strae-oqa.de" (IDNA 2008),
    the domain ascii_email() returns. Only convert when both versions give the
    same domain, like for most.

    Which one was used can't be told from the address. Django's mail backends use
    IDNA 2003, Anymail (Mailgun) did so before 14.0 and then changed to IDNA 2008.
    So don't go by what the current mail backend uses.
    """
    email = email.strip()
    converted = ascii_email(email)
    if converted is None or email.isascii():
        return converted
    try:
        mail_domain = punycode(email.rpartition("@")[2])
    except UnicodeError:
        return None
    if mail_domain.lower() != converted.rpartition("@")[2].lower():
        return None
    return converted


def clean_ascii_email(value):
    """Return the form value `value` in ASCII, see ascii_email(), or raise ValidationError."""
    if not value:
        return value
    email = ascii_email(value)
    if email is None:
        raise ValidationError(EmailValidator.message, code="invalid")
    return email


def emails_match(email_a, email_b) -> bool:
    """Return True if two email addresses are the same address.

    Case and surrounding whitespace are ignored, and a legacy address with a
    non-ASCII domain matches its punycode form, if mail to it must have gone
    there. The ASCII forms are compared, see legacy_ascii_email(), since `lower()` turns some
    non-ASCII characters into ASCII ones, e.g. the Kelvin sign into "k". An
    address without an ASCII form only matches itself.
    """
    email_a = (email_a or "").strip()
    email_b = (email_b or "").strip()
    if email_a == email_b:
        return True
    ascii_a, ascii_b = legacy_ascii_email(email_a), legacy_ascii_email(email_b)
    if ascii_a is None or ascii_b is None:
        return False
    return ascii_a.lower() == ascii_b.lower()


def get_users_by_email(email):
    """Return all accounts with this address, in any case.

    There is more than one only for legacy accounts.
    """
    users = get_user_model().objects.all()
    email = ascii_email(email.strip()) if email else None
    return users.filter(email__iexact=email) if email else users.none()


def get_user_by_email(email):
    qs = get_users_by_email(email)  # case insensitive matching

    # if multiple accounts then check with case sensitive search
    if len(qs) > 1:
        qs = qs.filter(email=ascii_email(email.strip()))  # case sensitive matching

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


def login_ratelimit_key(group, request):
    """Per-account rate-limit key for the two-factor login wizard.

    The wizard prefixes its fields, so the account identifier arrives as
    `auth-username`, not `email`. The later steps (OTP, backup token) post no
    username at all, and neither do the passwordless views that share this
    decorated `dispatch` — those fall back to the client IP.

    Never return a constant for the missing-field case: django-ratelimit hashes
    whatever it is given, so every such request would land in a single bucket
    and any one client could exhaust login for everybody.
    """
    username = request.POST.get("auth-username", "").strip().lower()
    return username or f"ip:{_get_ip(request)}"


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


def strip_html_and_nerf_urls(value: str):
    # Remove all HTML tags. This prohibits HTML without creating hurdles.
    cleaned_value = nh3.clean(value, tags=set())
    # Remove all colons and slashes to nerf URLs regardless of HTML tags.
    cleaned_value = cleaned_value.replace(":", "")
    cleaned_value = cleaned_value.replace("/", "")
    return cleaned_value
