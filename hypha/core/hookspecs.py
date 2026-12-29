"""Hypha's own djp plugin hooks.

Added to djp's plugin manager when this module is imported, so plugins implement
them with `@djp.hookimpl` like djp's own hooks. See docs/references/plugins.md.

This module is imported from settings: do not import Django or Hypha code here.
"""

import sys

import djp
from djp.hookspecs import hookspec


@hookspec(firstresult=True)
def form_field_hidden(form, block, struct_value):
    """Return True to leave a field out of a rendered application form.

    Only called for application forms (applying and editing a submission),
    never for review, determination or project forms, and never for full
    name, e-mail, group toggle, file or image fields.

    The value of a hidden field is not posted, set it server side instead,
    e.g. with the submission_clean hook. This includes edits: editing a
    submission replaces its form data with the posted fields, so a hidden
    field's stored value is dropped unless the plugin sets it again on every
    edit. Only a hidden title is kept, unless the plugin changes it.

    Args:
        form: The object building the form: a round, lab or fund page, or an
            application submission.
        block: The field's FormFieldBlock.
        struct_value: The field's settings, from the form builder.
    """


@hookspec
def submission_clean(submission):
    """Change an application submission's form data before it is saved.

    Called when a submission is created, once it has its id and public_id,
    and on each new revision (edits, saved drafts and previews). Not on other
    saves, such as status transitions, so every change is in a revision.
    Form data is keyed by field name (e.g. form_data["title"]) and the
    applicant's account details are applied. Change submission.form_data in
    place.

    Args:
        submission: The ApplicationSubmission.
    """


# Done here and not in settings: Django imports the settings again if they fail to
# load, and adding the same hooks twice raises an error that hides the real one.
djp.pm.add_hookspecs(sys.modules[__name__])
