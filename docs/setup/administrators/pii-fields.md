# Marking form fields as personal information

Application forms often ask for details that identify the applicant personally —
a phone number, a home address, a date of birth. Hypha lets you mark those
questions so that only the people who genuinely need the answers can read them.

Set `PII_FIELD_MARKING_ENABLED=True` to turn the feature on.

## Marking a field

With the setting enabled, the question blocks in the form builder (Wagtail
Admin → "Apply" → "Forms") gain a **"Personal information"** checkbox. Tick it
on any question whose answer will contain personally identifiable information.
A few blocks do not have the checkbox, see
[Questions without the checkbox](#questions-without-the-checkbox) below.

The checkbox is empty by default, so no existing question changes behaviour when
you turn the feature on.

## Who can see the answers

Answers to marked questions are shown to:

 * the applicant who created the submission
 * the co-applicants invited to that submission
 * staff (and staff admins)

Everyone else — including reviewers, external reviewers and community reviewers
— sees the question, but the answer is replaced with "Hidden — contains personal
information." Keeping the question visible means reviewers can still tell what
was asked and that an answer exists.

Staff also see a small "(PII)" marker after the label of each marked question,
so they can tell at a glance which answers are restricted. Applicants and
co-applicants do not see the marker.

## Questions without the checkbox

The built-in required fields (Title, Full name, E-mail, Address, Organization
name, Requested funding and Duration) do not have the checkbox, because they are
rendered separately from the rest of the answers and so are never redacted.
Applicant identity in those fields is controlled separately by
[`HIDE_IDENTITY_FROM_REVIEWERS`](configuration.md#hide_identity_from_reviewers).

The **"Group fields"** block — the question that reveals or hides a group of
other questions — does not have the checkbox either, so the choice made on it is
always shown to reviewers. Marking it would achieve little on its own: the
toggle decides whether the questions inside the group are answered at all, so an
empty group tells the reader which way it was set. Mark the questions *inside*
the group instead, which is where the personal information is given.

## Other forms

The checkbox appears on application forms only. Review, determination, project
(PAF and SOW) and report forms do not have it, since their answers are not
redacted.

## Turning the feature off again

Setting `PII_FIELD_MARKING_ENABLED=False` hides the checkbox in the form builder
but does **not** un-hide fields that have already been marked. This is
deliberate: turning the setting off should never silently expose information
that was marked as personal. To make an answer visible again, turn the setting
back on and untick the checkbox on that question.

Note that changing a form only affects submissions made from then on. Each
submission stores its own copy of the form it was filled in with, so existing
submissions keep the marks they were submitted with.

For the same reason, a form definition copied or imported from an instance
where the feature was on arrives with its marks intact, and answers to those
questions are redacted even though the checkbox is not on offer. Turn the
setting on if you need to see or change which questions are marked.

## Limitations

Answers are indexed for search regardless of whether they are marked, so a
search by a reviewer can still match on the text of a hidden answer. The search
results themselves only show submission titles, never the matched answer.

Redaction applies to the submission page and everywhere the answers are shown on
it, including the answers panel embedded in the review and determination forms.

Redacting a file or image answer removes the attachment, and with it the
download link, from the page. It does not revoke access to the file itself: a
link to it obtained some other way — pasted into a comment, or kept from before
the question was marked — still works for anyone who can view the submission.
The link contains the internal id of the question, which is never shown for a
redacted answer, so it cannot be guessed.

The other places answers appear are restricted to staff already, so nothing is
redacted there: the submission PDF download, the revision comparison view, and
CSV exports (the last also governed by `SUBMISSIONS_EXPORT_ACCESS_STAFF` and
`SUBMISSIONS_EXPORT_ACCESS_STAFF_ADMIN`).
