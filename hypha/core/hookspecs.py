"""Hypha's own djp plugin hooks.

Added to djp's plugin manager in settings, so plugins implement them with
`@djp.hookimpl` like djp's own hooks. See docs/references/plugins.md.

This module is imported from settings: do not import Django or Hypha code here.
"""

from djp.hookspecs import hookspec


@hookspec(firstresult=True)
def form_field_hidden(form, block, struct_value):
    """Return True to leave a field out of a rendered stream form.

    The value of a hidden field is not posted, set it server side instead,
    e.g. with the submission_clean hook.

    Args:
        form: The object building the form, e.g. a round or lab page, an
            application submission, or a review or determination view.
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
