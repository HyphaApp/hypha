import itertools
import json
import os
import uuid
from datetime import date, timedelta
from io import BytesIO
from unittest.mock import ANY, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files import File
from django.shortcuts import resolve_url
from django.test import TestCase, override_settings
from django.urls import reverse
from django_file_form.models import PlaceholderUploadedFile
from django_file_form.uploaded_file import S3UploadedFileWithId

from hypha.apply.funds.blocks import EmailBlock, FullNameBlock
from hypha.apply.funds.models import (
    AnonymizedSubmission,
    ApplicationSubmission,
    AssignedReviewers,
    Reminder,
)
from hypha.apply.funds.models.reviewer_role import ReviewerSettings
from hypha.apply.funds.signals import revision_files_to_delete
from hypha.apply.funds.tests.factories.models import ScreeningStatusFactory
from hypha.apply.funds.workflows.constants import DRAFT_STATE
from hypha.apply.funds.workflows.registry import Request
from hypha.apply.review.options import AGREE, MAYBE, NO
from hypha.apply.review.tests.factories import ReviewFactory, ReviewOpinionFactory
from hypha.apply.stream_forms.testing.factories import UploadedFile
from hypha.apply.users.tests.factories import ReviewerFactory, StaffFactory
from hypha.apply.utils.storage import PrivateStorage
from hypha.apply.utils.testing import make_request

from .factories import (
    ApplicationRevisionFactory,
    ApplicationSubmissionFactory,
    AssignedReviewersFactory,
    CoApplicantFactory,
    CustomFormFieldsFactory,
    FundTypeFactory,
    InvitedToProposalFactory,
    LabFactory,
    ReminderFactory,
    RequestForPartnersFactory,
    RoundFactory,
    TodayRoundFactory,
)


def days_from_today(days):
    return date.today() + timedelta(days=days)


class TestFundModel(TestCase):
    def setUp(self):
        self.fund = FundTypeFactory(parent=None)

    def test_can_access_workflow_class(self):
        self.assertEqual(self.fund.workflow_name, "single")
        self.assertEqual(self.fund.workflow, Request)

    def test_no_open_rounds(self):
        self.assertIsNone(self.fund.open_round)

    def test_open_ended_round(self):
        open_round = RoundFactory(
            start_date=date.today(), end_date=None, parent=self.fund
        )
        self.assertEqual(self.fund.open_round, open_round)

    def test_normal_round(self):
        open_round = RoundFactory(parent=self.fund, now=True)
        self.assertEqual(self.fund.open_round, open_round)

    def test_closed_round(self):
        yesterday = days_from_today(-1)
        last_week = days_from_today(-7)
        RoundFactory(start_date=last_week, end_date=yesterday, parent=self.fund)
        self.assertIsNone(self.fund.open_round)

    def test_round_not_open(self):
        tomorrow = days_from_today(1)
        RoundFactory(start_date=tomorrow, parent=self.fund)
        self.assertIsNone(self.fund.open_round)

    def test_multiple_open_rounds(self):
        open_round = RoundFactory(parent=self.fund, now=True)
        next_round_start = open_round.end_date + timedelta(days=1)
        RoundFactory(start_date=next_round_start, end_date=None, parent=self.fund)
        self.assertEqual(self.fund.open_round, open_round)

    def test_can_not_be_open_with_draft_round(self):
        new_round = RoundFactory(parent=self.fund)
        new_round.live = False
        new_round.save()
        self.assertEqual(self.fund.open_round, None)

    def test_no_round_exists(self):
        self.assertIsNone(self.fund.next_deadline())


class TestRoundModelDates(TestCase):
    def setUp(self):
        self.fund = FundTypeFactory(parent=None)

    def make_round(self, **kwargs):
        data = {"parent": self.fund}
        data.update(kwargs)
        return RoundFactory(**data)

    def test_normal_start_end_doesnt_error(self):
        self.make_round()

    def test_not_open_without_start_date(self):
        new_round = self.make_round()
        new_round.start_date = None
        self.assertFalse(new_round.is_open)
        new_round.end_date = None
        self.assertFalse(new_round.is_open)

    def test_end_before_start(self):
        yesterday = date.today() - timedelta(days=1)
        with self.assertRaises(ValidationError):
            self.make_round(end_date=yesterday)

    def test_end_overlaps(self):
        existing_round = self.make_round()
        overlapping_end = existing_round.end_date - timedelta(1)
        start = existing_round.start_date - timedelta(1)
        with self.assertRaises(ValidationError):
            self.make_round(start_date=start, end_date=overlapping_end)

    def test_start_overlaps(self):
        existing_round = self.make_round()
        overlapping_start = existing_round.start_date + timedelta(1)
        end = existing_round.end_date + timedelta(1)
        with self.assertRaises(ValidationError):
            self.make_round(start_date=overlapping_start, end_date=end)

    def test_inside_overlaps(self):
        existing_round = self.make_round()
        overlapping_start = existing_round.start_date + timedelta(1)
        overlapping_end = existing_round.end_date - timedelta(1)
        with self.assertRaises(ValidationError):
            self.make_round(start_date=overlapping_start, end_date=overlapping_end)

    def test_other_fund_not_impacting(self):
        self.make_round()
        new_fund = FundTypeFactory(parent=None)
        # Will share the same start and end dates
        self.make_round(parent=new_fund)

    def test_can_create_without_end_date(self):
        self.make_round(end_date=None)

    def test_can_not_create_with_other_open_end_date(self):
        existing_round = self.make_round(end_date=None)
        start = existing_round.start_date + timedelta(1)
        with self.assertRaises(ValidationError):
            self.make_round(start_date=start, end_date=None)

    def test_can_not_overlap_with_normal_round(self):
        existing_round = self.make_round()
        overlapping_start = existing_round.end_date - timedelta(1)
        with self.assertRaises(ValidationError):
            self.make_round(start_date=overlapping_start, end_date=None)

    def test_can_not_overlap_clean(self):
        existing_round = self.make_round()
        overlapping_start = existing_round.end_date - timedelta(1)
        new_round = RoundFactory.build(start_date=overlapping_start, end_date=None)

        # we add on the parent page which gets included from a pre_create_hook
        new_round.parent_page = {new_round.__class__: {new_round.title: self.fund}}

        with self.assertRaises(ValidationError):
            new_round.clean()


class TestRoundModelWorkflowAndForms(TestCase):
    def setUp(self):
        self.fund = FundTypeFactory(parent=None)

        # Must create lead, adding child complains about "built" user with no id
        lead = RoundFactory.lead.get_factory()(**RoundFactory.lead._defaults)
        self.round = RoundFactory.build(lead=lead, parent=None)

        # Assign parent_page like the init does
        self.round.parent_page = {self.round.__class__: {self.round.title: self.fund}}
        self.fund.add_child(instance=self.round)

    def test_workflow_is_copied_to_new_rounds(self):
        self.round.save()
        self.assertEqual(self.round.workflow_name, self.fund.workflow_name)

    def test_forms_are_copied_to_new_rounds(self):
        self.round.save()
        for round_form, fund_form in itertools.zip_longest(
            self.round.forms.all(), self.fund.forms.all()
        ):
            self.assertEqual(round_form.fields, fund_form.fields)
            self.assertEqual(round_form.sort_order, fund_form.sort_order)

    def test_can_change_round_form_not_fund(self):
        self.round.save()
        # We are no longer creating a round
        del self.round.parent_page
        form = self.round.forms.first().form
        # Not ideal, would prefer better way to create the stream values
        new_field = CustomFormFieldsFactory.evaluate(self.round, None, {})
        form.form_fields = new_field
        form.save()
        for round_form, fund_form in itertools.zip_longest(
            self.round.forms.all(), self.fund.forms.all()
        ):
            self.assertNotEqual(round_form, fund_form)


@override_settings(FORCE_LOGIN_FOR_APPLICATION=False)
class TestFormSubmission(TestCase):
    def setUp(self):
        self.User = get_user_model()

        self.email = "test@test.com"
        self.name = "My Name"

        fund = FundTypeFactory()

        self.site = fund.get_site()

        self.round_page = RoundFactory(parent=fund, now=True)
        self.lab_page = LabFactory(lead=self.round_page.lead)

    def submit_form(
        self,
        page=None,
        email=None,
        name=None,
        draft=None,
        user=None,
        ignore_errors=False,
    ):
        user = user or AnonymousUser()
        page = page or self.round_page

        fields = page.forms.first().fields
        data = CustomFormFieldsFactory.form_response(fields)

        # Add our own data
        for field in page.forms.first().fields:
            if isinstance(field.block, EmailBlock):
                data[field.id] = self.email if email is None else email
            if isinstance(field.block, FullNameBlock):
                data[field.id] = self.name if name is None else name
            if draft:
                data["draft"] = "Save draft"

        request = make_request(user, data, method="post", site=self.site)

        if page.get_parent().id != self.site.root_page.id:
            # Its a fund
            response = page.get_parent().serve(request)
        else:
            response = page.serve(request)

        if not ignore_errors:
            # check it is redirected
            self.assertEqual(response.status_code, 302)
            # check "success" is present in the redirect url location
            self.assertIn("success", response.url)
        return response

    def test_workflow_and_draft(self):
        self.submit_form(draft=True)
        submission = ApplicationSubmission.objects.first()
        first_phase = list(self.round_page.workflow.keys())[0]
        self.assertEqual(submission.workflow, self.round_page.workflow)
        self.assertEqual(submission.status, first_phase)

    def test_workflow_and_draft_lab(self):
        self.submit_form(page=self.lab_page, draft=True)
        submission = ApplicationSubmission.objects.first()
        first_phase = list(self.lab_page.workflow.keys())[0]
        self.assertEqual(submission.workflow, self.lab_page.workflow)
        self.assertEqual(submission.status, first_phase)

    def test_workflow_and_status_assigned(self):
        self.submit_form()
        submission = ApplicationSubmission.objects.first()
        first_phase = list(self.round_page.workflow.keys())[1]
        self.assertEqual(submission.workflow, self.round_page.workflow)
        self.assertEqual(submission.status, first_phase)

    def test_workflow_and_status_assigned_lab(self):
        self.submit_form(page=self.lab_page)
        submission = ApplicationSubmission.objects.first()
        first_phase = list(self.lab_page.workflow.keys())[1]
        self.assertEqual(submission.workflow, self.lab_page.workflow)
        self.assertEqual(submission.status, first_phase)

    def test_can_submit_if_new(self):
        self.submit_form()

        # Lead + applicant
        self.assertEqual(self.User.objects.count(), 2)
        new_user = self.User.objects.get(email=self.email)
        self.assertEqual(new_user.full_name, self.name)

        self.assertEqual(ApplicationSubmission.objects.count(), 1)
        self.assertEqual(ApplicationSubmission.objects.first().user, new_user)

    def test_doesnt_mess_with_name(self):
        full_name = "I have; <a> wei'rd name"
        self.submit_form(name=full_name)
        submission = ApplicationSubmission.objects.first()
        self.assertEqual(submission.user.full_name, full_name)

    def test_associated_if_not_new(self):
        self.submit_form()
        self.submit_form()

        # Lead + applicant
        self.assertEqual(self.User.objects.count(), 2)

        user = self.User.objects.get(email=self.email)
        self.assertEqual(ApplicationSubmission.objects.count(), 2)
        self.assertEqual(ApplicationSubmission.objects.first().user, user)

    def test_associated_if_another_user_exists(self):
        email = "another@email.com"
        self.submit_form()
        # Someone else submits a form
        self.submit_form(email=email)

        # Lead + 2 x applicant
        self.assertEqual(self.User.objects.count(), 3)

        first_user, second_user = (
            self.User.objects.get(email=self.email),
            self.User.objects.get(email=email),
        )
        self.assertEqual(ApplicationSubmission.objects.count(), 2)
        self.assertEqual(ApplicationSubmission.objects.first().user, first_user)
        self.assertEqual(ApplicationSubmission.objects.last().user, second_user)

    def test_associated_if_logged_in(self):
        user, _ = self.User.objects.get_or_create(
            email=self.email, defaults={"full_name": self.name}
        )

        # Lead + Applicant
        self.assertEqual(self.User.objects.count(), 2)

        self.submit_form(email=self.email, name=self.name, user=user)

        # Lead + Applicant
        self.assertEqual(self.User.objects.count(), 2)

        self.assertEqual(ApplicationSubmission.objects.count(), 1)
        self.assertEqual(ApplicationSubmission.objects.first().user, user)

    # This will need to be updated when we hide user information contextually
    def test_can_submit_if_blank_user_data_even_if_logged_in(self):
        user, _ = self.User.objects.get_or_create(
            email=self.email, defaults={"full_name": self.name}
        )

        # Lead + applicant
        self.assertEqual(self.User.objects.count(), 2)

        response = self.submit_form(email="", name="", user=user, ignore_errors=True)
        assert response.status_code == 302 and "success" in response.url

        # Lead + applicant
        self.assertEqual(self.User.objects.count(), 2)

        self.assertEqual(ApplicationSubmission.objects.count(), 1)

        submission = ApplicationSubmission.objects.first()
        self.assertEqual(submission.user, user)
        self.assertEqual(submission.user.full_name, self.name)
        self.assertEqual(submission.user.email, self.email)

    def test_valid_email(self):
        email = "not_a_valid_email@"
        response = self.submit_form(email=email, ignore_errors=True)
        self.assertContains(response, "Enter a valid email address")

    @override_settings(SEND_MESSAGES=True)
    @patch("hypha.apply.activity.tasks.send_mail")
    def test_email_sent_to_user_on_submission_fund(self, mock_send_email):
        self.submit_form()

        # Testing "Thank you for your submission" and...
        mock_send_email.assert_called_once_with(ANY, ANY, ANY, [self.email], logs=ANY)

        # ... "Account Creation" emails
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to[0], self.email)

    @override_settings(SEND_MESSAGES=True)
    @patch("hypha.apply.activity.tasks.send_mail")
    def test_email_sent_to_user_on_submission_lab(self, mock_send_email):
        self.submit_form(page=self.lab_page)

        # Testing "Thank you for your submission" and...
        mock_send_email.assert_called_once_with(ANY, ANY, ANY, [self.email], logs=ANY)

        # ... "Account Creation" emails
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to[0], self.email)


class TestApplicationSubmission(TestCase):
    def make_submission(self, **kwargs):
        return ApplicationSubmissionFactory(**kwargs)

    def refresh(self, instance):
        return instance.__class__.objects.get(id=instance.id)

    def test_can_get_required_block_names(self):
        email = "test@test.com"
        submission = self.make_submission(user__email=email)
        self.assertEqual(submission.email, email)

    def test_richtext_in_char_is_removed_for_search(self):
        text = "I am text"
        rich_text = f"<b>{text}</b>"
        submission = self.make_submission(form_data__char=rich_text)
        self.assertNotIn(rich_text, " ".join(submission.get_searchable_contents()))
        self.assertIn(text, " ".join(submission.get_searchable_contents()))

    def test_richtext_is_removed_for_search(self):
        text = "I am text"
        rich_text = f"<b>{text}</b>"
        submission = self.make_submission(form_data__rich_text=rich_text)
        self.assertNotIn(rich_text, " ".join(submission.get_searchable_contents()))
        self.assertIn(text, " ".join(submission.get_searchable_contents()))

    def test_choices_added_for_search(self):
        choices = ["blah", "foo"]
        submission = self.make_submission(
            form_fields__radios__choices=choices, form_data__radios=["blah"]
        )
        self.assertIn("blah", " ".join(submission.get_searchable_contents()))

    def test_number_not_in_search(self):
        value = 12345
        submission = self.make_submission(form_data__number=value)
        self.assertNotIn(str(value), " ".join(submission.get_searchable_contents()))

    def test_search_matches_form_answers(self):
        submission = self.make_submission(form_data__char="Mycelium network")
        self.make_submission(round=submission.round, form_data__char="Unrelated")
        self.assertEqual(
            list(ApplicationSubmission.objects.search("mycelium")), [submission]
        )

    def test_new_submission_indexed_with_public_id(self):
        # A prefix makes the id a unique search token, a bare number could also
        # match numbers in the other submission's generated form data.
        submission = self.make_submission(round__submission_id_prefix="HYPHA")
        self.make_submission(round=submission.round)
        self.assertEqual(
            list(ApplicationSubmission.objects.search(submission.public_id)),
            [submission],
        )

    def test_missing_public_id_saved_and_indexed(self):
        submission = self.make_submission(round__submission_id_prefix="HYPHA")
        public_id = submission.public_id
        ApplicationSubmission.objects.filter(pk=submission.pk).update(
            public_id=None, search_document=None
        )

        ApplicationSubmission.objects.get(pk=submission.pk).save()

        submission.refresh_from_db()
        self.assertEqual(submission.public_id, public_id)
        self.assertEqual(
            list(ApplicationSubmission.objects.search(public_id)), [submission]
        )

    def test_missing_named_fields_still_indexed(self):
        submission = self.make_submission(form_data__char="Mycelium network")
        for field in ["title", "full_name", "email"]:
            submission.form_data.pop(field)

        submission.save()

        self.assertEqual(
            list(ApplicationSubmission.objects.search("mycelium")), [submission]
        )

    def test_public_id_given_on_create_is_kept(self):
        submission = self.make_submission(
            public_id="LEGACY-42", round__submission_id_prefix="HYPHA"
        )
        submission.refresh_from_db()
        self.assertEqual(submission.public_id, "LEGACY-42")
        self.assertEqual(
            list(ApplicationSubmission.objects.search("LEGACY-42")), [submission]
        )

    def test_failed_create_leaves_no_submission(self):
        round = RoundFactory()
        count = ApplicationSubmission.objects.count()
        # Fail after the first insert, before the final save indexes it.
        with patch.object(
            AssignedReviewers.objects, "bulk_create_reviewers", side_effect=RuntimeError
        ):
            with self.assertRaises(RuntimeError):
                self.make_submission(round=round)
        self.assertEqual(ApplicationSubmission.objects.count(), count)

    def test_file_gets_uploaded(self):
        filename = "test_image.png"
        submission = self.make_submission(
            with_files=True, form_data__image__filename=filename
        )
        path = os.path.join(settings.MEDIA_ROOT, "submission", str(submission.id))

        # Check we created the top level folder
        self.assertTrue(os.path.isdir(path))

        found_files = []
        for _, _, files in os.walk(path):
            found_files.extend(files)

        # Check we saved the file somewhere beneath it
        self.assertIn(filename, found_files)

    def test_new_submission_files_saved_once_under_own_id(self):
        saved_names = []
        original_save = PrivateStorage.save

        def record_save(storage, name, *args, **kwargs):
            saved_names.append(name)
            return original_save(storage, name, *args, **kwargs)

        with patch.object(
            PrivateStorage, "save", autospec=True, side_effect=record_save
        ):
            submission = ApplicationSubmissionFactory(with_files=True)

        file_count = 0
        for field_id in submission.file_field_ids:
            files = submission.data(field_id)
            file_count += len(files) if isinstance(files, list) else 1

        self.assertEqual(len(saved_names), file_count)
        for name in saved_names:
            self.assertTrue(
                name.startswith(f"submission/{submission.id}/"),
                f"{name} is not stored under the submission's own path",
            )

    def test_correct_file_path_generated(self):
        submission = ApplicationSubmissionFactory(with_files=True)

        def check_generated_file_path(file_to_test, file_id):
            file_path_generated = file_to_test.generate_filename()
            file_path_required = os.path.join(
                "submission", str(submission.id), str(file_id), file_to_test.basename
            )

            self.assertEqual(file_path_generated, file_path_required)

        for file_id in submission.file_field_ids:
            file_response = submission.data(file_id)
            if isinstance(file_response, list):
                for stream_file in file_response:
                    check_generated_file_path(stream_file, file_id=file_id)
            else:
                check_generated_file_path(file_response, file_id=file_id)

    def file_names(self, instance):
        names = {}
        for field_id in instance.file_field_ids:
            files = instance.data(field_id)
            files = files if isinstance(files, list) else [files]
            names[field_id] = [f.name for f in files]
        return names

    def test_resave_with_differing_draft_keeps_existing_files(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        names_before = self.file_names(submission)
        # A draft where every file has been removed.
        draft_data = dict(submission.live_revision.form_data)
        for field_id in submission.file_field_ids:
            draft_data[field_id] = []
        submission.draft_revision = ApplicationRevisionFactory(
            submission=submission, form_data=draft_data, is_draft=True
        )
        submission.save(skip_custom=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        self.assertEqual(self.file_names(submission), names_before)

    def test_placeholder_for_other_file_is_dropped(self):
        other = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        kept = submission.data(field_id)[0]
        foreign_paths = [
            f"submission/{other.id}/{field_id}/secret.pdf",
            f"submission/{submission.id}/{field_id}/../../{other.id}/{field_id}/x.pdf",
        ]
        submission.form_data[field_id] = [
            PlaceholderUploadedFile(kept.filename, size=0, file_id=kept.name),
            *[
                PlaceholderUploadedFile("x.pdf", size=0, file_id=path)
                for path in foreign_paths
            ],
        ]
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        self.assertEqual([f.name for f in submission.data(field_id)], [kept.name])

    def test_s3_upload_is_dropped(self):
        other = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        kept = submission.data(field_id)[0]
        s3_uploads = []
        for key in [
            f"submission/{other.id}/{field_id}/secret.pdf",
            f"submission/{submission.id}/{field_id}/x.pdf",
        ]:
            # Skip __init__, it fetches the key from S3.
            upload = S3UploadedFileWithId.__new__(S3UploadedFileWithId)
            upload.name = key
            s3_uploads.append(upload)
        submission.form_data[field_id] = [
            PlaceholderUploadedFile(kept.filename, size=0, file_id=kept.name),
            *s3_uploads,
        ]
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        self.assertEqual([f.name for f in submission.data(field_id)], [kept.name])

    def test_upload_named_like_own_file_is_stored(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        kept = submission.data(field_id)[0]
        kept_content = kept.storage.open(kept.name).read()
        submission.form_data[field_id] = [
            PlaceholderUploadedFile(kept.filename, size=0, file_id=kept.name),
            File(BytesIO(b"new content"), name=kept.name),
        ]
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        kept_file, new_file = submission.data(field_id)
        self.assertEqual(kept_file.name, kept.name)
        self.assertNotEqual(new_file.name, kept.name)
        self.assertTrue(
            new_file.name.startswith(f"submission/{submission.id}/{field_id}/")
        )
        self.assertEqual(new_file.storage.open(new_file.name).read(), b"new content")
        self.assertEqual(kept.storage.open(kept.name).read(), kept_content)

    def test_empty_entries_in_stored_file_list_are_ignored(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        names_before = [f.name for f in submission.data(field_id)]
        # Older form_data can have empty entries in a list of files.
        form_data = submission.live_revision.form_data
        form_data[field_id] = [*form_data[field_id], None, {}]
        ApplicationSubmission.objects.filter(id=submission.id).update(
            form_data=form_data
        )
        submission.revisions.update(form_data=form_data)
        submission = ApplicationSubmission.objects.get(id=submission.id)

        # The files are still used by the submission.
        self.assertEqual(revision_files_to_delete(submission.live_revision), [])
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        self.assertEqual([f.name for f in submission.data(field_id)], names_before)

    def test_stored_file_uploads_data_ignored(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        form_data = submission.live_revision.form_data
        for field_id in submission.file_field_ids:
            form_data[f"{field_id}-uploads"] = json.dumps([{"id": str(uuid.uuid4())}])
        ApplicationSubmission.objects.filter(id=submission.id).update(
            form_data=form_data
        )
        submission = ApplicationSubmission.objects.get(id=submission.id)
        names_before = self.file_names(submission)
        revisions = submission.revisions.count()

        for field_id in submission.file_field_ids:
            self.assertNotIn(f"{field_id}-uploads", submission.form_data)
        submission.create_revision()

        self.assertEqual(submission.revisions.count(), revisions)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        self.assertEqual(self.file_names(submission), names_before)

    def test_edit_keeps_existing_file_name_when_adding_file(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        kept, removed = submission.data(field_id)

        # Mimic an edit form: one file kept, one removed and one new added.
        new_file = UploadedFile("new.pdf", b"new content")
        submission.form_data[field_id] = [
            PlaceholderUploadedFile(kept.filename, size=0, file_id=kept.name),
            new_file,
        ]
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        names = [f.name for f in submission.data(field_id)]
        self.assertEqual(len(names), 2)
        self.assertIn(kept.name, names)
        self.assertNotIn(removed.name, names)

    def test_kept_file_keeps_stored_filename(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        kept = submission.data(field_id)[0]
        # The display name of a kept file is posted by the client as well.
        submission.form_data[field_id] = [
            PlaceholderUploadedFile("../../evil.pdf", size=0, file_id=kept.name),
        ]
        submission.save()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        [kept_file] = submission.data(field_id)
        self.assertEqual(kept_file.name, kept.name)
        self.assertEqual(kept_file.filename, kept.filename)

    def test_only_files_directly_in_own_folder_are_own(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        kept = submission.data(field_id)[0]
        self.assertTrue(kept.is_own_file())
        own_dir = f"submission/{submission.id}/{field_id}"
        for name in [
            # Older code copied files in with their whole old path appended.
            f"{own_dir}/project/1/{field_id}/x.pdf",
            f"{own_dir}/..",
            f"{own_dir}/",
        ]:
            stream_file = submission.stream_file(submission, kept.field, {"name": name})
            self.assertFalse(stream_file.is_own_file(), name)

    def test_create_revision_on_create(self):
        submission = ApplicationSubmissionFactory()
        self.assertEqual(submission.revisions.count(), 1)
        self.assertDictEqual(submission.live_revision.form_data, submission.form_data)
        self.assertEqual(submission.live_revision.author, submission.user)

    def test_create_revision_on_data_change(self):
        submission = ApplicationSubmissionFactory()
        submission.form_data["title"] = "My Awesome Title"
        new_data = submission.form_data
        submission.create_revision()
        submission = self.refresh(submission)
        self.assertEqual(submission.revisions.count(), 2)
        self.assertDictEqual(submission.live_revision.form_data, new_data)

    def test_dont_create_revision_on_data_same(self):
        submission = ApplicationSubmissionFactory()
        self.assertIsNone(submission.create_revision())
        self.assertEqual(submission.revisions.count(), 1)
        self.assertDictEqual(submission.live_revision.form_data, submission.form_data)

    def test_is_draft_property(self):
        submission = ApplicationSubmissionFactory(status=DRAFT_STATE)
        self.assertTrue(submission.is_draft, True)

    def test_can_get_draft_data(self):
        submission = ApplicationSubmissionFactory()
        title = "My new title"
        submission.form_data["title"] = title
        submission.create_revision(draft=True)
        self.assertEqual(submission.revisions.count(), 2)

        draft_submission = submission.from_draft()
        self.assertDictEqual(draft_submission.form_data, submission.form_data)
        self.assertEqual(draft_submission.title, title)

        submission = self.refresh(submission)
        self.assertNotEqual(submission.title, title)

    def test_draft_updated(self):
        submission = ApplicationSubmissionFactory()
        title = "My new title"
        submission.form_data["title"] = title
        submission.create_revision(draft=True)
        self.assertEqual(submission.revisions.count(), 2)

        title = "My even newer title"
        submission.form_data["title"] = title

        submission.create_revision(draft=True)
        self.assertEqual(submission.revisions.count(), 2)

    def test_replacing_file_with_same_name_and_size_creates_revision(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        submission = ApplicationSubmission.objects.get(id=submission.id)
        field_id = next(
            field_id
            for field_id in submission.file_field_ids
            if isinstance(submission.data(field_id), list)
        )
        submission.form_data[field_id] = [UploadedFile("budget.csv", b"old content")]
        submission.create_revision()

        submission = ApplicationSubmission.objects.get(id=submission.id)
        [old_file] = submission.data(field_id)
        revisions = submission.revisions.count()
        submission.form_data[field_id] = [UploadedFile("budget.csv", b"new content")]

        self.assertIsNotNone(submission.create_revision())

        submission = ApplicationSubmission.objects.get(id=submission.id)
        self.assertEqual(submission.revisions.count(), revisions + 1)
        [new_file] = submission.data(field_id)
        self.assertNotEqual(new_file.name, old_file.name)
        self.assertEqual(new_file.storage.open(new_file.name).read(), b"new content")

    def test_open_draft_not_overwritten_without_edit(self):
        submission = ApplicationSubmissionFactory()
        submission.form_data["title"] = "Draft title"
        submission.create_revision(draft=True)
        submission = self.refresh(submission)

        # Transitions create revisions too, form_data is not an edit then.
        submission.create_revision()

        draft = self.refresh(submission).draft_revision
        self.assertEqual(draft.form_data["title"], "Draft title")

    def test_in_final_stage(self):
        submission = InvitedToProposalFactory().previous
        self.assertFalse(submission.in_final_stage)

        submission = InvitedToProposalFactory()
        self.assertTrue(submission.in_final_stage)


class TestHasPermissionToReview(TestCase):
    def setUp(self):
        self.reviewer = ReviewerFactory()

    def test_assigned_co_applicant_cant_review(self):
        submission = ApplicationSubmissionFactory(reviewers=[self.reviewer])
        CoApplicantFactory(submission=submission, user=self.reviewer)
        self.assertFalse(submission.has_permission_to_review(self.reviewer))
        self.assertFalse(submission.can_review(self.reviewer))

    def test_own_submissions_not_in_review_for(self):
        submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2, reviewers=[self.reviewer]
        )
        ApplicationSubmissionFactory(
            status="external_review",
            workflow_stages=2,
            user=self.reviewer,
            reviewers=[self.reviewer],
        )
        co_applied = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2, reviewers=[self.reviewer]
        )
        CoApplicantFactory(submission=co_applied, user=self.reviewer)
        self.assertQuerySetEqual(
            ApplicationSubmission.objects.in_review_for(self.reviewer), [submission]
        )


class TestAnonymizedSubmission(TestCase):
    def test_create_from_submission_no_user(self):
        screening_outcome = ScreeningStatusFactory()
        screening_outcome.yes = True
        screening_outcome.default = True
        screening_outcome.save()

        submission = ApplicationSubmissionFactory()
        submission.screening_statuses.add(screening_outcome)
        submission.save()

        anonymized = AnonymizedSubmission.from_submission(submission)
        submission_values_dict = {
            "value": submission.form_data["value"],
            "page": submission.page.id,
            "status": submission.status,
            "round": submission.round.id,
            "submit_time": submission.submit_time,
            "screening_status": submission.get_current_screening_status(),
        }
        anonymized_values_dict = {
            "value": anonymized.value,
            "page": anonymized.page.id,
            "status": anonymized.status,
            "round": anonymized.round.id,
            "submit_time": anonymized.submit_time,
            "screening_status": anonymized.screening_status,
        }
        self.assertDictEqual(submission_values_dict, anonymized_values_dict)
        self.assertIsNone(anonymized.user)

    def test_create_from_submission_with_user(self):
        screening_outcome = ScreeningStatusFactory()
        screening_outcome.yes = True
        screening_outcome.default = True
        screening_outcome.save()

        submission = ApplicationSubmissionFactory()
        submission.screening_statuses.add(screening_outcome)
        submission.save()

        anonymized = AnonymizedSubmission.from_submission(submission, save_user=True)
        submission_values_dict = {
            "value": submission.form_data["value"],
            "page": submission.page.id,
            "status": submission.status,
            "round": submission.round.id,
            "submit_time": submission.submit_time,
            "screening_status": submission.get_current_screening_status(),
            "user": submission.user,
        }
        anonymized_values_dict = {
            "value": anonymized.value,
            "page": anonymized.page.id,
            "status": anonymized.status,
            "round": anonymized.round.id,
            "submit_time": anonymized.submit_time,
            "screening_status": anonymized.screening_status,
            "user": anonymized.user,
        }
        self.assertDictEqual(submission_values_dict, anonymized_values_dict)

    def test_create_from_dict_no_user(self):
        screening_outcome = ScreeningStatusFactory()
        screening_outcome.yes = True
        screening_outcome.default = True
        screening_outcome.save()

        submission = ApplicationSubmissionFactory()
        submission.screening_statuses.add(screening_outcome)
        submission.save()

        submission_dict = dict(
            ApplicationSubmission.objects.filter(id=submission.id)
            .values(
                "form_data",
                "page_id",
                "round_id",
                "status",
                "submit_time",
                "screening_statuses",
                "user_id",
            )
            .first()
        )

        anonymized = AnonymizedSubmission.from_dict(submission_dict, save_user=False)
        submission_values_dict = {
            "value": submission.form_data["value"],
            "page": submission.page.id,
            "status": submission.status,
            "round": submission.round.id,
            "submit_time": submission.submit_time,
            "screening_status": submission.get_current_screening_status(),
        }
        anonymized_values_dict = {
            "value": anonymized.value,
            "page": anonymized.page.id,
            "status": anonymized.status,
            "round": anonymized.round.id,
            "submit_time": anonymized.submit_time,
            "screening_status": anonymized.screening_status,
        }
        self.assertDictEqual(submission_values_dict, anonymized_values_dict)
        self.assertIsNone(anonymized.user)

    def test_create_from_dict_with_user(self):
        screening_outcome = ScreeningStatusFactory()
        screening_outcome.yes = True
        screening_outcome.default = True
        screening_outcome.save()

        submission = ApplicationSubmissionFactory()
        submission.screening_statuses.add(screening_outcome)
        submission.save()

        submission_dict = dict(
            ApplicationSubmission.objects.filter(id=submission.id)
            .values(
                "form_data",
                "page_id",
                "round_id",
                "status",
                "submit_time",
                "screening_statuses",
                "user_id",
            )
            .first()
        )

        anonymized = AnonymizedSubmission.from_dict(submission_dict, save_user=True)
        submission_values_dict = {
            "value": submission.form_data["value"],
            "page": submission.page.id,
            "status": submission.status,
            "round": submission.round.id,
            "submit_time": submission.submit_time,
            "screening_status": submission.get_current_screening_status(),
            "user": submission.user,
        }
        anonymized_values_dict = {
            "value": anonymized.value,
            "page": anonymized.page.id,
            "status": anonymized.status,
            "round": anonymized.round.id,
            "submit_time": anonymized.submit_time,
            "screening_status": anonymized.screening_status,
            "user": anonymized.user,
        }
        self.assertDictEqual(submission_values_dict, anonymized_values_dict)

    def test_create_from_dict_all_none_returns_none(self):
        result = AnonymizedSubmission.from_dict(
            {
                "form_data": None,
                "page_id": None,
                "round_id": None,
                "status": None,
                "submit_time": None,
                "user_id": None,
                "screening_statuses": None,
            },
            save_user=False,
        )
        self.assertIsNone(result)
        self.assertEqual(AnonymizedSubmission.objects.count(), 0)


class TestSubmissionRenderMethods(TestCase):
    def test_named_blocks_not_included_in_answers(self):
        submission = ApplicationSubmissionFactory()
        answers = submission.output_answers()
        for name in submission.named_blocks:
            field = submission.field(name)
            self.assertNotIn(field.value["field_label"], answers)

    def test_normal_answers_included_in_answers(self):
        submission = ApplicationSubmissionFactory()
        answers = submission.output_answers()
        for field_name in submission.question_field_ids:
            if field_name not in submission.named_blocks:
                field = submission.field(field_name)
                self.assertIn(field.value["field_label"], answers)

    def test_paragraph_not_rendered_in_answers(self):
        rich_text_label = "My rich text label!"
        submission = ApplicationSubmissionFactory(
            form_fields__text_markup__value=rich_text_label
        )
        answers = submission.output_answers()
        self.assertNotIn(rich_text_label, answers)

    def test_named_blocks_dont_break_if_no_response(self):
        submission = ApplicationSubmissionFactory()

        # the user didn't respond
        del submission.form_data["value"]

        # value doesnt sneak into raw_data
        self.assertTrue("value" not in submission.raw_data)

        # value field_id gone
        field_id = submission.get_definitive_id("value")
        self.assertTrue(field_id not in submission.raw_data)

        # value attr is None
        self.assertIsNone(submission.value)

    def test_file_private_url_included(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        answers = submission.output_answers()

        def file_url_in_answers(file_to_test, file_id):
            url = reverse(
                "apply:submissions:serve_private_media",
                kwargs={
                    "pk": submission.pk,
                    "field_id": file_id,
                    "file_name": file_to_test.basename,
                },
            )
            self.assertIn(url, answers)

        for file_id in submission.file_field_ids:
            file_response = submission.data(file_id)
            if isinstance(file_response, list):
                for stream_file in file_response:
                    file_url_in_answers(file_to_test=stream_file, file_id=file_id)
            else:
                file_url_in_answers(file_to_test=file_response, file_id=file_id)


@override_settings(FORCE_LOGIN_FOR_APPLICATION=False)
class TestRequestForPartners(TestCase):
    def test_message_when_no_round(self):
        rfp = RequestForPartnersFactory()
        request = make_request(site=rfp.get_site())
        response = rfp.serve(request)
        self.assertContains(response, "not currently accepting")
        self.assertNotContains(response, "Submit")

    def test_form_when_round(self):
        rfp = RequestForPartnersFactory()
        TodayRoundFactory(parent=rfp)
        request = make_request(site=rfp.get_site())
        response = rfp.serve(request)
        self.assertNotContains(response, "not currently accepting")
        self.assertContains(response, "Submit")


@override_settings(FORCE_LOGIN_FOR_APPLICATION=True)
class TestForceLoginForApplication(TestCase):
    def test_anonymous_redirected_to_login_url(self):
        fund = FundTypeFactory()
        RoundFactory(parent=fund, now=True)
        lab = LabFactory()
        login_url = resolve_url(settings.LOGIN_URL)
        for page in [fund, lab]:
            with self.subTest(page=page):
                response = self.client.get(page.url)
                self.assertRedirects(
                    response,
                    f"{login_url}?next={page.url}",
                    fetch_redirect_response=False,
                )


class TestForTableQueryset(TestCase):
    def test_assigned_but_not_reviewed(self):
        staff = StaffFactory()
        submission = ApplicationSubmissionFactory()
        AssignedReviewersFactory(submission=submission, reviewer=staff)

        qs = ApplicationSubmission.objects.for_table(user=staff)
        submission = qs[0]
        self.assertEqual(submission.opinion_disagree, None)
        self.assertEqual(submission.review_count, 1)
        self.assertEqual(submission.review_submitted_count, None)
        self.assertEqual(submission.review_recommendation, None)

    def test_review_outcome(self):
        staff = StaffFactory()
        submission = ApplicationSubmissionFactory()
        ReviewFactory(submission=submission)
        qs = ApplicationSubmission.objects.for_table(user=staff)
        submission = qs[0]
        self.assertEqual(submission.opinion_disagree, None)
        self.assertEqual(submission.review_count, 1)
        self.assertEqual(submission.review_submitted_count, 1)
        self.assertEqual(submission.review_recommendation, NO)

    def test_disagree_review_is_maybe(self):
        staff = StaffFactory()
        submission = ApplicationSubmissionFactory()
        review = ReviewFactory(submission=submission)
        ReviewOpinionFactory(opinion_disagree=True, review=review)
        qs = ApplicationSubmission.objects.for_table(user=staff)
        submission = qs[0]
        self.assertEqual(submission.opinion_disagree, 1)
        self.assertEqual(submission.review_count, 2)
        # Reviewers that disagree are not counted
        self.assertEqual(submission.review_submitted_count, 1)
        self.assertEqual(submission.review_recommendation, MAYBE)

    def test_opinionated_slash_confused_reviewer(self):
        staff = StaffFactory()
        submission = ApplicationSubmissionFactory()
        review_one = ReviewFactory(submission=submission)
        review_two = ReviewFactory(submission=submission)
        ReviewOpinionFactory(
            opinion_disagree=True, review=review_one, author__reviewer=staff
        )
        ReviewOpinionFactory(
            opinion_agree=True, review=review_two, author__reviewer=staff
        )
        qs = ApplicationSubmission.objects.for_table(user=staff)
        submission = qs[0]
        self.assertEqual(submission.opinion_disagree, 1)
        self.assertEqual(submission.review_count, 3)
        # Reviewers that disagree are not counted
        self.assertEqual(submission.review_submitted_count, 3)
        self.assertEqual(submission.review_recommendation, MAYBE)

    def test_dont_double_count_review_and_opinion(self):
        staff = StaffFactory()
        submission = ApplicationSubmissionFactory()

        review = ReviewFactory(
            submission=submission, author__reviewer=staff, author__staff=True
        )
        opinion = ReviewOpinionFactory(opinion_disagree=True, review=review)

        # Another pair of review/opinion
        review_two = ReviewFactory(author=opinion.author, submission=submission)
        ReviewOpinionFactory(
            opinion_disagree=True,
            author__reviewer=staff,
            author__staff=True,
            review=review_two,
        )

        qs = ApplicationSubmission.objects.for_table(user=staff)
        submission = qs[0]
        self.assertEqual(submission.opinion_disagree, 2)
        self.assertEqual(submission.review_count, 2)
        self.assertEqual(submission.review_submitted_count, 2)
        self.assertEqual(submission.review_recommendation, MAYBE)

    def test_submissions_dont_conflict(self):
        staff = StaffFactory()
        submission_one = ApplicationSubmissionFactory()
        submission_two = ApplicationSubmissionFactory()
        review_one = ReviewFactory(submission=submission_one)
        ReviewOpinionFactory(opinion_disagree=True, review=review_one)

        ReviewFactory(submission=submission_two)

        qs = ApplicationSubmission.objects.order_by("pk").for_table(user=staff)
        submission = qs[0]
        self.assertEqual(submission, submission_one)
        self.assertEqual(submission.opinion_disagree, 1)
        self.assertEqual(submission.review_count, 2)
        # Reviewers that disagree are not counted
        self.assertEqual(submission.review_submitted_count, 1)
        self.assertEqual(submission.review_recommendation, MAYBE)

        submission = qs[1]
        self.assertEqual(submission, submission_two)
        self.assertEqual(submission.opinion_disagree, None)
        self.assertEqual(submission.review_count, 1)
        self.assertEqual(submission.review_submitted_count, 1)
        self.assertEqual(submission.review_recommendation, NO)


class TestReminderModel(TestCase):
    def test_check_default_action(self):
        reminder = ReminderFactory()
        self.assertEqual(reminder.action, Reminder.REVIEW)

    def test_reminder_action_message(self):
        reminder = ReminderFactory()
        self.assertEqual(
            reminder.action_message,
            Reminder.ACTION_MESSAGE[f"{reminder.action}-{reminder.medium}"],
        )


class TestAsJsonMixin(TestCase):
    def setUp(self):
        self.fund = FundTypeFactory(parent=None, description="A test fund description.")

    def test_as_json_returns_expected_keys(self):
        result = self.fund.as_json
        self.assertIn("title", result)
        self.assertIn("description", result)
        self.assertIn("image", result)
        self.assertIn("weight", result)
        self.assertIn("next_deadline", result)
        self.assertIn("url", result)

    def test_as_json_no_deadline_without_open_round(self):
        result = self.fund.as_json
        self.assertEqual(result["next_deadline"], "")

    def test_as_json_deadline_hidden_when_show_deadline_false(self):
        TodayRoundFactory(parent=self.fund)
        self.fund.show_deadline = False
        self.fund.save()
        # Invalidate cached_property
        if "as_json" in self.fund.__dict__:
            del self.fund.__dict__["as_json"]
        result = self.fund.as_json
        self.assertEqual(result["next_deadline"], "")

    def test_as_json_deadline_shown_when_open_round_exists(self):
        open_round = TodayRoundFactory(parent=self.fund)
        # Invalidate cached_property
        if "as_json" in self.fund.__dict__:
            del self.fund.__dict__["as_json"]
        result = self.fund.as_json
        self.assertEqual(result["next_deadline"], open_round.end_date.isoformat())

    def test_as_json_image_empty_string_when_no_image(self):
        result = self.fund.as_json
        self.assertEqual(result["image"], "")


class TestSubmissionReviewedByQueryset(TestCase):
    def setUp(self):
        self.reviewer = ReviewerFactory()
        self.reviewed = ApplicationSubmissionFactory()
        self.draft_reviewed = ApplicationSubmissionFactory()
        self.not_reviewed = ApplicationSubmissionFactory()
        ReviewFactory(submission=self.reviewed, author__reviewer=self.reviewer)
        ReviewFactory(
            submission=self.draft_reviewed,
            author__reviewer=self.reviewer,
            is_draft=True,
        )

    def test_reviewed_by_excludes_draft_reviews(self):
        self.assertQuerySetEqual(
            ApplicationSubmission.objects.reviewed_by(self.reviewer),
            [self.reviewed],
        )

    def test_reviewer_settings_reviewed_includes_draft_reviews(self):
        # Reviewers keep access to submissions with a draft review so they can finish it.
        reviewer_settings = ReviewerSettings(submission="reviewed", use_settings=True)
        self.assertQuerySetEqual(
            ApplicationSubmission.objects.for_reviewer_settings(
                self.reviewer, reviewer_settings
            ),
            [self.reviewed, self.draft_reviewed],
            ordered=False,
        )


class TestAssignedReviewersQuerySet(TestCase):
    def test_reviewed(self):
        staff1 = StaffFactory()
        staff2 = StaffFactory()
        submission = ApplicationSubmissionFactory()
        reviewer1 = AssignedReviewersFactory(submission=submission, reviewer=staff1)
        reviewer2 = AssignedReviewersFactory(submission=submission, reviewer=staff2)
        ReviewFactory(submission=submission, author=reviewer1)
        ReviewFactory(submission=submission, is_draft=True, author=reviewer2)
        self.assertEqual(AssignedReviewers.objects.reviewed().count(), 1)

    def test_reviewed_with_review_order(self):
        # testing the assigned reviewers count only(review_order's exclude condition)
        staff1 = StaffFactory()
        staff2 = StaffFactory()
        submission = ApplicationSubmissionFactory()
        reviewer1 = AssignedReviewersFactory(submission=submission, reviewer=staff1)
        reviewer2 = AssignedReviewersFactory(submission=submission, reviewer=staff2)
        review1 = ReviewFactory(submission=submission, author=reviewer1)
        ReviewFactory(submission=submission, is_draft=True, author=reviewer2)
        ReviewOpinionFactory(review=review1, author=reviewer2, opinion=AGREE)
        self.assertEqual(AssignedReviewers.objects.reviewed().count(), 2)
        self.assertEqual(AssignedReviewers.objects.reviewed().review_order().count(), 1)


class TestAssignedReviewersDeletion(TestCase):
    def setUp(self):
        self.reviewer = StaffFactory()
        self.submissions = ApplicationSubmissionFactory.create_batch(2)
        for submission in self.submissions:
            AssignedReviewersFactory(submission=submission, reviewer=self.reviewer)

    def test_delete_reviewer_assigned_to_multiple_submissions(self):
        self.reviewer.delete()

        self.assertFalse(AssignedReviewers.objects.exists())

    def test_bulk_delete_submissions_sharing_a_reviewer(self):
        ApplicationSubmission.objects.filter(
            pk__in=[submission.pk for submission in self.submissions]
        ).delete()

        self.assertFalse(AssignedReviewers.objects.exists())
