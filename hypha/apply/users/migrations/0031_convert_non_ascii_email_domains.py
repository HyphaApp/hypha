from collections import Counter

from django.db import migrations

from hypha.apply.users.utils import legacy_ascii_email


def convert_email_domains(apps, schema_editor):
    """Store non-ASCII email domains in punycode, the only form lookups find.

    Skips accounts that need a decision by an admin, and prints their ids.
    """
    User = apps.get_model("users", "User")
    # Any character outside ASCII, in a PostgreSQL regex.
    users = User.objects.filter(email__regex=r"[^\x01-\x7f]").order_by("pk")
    converted = {
        pk: legacy_ascii_email(email) for pk, email in users.values_list("pk", "email")
    }
    count = Counter(email.lower() for email in converted.values() if email)

    skipped = []
    for pk, email in converted.items():
        if (
            not email
            or count[email.lower()] > 1
            or User.objects.filter(email__iexact=email).exclude(pk=pk).exists()
        ):
            skipped.append(pk)
            continue
        User.objects.filter(pk=pk).update(email=email)

    if skipped:
        print(
            f"\n  {len(skipped)} account(s) with a non-ASCII email address could not be "
            "converted and can't log in by email. Change the address of the users "
            f"with id: {', '.join(map(str, skipped))}"
        )


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0030_passkeys"),
    ]

    operations = [
        migrations.RunPython(convert_email_domains, migrations.RunPython.noop),
    ]
