from django.apps import apps
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core import exceptions
from django.db import IntegrityError, models
from django.db.models.constants import LOOKUP_SEP
from django.db.models.utils import resolve_callables
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from django.utils.translation import override
from wagtail.admin.panels import FieldPanel, MultiFieldPanel
from wagtail.contrib.settings.models import BaseGenericSetting, register_setting
from wagtail.fields import RichTextField

from .roles import (
    APPLICANT_GROUP_NAME,
    APPROVER_GROUP_NAME,
    COMMUNITY_REVIEWER_GROUP_NAME,
    CONTRACTING_GROUP_NAME,
    FINANCE_GROUP_NAME,
    REVIEWER_GROUP_NAME,
    STAFF_GROUP_NAME,
    TEAMADMIN_GROUP_NAME,
)
from .utils import (
    get_user_by_email,
    is_user_already_registered,
    oauth_required,
    send_activation_email,
    strip_html_and_nerf_urls,
)


class UserQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)

    def staff(self):
        return self.filter(groups__name=STAFF_GROUP_NAME, is_active=True)

    def staff_admin(self):
        return self.filter(groups__name=TEAMADMIN_GROUP_NAME, is_active=True)

    def reviewers(self):
        return self.filter(groups__name=REVIEWER_GROUP_NAME, is_active=True)

    def community_reviewers(self):
        return self.filter(groups__name=COMMUNITY_REVIEWER_GROUP_NAME, is_active=True)

    def applicants(self):
        return self.filter(groups__name=APPLICANT_GROUP_NAME, is_active=True)

    def approvers(self):
        return self.filter(groups__name=APPROVER_GROUP_NAME, is_active=True)

    def finances(self):
        return self.filter(groups__name=FINANCE_GROUP_NAME, is_active=True)

    def contracting(self):
        return self.filter(groups__name=CONTRACTING_GROUP_NAME, is_active=True)

    def delete(self, anonymize_submissions: bool = False):
        """Handling the deletion of users

        Deletes the user and deletes/anonymizes their submissions depending on the provided argument

        NOTE: if global setting `SUBMISSION_ANONYMIZATION_ENABLED` is not enabled no submissions will be anonymized

        Args:
            anonymize_submissions: whether or not to anonymize all the user's submissions that aren't drafts.

        """
        submissions_to_anonymize = []
        if anonymize_submissions and settings.SUBMISSION_ANONYMIZATION_ENABLED:
            AnonymizedSubmission = apps.get_model("funds", "AnonymizedSubmission")
            submissions_to_anonymize = list(
                self.values(
                    "applicationsubmission__form_data",
                    "applicationsubmission__form_fields",
                    "applicationsubmission__page_id",
                    "applicationsubmission__round_id",
                    "applicationsubmission__status",
                    "applicationsubmission__submit_time",
                    "applicationsubmission__screening_statuses",
                )
            )

        delete_return = super().delete()

        # Ensure account deletes successfully before anonymizing applications
        for submission_dict in submissions_to_anonymize:
            AnonymizedSubmission.from_dict(submission_dict)

        return delete_return


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        """
        Creates and saves a User with the given username, email and password.
        """
        if not email:
            raise ValueError("The given email must be set")
        email = self.normalize_email(email.strip())
        is_registered, reason = is_user_already_registered(email)
        if is_registered:
            raise ValueError(reason)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(email, password, **extra_fields)

    def _extract_model_params(self, defaults, **kwargs):
        """
        Prepare `params` for creating a model instance based on the given kwargs;
        A copied method from model's query.py; for use by get_or_create_and_notify().
        """
        defaults = defaults or {}
        params = {k: v for k, v in kwargs.items() if LOOKUP_SEP not in k}
        params.update(defaults)
        property_names = self.model._meta._property_names
        invalid_params = []
        for param in params:
            try:
                self.model._meta.get_field(param)
            except exceptions.FieldDoesNotExist:
                # It's okay to use a model's property if it has a setter.
                if not (param in property_names and getattr(self.model, param).fset):
                    invalid_params.append(param)
        if invalid_params:
            raise exceptions.FieldError(
                "Invalid field name(s) for model %s: '%s'."
                % (
                    self.model._meta.object_name,
                    "', '".join(sorted(invalid_params)),
                )
            )
        return params

    def get_or_create_and_notify(
        self, defaults: dict | None = None, site=None, **kwargs
    ):
        """Create or get an account for applicant and send activation email to applicant.

        Args:
            defaults: Dict containing user attributes for user creation. Defaults to dict().
            site: current site for sending activation email. Defaults to None.

        Raises:
            IntegrityError: if multiple account exist with same email

        Returns:
            A tuple containing a user instance and a boolean that indicates
            whether the user was created or not.
        """
        _created = False

        if defaults is None:
            defaults = {}

        if kwargs["email"]:
            # Stored stripped, else the next lookup would miss it.
            kwargs["email"] = kwargs["email"].strip()
        email = kwargs["email"]
        redirect_url = ""
        if "redirect_url" in kwargs:
            redirect_url = kwargs.pop("redirect_url")

        is_registered, _ = is_user_already_registered(email=email)

        if is_registered:
            user = get_user_by_email(email=email)
            # already handled in PageStreamBaseForm.
            if not user:
                raise IntegrityError("Found multiple account")
            elif not user.is_active:
                raise IntegrityError("Found an inactive account")
        else:
            # The name is used in the activation email.
            for values in (defaults, kwargs):
                if values.get("full_name"):
                    values["full_name"] = strip_html_and_nerf_urls(values["full_name"])
            # No password unless one was supplied: the user logs in with the
            # activation/passwordless link and can set one from their account
            # page. make_password(None) returns an unusable password.
            defaults.update(password=make_password(kwargs.pop("password", None)))
            try:
                params = dict(
                    resolve_callables(self._extract_model_params(defaults, **kwargs))
                )
                user = self.create(**params)
            except IntegrityError:
                raise

            send_activation_email(user, site, redirect_url=redirect_url)
            _created = True

        return user, _created


# Some of the `is_XXX` properties on the User model compare database values
# against lazily-translated strings, and this comparison must therefore be done
# with the site's default language active, otherwise weird things can happen.
# This `defaultlocale` can be used as a context manager or a decorator and will
# activate the site's default language while inside the block/function.
defaultlocale = override(language=settings.LANGUAGE_CODE)


class User(AbstractUser):
    email = models.EmailField(_("email address"), unique=True)
    full_name = models.CharField(
        verbose_name=_("full name"), max_length=255, blank=True
    )
    slack = models.CharField(
        verbose_name=_("slack name"),
        blank=True,
        help_text=_('This is the name we should "@mention" when sending notifications'),
        max_length=50,
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    # Remove the username/first/last name field which is no longer used.
    username = None
    first_name = None
    last_name = None

    objects = UserManager()

    wagtail_reference_index_ignore = True

    def __str__(self):
        return self.get_display_name()

    def has_usable_password(self):
        # Users created in the Wagtail admin (WAGTAILUSERS_PASSWORD_ENABLED =
        # False) are saved with an empty password, which Django considers
        # usable. Treat it as unusable so they are offered "Set password" rather
        # than "Change password" (which asks for an old password they never had).
        #
        # Users that must log in with OAuth can not use a password either. It is
        # kept, so it works again if they no longer have to.
        return (
            bool(self.password)
            and super().has_usable_password()
            and not oauth_required(self.email)
        )

    def get_full_name(self):
        return self.full_name.strip()

    def get_short_name(self) -> str:
        """Gets the local-part (username) of the user's email

        ie. hyphaiscool@hypha.app returns "hyphaiscool"
        """
        return self.email.split("@")[0]

    def get_display_name(self):
        return self.full_name.strip() if self.full_name else self.get_short_name()

    def get_role_names(self):
        roles = []
        if self.is_apply_staff:
            roles.append(STAFF_GROUP_NAME)
        if self.is_reviewer:
            roles.append(REVIEWER_GROUP_NAME)
        if self.is_applicant:
            roles.append(APPLICANT_GROUP_NAME)
        if self.is_finance:
            roles.append(FINANCE_GROUP_NAME)
        if self.is_contracting:
            roles.append(CONTRACTING_GROUP_NAME)
        return roles

    @cached_property
    def roles(self):
        return [g.name for g in self.groups.all()]

    @cached_property
    @defaultlocale
    def is_apply_staff(self):
        return STAFF_GROUP_NAME in self.roles or self.is_superuser

    @cached_property
    @defaultlocale
    def is_apply_staff_admin(self):
        return TEAMADMIN_GROUP_NAME in self.roles or self.is_superuser

    @cached_property
    @defaultlocale
    def is_reviewer(self):
        return REVIEWER_GROUP_NAME in self.roles

    @cached_property
    @defaultlocale
    def is_community_reviewer(self):
        return COMMUNITY_REVIEWER_GROUP_NAME in self.roles

    @cached_property
    @defaultlocale
    def is_applicant(self):
        return APPLICANT_GROUP_NAME in self.roles

    @cached_property
    @defaultlocale
    def is_approver(self):
        return APPROVER_GROUP_NAME in self.roles

    @cached_property
    @defaultlocale
    def is_finance(self):
        return FINANCE_GROUP_NAME in self.roles

    @cached_property
    def is_org_faculty(self):
        return self.is_apply_staff or self.is_finance or self.is_contracting

    @cached_property
    def can_access_dashboard(self):
        return (
            self.is_apply_staff
            or self.is_reviewer
            or self.is_community_reviewer
            or self.is_finance
            or self.is_contracting
            or self.is_applicant
        )

    @cached_property
    @defaultlocale
    def is_contracting(self):
        return CONTRACTING_GROUP_NAME in self.roles

    @cached_property
    def is_contracting_approver(self):
        return self.is_contracting and self.is_approver

    def get_absolute_url(self):
        """Used in the activities messages to generate URL for user instances.

        Returns:
           url pointing to the wagtail admin, as there are no public urls for user.
        """
        return reverse("wagtailusers_users:edit", args=[self.id])

    def delete(
        self, anonymize_submissions: bool = False, using=None, keep_parents=False
    ):
        """Handling the deletion of a user

        Deletes the user and deletes/anonymizes their submissions depending on the provided argument

        NOTE: if global setting `SUBMISSION_ANONYMIZATION_ENABLED` is not enabled no submissions will be anonymized

        Args:
            anonymize_submissions: whether or not to anonymize all the user's submissions that aren't drafts.

        """
        submissions_to_anonymize = []
        if anonymize_submissions and settings.SUBMISSION_ANONYMIZATION_ENABLED:
            AnonymizedSubmission = apps.get_model("funds", "AnonymizedSubmission")
            submissions_to_anonymize = list(
                self.applicationsubmission_set.values(
                    "form_data",
                    "form_fields",
                    "page_id",
                    "round_id",
                    "status",
                    "submit_time",
                    "screening_statuses",
                )
            )

        delete_return = super().delete(using, keep_parents)

        for submission_dict in submissions_to_anonymize:
            AnonymizedSubmission.from_dict(submission_dict)

        return delete_return

    class Meta:
        ordering = ("full_name", "email")
        verbose_name = _("user")
        verbose_name_plural = _("users")

    def __repr__(self):
        return f"<{self.__class__.__name__}: {self.full_name} ({self.email})>"


@register_setting
class AuthSettings(BaseGenericSetting):
    wagtail_reference_index_ignore = True

    class Meta:
        verbose_name = _("Auth Settings")

    consent_show = models.BooleanField(_("show consent checkbox?"), default=False)
    consent_text = models.CharField(_("consent text"), max_length=255, blank=True)
    consent_help = RichTextField(_("consent help"), blank=True)
    extra_text = RichTextField(
        _("login extra text"),
        blank=True,
        help_text=_("Displayed along side login form"),
    )

    panels = [
        MultiFieldPanel(
            [
                FieldPanel("consent_show"),
                FieldPanel("consent_text"),
                FieldPanel("consent_help"),
            ],
            _("User consent on login & register forms"),
        ),
        MultiFieldPanel(
            [
                FieldPanel("extra_text"),
            ],
            _("Login form customizations"),
        ),
    ]


class PendingSignup(models.Model):
    """This model tracks pending passwordless self-signups, and is used to
    generate a  one-time use URLfor each signup.

    The URL is sent to the user via email, and when they click on it, they are
    redirected to the registration page, where a new is created.

    Once the user is created, the PendingSignup instance is deleted.
    """

    email = models.EmailField(unique=True)
    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)
    token = models.CharField(max_length=255, unique=True)

    def __str__(self):
        return f"{self.email} ({self.created})"

    class Meta:
        ordering = ("created",)
        verbose_name = _("Pending signup")
        verbose_name_plural = _("Pending signups")


class ConfirmAccessToken(models.Model):
    """
    Once the user is created, the PendingSignup instance is deleted.
    """

    token = models.CharField(max_length=6)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"ConfirmAccessToken: {self.user.email} ({self.created})"

    class Meta:
        ordering = ("modified",)
        verbose_name = _("Confirm Access Token")
        verbose_name_plural = _("Confirm Access Tokens")


class Passkey(models.Model):
    """Stores a WebAuthn passkey credential for a user.

    credential_id and public_key are stored as base64url-encoded strings,
    matching the convention used by django-two-factor-auth's WebAuthn plugin.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="passkeys",
    )
    name = models.CharField(max_length=255, blank=True)
    # base64url-encoded credential id (unique per authenticator)
    credential_id = models.CharField(max_length=2048, unique=True)
    # base64url-encoded public key
    public_key = models.CharField(max_length=2048)
    sign_count = models.PositiveBigIntegerField(default=0)
    transports = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name or f"Passkey {self.pk}"
