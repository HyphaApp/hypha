from django.shortcuts import get_object_or_404

from ..models.project import (
    Project,
)


class ProjectByIdMixin:
    def get_object(self):
        pk = self.kwargs.get("project_pk", self.kwargs["pk"])
        return get_object_or_404(Project, pk=pk)


class ContractsMixin(ProjectByIdMixin):
    def get_context_data(self, **kwargs):
        project = self.get_object()
        contracts = project.contracts.select_related(
            "approver",
        ).order_by("-created_at")

        latest_contract = contracts.first()
        contract_to_approve = None
        if (
            latest_contract
            and latest_contract.signed_by_applicant
            and not latest_contract.approver
        ):
            contract_to_approve = latest_contract

        context = super().get_context_data(**kwargs)
        context["contract_to_approve"] = contract_to_approve
        context["contracts"] = contracts.approved()
        context["contract"] = latest_contract
        return context
