"""Tests for projects/utils.py pure functions."""

from django.conf import settings
from django.test import TestCase

from hypha.apply.stream_forms.files import StreamFieldFile

from ..constants import (
    INT_DECLINED,
    INT_FINANCE_PENDING,
    INT_ORG_PENDING,
    INT_PAID,
    INT_PAYMENT_FAILED,
    INT_REQUEST_FOR_CHANGE,
    INT_STAFF_PENDING,
    INT_VENDOR_PENDING,
)
from ..models.invoice import (
    APPROVED_BY_FINANCE,
    APPROVED_BY_STAFF,
    CHANGES_REQUESTED_BY_FINANCE,
    CHANGES_REQUESTED_BY_STAFF,
    DECLINED,
    PAID,
    PAYMENT_FAILED,
    RESUBMITTED,
    SUBMITTED,
)
from ..models.project import (
    CLOSING,
    COMPLETE,
    CONTRACTING,
    DRAFT,
    INTERNAL_APPROVAL,
    INVOICING_AND_REPORTING,
)
from ..utils import (
    get_invoice_public_status,
    get_invoice_table_status,
    get_placeholder_file,
    get_project_public_status,
    get_project_status_choices,
    get_project_status_display_value,
)
from .factories import PAFReviewerRoleFactory


class TestGetInvoicePublicStatus(TestCase):
    def test_returns_public_label_for_each_status(self):
        expected = {
            SUBMITTED: "Pending approval",
            RESUBMITTED: "Pending approval",
            APPROVED_BY_STAFF: "Pending approval",
            CHANGES_REQUESTED_BY_FINANCE: "Pending approval",
            APPROVED_BY_FINANCE: "Approved",
            CHANGES_REQUESTED_BY_STAFF: "Request for change or more information",
            DECLINED: "Declined",
            PAID: "Paid",
            PAYMENT_FAILED: "Payment failed",
        }
        for status, label in expected.items():
            with self.subTest(status=status):
                self.assertEqual(str(get_invoice_public_status(status)), label)


class TestGetInvoiceTableStatus(TestCase):
    def test_returns_table_status_for_staff_and_applicant(self):
        # status: (staff view, applicant view)
        expected = {
            SUBMITTED: (INT_STAFF_PENDING, INT_ORG_PENDING),
            RESUBMITTED: (INT_STAFF_PENDING, INT_ORG_PENDING),
            CHANGES_REQUESTED_BY_STAFF: (INT_VENDOR_PENDING, INT_REQUEST_FOR_CHANGE),
            APPROVED_BY_STAFF: (INT_FINANCE_PENDING, INT_ORG_PENDING),
            CHANGES_REQUESTED_BY_FINANCE: (INT_FINANCE_PENDING, None),
            PAID: (INT_PAID, None),
            DECLINED: (INT_DECLINED, None),
            PAYMENT_FAILED: (INT_PAYMENT_FAILED, None),
        }
        for status, (staff_status, applicant_status) in expected.items():
            with self.subTest(status=status):
                self.assertEqual(get_invoice_table_status(status), staff_status)
                if applicant_status:
                    self.assertEqual(
                        get_invoice_table_status(status, is_applicant=True),
                        applicant_status,
                    )


class TestGetProjectStatusChoices(TestCase):
    def test_excludes_internal_approval_when_no_paf_roles(self):
        choices = get_project_status_choices()
        statuses = [s for s, _ in choices]
        self.assertNotIn(INTERNAL_APPROVAL, statuses)

    def test_includes_internal_approval_when_paf_roles_exist(self):
        PAFReviewerRoleFactory()
        choices = get_project_status_choices()
        statuses = [s for s, _ in choices]
        self.assertIn(INTERNAL_APPROVAL, statuses)

    def test_always_includes_common_statuses(self):
        choices = get_project_status_choices()
        statuses = [s for s, _ in choices]
        for status in [DRAFT, CONTRACTING, INVOICING_AND_REPORTING, CLOSING, COMPLETE]:
            self.assertIn(status, statuses)


class TestGetProjectPublicStatus(TestCase):
    def test_returns_public_label_for_each_status(self):
        expected = {
            DRAFT: "Draft",
            CONTRACTING: "Contracting",
            INVOICING_AND_REPORTING: "Invoicing and reporting",
            CLOSING: "Closing",
            COMPLETE: "Complete",
        }
        for status, label in expected.items():
            with self.subTest(status=status):
                self.assertEqual(str(get_project_public_status(status)), label)

    def test_internal_approval_uses_org_short_name(self):
        # The public label hides the "internal" wording used by staff.
        self.assertEqual(
            str(get_project_public_status(INTERNAL_APPROVAL)),
            f"{settings.ORG_SHORT_NAME} approval",
        )


class TestGetProjectStatusDisplayValue(TestCase):
    def test_returns_display_for_each_status(self):
        expected = {
            DRAFT: "Draft",
            INTERNAL_APPROVAL: "Internal approval",
            CONTRACTING: "Contracting",
            INVOICING_AND_REPORTING: "Invoicing and reporting",
            CLOSING: "Closing",
            COMPLETE: "Complete",
        }
        for status, label in expected.items():
            with self.subTest(status=status):
                self.assertEqual(str(get_project_status_display_value(status)), label)


class TestGetPlaceholderFile(TestCase):
    def test_empty_entries_in_list_are_skipped(self):
        # Older form_data can have e.g. null in lists, deserialised as [].
        stream_file = StreamFieldFile(
            None, None, None, name="submission/1/field/a.pdf", filename="a.pdf"
        )
        placeholders = get_placeholder_file([stream_file, []])
        self.assertEqual([p.file_id for p in placeholders], [stream_file.name])
