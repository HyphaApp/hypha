from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from hypha.apply.users.utils import get_user_by_email, oauth_required

UserModel = get_user_model()


class CustomModelBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(UserModel.USERNAME_FIELD)
        if username is None or password is None:
            return

        user = get_user_by_email(username)
        if not user:
            # Run the default password hasher once to reduce the timing
            # difference between an existing and a nonexistent user (#20760).
            UserModel().set_password(password)
        else:
            if user.check_password(password) and self.user_can_authenticate(user):
                return user

    def user_can_authenticate(self, user):
        """Refuse users that must log in with OAuth.

        Every login except OAuth uses this backend, and Django also calls this
        on each request, via `get_user()`. So whichever way a session was
        started, it does not work for a user that must log in with OAuth.
        """
        return super().user_can_authenticate(user) and not oauth_required(user.email)
