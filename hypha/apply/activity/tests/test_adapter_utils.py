"""Tests for activity/adapters/utils.py pure functions."""

from django.test import SimpleTestCase, TestCase

from hypha.apply.projects.models.invoice import (
    APPROVED_BY_STAFF,
    SUBMITTED,
)

from ..adapters.utils import (
    group_reviewers,
    is_invoice_public_transition,
    reviewers_message,
)


class TestIsInvoicePublicTransition(TestCase):
    def _invoice(self, status):
        from unittest.mock import MagicMock

        invoice = MagicMock()
        invoice.status = status
        return invoice

    def test_submitted_is_public(self):
        self.assertTrue(is_invoice_public_transition(self._invoice(SUBMITTED)))

    def test_approved_by_staff_is_not_public(self):
        self.assertFalse(is_invoice_public_transition(self._invoice(APPROVED_BY_STAFF)))


class TestGroupReviewers(SimpleTestCase):
    def _reviewer(self, role, name):
        from unittest.mock import MagicMock

        r = MagicMock()
        r.role = role
        r.reviewer = name
        return r

    def test_groups_by_role(self):
        reviewers = [
            self._reviewer("lead", "Alice"),
            self._reviewer("lead", "Bob"),
            self._reviewer("external", "Carol"),
        ]
        groups = group_reviewers(reviewers)
        self.assertEqual(len(groups["lead"]), 2)
        self.assertEqual(len(groups["external"]), 1)


class TestReviewersMessage(SimpleTestCase):
    def _reviewer(self, role, name):
        from unittest.mock import MagicMock

        r = MagicMock()
        r.role = role
        r.reviewer.__str__ = lambda self: name
        return r

    def test_reviewer_without_role_no_role_suffix(self):
        reviewers = [self._reviewer(None, "Alice")]
        messages = reviewers_message(reviewers)
        self.assertEqual(len(messages), 1)
        self.assertIn("Alice", messages[0])
        self.assertNotIn(" as ", messages[0])

    def test_reviewer_with_role_includes_suffix(self):
        reviewers = [self._reviewer("Lead", "Bob")]
        messages = reviewers_message(reviewers)
        self.assertEqual(len(messages), 1)
        self.assertIn(" as Lead", messages[0])

    def test_multiple_roles_produce_multiple_messages(self):
        reviewers = [
            self._reviewer("Lead", "Alice"),
            self._reviewer("External", "Bob"),
        ]
        messages = reviewers_message(reviewers)
        self.assertEqual(len(messages), 2)
