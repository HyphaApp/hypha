from django.utils.translation import gettext as _

# Constants for filter terms

SUBMITTED = _("submitted")
UPDATED = _("updated")
LEAD = _("lead")
FLAGGED = _("flagged")
REVIEWED_BY = _("reviewed-by")
REVIEWER = _("reviewer")
APPLICANT = _("applicant")

# Translators: used as a filter keyword to filter submission state (ie. is:archived)
IS = _("is")

# Translators: used as a filter keyword to filter submission IDs (ie. id:245)
ID = _("id")


# Constants for filter values

# Translators: used as a filter value in the querybar to select the current user (ie. lead:@me)
AT_ME = _("@me")

# Translators: used as a filter value in the querybar to select all staff in the "flagged" filter keyword (ie. flagged:@me)
AT_STAFF = _("@staff")

# Translators: used as a filter value in the querybar to select archived submissions with the "is" filter keyword (ie. is:archived)
ARCHIVED = _("archived")

# Translators: used as a filter value in the querybar to select submissions that are still in progress with the "is" filter keyword (ie. is:active)
ACTIVE = _("active")

# For convenience when passing as context to a template
CONSTANTS_TRANSLATE_MAP = {
    "SUBMITTED": SUBMITTED,
    "UPDATED": UPDATED,
    "LEAD": LEAD,
    "FLAGGED": FLAGGED,
    "REVIEWED_BY": REVIEWED_BY,
    "REVIEWER": REVIEWER,
    "APPLICANT": APPLICANT,
    "IS": IS,
    "ID": ID,
    "AT_ME": AT_ME,
    "AT_STAFF": AT_STAFF,
    "ARCHIVED": ARCHIVED,
    "ACTIVE": ACTIVE,
}
