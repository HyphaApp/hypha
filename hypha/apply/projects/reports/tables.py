import django_tables2 as tables
from django.conf import settings
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from hypha.apply.projects.models import Project
from hypha.core.tables import RelativeTimeColumn

from ..utils import get_project_title
from .models import Report


class ReportingTable(tables.Table):
    title = tables.LinkColumn(
        "funds:submissions:project",
        args=[tables.utils.A("submission_id"), tables.utils.A("pk")],
        attrs={
            "a": {
                "class": "link link-hover font-semibold break-words transition-colors line-clamp-2 max-w-md"
            }
        },
    )
    organization_name = tables.Column(
        accessor="submission__organization_name", verbose_name=_("Organization name")
    )
    current_report_status = tables.Column(
        attrs={"td": {"class": ""}}, verbose_name=_("Status")
    )
    current_report_submitted_date = tables.Column(
        verbose_name=_("Submitted date"), accessor="current_report_submitted_date__date"
    )
    current_report_due_date = tables.Column(
        verbose_name=_("Due Date"), accessor="report_config__current_report__end_date"
    )
    current_report_last_notified_date = tables.Column(
        verbose_name=_("Last Notified"),
        accessor="report_config__current_report__notified__date",
    )

    class Meta:
        fields = [
            "title",
            "organization_name",
            "current_report_due_date",
            "current_report_status",
            "current_report_submitted_date",
            "current_report_last_notified_date",
        ]
        model = Project
        orderable = True
        attrs = {"class": "table overflow-x-auto ReportingTable"}
        row_attrs = {
            "onclick": lambda record: (
                f"window.location.href='{record.get_absolute_url()}'"
            ),
            "class": "table-row-link",
            "role": "button",
            "tabindex": "0",  # Accessibility
        }

    def render_title(self, record):
        return get_project_title(record)

    def render_current_report_status(self, value):
        return format_html("<span>{}</span>", value)


class ReportListTable(tables.Table):
    project = tables.LinkColumn(
        "funds:projects:reports:detail",
        args=[tables.utils.A("pk")],
        attrs={
            "a": {
                "class": "link link-hover font-semibold break-words transition-colors line-clamp-2 max-w-md"
            }
        },
    )
    report_period = tables.Column(accessor="pk")
    submitted = RelativeTimeColumn(date_format=settings.SHORT_DATE_FORMAT)
    lead = tables.Column(accessor="project__lead")

    class Meta:
        fields = [
            "project",
            "submitted",
        ]
        sequence = ["project", "report_period", "..."]
        model = Report
        template_name = "application_projects/tables/table.html"
        attrs = {"class": "table projects-table ReportListTable"}
        row_attrs = {
            "onclick": lambda record: (
                f"window.location.href='{record.get_absolute_url()}'"
            ),
            "class": "table-row-link",
            "role": "button",
            "tabindex": "0",  # Accessibility
        }

    def render_report_period(self, record):
        print([record.start])
        return format_html(
            "<relative-time datetime='{}' prefix=''>{}</relative-time> to <relative-time datetime='{}' prefix=''>{}</relative-time>",
            record.start.isoformat(),
            date_format(record.start, settings.SHORT_DATE_FORMAT),
            record.end_date.isoformat(),
            date_format(record.end_date, settings.SHORT_DATE_FORMAT),
        )

    def render_project(self, record):
        return get_project_title(record.project)
