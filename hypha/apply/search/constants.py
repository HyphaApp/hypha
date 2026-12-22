from django.utils.translation import gettext as _

# Constants for filter terms

SUBMITTED = _("submitted")
UPDATED = _("updated")
LEAD = _("lead")
REVIEWER = _("reviewer")
APPLICANT = _("applicant")

# For logic simplicity, flagged & reviewed-by are not currently translatable
FLAGGED = "flagged"
REVIEWED_BY = "reviewed-by"

# Translators: used as a filter keyword to filter submission state (ie. is:archived)
IS = _("is")

# Translators: used as a filter keyword to filter submission IDs (ie. id:245)
ID = _("id")


# Constants for filter values

# For logic simplicity, @me & @staff are not currently translatable
AT_ME = "@me"
AT_STAFF = "@staff"

# Translators: used as a filter value in the querybar to select archived submissions with the "is" filter keyword (ie. is:archived)
ARCHIVED = _("archived")

# Translators: used as a filter value in the querybar to select submissions that are still in progress with the "is" filter keyword (ie. is:active)
ACTIVE = _("active")

# For convenience when passing as context to a template
CONSTANTS_TRANSLATE_MAP = {
    "SUBMITTED": SUBMITTED,
    "UPDATED": UPDATED,
    "LEAD": LEAD,
    "REVIEWER": REVIEWER,
    "APPLICANT": APPLICANT,
    "IS": IS,
    "ID": ID,
    "ARCHIVED": ARCHIVED,
    "ACTIVE": ACTIVE,
}
