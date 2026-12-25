from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.forms import PasswordResetForm as DjPasswordResetForm
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from rolepermissions import roles
from wagtail.users.forms import UserCreationForm, UserEditForm

from .models import AuthSettings
from .utils import (
    clean_ascii_email,
    emails_match,
    strip_html_and_nerf_urls,
)

User = get_user_model()


class CustomAuthenticationForm(AuthenticationForm):
    """Form to collect the email and password for login.

    Add "Remember me" checkbox that extends session time.

    Adds login extra text and user content to the form, if configured in the
    wagtail auth settings.
    """

    if settings.SESSION_COOKIE_AGE <= settings.SESSION_COOKIE_AGE_LONG:
        remember_me = forms.BooleanField(
            label=_("Remember me"),
            help_text=_(
                "On trusted devices only, keeps you logged in for a longer period."
            ),
            required=False,
            widget=forms.CheckboxInput(),
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user_settings = AuthSettings.load(request_or_site=self.request)
        self.extra_text = self.user_settings.extra_text
        # Enable passkey autofill (conditional mediation) on the username field
        self.fields["username"].widget.attrs["autocomplete"] = "username webauthn"
        if self.user_settings.consent_show:
            self.fields["consent"] = forms.BooleanField(
                label=self.user_settings.consent_text,
                help_text=mark_safe(self.user_settings.consent_help),
                required=True,
            )


class PasswordlessAuthForm(forms.Form):
    """Form to collect the email for passwordless login or signup (if enabled).

    Adds login extra text and user content to the form, if configured in the
    wagtail auth settings.
    """

    email = forms.EmailField(
        label=_("Email address"),
        required=True,
        max_length=254,
        widget=forms.EmailInput(
            attrs={"autofocus": True, "autocomplete": "username webauthn"}
        ),
    )

    if settings.SESSION_COOKIE_AGE <= settings.SESSION_COOKIE_AGE_LONG:
        remember_me = forms.BooleanField(
            label=_("Remember me"),
            help_text=_(
                "On trusted devices only, keeps you logged in for a longer period."
            ),
            required=False,
            widget=forms.CheckboxInput(),
        )

    def clean_email(self):
        return clean_ascii_email(self.cleaned_data["email"])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = kwargs.pop("request", None)
        self.user_settings = AuthSettings.load(request_or_site=self.request)
        self.extra_text = self.user_settings.extra_text
        if self.user_settings.consent_show:
            self.fields["consent"] = forms.BooleanField(
                label=self.user_settings.consent_text,
                help_text=mark_safe(self.user_settings.consent_help),
                required=True,
            )


class PasswordResetForm(DjPasswordResetForm):
    """Look up the account by the ASCII form of the address, like login does."""

    def clean_email(self):
        return clean_ascii_email(self.cleaned_data["email"])


class CustomUserAdminFormBase:
    error_messages = {
        "duplicate_username": _("A user with that email already exists."),
        "password_mismatch": _("The two password fields didn't match."),
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # HACK: Wagtail admin doesn't work with custom User models that do not have first/last name.
        self.fields["first_name"].label = ""
        self.fields["first_name"].required = False
        self.fields["first_name"].widget = forms.HiddenInput(
            attrs={"value": "Not used - see full_name"}
        )
        self.fields["last_name"].label = ""
        self.fields["last_name"].required = False
        self.fields["last_name"].widget = forms.HiddenInput(
            attrs={"value": "Not used - see full_name"}
        )

        for field_name in ("password1", "password2"):
            if field_name in self.fields:
                self.fields[field_name].widget.attrs["data_plain"] = True

    def clean_email(self):
        email = self.cleaned_data["email"]
        # An unchanged address is kept as is, so an account with a legacy
        # address (non-ASCII or a case duplicate) can still be edited, e.g.
        # deactivated.
        if self.instance.pk and email == self.instance.email:
            return email
        email = clean_ascii_email(email)
        # Wagtail's own check only refuses an exact match, this one any case.
        if (
            User.objects.filter(email__iexact=email)
            .exclude(pk=self.instance.pk)
            .exists()
        ):
            raise forms.ValidationError(
                self.error_messages["duplicate_username"],
                code="duplicate_username",
            )
        return email


class GroupsModelMultipleChoiceField(forms.ModelMultipleChoiceField):
    """
    A custom ModelMultipleChoiceField utilized to provide a custom label for the group prompts
    """

    @classmethod
    def get_group_mmcf(
        cls, model_multiple_choice_field: forms.Field
    ):  # Handle the insertion of group help text
        group_field_dict = model_multiple_choice_field.__dict__
        queryset = group_field_dict[
            "_queryset"
        ]  # Pull the queryset form the group field
        unneeded_keys = ("empty_label", "_queryset")
        for key in unneeded_keys:
            group_field_dict.pop(
                key, None
            )  # Pop unneeded keys/values, ignore if they don't exist.

        # Overwrite the existing group's ModelMultipleChoiceField with the custom GroupsModelMultipleChoiceField that will provide the help text
        return GroupsModelMultipleChoiceField(queryset=queryset, **group_field_dict)

    def label_from_instance(self, group_obj):
        """
        Overwriting ModelMultipleChoiceField's label from instance to provide help_text (if it exists)
        """
        help_text = getattr(
            roles.registered_roles.get(group_obj.name, {}), "help_text", ""
        )
        if help_text:
            return mark_safe(
                f'<div><div>{group_obj.name}</div><div class="help">{help_text}</div></div>'
            )
        return group_obj.name


class CustomUserEditForm(CustomUserAdminFormBase, UserEditForm):
    """
    A custom UserEditForm used to provide custom fields (ie. custom group fields)
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Overwrite the existing group's ModelMultipleChoiceField with the custom GroupsModelMultipleChoiceField that will provide the help text
        self.fields["groups"] = GroupsModelMultipleChoiceField.get_group_mmcf(
            self.fields["groups"]
        )

    class Meta(UserEditForm.Meta):
        fields = UserEditForm.Meta.fields | {"full_name", "slack"}


class CustomUserCreationForm(CustomUserAdminFormBase, UserCreationForm):
    def __init__(self, register_view=False, request=None, *args, **kwargs):
        self.request = request
        super().__init__(*args, **kwargs)

        self.user_settings = AuthSettings.load(request_or_site=self.request)
        if register_view and self.user_settings.consent_show:
            self.fields["consent"] = forms.BooleanField(
                label=self.user_settings.consent_text,
                help_text=mark_safe(self.user_settings.consent_help),
                required=True,
            )

        # Overwrite the existing group's ModelMultipleChoiceField with the custom GroupsModelMultipleChoiceField that will provide the help text
        self.fields["groups"] = GroupsModelMultipleChoiceField.get_group_mmcf(
            self.fields["groups"]
        )

    class Meta(UserCreationForm.Meta):
        fields = UserCreationForm.Meta.fields | {"full_name", "slack"}


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "email", "slack"]

    def __init__(self, *args, **kwargs):
        self.request = kwargs.pop("request", None)
        super().__init__(*args, **kwargs)
        if not self.instance.is_org_faculty:
            del self.fields["slack"]

        if self.request is not None:
            backend = self.request.session["_auth_user_backend"]
            if "social_core.backends" in backend:
                # User is registered with oauth - no password change allowed
                email_field = self.fields["email"]
                email_field.disabled = True
                email_field.required = False
                email_field.help_text = _(
                    "You are registered using OAuth, please contact an admin if you need to change your email address."
                )

    def clean_slack(self):
        slack = self.cleaned_data["slack"]
        if slack:
            slack = slack.strip()
            if " " in slack:
                raise forms.ValidationError(_("Slack names must not include spaces"))

            if not slack.startswith("@"):
                slack = "@" + slack

        return slack

    def clean_full_name(self):
        return strip_html_and_nerf_urls(self.cleaned_data["full_name"])

    def clean_email(self):
        email = self.cleaned_data["email"]
        current_email = self.initial.get("email")
        # Unchanged: keep it as stored, so a legacy non-ASCII address
        # doesn't block saving the profile.
        if email == current_email:
            return current_email
        email = clean_ascii_email(User.objects.normalize_email(email))
        # A case-only change, or to the punycode form of a legacy non-ASCII
        # domain, is the same address. AccountView saves it directly
        # (emails_match), without the change flow, unless another account holds
        # it. A case-only change is only stopped by exactly this address, so
        # legacy case duplicates can be corrected. Any other change must not
        # create a new case duplicate.
        if emails_match(email, current_email):
            is_case_change = email.lower() == current_email.lower()
            lookup = "email" if is_case_change else "email__iexact"
            others = User.objects.exclude(pk=self.instance.pk)
            if others.filter(**{lookup: email}).exists():
                return current_email
        return email

    def validate_unique(self):
        # A new email is never saved from this form, it goes through the
        # confirmation flow. Skipping the unique check on it here avoids a form
        # error that would reveal whether an address is registered.
        exclude = self._get_validation_exclusions() | {"email"}
        try:
            self.instance.validate_unique(exclude=exclude)
        except forms.ValidationError as e:
            self._update_errors(e)


def get_become_user_choices():
    """Returns list of active non-superusers with their roles as choice tuples.

    Returns:
        list: Tuples of (user_id, formatted_label) for form choices
    """
    active_users = (
        User.objects.filter(is_active=True, is_superuser=False)
        .prefetch_related("groups")
        .order_by("last_login")
    )

    def format_user_label(user):
        role_names = user.get_role_names()
        if not role_names:
            return str(user)
        roles_text = ", ".join(map(str, role_names))
        return f"{user} ({roles_text})"

    return [(user.pk, format_user_label(user)) for user in active_users]


class BecomeUserForm(forms.Form):
    user_pk = forms.ChoiceField(
        help_text=_("Only includes active, non-superusers"),
        choices=get_become_user_choices,
        label="",
        required=False,
    )
    user_pk.widget.attrs.update({"data-js-choices": ""})


class Disable2FAConfirmationForm(forms.Form):
    confirmation_text = forms.CharField(
        label=_('To proceed, type "disable" below and then click on "confirm":'),
        strip=True,
        # add widget with autofocus to avoid password autofill
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "off"}),
    )

    def clean_confirmation_text(self):
        text = self.cleaned_data["confirmation_text"]
        if text != "disable":
            raise forms.ValidationError(
                _("Incorrect input."),
                code="confirmation_text_incorrect",
            )
        return text
