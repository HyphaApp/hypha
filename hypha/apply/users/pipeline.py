"""Steps for SOCIAL_AUTH_PIPELINE, the OAuth login."""

from social_core.exceptions import AuthPolicyError

from .utils import ascii_email


def check_email(backend, details, user=None, *args, **kwargs):
    """Convert the email address from the provider to ASCII, or refuse the login.

    Must run before `associate_by_email`, which looks up the account with a plain
    `iexact`. An address without an ASCII form is refused, it could match the
    account of another address, see ascii_email(). A user that is already known,
    by an earlier OAuth login or by being logged in, is not looked up by address.
    """
    email = details.get("email")
    if user or not email:
        return None
    email = ascii_email(email.strip())
    if not email:
        raise AuthPolicyError(
            backend, "The email address has no ASCII form", stage="pipeline"
        )
    return {"details": {**details, "email": email}}
