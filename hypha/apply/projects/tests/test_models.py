import tempfile
from decimal import Decimal
from unittest.mock import patch

import factory
from django.core.files.base import ContentFile
from django.test import TestCase
from django_file_form.models import PlaceholderUploadedFile

from hypha.apply.funds.tests.factories import (
    ApplicationSubmissionFactory,
    CustomFormFieldsFactory,
)
from hypha.apply.funds.tests.factories.models import ApplicationFormDataFactory
from hypha.apply.stream_forms.testing.factories import UploadedFile
from hypha.apply.users.tests.factories import (
    ApplicantFactory,
    FinanceFactory,
    StaffFactory,
)
from hypha.apply.utils.storage import PrivateStorage

from ..models.invoice import (
    APPROVED_BY_FINANCE,
    APPROVED_BY_STAFF,
    CHANGES_REQUESTED_BY_FINANCE,
    CHANGES_REQUESTED_BY_STAFF,
    DECLINED,
    INVOICE_STATUS_FINANCE_1_CHOICES,
    INVOICE_STATUS_PM_CHOICES,
    PAID,
    RESUBMITTED,
    SUBMITTED,
    Invoice,
    invoice_status_user_choices,
)
from ..models.project import Project
from .factories import InvoiceFactory, ProjectFactory


class TestProjectModel(TestCase):
    def test_create_from_submission(self):
        submission = ApplicationSubmissionFactory()
        project = Project.create_from_submission(submission)
        self.assertEqual(project.submission, submission)
        self.assertEqual(project.title, submission.title)
        self.assertEqual(project.user, submission.user)

    def test_create_from_submission_with_title(self):
        submission = ApplicationSubmissionFactory()
        project = Project.create_from_submission(submission, title="Hardware")
        self.assertEqual(project.title, "Hardware")

    def test_submission_can_have_multiple_projects(self):
        submission = ApplicationSubmissionFactory()
        first = Project.create_from_submission(submission, title="Hardware")
        second = Project.create_from_submission(submission, title="Travel")

        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(
            list(submission.projects.order_by("pk")),
            [first, second],
        )


class TestInvoiceModel(TestCase):
    def test_invoice_status_user_choices(self):
        applicant = ApplicantFactory()
        staff = StaffFactory()
        finance1 = FinanceFactory()
        applicant_choices = invoice_status_user_choices(applicant)
        self.assertEqual(applicant_choices, [])

        staff_choices = invoice_status_user_choices(staff)
        self.assertEqual(staff_choices, INVOICE_STATUS_PM_CHOICES)

        finance1_choices = invoice_status_user_choices(finance1)
        self.assertEqual(finance1_choices, INVOICE_STATUS_FINANCE_1_CHOICES)

    def test_staff_can_delete_from_submitted(self):
        invoice = InvoiceFactory(status=SUBMITTED)
        staff = StaffFactory()
        self.assertTrue(invoice.can_user_delete(staff))

    def test_staff_cant_delete_from_resubmitted(self):
        invoice = InvoiceFactory(status=RESUBMITTED)
        staff = StaffFactory()
        self.assertFalse(invoice.can_user_delete(staff))

    def test_staff_cant_delete_from_changes_requested(self):
        invoice = InvoiceFactory(status=CHANGES_REQUESTED_BY_STAFF)
        staff = StaffFactory()
        self.assertFalse(invoice.can_user_delete(staff))

    def test_staff_cant_delete_from_paid(self):
        invoice = InvoiceFactory(status=PAID)
        staff = StaffFactory()
        self.assertFalse(invoice.can_user_delete(staff))

    def test_staff_cant_delete_from_declined(self):
        invoice = InvoiceFactory(status=DECLINED)
        staff = StaffFactory()
        self.assertFalse(invoice.can_user_delete(staff))

    def test_can_user_delete_from_submitted(self):
        user = ApplicantFactory()
        invoice = InvoiceFactory(status=SUBMITTED, project__user=user)
        self.assertTrue(invoice.can_user_delete(user))

    def test_user_cant_delete_from_resubmitted(self):
        invoice = InvoiceFactory(status=RESUBMITTED)
        user = ApplicantFactory()
        self.assertFalse(invoice.can_user_delete(user))

    def test_user_cant_delete_from_changes_requested(self):
        invoice = InvoiceFactory(status=CHANGES_REQUESTED_BY_STAFF)
        user = ApplicantFactory()
        self.assertFalse(invoice.can_user_delete(user))

    def test_user_cant_delete_from_paid(self):
        invoice = InvoiceFactory(status=PAID)
        user = ApplicantFactory()
        self.assertFalse(invoice.can_user_delete(user))

    def test_user_cant_delete_from_declined(self):
        invoice = InvoiceFactory(status=DECLINED)
        user = ApplicantFactory()
        self.assertFalse(invoice.can_user_delete(user))

    def test_paid_value_overrides_paid_value(self):
        invoice = InvoiceFactory(paid_value=Decimal("2"))
        self.assertEqual(invoice.value, Decimal("2"))

    def test_staff_can_change_status(self):
        statuses = [
            SUBMITTED,
            RESUBMITTED,
            CHANGES_REQUESTED_BY_STAFF,
            CHANGES_REQUESTED_BY_FINANCE,
        ]
        user = StaffFactory()
        for status in statuses:
            invoice = InvoiceFactory(status=status)
            self.assertTrue(invoice.can_user_change_status(user))

    def test_staff_cant_change_status(self):
        statuses = [
            APPROVED_BY_STAFF,
            APPROVED_BY_FINANCE,
            DECLINED,
            PAID,
        ]
        user = StaffFactory()
        for status in statuses:
            invoice = InvoiceFactory(status=status)
            self.assertFalse(invoice.can_user_change_status(user))

    def test_applicant_can_edit_invoice(self):
        statuses = [CHANGES_REQUESTED_BY_STAFF, RESUBMITTED, SUBMITTED]
        user = ApplicantFactory()
        for status in statuses:
            invoice = InvoiceFactory(status=status, project__user=user)
            self.assertTrue(invoice.can_user_edit(user))

    def test_applicant_cant_edit_invoice(self):
        statuses = [
            APPROVED_BY_FINANCE,
            APPROVED_BY_STAFF,
            CHANGES_REQUESTED_BY_FINANCE,
            DECLINED,
            PAID,
        ]
        user = ApplicantFactory()
        for status in statuses:
            invoice = InvoiceFactory(status=status)
            self.assertFalse(invoice.can_user_edit(user))

    def test_staff_can_edit_invoice(self):
        statuses = [SUBMITTED, RESUBMITTED, CHANGES_REQUESTED_BY_FINANCE]
        user = StaffFactory()
        for status in statuses:
            invoice = InvoiceFactory(status=status)
            self.assertTrue(invoice.can_user_edit(user))

    def test_staff_cant_edit_invoice(self):
        statuses = [
            APPROVED_BY_FINANCE,
            APPROVED_BY_STAFF,
            CHANGES_REQUESTED_BY_STAFF,
            DECLINED,
            PAID,
        ]
        user = StaffFactory()
        for status in statuses:
            invoice = InvoiceFactory(status=status)
            self.assertFalse(invoice.can_user_edit(user))


class TestInvoiceQueryset(TestCase):
    def test_approved_by_staff(self):
        InvoiceFactory(status=APPROVED_BY_STAFF)
        self.assertEqual(Invoice.objects.approved_by_staff().count(), 1)

    def test_approved_by_finance_1(self):
        InvoiceFactory(status=APPROVED_BY_FINANCE)
        self.assertEqual(Invoice.objects.approved_by_finance_1().count(), 1)

    def test_for_finance_1(self):
        InvoiceFactory(status=APPROVED_BY_STAFF)
        InvoiceFactory(status=APPROVED_BY_FINANCE)
        InvoiceFactory(status=SUBMITTED)
        self.assertEqual(Invoice.objects.for_finance_1().count(), 2)

    def test_rejected(self):
        InvoiceFactory(status=DECLINED)
        InvoiceFactory(status=SUBMITTED)
        self.assertEqual(Invoice.objects.rejected().count(), 1)

    def test_not_rejected(self):
        InvoiceFactory(status=DECLINED)
        InvoiceFactory(status=SUBMITTED)
        self.assertEqual(Invoice.objects.not_rejected().count(), 1)

    def test_get_totals(self):
        InvoiceFactory(paid_value=20)
        InvoiceFactory(paid_value=10, status=PAID)
        self.assertEqual(Invoice.objects.paid_value(), 10)
        self.assertEqual(Invoice.objects.unpaid_value(), 20)

    def test_get_totals_no_value(self):
        self.assertEqual(Invoice.objects.paid_value(), 0)
        self.assertEqual(Invoice.objects.unpaid_value(), 0)


class TestProjectFiles(TestCase):
    def setUp(self):
        media_root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))

    def make_project(self):
        return ProjectFactory(
            form_fields=CustomFormFieldsFactory,
            form_data=factory.SubFactory(
                ApplicationFormDataFactory,
                form_fields=factory.SelfAttribute("..form_fields"),
            ),
        )

    def add_old_path_file(self, project):
        """Give the project a file stored at a path from before #4580."""
        field_id = next(
            field_id
            for field_id in project.file_field_ids
            if isinstance(project.data(field_id), list)
        )
        old_name = PrivateStorage().save(
            f"project/{project.pk}/{field_id}/contract.pdf", ContentFile(b"contract")
        )
        form_data = Project.objects.values_list("form_data", flat=True).get(
            id=project.id
        )
        form_data[field_id] = [{"name": old_name, "filename": "contract.pdf"}]
        Project.objects.filter(id=project.id).update(form_data=form_data)
        return Project.objects.get(id=project.id), field_id, old_name

    def file_names(self, project):
        names = {}
        for field_id in project.file_field_ids:
            files = project.data(field_id)
            files = files if isinstance(files, list) else [files]
            names[field_id] = [f.name for f in files]
        return names

    def test_resave_keeps_existing_files(self):
        project = ProjectFactory(
            form_fields=CustomFormFieldsFactory,
            form_data=factory.SubFactory(
                ApplicationFormDataFactory,
                form_fields=factory.SelfAttribute("..form_fields"),
            ),
        )
        for field_id in project.file_field_ids:
            project.form_data[field_id] = UploadedFile("paf.pdf", b"paf")
        project.save()
        project = Project.objects.get(id=project.id)
        names_before = self.file_names(project)
        for files in names_before.values():
            for name in files:
                self.assertTrue(name.startswith(f"submission/{project.submission_id}/"))

        project.save()
        project = Project.objects.get(id=project.id)
        project.save()

        project = Project.objects.get(id=project.id)
        self.assertEqual(self.file_names(project), names_before)

    def test_new_project_stores_file_names(self):
        project = self.make_project()

        project = Project.objects.get(id=project.id)
        names = self.file_names(project)
        self.assertTrue(any(names.values()))
        for field_id, files in names.items():
            for name in files:
                self.assertTrue(
                    name.startswith(f"submission/{project.submission_id}/{field_id}/"),
                    name,
                )

    def test_kept_old_path_file_is_copied_to_own_path(self):
        project, field_id, old_name = self.add_old_path_file(self.make_project())

        # Mimic ProjectForm.save, the edit form posts the kept file back.
        existing_data = project.form_data
        project.form_data = dict(existing_data)
        project.process_file_data(
            {
                field_id: [
                    PlaceholderUploadedFile("contract.pdf", size=0, file_id=old_name)
                ]
            },
            existing_data,
        )
        project.save()

        project = Project.objects.get(id=project.id)
        [copied] = project.data(field_id)
        # The path the file links and the media view use.
        self.assertEqual(
            copied.name,
            f"submission/{project.submission_id}/{field_id}/contract.pdf",
        )
        self.assertEqual(copied.filename, "contract.pdf")
        self.assertEqual(copied.read(), b"contract")

    def test_status_save_leaves_files_alone(self):
        project, field_id, old_name = self.add_old_path_file(self.make_project())

        with patch.object(PrivateStorage, "save") as storage_save:
            project.save(update_fields=["status"])

        storage_save.assert_not_called()
        project = Project.objects.get(id=project.id)
        self.assertEqual([f.name for f in project.data(field_id)], [old_name])
