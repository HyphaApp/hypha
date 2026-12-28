from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import ProtectedError
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views.generic import View
from django.views.generic.detail import SingleObjectTemplateResponseMixin
from django.views.generic.edit import ModelFormMixin, ProcessFormView
from wagtail.admin import messages
from wagtail.admin.auth import require_admin_access
from wagtail.admin.views.pages.delete import delete
from wagtail.models import Page


@method_decorator(login_required, name="dispatch")
class ViewDispatcher(View):
    admin_view: View | None = None
    reviewer_view: View | None = None
    community_view: View | None = None
    applicant_view: View | None = None
    finance_view: View | None = None
    contracting_view: View | None = None

    def admin_check(self, request):
        return request.user.is_apply_staff

    def reviewer_check(self, request):
        return request.user.is_reviewer

    def community_check(self, request):
        return request.user.is_community_reviewer

    def finance_check(self, request):
        return request.user.is_finance

    def contracting_check(self, request):
        return request.user.is_contracting

    def applicant_check(self, request):
        return request.user.is_applicant

    def dispatch(self, request, *args, **kwargs):
        view = None

        if self.admin_check(request):
            view = self.admin_view
        elif self.reviewer_check(request):
            view = self.reviewer_view
        elif self.community_check(request):
            view = self.community_view
        elif settings.PROJECTS_ENABLED and self.finance_check(request):
            view = self.finance_view
        elif settings.PROJECTS_ENABLED and self.contracting_check(request):
            view = self.contracting_view
        elif self.applicant_check(request):
            view = self.applicant_view

        if view:
            return view.as_view()(request, *args, **kwargs)
        return HttpResponseForbidden()


class CreateOrUpdateView(
    SingleObjectTemplateResponseMixin, ModelFormMixin, ProcessFormView
):
    def get(self, request, *args, **kwargs):
        try:
            self.object = self.get_object()
        except self.model.DoesNotExist:
            self.object = None

        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        try:
            self.object = self.get_object()
        except self.model.DoesNotExist:
            self.object = None

        return super().post(request, *args, **kwargs)


@require_admin_access
def custom_wagtail_page_delete(request, page_id):
    """
    Currently, ProtectedError exception is not caught in Wagtail admin.
    This workaround shows warning to the user if the page model like Fund, Round
    can not be deleted instead of raising 500.
    More details at https://github.com/wagtail/wagtail/issues/1602
    Once the issue is fixed in Wagtail core, we can remove this workaround.
    """
    try:
        return delete(request, page_id)
    except ProtectedError as e:
        protected_details = ", ".join([str(obj) for obj in e.protected_objects])
        page = get_object_or_404(Page, id=page_id).specific
        parent_id = page.get_parent().id
        messages.warning(
            request,
            _("Page '{0}' can't be deleted because is in use in '{1}'.").format(
                page.get_admin_display_title(), protected_details
            ),
        )
        return redirect("wagtailadmin_explore", parent_id)
