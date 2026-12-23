"""Hypha's own djp plugin hooks.

Added to djp's plugin manager in settings, so plugins implement them with
`@djp.hookimpl` like djp's own hooks. See docs/references/plugins.md.

This module is imported from settings: do not import Django or Hypha code here.
"""

from djp.hookspecs import hookspec


@hookspec(firstresult=True)
def form_field_hidden(form, block, struct_value):
    """Return True to leave a field out of a rendered application form.

    Only called for application forms (applying and editing a submission),
    never for review, determination or project forms, and never for full
    name, e-mail or group toggle fields.

    The value of a hidden field is not posted, set it server side instead,
    e.g. with the submission_clean hook. This includes edits: editing a
    submission replaces its form data with the posted fields, so a hidden
    field's stored value is dropped unless the plugin sets it again on every
    save.

    Args:
        form: The object building the form: a round, lab or fund page, or an
            application submission.
        block: The field's FormFieldBlock.
        struct_value: The field's settings, from the form builder.
    """


@hookspec
def submission_clean(submission):
    """Change an application submission's form data before it is saved.

    Called from ApplicationSubmission.clean_submission() on every save of a
    submission and revision, after form data is keyed by field name (e.g.
    form_data["title"]) and the applicant's account details are applied.
    Change submission.form_data in place.

    Args:
        submission: The ApplicationSubmission.
    """
