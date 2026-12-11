from itertools import groupby
from operator import attrgetter

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db.models import Count
from django.db.models.functions import Lower

from hypha.apply.funds.models import CoApplicantInvite
from hypha.apply.users.models import PendingSignup
from hypha.apply.users.utils import ascii_email

# Matches any character outside ASCII, in a PostgreSQL regex.
NON_ASCII_REGEX = r"[^\x01-\x7f]"


class Command(BaseCommand):
    help = (
        "Report stored email addresses that need attention: non-ASCII addresses, "
        "addresses with surrounding whitespace and accounts whose addresses only "
        "differ in case. Changes nothing."
    )

    def handle(self, *args, **options):
        sections = (
            (
                "Non-ASCII email addresses. Lookups only handle ASCII, and a "
                "non-ASCII address can be a lookalike of another one. Change a "
                "non-ASCII domain to its punycode form (shown where there is one), "
                "change or remove the rest:",
                self.non_ascii(),
            ),
            (
                "Email addresses with surrounding whitespace. Lookups strip the "
                "typed address, so these accounts can't be found. Remove the "
                "whitespace:",
                self.surrounding_whitespace(),
            ),
            (
                "Accounts whose email addresses only differ in case. Only the exact "
                "address finds one of them, any other case variant finds none. "
                "Merge them or change the addresses:",
                self.case_duplicates(),
            ),
        )

        found = False
        for heading, lines in sections:
            if not lines:
                continue
            found = True
            self.stdout.write(self.style.WARNING(heading))
            for line in lines:
                self.stdout.write(f"  {line}")
            self.stdout.write("")

        if not found:
            self.stdout.write(self.style.SUCCESS("No email addresses need attention."))

    def describe_user(self, user):
        status = "active" if user.is_active else "inactive"
        if user.last_login:
            last_login = f"last login {user.last_login:%Y-%m-%d}"
        else:
            last_login = "never logged in"
        return (
            f"User {user.pk} {ascii(user.email)}: {status}, {last_login}, "
            f"joined {user.date_joined:%Y-%m-%d}"
        )

    def non_ascii(self):
        User = get_user_model()
        users = User.objects.filter(email__regex=NON_ASCII_REGEX).order_by("pk")
        signups = PendingSignup.objects.filter(email__regex=NON_ASCII_REGEX)
        invites = CoApplicantInvite.objects.filter(
            invited_user_email__regex=NON_ASCII_REGEX
        )
        return [
            *(self.describe_user(user) + self.punycode(user.email) for user in users),
            *(
                f"PendingSignup {signup.pk} {ascii(signup.email)}: "
                f"created {signup.created:%Y-%m-%d}" + self.punycode(signup.email)
                for signup in signups.order_by("pk")
            ),
            *(
                f"CoApplicantInvite {invite.pk} {ascii(invite.invited_user_email)}: "
                f"{invite.status}, submission {invite.submission_id}"
                + self.punycode(invite.invited_user_email)
                for invite in invites.order_by("pk")
            ),
        ]

    def punycode(self, email):
        email = ascii_email(email)
        return f", punycode {email}" if email else ""

    def surrounding_whitespace(self):
        User = get_user_model()
        users = User.objects.filter(email__regex=r"^\s|\s$").order_by("pk")
        return [self.describe_user(user) for user in users]

    def case_duplicates(self):
        users = get_user_model().objects.annotate(email_lower=Lower("email"))
        duplicated = (
            users.values("email_lower")
            .annotate(count=Count("pk"))
            .filter(count__gt=1)
            .values("email_lower")
        )
        lines = []
        for email, group in groupby(
            users.filter(email_lower__in=duplicated).order_by("email_lower", "pk"),
            key=attrgetter("email_lower"),
        ):
            group = list(group)
            lines.append(f"{ascii(email)} ({len(group)} accounts)")
            lines.extend(f"  {self.describe_user(user)}" for user in group)
        return lines
