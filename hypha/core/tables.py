import django_tables2 as tables
from django.conf import settings
from django.utils.formats import date_format
from django.utils.html import format_html


class RelativeTimeColumn(tables.DateTimeColumn):
    def __init__(self, date_format=None, prefix="", **kwargs):
        self.date_format = date_format or settings.SHORT_DATETIME_FORMAT
        self.prefix = prefix
        super().__init__(**kwargs)

    def render(self, value):
        if not value:
            return "—"

        # If the provided date to format is only date (not datetime) but a datetime formatter is provided, and error will occur.
        # This falls back to SHORT_DATE by default
        try:
            formatted_date = date_format(value, self.date_format)
        except TypeError:
            formatted_date = date_format(value, settings.SHORT_DATE_FORMAT)

        return format_html(
            "<relative-time datetime='{}' prefix='{}' format='relative'>{}</relative-time>",
            value.isoformat(),
            self.prefix,
            formatted_date,
        )
