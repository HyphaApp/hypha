from django.contrib.auth.models import Group
from django.test import TestCase

from hypha.apply.activity.tests.factories import ActivityFactory
from hypha.apply.determinations.tests.factories import DeterminationFactory
from hypha.apply.funds.models import ApplicationSubmission
from hypha.apply.funds.tests.factories import ApplicationSubmissionFactory
from hypha.apply.projects.reports.tests.factories import ReportFactory
from hypha.apply.projects.tests.factories import (
    InvoiceFactory,
    ProjectFactory,
)
from hypha.apply.review.tests.factories import ReviewFactory
from hypha.apply.users.roles import CONTRACTING_GROUP_NAME, STAFF_GROUP_NAME
from hypha.apply.users.tests.factories import (
    ContractingFactory,
    ReviewerFactory,
    StaffFactory,
)
from hypha.apply.utils.testing.tests import BaseViewTestCase

from .models import Task
from .options import (
    COMMENT_TASK,
    DETERMINATION_DRAFT,
    INVOICE_REQUIRED_CHANGES,
    INVOICE_WAITING_APPROVAL,
    INVOICE_WAITING_PAID,
    PAF_REQUIRED_CHANGES,
    PAF_WAITING_APPROVAL,
    PAF_WAITING_ASSIGNEE,
    PROJECT_SUBMIT_PAF,
    PROJECT_WAITING_CONTRACT,
    PROJECT_WAITING_CONTRACT_DOCUMENT,
    PROJECT_WAITING_CONTRACT_REVIEW,
    PROJECT_WAITING_INVOICE,
    PROJECT_WAITING_PF,
    PROJECT_WAITING_SOW,
    REPORT_DUE,
    REVIEW_DRAFT,
    SUBMISSION_DRAFT,
)
from .views import (
    add_task_to_user,
    add_task_to_user_group,
    get_tasks_for_user,
    remove_tasks_for_user,
    remove_tasks_for_user_group,
    remove_tasks_of_related_obj,
    remove_tasks_of_related_obj_for_specific_code,
)


class TestTaskAPIs(TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = StaffFactory()
        cls.project = ProjectFactory()

    def tearDown(self):
        Task.objects.all().delete()

    def test_remove_task_for_user_api(self):
        add_task_to_user(
            code=PROJECT_WAITING_CONTRACT, user=self.user, related_obj=self.project
        )
        self.assertEqual(Task.objects.all().count(), 1)

        remove_tasks_for_user(
            code=PROJECT_WAITING_CONTRACT, user=self.user, related_obj=self.project
        )
        self.assertEqual(Task.objects.all().count(), 0)

    def test_remove_task_for_user_group_api(self):
        add_task_to_user_group(
            code=PROJECT_WAITING_CONTRACT,
            user_group=Group.objects.filter(name=CONTRACTING_GROUP_NAME),
            related_obj=self.project,
        )
        self.assertEqual(Task.objects.all().count(), 1)

        remove_tasks_for_user_group(
            code=PROJECT_WAITING_CONTRACT,
            user_group=Group.objects.filter(name=CONTRACTING_GROUP_NAME),
            related_obj=self.project,
        )
        self.assertEqual(Task.objects.all().count(), 0)

    def test_remove_all_task_of_related_obj(self):
        add_task_to_user(
            code=PROJECT_WAITING_CONTRACT, user=self.user, related_obj=self.project
        )
        add_task_to_user_group(
            code=PROJECT_WAITING_CONTRACT,
            user_group=Group.objects.filter(name=CONTRACTING_GROUP_NAME),
            related_obj=self.project,
        )
        self.assertEqual(Task.objects.all().count(), 2)

        remove_tasks_of_related_obj(related_obj=self.project)
        self.assertEqual(Task.objects.all().count(), 0)

    def test_remove_task_of_related_obj_with_code(self):
        add_task_to_user(
            code=PROJECT_WAITING_CONTRACT, user=self.user, related_obj=self.project
        )

        add_task_to_user(
            code=PROJECT_WAITING_INVOICE, user=self.user, related_obj=self.project
        )
        self.assertEqual(Task.objects.all().count(), 2)

        remove_tasks_of_related_obj_for_specific_code(
            code=PROJECT_WAITING_CONTRACT, related_obj=self.project
        )
        self.assertEqual(Task.objects.all().count(), 1)
        self.assertEqual(Task.objects.first().code, PROJECT_WAITING_INVOICE)


class TestTaskListView(BaseViewTestCase):
    base_view_name = "list"
    url_name = "todo:{}"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.staff_user = StaffFactory()
        cls.contracting_user = ContractingFactory()
        cls.project = ProjectFactory()
        cls.submission = ApplicationSubmissionFactory()

    def tearDown(self):
        Task.objects.all().delete()

    def test_all_tasks_for_user(self):
        self.assertEqual(Task.objects.all().count(), 0)
        add_task_to_user(
            code=PROJECT_WAITING_INVOICE, user=self.staff_user, related_obj=self.project
        )
        add_task_to_user_group(
            code=PROJECT_WAITING_CONTRACT,
            user_group=Group.objects.filter(name=CONTRACTING_GROUP_NAME),
            related_obj=self.project,
        )
        add_task_to_user_group(
            code=PROJECT_WAITING_PF,
            user_group=Group.objects.filter(name=STAFF_GROUP_NAME),
            related_obj=self.project,
        )

        # staff should have two tests while contracting team member should have a single task
        staff_tasks = get_tasks_for_user(self.staff_user)
        contracting_tasks = get_tasks_for_user(self.contracting_user)

        self.assertEqual(staff_tasks.count(), 2)
        self.assertEqual(contracting_tasks.count(), 1)
        self.assertEqual(contracting_tasks.first().code, PROJECT_WAITING_CONTRACT)

    def test_user_manual_tasks(self):
        self.assertEqual(Task.objects.all().count(), 0)
        activity = ActivityFactory(source=self.project)
        add_task_to_user(
            code=COMMENT_TASK,
            user=self.staff_user,
            related_obj=activity,
        )
        self.client.force_login(user=self.staff_user)
        response = self.get_page()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["my_tasks"]["data"]), 1)
        self.assertEqual(
            len(response.context["my_tasks"]["data"]), Task.objects.all().count()
        )

        comment_task_data = response.context["my_tasks"]["data"][0]
        self.assertEqual(comment_task_data["id"], Task.objects.first().id)
        self.assertEqual(comment_task_data["user"], Task.objects.first().user)

    def test_every_kind_of_task_is_listed(self):
        review = ReviewFactory(
            is_draft=True,
            submission=ApplicationSubmissionFactory(status="internal_review"),
        )
        invoice = InvoiceFactory()
        tasks = [
            (SUBMISSION_DRAFT, self.submission),
            (DETERMINATION_DRAFT, DeterminationFactory()),
            (REVIEW_DRAFT, review),
            (PROJECT_WAITING_PF, self.project),
            (PROJECT_WAITING_SOW, self.project),
            (PROJECT_SUBMIT_PAF, self.project),
            (PAF_REQUIRED_CHANGES, self.project),
            (PAF_WAITING_ASSIGNEE, self.project),
            (PAF_WAITING_APPROVAL, self.project),
            (PROJECT_WAITING_CONTRACT, self.project),
            (PROJECT_WAITING_CONTRACT_DOCUMENT, self.project),
            (PROJECT_WAITING_CONTRACT_REVIEW, self.project),
            (PROJECT_WAITING_INVOICE, self.project),
            (INVOICE_REQUIRED_CHANGES, invoice),
            (INVOICE_WAITING_APPROVAL, invoice),
            (INVOICE_WAITING_PAID, invoice),
            (REPORT_DUE, ReportFactory()),
        ]
        for code, related_obj in tasks:
            add_task_to_user(code=code, user=self.staff_user, related_obj=related_obj)

        self.client.force_login(user=self.staff_user)
        response = self.get_page()
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(
            [task["id"] for task in response.context["my_tasks"]["data"]],
            Task.objects.values_list("id", flat=True),
        )
        self.assertEqual(len(tasks), Task.objects.count())

    def _reviewer_draft_task(self):
        reviewer = ReviewerFactory()
        submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2, reviewers=[reviewer]
        )
        review = ReviewFactory(
            submission=submission, author__reviewer=reviewer, is_draft=True
        )
        task = add_task_to_user(code=REVIEW_DRAFT, user=reviewer, related_obj=review)
        self.client.force_login(user=reviewer)
        return review, task

    def test_reviewer_sees_own_review_draft_task(self):
        _, task = self._reviewer_draft_task()
        response = self.get_page()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["my_tasks"]["data"]), 1)
        self.assertEqual(response.context["my_tasks"]["data"][0]["id"], task.id)

    def test_review_draft_task_hidden_when_submission_leaves_review(self):
        review, task = self._reviewer_draft_task()
        ApplicationSubmission.objects.filter(id=review.submission_id).update(
            status="post_external_review_discussion"
        )
        response = self.get_page()
        self.assertEqual(response.context["my_tasks"]["data"], [])
        self.assertTrue(Task.objects.filter(id=task.id).exists())


class TestTaskManualRemovalView(BaseViewTestCase):
    base_view_name = "delete"
    url_name = "todo:{}"

    def get_kwargs(self, instance):
        return {"pk": instance.id}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.staff_user = StaffFactory()
        cls.contracting_user = ContractingFactory()
        cls.project = ProjectFactory()

    def tearDown(self):
        Task.objects.all().delete()

    def test_manual_removal_by_user(self):
        self.assertEqual(Task.objects.all().count(), 0)
        add_task_to_user(
            code=PROJECT_WAITING_INVOICE,
            user=self.staff_user,
            related_obj=self.project,
        )
        self.assertEqual(Task.objects.filter(user=self.staff_user).count(), 1)
        self.client.force_login(user=self.staff_user)
        response = self.client.delete(
            self.url(instance=Task.objects.first()),
            data="",
            secure=True,
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Task.objects.filter(user=self.staff_user).count(), 0)

    def test_user_cant_remove_others_task(self):
        self.assertEqual(Task.objects.all().count(), 0)
        add_task_to_user(
            code=PROJECT_WAITING_INVOICE,
            user=self.contracting_user,
            related_obj=self.project,
        )
        self.assertEqual(Task.objects.filter(user=self.staff_user).count(), 0)
        self.assertEqual(Task.objects.filter(user=self.contracting_user).count(), 1)
        self.client.force_login(user=self.staff_user)
        response = self.client.delete(
            self.url(instance=Task.objects.first()),
            data="",
            secure=True,
            follow=True,
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Task.objects.filter(user=self.staff_user).count(), 0)
        self.assertEqual(Task.objects.filter(user=self.contracting_user).count(), 1)

    def test_reviewer_can_remove_own_task(self):
        reviewer = ReviewerFactory()
        review = ReviewFactory(author__reviewer=reviewer, is_draft=True)
        task = add_task_to_user(code=REVIEW_DRAFT, user=reviewer, related_obj=review)
        self.client.force_login(user=reviewer)
        response = self.client.delete(
            self.url(instance=task), data="", secure=True, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Task.objects.filter(id=task.id).exists())
