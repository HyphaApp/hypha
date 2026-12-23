from django.test import TestCase

from hypha.apply.users.tests.factories import (
    ApplicantFactory,
    ContractingFactory,
    FinanceFactory,
    StaffFactory,
)

from ..models.project import (
    CLOSING,
    COMPLETE,
    CONTRACTING,
    DRAFT,
    INTERNAL_APPROVAL,
    INVOICING_AND_REPORTING,
)
from ..templatetags.contract_tools import user_can_upload_contract
from .factories import ContractFactory, ProjectFactory


class TestContractTools(TestCase):
    def test_staff_cant_upload_contract(self):
        staff = StaffFactory()

        project = ProjectFactory(status=DRAFT)
        self.assertFalse(user_can_upload_contract(project, staff))

        project = ProjectFactory(status=INTERNAL_APPROVAL)
        self.assertFalse(user_can_upload_contract(project, staff))

        project = ProjectFactory(status=CONTRACTING)
        self.assertFalse(user_can_upload_contract(project, staff))

        project = ProjectFactory(status=INVOICING_AND_REPORTING)
        self.assertFalse(user_can_upload_contract(project, staff))

        project = ProjectFactory(status=COMPLETE)
        self.assertFalse(user_can_upload_contract(project, staff))

        project = ProjectFactory(status=CLOSING)
        self.assertFalse(user_can_upload_contract(project, staff))

    def test_owner_can_only_upload_during_contracting(self):
        applicant = ApplicantFactory()

        project = ProjectFactory(status=DRAFT, user=applicant)
        self.assertFalse(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=INTERNAL_APPROVAL, user=applicant)
        self.assertFalse(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=CONTRACTING, user=applicant)
        ContractFactory(project=project)
        self.assertTrue(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=INVOICING_AND_REPORTING, user=applicant)
        self.assertFalse(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=COMPLETE, user=applicant)
        self.assertFalse(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=CLOSING, user=applicant)
        self.assertFalse(user_can_upload_contract(project, applicant))

    def test_only_owner_or_contracting_can_upload_contract(self):
        applicant = ApplicantFactory()
        staff = StaffFactory()
        finance = FinanceFactory()
        contracting = ContractingFactory()

        # owner can upload
        project = ProjectFactory(status=CONTRACTING, user=applicant)
        ContractFactory(project=project)
        self.assertTrue(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=CONTRACTING, user=staff)
        self.assertFalse(user_can_upload_contract(project, applicant))

        project = ProjectFactory(status=CONTRACTING, user=applicant)
        self.assertFalse(user_can_upload_contract(project, staff))

        project = ProjectFactory(status=CONTRACTING, user=applicant)
        self.assertTrue(user_can_upload_contract(project, contracting))

        project = ProjectFactory(status=CONTRACTING, user=applicant)
        self.assertFalse(user_can_upload_contract(project, finance))
